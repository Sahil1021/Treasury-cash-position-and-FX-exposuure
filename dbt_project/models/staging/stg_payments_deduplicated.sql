-- One row per payment_id, with the reason it cannot be used, if any.
-- Duplicate deliveries keep the most recent version (latest updated_at, then latest load).

with source as (

    select * from {{ source('raw', 'payments') }}

),

ranked as (

    select
        *,
        row_number() over (
            partition by payment_id
            order by updated_at desc, _loaded_at desc
        ) as delivery_rank,
        count(*) over (partition by payment_id) as delivery_count
    from source

),

currencies as (

    select * from {{ ref('currencies') }}

)

select
    ranked.payment_id,
    ranked.merchant_id,
    ranked.created_at,
    ranked.updated_at,
    ranked.amount as amount_minor,
    ranked.fee_amount as fee_amount_minor,
    ranked.currency as currency_code,
    currencies.minor_unit_exponent,
    ranked.payment_method,
    ranked.status,
    ranked.settlement_date,
    ranked.delivery_count,
    ranked._loaded_at as loaded_at,
    case
        when ranked.currency is null then 'missing_currency'
        when currencies.currency_code is null then 'unknown_currency'
        when ranked.amount <= 0 then 'non_positive_amount'
    end as rejection_reason
from ranked
left join currencies
    on ranked.currency = currencies.currency_code
where ranked.delivery_rank = 1
