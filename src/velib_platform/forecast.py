"""Availability forecast learned from irregular snapshots.

Snapshots are hours apart and never evenly spaced, so there is no regular series to build lags on.
Instead, each training row is a pair of real snapshots 2.5 to 26 hours apart: the model sees the state at
the first and predicts the change in fill rate up to the second. The gap itself is a feature, so one
model covers every horizon. Nothing is interpolated, and every feature only uses data up to the origin.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import config as C

FEATURES = ["gap", "fill", "bikes", "capacity", "lat", "lon", "hour_origin", "hour_target", "dow_origin",
            "dow_target", "usual_origin", "usual_target", "usual_change", "mean_fill", "sd_fill",
            "empty_share", "network_fill"]
MIN_GAP, MAX_GAP = 2.5, 26.0
MIN_HISTORY_H = 7 * 24
PROFILE_H = 28 * 24
MAX_PAIRS = 450
PARAMS = dict(learning_rate=0.05, num_leaves=63, min_child_samples=200, subsample=0.7, subsample_freq=1,
              colsample_bytree=0.8, verbose=-1, seed=7, deterministic=True, force_row_wise=True)
ROUNDS = 350


@dataclass
class History:
    """Bikes per snapshot (rows) and station (columns); NaN where a station was closed or silent."""

    ts: pd.DatetimeIndex  # UTC
    bikes: np.ndarray
    stations: pd.DataFrame  # index station_code; capacity, lat, lon

    @classmethod
    def from_frame(cls, obs: pd.DataFrame, stations: pd.DataFrame) -> History:
        st = stations.set_index("station_code")[["capacity", "lat", "lon"]].astype("float32")
        st = st[st["capacity"] > 0].sort_index()
        m = obs.assign(ts=pd.to_datetime(obs["observed_at"], utc=True)).pivot(
            index="ts", columns="station_code", values="bikes").reindex(columns=st.index).sort_index()
        return cls(pd.DatetimeIndex(m.index), m.to_numpy("float32"), st)

    def with_snapshot(self, ts: pd.Timestamp, bikes: pd.Series) -> History:
        """Add the state right now; anything at or after `ts` is dropped."""
        keep = self.ts < ts
        row = bikes.reindex(self.stations.index).to_numpy("float32")[None]
        return History(self.ts[keep].append(pd.DatetimeIndex([ts])), np.vstack([self.bikes[keep], row]),
                       self.stations)


class FeatureBuilder:
    def __init__(self, h: History):
        self.h = h
        self.cap = h.stations["capacity"].to_numpy()
        self.fill = np.clip(h.bikes / self.cap, 0, 1)
        self.t = self._hours(h.ts)
        self.hour, self.dow = self._local(h.ts)

    @staticmethod
    def _hours(ts: pd.DatetimeIndex) -> np.ndarray:
        return ts.as_unit("s").asi8 / 3600

    @staticmethod
    def _local(ts: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
        loc = ts.tz_convert(C.TZ)
        return (loc.hour + loc.minute / 60).to_numpy(float), loc.day_of_week.to_numpy()

    def _usual(self, k: np.ndarray, now: float, hour: float, weekend: bool) -> np.ndarray:
        """Usual fill at this time of day: past snapshots weighted by closeness in clock time, by day
        type and by age, pulled towards the station's own average when there are few."""
        d = np.abs(self.hour[k] - hour)
        d = np.minimum(d, 24 - d)
        w = np.exp(-((d / 1.5) ** 2) / 2) * np.where((self.dow[k] >= 5) == weekend, 1.0, 0.3)
        w = (w * np.exp(-(now - self.t[k]) / (24 * 14)))[:, None]
        x, ok = self.fill[k], ~np.isnan(self.fill[k])
        mean = np.where(ok, x, 0).sum(0) / np.maximum(ok.sum(0), 1)
        return ((np.where(ok, x, 0) * w).sum(0) + 0.5 * mean) / ((ok * w).sum(0) + 0.5)

    def rows(self, origin: int, target: pd.Timestamp) -> pd.DataFrame:
        now = self.t[origin]
        k = np.flatnonzero((self.t <= now) & (self.t >= now - PROFILE_H))
        (hour_t,), (dow_t,) = self._local(pd.DatetimeIndex([target]))
        hour_o, dow_o = self.hour[origin], self.dow[origin]
        usual_t = self._usual(k, now, hour_t, dow_t >= 5)
        usual_o = self._usual(k, now, hour_o, dow_o >= 5)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # stations with no data stay NaN
            mean, sd = np.nanmean(self.fill[k], 0), np.nanstd(self.fill[k], 0)
            empty = np.nanmean(np.where(np.isnan(self.h.bikes[k]), np.nan, self.h.bikes[k] == 0), 0)
            network = np.nanmean(self.fill[origin])
        n = len(self.cap)
        return pd.DataFrame({
            "gap": np.full(n, self._hours(pd.DatetimeIndex([target]))[0] - now),
            "fill": self.fill[origin], "bikes": self.h.bikes[origin], "capacity": self.cap,
            "lat": self.h.stations["lat"].to_numpy(), "lon": self.h.stations["lon"].to_numpy(),
            "hour_origin": hour_o, "hour_target": hour_t, "dow_origin": dow_o, "dow_target": dow_t,
            "usual_origin": usual_o, "usual_target": usual_t, "usual_change": usual_t - usual_o,
            "mean_fill": mean, "sd_fill": sd, "empty_share": empty, "network_fill": network,
        }).astype("float32")

    def pairs(self, max_pairs: int = MAX_PAIRS, seed: int = 7) -> pd.DataFrame:
        gap = self.t[None, :] - self.t[:, None]
        a, b = np.nonzero((gap >= MIN_GAP) & (gap <= MAX_GAP))
        ok = self.t[a] - self.t[0] >= MIN_HISTORY_H
        a, b = a[ok], b[ok]
        if len(a) == 0:
            raise ValueError("not enough history to train on")
        if len(a) > max_pairs:
            pick = np.sort(np.random.default_rng(seed).choice(len(a), max_pairs, replace=False))
            a, b = a[pick], b[pick]
        out = []
        for i, j in zip(a, b, strict=True):
            f = self.rows(i, self.h.ts[j])
            f["y"], f["origin_at"], f["target_at"] = self.h.bikes[j], self.h.ts[i], self.h.ts[j]
            out.append(f)
        return pd.concat(out, ignore_index=True).dropna(subset=["bikes", "y"])


