-- Fewer than 80% usable stations means that the feed, not the city, has changed.
{{ config(severity='warn') }}
select * from {{ ref('fct_network_snapshot') }} where reliable_stations < 0.8 * stations
