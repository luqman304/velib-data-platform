import numpy as np
import pandas as pd
import pytest

from velib_platform.forecast import History


@pytest.fixture
def history() -> History:
    """30 stations over 40 days, irregular snapshots; stations fill at night and empty by day."""
    rng = np.random.default_rng(0)
    hours = np.cumsum(rng.uniform(3, 9, 160))
    ts = pd.DatetimeIndex(pd.Timestamp("2026-11-01", tz="UTC") + pd.to_timedelta(hours, unit="h")).round("s")
    stations = pd.DataFrame({"capacity": rng.integers(15, 45, 30), "lat": 48.85, "lon": 2.35},
                            index=[f"s{i:02d}" for i in range(30)]).astype("float32")
    phase = np.cos(2 * np.pi * (ts.hour.to_numpy() - 3) / 24)[:, None]
    fill = np.clip(0.5 + 0.35 * phase + rng.normal(0, 0.05, (160, 30)), 0, 1)
    return History(ts, np.round(fill * stations["capacity"].to_numpy()).astype("float32"), stations)


def feed_station(code="1001", **over):
    return {"stationCode": code, "num_bikes_available_types": [{"ebike": 2}, {"mechanical": 3}],
            "num_docks_available": 5, "is_installed": 1, "is_renting": 1, "is_returning": 1,
            "last_reported": 1798445201} | over
