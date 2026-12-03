from copy import deepcopy
from datetime import UTC, datetime, timedelta
import hashlib
import json
import sqlite3

import pytest

from spe.models.player_td.decision_evaluation import (
    chronological_calibration, evaluate, frozen_quote, sha256,
)
from scripts.audit_td_decisions import audit, _grade


MODEL = "a" * 64
NOW = datetime(2026, 11, 28, tzinfo=UTC)


def candidate(pid, p, price):
    return {"player_id": pid, "player_name": pid, "position": "RB" if pid == "favorite" else "WR",
            "forecast": {"p_estimate": p, "data_cutoff": "2026-11-01T12:00:00+00:00",
                         "model_artifact_sha256": MODEL},
            "book_price": price, "bookmaker": "recorded_test_book", "source_timestamp": "2026-11-01T11:55:00+00:00",
            "price_source_at": "2026-11-01T11:55:00+00:00"}


def receipt(gid="g1", *, research=True):
    favorite, receiver = candidate("favorite", .65, -200), candidate("receiver", .45, 150)
    return {"schema_version": "td_decision_receipt_v1", "snapshot_version": "td_pregame_candidates_v2",
            "sample_type": "prospective", "prospective": True, "retrospective": False,
            "game_id": gid, "league_id": "nfl", "captured_at": "2026-11-01T12:01:00+00:00",
            "kickoff_utc": "2026-11-01T18:00:00+00:00", "data_cutoff": "2026-11-01T12:00:00+00:00",
            "model_artifact_sha256": MODEL, "policy_version": "scoring_case_v6",
            "probability_chain": {"base_model_sha256": MODEL, "simulation_version": None,
                                  "simulation_config_sha256": None, "simulation_calibration_sha256": None,
                                  "policy_version": "scoring_case_v6"},
            "candidates": [favorite, receiver],
            "decision": {"version": "scoring_case_v6", "baseline_selected": {"player_id": "favorite", "probability": .65},
                         "most_likely": {"player_id": "favorite", "probability": .65},
                         "research_candidate": {"player_id": "receiver", "probability": .45} if research else None,
                         "recommended_bet": None, "selected": {"player_id": "receiver" if research else "favorite"}}}


def outcomes(gid="g1", *, baseline="loss", research="win", status="final"):
    return {(gid, "favorite"): {"result": baseline, "game_status": status},
            (gid, "receiver"): {"result": research, "game_status": status}}


@pytest.mark.parametrize("mutate,reason", [
    (lambda r: r.pop("schema_version"), "legacy_or_unverified_receipt"),
    (lambda r: r.update(retrospective=True), "replay_or_missing_prospective_provenance"),
    (lambda r: r.update(sample_type="reconstructed_pregame"), "replay_or_missing_prospective_provenance"),
    (lambda r: r.update(captured_at=r["kickoff_utc"]), "invalid_pregame_timestamps"),
    (lambda r: r.update(data_cutoff="2026-11-01T13:00:00+00:00"), "invalid_pregame_timestamps"),
    (lambda r: r.update(captured_at="2026-12-01T12:00:00+00:00", kickoff_utc="2026-12-01T18:00:00+00:00"), "invalid_pregame_timestamps"),
    (lambda r: r["candidates"][1]["forecast"].update(data_cutoff="2026-11-01T13:00:00+00:00"), "candidate_information_after_capture"),
    (lambda r: r["candidates"][1]["forecast"].update(model_artifact_sha256="b"*64), "candidate_model_hash_mismatch"),
    (lambda r: r["candidates"][1]["forecast"].update(p_estimate=True), "invalid_candidate_probability"),
    (lambda r: r["decision"]["research_candidate"].update(player_id="never_frozen"), "selection_outside_candidate_universe"),
    (lambda r: r["decision"]["research_candidate"].update(probability=.95), "selection_probability_mismatch"),
    (lambda r: r.update(observed_game={"kickoff_utc": "2026-11-01T11:00:00+00:00"}), "demo_or_captured_after_actual_kickoff"),
    (lambda r: r["probability_chain"].update(policy_version="another_policy"), "missing_or_mismatched_selection_policy"),
])
def test_rejects_leaky_replay_wrong_model_and_unfrozen_selections(mutate, reason):
    frozen = receipt()
    mutate(frozen)
    report = evaluate([frozen], outcomes(), now=NOW)
    assert report["accepted_latest_receipts"] == 0
    assert report["excluded_receipts"] == {reason: 1}
    assert report["promotion_performed"] is False


