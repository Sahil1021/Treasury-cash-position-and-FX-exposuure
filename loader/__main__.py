"""Load raw CSVs into BigQuery (default) or Snowflake.

Usage:
    python -m loader                        # all tables to BigQuery dataset `raw`
    python -m loader --target snowflake     # all tables to Snowflake schema RAW
    python -m loader --tables fx_rates      # only some tables
"""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from dotenv import load_dotenv

from loader.load import run
from loader.tables import RAW_TABLES


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load raw CSVs into the warehouse.")
    parser.add_argument("--target", choices=["bigquery", "snowflake"], default="bigquery")
    parser.add_argument("--data-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--tables", nargs="+", choices=list(RAW_TABLES), default=list(RAW_TABLES))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)  # the connector logs every query
    load_dotenv()  # reads .env if present; real environment variables take precedence

    t0 = time.perf_counter()
    counts = run(args.target, args.data_dir, args.tables)
    total = sum(counts.values())
    logging.getLogger("loader").info(
        "Loaded %s rows into %s tables on %s in %.1fs",
        f"{total:,}",
        len(counts),
        args.target,
        time.perf_counter() - t0,
    )


if __name__ == "__main__":
    main()
