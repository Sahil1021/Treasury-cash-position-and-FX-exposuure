-- Re-basing EUR rates to GBP must give exactly 1 GBP per GBP on every day.

select date_day, gbp_per_unit
from {{ ref('int_fx_rates_daily') }}
where currency_code = 'GBP'
    and abs(gbp_per_unit - 1) > 0.000000001
