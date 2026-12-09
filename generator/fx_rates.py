"""Fetch daily ECB reference rates from the Frankfurter API.

The ECB publishes one rate per currency per TARGET business day, quoted as units of currency
per 1 EUR. Weekends and holidays have no rate. This module stores the rates exactly as
published (base EUR, business days only); converting to a GBP base and carrying the last
rate forward over gaps happens in dbt, so the raw layer stays a faithful copy of the source.

Usage:
    python -m generator.fx_rates --start-date 2024-12-01 --end-date 2026-11-30
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from generator import config

log = logging.getLogger(__name__)

API_URL = "https://api.frankfurter.dev/v1"
BASE_CURRENCY = "EUR"
FX_COLUMNS = ["rate_date", "base_currency", "quote_currency", "rate"]


def _session() -> requests.Session:
    """HTTP session that retries transient failures with exponential backoff."""
    retry = Retry(
        total=4,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def parse_timeseries(payload: dict) -> pd.DataFrame:
    """Turn a Frankfurter time-series response into one row per date and quote currency."""
    base = payload["base"]
    rows = [
        {"rate_date": date.fromisoformat(d), "base_currency": base, "quote_currency": q, "rate": r}
        for d, quotes in payload.get("rates", {}).items()
        for q, r in quotes.items()
    ]
    df = pd.DataFrame(rows, columns=FX_COLUMNS)
    return df.sort_values(["rate_date", "quote_currency"]).reset_index(drop=True)


def fetch_rates(
    start: date,
    end: date,
    symbols: list[str] | None = None,
    session: requests.Session | None = None,
) -> pd.DataFrame:
    """Fetch EUR-based rates for every ECB business day between start and end (inclusive).

    The window is fetched one calendar year at a time to keep each response small.
    """
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    quotes = [c for c in (symbols or config.CURRENCIES) if c != BASE_CURRENCY]
    session = session or _session()

    frames = []
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(date(chunk_start.year, 12, 31), end)
        url = f"{API_URL}/{chunk_start}..{chunk_end}"
        resp = session.get(
            url, params={"base": BASE_CURRENCY, "symbols": ",".join(quotes)}, timeout=30
        )
        resp.raise_for_status()
        frames.append(parse_timeseries(resp.json()))
        chunk_start = chunk_end + timedelta(days=1)

    df = pd.concat(frames, ignore_index=True)
    # Frankfurter returns the last business day before the start if the start is a holiday.
    df = df[(df["rate_date"] >= start) & (df["rate_date"] <= end)]
    missing = set(quotes) - set(df["quote_currency"])
    if missing:
        raise RuntimeError(f"API returned no rates for {sorted(missing)}")
    return df.drop_duplicates(["rate_date", "quote_currency"]).reset_index(drop=True)


def main(argv: list[str] | None = None) -> None:
    yesterday = date.today() - timedelta(days=1)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # Start a little before the payments window so the first days have a rate to carry.
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=yesterday - timedelta(days=760)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=yesterday)
    parser.add_argument("--out-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    df = fetch_rates(args.start_date, args.end_date)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / "fx_rates.csv"
    df.to_csv(out, index=False)
    log.info("Wrote %s rows (%s business days) to %s", len(df), df["rate_date"].nunique(), out)


if __name__ == "__main__":
    main()
