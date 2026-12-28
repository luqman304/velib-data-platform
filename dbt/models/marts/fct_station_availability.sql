{{ config(materialized='incremental', unique_key=['observed_at', 'station_code'], on_schema_change='fail') }}
-- The clean fact table: one row per station and snapshot, with the station's size at that moment.
-- `bikes` is empty when the number cannot be trusted: station closed, or silent for more than a day.
with status as (
    select * from {{ ref('stg_station_status') }}
    {% if is_incremental() %}
    -- By load time, not snapshot time, so that snapshots arriving late are still picked up.
    where loaded_at > (select max(loaded_at) from {{ this }})
    {% endif %}
),
first_version as (
    select station_code, min(valid_from) as valid_from from {{ ref('dim_station_history') }} group by station_code
),
joined as (
    select
        s.*,
        h.capacity,
        {{ paris_time('s.observed_at') }} as observed_local,
        {{ dbt.datediff('s.reported_at', 's.observed_at', 'minute') }} as minutes_silent
    from status s
    inner join first_version f on f.station_code = s.station_code
    inner join {{ ref('dim_station_history') }} h
        on h.station_code = s.station_code
        -- A snapshot older than the first known version takes that first version.
        and (h.valid_from <= s.observed_at or h.valid_from = f.valid_from)
        and (h.valid_to is null or h.valid_to > s.observed_at)
),
flagged as (
    select *, is_renting and minutes_silent <= 1440 as is_reliable from joined
)
select
    observed_at,
    station_code,
    observed_local,
    cast(extract(hour from observed_local) as integer) as local_hour,
    {{ iso_weekday('observed_local') }} >= 6 as is_weekend,
    capacity,
    case when is_reliable then bikes end as bikes,
    case when is_reliable then mechanical_bikes end as mechanical_bikes,
    case when is_reliable then ebikes end as ebikes,
    case when is_reliable and is_returning then free_docks end as free_docks,
    case when is_reliable and capacity > 0 then least(bikes / cast(capacity as double), 1) end as fill_rate,
    is_reliable,
    minutes_silent,
    loaded_at
from flagged
