"""Generate synthetic multi-currency payments.

Design choices worth knowing:
- Each calendar day gets its own random stream, seeded from (seed, day). A given day always
  produces the same payments, no matter how wide the generated window is, so the daily
  pipeline can extend history without rewriting the past.
- Amounts are integers in minor units (pence, cents, yen), as a real ledger stores them.
- The data is generated "as of" an end date: anything that would happen after that date
  (a future refund, a settlement still in flight) is not visible yet.
- Messy records are injected last, on top of a clean dataset, so the clean truth is known.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from generator import config

PAYMENT_COLUMNS = [
    "payment_id",
    "merchant_id",
    "created_at",
    "updated_at",
    "amount",
    "currency",
    "payment_method",
    "status",
    "settlement_date",
    "fee_amount",
]

# --- Volume shape ------------------------------------------------------------------------


def black_friday(year: int) -> date:
    """Black Friday is the day after the fourth Thursday of November."""
    nov_first = date(year, 11, 1)
    first_thursday = 1 + (3 - nov_first.weekday()) % 7
    return date(year, 11, first_thursday + 21 + 1)


def day_factor(day: date) -> float:
    """Multiplier on the base daily volume for weekday, month-end and holiday peaks."""
    factor = config.WEEKDAY_FACTOR[day.weekday()]

    next_month = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    if (next_month - day).days <= config.MONTH_END_DAYS:
        factor *= config.MONTH_END_FACTOR

    bf = black_friday(day.year)
    if day == bf:
        factor *= config.BLACK_FRIDAY_FACTOR
    elif bf < day <= bf + timedelta(days=3):
        factor *= config.CYBER_WEEKEND_FACTOR

    if day.month == 12:
        if day.day == 25:
            factor *= config.CHRISTMAS_DAY_FACTOR
        elif day.day <= 23:
            factor *= config.CHRISTMAS_RUN_UP_FACTOR

    anchor = date.fromisoformat(config.GROWTH_ANCHOR)
    factor *= (1 + config.ANNUAL_GROWTH) ** ((day - anchor).days / 365.25)
    return factor


# --- One day of clean payments -----------------------------------------------------------


def _day_rng(seed: int, day: date) -> np.random.Generator:
    return np.random.default_rng([seed, day.toordinal()])


def generate_day(day: date, merchants: pd.DataFrame, seed: int) -> dict[str, np.ndarray]:
    """Generate the clean payments created on one UTC calendar day, as column arrays."""
    rng = _day_rng(seed, day)
    base = config.BASE_DAILY_PAYMENTS * day_factor(day)

    expected = (
        base
        * merchants["volume_share"].to_numpy()
        * np.array([config.SECTOR_MONTH_FACTOR[s][day.month - 1] for s in merchants["sector"]])
    )
    counts = rng.poisson(expected)
    n = int(counts.sum())

    idx = np.repeat(np.arange(len(merchants)), counts)
    merchant_id = merchants["merchant_id"].to_numpy()[idx]
    sector = merchants["sector"].to_numpy()[idx]
    home = merchants["home_currency"].to_numpy()[idx]

    # Currency: mostly the merchant's home currency, otherwise any of the other seven.
    currencies = np.array(config.CURRENCIES)
    other = currencies[rng.integers(0, len(currencies), size=n)]
    currency = np.where(rng.random(n) < config.HOME_CURRENCY_SHARE, home, other)

    # Ticket size: lognormal in GBP terms, then expressed in the payment currency.
    median = np.array([config.TICKET_GBP[s][0] for s in sector])
    sigma = np.array([config.TICKET_GBP[s][1] for s in sector])
    ticket_gbp = rng.lognormal(np.log(median), sigma)
    per_gbp = np.array([config.APPROX_PER_GBP[c] for c in currency])
    exponent = np.array([config.MINOR_UNIT_EXPONENT[c] for c in currency])
    amount = np.maximum(np.round(ticket_gbp * per_gbp * 10.0**exponent), 1).astype(np.int64)

    # Payment method by sector mix.
    u = rng.random(n)
    mix = np.array([config.METHOD_MIX[s] for s in sector])
    method_idx = (u[:, None] > np.cumsum(mix, axis=1)).sum(axis=1)
    payment_method = np.array(config.PAYMENT_METHODS)[np.minimum(method_idx, 2)]

    # Creation time within the day, weighted towards daytime and evening hours.
    hour_p = np.array(config.HOUR_WEIGHTS) / sum(config.HOUR_WEIGHTS)
    hours = rng.choice(24, size=n, p=hour_p)
    seconds = hours * 3600 + rng.integers(0, 3600, size=n)
    created_at = np.datetime64(day, "s") + seconds.astype("timedelta64[s]")
    order = np.argsort(created_at, kind="stable")

    # Final status.
    u = rng.random(n)
    p = config.STATUS_PROBS
    status = np.full(n, "captured", dtype=object)
    status[u < p["failed"]] = "failed"
    status[(u >= p["failed"]) & (u < p["failed"] + p["refunded"])] = "refunded"
    cb_lo = p["failed"] + p["refunded"]
    status[(u >= cb_lo) & (u < cb_lo + p["charged_back"])] = "charged_back"
    failed = status == "failed"

    # Fees: percentage plus a fixed fee converted to the payment currency. Failed = no fee.
    pct = np.array([config.FEE_RULES[m][0] for m in payment_method])
    fixed_pence = np.array([config.FEE_RULES[m][1] for m in payment_method])
    fixed = fixed_pence / 100 * per_gbp * 10.0**exponent
    fee_amount = np.where(failed, 0, np.round(amount * pct + fixed)).astype(np.int64)

    # Settlement: business days after creation (T+1..T+3), sometimes late.
    lag = np.array(
        [
            min(
                config.SETTLEMENT_BASE_DAYS[m] + config.SETTLEMENT_CURRENCY_EXTRA_DAYS[c],
                config.SETTLEMENT_MAX_DAYS,
            )
            for m, c in zip(payment_method, currency, strict=True)
        ]
    )
    late = rng.random(n) < config.LATE_SETTLEMENT_PROB
    lo, hi = config.LATE_SETTLEMENT_EXTRA_DAYS
    lag = lag + np.where(late, rng.integers(lo, hi + 1, size=n), 0)
    created_day = created_at.astype("datetime64[D]")
    settlement_date = np.busday_offset(created_day, lag, roll="forward").astype("datetime64[D]")
    settlement_date = np.where(failed, np.datetime64("NaT"), settlement_date)

    # Last status change: refunds and chargebacks happen days or weeks after creation.
    delay_days = np.zeros(n, dtype=np.int64)
    refunded = status == "refunded"
    charged_back = status == "charged_back"
    delay_days[refunded] = rng.integers(
        config.REFUND_DELAY_DAYS[0], config.REFUND_DELAY_DAYS[1] + 1, size=int(refunded.sum())
    )
    delay_days[charged_back] = rng.integers(
        config.CHARGEBACK_DELAY_DAYS[0],
        config.CHARGEBACK_DELAY_DAYS[1] + 1,
        size=int(charged_back.sum()),
    )
    delay_seconds = delay_days * 86_400 + np.where(
        refunded | charged_back, rng.integers(0, 86_400, size=n), 0
    )
    delay_seconds = np.where(failed, rng.integers(1, 30, size=n), delay_seconds)
    updated_at = created_at + delay_seconds.astype("timedelta64[s]")

    ids = rng.integers(0, 2**62, size=n, dtype=np.int64)
    payment_id = np.array([f"pay_{x:016x}" for x in ids])

    cols = {
        "payment_id": payment_id,
        "merchant_id": merchant_id,
        "created_at": created_at,
        "updated_at": updated_at,
        "amount": amount,
        "currency": currency,
        "payment_method": payment_method,
        "status": status,
        "settlement_date": settlement_date,
        "fee_amount": fee_amount,
    }
    return {k: v[order] for k, v in cols.items()}


# --- Whole window ------------------------------------------------------------------------


def apply_as_of(df: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """Hide events that would only happen after the as-of date (end of that UTC day)."""
    df = df[df["created_at"] < pd.Timestamp(as_of + timedelta(days=1))].copy()
    cutoff = pd.Timestamp(as_of + timedelta(days=1))

    future_reversal = df["status"].isin(["refunded", "charged_back"]) & (df["updated_at"] >= cutoff)
    df.loc[future_reversal, "status"] = "captured"
    df.loc[future_reversal, "updated_at"] = df.loc[future_reversal, "created_at"]

    df.loc[df["settlement_date"] > pd.Timestamp(as_of), "settlement_date"] = pd.NaT
    return df


def generate_payments(
    merchants: pd.DataFrame, start: date, end: date, seed: int = config.DEFAULT_SEED
) -> pd.DataFrame:
    """Generate clean payments created between start and end (inclusive), as of end."""
    parts: dict[str, list[np.ndarray]] = {c: [] for c in PAYMENT_COLUMNS}
    day = start
    while day <= end:
        for col, values in generate_day(day, merchants, seed).items():
            parts[col].append(values)
        day += timedelta(days=1)

    df = pd.DataFrame({c: np.concatenate(v) for c, v in parts.items()})
    df["settlement_date"] = pd.to_datetime(df["settlement_date"])
    return apply_as_of(df, end).reset_index(drop=True)


# --- Messy records -----------------------------------------------------------------------


def _pick(payment_id: pd.Series, rate: float, key: str) -> np.ndarray:
    """Deterministically pick about `rate` of rows by hashing the payment id."""
    h = pd.util.hash_pandas_object(payment_id, index=False, hash_key=key).to_numpy()
    return (h % 1_000_000) < rate * 1_000_000


def inject_messy_records(clean: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Add duplicate ids, null currencies and negative amounts that the warehouse must handle.

    Returns the messy dataframe and a count of each injected problem.
    """
    df = clean.copy()
    ids = df["payment_id"]

    null_ccy = _pick(ids, config.NULL_CURRENCY_RATE, "null-currency-01")
    negative = _pick(ids, config.NEGATIVE_AMOUNT_RATE, "negative-amt-001") & ~null_ccy
    duplicate = _pick(ids, config.DUPLICATE_RATE, "duplicate-ids-01")

    df["currency"] = df["currency"].astype(object)
    df.loc[null_ccy, "currency"] = None
    df.loc[negative, "amount"] = -df.loc[negative, "amount"]

    # Duplicates simulate a webhook delivered twice: same id, re-sent a few minutes later.
    dupes = df[duplicate].copy()
    dupes["updated_at"] = dupes["updated_at"] + pd.Timedelta(minutes=5)
    df = pd.concat([df, dupes], ignore_index=True)
    df = df.sort_values(["created_at", "payment_id"], kind="stable").reset_index(drop=True)

    counts = {
        "duplicate_ids": int(duplicate.sum()),
        "null_currencies": int(null_ccy.sum()),
        "negative_amounts": int(negative.sum()),
    }
    return df, counts
