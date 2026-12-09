"""Derive merchant payouts from clean payments.

Money flow for one merchant, in the payment currency:
- When a payment settles, we receive the gross amount and owe the merchant (amount - fee).
- When a payment is refunded or charged back, we send the amount back, and the merchant owes
  us that amount, so it is netted off their next payout.

A payout on day D pays the merchant's balance from flows dated before D. Daily merchants are
paid every day, weekly merchants every Monday. A negative balance is carried forward rather
than collected, which is how most acquirers handle it.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

PAYOUT_COLUMNS = [
    "payout_id",
    "merchant_id",
    "currency",
    "payout_date",
    "amount",
    "period_start",
    "period_end",
    "status",
]


def merchant_daily_net_flows(payments: pd.DataFrame) -> pd.DataFrame:
    """Net amount owed to each merchant per currency and day (minor units)."""
    settled = payments[payments["settlement_date"].notna() & (payments["status"] != "failed")]
    credits = pd.DataFrame(
        {
            "merchant_id": settled["merchant_id"],
            "currency": settled["currency"],
            "flow_date": settled["settlement_date"].dt.date,
            "net": settled["amount"] - settled["fee_amount"],
        }
    )

    reversed_ = payments[payments["status"].isin(["refunded", "charged_back"])]
    debits = pd.DataFrame(
        {
            "merchant_id": reversed_["merchant_id"],
            "currency": reversed_["currency"],
            "flow_date": reversed_["updated_at"].dt.date,
            "net": -reversed_["amount"],
        }
    )

    flows = pd.concat([credits, debits], ignore_index=True)
    return flows.groupby(["merchant_id", "currency", "flow_date"], as_index=False)["net"].sum()


def generate_payouts(
    payments: pd.DataFrame, merchants: pd.DataFrame, start: date, end: date
) -> pd.DataFrame:
    """Build the payouts table for payout dates between start and end (inclusive)."""
    flows = merchant_daily_net_flows(payments)
    schedule = merchants.set_index("merchant_id")["payout_schedule"].to_dict()

    rows = []
    for (merchant_id, currency), grp in flows.groupby(["merchant_id", "currency"]):
        by_day = grp.set_index("flow_date")["net"].to_dict()
        weekly = schedule[merchant_id] == "weekly"
        balance = 0
        period_start = start
        day = start
        while day <= end:
            is_payout_day = (not weekly) or day.weekday() == 0
            if is_payout_day and day > start and balance > 0:
                rows.append(
                    {
                        "payout_id": f"po_{merchant_id}_{currency}_{day:%Y%m%d}",
                        "merchant_id": merchant_id,
                        "currency": currency,
                        "payout_date": day,
                        "amount": int(balance),
                        "period_start": period_start,
                        "period_end": day - timedelta(days=1),
                        "status": "paid",
                    }
                )
                balance = 0
                period_start = day
            balance += by_day.get(day, 0)
            day += timedelta(days=1)

    payouts = pd.DataFrame(rows, columns=PAYOUT_COLUMNS)
    return payouts.sort_values(["payout_date", "merchant_id", "currency"]).reset_index(drop=True)
