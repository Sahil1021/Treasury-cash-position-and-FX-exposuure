# GitHub Actions setup

Two workflows live in `.github/workflows/`:

| Workflow | When it runs | What it does |
| --- | --- | --- |
| `daily_pipeline.yml` | Every day at 06:30 UTC, and on demand | Generates the data window ending yesterday, fetches ECB rates, loads BigQuery `raw`, runs `dbt source freshness` and `dbt build` into the `analytics_*` datasets, then writes the 14-day forecast. |
| `ci.yml` | Every pull request and every push to `main` | Ruff lint and format check, pytest, then `dbt compile` and `dbt build` into separate `ci_*` datasets, so a pull request never touches the tables the dashboard reads. |

Both use the same service account as local runs, so there is nothing new to create in Google Cloud.

## 1. Add two repository secrets

On GitHub, open the repository, then **Settings → Secrets and variables → Actions → New repository secret**.

| Name | Value |
| --- | --- |
| `GCP_PROJECT_ID` | Your Google Cloud project ID (the same value as in `.env`). |
| `GCP_SA_KEY` | The **whole contents** of the service account key JSON file, from the opening `{` to the closing `}`. |

To copy the key file to the clipboard without opening it in an editor:

```powershell
Get-Content $env:USERPROFILE\.gcp\treasury-pipeline-key.json -Raw | Set-Clipboard
```

Paste it into the secret's value box and save. GitHub stores secrets encrypted and masks them in logs. Clear the clipboard afterwards (copy any other text).

## 2. Run the daily pipeline once by hand

**Actions → Daily pipeline → Run workflow → Run workflow.** A run takes about 5 minutes, most of it installing Prophet and dbt the first time (later runs reuse the pip cache).

When it finishes, the run page shows a summary with the generated row counts and the forecast metrics, and a `pipeline-run-N` artifact holds `manifest.json`, `metrics.json` and dbt's `run_results.json`.

## 3. Check CI

Open any pull request, or push to `main`. The **CI** workflow runs the two jobs; the dbt job starts only after lint and unit tests pass.

## How the authentication works

`google-github-actions/auth` writes the key from `GCP_SA_KEY` to a temporary file inside the runner and sets `GOOGLE_APPLICATION_CREDENTIALS` to its path. The BigQuery client, the loader and the dbt profile all read that variable, exactly as they read `.env` locally. The runner and the file are deleted when the job ends.

A stronger option for a production team is Workload Identity Federation, which lets GitHub exchange a short-lived token for Google credentials with no stored key at all. It needs a workload identity pool and provider in Google Cloud, which is more setup than a sandbox portfolio project needs.

## Notes

- Scheduled workflows only run on the default branch, and GitHub pauses them after 60 days without repository activity. Re-enable from the Actions tab if that happens.
- Pull requests from forks get no secrets, so for them the dbt job is skipped and only lint and unit tests run.
- The BigQuery sandbox deletes tables 60 days after they were last written; the daily run rewrites them, so they never expire while it is running.
