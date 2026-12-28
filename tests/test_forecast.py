import numpy as np
import pandas as pd
import pytest

from velib_platform import forecast as fc


def test_features_do_not_see_the_future(history):
    origin, target = 100, history.ts[100] + pd.Timedelta(hours=6)
    before = fc.FeatureBuilder(history).rows(origin, target)
    changed = fc.History(history.ts, history.bikes.copy(), history.stations)
    changed.bikes[101:] = 0
    pd.testing.assert_frame_equal(before, fc.FeatureBuilder(changed).rows(origin, target))


def test_training_pairs_stay_within_the_allowed_gap_and_order(history):
    d = fc.FeatureBuilder(history).pairs()
    gap = (d["target_at"] - d["origin_at"]).dt.total_seconds() / 3600
    assert gap.between(fc.MIN_GAP, fc.MAX_GAP).all()
    np.testing.assert_allclose(gap, d["gap"], atol=0.01)
    assert (d["origin_at"] - history.ts[0]).min() >= pd.Timedelta(days=7)


def test_model_learns_a_daily_rhythm_and_survives_saving(history, tmp_path):
    d = fc.FeatureBuilder(history).pairs()
    report = fc.backtest(d, weeks=2)
    assert report["mae"]["model"] < 0.6 * report["mae"]["no_change"]
    model = fc.Model.fit(d)
    model.save(tmp_path)
    a = fc.predict_from(history, model, [3, 24])
    b = fc.predict_from(history, fc.Model.load(tmp_path), [3, 24])
    pd.testing.assert_frame_equal(a, b)
    cap = history.stations["capacity"].reindex(a["station_code"]).to_numpy()
    assert (a["predicted_bikes"].to_numpy() <= cap).all() and (a["predicted_bikes"] >= 0).all()
    assert a["p_no_bike"].between(0, 1).all()


def test_closed_stations_get_no_forecast(history):
    model = fc.Model.fit(fc.FeatureBuilder(history).pairs())
    now = history.ts[-1] + pd.Timedelta(hours=1)
    h = history.with_snapshot(now, pd.Series({"s00": 5.0, "s01": np.nan}))
    assert h.ts[-1] == now
    assert set(fc.predict_from(h, model, [3])["station_code"]) == {"s00"}


def test_a_model_that_loses_to_a_simple_rule_is_not_accepted():
    mae = {"model": 4.0, "no_change": 5.0, "usual_change": 3.9, "usual_level": 6.0}
    assert not fc.beats_baselines({"mae": mae})
    assert fc.beats_baselines({"mae": mae | {"model": 3.8}})


def test_too_little_history_is_an_error(history):
    short = fc.History(history.ts[:10], history.bikes[:10], history.stations)
    with pytest.raises(ValueError, match="not enough history"):
        fc.FeatureBuilder(short).pairs()
