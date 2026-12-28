-- 2020-21 archive, cleaned with the same rules as the live data as far as it allows: it has no station
-- id (the coordinates are the key) and no last-report time.
with ranked as (
    select
        *,
        bikes_mech + bikes_ebike as bikes,
        row_number() over (partition by ts, station_key order by loaded_at) as rn
    from {{ source('raw', 'archive_status') }}
    where operative and capacity > 0
)
select
    ts as observed_at,
    {{ paris_time('ts') }} as observed_local,
    station_key,
    capacity,
    bikes,
    least(bikes / cast(capacity as double), 1) as fill_rate
from ranked
where rn = 1
