"""The ATS page serves a saved board instead of waiting on a full refit."""

from datetime import UTC, datetime, timedelta

from spe.models.ats.board_cache import is_fresh, read_board, write_board


def test_saved_board_round_trips(tmp_path):
    path = tmp_path / "ats_board.json"
    write_board({"as_of": "2026-11-07T18:00:00+00:00", "rows": [{"game_id": "g1"}]}, path)
    loaded = read_board(path)
    assert loaded is not None
    assert loaded["rows"][0]["game_id"] == "g1"
    assert loaded["board_cached_at"]


def test_board_is_fresh_inside_the_window():
    now = datetime(2026, 11, 7, 18, 0, tzinfo=UTC)
    payload = {"board_cached_at": (now - timedelta(minutes=10)).isoformat(), "rows": []}
    assert is_fresh(payload, ttl_sec=15 * 60, now=now)
    stale = {"board_cached_at": (now - timedelta(minutes=20)).isoformat(), "rows": []}
    assert not is_fresh(stale, ttl_sec=15 * 60, now=now)


def test_missing_board_is_empty(tmp_path):
    assert read_board(tmp_path / "missing.json") is None


def test_refresh_restores_frozen_future_selection_before_first_write(db, monkeypatch):
    from copy import deepcopy

    from spe.db.models import AtsPrediction, BoardSnapshot, OddsTick
    from spe.models.ats import board_cache
    from spe.shadow.ats import capture_ats_predictions
    from test_game_record_contracts import board

    game, published = board(db)
    now = datetime.now(UTC)
    game.kickoff_utc = now + timedelta(hours=2)
    published["as_of"] = now.isoformat()
    published["rows"][0]["kickoff_utc"] = game.kickoff_utc.isoformat()
    for tick in db.query(OddsTick):
        tick.captured_at = tick.observed_at = now
    db.flush()
    assert capture_ats_predictions(db, now, payload=published)["written"] == 1
    db.commit()
    original = deepcopy(published["rows"][0])
    fresh = deepcopy(published)
    fresh["rows"][0].update(ats_side="home", ats_team="A", ats_line=-3.5,
        ats_pick_label="A -3.5", ats_probability=.73, ats_basis="score", home_handicap=-3.5,
        home_spread_price=-130, away_spread_price=110, sportsbook="new-book",
        favored_side="away", pick_label="B to win", pick_probability=.75, home_moneyline=180)
    monkeypatch.setattr("spe.models.ats.predict.predict_upcoming_ats", lambda *a, **kw: fresh)
    emitted = []
    write_board = board_cache.write_board

    def observe_first_write(payload, path=None):
        emitted.append(deepcopy(payload))
        assert payload["rows"][0]["ats_side"] == original["ats_side"]
        return write_board(payload, path)

    monkeypatch.setattr(board_cache, "write_board", observe_first_write)
    result = board_cache.refresh_board(db)
    assert len(emitted) == 1
    from app.queries import kickoff_day
    archived = db.get(BoardSnapshot, f"ats-day:{kickoff_day(game.kickoff_utc)}").payload
    fields = ("ats_side", "ats_team", "ats_line", "ats_pick_label", "ats_probability", "ats_basis",
        "home_handicap", "home_spread_price", "away_spread_price", "sportsbook",
        "favored_side", "pick_label", "pick_probability", "home_moneyline")
    for payload in (emitted[0], result, db.get(BoardSnapshot, "ats").payload, archived):
        assert {key: payload["rows"][0][key] for key in fields} == {key: original[key] for key in fields}
    pred = db.query(AtsPrediction).one()
    assert (pred.side, pred.spread_line, pred.price_american, pred.p_cover) == ("away", 6.5, -105, .58)


def test_refresh_of_explicit_file_does_not_query_published_choices(tmp_path, monkeypatch):
    from spe.models.ats import board_cache

    payload = {"rows": [{"game_id": "isolated", "ats_side": "home"}]}
    monkeypatch.setattr("spe.models.ats.predict.predict_upcoming_ats", lambda *a, **kw: payload)
    path = tmp_path / "ats_board.json"
    board_cache.refresh_board(None, path)
    assert read_board(path)["rows"] == payload["rows"]
