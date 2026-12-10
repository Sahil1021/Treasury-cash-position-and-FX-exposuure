{#
  ISO day of week, 1 = Monday ... 7 = Sunday, computed the same way on every warehouse.
  Built-in functions disagree (BigQuery counts Sunday as 1, Snowflake depends on a session
  setting), so count days from a known Monday instead.
#}
{% macro day_of_week(date_column) -%}
    (mod({{ dbt.datediff("cast('" ~ var('reference_monday') ~ "' as date)", date_column, 'day') }}, 7) + 1)
{%- endmacro %}
