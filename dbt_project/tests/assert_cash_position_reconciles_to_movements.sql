-- The latest closing balance per currency must equal the sum of every movement that built it.
-- Returns the currencies where it does not.

with movements as (

    select currency_code, sum(net_movement) as total_net_movement
    from {{ ref('int_daily_cash_movements') }}
    group by 1

),

latest_position as (

    select currency_code, closing_balance
    from {{ ref('fct_daily_cash_position') }}
    where is_latest_date

)

select
    latest_position.currency_code,
    latest_position.closing_balance,
    movements.total_net_movement
from latest_position
full outer join movements
    on latest_position.currency_code = movements.currency_code
where latest_position.closing_balance is null
    or movements.total_net_movement is null
    or latest_position.closing_balance != movements.total_net_movement
