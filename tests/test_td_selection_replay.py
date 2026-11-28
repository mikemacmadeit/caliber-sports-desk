from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.replay_td_selection import replay, render_html


MODEL = "a"*64
CUTOFF = "2026-11-28T12:00:00+00:00"
CAPTURE = "2026-11-28T12:01:00+00:00"
KICK = "2026-11-28T18:00:00+00:00"
NOW = datetime(2026, 11, 28, 22, tzinfo=UTC)


def candidate(pid, probability, price, low):
    return {"player_id": pid, "player_name": pid, "team": "AAA", "position": "WR",
        "forecast": {"p_estimate": probability, "data_cutoff": CUTOFF, "prediction_as_of": CAPTURE,
                     "model_artifact_sha256": MODEL, "model_gate_passed": True, "research_only": False, "play_enabled": True},
        "book_price": price, "bookmaker": "original_book", "source_timestamp": CUTOFF, "price_source_at": CUTOFF,
        "desk_analysis": {"features": {"recent_measured_opportunity_games": 2, "recent_measured_touches": 6,
                                      "carries": 4, "targets": 2, "receptions": 1},
            "current_context": {"availability": {"status": "active", "reported_at": CUTOFF, "observed_at": CUTOFF}},
            "combination": {"scoring_paths": {"status": "active", "baseline_probability": probability,
                "probability_low": low, "probability_high": probability, "history_games": 6, "opponent_games": 6,
                "paths": [{"path": "rec_redzone", "label": "red-zone targets", "player_sample": 4, "recent_games": 2,
                    "recent_share": .3, "longer_share": .2, "share": .25, "projected_opportunities": 1.,
                    "opponent_position_sample": 12, "opponent_rate_ratio": 1.2, "unscaled_expected_tds": .15}]}}}}


def exported():
    saved = {"game_id": "g", "league_id": "nfl", "kickoff_utc": KICK, "captured_at": CAPTURE,
             "model_artifact_sha256": MODEL, "selected_player_id": "favorite",
             "candidates": [candidate("favorite", .7, -300, .65), candidate("receiver", .45, 180, .40)]}
    return {"date": "2026-11-28", "exported_at": NOW.isoformat(),
            "games": [{"game_id": "g", "league_id": "nfl", "kickoff_utc": KICK, "status": "final",
                       "away_abbr": "AAA", "home_abbr": "BBB", "data_tier": "historical"}],
            "snapshots": [{"key": "td-pregame-candidates-v1:g", "payload": saved, "updated_at": CAPTURE}],
            "original_card": {"rows": [{"game_id": "g", "player_id": "favorite", "player_name": "favorite",
                "book_price": -300, "forecast": {"p_estimate": .7, "prediction_as_of": CAPTURE}}]},
            "official": [{"game_id": "g", "player_id": "favorite", "market_id": "anytime_td", "actual": 0, "source": "espn.summary:test"},
                         {"game_id": "g", "player_id": "receiver", "market_id": "anytime_td", "actual": 1, "source": "espn.summary:test"}],
            "stats": []}


def test_replays_current_selector_on_frozen_inputs_without_mutation_or_live_qualification():
    source = exported()
    before = deepcopy(source)
    result = replay(source, now=NOW)
    row = result["games"][0]
    assert source == before
    assert row["baseline"]["name"] == "favorite"
    assert row["research_candidate"]["name"] == "receiver"
    assert row["research_candidate"]["probability"] == .45
    assert row["selected_case"]["bet_qualified"] is False
    assert row["recommended_bet"] is None
    assert result["retrospective"] and not result["prospective"]
    assert result["summary"]["paired"]["net_units_difference"] == pytest.approx(2.8)
    assert result["summary"]["full_candidate_calibration"]["n"] == 2
    assert result["summary"]["research"]["calibration"]["n"] == 1
    assert result["application_writes"] is False
    assert len(result["selector_source_sha256"]) == 64
    assert len(result["input_export_sha256"]) == 64
    assert result["data_as_of"] == source["exported_at"]
    assert result["summary"]["research"]["by_basis"]["conservative_scenario"]["selections"] == 1
    assert result["summary"]["approved_bets"]["selections"] == 0


