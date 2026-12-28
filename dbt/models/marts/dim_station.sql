-- Stations as they are now.
with last_seen as (
    select station_code, min(observed_at) as first_seen_at, max(observed_at) as last_seen_at, max(bikes) as most_bikes
    from {{ ref('stg_station_status') }}
    group by station_code
),
feed as (select max(observed_at) as latest_at from {{ ref('stg_station_status') }})
select
    h.station_code,
    h.station_name,
    h.capacity,
    h.lat,
    h.lon,
    h.version as versions,
    s.first_seen_at,
    s.last_seen_at,
    coalesce(s.last_seen_at = f.latest_at, false) as is_in_feed,
    -- Event stations and sites not opened yet stay in the feed for weeks with no bike at all.
    coalesce(s.most_bikes > 0, false) as has_held_bikes
from {{ ref('dim_station_history') }} h
left join last_seen s on s.station_code = h.station_code
cross join feed f
where h.valid_to is null
