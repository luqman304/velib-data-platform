"""Run by hand, after velib_pipeline has run once: load the 11-million-row archive of 2020-21, compare it
with today and publish the comparison."""

from datetime import datetime

from airflow.sdk import DAG
from velib_common import DEFAULTS, step

with DAG(
    "velib_archive", description="Backfill of the 2020-21 archive", schedule=None,
    start_date=datetime(2026, 12, 1), catchup=False, max_active_runs=1, default_args=DEFAULTS,
    tags=["velib", "backfill"], doc_md=__doc__,
):
    step("land_archive") >> step("load_archive") >> step("dbt_archive") >> step("publish_archive") \
        >> step("publish")
