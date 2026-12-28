#!/usr/bin/env bash
# Two environments: dbt and Airflow pin conflicting versions of the same libraries.
set -euo pipefail
cd "$(dirname "$0")/.."
AIRFLOW=3.4.1
python3.11 -m venv .venv
.venv/bin/pip install -q -e '.[pipeline,dev]'
python3.11 -m venv .venv-airflow
.venv-airflow/bin/pip install -q "apache-airflow==$AIRFLOW" \
  --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-$AIRFLOW/constraints-3.11.txt"
