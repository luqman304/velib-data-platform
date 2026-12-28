#!/usr/bin/env bash
# Run one DAG from start to end, without a scheduler: scripts/run_dag.sh velib_pipeline
set -euo pipefail
export VELIB_ROOT="${VELIB_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
# Always this project's own Airflow: a shell may export settings that point at another installation.
for v in $(env | grep -o '^AIRFLOW__[A-Z_]*' || true); do unset "$v"; done
export AIRFLOW_HOME="$VELIB_ROOT/airflow-home"
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="sqlite:///$AIRFLOW_HOME/airflow.db"
export AIRFLOW__CORE__DAGS_FOLDER="$VELIB_ROOT/dags" AIRFLOW__CORE__LOAD_EXAMPLES=False
mkdir -p "$AIRFLOW_HOME"
export PYTHONPATH="$VELIB_ROOT/dags"
AIRFLOW="${AIRFLOW_BIN:-$VELIB_ROOT/.venv-airflow/bin/airflow}"
"$AIRFLOW" db migrate >"$AIRFLOW_HOME/migrate.log" 2>&1 || { tail -20 "$AIRFLOW_HOME/migrate.log"; exit 1; }
"$AIRFLOW" dags reserialize >/dev/null
"$AIRFLOW" dags test "$1" | tee "$AIRFLOW_HOME/last_run.log"
# `dags test` ends with code 0 even when a task failed, so the final state is checked here.
grep -q "Marking run <DagRun $1 .*> successful" "$AIRFLOW_HOME/last_run.log"
