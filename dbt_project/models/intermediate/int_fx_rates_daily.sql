-- A GBP rate for every currency on every calendar day.
--
-- 1. Re-base: the ECB quotes units per 1 EUR. GBP per 1 unit of X is
--    (GBP per EUR) / (X per EUR) on the same day.
-- 2. Fill gaps: weekends and ECB holidays have no rate, so each day uses the most recent
--    published rate on or before it (carry forward). The source date is kept for audit.

with rates as (

    select rate_date, quote_currency_code, units_per_eur
    from {{ ref('stg_fx_rates') }}

),

gbp_per_eur as (

    select rate_date, units_per_eur as gbp_per_eur
    from rates
    where quote_currency_code = 'GBP'

),

gbp_based as (

    select
        rates.rate_date,
        rates.quote_currency_code as currency_code,
        gbp_per_eur.gbp_per_eur / rates.units_per_eur as gbp_per_unit
    from rates
    inner join gbp_per_eur
        on rates.rate_date = gbp_per_eur.rate_date

),

grid as (

    select
        calendar.date_day,
        currencies.currency_code
    from {{ ref('int_calendar') }} as calendar
    cross join {{ ref('currencies') }} as currencies
    where calendar.date_day >= (select min(rate_date) from rates)

),

with_source_date as (

    select
        grid.date_day,
        grid.currency_code,
        max(gbp_based.rate_date) over (
            partition by grid.currency_code
            order by grid.date_day
            rows between unbounded preceding and current row
        ) as rate_source_date
    from grid
    left join gbp_based
        on grid.date_day = gbp_based.rate_date
        and grid.currency_code = gbp_based.currency_code

)

select
    with_source_date.date_day,
    with_source_date.currency_code,
    gbp_based.gbp_per_unit,
    1 / gbp_based.gbp_per_unit as units_per_gbp,
    with_source_date.rate_source_date,
    with_source_date.rate_source_date < with_source_date.date_day as is_carried_forward
from with_source_date
inner join gbp_based
    on with_source_date.rate_source_date = gbp_based.rate_date
    and with_source_date.currency_code = gbp_based.currency_code
