-- A forecast written after the fact would make the accuracy numbers meaningless.
select * from {{ ref('stg_forecasts') }} where issued_at >= target_at
