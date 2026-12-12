"""14-day cash forecast with Prophet.

What it does:
1. Reads the daily GBP net cash flow (all currencies combined) from fct_daily_cash_position.
2. Trains Prophet on that flow. Weekly seasonality (no settlements at weekends, payouts every
   day) and named peak days (Black Friday, Christmas, month-end) are the patterns it learns.
   Yearly seasonality is only switched on with at least two years of history: with less,
   Prophet cannot tell a yearly cycle from the trend, and the named peaks already capture
   the seasonal spikes that matter.
3. Projects the cash position: today's closing balance plus the cumulative forecast flows.
   The band comes from Prophet's simulated paths, summed day by day, so the uncertainty
   widens with the horizon as it should.
4. Backtests the same procedure on held-out data: for several cut-off dates it trains on
   everything before the cut-off, forecasts the next 14 days and compares with what happened.

Why MAPE is measured on the cash position, not the flow: the daily net flow swings between
large inflows and outflows and is negative on about two thirds of days, so percentage errors
on it are undefined near zero and meaningless. The position is what treasury plans against
and is always well above zero, so its MAPE is a fair, readable accuracy number.

Usage:
    python -m forecast.cash_forecast              # backtest, forecast, write to BigQuery
    python -m forecast.cash_forecast --dry-run    # backtest and forecast, no writes
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger("forecast")

HORIZON_DAYS = 14
BACKTEST_FOLDS = 8
INTERVAL_WIDTH = 0.80
# The first days of history are a warm-up: the balance starts at zero and payouts lag
# settlements, so those flows are not representative.
WARM_UP_DAYS = 14


# --- Data --------------------------------------------------------------------------------


def load_daily_series(client, project: str, dataset: str) -> pd.DataFrame:
    """Daily GBP net flow and closing position across all currencies: columns ds, y, position."""
    sql = f"""
        select
            position_date as ds,
            sum(net_movement_gbp) as y,
            sum(closing_balance_gbp) as position
        from `{project}.{dataset}.fct_daily_cash_position`
        group by 1
        order by 1
    """
    df = client.query(sql).to_dataframe(create_bqstorage_client=False)
    df["ds"] = pd.to_datetime(df["ds"])
    df[["y", "position"]] = df[["y", "position"]].astype(float)
    return df


# --- Calendar effects --------------------------------------------------------------------


def black_friday(year: int) -> date:
    nov_first = date(year, 11, 1)
    return date(year, 11, 1 + (3 - nov_first.weekday()) % 7 + 22)


def build_holidays(first_year: int, last_year: int) -> pd.DataFrame:
    """Named peak days for Prophet.

    upper_window extends each effect forward, because cash moves when payments settle,
    one to three business days after the shopping peak.
    """
    rows = []
    for year in range(first_year, last_year + 1):
        rows.append(("black_friday", black_friday(year), 0, 6))
        rows.append(("christmas", date(year, 12, 25), -3, 4))
        for month in range(1, 13):
            next_month = date(year + (month == 12), month % 12 + 1, 1)
            rows.append(("month_end", next_month - timedelta(days=3), 0, 6))
    return pd.DataFrame(rows, columns=["holiday", "ds", "lower_window", "upper_window"]).assign(
        ds=lambda d: pd.to_datetime(d["ds"])
    )


def make_model(history: pd.DataFrame):
    from prophet import Prophet

    years = history["ds"].dt.year
    return Prophet(
        weekly_seasonality=True,
        yearly_seasonality=len(history) >= 730,
        daily_seasonality=False,
        holidays=build_holidays(int(years.min()), int(years.max()) + 1),
        interval_width=INTERVAL_WIDTH,
        uncertainty_samples=500,
    )


# --- Forecasting -------------------------------------------------------------------------


def forecast_position(history: pd.DataFrame, horizon: int, seed: int = 0) -> pd.DataFrame:
    """Train on history (ds, y, position) and forecast flow and position for `horizon` days."""
    np.random.seed(seed)  # Prophet draws its uncertainty samples from numpy's global state
    model = make_model(history)
    model.fit(history[["ds", "y"]])

    future = model.make_future_dataframe(periods=horizon, include_history=False)
    point = model.predict(future)
    samples = model.predictive_samples(future)["yhat"]  # shape: (horizon, n_samples)

    start = history["position"].iloc[-1]
    paths = start + np.cumsum(samples, axis=0)
    lo_q, hi_q = (1 - INTERVAL_WIDTH) / 2, 1 - (1 - INTERVAL_WIDTH) / 2

    return pd.DataFrame(
        {
            "ds": future["ds"],
            "horizon_day": np.arange(1, horizon + 1),
            "net_flow_gbp": point["yhat"].to_numpy(),
            "net_flow_gbp_lower": point["yhat_lower"].to_numpy(),
            "net_flow_gbp_upper": point["yhat_upper"].to_numpy(),
            "cash_position_gbp": start + np.cumsum(point["yhat"].to_numpy()),
            "cash_position_gbp_lower": np.quantile(paths, lo_q, axis=1),
            "cash_position_gbp_upper": np.quantile(paths, hi_q, axis=1),
        }
    )


def seasonal_naive_position(history: pd.DataFrame, horizon: int) -> np.ndarray:
    """Baseline: each future day repeats the flow of the same weekday last week."""
    last_week = history["y"].iloc[-7:].to_numpy()
    flows = np.resize(last_week, horizon)
    return history["position"].iloc[-1] + np.cumsum(flows)


def mape(actual: np.ndarray, predicted: np.ndarray) -> float:
    """Mean absolute percentage error, in percent."""
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    if np.any(actual == 0):
        raise ValueError("MAPE is undefined when an actual value is zero")
    return float(np.mean(np.abs((actual - predicted) / actual)) * 100)


@dataclass
class BacktestResult:
    detail: pd.DataFrame
    mape_prophet: float
    mape_naive: float
    coverage: float
    mae_gbp: float


def backtest(series: pd.DataFrame, horizon: int, folds: int) -> BacktestResult:
    """Rolling-origin backtest: `folds` cut-offs, each `horizon` days apart, ending at the
    last full horizon in the data. Each fold trains only on data before its cut-off."""
    frames = []
    n = len(series)
    for k in range(folds, 0, -1):
        cutoff = n - k * horizon
        train, test = series.iloc[:cutoff], series.iloc[cutoff : cutoff + horizon]
        fc = forecast_position(train, horizon)
        frames.append(
            pd.DataFrame(
                {
                    "cutoff_date": train["ds"].iloc[-1],
                    "ds": test["ds"].to_numpy(),
                    "horizon_day": np.arange(1, horizon + 1),
                    "actual_position_gbp": test["position"].to_numpy(),
                    "predicted_position_gbp": fc["cash_position_gbp"].to_numpy(),
                    "predicted_position_gbp_lower": fc["cash_position_gbp_lower"].to_numpy(),
                    "predicted_position_gbp_upper": fc["cash_position_gbp_upper"].to_numpy(),
                    "naive_position_gbp": seasonal_naive_position(train, horizon),
                }
            )
        )
    detail = pd.concat(frames, ignore_index=True)
    inside = detail["actual_position_gbp"].between(
        detail["predicted_position_gbp_lower"], detail["predicted_position_gbp_upper"]
    )
    error = (detail["actual_position_gbp"] - detail["predicted_position_gbp"]).abs()
    return BacktestResult(
        detail=detail,
        mape_prophet=mape(detail["actual_position_gbp"], detail["predicted_position_gbp"]),
        mape_naive=mape(detail["actual_position_gbp"], detail["naive_position_gbp"]),
        coverage=float(inside.mean()),
        mae_gbp=float(error.mean()),
    )


# --- Output ------------------------------------------------------------------------------


def write_bigquery(client, df: pd.DataFrame, table_id: str) -> None:
    from google.cloud import bigquery

    job_config = bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE")
    client.delete_table(table_id, not_found_ok=True)  # resets the sandbox's 60-day expiry
    client.load_table_from_dataframe(df, table_id, job_config=job_config).result()
    log.info("Wrote %s rows to %s", len(df), table_id)


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description="14-day cash forecast with Prophet.")
    parser.add_argument("--horizon", type=int, default=HORIZON_DAYS)
    parser.add_argument("--folds", type=int, default=BACKTEST_FOLDS)
    parser.add_argument("--dataset", default=os.environ.get("BQ_MARTS_DATASET", "analytics_marts"))
    parser.add_argument("--dry-run", action="store_true", help="do not write to BigQuery")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("cmdstanpy", "prophet"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("prophet.plot").setLevel(logging.CRITICAL)  # optional plotting extras

    from dotenv import load_dotenv
    from google.cloud import bigquery

    load_dotenv()
    project = os.environ["GCP_PROJECT_ID"]
    client = bigquery.Client(project=project, location=os.environ.get("BQ_LOCATION", "EU"))

    t0 = time.perf_counter()
    series = load_daily_series(client, project, args.dataset).iloc[WARM_UP_DAYS:]
    series = series.reset_index(drop=True)
    log.info(
        "Training data: %s days, %s to %s",
        len(series),
        series.ds.min().date(),
        series.ds.max().date(),
    )

    bt = backtest(series, args.horizon, args.folds)
    log.info(
        "Backtest (%s folds x %s days): MAPE %.2f%% (seasonal naive %.2f%%), band coverage %.0f%%",
        args.folds,
        args.horizon,
        bt.mape_prophet,
        bt.mape_naive,
        bt.coverage * 100,
    )

    run_at = datetime.now(UTC).replace(microsecond=0)
    forecast = forecast_position(series, args.horizon)
    forecast = forecast.rename(columns={"ds": "forecast_date"})
    forecast["forecast_date"] = forecast["forecast_date"].dt.date
    forecast.insert(0, "as_of_date", series["ds"].iloc[-1].date())
    forecast["backtest_mape_pct"] = round(bt.mape_prophet, 4)
    forecast["model_run_at"] = run_at

    detail = bt.detail.assign(
        cutoff_date=lambda d: pd.to_datetime(d["cutoff_date"]).dt.date,
        ds=lambda d: pd.to_datetime(d["ds"]).dt.date,
        model_run_at=run_at,
    ).rename(columns={"ds": "forecast_date"})

    metrics = {
        "as_of_date": str(series["ds"].iloc[-1].date()),
        "horizon_days": args.horizon,
        "backtest_folds": args.folds,
        "mape_pct": round(bt.mape_prophet, 2),
        "seasonal_naive_mape_pct": round(bt.mape_naive, 2),
        "mae_gbp": round(bt.mae_gbp, 0),
        "band_coverage_pct": round(bt.coverage * 100, 1),
        "runtime_seconds": round(time.perf_counter() - t0, 1),
    }

    if not args.dry_run:
        write_bigquery(client, forecast, f"{project}.{args.dataset}.fct_cash_forecast")
        write_bigquery(client, detail, f"{project}.{args.dataset}.fct_cash_forecast_backtest")

    out = Path("forecast/output")
    out.mkdir(parents=True, exist_ok=True)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))
    log.info("Metrics: %s", json.dumps(metrics))
    return metrics


if __name__ == "__main__":
    main()
