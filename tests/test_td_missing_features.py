"""Absent charting cannot become an extreme measured value at inference."""
from copy import deepcopy
import json
import math
from pathlib import Path

import pytest

from spe.models.player_td.desk_combined import combined_prediction
from spe.models.player_td.desk_evidence import EvidenceHistory, RICH_FEATURES, TEAM_RICH_FEATURES
from spe.models.player_td.desk_opportunity import (
    LEGACY_MISSING_POLICY, MISSING_FEATURE_POLICY, inference_features, inference_forecast_fields, inference_signature, predict,
)
from test_desk_combined import CUTOFF, allocator, combined_model


def pace_model():
    return {"features": ["offense_pace", "defense_pace", "offense_evidence_known"],
            "center": [29., 29., 1.], "scale": [4., 4., 1.],
            "coefficients": [-.05, -.02, .1], "intercept": 0.}


def test_missing_pace_contributes_no_false_speed_signal_and_preserves_observed_zero():
    model = pace_model()
    absent = {"offense_pace": None, "defense_pace": None, "offense_evidence_known": 1.}
    before = deepcopy(absent)
    assert predict(model, absent) == pytest.approx(.5)
    assert predict(model, absent, missing_policy=LEGACY_MISSING_POLICY) > .6
    assert predict(model, {**absent, "offense_pace": 0.}) > .5
    assert absent == before
    filled, diagnostic = inference_features(model, absent)
    assert filled["offense_pace"] == 29.
    assert diagnostic["version"] == MISSING_FEATURE_POLICY
    assert diagnostic["changed_inference"]
    assert diagnostic["validation_status"] == "unvalidated_missing_feature_inference"


def test_missing_flags_remain_missing_flags_and_nonfinite_measurements_are_handled():
    filled, diagnostic = inference_features(pace_model(), {"offense_pace": float("nan")})
    assert filled.get("offense_evidence_known") is None
    assert set(diagnostic["imputed_features"]) == {"offense_pace", "defense_pace"}
    assert math.isfinite(predict(pace_model(), {"offense_pace": float("inf")}))
    with pytest.raises(ValueError, match="Unsupported"):
        predict(pace_model(), {}, missing_policy="invented")


def test_complete_measurements_reproduce_original_artifact_prediction_and_policy_hash_changes():
    model = pace_model()
    observed = {"offense_pace": 26., "defense_pace": 33., "offense_evidence_known": 1.}
    assert predict(model, observed) == predict(model, observed, missing_policy=LEGACY_MISSING_POLICY)
    _, current = inference_features(model, observed)
    _, legacy = inference_features(model, observed, missing_policy=LEGACY_MISSING_POLICY)
    assert not current["changed_inference"]
    assert current["policy_sha256"] != legacy["policy_sha256"]
    assert inference_forecast_fields(current)["inference_policy_version"] == MISSING_FEATURE_POLICY
    assert inference_forecast_fields(current)["inference_policy_sha256"] == current["policy_sha256"]
    different = deepcopy(model)
    different["center"][0] += 1.
    assert inference_features(different, observed)[1]["policy_sha256"] != current["policy_sha256"]


def test_changed_inference_cannot_inherit_the_original_models_approval():
    _, diagnostic = inference_features(pace_model(), {})
    forecast = {"model_gate_passed": True, "play_enabled": True, "research_only": False,
                **inference_forecast_fields(diagnostic)}
    assert not forecast["model_gate_passed"] and not forecast["play_enabled"]
    assert forecast["research_only"] and not forecast["validated_play"]
    assert forecast["probability_validation_status"] == "unvalidated_missing_feature_inference"


def test_real_college_artifact_does_not_inflate_missing_pace():
    path = Path(__file__).resolve().parents[1] / "deploy/runtime-data/parquet/models/fbs_desk_combined_v3.json"
    model = json.loads(path.read_text())["player_model"]
    features = dict(zip(model["features"], model["center"]))
    expected = predict(model, features, missing_policy=LEGACY_MISSING_POLICY)
    features.update(offense_pace=None, defense_pace=None)
    assert predict(model, features) == pytest.approx(expected)
    assert predict(model, features, missing_policy=LEGACY_MISSING_POLICY) > expected


