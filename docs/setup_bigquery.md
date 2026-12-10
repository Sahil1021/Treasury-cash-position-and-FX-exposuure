# BigQuery setup (free sandbox)

This sets up a Google Cloud project that the loader, dbt and the daily pipeline can write to.
It takes about 10 minutes and needs no credit card.

## 1. Create a project with the BigQuery sandbox

1. Go to <https://console.cloud.google.com/bigquery> and sign in with a Google account.
2. If asked, accept the terms. Click the project picker at the top, then **New project**.
3. Name it, for example `treasury-cash-fx`. Note the **Project ID** shown under the name
   (it may have a number suffix, such as `treasury-cash-fx-481920`). That ID is what the code
   uses, not the display name.
4. Open the new project in the BigQuery page. A **Sandbox** banner at the top means it runs
   without billing.

Sandbox limits that matter for this project:

| Limit | Effect here |
| --- | --- |
| 10 GB storage, 1 TB queries a month | Far more than this project uses (about 0.2 GB raw) |
| Tables expire after 60 days | The daily pipeline rebuilds every table, so nothing is lost |
| No DML (`INSERT`, `UPDATE`, `MERGE`) | Loads use load jobs and dbt models are built as tables, which are allowed |

## 2. Create a service account for the pipeline

A service account is a non-human identity. The pipeline uses it instead of your personal login,
so its access can be limited to BigQuery and revoked at any time.

1. Menu (☰) → **IAM & Admin** → **Service Accounts** → **Create service account**.
2. Name: `treasury-pipeline`. Click **Create and continue**.
3. Grant two roles, then click **Done**:
   - **BigQuery Data Editor**: create datasets and tables, write data.
   - **BigQuery Job User**: run load jobs and queries.
4. Open the new service account → **Keys** tab → **Add key** → **Create new key** → **JSON**.
   A `.json` file downloads.
5. Move it **outside the repository**, for example to
   `C:\Users\<you>\.gcp\treasury-pipeline-key.json`. Never commit it; anyone with this file can
   write to your project.

If key creation is blocked by a policy, authenticate as yourself instead:
`gcloud auth application-default login`, and leave `GOOGLE_APPLICATION_CREDENTIALS` empty.

## 3. Fill in `.env`

```powershell
copy .env.example .env
```

Edit `.env`:

```
GCP_PROJECT_ID=treasury-cash-fx-481920
BQ_LOCATION=EU
BQ_RAW_DATASET=raw
GOOGLE_APPLICATION_CREDENTIALS=C:/Users/<you>/.gcp/treasury-pipeline-key.json
```

`.env` is git-ignored. Use forward slashes in the key path.

## 4. Load and check

```powershell
python -m generator.fx_rates
python -m loader
```

The loader creates the `raw` dataset if needed, replaces the four tables and checks that each
table holds exactly as many rows as its CSV. In the BigQuery console, run:

```sql
select 'payments' as table_name, count(*) as row_count from raw.payments
union all select 'payouts', count(*) from raw.payouts
union all select 'merchants', count(*) from raw.merchants
union all select 'fx_rates', count(*) from raw.fx_rates;
```

Do not open and save the CSVs in Excel before loading. Excel rewrites dates in your local
format (for example `09-12-2024 00:01`), and the loader then rejects them. Run
`python -m generator` again to restore them.