@dataclass
class Model:
    change: lgb.Booster
    empty: lgb.Booster

    @classmethod
    def fit(cls, d: pd.DataFrame) -> Model:
        x = d[FEATURES]
        change = lgb.train(PARAMS | {"objective": "l1"},
                           lgb.Dataset(x, (d["y"] - d["bikes"]) / d["capacity"]), ROUNDS)
        empty = lgb.train(PARAMS | {"objective": "binary", "num_leaves": 31},
                          lgb.Dataset(x, (d["y"] == 0).astype(int)), 200)
        return cls(change, empty)

    def predict(self, x: pd.DataFrame, threads: int = 0) -> tuple[np.ndarray, np.ndarray]:
        x = x[FEATURES]
        bikes = x["bikes"] + self.change.predict(x, num_threads=threads) * x["capacity"]
        return np.clip(bikes, 0, x["capacity"]).to_numpy(), self.empty.predict(x, num_threads=threads)

    def save(self, folder) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.change.save_model(folder / "change.txt")
        self.empty.save_model(folder / "empty.txt")

    @classmethod
    def load(cls, folder) -> Model:
        return cls(lgb.Booster(model_file=folder / "change.txt"),
                   lgb.Booster(model_file=folder / "empty.txt"))


def errors(d: pd.DataFrame) -> dict[str, float]:
    """Mean absolute error in bikes, next to the simple rules a forecast has to beat."""
    shifted = np.clip(d["bikes"] + d["usual_change"] * d["capacity"], 0, d["capacity"])
    return {
        "model": float((d["pred"] - d["y"]).abs().mean()),
        "no_change": float((d["bikes"] - d["y"]).abs().mean()),
        "usual_change": float((shifted - d["y"]).abs().mean()),
        "usual_level": float((d["usual_target"] * d["capacity"] - d["y"]).abs().mean()),
    }


def backtest(d: pd.DataFrame, weeks: int = 3) -> dict:
    """Walk forward week by week: train on pairs that end before the week, test on those that start in it."""
    end = d["target_at"].max()
    scored = []
    for w in range(weeks, 0, -1):
        start = end - pd.Timedelta(days=7 * w)
        train = d[d["target_at"] < start]
        test = d[(d["origin_at"] >= start) & (d["origin_at"] < start + pd.Timedelta(days=7))]
        if train["origin_at"].nunique() < 15 or test.empty:
            continue
        test = test.copy()
        test["pred"], test["p"] = Model.fit(train).predict(test)
        scored.append(test.assign(week=start.strftime("%Y-%m-%d")))
    if not scored:
        raise ValueError("not enough history to backtest")
    s = pd.concat(scored)
    band = pd.cut(s["gap"], [2, 6, 12, 18, 27], labels=["3 to 6 h", "6 to 12 h", "12 to 18 h", "18 to 24 h"])
    y0 = (s["y"] == 0).astype(float)
    return {
        "from": s["origin_at"].min().isoformat(), "to": s["target_at"].max().isoformat(),
        "rows": len(s), "snapshot_pairs": int(s.groupby(["origin_at", "target_at"]).ngroups),
        "mae": errors(s),
        "by_horizon": [{"band": str(b), "rows": len(g), **errors(g)}
                       for b, g in s.groupby(band, observed=True)],
        "by_week": [{"week": w, "rows": len(g), **errors(g)} for w, g in s.groupby("week")],
        "no_bike": {"share": float(y0.mean()), "brier_model": float(((s["p"] - y0) ** 2).mean()),
                    "brier_station_rate": float(((s["empty_share"] - y0) ** 2).mean())},
    }


def beats_baselines(report: dict) -> bool:
    m = report["mae"]
    return m["model"] < min(m["no_change"], m["usual_change"], m["usual_level"])


def predict_from(h: History, model: Model, horizons: list[int] = C.HORIZONS,
                 threads: int = 0) -> pd.DataFrame:
    """Forecast every open station from the last snapshot in `h`."""
    fb, origin = FeatureBuilder(h), len(h.ts) - 1
    out = []
    for hz in horizons:
        x = fb.rows(origin, h.ts[origin] + pd.Timedelta(hours=hz))
        x["station_code"], x["horizon_h"] = h.stations.index, hz
        out.append(x.dropna(subset=["bikes"]))
    x = pd.concat(out, ignore_index=True)
    x["predicted_bikes"], x["p_no_bike"] = model.predict(x, threads)
    return x[["station_code", "horizon_h", "predicted_bikes", "p_no_bike"]]
