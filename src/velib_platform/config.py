"""Paths and settings. Everything can be overridden from the environment."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("VELIB_ROOT", Path(__file__).resolve().parents[2]))
LANDING = Path(os.environ.get("VELIB_LANDING", ROOT / "landing"))
SERVING = Path(os.environ.get("VELIB_SERVING", ROOT / "serving"))
DUCKDB_PATH = Path(os.environ.get("VELIB_DUCKDB", ROOT / "warehouse" / "velib.duckdb"))
DBT_DIR = ROOT / "dbt"
WAREHOUSE = os.environ.get("VELIB_WAREHOUSE", "duckdb")  # duckdb | snowflake

GBFS = "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole"
ARCHIVE_URL = "https://github.com/lovasoa/historique-velib-opendata/releases/download/new/stations.zip"
TZ = "Europe/Paris"

# Snapshots arrive every few hours (GitHub delays scheduled jobs), so horizons start at 3 h: shorter
# ones cannot be checked against what really happened.
HORIZONS = list(range(3, 25))
