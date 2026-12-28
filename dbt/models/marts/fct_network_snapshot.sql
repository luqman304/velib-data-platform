-- The whole network at each snapshot, without stations that never held a bike.
select
    f.observed_at,
    min(f.observed_local) as observed_local,
    count(*) as stations,
    count(f.bikes) as reliable_stations,
    sum(f.bikes) as bikes,
    sum(f.ebikes) as ebikes,
    avg(f.fill_rate) as avg_fill_rate,
    sum(case when f.bikes = 0 then 1 else 0 end) as empty_stations,
    sum(case when f.free_docks = 0 then 1 else 0 end) as full_stations
from {{ ref('fct_station_availability') }} f
inner join {{ ref('dim_station') }} d on d.station_code = f.station_code and d.has_held_bikes
group by f.observed_at
