from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from generator import config
from generator.payments import (
    PAYMENT_COLUMNS,
    apply_as_of,
    black_friday,
    day_factor,
    generate_day,
    inject_messy_records,
)

from .conftest import END, SEED

# --- Volume shape ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("year", "expected"),
    [(2024, date(2024, 11, 29)), (2025, date(2025, 11, 28)), (2026, date(2026, 11, 27))],
)
def test_black_friday_dates(year, expected):
    assert black_friday(year) == expected


def test_black_friday_is_the_busiest_day_factor():
    bf = black_friday(2025)
    previous_friday = bf - timedelta(days=7)
    assert day_factor(bf) > 2 * day_factor(previous_friday)


def test_month_end_lifts_volume():
    # 2025-09-30 and 2025-09-16 are both Tuesdays.
    assert day_factor(date(2025, 9, 30)) > day_factor(date(2025, 9, 16))


def test_christmas_day_is_quiet():
    assert day_factor(date(2025, 12, 25)) < day_factor(date(2025, 12, 18))


def test_peaks_show_up_in_generated_volume(payments):
    daily = payments.groupby(payments["created_at"].dt.date).size()
    assert daily.idxmax() == black_friday(2025)
    assert daily[date(2025, 12, 25)] < daily.median()


# --- Determinism -------------------------------------------------------------------------


def test_a_day_is_reproducible(merchants):
    a = generate_day(date(2025, 3, 3), merchants, SEED)
    b = generate_day(date(2025, 3, 3), merchants, SEED)
    for col in PAYMENT_COLUMNS:
        np.testing.assert_array_equal(a[col], b[col])


def test_different_days_are_different(merchants):
    a = generate_day(date(2025, 3, 3), merchants, SEED)
    b = generate_day(date(2025, 3, 4), merchants, SEED)
    assert set(a["payment_id"]).isdisjoint(b["payment_id"])


# --- Field rules -------------------------------------------------------------------------


def test_schema(payments):
    assert list(payments.columns) == PAYMENT_COLUMNS


def test_clean_data_has_unique_ids_and_valid_values(payments):
    assert payments["payment_id"].is_unique
    assert (payments["amount"] > 0).all()
    assert payments["currency"].isin(config.CURRENCIES).all()
    assert payments["payment_method"].isin(config.PAYMENT_METHODS).all()
    assert payments["status"].isin(["captured", "refunded", "charged_back", "failed"]).all()


def test_all_eight_currencies_present(payments):
    assert set(payments["currency"]) == set(config.CURRENCIES)


def test_jpy_amounts_use_zero_minor_units(payments):
    # Within one merchant, the same ticket in JPY should be ~190 yen per pound. If yen were
    # wrongly stored with 2 decimals, the ratio would be ~19,000 instead.
    medians = (
        payments[payments["currency"].isin(["JPY", "GBP"])]
        .groupby(["merchant_id", "currency"])["amount"]
        .median()
        .unstack()
    )
    ratio = (medians["JPY"] / (medians["GBP"] / 100)).median()
    assert 120 < ratio < 300


def test_failed_payments_never_settle_and_pay_no_fee(payments):
    failed = payments[payments["status"] == "failed"]
    assert failed["settlement_date"].isna().all()
    assert (failed["fee_amount"] == 0).all()


def test_fees_are_positive_and_smaller_than_amount(payments):
    ok = payments[payments["status"] != "failed"]
    assert (ok["fee_amount"] > 0).all()
    assert (ok["fee_amount"] < ok["amount"]).all()


def test_settlement_is_after_creation_and_within_sla(payments):
    settled = payments.dropna(subset=["settlement_date"])
    created = settled["created_at"].dt.normalize()
    assert (settled["settlement_date"] > created).all()

    business_days = np.busday_count(
        created.to_numpy().astype("datetime64[D]"),
        settled["settlement_date"].to_numpy().astype("datetime64[D]"),
    )
    assert business_days.max() <= config.SETTLEMENT_MAX_DAYS + config.LATE_SETTLEMENT_EXTRA_DAYS[1]
    on_time = (business_days <= config.SETTLEMENT_MAX_DAYS).mean()
    assert on_time > 0.9


def test_status_rates_are_close_to_targets(payments):
    rates = payments["status"].value_counts(normalize=True)
    assert rates["failed"] == pytest.approx(config.STATUS_PROBS["failed"], abs=0.005)
    # Some refunds and chargebacks are still in the future at the as-of date, so they are lower.
    assert 0.01 < rates["refunded"] <= config.STATUS_PROBS["refunded"] + 0.003
    assert 0 < rates["charged_back"] <= config.STATUS_PROBS["charged_back"] + 0.002


def test_refunds_happen_after_creation(payments):
    reversed_ = payments[payments["status"].isin(["refunded", "charged_back"])]
    assert (reversed_["updated_at"] > reversed_["created_at"]).all()


# --- As-of rule --------------------------------------------------------------------------


def test_nothing_after_the_as_of_date(payments):
    cutoff = pd.Timestamp(END + timedelta(days=1))
    assert (payments["created_at"] < cutoff).all()
    assert (payments["settlement_date"].dropna() <= pd.Timestamp(END)).all()
    reversed_ = payments[payments["status"].isin(["refunded", "charged_back"])]
    assert (reversed_["updated_at"] < cutoff).all()


def test_recent_payments_are_unsettled(payments):
    last_day = payments[payments["created_at"].dt.date == END]
    assert last_day["settlement_date"].isna().all()


def test_as_of_turns_future_refunds_back_into_captures():
    df = pd.DataFrame(
        {
            "payment_id": ["p1"],
            "created_at": [pd.Timestamp("2025-01-01 10:00")],
            "updated_at": [pd.Timestamp("2025-01-10 10:00")],
            "status": ["refunded"],
            "settlement_date": [pd.Timestamp("2025-01-03")],
        }
    )
    out = apply_as_of(df, date(2025, 1, 5))
    assert out.loc[0, "status"] == "captured"
    assert out.loc[0, "updated_at"] == out.loc[0, "created_at"]


# --- Messy records -----------------------------------------------------------------------


def test_messy_records_are_injected_and_counted(payments):
    messy, counts = inject_messy_records(payments)
    assert len(messy) == len(payments) + counts["duplicate_ids"]
    assert messy["payment_id"].duplicated().sum() == counts["duplicate_ids"]
    assert messy["currency"].isna().sum() == counts["null_currencies"]
    assert (messy["amount"] < 0).sum() == counts["negative_amounts"]
    assert all(v > 0 for v in counts.values())


def test_messy_injection_is_deterministic_and_leaves_input_alone(payments):
    before = payments.copy()
    a, _ = inject_messy_records(payments)
    b, _ = inject_messy_records(payments)
    assert a.equals(b)
    assert payments.equals(before)


def test_duplicates_are_later_copies(payments):
    messy, _ = inject_messy_records(payments)
    dupes = messy[messy["payment_id"].duplicated(keep=False)]
    spread = dupes.groupby("payment_id")["updated_at"].agg(lambda s: s.max() - s.min())
    assert (spread == pd.Timedelta(minutes=5)).all()
