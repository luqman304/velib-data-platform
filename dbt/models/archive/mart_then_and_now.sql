-- The daily rhythm of the network under the 2020-21 curfews and now. Each day counts once per hour.
with then_hours as (
    select
        cast(observed_local as date) as day,
        cast(extract(hour from observed_local) as integer) as local_hour,
        {{ iso_weekday('observed_local') }} >= 6 as is_weekend,
        avg(fill_rate) as fill_rate,
        avg(case when bikes = 0 then 1.0 else 0.0 end) as empty_share
    from {{ ref('fct_archive_availability') }}
    group by 1, 2, 3
),
now_hours as (
    select
        cast(observed_local as date) as day,
        cast(extract(hour from observed_local) as integer) as local_hour,
        {{ iso_weekday('observed_local') }} >= 6 as is_weekend,
        avg(avg_fill_rate) as fill_rate,
        avg(empty_stations / cast(reliable_stations as double)) as empty_share
    from {{ ref('fct_network_snapshot') }}
    group by 1, 2, 3
),
both_periods as (
    select '2020-21' as period, * from then_hours
    union all
    select 'now' as period, * from now_hours
)
select
    period,
    is_weekend,
    local_hour,
    count(*) as days,
    avg(fill_rate) as avg_fill_rate,
    avg(empty_share) as empty_share
from both_periods
group by period, is_weekend, local_hour
