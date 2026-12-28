-- Accuracy of the forecasts that were really published, by day and by how far ahead they looked.
select
    cast({{ paris_time('observed_at') }} as date) as day,
    case when horizon_h <= 6 then '3 to 6 h' when horizon_h <= 12 then '6 to 12 h'
        when horizon_h <= 18 then '12 to 18 h' else '18 to 24 h' end as band,
    count(*) as forecasts,
    avg(abs_error) as mae,
    avg(abs_error_no_change) as mae_no_change
from {{ ref('fct_forecast_outcome') }}
group by 1, 2
