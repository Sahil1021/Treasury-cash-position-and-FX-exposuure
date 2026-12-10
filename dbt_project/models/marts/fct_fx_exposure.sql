-- FX exposure: what we hold in each non-GBP currency, its GBP value, and how much that value
-- would change if the currency moved by the configured shock (default 5%) against GBP.
--
-- A balance of X units is worth X * rate in GBP. If the currency strengthens by 5%, the
-- rate rises by 5%, so the GBP value rises by 5% of the exposure. The sensitivity is linear
-- and symmetric: a 5% fall loses the same amount.

{% set shock = var('fx_shock_pct') %}

with positions as (

    select * from {{ ref('fct_daily_cash_position') }}
    where currency_code != 'GBP'

),

exposure as (

    select
        position_date,
        currency_code,
        closing_balance as open_balance,
        gbp_per_unit,
        closing_balance_gbp as exposure_gbp,
        sum(abs(closing_balance_gbp)) over (partition by position_date) as total_gross_exposure_gbp,
        is_latest_date
    from positions

)

select
    position_date,
    currency_code,
    open_balance,
    gbp_per_unit,
    exposure_gbp,
    case
        when total_gross_exposure_gbp = 0 then 0
        else abs(exposure_gbp) / total_gross_exposure_gbp
    end as share_of_gross_exposure,
    cast({{ shock }} as {{ dbt.type_float() }}) as shock_pct,
    cast(round(exposure_gbp * {{ shock }}, 2) as {{ dbt.type_numeric() }}) as gbp_impact_if_currency_rises,
    cast(round(-exposure_gbp * {{ shock }}, 2) as {{ dbt.type_numeric() }}) as gbp_impact_if_currency_falls,
    is_latest_date
from exposure
