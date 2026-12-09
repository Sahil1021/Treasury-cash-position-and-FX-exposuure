"""Build the merchant reference table."""

from __future__ import annotations

import numpy as np
import pandas as pd
from faker import Faker

from generator import config

# Home currencies are weighted towards GBP and EUR, as for a UK-based payments company.
_HOME_CURRENCY_WEIGHTS = {
    "GBP": 0.35,
    "EUR": 0.25,
    "USD": 0.15,
    "JPY": 0.05,
    "AUD": 0.05,
    "CAD": 0.05,
    "CHF": 0.05,
    "SEK": 0.05,
}
_COUNTRY_BY_CURRENCY = {
    "GBP": "GB",
    "EUR": "DE",
    "USD": "US",
    "JPY": "JP",
    "AUD": "AU",
    "CAD": "CA",
    "CHF": "CH",
    "SEK": "SE",
}


def build_merchants(seed: int = config.DEFAULT_SEED) -> pd.DataFrame:
    """Return one row per merchant with sector, home currency, size weight and payout schedule."""
    rng = np.random.default_rng(seed)
    fake = Faker("en_GB")
    fake.seed_instance(seed)

    n = config.N_MERCHANTS
    # Every sector gets 4 merchants, so each one is represented.
    sectors = [config.SECTORS[i % len(config.SECTORS)] for i in range(n)]
    currencies = list(_HOME_CURRENCY_WEIGHTS)
    home = rng.choice(currencies, size=n, p=list(_HOME_CURRENCY_WEIGHTS.values()))
    # Make sure all 8 currencies appear as a home currency at least once.
    home[: len(currencies)] = rng.permutation(currencies)

    # Pareto-shaped volume share: a few large merchants and a long tail.
    weight = rng.pareto(1.5, size=n) + 1.0
    volume_share = weight / weight.sum()

    weekly = rng.random(n) < config.WEEKLY_PAYOUT_SHARE
    onboarded = pd.Timestamp("2022-01-01") + pd.to_timedelta(rng.integers(0, 900, size=n), "D")

    names = []
    seen: set[str] = set()
    while len(names) < n:
        name = fake.company()
        if name not in seen:
            seen.add(name)
            names.append(name)

    return pd.DataFrame(
        {
            "merchant_id": [f"mer_{i + 1:03d}" for i in range(n)],
            "merchant_name": names,
            "sector": sectors,
            "home_currency": home,
            "country_code": [_COUNTRY_BY_CURRENCY[c] for c in home],
            "volume_share": volume_share.round(6),
            "payout_schedule": np.where(weekly, "weekly", "daily"),
            "onboarded_at": onboarded.date,
        }
    )
