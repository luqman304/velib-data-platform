import json
import tarfile

import pandas as pd
import pytest
from conftest import feed_station
from fastapi.testclient import TestClient

from velib_platform import feed
from velib_platform import forecast as fc


@pytest.fixture
def client(history, tmp_path, monkeypatch):
    out = tmp_path / "bundle"
    out.mkdir()
    pd.DataFrame(history.bikes, index=history.ts, columns=history.stations.index).to_parquet(
        out / "history.parquet")
    history.stations.rename_axis("station_code").reset_index().assign(
        station_name=lambda d: "Station " + d["station_code"]).to_parquet(out / "stations.parquet")
    (out / "dashboard.json").write_text(json.dumps({"built_at": "x"}))
    (out / "dbt_docs.html").write_text("<p>docs")
    fc.Model.fit(fc.FeatureBuilder(history).pairs(60)).save(out / "model")
    with tarfile.open(tmp_path / "b.tar.gz", "w:gz") as tar:
        for p in out.iterdir():
            tar.add(p, p.name)
    monkeypatch.setenv("VELIB_BUNDLE_PATH", str(tmp_path / "b.tar.gz"))
    from velib_platform.app import create_app

    return TestClient(create_app(tmp_path / "cache"))


def live(monkeypatch, at):
    epoch = int(at.timestamp())
    rows = feed.parse_status(
        [feed_station("s00", last_reported=epoch - 600), feed_station("s01", is_renting=0),
         feed_station("s02", last_reported=epoch - 3 * 86400)], at.strftime("%Y-%m-%dT%H:%M:%SZ"))
    monkeypatch.setattr(feed, "fetch", lambda: (rows, []))


def test_live_snapshot_drives_the_map_and_the_forecast(client, history, monkeypatch):
    at = history.ts[-1] + pd.Timedelta(hours=2)
    live(monkeypatch, at)
    d = client.get("/api/stations").json()
    by = {s["code"]: s for s in d["stations"]}
    assert d["is_live"] and by["s00"]["bikes"] == 5
    assert by["s01"]["bikes"] is None and by["s02"]["bikes"] is None  # closed, silent for three days
    f = client.get("/api/forecast/6").json()
    assert list(f["stations"]) == ["s00"]
    assert pd.Timestamp(f["for"]) == at.floor("s") + pd.Timedelta(hours=6)
    s = client.get("/api/station/s00").json()
    assert len(s["forecast"]) == 22 and s["observed"][-1]["bikes"] == 5
    assert client.get("/api/station/s01").json()["forecast"] == []


def test_when_the_feed_is_down_the_last_snapshot_is_used_and_said_so(client, history, monkeypatch):
    def down():
        raise feed.FeedError("down")

    monkeypatch.setattr(feed, "fetch", down)
    d = client.get("/api/stations").json()
    assert not d["is_live"] and pd.Timestamp(d["at"]) == history.ts[-1]
    assert len(client.get("/api/forecast/3").json()["stations"]) == 30


def test_bad_requests_get_a_clear_answer(client, history, monkeypatch):
    live(monkeypatch, history.ts[-1] + pd.Timedelta(hours=2))
    assert client.get("/api/forecast/2").status_code == 422
    assert client.get("/api/station/nope").status_code == 404
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/dbt-docs").text == "<p>docs"
    assert "24 hours" in client.get("/").text


def test_without_any_bundle_the_api_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("VELIB_BUNDLE_PATH", str(tmp_path / "missing"))
    from velib_platform.app import create_app

    assert TestClient(create_app(tmp_path)).get("/api/stations").status_code == 503
