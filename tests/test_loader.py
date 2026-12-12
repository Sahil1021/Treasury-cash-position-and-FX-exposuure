import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from google.cloud import bigquery

from generator.__main__ import run as generate
from loader import load
from loader.load import (
    BigQuerySettings,
    MissingSettingError,
    SnowflakeSettings,
    bigquery_schema,
    read_raw_csv,
)
from loader.tables import RAW_TABLES

LOADED_AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    """A small but complete set of raw CSVs written by the real generator."""
    out = tmp_path_factory.mktemp("raw")
    generate(seed=3, start=date(2025, 3, 1), end=date(2025, 3, 21), out_dir=out)
    # FX rates come from the API, not the generator, so write a tiny file by hand.
    pd.DataFrame(
        {
            "rate_date": ["2025-01-02"],
            "base_currency": ["EUR"],
            "quote_currency": ["GBP"],
            "rate": ["0.83118"],
        }
    ).to_csv(out / "fx_rates.csv", index=False)
    return out


@pytest.fixture(scope="module")
def manifest(data_dir):
    return json.loads((data_dir / "manifest.json").read_text())


# --- Reading and typing ------------------------------------------------------------------


@pytest.mark.parametrize("name", list(RAW_TABLES))
def test_every_table_reads_with_schema_columns(data_dir, name):
    table = RAW_TABLES[name]
    df = read_raw_csv(table, data_dir, LOADED_AT)
    assert list(df.columns) == [*table.column_names, "_loaded_at"]
    assert (df["_loaded_at"] == pd.Timestamp(LOADED_AT)).all()


def test_raw_payments_keep_every_messy_row(data_dir, manifest):
    df = read_raw_csv(RAW_TABLES["payments"], data_dir, LOADED_AT)
    assert len(df) == manifest["rows"]["payments"]
    assert df["payment_id"].duplicated().sum() == manifest["injected_problems"]["duplicate_ids"]
    assert df["currency"].isna().sum() == manifest["injected_problems"]["null_currencies"]
    assert (df["amount"] < 0).sum() == manifest["injected_problems"]["negative_amounts"]


def test_payment_types(data_dir):
    df = read_raw_csv(RAW_TABLES["payments"], data_dir, LOADED_AT)
    assert str(df["amount"].dtype) == "Int64"
    assert str(df["created_at"].dt.tz) == "UTC"
    settled = df["settlement_date"].dropna()
    assert all(isinstance(d, date) for d in settled)
    # Payments created on the last day have not settled yet: stored as null, not "".
    assert df["settlement_date"].isna().any()


def test_fx_rates_types(data_dir):
    df = read_raw_csv(RAW_TABLES["fx_rates"], data_dir, LOADED_AT)
    assert df.loc[0, "rate_date"] == date(2025, 1, 2)
    assert df.loc[0, "rate"] == pytest.approx(0.83118)


def test_wrong_header_fails_loudly(tmp_path):
    pd.DataFrame({"payout_id": ["x"]}).to_csv(tmp_path / "payouts.csv", index=False)
    with pytest.raises(ValueError, match="expected columns"):
        read_raw_csv(RAW_TABLES["payouts"], tmp_path, LOADED_AT)


def test_missing_file_points_to_generator(tmp_path):
    with pytest.raises(FileNotFoundError, match="python -m generator"):
        read_raw_csv(RAW_TABLES["merchants"], tmp_path, LOADED_AT)


# --- Schemas and settings ----------------------------------------------------------------


def test_bigquery_schema_matches_table_definition():
    schema = bigquery_schema(RAW_TABLES["payments"])
    by_name = {f.name: f for f in schema}
    assert by_name["currency"].mode == "NULLABLE"
    assert by_name["payment_id"].mode == "REQUIRED"
    assert by_name["settlement_date"].field_type == "DATE"
    assert schema[-1].name == "_loaded_at"


def test_bigquery_settings_need_a_project(monkeypatch):
    monkeypatch.delenv("GCP_PROJECT_ID", raising=False)
    with pytest.raises(MissingSettingError, match="GCP_PROJECT_ID"):
        BigQuerySettings.from_env()


def test_bigquery_settings_defaults(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "demo-project")
    monkeypatch.delenv("BQ_RAW_DATASET", raising=False)
    monkeypatch.delenv("BQ_LOCATION", raising=False)
    s = BigQuerySettings.from_env()
    assert (s.project, s.dataset, s.location) == ("demo-project", "raw", "EU")


def test_snowflake_settings_need_a_secret(monkeypatch):
    for k in ["ACCOUNT", "USER", "WAREHOUSE", "DATABASE"]:
        monkeypatch.setenv(f"SNOWFLAKE_{k}", "x")
    monkeypatch.delenv("SNOWFLAKE_PASSWORD", raising=False)
    monkeypatch.delenv("SNOWFLAKE_PRIVATE_KEY_PATH", raising=False)
    with pytest.raises(MissingSettingError, match="PASSWORD"):
        SnowflakeSettings.from_env()


def test_snowflake_timestamps_become_plain_utc(data_dir):
    df = read_raw_csv(RAW_TABLES["payments"], data_dir, LOADED_AT)
    out = load.to_utc_naive(df)
    assert out["created_at"].dt.tz is None
    assert out["created_at"].iloc[0] == df["created_at"].iloc[0].tz_localize(None)
    assert out["_loaded_at"].iloc[0] == pd.Timestamp("2026-01-02 03:04:05")
    assert df["created_at"].dt.tz is not None  # the input is left untouched


# --- BigQuery load, with a fake client ---------------------------------------------------


class FakeClient:
    def __init__(self, rows_reported=None, **_):
        self.loads = []
        self.calls = []
        self.rows_reported = rows_reported

    def create_dataset(self, dataset, exists_ok):
        self.dataset = dataset

    def delete_table(self, table_id, not_found_ok):
        self.calls.append(("delete", table_id))

    def load_table_from_dataframe(self, df, table_id, job_config):
        self.calls.append(("load", table_id))
        self.loads.append((table_id, len(df), job_config))
        self._last = len(df)
        return SimpleNamespace(result=lambda: None)

    def get_table(self, table_id):
        return SimpleNamespace(num_rows=self.rows_reported or self._last)


def test_load_bigquery_truncates_and_checks_counts(monkeypatch, data_dir):
    client = FakeClient()
    monkeypatch.setattr(bigquery, "Client", lambda **kw: client)
    frames = {"merchants": read_raw_csv(RAW_TABLES["merchants"], data_dir, LOADED_AT)}
    counts = load.load_bigquery(frames, BigQuerySettings("demo", "raw", "EU"))

    assert counts == {"merchants": 20}
    table_id, rows, config = client.loads[0]
    assert table_id == "demo.raw.merchants"
    assert config.write_disposition == bigquery.WriteDisposition.WRITE_TRUNCATE
    assert client.dataset.location == "EU"
    # dropped before loading, so the sandbox's 60-day expiry restarts on every load
    assert client.calls == [("delete", "demo.raw.merchants"), ("load", "demo.raw.merchants")]


def test_load_bigquery_fails_on_row_count_mismatch(monkeypatch, data_dir):
    monkeypatch.setattr(bigquery, "Client", lambda **kw: FakeClient(rows_reported=1))
    frames = {"merchants": read_raw_csv(RAW_TABLES["merchants"], data_dir, LOADED_AT)}
    with pytest.raises(RuntimeError, match="expected 20"):
        load.load_bigquery(frames, BigQuerySettings("demo", "raw", "EU"))
