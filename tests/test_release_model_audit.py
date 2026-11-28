from release_model_audit import evaluate


def sample(**changes):
    return dict(shadow_id="a", league_id="nfl", model_version_id="test-v1", game_id="g", player_id="p",
                forecast_as_of="2026-01-01T10:00:00Z", kickoff_utc="2026-01-01T12:00:00Z",
                data_tier="upcoming", side="yes", status="final", result="win", forecast_probability=.6,
                market_implied_raw=.5, **changes)


def test_audit_never_chooses_a_settled_freeze_over_a_later_pending_freeze():
    early = sample()
    later = {**early, "shadow_id": "b", "forecast_as_of": "2026-01-01T11:00:00Z", "result": None}
    result = evaluate([early, later])
    assert result["models"][0]["settled"] == 0
    assert not result["validated_play"]


def test_audit_excludes_replays_missing_timestamps_and_invalid_probabilities():
    original = sample()
    rows = [original, {**original, "player_id": "replay", "components": '{"retrospective":true}'},
            {**original, "player_id": "late", "forecast_as_of": "2026-01-02T12:00:00Z"},
            {**original, "player_id": "missing", "forecast_as_of": None},
            {**original, "player_id": "invalid", "forecast_probability": None}]
    result = evaluate(rows)
    assert result["models"][0]["settled"] == 1
    assert abs(result["models"][0]["brier"] - .16) < 1e-9
    assert not result["models"][0]["evidence_gates_pass"]
