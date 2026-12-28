"""Turn the marts into one small bundle that the public app downloads.

The app never talks to the warehouse, so it stays up whatever happens to the warehouse account.
"""

from __future__ import annotations

import json
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from . import config as C
from .forecast import History

LAYERS = {"staging": 1, "marts": 2, "monitoring": 3, "archive": 3}


def records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", date_format="iso"))


def lineage(target: Path) -> dict:
    """Models, their parents and the result of every test in this run, from dbt's own artifacts."""
    manifest = json.loads((target / "manifest.json").read_text())
    status = {}
    for f in ("staging", "marts", "monitoring"):
        path = target / f"results_{f}.json"
        if path.exists():
            status |= {r["unique_id"]: r["status"] for r in json.loads(path.read_text())["results"]}
    nodes, tests = {}, {}
    for uid, n in manifest["sources"].items():
        if n["name"] != "archive_status":
            nodes[uid] = {"name": f"raw.{n['name']}", "layer": 0, "parents": [], "about": n["description"]}
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] == "model" and "archive" not in n["tags"]:
            nodes[uid] = {"name": n["name"], "layer": LAYERS[n["schema"]], "about": n["description"],
                          "parents": n["depends_on"]["nodes"]}
        elif n["resource_type"] == "test":
            owner = n.get("attached_node") or next(iter(n["depends_on"]["nodes"]), None)
            tests.setdefault(owner, []).append(status.get(uid, "not run"))
    for uid, n in manifest.get("unit_tests", {}).items():
        tests.setdefault(n["depends_on"]["nodes"][0], []).append(status.get(uid, "not run"))
    for uid, n in nodes.items():
        n["parents"] = [nodes[p]["name"] for p in n["parents"] if p in nodes]
        got = tests.get(uid, [])
        n["tests"], n["passed"] = len(got), sum(s in ("pass", "success") for s in got)
    return {"nodes": list(nodes.values()),
            "tests": sum(n["tests"] for n in nodes.values()),
            "passed": sum(n["passed"] for n in nodes.values())}


def archive_summary(db) -> dict:
    return {
        "rows": int(db.query("select count(*) as n from raw.archive_status")["n"][0]),
        "by_hour": records(db.query("select * from archive.mart_then_and_now order by period, is_weekend, "
                                    "local_hour")),
    }


def publish(db, h: History, stations: pd.DataFrame, serving: Path = C.SERVING) -> Path:
    out = serving / "bundle"
    out.mkdir(parents=True, exist_ok=True)
    hist = pd.DataFrame(h.bikes, index=h.ts, columns=h.stations.index).astype("float32")
    hist.to_parquet(out / "history.parquet", compression="zstd")
    stations.sort_values("station_code").to_parquet(out / "stations.parquet", index=False)
    archive = serving / "archive.json"
    raw = db.query("select count(*) as n, count(distinct fetched_at) as s, min(fetched_at) as a "
                   "from raw.station_status")
    dashboard = {
        "built_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "warehouse": db.name,
        "raw": {"rows": int(raw["n"][0]), "snapshots": int(raw["s"][0]),
                "since": pd.Timestamp(raw["a"][0]).isoformat()},
        "network": records(db.query("select * from marts.fct_network_snapshot order by observed_at")),
        "coverage": records(db.query("select * from monitoring.mart_snapshot_coverage order by day")),
        "live_accuracy": records(db.query("select * from monitoring.mart_forecast_accuracy order by day")),
        "backtest": json.loads((serving / "backtest.json").read_text()),
        "archive": json.loads(archive.read_text()) if archive.exists() else None,
        "lineage": lineage(C.DBT_DIR / "target"),
    }
    (out / "dashboard.json").write_text(json.dumps(dashboard))
    docs = C.DBT_DIR / "target" / "static_index.html"
    if docs.exists():
        (out / "dbt_docs.html").write_bytes(docs.read_bytes())
    tmp = serving / "bundle.tmp"
    with tarfile.open(tmp, "w:gz") as tar:
        for p in sorted(out.iterdir()):
            tar.add(p, p.name)
        for p in sorted((serving / "model").iterdir()):
            tar.add(p, f"model/{p.name}")
    return tmp.replace(serving / "bundle.tar.gz")
