-- How often the feed was really sampled: the number that limits everything built on it.
with gaps as (
    select
        observed_at,
        cast(observed_local as date) as day,
        reliable_stations,
        {{ dbt.datediff('lag(observed_at) over (order by observed_at)', 'observed_at', 'minute') }} as gap_minutes
    from {{ ref('fct_network_snapshot') }}
)
select
    day,
    count(*) as snapshots,
    max(gap_minutes) as longest_gap_minutes,
    min(reliable_stations) as fewest_reliable_stations
from gaps
group by day
