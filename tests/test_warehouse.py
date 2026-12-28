import pandas as pd
import pytest
from conftest import feed_station

from velib_platform import archive, feed
from velib_platform.warehouse import DuckDB


@pytest.fixture
def db(tmp_path):
    db = DuckDB(tmp_path / "w.duckdb")
    db.setup()
    yield db
    db.close()


def land(folder, at, code="08001"):
    feed.write(feed.path_for(folder, "status", at), feed.parse_status([feed_station(code)], at),
               feed.STATUS_FIELDS)


def test_each_file_is_loaded_once(db, tmp_path):
    land(tmp_path, "2026-12-01T08:00:00Z")
    assert db.load("station_status", tmp_path) == 1
    assert db.load("station_status", tmp_path) == 0
    land(tmp_path, "2026-12-01T09:00:00Z")
    assert db.load("station_status", tmp_path) == 1
    df = db.query("select * from raw.station_status order by fetched_at")
    assert list(df["fetched_at"]) == [pd.Timestamp("2026-12-01 08:00"), pd.Timestamp("2026-12-01 09:00")]
    assert df["station_code"][0] == "08001"  # codes are text: the leading zero stays
    assert df["source_file"][0] == "status/2026-12-01/080000.csv.gz"


def test_a_broken_file_leaves_nothing_behind(db, tmp_path):
    land(tmp_path, "2026-12-01T08:00:00Z")
    rows = feed.parse_status([feed_station(num_docks_available="many")], "2026-12-01T09:00:00Z")
    bad = feed.path_for(tmp_path, "status", "2026-12-01T09:00:00Z")
    feed.write(bad, rows, feed.STATUS_FIELDS)
    with pytest.raises(Exception, match="many"):
        db.load("station_status", tmp_path)
    assert db.query("select count(*) as n from raw.station_status")["n"][0] == 0
    bad.unlink()
    assert db.load("station_status", tmp_path) == 1


def test_archive_rows_without_time_or_position_are_dropped():
    chunk = pd.DataFrame([
        ["2020-11-26T12:59Z", "35", "4", "5", "A", "48.86598, 2.27572", "True"],
        ["not a time", "35", "4", "5", "B", "48.86598,2.27572", "True"],
        ["2020-11-26T12:59Z", "35", "4", "5", "C", "", "True"],
    ], columns=archive.COLUMNS)
    out = archive.parse(chunk)
    assert list(out["name"]) == ["A"]
    assert out["station_key"].iloc[0] == "48.86598,2.27572"
