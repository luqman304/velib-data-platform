select a.station_code, a.version
from {{ ref('dim_station_history') }} a
inner join {{ ref('dim_station_history') }} b
    on a.station_code = b.station_code and a.version < b.version
where a.valid_to is null or a.valid_to > b.valid_from
