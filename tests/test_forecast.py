from datetime import date

import numpy as np
import pandas as pd
import pytest

from forecast.cash_forecast import (
    backtest,
    black_friday,
    build_holidays,
    forecast_position,
    mape,
    seasonal_naive_position,
)


@pytest.fixture(scope="module")
def series():
    """Ten weeks of a weekly-patterned flow around a position of about 1,000,000."""
    rng = np.random.default_rng(0)
    ds = pd.date_range("2025-01-06", periods=70, freq="D")
    weekly = np.array([50, 40, 30, 20, 10, -80, -70], float) * 1_000
    y = np.tile(weekly, 10) + rng.normal(0, 2_000, 70)
    position = 1_000_000 + np.cumsum(y)
    return pd.DataFrame({"ds": ds, "y": y, "position": position})


def test_mape_known_value():
    assert mape(np.array([100, 200]), np.array([110, 180])) == pytest.approx(10.0)


def test_mape_rejects_zero_actuals():
    with pytest.raises(ValueError):
        mape(np.array([0, 1]), np.array([1, 1]))


def test_black_friday_matches_generator():
    assert black_friday(2025) == date(2025, 11, 28)
    assert black_friday(2026) == date(2026, 11, 27)


def test_holidays_cover_every_year_and_month_end():
    h = build_holidays(2025, 2026)
    assert set(h["holiday"]) == {"black_friday", "christmas", "month_end"}
    assert (h["holiday"] == "month_end").sum() == 24
    assert (h["upper_window"] >= 0).all() and (h["lower_window"] <= 0).all()


def test_seasonal_naive_repeats_last_week(series):
    out = seasonal_naive_position(series, 14)
    expected_first = series["position"].iloc[-1] + series["y"].iloc[-7]
    assert out[0] == pytest.approx(expected_first)
    assert len(out) == 14


def test_forecast_shape_and_band(series):
    fc = forecast_position(series, 14)
    assert len(fc) == 14
    assert list(fc["horizon_day"]) == list(range(1, 15))
    assert fc["ds"].iloc[0] == series["ds"].iloc[-1] + pd.Timedelta(days=1)
    assert (fc["cash_position_gbp_lower"] <= fc["cash_position_gbp"]).all()
    assert (fc["cash_position_gbp"] <= fc["cash_position_gbp_upper"]).all()
    width = fc["cash_position_gbp_upper"] - fc["cash_position_gbp_lower"]
    assert width.iloc[-1] > width.iloc[0]  # uncertainty grows with the horizon


def test_forecast_learns_the_weekly_pattern(series):
    fc = forecast_position(series, 7)
    weekday_flow = dict(zip(fc["ds"].dt.day_of_week, fc["net_flow_gbp"], strict=True))
    assert weekday_flow[0] > 0 > weekday_flow[5]  # Mondays in, Saturdays out


def test_backtest_never_trains_on_the_future(series):
    bt = backtest(series, horizon=7, folds=2)
    assert len(bt.detail) == 14
    for cutoff, fold in bt.detail.groupby("cutoff_date"):
        assert (fold["ds"] > cutoff).all()
    assert bt.mape_prophet < 5
    assert 0 <= bt.coverage <= 1