def test_exact_simulation_chain_is_not_pooled_and_wrong_configuration_rejected():
    base = receipt()
    simulated = deepcopy(base)
    config = {"version": "desk_gameflow_v1", "draws": 50000, "seed": 42}
    simulated["simulation_config"] = config
    simulated["simulation"] = {"version": config["version"], "information_cutoff": simulated["data_cutoff"], "status": "active", "model_artifact_sha256":MODEL}
    simulated["probability_chain"].update(simulation_version=config["version"], simulation_config_sha256=sha256(config))
    report = evaluate([base, simulated], outcomes(), now=NOW)
    assert len(report["groups"]) == 2
    wrong_model = deepcopy(simulated)
    wrong_model['simulation']['model_artifact_sha256'] = 'b'*64
    assert evaluate([wrong_model], outcomes(), now=NOW)['excluded_receipts'] == {'simulation_model_hash_mismatch':1}
    late = deepcopy(simulated)
    late["simulation"]["completed_at"] = "2026-11-01T12:02:00+00:00"
    assert evaluate([late], outcomes(), now=NOW)["excluded_receipts"] == {"simulation_completed_after_capture": 1}
    simulated["simulation_config"]["seed"] = 99
    rejected = evaluate([simulated], outcomes(), now=NOW)
    assert rejected["excluded_receipts"] == {"simulation_config_mismatch": 1}
    assert evaluate([base], outcomes(), now=NOW, expected_model_sha256="c"*64)["excluded_receipts"] == {"unexpected_model_hash": 1}


def test_paired_units_use_same_games_prices_and_full_calibration_keeps_all_candidates():
    paired = receipt("paired")
    passed = receipt("pass", research=False)
    stale = receipt("stale")
    stale["candidates"][0]["price_source_at"] = "2026-11-01T07:00:00+00:00"
    report = evaluate([paired, passed, stale], {**outcomes("paired"), **outcomes("pass", baseline="win"), **outcomes("stale")}, now=NOW)
    group = report["groups"][0]
    assert "not total scheduled-game coverage" in report["coverage_scope"]
    comparison = group["paired_baseline_vs_research"]
    assert comparison["games"] == 1
    assert comparison["excluded_games"] == {"policy_pass": 1, "missing_invalid_or_stale_price": 1}
    assert comparison["baseline"]["net_units"] == -1
    assert comparison["research"]["net_units"] == 1.5
    assert comparison["net_units_difference"] == 2.5
    assert comparison["mean_units_difference_95_game_cluster_interval"] is None
    assert group["policies"]["research_candidate"]["coverage"] == pytest.approx(2/3)
    assert group["policies"]["recommended_bet"]["coverage"] == 0
    assert group["full_candidate_calibration"]["n"] == 6
    assert group["policies"]["research_candidate"]["calibration"]["n"] == 2
    assert group["full_candidate_calibration"]["brier"] > group["policies"]["research_candidate"]["calibration"]["brier"]
    assert group["evidence_status"] == "insufficient_evidence"


def test_latest_capture_is_chosen_without_consulting_results():
    earlier, later = receipt(), receipt()
    later["captured_at"] = "2026-11-01T12:02:00+00:00"
    later["candidates"].append(candidate("ungraded", .44, 160))
    later["decision"]["research_candidate"] = {"player_id": "ungraded", "probability": .44}
    report = evaluate([later, earlier], outcomes(), now=NOW)
    assert report["accepted_latest_receipts"] == 1
    assert report["superseded_valid_receipts"] == 1
    assert report["groups"][0]["paired_baseline_vs_research"]["games"] == 0
    assert report["groups"][0]["policies"]["research_candidate"]["betting"]["pending_or_awaiting_box"] == 1


def test_pending_live_touchdown_and_void_are_never_losses_or_calibration_observations():
    pending, void, awaiting = receipt("pending"), receipt("void"), receipt("awaiting")
    report = evaluate([pending, void, awaiting], {**outcomes("pending", status="in_progress"),
        **outcomes("void", status="cancelled"), **outcomes("awaiting", baseline="awaiting_box", research="awaiting_box")}, now=NOW)
    group = report["groups"][0]
    assert group["full_candidate_calibration"]["n"] == 0
    for lane in ("baseline_selected", "research_candidate"):
        betting = group["policies"][lane]["betting"]
        assert betting["losses"] == 0
        assert betting["voids"] == 1
        assert betting["pending_or_awaiting_box"] == 2
        assert betting["settled_risked_units"] == 0
        assert betting["roi"] is None


