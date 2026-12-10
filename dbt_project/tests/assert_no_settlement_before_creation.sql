-- Funds cannot arrive before, or on the same day as, the payment that produced them (T+1 at
-- the earliest). Returns the payments that break this.

select payment_id, created_date, settlement_date
from {{ ref('stg_payments') }}
where settlement_date is not null
    and settlement_date <= created_date
