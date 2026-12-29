# Vélib' data platform

Where will there be a bike in Paris later today? This project reads the open Vélib' feed, turns it into
tested tables with **dbt**, forecasts the bikes at about 1,500 stations for the next 3 to 24 hours, and then
checks each forecast against what really happened. **Airflow** runs every step. The warehouse is **DuckDB**
or **Snowflake**, with the same models and tests on both.

**Live:** https://velib-data-platform.onrender.com (free hosting: the first visit can take a minute)

![The live site: stations around Bastille, and one station's bikes with the forecast for the next 24 hours](docs/live.jpg)

## Results

Average miss in bikes, lower is better. For each of the three weeks from 7 to 28 December 2026 the model
learned only from earlier data, then forecast that week: 380,959 forecasts over 260 pairs of snapshots.

| How far ahead | Forecast | Nothing changes | Usual change | Usual level |
|---|---:|---:|---:|---:|
| **All** | **3.98** | 4.77 | 4.26 | 5.11 |
| 2.5 to 6 h | **2.89** | 3.08 | 3.06 | 5.15 |
| 6 to 12 h | **3.68** | 4.44 | 3.84 | 5.18 |
| 12 to 18 h | **4.28** | 5.59 | 4.60 | 5.13 |
| 18 to 24 h | **4.37** | 5.01 | 4.73 | 5.04 |

"Usual change" takes the bikes there now and adds the change usually seen at that station between the two
times of day. It is the bar that matters: the model beats it by 6%, and it beats "nothing changes" by 16%.
The model is retrained daily, so the [live page](https://velib-data-platform.onrender.com/#accuracy) shows
newer numbers.

- **Risk of an empty station:** only a small gain, a Brier score of 0.0291 against 0.0307 for each
  station's own past rate.
- **The 2020-21 archive barely helps.** Training on 616,000 extra pairs from it lowered the error by 0.7% in
  an early experiment, so the daily model learns from current data only.
- **Christmas week is the weak spot.** There the gain over "usual change" shrinks to 1%.

## How it works

```mermaid
flowchart LR
  feed[Vélib' open feed] --> land[(Landing files<br>one per snapshot)]
  old[Older collector<br>since 13 November] --> land
  land --> raw[raw] --> stg[staging] --> marts[marts]
  marts --> model[LightGBM forecast] --> land
  marts --> mon[monitoring:<br>forecast against outcome]
  stg --> mon
  marts & mon & model --> bundle[(Published bundle)] --> app[Dashboard]
```

**Two Airflow DAGs.** [`velib_pipeline`](dags/velib_pipeline.py) runs hourly, from snapshot to published
results. [`velib_archive`](dags/velib_archive.py) runs by hand and loads 11 million readings from 2020-21.

**dbt.** 13 models with 59 data tests and 3 unit tests. They include a type 2 history of every station, an
incremental fact table, and a table that matches each forecast with the closest later snapshot. A failing
test stops the run before anything is published.

**Uneven data, used as it is.** The schedule asks for a snapshot every hour, but GitHub delays or drops many
runs: the median gap is close to 7 hours. Nothing is interpolated. The model learns from pairs of real
snapshots 2.5 to 26 hours apart, with the gap as a feature, so one model covers every horizon.

**Forecasts are logged before their outcome exists.** One test fails if a forecast was issued after the time
it is for. A new model that loses to a simple rule in the backtest is not published.

**The dashboard holds no warehouse access.** It downloads one small bundle, reads the live feed itself and
forecasts from that moment. It keeps working when the warehouse is switched off.

## Run it

Needs Python 3.11. On macOS, LightGBM also needs `brew install libomp`.

```bash
scripts/install.sh                      # two environments: the project, and Airflow
scripts/run_dag.sh velib_pipeline       # everything, from an empty folder, in a few minutes
VELIB_BUNDLE_PATH=serving/bundle.tar.gz .venv/bin/uvicorn velib_platform.app:app
```

Or run Airflow with its scheduler and web page, plus the dashboard: `docker compose up --build`.

Tests: `.venv/bin/pytest` and `.venv/bin/ruff check .`

### On Snowflake

1. `scripts/snowflake_key.sh` creates a key pair in `.secrets/`, which Git ignores, and a copy of
   [`snowflake/setup.sql`](snowflake/setup.sql) with the public key filled in.
2. Run `.secrets/setup.sql` in a Snowflake worksheet. It creates a small warehouse with a monthly limit, a
   role that can reach only this database, and a service user.
3. Set `VELIB_WAREHOUSE=snowflake`, `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER` and `SNOWFLAKE_PRIVATE_KEY_PATH`,
   then run the same DAG.

**Status:** the pipeline runs on DuckDB today. The Snowflake path is written but has not yet run against a
real account.

## In production

[`pipeline.yml`](.github/workflows/pipeline.yml) runs the DAG on GitHub Actions with `airflow dags test`: the
real DAG, without a permanently running scheduler. Raw files are kept on the `landing` branch, so the
warehouse can be rebuilt from nothing. Results go to the `serving` branch.

## Limits

- Six weeks of irregular snapshots, in winter. Summer, strikes and big events are unseen.
- No horizon below 3 hours: there are no snapshots close enough together to check one.
- Stations that report nothing for a day, or are closed, get no forecast.
- The 2020-21 comparison has only a few days per hour on the current side.

## Data

Live feed: [Vélib' Métropole open data](https://www.velib-metropole.fr/donnees-open-data-gbfs-du-service-velib-metropole).
Archive: [lovasoa/historique-velib-opendata](https://github.com/lovasoa/historique-velib-opendata).
Earlier snapshots: [velib-forecasting](https://github.com/luqman304/velib-forecasting).
Map: © OpenStreetMap contributors. Code: MIT.