def test_college_research_uses_frozen_measured_role_without_inventing_a_conservative_range():
    source = exported()
    source["games"][0]["league_id"] = "fbs"
    saved = source["snapshots"][0]["payload"]
    saved["league_id"] = "fbs"
    for row in saved["candidates"]:
        row["desk_analysis"] = {"features": {
            "recent_role_observation_games": 2, "role_complete_boxes": 2,
            "role_recent_appearance_rate": 1, "role_receptions": 5,
            "target_pbp_known": 1, "target_pbp_games": 4,
            "free_targets": 7, "free_inside20_targets": 2}}
    original = deepcopy(source)
    report = replay(source, now=NOW)
    chosen = report["games"][0]
    assert chosen["research_candidate"]["player_id"] == "receiver"
    assert chosen["most_likely"]["player_id"] == "favorite"
    assert chosen["research_candidate"]["research_basis"] == "point_estimate"
    assert chosen["research_candidate"]["research_provisional"] is True
    assert chosen["research_candidate"]["evidence_tier"] == "historical_supported"
    for field in ("stress_low", "stress_high", "conservative_expected_return"):
        assert chosen["research_candidate"][field] is None
    assert chosen["selected_case"]["minimum_american"] is None
    assert chosen["selected_case"]["probability_blockers"]
    assert chosen["recommended_bet"] is None
    assert source == original
    summary = report["summary"]
    assert summary["research"]["by_basis"]["point_estimate"]["selections"] == 1
    assert summary["research"]["mixed_mechanisms"] is False
    assert summary["approved_bets"]["selections"] == 0
    html = render_html(report)
    assert "Unvalidated point-estimate research; conservative range unavailable" in html
    assert "saved SportsDataverse ESPN play-by-play features" in html
    assert "exact game identities not retained" in html
    assert "not proof of improvement" in html
    assert "v6 research" not in html
    for outcome in source["official"]:
        outcome["actual"] = 1-outcome["actual"]
    reversed_outcomes = replay(source, now=NOW)
    assert reversed_outcomes["games"][0]["selected_case"] == chosen["selected_case"]


@pytest.mark.parametrize("problem", ["future_cutoff", "future_quote", "future_context", "duplicate", "invalid_probability", "wrong_model", "after_kickoff"])
def test_bad_candidate_rejects_entire_game_not_just_the_inconvenient_player(problem):
    source = exported(); saved = source["snapshots"][0]["payload"]; row = saved["candidates"][1]
    if problem == "future_cutoff": row["forecast"]["data_cutoff"] = "2026-11-28T14:00:00+00:00"
    elif problem == "future_quote": row["price_source_at"] = "2026-11-28T14:00:00+00:00"
    elif problem == "future_context": row["desk_analysis"]["current_context"]["availability"]["observed_at"] = "2026-11-28T14:00:00+00:00"
    elif problem == "duplicate": row["player_id"] = "favorite"
    elif problem == "invalid_probability": row["forecast"]["p_estimate"] = float("nan")
    elif problem == "wrong_model": row["forecast"]["model_artifact_sha256"] = "b"*64
    else: saved["captured_at"] = KICK
    result = replay(source, now=NOW)
    assert result["summary"]["replayed_games"] == 0
    assert len(result["games"]) == 1
    assert result["games"][0]["replay_status"] == "unavailable"
    assert result["summary"]["full_candidate_calibration"]["n"] == 0
    json.dumps(result, allow_nan=False)


def test_missing_snapshot_and_missing_path_support_remain_visible_passes():
    source = exported()
    source["games"].append({**source["games"][0], "game_id": "missing"})
    for row in source["snapshots"][0]["payload"]["candidates"]:
        row["desk_analysis"]["combination"]["scoring_paths"]["status"] = "research_only"
    report = replay(source, now=NOW)
    actual = next(r for r in report["games"] if r["game_id"] == "g")
    assert report["summary"]["scheduled_exported_games"] == 2
    assert report["summary"]["replayed_games"] == 1
    assert report["summary"]["new_policy_passes"] == 1
    assert actual["research_candidate"] is None
    assert actual["forecast_fallback"]["name"] == "favorite"
    assert actual["forecast_fallback"]["hypothetical_net_units"] is None
    assert report["summary"]["paired"]["games"] == 0
    assert report["summary"]["paired"]["net_units_difference"] is None
    html = render_html(report)
    assert "No eligible paired betting comparison" in html
    assert "No usable saved quote" in html
    assert "research minus baseline: +0.00" not in html
    assert report["summary"]["displayed_names_informational"]["paired_final_new_displayed"]["losses"] == 1
    assert any("scenario range" in b["reason"] for b in actual["dominant_blockers"])


