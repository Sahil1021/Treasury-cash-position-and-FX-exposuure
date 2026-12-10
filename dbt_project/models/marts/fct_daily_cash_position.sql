-- Daily cash position per currency, in the currency itself and in GBP.
--
-- closing_balance is the running total of net movements. In GBP, the change in the balance
-- from one day to the next has two parts: the day's cash flow, converted at the day's rate,
-- and the revaluation of the balance already held because the rate moved.

with movements as (

    select * from {{ ref('int_daily_cash_movements') }}

),

balances as (

    select
        *,
        sum(net_movement) over (
            partition by currency_code
            order by movement_date
            rows between unbounded preceding and current row
        ) as closing_balance
    from movements

),

in_gbp as (

    select
        *,
        closing_balance - net_movement as opening_balance,
        cast(round(net_movement * gbp_per_unit, 2) as {{ dbt.type_numeric() }}) as net_movement_gbp,
        cast(round(closing_balance * gbp_per_unit, 2) as {{ dbt.type_numeric() }}) as closing_balance_gbp
    from balances

),

with_previous as (

    select
        *,
        coalesce(
            lag(closing_balance_gbp) over (partition by currency_code order by movement_date),
            0
        ) as opening_balance_gbp
    from in_gbp

)

select
    movement_date as position_date,
    currency_code,
    opening_balance,
    settlement_inflows,
    payout_outflows,
    refund_outflows,
    chargeback_outflows,
    net_movement,
    closing_balance,
    fee_income,
    gbp_per_unit,
    opening_balance_gbp,
    net_movement_gbp,
    closing_balance_gbp - opening_balance_gbp - net_movement_gbp as fx_revaluation_gbp,
    closing_balance_gbp,
    movement_date = max(movement_date) over () as is_latest_date
from with_previous
