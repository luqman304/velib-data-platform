-- The full station list as it stood each time anything in it changed.
with ranked as (
    select *, row_number() over (partition by fetched_at, station_code order by loaded_at) as rn
    from {{ source('raw', 'station_information') }}
    where station_code is not null and station_code <> ''
)
select fetched_at as seen_at, station_code, trim(name) as station_name, capacity, lat, lon
from ranked
where rn = 1
