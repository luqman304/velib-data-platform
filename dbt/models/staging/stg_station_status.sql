-- One row per station and snapshot, typed. A file loaded twice cannot create duplicates past this point.
with ranked as (
    select *, row_number() over (partition by fetched_at, station_code order by loaded_at) as rn
    from {{ source('raw', 'station_status') }}
    where station_code is not null and station_code <> ''
)
select
    fetched_at as observed_at,
    station_code,
    {{ from_epoch('last_reported') }} as reported_at,
    bikes_mech as mechanical_bikes,
    bikes_ebike as ebikes,
    bikes_mech + bikes_ebike as bikes,
    docks as free_docks,
    is_installed = 1 and is_renting = 1 as is_renting,
    is_installed = 1 and is_returning = 1 as is_returning,
    loaded_at
from ranked
where rn = 1
