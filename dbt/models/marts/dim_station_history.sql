-- Every version of a station (type 2 history): a new row starts when its name, size or position changes.
with changes as (
    select
        *,
        lag(capacity) over (partition by station_code order by seen_at) as prev_capacity,
        lag(station_name) over (partition by station_code order by seen_at) as prev_name,
        lag(lat) over (partition by station_code order by seen_at) as prev_lat,
        lag(lon) over (partition by station_code order by seen_at) as prev_lon,
        row_number() over (partition by station_code order by seen_at) as rn
    from {{ ref('stg_station_information') }}
),
versions as (
    select * from changes
    where rn = 1
        or capacity <> prev_capacity or station_name <> prev_name
        or lat <> prev_lat or lon <> prev_lon
)
select
    station_code,
    station_name,
    capacity,
    lat,
    lon,
    row_number() over (partition by station_code order by seen_at) as version,
    seen_at as valid_from,
    lead(seen_at) over (partition by station_code order by seen_at) as valid_to
from versions
