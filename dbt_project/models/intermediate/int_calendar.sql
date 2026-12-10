-- One row per calendar day, from the spine start to a few weeks after today.
-- business_day_index counts Monday-to-Friday days, so "N business days later" becomes
-- simple arithmetic on the index instead of warehouse-specific date functions.

with spine as (

    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="cast('" ~ var('spine_start_date') ~ "' as date)",
        end_date=dbt.dateadd('day', var('spine_days_ahead'), 'current_date')
    ) }}

),

days as (

    select
        cast(date_day as date) as date_day,
        {{ day_of_week('cast(date_day as date)') }} as day_of_week
    from spine

)

select
    date_day,
    day_of_week,
    day_of_week <= 5 as is_business_day,
    sum(case when day_of_week <= 5 then 1 else 0 end) over (
        order by date_day
        rows between unbounded preceding and current row
    ) as business_day_index
from days
