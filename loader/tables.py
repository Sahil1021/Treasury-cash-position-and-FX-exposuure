"""Raw table definitions: which CSV feeds which table, and the column types.

Types are declared explicitly instead of letting the warehouse guess them. Auto-detection
reads a sample of rows, so a column that is empty in the sample (settlement_date for recent
payments, or a currency that is null) can be guessed wrongly and fail the load later.

The raw layer keeps every row, including duplicates, nulls and negative amounts. Cleaning
is the job of the dbt staging models, where every rule is tested and documented.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # one of STRING, INT64, FLOAT64, DATE, TIMESTAMP
    nullable: bool = True


@dataclass(frozen=True)
class RawTable:
    name: str
    csv_file: str
    columns: tuple[Column, ...]

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


# Added by the loader to every row: when the batch landed in the warehouse.
LOADED_AT = Column("_loaded_at", "TIMESTAMP", nullable=False)

RAW_TABLES: dict[str, RawTable] = {
    t.name: t
    for t in [
        RawTable(
            "payments",
            "payments.csv",
            (
                Column("payment_id", "STRING", nullable=False),
                Column("merchant_id", "STRING", nullable=False),
                Column("created_at", "TIMESTAMP", nullable=False),
                Column("updated_at", "TIMESTAMP", nullable=False),
                Column("amount", "INT64", nullable=False),
                Column("currency", "STRING"),  # nullable on purpose: messy records
                Column("payment_method", "STRING", nullable=False),
                Column("status", "STRING", nullable=False),
                Column("settlement_date", "DATE"),
                Column("fee_amount", "INT64", nullable=False),
            ),
        ),
        RawTable(
            "merchants",
            "merchants.csv",
            (
                Column("merchant_id", "STRING", nullable=False),
                Column("merchant_name", "STRING", nullable=False),
                Column("sector", "STRING", nullable=False),
                Column("home_currency", "STRING", nullable=False),
                Column("country_code", "STRING", nullable=False),
                Column("volume_share", "FLOAT64", nullable=False),
                Column("payout_schedule", "STRING", nullable=False),
                Column("onboarded_at", "DATE", nullable=False),
            ),
        ),
        RawTable(
            "payouts",
            "payouts.csv",
            (
                Column("payout_id", "STRING", nullable=False),
                Column("merchant_id", "STRING", nullable=False),
                Column("currency", "STRING", nullable=False),
                Column("payout_date", "DATE", nullable=False),
                Column("amount", "INT64", nullable=False),
                Column("period_start", "DATE", nullable=False),
                Column("period_end", "DATE", nullable=False),
                Column("status", "STRING", nullable=False),
            ),
        ),
        RawTable(
            "fx_rates",
            "fx_rates.csv",
            (
                Column("rate_date", "DATE", nullable=False),
                Column("base_currency", "STRING", nullable=False),
                Column("quote_currency", "STRING", nullable=False),
                Column("rate", "FLOAT64", nullable=False),
            ),
        ),
    ]
}
