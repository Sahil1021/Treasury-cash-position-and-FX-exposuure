-- Every clean payment with its amount and fee converted to GBP at the rate of the day the
-- payment was created (the carried-forward rate on weekends and holidays).

with payments as (

    select * from {{ ref('stg_payments') }}

),

fx as (

    select * from {{ ref('int_fx_rates_daily') }}

)

select
    payments.payment_id,
    payments.merchant_id,
    payments.created_at,
    payments.created_date,
    payments.updated_date,
    payments.currency_code,
    payments.payment_method,
    payments.status,
    payments.settlement_date,
    payments.amount,
    payments.fee_amount,
    fx.gbp_per_unit,
    fx.rate_source_date,
    cast(round(payments.amount * fx.gbp_per_unit, 2) as {{ dbt.type_numeric() }}) as amount_gbp,
    cast(round(payments.fee_amount * fx.gbp_per_unit, 2) as {{ dbt.type_numeric() }}) as fee_amount_gbp
from payments
inner join fx
    on payments.created_date = fx.date_day
    and payments.currency_code = fx.currency_code
