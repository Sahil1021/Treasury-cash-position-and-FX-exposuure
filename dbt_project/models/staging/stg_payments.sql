-- Clean payments: one row per payment, valid currency and positive amount,
-- with amounts converted from minor units to decimals.

with payments as (

    select * from {{ ref('stg_payments_deduplicated') }}
    where rejection_reason is null

)

select
    payment_id,
    merchant_id,
    created_at,
    cast(created_at as date) as created_date,
    updated_at,
    cast(updated_at as date) as updated_date,
    currency_code,
    payment_method,
    status,
    settlement_date,
    amount_minor,
    fee_amount_minor,
    {{ minor_to_major('amount_minor', 'minor_unit_exponent') }} as amount,
    {{ minor_to_major('fee_amount_minor', 'minor_unit_exponent') }} as fee_amount,
    delivery_count > 1 as had_duplicate_delivery,
    loaded_at
from payments
