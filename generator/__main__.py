"""Generate merchants, payments and payouts as CSV files.

Usage:
    python -m generator                                   # 24 months ending yesterday (UTC)
    python -m generator --end-date 2026-11-30 --seed 42   # fixed, reproducible window
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from generator import config
from generator.merchants import build_merchants
from generator.payments import generate_payments, inject_messy_records
from generator.payouts import generate_payouts

log = logging.getLogger("generator")


def default_window(end: date | None = None) -> tuple[date, date]:
    """The last HISTORY_MONTHS months, ending yesterday (UTC) unless an end date is given."""
    end = end or (datetime.now(UTC).date() - timedelta(days=1))
    start = (pd.Timestamp(end) - pd.DateOffset(months=config.HISTORY_MONTHS)).date()
    return start + timedelta(days=1), end


def run(seed: int, start: date, end: date, out_dir: Path) -> dict:
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)

    merchants = build_merchants(seed)
    clean = generate_payments(merchants, start, end, seed)
    payouts = generate_payouts(clean, merchants, start, end)
    payments, messy_counts = inject_messy_records(clean)

    merchants.to_csv(out_dir / "merchants.csv", index=False)
    # settlement_date is a date, not a timestamp, so write it without a time part.
    out = payments.assign(settlement_date=payments["settlement_date"].dt.strftime("%Y-%m-%d"))
    out.to_csv(out_dir / "payments.csv", index=False, date_format="%Y-%m-%d %H:%M:%S")
    payouts.to_csv(out_dir / "payouts.csv", index=False)

    manifest = {
        "seed": seed,
        "start_date": str(start),
        "end_date": str(end),
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "rows": {
            "merchants": len(merchants),
            "payments": len(payments),
            "payments_clean": len(clean),
            "payouts": len(payouts),
        },
        "status_counts": clean["status"].value_counts().to_dict(),
        "injected_problems": messy_counts,
        "runtime_seconds": round(time.perf_counter() - t0, 1),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic treasury data.")
    parser.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    parser.add_argument("--start-date", type=date.fromisoformat)
    parser.add_argument("--end-date", type=date.fromisoformat)
    parser.add_argument("--out-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    start, end = default_window(args.end_date)
    start = args.start_date or start
    log.info("Generating %s to %s with seed %s", start, end, args.seed)
    manifest = run(args.seed, start, end, args.out_dir)
    log.info("Done:\n%s", json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