def test_team_allocation_uses_declared_centers_and_keeps_td_mass_conserved():
    model = combined_model("fbs")
    model["rich_features"] = True
    player = model["player_model"]
    player["features"] = [*player["features"], *RICH_FEATURES]
    player["center"] += [29. if name.endswith("_pace") else 0. for name in RICH_FEATURES]
    player["scale"] += [1.] * len(RICH_FEATURES)
    player["coefficients"] += [0.] * len(RICH_FEATURES)
    for kind in ("rush", "rec"):
        model["team_coefficients"][kind] += [0.] * len(TEAM_RICH_FEATURES)
    model["team_coefficients"]["rush"][6 + TEAM_RICH_FEATURES.index("offense_pace")] = -.01
    engine = allocator()
    engine.history.evidence = EvidenceHistory()
    new = engine.allocate(model, "home", "away", CUTOFF, True)
    old = engine.allocate(model, "home", "away", CUTOFF, True, missing_policy=LEGACY_MISSING_POLICY)
    assert new["team_expected_tds"]["rush"] < old["team_expected_tds"]["rush"]
    diagnostic = new["inference_diagnostics"]
    assert diagnostic["imputation_source"] == "player_model_training_centers"
    assert diagnostic["imputed_features"]["offense_pace"] == 29.
    assert "recent_rush_yards" not in diagnostic["imputed_features"]
    for kind in ("rush", "rec"):
        assert sum(p[kind + "_lambda"] for p in new["players"].values()) + new["unassigned_expected_tds"][kind] == pytest.approx(new["team_expected_tds"][kind])
    features = engine.history.features("p", "home", "away", "RB", CUTOFF, True)
    decision = combined_prediction(model, features, new, "p")
    assert decision["inference_diagnostics"]["changed_inference"]
    assert decision["inference_diagnostics"]["team"] == diagnostic
    assert decision["inference_diagnostics"]["validation_status"] == "unvalidated_missing_feature_inference"


@pytest.mark.parametrize("drive,expected_drives", [(None, None), ("measured-drive", 0)])
def test_collector_distinguishes_unknown_drive_ids_from_measured_zero_red_zone_trips(db, tmp_path, drive, expected_drives):
    import sqlite3
    from datetime import timedelta
    from spe.db.models import Play
    from spe.ingest.desk_evidence import export
    from test_publication_pipeline import seed, NOW
    game = seed(db)
    game.status = "final"
    game.kickoff_utc = NOW - timedelta(days=7)
    for index in (1, 2):
        db.add(Play(game_id=game.game_id, play_id=str(index), period=1,
                    clock_seconds=800-index*25, offense_id=game.home_team_id,
                    defense_id=game.away_team_id, play_type="rush", yards=2,
                    yardline=40, epa=.1, is_rush=True, is_scrimmage=True,
                    is_td=False, is_turnover=False, drive_id=drive,
                    game_seconds_remaining=3500-index*25, provider="test",
                    provider_record_id=str(index), observed_at=NOW, effective_at=NOW))
    db.flush()
    raw = db.connection().connection.driver_connection
    previous = raw.row_factory
    raw.row_factory = sqlite3.Row
    try:
        export(raw, tmp_path / "evidence")
    finally:
        raw.row_factory = previous
    row = json.loads((tmp_path / "evidence/nfl.json").read_text())["teams"][0]
    assert row["red_zone_drives"] == expected_drives
    assert row["drive_coverage"] == (0 if drive is None else 1)
    assert row["clock_coverage"] == 1
    assert row["pace"] == (None if drive is None else 25)


def test_new_evidence_preserves_unknown_counts_and_carries_source_coverage():
    from datetime import timedelta
    source = [{"game_id":str(i), "team_id":"home", "opponent_id":"away",
               "kickoff_utc":(CUTOFF-timedelta(days=i*7)).isoformat(),
               "observed_at":(CUTOFF-timedelta(days=1)).isoformat(),
               "red_zone_drives":None, "red_zone_td_rate":None, "pace":None,
               "drive_coverage":0., "clock_coverage":0., "field_coverage":1.}
              for i in (1,2)]
    values = EvidenceHistory({"teams":source}).features("home", "away", CUTOFF)
    assert values["offense_red_zone_drives"] is None
    proof = values["matchup_evidence_coverage"]["offense"]
    assert proof["measured_games"]["red_zone_drives"] == 0
    assert all(r["drive_coverage"] == 0 for r in proof["source_games"])
    source[0]["red_zone_drives"] = 0
    assert EvidenceHistory({"teams":source}).features("home", "away", CUTOFF)["offense_red_zone_drives"] == 0


