with calendar as (

    select * from {{ ref('int_calendar') }}

)

select
    date_day,
    extract(year from date_day) as year,
    extract(quarter from date_day) as quarter,
    extract(month from date_day) as month,
    extract(day from date_day) as day_of_month,
    day_of_week,
    case day_of_week
        when 1 then 'Monday'
        when 2 then 'Tuesday'
        when 3 then 'Wednesday'
        when 4 then 'Thursday'
        when 5 then 'Friday'
        when 6 then 'Saturday'
        else 'Sunday'
    end as day_name,
    not is_business_day as is_weekend,
    is_business_day,
    business_day_index,
    extract(month from {{ dbt.dateadd('day', 1, 'date_day') }}) != extract(month from date_day)
        as is_month_end,
    cast({{ dbt.date_trunc('month', 'date_day') }} as date) as month_start_date
from calendar
