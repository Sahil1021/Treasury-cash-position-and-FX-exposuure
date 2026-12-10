-- ECB reference rates as published: units of quote currency per 1 EUR, business days only.
-- EUR itself is not in the feed, so it is added with a rate of 1 for every published day.

with source as (

    select * from {{ source('raw', 'fx_rates') }}

),

published as (

    select
        rate_date,
        base_currency as base_currency_code,
        quote_currency as quote_currency_code,
        cast(rate as {{ dbt.type_float() }}) as units_per_eur,
        _loaded_at as loaded_at
    from source

),

euro as (

    select distinct
        rate_date,
        base_currency_code,
        base_currency_code as quote_currency_code,
        cast(1 as {{ dbt.type_float() }}) as units_per_eur,
        loaded_at
    from published

)

select * from published
union all
select * from euro
