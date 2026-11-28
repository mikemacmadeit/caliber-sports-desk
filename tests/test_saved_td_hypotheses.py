from copy import deepcopy
import json
import math

import pytest

from scripts import evaluate_saved_td_hypotheses as study
from spe.models.player_td.desk_combined import combined_prediction


def frozen_game():
    return {"key": "td-pregame-candidates-v1:espn:fbs:123", "observed_game": {
        "kickoff_utc": "2026-11-22T00:00:00Z"}, "payload": {
        "game_id": "espn:fbs:123", "kickoff_utc": "2026-11-22T00:00:00Z",
        "captured_at": "2026-11-21T23:00:00Z", "model_artifact_sha256": "model-hash",
        "selected_player_id": "p1", "candidates": [{"player_id": pid,
            "forecast": {"prediction_as_of": "2026-11-21T22:59:00Z", "data_cutoff": "2026-11-21T22:59:00Z"}}
            for pid in ("p1", "p2")]}}


@pytest.mark.parametrize("mutate,reason", [
    (lambda s: s["observed_game"].update(kickoff_utc="2026-11-21T22:30:00Z"), "captured_after_observed_kickoff"),
    (lambda s: s.update(updated_at="2026-11-22T02:00:00Z"), "snapshot_last_saved_after_kickoff"),
    (lambda s: s["payload"].update(model_artifact_sha256="unknown"), "different_or_missing_original_model_hash"),
    (lambda s: s["payload"]["candidates"][1]["forecast"].update(data_cutoff="2026-11-22T01:00:00Z"), "missing_or_future_candidate_information_time"),
])
def test_rejects_timing_and_model_leakage_for_whole_game(monkeypatch, mutate, reason):
    snapshot = frozen_game()
    mutate(snapshot)
    monkeypatch.setattr(study, "probability_variants", lambda *args: ({"saved_v3": .5}, {"missing_features": []}))
    rows, excluded = study.build_predictions({"rows": [snapshot]}, {}, {}, {"model-hash"})
    assert rows == []
    assert excluded == {reason: 1}


def test_unreproducible_candidate_cannot_be_removed_to_improve_game_results(monkeypatch):
    def predictions(candidate, *_):
        if candidate["player_id"] == "p2":
            raise ValueError("saved_model_probability_does_not_reproduce")
        return {"saved_v3": .5}, {"missing_features": []}
    monkeypatch.setattr(study, "probability_variants", predictions)
    rows, excluded = study.build_predictions({"rows": [frozen_game()]}, {}, {}, {"model-hash"})
    assert rows == []
    assert excluded == {"saved_model_probability_does_not_reproduce": 1}


def test_holdout_includes_friday_night_by_user_timezone(monkeypatch):
    snapshot = frozen_game()
    snapshot["payload"].update(kickoff_utc="2026-11-28T02:00:00Z", captured_at="2026-11-28T01:00:00Z")
    snapshot["observed_game"]["kickoff_utc"] = "2026-11-28T02:00:00Z"
    monkeypatch.setattr(study, "probability_variants", lambda *args: ({"saved_v3": .5}, {"missing_features": []}))
    rows, excluded = study.build_predictions({"rows": [snapshot]}, {}, {}, {"model-hash"})
    assert len(rows) == 2
    assert rows[0]["local_date"] == "2026-11-27"
    assert excluded == {}


def test_probability_replay_reproduces_original_before_missing_feature_correction():
    features = {"team_rush_td": 1., "team_rec_td": 1., "opp_rush_td": 1., "opp_rec_td": 1., "is_home": 1., "offense_pace": None}
    model = {"player_model": {"features": ["offense_pace"], "center": [30.], "scale": [5.],
        "coefficients": [-.2], "intercept": 0.}, "allocation_weight": .15,
        "calibration_intercept": 0., "calibration_slope": 1.,
        "team_coefficients": {"rush": [0.]*6, "rec": [0.]*6}}
    allocation = {"players": {"p1": {"rush_lambda": .3, "rec_lambda": .2, "probability": -math.expm1(-.5)}},
        "team_expected_tds": {"rush": 1., "rec": 1.}, "unassigned_expected_tds": {"rush": .1, "rec": .1},
        "pool_size": 2, "excluded_players": []}
    original = combined_prediction(model, features, allocation, "p1", missing_policy="legacy_zero_v1")
    candidate = {"player_id": "p1", "forecast": {"p_estimate": original["probability"]},
        "desk_analysis": {"features": features, "combination": original}}
    result, diagnostics = study.probability_variants(candidate, model, model)
    assert result["saved_v3"] == pytest.approx(original["probability"])
    assert result["corrected_missing_v3"] < result["saved_v3"]
    assert diagnostics["missing_features"] == ["offense_pace"]
    broken = deepcopy(candidate)
    broken["forecast"]["p_estimate"] += .01
    with pytest.raises(ValueError, match="does_not_reproduce"):
        study.probability_variants(broken, model, model)


def test_hypothetical_units_excludes_unverified_participation_without_reselecting(monkeypatch, tmp_path):
    model_dir = tmp_path/"data/parquet/models"
    model_dir.mkdir(parents=True)
    for filename in ("fbs_desk_combined_v3.json", "fbs_desk_combined_v8_candidate.json"):
        (model_dir/filename).write_text("{}")
    base = {"game_id": "espn:fbs:123", "kickoff_utc": "2026-11-21T18:00:00Z",
        "local_date": "2026-11-21", "captured_at": "2026-11-21T17:00:00Z", "position": "RB",
        "quote": {"american": 150, "profit_on_win": 1.5}, "quote_exclusion": None}
    rows = [{**base, "player_id": "absent", "original_selected": True,
        "saved_v3": .8, "corrected_missing_v3": .7, "frozen_v8_legacy": .6},
        {**base, "player_id": "active", "original_selected": False,
        "saved_v3": .4, "corrected_missing_v3": .5, "frozen_v8_legacy": .9}]
    monkeypatch.setattr(study, "build_predictions", lambda *args: (rows, {}))
    source = tmp_path/"source.json"
    source.write_text(json.dumps({"rows": [], "source": "test"}))
    outcomes = tmp_path/"outcomes.json"
    outcomes.write_text(json.dumps({"games": {"espn:fbs:123": {
        "complete": True, "scorers": ["active"], "participant_ids": ["active"]}}}))
    study.run(source, outcomes, tmp_path, tmp_path/"report")
    report = json.loads((tmp_path/"report/saved-hypotheses-report.json").read_text())
    units = report["hypothetical_units"]["holdout"]
    assert units["common_games"] == 0
    assert units["excluded_games"] == 1
    assert all(v["net_units"] is None for v in units["variant_results"].values())
    assert report["periods"]["holdout"]["saved_v3"]["selected_without_recorded_activity"] == 1
    assert report["periods"]["holdout"]["frozen_v8_legacy"]["selected_candidates"]["wins"] == 1
