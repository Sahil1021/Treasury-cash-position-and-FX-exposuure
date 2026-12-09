from datetime import date

import pytest

from generator.merchants import build_merchants
from generator.payments import generate_payments

SEED = 7
START = date(2025, 10, 1)
END = date(2025, 12, 31)


@pytest.fixture(scope="session")
def merchants():
    return build_merchants(SEED)


@pytest.fixture(scope="session")
def payments(merchants):
    """Three months of clean payments, including Black Friday and Christmas."""
    return generate_payments(merchants, START, END, SEED)
