with merchants as (

    select * from {{ ref('stg_merchants') }}

),

activity as (

    select
        merchant_id,
        min(created_date) as first_payment_date,
        max(created_date) as last_payment_date,
        count(*) as lifetime_payments,
        sum(case when status != 'failed' then amount_gbp else 0 end) as lifetime_volume_gbp
    from {{ ref('int_payments_gbp') }}
    group by 1

)

select
    merchants.merchant_id,
    merchants.merchant_name,
    merchants.sector,
    merchants.home_currency_code,
    merchants.country_code,
    merchants.payout_schedule,
    merchants.onboarded_date,
    activity.first_payment_date,
    activity.last_payment_date,
    coalesce(activity.lifetime_payments, 0) as lifetime_payments,
    coalesce(activity.lifetime_volume_gbp, 0) as lifetime_volume_gbp
from merchants
left join activity
    on merchants.merchant_id = activity.merchant_id
