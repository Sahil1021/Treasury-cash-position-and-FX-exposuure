-- Quarantine: payments that cannot be used, kept for investigation instead of being dropped.

select
    payment_id,
    merchant_id,
    created_at,
    amount_minor,
    currency_code,
    status,
    rejection_reason,
    loaded_at
from {{ ref('stg_payments_deduplicated') }}
where rejection_reason is not null
