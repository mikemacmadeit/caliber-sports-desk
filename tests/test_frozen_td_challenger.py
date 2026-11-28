import hashlib
import json

import numpy as np
import pytest

from scripts import evaluate_frozen_td_challenger as evaluator
from scripts import train_td_quality_challenger as training


def test_challenger_rejects_changed_weights_before_deserialization(monkeypatch, tmp_path):
    model = tmp_path/"unexpected.joblib"
    model.write_bytes(b"different weights")
    monkeypatch.setattr(evaluator.joblib, "load", lambda *_: pytest.fail("Unverified artifact must not load"))
    with pytest.raises(ValueError, match="weights differ"):
        evaluator.run(tmp_path/"source.json", tmp_path/"excluded.json", model,
            tmp_path, tmp_path/"output", tmp_path/"outcomes.json")


def test_training_cannot_overwrite_a_frozen_candidate(tmp_path):
    output = tmp_path/"trained"
    output.mkdir()
    frozen = output/"frozen-challenger.joblib"
    frozen.write_bytes(b"previously frozen")
    with pytest.raises(ValueError, match="Never overwrite"):
        training.run(tmp_path/"dataset", output)
    assert frozen.read_bytes() == b"previously frozen"


def test_challenger_rejects_feature_order_drift_before_prediction(monkeypatch, tmp_path):
    model = tmp_path/"candidate.joblib"
    model.write_bytes(b"fixed test artifact")
    monkeypatch.setitem(evaluator.PLAN, "model_sha256", hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setattr(evaluator.joblib, "load", lambda *_: {"features": list(reversed(evaluator.FEATURES))})
    monkeypatch.setattr(evaluator, "raw_score", lambda *_: pytest.fail("Feature mismatch must not predict"))
    with pytest.raises(ValueError, match="feature order"):
        evaluator.run(tmp_path/"source.json", tmp_path/"excluded.json", model,
            tmp_path, tmp_path/"output", tmp_path/"outcomes.json")


def test_outcomes_open_only_after_frozen_predictions_and_examined_ids_excluded(monkeypatch, tmp_path):
    model = tmp_path/"candidate.joblib"
    model.write_bytes(b"fixed test artifact")
    monkeypatch.setitem(evaluator.PLAN, "model_sha256", hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setattr(evaluator.joblib, "load", lambda *_: {"calibration_intercept": 0., "calibration_slope": 1.,
        "features": evaluator.FEATURES})
    monkeypatch.setattr(evaluator, "vector", lambda f: np.array([f["signal"]]))
    monkeypatch.setattr(evaluator, "raw_score", lambda artifact, x, raw: x[:, 0])
    model_dir = tmp_path/"data/parquet/models"
    model_dir.mkdir(parents=True)
    (model_dir/"fbs_desk_combined_v3.json").write_text(json.dumps({"allocation_weight": .15}))
    old_gid, new_gid = "espn:fbs:examined", "espn:fbs:unopened"
    candidate = {"player_id": "player", "desk_analysis": {"features": {"signal": .7},
        "combination": {"player_probability": .5, "allocation_probability": .5}}}
    snapshot = lambda gid: {"payload": {"game_id": gid, "candidates": [candidate],
        "captured_at": "2026-11-22T17:55:00Z", "kickoff_utc": "2026-11-22T18:00:00Z"}}
    source, excluded, outcomes = (tmp_path/n for n in ("source.json", "excluded.json", "outcomes.json"))
    source.write_text(json.dumps({"rows": [snapshot(old_gid), snapshot(new_gid)]}))
    excluded.write_text(json.dumps({"rows": [snapshot(old_gid)]}))
    outcomes.write_text(json.dumps({"games": {new_gid: {"complete": True,
        "scorers": ["player"], "participant_ids": ["player"]}}}))
    def validated_rows(source, *_):
        assert [r["payload"]["game_id"] for r in source["rows"]] == [new_gid]
        return [{"game_id": new_gid, "player_id": "player", "player_name": "Player", "position": "RB",
            "local_date": "2026-11-22", "kickoff_utc": "2026-11-22T18:00:00Z", "original_selected": True,
            "saved_v3": .5, "corrected_missing_v3": .4, "frozen_v8_legacy": .4,
            "quote": {"profit_on_win": 1.5}, "quote_exclusion": None}], {}
    monkeypatch.setattr(evaluator.saved_study, "build_predictions", validated_rows)
    output = tmp_path/"output"
    original_read = type(outcomes).read_text
    def guarded_read(path, *args, **kwargs):
        if path == outcomes:
            assert (output/"frozen-predictions.json").exists()
            frozen = json.loads((output/"frozen-predictions.json").read_bytes())
            assert frozen["rows"][0]["game_id"] == new_gid
            assert old_gid in frozen["already_examined_game_ids"]
        return original_read(path, *args, **kwargs)
    monkeypatch.setattr(type(outcomes), "read_text", guarded_read)
    evaluator.run(source, excluded, model, tmp_path, output, outcomes)
    report = json.loads((output/"report.json").read_text())
    assert report["coverage"]["previously_examined_excluded"] == 1
    assert report["hypothetical_units"]["common_games"] == 1
    assert report["promoted"] is False
    frozen_bytes = (output/"frozen-predictions.json").read_bytes()
    original_report = (output/"report.json").read_bytes()
    metadata = tmp_path/"write-metadata.json"
    metadata.write_text(json.dumps({"rows": [{"key": "td-pregame-candidates-v1:"+new_gid,
        "game_id": new_gid, "captured_at": "2026-11-22T17:55:00Z", "actual_kickoff": "2026-11-22T18:00:00Z",
        "updated_at": "2026-11-22T18:01:00Z"}]}))
    checked_before_outcomes = []
    original_apply = evaluator.apply_saved_write_metadata
    def apply_before_outcomes(*args):
        checked_before_outcomes.append(True)
        return original_apply(*args)
    monkeypatch.setattr(evaluator, "apply_saved_write_metadata", apply_before_outcomes)
    def metadata_guarded_read(path, *args, **kwargs):
        if path == outcomes:
            assert checked_before_outcomes
        return guarded_read(path, *args, **kwargs)
    monkeypatch.setattr(type(outcomes), "read_text", metadata_guarded_read)
    evaluator.run(source, excluded, model, tmp_path, output, outcomes, metadata)
    verified = json.loads((output/"report-provenance-verified.json").read_text())
    assert verified["coverage"]["evaluated_games"] == 0
    assert verified["coverage"]["excluded"] == {"snapshot_last_saved_after_kickoff": 1}
    assert (output/"report.json").read_bytes() == original_report
    assert (output/"frozen-predictions.json").read_bytes() == frozen_bytes
    monkeypatch.setattr(evaluator, "raw_score", lambda artifact, x, raw: x[:, 0]+1)
    with pytest.raises(ValueError, match="predictions cannot change"):
        evaluator.run(source, excluded, model, tmp_path, output, tmp_path/"unread-outcomes.json")
    assert (output/"frozen-predictions.json").read_bytes() == frozen_bytes


def test_write_metadata_excludes_entire_game_and_missing_evidence(tmp_path):
    gids = ["valid", "late", "missing"]
    snapshots = [{"payload": {"game_id": gid, "captured_at": "2026-11-21T17:55:00Z",
        "kickoff_utc": "2026-11-21T18:00:00Z"}} for gid in gids]
    rows = [{"game_id": gid, "player_id": player} for gid in gids for player in ("a", "b")]
    metadata = tmp_path/"write-metadata.json"
    metadata.write_text(json.dumps({"rows": [{"key": "td-pregame-candidates-v1:"+gid,
        "game_id": gid, "captured_at": "2026-11-21T17:55:00Z", "actual_kickoff": "2026-11-21T18:00:00Z",
        "updated_at": timestamp, "last_saved_before_kickoff": True}
        for gid, timestamp in (("valid", "2026-11-21T17:55:00Z"), ("late", "2026-11-21T18:00:00Z"))]}))
    kept, audit = evaluator.apply_saved_write_metadata(rows, snapshots, metadata)
    assert kept == rows[:2]
    assert audit["excluded_games"] == {"late": "snapshot_last_saved_after_kickoff",
        "missing": "missing_saved_write_metadata"}
    assert audit["eligible_games"] == 1


def test_write_metadata_must_match_frozen_snapshot_identity_and_timing(tmp_path):
    metadata = tmp_path/"write-metadata.json"
    metadata.write_text(json.dumps({"rows": [{"key": "td-pregame-candidates-v1:game", "game_id": "game",
        "captured_at": "2026-11-21T17:55:00Z", "actual_kickoff": "2026-11-21T20:00:00Z",
        "updated_at": "2026-11-21T19:00:00Z"}]}))
    snapshots = [{"payload": {"game_id": "game", "captured_at": "2026-11-21T17:55:00Z",
        "kickoff_utc": "2026-11-21T18:00:00Z"}}]
    with pytest.raises(ValueError, match="timing"):
        evaluator.apply_saved_write_metadata([{"game_id": "game"}], snapshots, metadata)
