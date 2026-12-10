with latest_rate as (

    select currency_code, gbp_per_unit, rate_source_date
    from {{ ref('int_fx_rates_daily') }}
    where date_day = (
        select max(date_day) from {{ ref('int_fx_rates_daily') }}
        where date_day <= current_date
    )

)

select
    currencies.currency_code,
    currencies.currency_name,
    currencies.minor_unit_exponent,
    currencies.is_reporting_currency,
    latest_rate.gbp_per_unit as latest_gbp_per_unit,
    latest_rate.rate_source_date as latest_rate_date
from {{ ref('currencies') }} as currencies
left join latest_rate
    on currencies.currency_code = latest_rate.currency_code