def test_simulation_does_not_overwrite_corrected_probability_with_old_calibration(monkeypatch):
    from spe.models.player_td import gameflow_stage as stage
    from test_td_gameflow_stage import setup, NOW, CONFIG
    _, rows, model, game = setup()
    _, diagnostic = inference_features(pace_model(), {})
    for row in rows:
        row["forecast"].update(inference_forecast_fields(diagnostic))
        row["desk_analysis"]["combination"]["inference_diagnostics"] = diagnostic
    monkeypatch.setattr(stage, "build_inputs", lambda *a: pytest.fail("Old calibration cannot consume the changed inference"))
    updated, run = stage.apply(rows, model, game, NOW, CONFIG)
    assert run["status"] == "unavailable" and run["baseline_retained"]
    assert "changed missing-feature inference" in run["reason"]
    assert all(row["forecast"]["p_estimate"] == .45 for row in updated)
    assert all(not row["forecast"]["model_gate_passed"] for row in updated)


@pytest.mark.parametrize("cached_only", [False, True])
@pytest.mark.parametrize("matching", [False, True])
def test_pregame_cache_requires_current_inference_without_rewriting_frozen_receipt(db, monkeypatch, cached_only, matching):
    from datetime import timedelta
    from spe.db.models import BoardSnapshot
    from spe.models.player_td import desk_replay as replay
    from spe.models.player_td.scoring_decision import VERSION
    from test_publication_pipeline import seed, NOW
    from test_td_decision_integration import card
    game = seed(db)
    game.kickoff_utc = NOW + timedelta(hours=2)
    chosen = card(game)["rows"][0]
    chosen.update(player_name="Player", team="A", position="RB", league_id="nfl")
    chosen["decision"]["version"] = VERSION
    model = combined_model()
    contract = inference_signature(model)
    payload = {"row":chosen, "evaluated":True, "model_artifact_sha256":model["artifact_sha256"],
               "input_versions":None, **(contract if matching else {})}
    chosen["forecast"].update(contract if matching else {})
    original = deepcopy(payload)
    saved = BoardSnapshot(key="scorer-desk-v1:g", payload=payload, updated_at=NOW)
    db.add(saved); db.flush()
    monkeypatch.setattr(replay, "load_combined_model", lambda *a, **k:model)
    monkeypatch.setattr(replay, "load_replay_model", lambda *a, **k:model)
    monkeypatch.setattr(replay, "requested_retrain", lambda *a, **k:None)
    monkeypatch.setattr("spe.desk.day_results.refresh_live_touchdowns", lambda *a, **k:None)
    monkeypatch.setattr(replay, "_saved_analysis", lambda *a:{})
    monkeypatch.setattr("spe.models.player_td.desk_evidence.current_context", lambda *a, **k:{})
    monkeypatch.setattr("spe.models.player_td.scorer_eligibility.exclusions", lambda *a, **k:[])
    reads = []
    def rebuild(*args, **kwargs):
        reads.append(True)
        raise ValueError("This fixture detects the requested rebuild")
    monkeypatch.setattr(replay, "load_history", rebuild)
    result = replay.replay_day(db, "2026-11-15", league="nfl", now=NOW,
                               checkpoint=True, cached_only=cached_only)
    assert bool(result["rows"]) is matching
    assert bool(reads) is (not matching and not cached_only)
    assert saved.payload == original
    if cached_only and not matching:
        assert "forecast update queued" in result["unavailable_games"][0]["reason"]


def test_public_saved_card_withholds_old_upcoming_policy_but_preserves_started_snapshot(db, monkeypatch):
    from datetime import timedelta
    from spe.db.models import BoardSnapshot
    from spe.models.player_td import desk_replay as replay
    from test_publication_pipeline import seed, NOW
    from test_td_decision_integration import card
    game = seed(db)
    game.kickoff_utc = NOW + timedelta(hours=2)
    payload = card(game)
    payload["rows"][0]["league_id"] = "nfl"
    original = deepcopy(payload)
    saved = BoardSnapshot(key=replay.day_card_key("2026-11-15", "nfl"), payload=payload, updated_at=NOW)
    db.add(saved); db.flush()
    monkeypatch.setattr(replay, "load_combined_model", lambda *a, **k:combined_model())
    monkeypatch.setattr(replay, "requested_retrain", lambda *a, **k:None)
    monkeypatch.setattr(replay, "load_history", lambda *a, **k:pytest.fail("Reading a card cannot trigger model/source refresh"))
    response = replay.saved_day_card(db, "2026-11-15", "nfl", now=NOW)
    assert not response["rows"]
    assert response["coverage"]["inference_refresh_pending"] == 1
    assert "Forecast update queued" in response["unavailable_games"][0]["reason"]
    assert saved.payload == original
    response = replay.saved_day_card(db, "2026-11-15", "nfl", now=NOW+timedelta(hours=3))
    assert response["rows"][0]["player_id"] == original["rows"][0]["player_id"]
    assert saved.payload == original
