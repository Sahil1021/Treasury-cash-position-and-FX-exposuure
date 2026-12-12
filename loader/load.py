"""Load the raw CSVs into the warehouse, unchanged apart from types and a load timestamp.

Each run replaces the raw tables completely (truncate and load). The generator rebuilds the
whole window every day, so a full replace is simple and idempotent: running the loader twice
gives the same result as running it once.

Credentials are read from environment variables, which a local .env file can provide.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from loader.tables import LOADED_AT, RAW_TABLES, RawTable

log = logging.getLogger("loader")

_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
_DATE_FORMAT = "%Y-%m-%d"


class MissingSettingError(RuntimeError):
    """Raised when a required environment variable is not set."""


def _require(names: list[str]) -> dict[str, str]:
    values = {n: os.environ.get(n, "").strip() for n in names}
    missing = [n for n, v in values.items() if not v]
    if missing:
        raise MissingSettingError(
            f"Missing environment variables: {', '.join(missing)}. "
            "Copy .env.example to .env and fill them in."
        )
    return values


# --- Reading -----------------------------------------------------------------------------


def read_raw_csv(table: RawTable, data_dir: Path, loaded_at: datetime) -> pd.DataFrame:
    """Read one CSV with explicit types and add the _loaded_at column."""
    path = data_dir / table.csv_file
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `python -m generator` first.")

    df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    if list(df.columns) != table.column_names:
        raise ValueError(
            f"{path.name}: expected columns {table.column_names}, found {list(df.columns)}"
        )

    for col in table.columns:
        s = df[col.name]
        if col.type == "INT64":
            df[col.name] = pd.to_numeric(s).astype("Int64")
        elif col.type == "FLOAT64":
            df[col.name] = pd.to_numeric(s).astype("float64")
        elif col.type == "DATE":
            df[col.name] = pd.to_datetime(s, format=_DATE_FORMAT).dt.date
        elif col.type == "TIMESTAMP":
            df[col.name] = pd.to_datetime(s, format=_TIMESTAMP_FORMAT, utc=True)
        else:
            df[col.name] = s.astype(object).where(s.notna(), None)

    df[LOADED_AT.name] = pd.Timestamp(loaded_at)
    return df


# --- BigQuery ----------------------------------------------------------------------------


@dataclass(frozen=True)
class BigQuerySettings:
    project: str
    dataset: str
    location: str

    @classmethod
    def from_env(cls) -> BigQuerySettings:
        v = _require(["GCP_PROJECT_ID"])
        return cls(
            project=v["GCP_PROJECT_ID"],
            dataset=os.environ.get("BQ_RAW_DATASET", "raw"),
            location=os.environ.get("BQ_LOCATION", "EU"),
        )


def bigquery_schema(table: RawTable) -> list:
    from google.cloud import bigquery

    return [
        bigquery.SchemaField(c.name, c.type, mode="NULLABLE" if c.nullable else "REQUIRED")
        for c in (*table.columns, LOADED_AT)
    ]


def load_bigquery(frames: dict[str, pd.DataFrame], settings: BigQuerySettings) -> dict[str, int]:
    """Replace each raw table in BigQuery and return the row count it now holds."""
    from google.cloud import bigquery

    client = bigquery.Client(project=settings.project, location=settings.location)
    dataset = bigquery.Dataset(f"{settings.project}.{settings.dataset}")
    dataset.location = settings.location
    client.create_dataset(dataset, exists_ok=True)

    counts = {}
    for name, df in frames.items():
        table_id = f"{settings.project}.{settings.dataset}.{name}"
        job_config = bigquery.LoadJobConfig(
            schema=bigquery_schema(RAW_TABLES[name]),
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        )
        t0 = time.perf_counter()
        # In the BigQuery sandbox a table expires 60 days after it was created, and a
        # WRITE_TRUNCATE load keeps the original creation time. Dropping the table first
        # means each daily load resets the 60-day clock.
        client.delete_table(table_id, not_found_ok=True)
        client.load_table_from_dataframe(df, table_id, job_config=job_config).result()
        rows = client.get_table(table_id).num_rows
        if rows != len(df):
            raise RuntimeError(f"{table_id}: loaded {rows} rows, expected {len(df)}")
        counts[name] = rows
        log.info("BigQuery %s: %s rows in %.1fs", table_id, f"{rows:,}", time.perf_counter() - t0)
    return counts


# --- Snowflake ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SnowflakeSettings:
    account: str
    user: str
    warehouse: str
    database: str
    schema: str
    role: str | None
    password: str | None
    private_key_file: str | None

    @classmethod
    def from_env(cls) -> SnowflakeSettings:
        v = _require(
            ["SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE"]
        )
        password = os.environ.get("SNOWFLAKE_PASSWORD") or None
        key_file = os.environ.get("SNOWFLAKE_PRIVATE_KEY_PATH") or None
        if not (password or key_file):
            raise MissingSettingError(
                "Set SNOWFLAKE_PASSWORD or SNOWFLAKE_PRIVATE_KEY_PATH to authenticate."
            )
        return cls(
            account=v["SNOWFLAKE_ACCOUNT"],
            user=v["SNOWFLAKE_USER"],
            warehouse=v["SNOWFLAKE_WAREHOUSE"],
            database=v["SNOWFLAKE_DATABASE"],
            schema=os.environ.get("SNOWFLAKE_RAW_SCHEMA", "RAW"),
            role=os.environ.get("SNOWFLAKE_ROLE") or None,
            password=password,
            private_key_file=key_file,
        )


def to_utc_naive(df: pd.DataFrame) -> pd.DataFrame:
    """Drop the time zone from UTC timestamps so Snowflake stores them as TIMESTAMP_NTZ.

    A time-zone-aware column becomes TIMESTAMP_LTZ, which Snowflake shows and casts to dates
    in the session's time zone (America/Los_Angeles by default). A payment at 02:00 UTC
    would then fall on the previous day. Storing plain UTC wall-clock time avoids that.
    """
    out = df.copy()
    for col in out.columns:
        if isinstance(out[col].dtype, pd.DatetimeTZDtype):
            out[col] = out[col].dt.tz_convert("UTC").dt.tz_localize(None)
    return out


def load_snowflake(frames: dict[str, pd.DataFrame], settings: SnowflakeSettings) -> dict[str, int]:
    """Replace each raw table in Snowflake and return the row count it now holds."""
    import snowflake.connector
    from snowflake.connector.pandas_tools import write_pandas

    params = {
        "account": settings.account,
        "user": settings.user,
        "warehouse": settings.warehouse,
        "database": settings.database,
        "role": settings.role,
        "timezone": "UTC",
        "enable_server_session_keep_alive_auto_detection": False,
    }
    if settings.private_key_file:
        params["private_key_file"] = settings.private_key_file
    else:
        params["password"] = settings.password

    counts = {}
    with snowflake.connector.connect(**{k: v for k, v in params.items() if v}) as conn:
        conn.cursor().execute(f"create schema if not exists {settings.schema}")
        conn.cursor().execute(f"use schema {settings.schema}")
        for name, df in frames.items():
            t0 = time.perf_counter()
            ok, _, rows, _ = write_pandas(
                conn,
                to_utc_naive(df),
                table_name=name.upper(),
                schema=settings.schema,
                auto_create_table=True,
                overwrite=True,
                quote_identifiers=False,
                use_logical_type=True,
            )
            if not ok or rows != len(df):
                raise RuntimeError(f"{name}: loaded {rows} rows, expected {len(df)}")
            counts[name] = rows
            log.info(
                "Snowflake %s.%s: %s rows in %.1fs",
                settings.schema,
                name.upper(),
                f"{rows:,}",
                time.perf_counter() - t0,
            )
    return counts


# --- Entry point -------------------------------------------------------------------------


def run(target: str, data_dir: Path, table_names: list[str]) -> dict[str, int]:
    loaded_at = datetime.now(UTC).replace(microsecond=0)
    frames = {n: read_raw_csv(RAW_TABLES[n], data_dir, loaded_at) for n in table_names}
    if target == "bigquery":
        return load_bigquery(frames, BigQuerySettings.from_env())
    if target == "snowflake":
        return load_snowflake(frames, SnowflakeSettings.from_env())
    raise ValueError(f"Unknown target {target!r}")
