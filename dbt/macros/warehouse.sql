{# The few places where DuckDB and Snowflake differ. #}

{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ (custom_schema_name or target.schema) | trim }}
{%- endmacro %}

{% macro paris_time(ts) %}{{ return(adapter.dispatch('paris_time', 'velib')(ts)) }}{% endmacro %}
{% macro default__paris_time(ts) %}timezone('Europe/Paris', timezone('UTC', {{ ts }})){% endmacro %}
{% macro snowflake__paris_time(ts) %}convert_timezone('UTC', 'Europe/Paris', {{ ts }}){% endmacro %}

{% macro from_epoch(s) %}{{ return(adapter.dispatch('from_epoch', 'velib')(s)) }}{% endmacro %}
{% macro default__from_epoch(s) %}make_timestamp({{ s }} * 1000000){% endmacro %}
{% macro snowflake__from_epoch(s) %}to_timestamp_ntz({{ s }}){% endmacro %}

{# 1 = Monday ... 7 = Sunday on both. #}
{% macro iso_weekday(ts) %}{{ return(adapter.dispatch('iso_weekday', 'velib')(ts)) }}{% endmacro %}
{% macro default__iso_weekday(ts) %}isodow({{ ts }}){% endmacro %}
{% macro snowflake__iso_weekday(ts) %}dayofweekiso({{ ts }}){% endmacro %}
