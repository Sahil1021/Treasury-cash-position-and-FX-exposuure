with payouts as (

    select * from {{ source('raw', 'payouts') }}

),

currencies as (

    select * from {{ ref('currencies') }}

)

select
    payouts.payout_id,
    payouts.merchant_id,
    payouts.currency as currency_code,
    payouts.payout_date,
    payouts.period_start,
    payouts.period_end,
    payouts.status,
    payouts.amount as amount_minor,
    {{ minor_to_major('payouts.amount', 'currencies.minor_unit_exponent') }} as amount,
    payouts._loaded_at as loaded_at
from payouts
inner join currencies
    on payouts.currency = currencies.currency_code
