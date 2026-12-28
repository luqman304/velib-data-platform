-- Every published forecast that can be checked: the snapshot closest to its target time, at most
-- 30 minutes away, next to what "nothing changes" would have said.
with runs as (
    select distinct origin_at, horizon_h, target_at from {{ ref('stg_forecasts') }}
),
snapshots as (select observed_at from {{ ref('fct_network_snapshot') }}),
candidates as (
    select
        r.*,
        s.observed_at,
        abs({{ dbt.datediff('r.target_at', 's.observed_at', 'second') }}) as seconds_off
    from runs r
    inner join snapshots s
        on s.observed_at between {{ dbt.dateadd('minute', -30, 'r.target_at') }}
        and {{ dbt.dateadd('minute', 30, 'r.target_at') }}
),
closest as (
    select *, row_number() over (partition by origin_at, horizon_h order by seconds_off, observed_at) as rn
    from candidates
)
select
    f.origin_at,
    f.station_code,
    f.horizon_h,
    f.target_at,
    c.observed_at,
    f.model_version,
    f.predicted_bikes,
    f.p_no_bike,
    o.bikes as bikes_at_origin,
    a.bikes as actual_bikes,
    abs(f.predicted_bikes - a.bikes) as abs_error,
    abs(o.bikes - a.bikes) as abs_error_no_change
from {{ ref('stg_forecasts') }} f
inner join closest c on c.origin_at = f.origin_at and c.horizon_h = f.horizon_h and c.rn = 1
inner join {{ ref('fct_station_availability') }} a
    on a.observed_at = c.observed_at and a.station_code = f.station_code and a.bikes is not null
inner join {{ ref('fct_station_availability') }} o
    on o.observed_at = f.origin_at and o.station_code = f.station_code and o.bikes is not null