def test_price_without_recorded_book_or_with_future_quote_cannot_be_invented():
    row = candidate("one", .7, -1200)
    quote, error = frozen_quote(row)
    assert error is None
    assert quote["profit_on_win"] == pytest.approx(1/12)
    row["bookmaker"] = None
    assert frozen_quote(row)[1] == "missing_or_invalid_price"
    row["bookmaker"] = "saved_book"
    original_source = row.pop("price_source_at")
    assert frozen_quote(row)[1] == "missing_provider_price_timestamp"
    row["price_source_at"] = original_source
    row["source_timestamp"] = "2026-11-01T12:05:00+00:00"
    assert frozen_quote(row)[1] == "invalid_price_timing"


def test_recalibration_requires_evidence_and_chronological_games():
    assert chronological_calibration([], enabled=True)["status"] == "insufficient_evidence"
    records = []
    for game in range(80):
        kick = (datetime(2026, 1, 1, tzinfo=UTC)+timedelta(days=game)).isoformat()
        for player in range(12):
            p = .2+.1*(player % 5)
            records.append({"game_id": str(game), "player_id": str(player), "kickoff_utc": kick,
                            "probability": p, "result": "win" if (game*7+player*3) % 10 < round(p*10) else "loss"})
    report = chronological_calibration(records, enabled=True)
    assert report["status"] == "research_candidate_fitted"
    assert report["training_games"] == 56
    assert report["heldout_games"] == 24
    assert report["promotion_gate_passed"] is False
    assert report["promotion_performed"] is False
    if report["status"] == "research_candidate_fitted":
        assert report["trained_through"] < report["heldout_start"]
        assert report["heldout_original"]["n"] == 24*12
        assert report["heldout_brier_delta_95_game_cluster_interval"] is not None


def test_cli_reads_original_receipts_without_writing_database_or_inventing_dnp_losses(tmp_path):
    path = tmp_path / "frozen.db"
    frozen = receipt()
    with sqlite3.connect(path) as conn:
        conn.executescript("""
          CREATE TABLE board_snapshots (key TEXT PRIMARY KEY,payload TEXT);
          CREATE TABLE games (game_id TEXT,league_id TEXT,kickoff_utc TEXT,status TEXT,data_tier TEXT);
          CREATE TABLE published_stats (game_id TEXT,player_id TEXT,market_id TEXT,actual REAL,source TEXT);
          CREATE TABLE player_game_stats (game_id TEXT,player_id TEXT,provider TEXT,revision INTEGER,ingested_at TEXT,
            rush_td INTEGER,rec_td INTEGER,quality_status TEXT);
        """)
        conn.execute("INSERT INTO board_snapshots VALUES (?,?)", ("td-decision-receipt-v1:sample", json.dumps(frozen)))
        conn.execute("INSERT INTO board_snapshots VALUES (?,?)", ("td-pregame-candidates-v1:g1", json.dumps(frozen)))
        conn.execute("INSERT INTO games VALUES (?,?,?,?,?)", ("g1", "nfl", frozen["kickoff_utc"], "final", "historical"))
        conn.execute("INSERT INTO published_stats VALUES (?,?,?,?,?)", ("g1", "receiver", "anytime_td", 0, "espn.summary.participation_unconfirmed"))
        conn.execute("INSERT INTO player_game_stats VALUES (?,?,?,?,?,?,?,?)", ("g1", "favorite", "nflverse", 1, NOW.isoformat(), 0, 0, "ok"))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    report = audit(path, now=NOW)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert report["source"]["legacy_superseded_by_immutable_history"] == 1
    assert report["accepted_latest_receipts"] == 1
    assert report["groups"][0]["policies"]["baseline_selected"]["betting"]["losses"] == 1
    assert report["groups"][0]["policies"]["research_candidate"]["betting"]["losses"] == 0
    assert report["groups"][0]["paired_baseline_vs_research"]["games"] == 0


def test_confirmed_inactive_and_passing_touchdowns_grade_correctly():
    game = {"game_id": "g1", "status": "final"}
    assert _grade(game, "one", {("g1", "one"): {"source": "espn.summary.confirmed_inactive", "actual": 0}}, {})["result"] == "void"
    assert _grade(game, "one", {}, {("g1", "one"): [{"provider": "nflverse", "revision": 1,
        "ingested_at": NOW.isoformat(), "rush_td": 0, "rec_td": 0, "pass_td": 4}]})["result"] == "loss"
