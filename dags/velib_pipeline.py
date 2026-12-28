"""Hourly: snapshot, load, transform, forecast, check the earlier forecasts, publish."""

from datetime import datetime

from airflow.sdk import DAG
from velib_common import DEFAULTS, step

with DAG(
    "velib_pipeline",
    description="Live Vélib' availability: from the open feed to a checked forecast",
    schedule="5 * * * *", start_date=datetime(2026, 12, 1), catchup=False, max_active_runs=1,
    default_args=DEFAULTS, tags=["velib"], doc_md=__doc__,
):
    # A step marked none_failed still runs when the one before it had nothing to do.
    go = {"trigger_rule": "none_failed"}
    load = step("load_raw", **go)
    [step("extract"), step("import_collector")] >> load
    marts = step("dbt_marts")
    load >> step("dbt_freshness") >> step("dbt_staging") >> marts
    marts >> step("train") >> step("forecast", **go) >> step("load_forecasts", **go) \
        >> step("dbt_monitoring", **go) >> step("dbt_docs", **go) >> step("publish", **go)
