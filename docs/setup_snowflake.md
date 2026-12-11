# Snowflake setup (30-day trial)

The same raw tables and dbt models run on Snowflake as a second target. The pipeline logs in
as a **service user** with a key pair rather than a password: Snowflake requires
multi-factor authentication for people, and key pairs are the standard for automated jobs.

## 1. Create a key pair (once, outside the repository)

```powershell
mkdir $HOME\.snowflake
python -c "from cryptography.hazmat.primitives.asymmetric import rsa; from cryptography.hazmat.primitives import serialization as s; k=rsa.generate_private_key(public_exponent=65537,key_size=2048); open(r'%USERPROFILE%\.snowflake\treasury_pipeline_key.p8','wb').write(k.private_bytes(s.Encoding.PEM,s.PrivateFormat.PKCS8,s.NoEncryption())); print(''.join(l for l in k.public_key().public_bytes(s.Encoding.PEM,s.PublicFormat.SubjectPublicKeyInfo).decode().splitlines() if 'PUBLIC' not in l))"
```

The private key (`.p8`) stays on your machine and is never committed. The printed line is the
public key, which you give to Snowflake in step 3.

## 2. Start a trial

1. Sign up at <https://signup.snowflake.com/>.
2. Choose **Standard** or **Enterprise** edition, cloud **AWS**, and a European region such as
   **Europe (London)**.
3. Activate the account from the email and set your own password and MFA.

## 3. Create the pipeline's warehouse, database, role and user

In Snowsight, open **Projects → Worksheets → + SQL Worksheet** and run (replace the key):

```sql
use role accountadmin;

-- Compute: the smallest size, paused after 60 idle seconds so trial credits last.
create warehouse if not exists treasury_wh
    warehouse_size = xsmall auto_suspend = 60 auto_resume = true initially_suspended = true;

create database if not exists treasury;

-- A role with only what the pipeline needs.
create role if not exists treasury_pipeline;
grant usage on warehouse treasury_wh to role treasury_pipeline;
grant usage, create schema on database treasury to role treasury_pipeline;

-- A service user: no password, logs in with the key pair.
create user if not exists treasury_pipeline
    type = service
    default_role = treasury_pipeline
    default_warehouse = treasury_wh
    rsa_public_key = '<paste the public key line here>';
grant role treasury_pipeline to user treasury_pipeline;

-- Let your own admin role see the pipeline's schemas in Snowsight.
grant role treasury_pipeline to role sysadmin;
```

## 4. Fill in `.env`

Find the account identifier in Snowsight: click your name (bottom left) → **Connect a tool
to Snowflake** → **Account identifier**, in the form `ORGNAME-ACCOUNTNAME`.

```
SNOWFLAKE_ACCOUNT=ORGNAME-ACCOUNTNAME
SNOWFLAKE_USER=TREASURY_PIPELINE
SNOWFLAKE_ROLE=TREASURY_PIPELINE
SNOWFLAKE_WAREHOUSE=TREASURY_WH
SNOWFLAKE_DATABASE=TREASURY
SNOWFLAKE_PRIVATE_KEY_PATH=C:/Users/<you>/.snowflake/treasury_pipeline_key.p8
```

## 5. Load and build

```powershell
dotenv run -- python -m loader --target snowflake
dotenv run -- dbt build --target snowflake
```

The loader creates schema `RAW`; dbt creates `ANALYTICS_STAGING`, `ANALYTICS_INTERMEDIATE`,
`ANALYTICS_MARTS` and `ANALYTICS_REFERENCE` in database `TREASURY`.
