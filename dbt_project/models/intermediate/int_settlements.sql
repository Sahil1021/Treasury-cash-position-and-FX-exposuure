-- Expected versus actual settlement for every payment that should settle (not failed).
--
-- Expected date: the SLA in business days after creation. A payment created on a weekend
-- starts counting from the next business day. Business-day arithmetic uses the calendar's
-- business_day_index, so it runs the same on any warehouse.

with payments as (

    select * from {{ ref('int_payments_gbp') }}
    where status != 'failed'

),

calendar as (

    select * from {{ ref('int_calendar') }}

),

sla as (

    select * from {{ ref('settlement_sla') }}

),

with_expected_index as (

    select
        payments.*,
        sla.sla_business_days,
        -- Index of the first business day on or after creation.
        created_cal.business_day_index
            + case when created_cal.is_business_day then 0 else 1 end as start_business_day_index
    from payments
    inner join sla
        on payments.payment_method = sla.payment_method
        and payments.currency_code = sla.currency_code
    inner join calendar as created_cal
        on payments.created_date = created_cal.date_day

),

business_days as (

    select date_day, business_day_index
    from calendar
    where is_business_day

)

select
    p.payment_id,
    p.merchant_id,
    p.currency_code,
    p.payment_method,
    p.status,
    p.created_date,
    p.sla_business_days,
    expected.date_day as expected_settlement_date,
    p.settlement_date as actual_settlement_date,
    p.settlement_date is not null as is_settled,
    {{ dbt.datediff('p.created_date', 'p.settlement_date', 'day') }} as settlement_lag_days,
    settled_cal.business_day_index - p.start_business_day_index as settlement_lag_business_days,
    case
        when p.settlement_date is null then null
        when settled_cal.business_day_index - p.start_business_day_index > p.sla_business_days
            then settled_cal.business_day_index - p.start_business_day_index - p.sla_business_days
        else 0
    end as business_days_late,
    p.settlement_date > expected.date_day as is_late,
    p.amount,
    p.amount_gbp
from with_expected_index as p
inner join business_days as expected
    on expected.business_day_index = p.start_business_day_index + p.sla_business_days
left join calendar as settled_cal
    on p.settlement_date = settled_cal.date_day
