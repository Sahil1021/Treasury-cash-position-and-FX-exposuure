from datetime import date

import pandas as pd
import pytest

from generator.payouts import generate_payouts, merchant_daily_net_flows

from .conftest import END, START

MERCHANTS = pd.DataFrame(
    {"merchant_id": ["m_daily", "m_weekly"], "payout_schedule": ["daily", "weekly"]}
)


def _payment(merchant, amount, fee, settled, status="captured", updated=None, currency="GBP"):
    created = pd.Timestamp(settled) - pd.Timedelta(days=2)
    return {
        "payment_id": f"p_{merchant}_{settled}_{amount}",
        "merchant_id": merchant,
        "created_at": created,
        "updated_at": pd.Timestamp(updated) if updated else created,
        "amount": amount,
        "currency": currency,
        "status": status,
        "settlement_date": pd.Timestamp(settled) if settled else pd.NaT,
        "fee_amount": fee,
    }


def test_daily_merchant_is_paid_amount_minus_fee_next_day():
    payments = pd.DataFrame([_payment("m_daily", 10_000, 150, "2025-03-04")])
    out = generate_payouts(payments, MERCHANTS, date(2025, 3, 1), date(2025, 3, 10))
    assert len(out) == 1
    row = out.iloc[0]
    assert row["amount"] == 9_850
    assert row["payout_date"] == date(2025, 3, 5)
    assert row["period_end"] < row["payout_date"]


def test_refund_is_netted_off_the_next_payout():
    payments = pd.DataFrame(
        [
            _payment("m_daily", 10_000, 100, "2025-03-04"),
            _payment("m_daily", 4_000, 50, "2025-03-04", "refunded", "2025-03-06 12:00"),
            _payment("m_daily", 3_000, 30, "2025-03-06"),
        ]
    )
    out = generate_payouts(payments, MERCHANTS, date(2025, 3, 1), date(2025, 3, 10))
    by_date = out.set_index("payout_date")["amount"]
    assert by_date[date(2025, 3, 5)] == (10_000 - 100) + (4_000 - 50)
    # 6 Mar nets to (3,000 - 30) - 4,000 = -1,030, so nothing more is paid in the window.
    assert len(out) == 1


def test_negative_balance_is_carried_forward_not_paid():
    payments = pd.DataFrame(
        [
            _payment("m_daily", 5_000, 0, "2025-03-03", "charged_back", "2025-03-05 09:00"),
            _payment("m_daily", 2_000, 0, "2025-03-06"),
            _payment("m_daily", 9_000, 0, "2025-03-07"),
        ]
    )
    out = generate_payouts(payments, MERCHANTS, date(2025, 3, 1), date(2025, 3, 10))
    assert (out["amount"] > 0).all()
    by_date = out.set_index("payout_date")["amount"]
    # 3 Mar: +5,000 paid on 4 Mar. 5 Mar: -5,000. 6 Mar: +2,000 -> still -3,000, so no payout.
    assert by_date[date(2025, 3, 4)] == 5_000
    assert date(2025, 3, 6) not in by_date and date(2025, 3, 7) not in by_date
    assert by_date[date(2025, 3, 8)] == 9_000 - 3_000


def test_weekly_merchant_is_only_paid_on_mondays():
    payments = pd.DataFrame(
        [
            _payment("m_weekly", 1_000, 10, "2025-03-04"),
            _payment("m_weekly", 2_000, 20, "2025-03-06"),
        ]
    )
    out = generate_payouts(payments, MERCHANTS, date(2025, 3, 1), date(2025, 3, 16))
    assert len(out) == 1
    assert out.iloc[0]["payout_date"] == date(2025, 3, 10)  # a Monday
    assert out.iloc[0]["amount"] == 2_970


def test_payouts_never_exceed_what_merchants_are_owed(payments, merchants):
    out = generate_payouts(payments, merchants, START, END)
    assert out["payout_id"].is_unique
    assert (out["amount"] > 0).all()
    owed = merchant_daily_net_flows(payments)["net"].sum()
    assert 0 < out["amount"].sum() <= owed
    assert pd.to_datetime(out["payout_date"]).max() <= pd.Timestamp(END)


@pytest.mark.parametrize("schedule", ["daily", "weekly"])
def test_payout_ids_follow_merchant_currency_date(schedule):
    merchants = pd.DataFrame({"merchant_id": ["m"], "payout_schedule": [schedule]})
    payments = pd.DataFrame([_payment("m", 1_000, 10, "2025-03-04", currency="EUR")])
    out = generate_payouts(payments, merchants, date(2025, 3, 1), date(2025, 3, 16))
    assert out.iloc[0]["payout_id"].startswith("po_m_EUR_")
