from datetime import date

import pytest

from generator.fx_rates import fetch_rates, parse_timeseries

SAMPLE = {
    "amount": 1.0,
    "base": "EUR",
    "start_date": "2024-12-30",
    "end_date": "2025-01-03",
    "rates": {
        "2024-12-30": {"GBP": 0.8295, "USD": 1.0444},
        "2024-12-31": {"GBP": 0.82918, "USD": 1.0389},
        "2025-01-02": {"GBP": 0.83118, "USD": 1.0321},
    },
}


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class FakeSession:
    """Answers each request with the sample rates that fall inside the requested range."""

    def __init__(self, rates=None):
        self.calls = []
        self.rates = rates or SAMPLE["rates"]

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        start, end = url.rsplit("/", 1)[1].split("..")
        symbols = params["symbols"].split(",")
        rates = {
            d: {q: r for q, r in quotes.items() if q in symbols}
            for d, quotes in self.rates.items()
            if start <= d <= end
        }
        return FakeResponse({"base": params["base"], "rates": rates})


def test_parse_timeseries_gives_one_row_per_date_and_currency():
    df = parse_timeseries(SAMPLE)
    assert list(df.columns) == ["rate_date", "base_currency", "quote_currency", "rate"]
    assert len(df) == 6
    assert (df["base_currency"] == "EUR").all()
    gbp = df[(df["rate_date"] == date(2025, 1, 2)) & (df["quote_currency"] == "GBP")]
    assert gbp["rate"].item() == 0.83118


def test_holidays_are_not_invented():
    df = parse_timeseries(SAMPLE)
    assert date(2025, 1, 1) not in set(df["rate_date"])


def test_fetch_splits_requests_by_calendar_year():
    session = FakeSession()
    df = fetch_rates(date(2024, 12, 30), date(2025, 1, 3), ["GBP", "USD"], session=session)
    assert [c[0].rsplit("/", 1)[1] for c in session.calls] == [
        "2024-12-30..2024-12-31",
        "2025-01-01..2025-01-03",
    ]
    assert len(df) == 6


def test_fetch_never_asks_for_the_base_currency():
    session = FakeSession()
    fetch_rates(date(2024, 12, 30), date(2024, 12, 31), ["EUR", "GBP", "USD"], session=session)
    assert session.calls[0][1] == {"base": "EUR", "symbols": "GBP,USD"}


def test_fetch_fails_loudly_when_a_currency_is_missing():
    with pytest.raises(RuntimeError, match="SEK"):
        fetch_rates(date(2024, 12, 30), date(2024, 12, 31), ["GBP", "SEK"], session=FakeSession())


def test_fetch_rejects_reversed_dates():
    with pytest.raises(ValueError):
        fetch_rates(date(2025, 1, 2), date(2025, 1, 1), ["GBP"], session=FakeSession())
