-- Every clean payment must find a GBP rate for its creation date, including weekends and
-- holidays (carried forward). Returns the payments that were lost in the conversion join.

select payments.payment_id, payments.created_date, payments.currency_code
from {{ ref('stg_payments') }} as payments
left join {{ ref('int_payments_gbp') }} as converted
    on payments.payment_id = converted.payment_id
where converted.payment_id is null
