-- How each station usually looks, by three-hour block, on weekdays and at weekends.
select
    station_code,
    is_weekend,
    cast(floor(local_hour / 3) * 3 as integer) as from_hour,
    count(bikes) as snapshots,
    avg(fill_rate) as avg_fill_rate,
    avg(case when bikes = 0 then 1.0 when bikes > 0 then 0.0 end) as empty_share,
    avg(case when free_docks = 0 then 1.0 when free_docks > 0 then 0.0 end) as full_share
from {{ ref('fct_station_availability') }}
where is_reliable
group by station_code, is_weekend, cast(floor(local_hour / 3) * 3 as integer)
