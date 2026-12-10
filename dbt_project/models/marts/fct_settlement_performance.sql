-- Settlement lag distribution per month of creation, payment method and currency.
-- Lag is counted in business days from the first business day on or after creation.

with settlements as (

    select
        *,
        cast({{ dbt.date_trunc('month', 'created_date') }} as date) as created_month
    from {{ ref('int_settlements') }}

)

select
    created_month,
    payment_method,
    currency_code,
    count(*) as payments,
    sum(case when is_settled then 1 else 0 end) as settled_payments,
    sum(case when not is_settled then 1 else 0 end) as pending_payments,
    max(sla_business_days) as sla_business_days,
    avg(case when is_settled then settlement_lag_business_days end) as avg_lag_business_days,
    avg(case when is_settled then settlement_lag_days end) as avg_lag_calendar_days,
    max(settlement_lag_business_days) as max_lag_business_days,
    sum(case when settlement_lag_business_days = 1 then 1 else 0 end) as settled_t1,
    sum(case when settlement_lag_business_days = 2 then 1 else 0 end) as settled_t2,
    sum(case when settlement_lag_business_days = 3 then 1 else 0 end) as settled_t3,
    sum(case when settlement_lag_business_days >= 4 then 1 else 0 end) as settled_t4_plus,
    sum(case when is_settled and not is_late then 1 else 0 end) as settled_on_time,
    sum(case when is_late then 1 else 0 end) as settled_late,
    case
        when sum(case when is_settled then 1 else 0 end) = 0 then null
        else sum(case when is_settled and not is_late then 1 else 0 end) * 1.0
            / sum(case when is_settled then 1 else 0 end)
    end as on_time_rate,
    sum(amount_gbp) as volume_gbp
from settlements
group by 1, 2, 3
