with ranked as (
    select
        *,
        row_number() over (
            partition by origin_at, station_code, horizon_h order by issued_at desc, loaded_at desc
        ) as rn
    from {{ source('raw', 'forecasts') }}
)
select
    issued_at,
    origin_at,
    {{ dbt.dateadd('hour', 'horizon_h', 'origin_at') }} as target_at,
    station_code,
    horizon_h,
    predicted_bikes,
    p_no_bike,
    model_version
from ranked
where rn = 1
