"""Take a snapshot of the live Vélib' feed and write it to the landing zone.

The landing zone is append-only: one immutable gzip CSV per snapshot. Loading the same file twice is
therefore always detectable, and the warehouse can be rebuilt from these files alone.

    status/2026-12-28/055824.csv.gz   one row per station
    info/2026-12-28/055824.csv.gz     station names, positions and sizes, written only when they change
"""

from __future__ import annotations

import csv
import gzip
import io
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import requests

from . import config as C

STATUS_FIELDS = ["fetched_at", "station_code", "last_reported", "bikes_mech", "bikes_ebike", "docks",
                 "is_installed", "is_renting", "is_returning"]
INFO_FIELDS = ["fetched_at", "station_code", "capacity", "name", "lat", "lon"]
MIN_STATIONS = 1000  # the network has about 1,500; far fewer means a broken response


class FeedError(RuntimeError):
    pass


def _get(name: str, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            r = requests.get(f"{C.GBFS}/{name}.json", timeout=20)
            r.raise_for_status()
            return r.json()["data"]["stations"]
        except (requests.RequestException, ValueError, KeyError) as e:
            if attempt == retries - 1:
                raise FeedError(f"{name}: {e}") from e
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def parse_status(stations: list[dict], fetched_at: str) -> list[dict]:
    rows = []
    for s in stations:
        # Counts by type come as [{"mechanical": 3}, {"ebike": 2}], in no guaranteed order.
        types: dict[str, int] = {}
        for t in s.get("num_bikes_available_types") or []:
            types.update(t)
        rows.append({
            "fetched_at": fetched_at, "station_code": str(s.get("stationCode", "")),
            "last_reported": s.get("last_reported", ""),
            "bikes_mech": types.get("mechanical", 0), "bikes_ebike": types.get("ebike", 0),
            "docks": s.get("num_docks_available", ""), "is_installed": s.get("is_installed", ""),
            "is_renting": s.get("is_renting", ""), "is_returning": s.get("is_returning", ""),
        })
    return rows


def parse_info(stations: list[dict], fetched_at: str) -> list[dict]:
    return [{
        "fetched_at": fetched_at, "station_code": str(m.get("stationCode", "")),
        "capacity": m.get("capacity", ""), "name": m.get("name", ""),
        "lat": round(float(m.get("lat", 0)), 6), "lon": round(float(m.get("lon", 0)), 6),
    } for m in stations]


def fetch() -> tuple[list[dict], list[dict]]:
    status, info = _get("station_status"), _get("station_information")
    if min(len(status), len(info)) < MIN_STATIONS:
        raise FeedError(f"only {len(status)} statuses and {len(info)} stations in the feed")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return parse_status(status, now), parse_info(info, now)


def path_for(landing: Path, kind: str, fetched_at: str, suffix: str = ".csv.gz") -> Path:
    return landing / kind / fetched_at[:10] / f"{fetched_at[11:19].replace(':', '')}{suffix}"


def write(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    tmp = path.with_suffix(".tmp")  # a crash must not leave half a snapshot under its final name
    tmp.write_bytes(gzip.compress(buf.getvalue().encode(), mtime=0))
    tmp.replace(path)


def read(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _key(rows: list[dict]) -> set[tuple]:
    return {tuple(str(r[f]) for f in INFO_FIELDS[1:]) for r in rows}


def land_info(landing: Path, rows: list[dict]) -> bool:
    earlier = [p for p in sorted((landing / "info").glob("*/*.csv.gz"))
               if p <= path_for(landing, "info", rows[0]["fetched_at"])]
    if earlier and _key(read(earlier[-1])) == _key(rows):
        return False
    write(path_for(landing, "info", rows[0]["fetched_at"]), rows, INFO_FIELDS)
    return True


def extract(landing: Path = C.LANDING) -> Path:
    status, info = fetch()
    path = path_for(landing, "status", status[0]["fetched_at"])
    write(path, status, STATUS_FIELDS)
    land_info(landing, info)
    return path


def import_collector(source: Path, landing: Path = C.LANDING) -> int:
    """Copy snapshots from the older collector (velib-forecasting, branch `snapshots`).

    It keeps one growing file per day; each snapshot becomes its own immutable landing file.
    """
    added = 0
    for kind, fields in (("info", INFO_FIELDS), ("status", STATUS_FIELDS)):
        for day in sorted((source / kind).glob("*.csv.gz")):
            groups: dict[str, list[dict]] = defaultdict(list)
            for row in read(day):
                groups[row["fetched_at"]].append(row)
            for at, rows in sorted(groups.items()):
                path = path_for(landing, kind, at)
                if path.exists():
                    continue
                if kind == "info":
                    land_info(landing, rows)
                else:
                    write(path, rows, fields)
                    added += 1
    return added
