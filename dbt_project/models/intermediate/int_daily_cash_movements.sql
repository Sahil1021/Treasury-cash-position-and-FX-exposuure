-- Cash moving through our bank accounts, per day and currency.
--
--   + settlement inflows   gross amount of payments that settled that day
--   - payout outflows      transfers to merchants that day
--   - refund outflows      refunds sent back to shoppers that day
--   - chargeback outflows  disputed payments taken back by card schemes that day
--
-- Every day in the data window appears for every currency, with zeros on quiet days, so
-- running balances in the marts never skip a day.

with payments as (

    select * from {{ ref('stg_payments') }}

),

bounds as (

    select min(created_date) as first_date, max(created_date) as as_of_date
    from payments

),

grid as (

    select calendar.date_day as movement_date, currencies.currency_code
    from {{ ref('int_calendar') }} as calendar
    cross join {{ ref('currencies') }} as currencies
    cross join bounds
    where calendar.date_day between bounds.first_date and bounds.as_of_date

),

settlements as (

    select settlement_date as movement_date, currency_code,
        sum(amount) as settlement_inflows,
        sum(fee_amount) as fee_income
    from payments
    where status != 'failed' and settlement_date is not null
    group by 1, 2

),

refunds as (

    select updated_date as movement_date, currency_code, sum(amount) as refund_outflows
    from payments
    where status = 'refunded'
    group by 1, 2

),

chargebacks as (

    select updated_date as movement_date, currency_code, sum(amount) as chargeback_outflows
    from payments
    where status = 'charged_back'
    group by 1, 2

),

payouts as (

    select payout_date as movement_date, currency_code, sum(amount) as payout_outflows
    from {{ ref('stg_payouts') }}
    group by 1, 2

),

combined as (

    select
        grid.movement_date,
        grid.currency_code,
        coalesce(settlements.settlement_inflows, 0) as settlement_inflows,
        coalesce(payouts.payout_outflows, 0) as payout_outflows,
        coalesce(refunds.refund_outflows, 0) as refund_outflows,
        coalesce(chargebacks.chargeback_outflows, 0) as chargeback_outflows,
        coalesce(settlements.fee_income, 0) as fee_income
    from grid
    left join settlements
        on grid.movement_date = settlements.movement_date
        and grid.currency_code = settlements.currency_code
    left join payouts
        on grid.movement_date = payouts.movement_date
        and grid.currency_code = payouts.currency_code
    left join refunds
        on grid.movement_date = refunds.movement_date
        and grid.currency_code = refunds.currency_code
    left join chargebacks
        on grid.movement_date = chargebacks.movement_date
        and grid.currency_code = chargebacks.currency_code

)

select
    combined.movement_date,
    combined.currency_code,
    combined.settlement_inflows,
    combined.payout_outflows,
    combined.refund_outflows,
    combined.chargeback_outflows,
    combined.settlement_inflows
        - combined.payout_outflows
        - combined.refund_outflows
        - combined.chargeback_outflows as net_movement,
    combined.fee_income,
    fx.gbp_per_unit
from combined
inner join {{ ref('int_fx_rates_daily') }} as fx
    on combined.movement_date = fx.date_day
    and combined.currency_code = fx.currency_code