def test_missing_price_does_not_become_an_invented_quote_and_live_td_is_provisional():
    source = exported()
    source["games"][0]["status"] = "in_progress"
    report = replay(source, now=NOW)
    research = report["games"][0]["research_candidate"]
    assert research["result"] == "pending"
    assert research["provisional_live_result"] == "touchdown_observed"
    assert research["hypothetical_net_units"] is None
    assert report["summary"]["full_candidate_calibration"]["n"] == 0
    assert report["summary"]["displayed_names_informational"]["all_new_displayed"]["provisional_live_touchdowns"] == 1
    source["snapshots"][0]["payload"]["candidates"][1].pop("price_source_at")
    passed = replay(source, now=NOW)
    assert passed["games"][0]["research_candidate"] is None
    assert passed["summary"]["new_policy_passes"] == 1


def test_outcomes_do_not_change_selection_and_original_capture_mismatch_is_explicit():
    source = exported()
    source["original_card"]["rows"][0].update(player_id="receiver", player_name="receiver")
    first = replay(source, now=NOW)
    for row in source["official"]: row["actual"] = 1-row["actual"]
    second = replay(source, now=NOW)
    assert first["games"][0]["research_candidate"]["player_id"] == second["games"][0]["research_candidate"]["player_id"]
    assert second["games"][0]["original_published"]["identity_differs_from_snapshot"] is True


def test_published_names_snapshot_only_names_and_model_provenance_are_separate():
    source = exported()
    source["games"].append({**source["games"][0], "game_id": "snapshot_only"})
    extra = deepcopy(source["snapshots"][0])
    extra["key"] = "td-pregame-candidates-v1:snapshot_only"
    extra["payload"]["game_id"] = "snapshot_only"
    for candidate_row in extra["payload"]["candidates"]:
        candidate_row["forecast"].pop("model_artifact_sha256")
    source["snapshots"].append(extra)
    report = replay(source, now=NOW)
    comparison = report["summary"]["original_published_comparison"]
    assert comparison["exported_published_names"] == 1
    assert comparison["replayed_with_published_name"] == 1
    assert comparison["snapshot_only_baselines"] == 1
    assert comparison["same_name_as_snapshot"] == 1
    assert comparison["changed_names_from_published"] == 1
    assert report["summary"]["model_provenance"] == {"per_candidate_hash_verified_games": 1, "envelope_hash_only_games": 1}
    assert "per-candidate exact-model provenance is unverified" in render_html(report)


def test_void_and_unconfirmed_participation_are_not_misses():
    source = exported()
    source["official"][0]["source"] = "espn.summary.confirmed_inactive"
    source["official"][1].update(source="espn.summary.participation_unconfirmed", actual=0)
    report = replay(source, now=NOW)
    assert report["games"][0]["baseline"]["result"] == "void"
    assert report["games"][0]["research_candidate"]["result"] == "awaiting_box"
    assert report["summary"]["paired"]["games"] == 0
    assert report["summary"]["research"]["hypothetical_betting"]["losses"] == 0


def test_td_scoped_export_may_omit_market_but_explicit_other_market_is_ignored():
    source = exported()
    for row in source["official"]:
        row.pop("market_id")
    report = replay(source, now=NOW)
    assert report["games"][0]["baseline"]["result"] == "loss"
    assert report["games"][0]["research_candidate"]["result"] == "win"
    assert report["summary"]["full_candidate_calibration"]["n"] == 2
    source["official"][1]["market_id"] = "passing_touchdowns"
    excluded = replay(source, now=NOW)
    assert excluded["games"][0]["research_candidate"]["result"] == "awaiting_box"
    assert excluded["summary"]["paired"]["games"] == 0


def test_cli_writes_only_requested_artifacts_and_html_escapes_input(tmp_path):
    source = exported(); source["games"][0]["away_abbr"] = "<script>alert('bad')</script>"
    input_path = tmp_path / "export.json"
    raw = json.dumps(source).encode(); input_path.write_bytes(raw)
    prefix = tmp_path / "report"
    result = subprocess.run([sys.executable, "-B", "scripts/replay_td_selection.py", str(input_path), "--output-prefix", str(prefix)],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=True)
    report = json.loads(prefix.with_suffix(".json").read_text())
    html = prefix.with_suffix(".html").read_text(encoding="utf-8")
    assert input_path.read_bytes() == raw
    assert report["input_export_sha256"] == hashlib.sha256(raw).hexdigest()
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "Retrospective research" in html
    assert json.loads(result.stdout)["application_writes"] is False
    assert sorted(p.name for p in tmp_path.iterdir()) == ["export.json", "report.html", "report.json"]
