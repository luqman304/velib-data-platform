"""The steps of the pipeline. Airflow runs each as its own task: `python -m velib_platform.steps <name>`.

Exit code 99 means "nothing to do", which Airflow shows as skipped.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests

from . import archive, feed
from . import config as C
from . import forecast as fc
from .warehouse import connect

SKIP = 99
RETRAIN_AFTER_H = 20
TRAIN_DAYS = 60
COLLECTOR = os.environ.get(
    "VELIB_COLLECTOR_URL",
    "https://codeload.github.com/luqman304/velib-forecasting/tar.gz/refs/heads/snapshots")

OBSERVATIONS = """
select f.observed_at, f.station_code, f.bikes
from marts.fct_station_availability f
inner join marts.dim_station d on d.station_code = f.station_code and d.has_held_bikes and d.is_in_feed
where f.observed_at >= (select max(observed_at) from marts.fct_station_availability) - interval '{days} days'
"""
STATIONS = """
select station_code, station_name, capacity, lat, lon
from marts.dim_station where has_held_bikes and is_in_feed and capacity > 0
"""


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def extract() -> int:
    print("landed", feed.extract())
    return 0


def import_collector() -> int:
    """Snapshots taken by the older collector fill the hours between this pipeline's own runs."""
    try:
        r = requests.get(COLLECTOR, timeout=60)
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"collector not reachable, continuing without it: {e}")  # extra data, never a blocker
        return SKIP
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(r.content)) as tar:
            tar.extractall(tmp, filter="data")
        (source,) = Path(tmp).glob("*/data")
        n = feed.import_collector(source)
    print(f"{n} new snapshots")
    return 0 if n else SKIP


def _load(*tables: str) -> int:
    db = connect()
    try:
        db.setup()
        for t in tables:
            print(f"{db.name}: {db.load(t, C.LANDING):,} new rows in raw.{t}")
    finally:
        db.close()
    return 0


def load_raw() -> int:
    return _load("station_status", "station_information", "forecasts")


def load_forecasts() -> int:
    return _load("forecasts")


def dbt(name: str, *args: str) -> int:
    exe = Path(sys.executable).parent / "dbt"
    env = os.environ | {"VELIB_DUCKDB": str(C.DUCKDB_PATH), "VELIB_WAREHOUSE": C.WAREHOUSE}
    code = subprocess.run([str(exe), "--no-use-colors", *args, "--profiles-dir", "."], cwd=C.DBT_DIR,
                          env=env).returncode
    results = C.DBT_DIR / "target" / "run_results.json"
    if args[0] == "build" and results.exists():
        shutil.copy(results, results.with_name(f"results_{name}.json"))
    return code


def dbt_freshness() -> int:
    return dbt("freshness", "source", "freshness", "--select", "source:raw.station_status")


def dbt_staging() -> int:
    return dbt("staging", "build", "--select", "path:models/staging",
               "source:raw.station_status", "--exclude", "stg_forecasts")


def dbt_marts() -> int:
    return dbt("marts", "build", "--select", "path:models/marts")


def dbt_monitoring() -> int:
    return dbt("monitoring", "build", "--select", "stg_forecasts+", "path:models/monitoring")


def dbt_archive() -> int:
    return dbt("archive", "build", "--select", "path:models/archive")


def dbt_docs() -> int:
    return dbt("docs", "docs", "generate", "--static", "--exclude", "path:models/archive")


def history(days: int) -> fc.History:
    db = connect()
    try:
        return fc.History.from_frame(db.query(OBSERVATIONS.format(days=days)), db.query(STATIONS))
    finally:
        db.close()


def train() -> int:
    """Backtest and refit, at most once a day. A model that loses to a simple rule is never published."""
    report_path, model_dir = C.SERVING / "backtest.json", C.SERVING / "model"
    old = json.loads(report_path.read_text()) if report_path.exists() else None
    if old and now() - datetime.fromisoformat(old["trained_at"]) < pd.Timedelta(hours=RETRAIN_AFTER_H):
        print("model is recent enough")
        return SKIP
    pairs = fc.FeatureBuilder(history(TRAIN_DAYS)).pairs()
    report = fc.backtest(pairs)
    print(json.dumps(report["mae"], indent=1))
    if not fc.beats_baselines(report):
        print("the new model does not beat the simple rules; keeping the current one")
        return SKIP if old else 1
    fc.Model.fit(pairs).save(model_dir)
    trained = now()
    report |= {"trained_at": trained.isoformat(), "model_version": trained.strftime("%Y%m%d-%H%M"),
               "training_rows": len(pairs)}
    report_path.write_text(json.dumps(report, indent=1))
    return 0


def forecast() -> int:
    h = history(28)
    origin = h.ts[-1]
    age = pd.Timestamp(now()) - origin
    if age > pd.Timedelta(hours=1):
        raise RuntimeError(f"latest snapshot is {age} old: refusing to publish a forecast from it")
    path = feed.path_for(C.LANDING, "forecasts", origin.strftime("%Y-%m-%dT%H:%M:%SZ"), ".parquet")
    if path.exists():
        print("already forecast from this snapshot")
        return SKIP
    report = json.loads((C.SERVING / "backtest.json").read_text())
    f = fc.predict_from(h, fc.Model.load(C.SERVING / "model"))
    f = pd.DataFrame({
        "issued_at": pd.Timestamp(now()).tz_localize(None).as_unit("us"),
        "origin_at": origin.tz_localize(None).as_unit("us"),
        "station_code": f["station_code"].astype(str), "horizon_h": f["horizon_h"].astype("int32"),
        "predicted_bikes": f["predicted_bikes"].round(1), "p_no_bike": f["p_no_bike"].round(3),
        "model_version": report["model_version"],
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    f.to_parquet(path, index=False, compression="zstd")
    print(f"{len(f):,} forecasts from {origin}")
    return 0


def land_archive() -> int:
    kept, dropped = archive.land()
    print(f"{kept:,} rows kept, {dropped:,} unreadable rows dropped")
    return 0


def load_archive() -> int:
    return _load("archive_status")


def publish_archive() -> int:
    from .publish import archive_summary

    db = connect()
    try:
        C.SERVING.mkdir(parents=True, exist_ok=True)
        (C.SERVING / "archive.json").write_text(json.dumps(archive_summary(db)))
    finally:
        db.close()
    return 0


def publish() -> int:
    from .publish import publish as run

    db = connect()
    try:
        print("published", run(db, history(28), db.query(STATIONS)))
    finally:
        db.close()
    return 0


STEPS = {f.__name__: f for f in (
    extract, import_collector, load_raw, dbt_freshness, dbt_staging, dbt_marts, train, forecast,
    load_forecasts, dbt_monitoring, dbt_docs, publish, land_archive, load_archive, dbt_archive,
    publish_archive)}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in STEPS:
        print("usage: python -m velib_platform.steps", "|".join(STEPS), file=sys.stderr)
        return 2
    return STEPS[sys.argv[1]]()


if __name__ == "__main__":
    sys.exit(main())
