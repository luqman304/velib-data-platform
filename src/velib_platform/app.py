"""Public dashboard: the live feed, a forecast made from it on request, and how good that forecast is.

It holds no warehouse credentials. Everything it needs comes from the bundle the pipeline publishes and
from the open Vélib' feed.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import tarfile
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config as C
from . import feed
from .forecast import FeatureBuilder, History, Model

log = logging.getLogger("velib")
WEB = C.ROOT / "web"
BUNDLE_URL = os.environ.get(
    "VELIB_BUNDLE_URL",
    "https://raw.githubusercontent.com/luqman304/velib-data-platform/serving/bundle.tar.gz")
BUNDLE_TTL, LIVE_TTL = 600, 120


class Bundle:
    def __init__(self, data: bytes, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(folder, filter="data")
        hist = pd.read_parquet(folder / "history.parquet")
        self.stations = pd.read_parquet(folder / "stations.parquet").set_index("station_code")
        st = self.stations[["capacity", "lat", "lon"]].astype("float32").reindex(hist.columns)
        self.history = History(pd.DatetimeIndex(hist.index), hist.to_numpy("float32"), st)
        self.model = Model.load(folder / "model")
        self.dashboard = json.loads((folder / "dashboard.json").read_text())
        self.docs = folder / "dbt_docs.html"


class State:
    """The current bundle and the current live snapshot, each refreshed when it gets old."""

    def __init__(self, cache: Path):
        self.cache = cache
        self.lock = threading.RLock()
        self.bundle: Bundle | None = None
        self.etag, self.checked = None, 0.0
        self.live_at, self.live = 0.0, None
        self.forecasts: dict[int, pd.DataFrame] = {}

    def _download(self) -> None:
        if path := os.environ.get("VELIB_BUNDLE_PATH"):  # local runs
            data, etag = Path(path).read_bytes(), str(Path(path).stat().st_mtime)
            if etag == self.etag:
                return
        else:
            r = requests.get(BUNDLE_URL, timeout=30,
                             headers={"If-None-Match": self.etag} if self.etag else {})
            if r.status_code == 304:
                return
            r.raise_for_status()
            data, etag = r.content, r.headers.get("etag")
        folder = self.cache / str(time.time_ns())
        self.bundle = Bundle(data, folder)
        for old in self.cache.iterdir():
            if old != folder:
                shutil.rmtree(old, ignore_errors=True)
        self.etag, self.live_at = etag, 0.0

    def get_bundle(self) -> Bundle:
        with self.lock:
            if time.time() - self.checked > BUNDLE_TTL:
                try:
                    self._download()
                    self.checked = time.time()
                except Exception:
                    log.exception("bundle refresh failed")
                    self.checked = time.time() - BUNDLE_TTL + 60  # try again in a minute
            if self.bundle is None:
                raise HTTPException(503, "The published data could not be loaded. Try again in a minute.")
            return self.bundle

    def snapshot(self) -> dict:
        """The feed right now, or the pipeline's last snapshot when the feed does not answer."""
        b = self.get_bundle()
        with self.lock:
            if self.live and time.time() - self.live_at < LIVE_TTL:
                return self.live
            h, detail, is_live = b.history, None, False
            try:
                df = pd.DataFrame(feed.fetch()[0]).set_index("station_code")
                df = df[~df.index.duplicated()]
                at = pd.Timestamp(df["fetched_at"].iloc[0])
                ok = (df["is_installed"] == 1) & (df["is_renting"] == 1) \
                    & (at.timestamp() - pd.to_numeric(df["last_reported"], errors="coerce") <= 86400)
                bikes = (df["bikes_mech"] + df["bikes_ebike"]).where(ok).astype("float32")
                h, detail, is_live = b.history.with_snapshot(at, bikes), df, True
            except (feed.FeedError, KeyError, ValueError):
                log.exception("live feed unavailable, using the last published snapshot")
            self.live = {"history": h, "detail": detail, "is_live": is_live, "at": h.ts[-1],
                         "features": FeatureBuilder(h)}
            self.live_at, self.forecasts = time.time(), {}
            return self.live

    def forecast(self, horizon: int) -> pd.DataFrame:
        with self.lock:
            s = self.snapshot()
            if horizon not in self.forecasts:
                h = s["history"]
                x = s["features"].rows(len(h.ts) - 1, h.ts[-1] + pd.Timedelta(hours=horizon))
                x.index = h.stations.index
                x = x.dropna(subset=["bikes"])
                bikes, empty = self.bundle.model.predict(x, threads=1)
                self.forecasts[horizon] = pd.DataFrame({"bikes": bikes, "p_no_bike": empty}, index=x.index)
            return self.forecasts[horizon]


