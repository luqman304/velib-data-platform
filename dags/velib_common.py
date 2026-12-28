"""Shared by the DAGs: each step runs in the project's own Python environment, not in Airflow's."""

import os
from datetime import timedelta

from airflow.providers.standard.operators.bash import BashOperator

ROOT = os.environ["VELIB_ROOT"]
PYTHON = os.environ.get("VELIB_PYTHON", f"{ROOT}/.venv/bin/python")
DEFAULTS = {"retries": 2, "retry_delay": timedelta(minutes=2), "execution_timeout": timedelta(minutes=20)}


def step(name: str, **kwargs) -> BashOperator:
    # Exit code 99 means "nothing to do" and shows the task as skipped.
    return BashOperator(task_id=name, bash_command=f'"{PYTHON}" -m velib_platform.steps {name}', cwd=ROOT,
                        append_env=True, skip_on_exit_code=99, **kwargs)
