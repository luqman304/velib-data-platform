import gzip

import pytest
from conftest import feed_station

from velib_platform import feed

INFO = {"stationCode": "1001", "capacity": 10, "name": "Une, station", "lat": 48.85, "lon": 2.35}


def test_bike_types_are_read_in_any_order_and_may_be_missing():
    rows = feed.parse_status([feed_station(), feed_station("2", num_bikes_available_types=None)], "t")
    assert (rows[0]["bikes_mech"], rows[0]["bikes_ebike"]) == (3, 2)
    assert (rows[1]["bikes_mech"], rows[1]["bikes_ebike"]) == (0, 0)


def test_a_truncated_feed_is_refused(monkeypatch):
    monkeypatch.setattr(feed, "_get", lambda name: [feed_station()] if name == "station_status" else [INFO])
    with pytest.raises(feed.FeedError, match="only 1 statuses"):
        feed.fetch()


def test_station_list_is_written_only_when_it_changes(tmp_path):
    first = feed.parse_info([INFO], "2026-12-01T08:00:00Z")
    assert feed.land_info(tmp_path, first)
    assert not feed.land_info(tmp_path, feed.parse_info([INFO], "2026-12-01T09:00:00Z"))
    assert feed.land_info(tmp_path, feed.parse_info([INFO | {"capacity": 12}], "2026-12-01T10:00:00Z"))
    assert len(list(tmp_path.glob("info/*/*.csv.gz"))) == 2


def test_collector_days_become_one_file_per_snapshot_and_only_once(tmp_path):
    source, landing = tmp_path / "source", tmp_path / "landing"
    (source / "status").mkdir(parents=True)
    head = ",".join(feed.STATUS_FIELDS)
    rows = [f"2026-12-01T0{h}:00:00Z,{c},1,1,1,1,1,1,1" for h in (8, 9) for c in ("a", "b")]
    with gzip.open(source / "status" / "2026-12-01.csv.gz", "wt") as f:
        f.write("\n".join([head, *rows]) + "\n")
    assert feed.import_collector(source, landing) == 2
    assert feed.import_collector(source, landing) == 0
    assert len(feed.read(landing / "status" / "2026-12-01" / "080000.csv.gz")) == 2