def num(v, digits: int = 1):
    return None if v is None or not np.isfinite(v) else round(float(v), digits)


def create_app(cache: Path | None = None) -> FastAPI:
    state = State(cache or Path(os.environ.get("VELIB_CACHE", "/tmp/velib-cache")))
    app = FastAPI(title="Vélib' data platform", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.velib = state

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/api/stations")
    def stations():
        """Every station as it is now."""
        b, s = state.get_bundle(), state.snapshot()
        bikes = pd.Series(s["history"].bikes[-1], index=s["history"].stations.index)
        out = []
        for code, st in b.stations.iterrows():
            row = {"code": code, "name": st["station_name"], "lat": st["lat"], "lon": st["lon"],
                   "capacity": int(st["capacity"]), "bikes": num(bikes.get(code, np.nan), 0)}
            if s["detail"] is not None and code in s["detail"].index:
                d = s["detail"].loc[code]
                row |= {"ebikes": int(d["bikes_ebike"]), "docks": int(d["docks"])}
            out.append(row)
        return {"at": s["at"].isoformat(), "is_live": s["is_live"], "stations": out}

    @app.get("/api/forecast/{horizon}")
    def forecast(horizon: int):
        """Expected bikes at every station, `horizon` hours from now."""
        if horizon not in C.HORIZONS:
            raise HTTPException(422, f"The horizon must be {C.HORIZONS[0]} to {C.HORIZONS[-1]} hours.")
        f = state.forecast(horizon)
        s = state.snapshot()
        return {"from": s["at"].isoformat(), "for": (s["at"] + pd.Timedelta(hours=horizon)).isoformat(),
                "stations": {c: [num(b), num(p, 3)] for c, b, p in
                             zip(f.index, f["bikes"], f["p_no_bike"], strict=True)}}

    @app.get("/api/station/{code}")
    def station(code: str):
        """One station: the last week as observed, and the next 24 hours as forecast."""
        b, s = state.get_bundle(), state.snapshot()
        if code not in b.stations.index:
            raise HTTPException(404, "There is no station with this code.")
        with state.lock:
            h, fb = s["history"], s["features"]
            j = h.stations.index.get_loc(code)
            recent = h.ts >= h.ts[-1] - pd.Timedelta(days=7)
            future = []
            if np.isfinite(h.bikes[-1, j]):
                x = pd.concat([fb.rows(len(h.ts) - 1, h.ts[-1] + pd.Timedelta(hours=k)).iloc[[j]]
                               for k in C.HORIZONS])
                bikes, empty = b.model.predict(x, threads=1)
                future = [{"at": (h.ts[-1] + pd.Timedelta(hours=k)).isoformat(), "bikes": num(v),
                           "p_no_bike": num(p, 3)} for k, v, p in zip(C.HORIZONS, bikes, empty, strict=True)]
        st = b.stations.loc[code]
        return {"code": code, "name": st["station_name"], "capacity": int(st["capacity"]),
                "observed": [{"at": t.isoformat(), "bikes": num(v, 0)}
                             for t, v in zip(h.ts[recent], h.bikes[recent, j], strict=True)
                             if np.isfinite(v)],
                "forecast": future}

    @app.get("/api/dashboard")
    def dashboard():
        return JSONResponse(state.get_bundle().dashboard)

    @app.get("/dbt-docs", response_class=HTMLResponse)
    def dbt_docs():
        return FileResponse(state.get_bundle().docs, media_type="text/html")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


app = create_app()
