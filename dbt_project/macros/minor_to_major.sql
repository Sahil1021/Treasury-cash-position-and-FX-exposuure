{#
  Convert an integer amount in minor units (pence, cents, yen) to a decimal amount in the
  currency's major unit, using the ISO 4217 exponent: 3144 with exponent 2 -> 31.44,
  3173 with exponent 0 -> 3173. Kept as an exact decimal, never a float, because it is money.
#}
{% macro minor_to_major(amount_column, exponent_column) -%}
    cast({{ amount_column }} as {{ dbt.type_numeric() }})
        / cast(power(10, {{ exponent_column }}) as {{ dbt.type_numeric() }})
{%- endmacro %}
