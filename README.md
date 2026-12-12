# treasury-cash-fx-pipeline

[![CI](https://github.com/Sahil1021/Treasury-cash-position-and-FX-exposuure/actions/workflows/ci.yml/badge.svg)](https://github.com/Sahil1021/Treasury-cash-position-and-FX-exposuure/actions/workflows/ci.yml)
[![Daily pipeline](https://github.com/Sahil1021/Treasury-cash-position-and-FX-exposuure/actions/workflows/daily_pipeline.yml/badge.svg)](https://github.com/Sahil1021/Treasury-cash-position-and-FX-exposuure/actions/workflows/daily_pipeline.yml)

A production-style analytics engineering project that models a payments company's treasury data
on BigQuery (and Snowflake) with dbt.

> Status: work in progress. Sections marked _TBD_ are filled in as each milestone lands.

## Problem statement

A treasury team at a multi-currency payments company asks three questions every day:

1. **Cash position:** what is our cash position by currency today, and how did it move?
2. **FX exposure:** what are our non-GBP balances worth in GBP at daily ECB rates, and how
   sensitive is that to a ±5% rate move?
3. **Forecast:** what will our cash position look like over the next 14 days?

This project builds the pipeline that answers them, from raw payments to a dashboard.

## Architecture

```mermaid
flowchart LR
    G[Synthetic payments generator<br/>Python + Faker] --> L[Loader<br/>Python]
    F[Frankfurter API<br/>daily ECB FX rates] --> L
    L --> BQ[(BigQuery<br/>raw)]
    L -. flag .-> SF[(Snowflake<br/>RAW)]
    BQ --> D[dbt<br/>staging → intermediate → marts]
    SF -.-> D
    D --> P[Prophet forecast<br/>fct_cash_forecast]
    D --> LS[Looker Studio dashboard]
    P --> LS
    GA[GitHub Actions<br/>daily schedule] -.orchestrates.-> F
    GA -.-> L
    GA -.-> D
    GA -.-> P
```

## Repository layout

| Folder | Purpose |
| --- | --- |
| `generator/` | Seeded synthetic data generator (payments, merchants, payouts) and FX rate fetcher |
| `loader/` | Loads raw tables into BigQuery (`raw`) or Snowflake (`RAW`) |
| `dbt_project/` | dbt models: staging, intermediate, marts, tests and docs |
| `forecast/` | Prophet 14-day cash flow forecast and backtest |
| `tests/` | pytest unit tests for the Python code |
| `.github/workflows/` | Daily pipeline and pull request CI |
| `docs/` | Data dictionary, metric definitions and dashboard screenshots |

## How to run locally

Requires Python 3.11 and git.

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Install the git hooks (ruff, formatting, secret checks)
pre-commit install

# 4. Configure credentials
copy .env.example .env   # then edit .env
```

### 1. Generate synthetic data

```powershell
python -m generator                         # 24 months ending yesterday, seed 42
python -m generator --end-date 2026-11-30   # fixed window, fully reproducible
```

Writes `merchants.csv`, `payments.csv`, `payouts.csv` and `manifest.json` (row counts, status
mix and the number of deliberately messy records) to `data/raw/`.

### 2. Fetch FX rates

```powershell
python -m generator.fx_rates
```

Writes daily ECB reference rates (base EUR, business days only) to `data/raw/fx_rates.csv`.

### 3. Run the unit tests

```powershell
pytest
```

### 4. Load into the warehouse

One-time setup of the BigQuery sandbox and service account: see
[docs/setup_bigquery.md](docs/setup_bigquery.md).

```powershell
python -m loader                      # BigQuery dataset `raw`
python -m loader --target snowflake   # Snowflake schema RAW
```

Each run replaces the four raw tables, adds a `_loaded_at` timestamp and checks row counts.

### 5. Transform and test with dbt

dbt reads its settings from environment variables, so run it through `dotenv` to pick up
`.env`. `DBT_PROJECT_DIR` and `DBT_PROFILES_DIR` in `.env` let you run it from the repo root.

```powershell
dotenv run -- dbt deps               # install dbt_utils and dbt_expectations
dotenv run -- dbt source freshness   # is the raw data recent enough?
dotenv run -- dbt build              # seeds, models and tests, in dependency order
dotenv run -- dbt docs generate
dotenv run -- dbt docs serve         # browse docs and the lineage graph at localhost:8080
```

Models are layered: `staging` (views: dedupe, quarantine bad rows, minor units to decimals),
`intermediate` (FX carry-forward, GBP conversion, settlements, cash movements) and `marts`
(cash position, FX exposure, settlement performance, dimensions).

The same models run on Snowflake (setup: [docs/setup_snowflake.md](docs/setup_snowflake.md)):

```powershell
dotenv run -- python -m loader --target snowflake
dotenv run -- dbt build --target snowflake
```

### 6. Forecast the next 14 days

```powershell
python -m forecast.cash_forecast             # backtest, forecast, write to BigQuery
python -m forecast.cash_forecast --dry-run   # same, without writing
```

Prophet is trained on the daily GBP net cash flow (weekly seasonality plus Black Friday,
Christmas and month-end effects; yearly seasonality switches on once there are two full years
of history). The 14-day cash position is today's balance plus
the cumulative forecast flows, with an 80% band from Prophet's simulated paths. A rolling
backtest (8 cut-offs, 14 days each) measures MAPE on the cash position. Results go to
`analytics_marts.fct_cash_forecast` and `analytics_marts.fct_cash_forecast_backtest`.

## Automation (GitHub Actions)

- **Daily pipeline** (`.github/workflows/daily_pipeline.yml`): every day at 06:30 UTC, and on demand,
  it regenerates the data window ending yesterday, fetches ECB rates, loads BigQuery, runs
  `dbt source freshness` and `dbt build`, then writes the forecast. The run summary shows the row
  counts and forecast metrics.
- **CI** (`.github/workflows/ci.yml`): on every pull request and push to `main` it runs ruff, pytest,
  then `dbt compile` and `dbt build` into separate `ci_*` datasets, so the dashboard tables are
  never touched by unmerged code.

Setup (two repository secrets): [docs/setup_github_actions.md](docs/setup_github_actions.md).

## Key metric definitions

Full definitions live in `docs/metric_definitions.md`.

- **Cash position:** _TBD_
- **FX exposure:** _TBD_
- **Settlement lag:** _TBD_
- **MAPE:** _TBD_

## Dashboard

Screenshots go in `docs/screenshots/`. _TBD_

## Results

Real figures from the build: _TBD_

| Metric | Value |
| --- | --- |
| Payments modelled | _TBD_ |
| Currencies | 8 (GBP, EUR, USD, JPY, AUD, CAD, CHF, SEK) |
| dbt tests | _TBD_ |
| 14-day forecast MAPE | _TBD_ |
| Daily pipeline run time | _TBD_ |
