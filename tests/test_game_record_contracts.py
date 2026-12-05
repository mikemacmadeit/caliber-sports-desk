"""Displayed selections, original quotes and official results form one immutable contract."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import pytest

from spe.db.base import as_utc
from spe.db.models import AtsPrediction, AtsSettlement, AtsCorrection, PublishedPick, PublishedResult, BoardSnapshot, OddsTick
from spe.models.ats.predict import apply_recorded_result
from spe.models.ats.board_cache import keep_finished_spreads, archive_days
from spe.publishing.game_records import publish_moneylines, retain_published_choices
from spe.publishing import ledger
from spe.shadow.ats import capture_ats_predictions, settle_ats_predictions, ats_track_record

NOW = datetime(2026, 12, 1, 18, tzinfo=UTC)


def board(db):
    from test_publication_pipeline import seed
    from spe.ingest.espn_spreads import store_public_spreads
    game = seed(db)
    game.kickoff_utc = NOW + timedelta(hours=2)
    db.flush()
    store_public_spreads(db, now=NOW, quotes=[{"game_id":game.game_id, "bookmaker_id":"book",
        "home_line":-6.5, "away_line":6.5, "home_price":-115, "away_price":-105,
        "home_moneyline":150, "away_moneyline":-170}])
    db.flush()
    row = {"game_id":game.game_id, "league_id":"nfl", "home_team_id":"a", "away_team_id":"b",
        "home_team":"A", "away_team":"B", "kickoff_utc":as_utc(game.kickoff_utc).isoformat(),
        "game_status":"scheduled", "pick_market":"straight_up", "favored_side":"home", "pick_label":"A to win",
        "pick_probability":.65, "p_cover":.65, "price_american":None,
        "ats_side":"away", "ats_team":"B", "ats_line":6.5, "ats_pick_label":"B +6.5", "ats_probability":.58,
        "ats_basis":"score", "home_handicap":-6.5, "sportsbook":"book", "home_spread_price":-115,
        "away_spread_price":-105, "cover_probs_enabled":True, "eligibility":"clean_prospective",
        "predicted_margin":4, "predicted_home_score":28, "predicted_away_score":24, "margin_sigma":13,
        "model_version_id":"test", "quote_source_class":"live_book"}
    from spe.publishing.game_records import attach_moneyline_quotes
    attach_moneyline_quotes(db, [row], now=NOW)
    return game, {"as_of":NOW.isoformat(), "rows":[row]}


def test_saved_grade_never_runs_selection_rules_or_replaces_original_price():
    row = {"home_team":"Home", "away_team":"Away", "favored_side":"home", "pick_market":"straight_up",
        "pick_label":"Home to win", "ats_side":"home", "ats_line":-6.5, "ats_pick_label":"Home -6.5",
        "ats_locked":True, "ats_basis":"number", "rookie_qb_start":"home", "home_handicap":-3,
        "home_spread_price":-115, "home_moneyline":150, "home_record":"1-9", "away_record":"8-2",
        "predicted_margin":-9, "market_home_margin":3, "model_vs_market":-12}
    original = deepcopy(row)
    result = apply_recorded_result(row, status="final", home_score=28, away_score=17)
    assert result["pick_result"] == result["ats_pick_result"] == "correct"
    assert all(result[k] == value for k,value in original.items())
    assert apply_recorded_result(row,status="canceled",home_score=None,away_score=None)["ats_pick_result"] == "void"
    assert apply_recorded_result(row,status="scheduled",home_score=None,away_score=None)["ats_pick_result"] is None


def test_started_board_and_archive_keep_original_side_line_and_price(db):
    game, payload = board(db)
    archive_days(db, payload, now=NOW)
    old = deepcopy(payload)
    fresh = deepcopy(payload)
    fresh.update(as_of=(NOW+timedelta(hours=4)).isoformat())
    fresh["rows"][0].update(game_status="final", home_score=28, away_score=24, ats_side="home",
        ats_line=-3.5, ats_pick_label="A -3.5", home_handicap=-3.5, home_spread_price=-130,
        away_spread_price=110, favored_side="away", home_moneyline=180, model_version_id="new")
    kept = keep_finished_spreads(old, fresh, now=NOW+timedelta(hours=4))
    assert kept["rows"][0]["ats_pick_label"] == "B +6.5"
    assert kept["rows"][0]["away_spread_price"] == -105
    assert kept["rows"][0]["home_moneyline"] == 150
    archive_days(db, kept, now=NOW+timedelta(hours=4))
    saved = db.get(BoardSnapshot,"ats-day:2026-12-01").payload["rows"][0]
    assert saved["ats_pick_label"] == "B +6.5" and saved["saved_at"] == NOW.isoformat()


def test_capture_uses_displayed_ats_quote_probability_and_same_board_run(db):
    game, payload = board(db)
    payload["rows"][0].update(ats_basis="model", ats_cover_margin=8,
        ats_support_contract="selected_side_v1", ats_close_swapped=False, model_vs_market=-8)
    result = capture_ats_predictions(db, NOW, payload=payload)
    assert result["written"] == result["moneylines_published"] == 1
    pred = db.query(AtsPrediction).one()
    assert (pred.side,pred.spread_line,pred.price_american,pred.p_cover) == ("away",6.5,-105,.58)
    assert pred.odds_tick_id is not None
    assert pred.components["display_selection"]["ats_basis"] == "model"
    assert pred.components["display_selection"]["ats_support_contract"] == "selected_side_v1"
    assert pred.components["display_selection"]["ats_close_swapped"] is False
    changed = deepcopy(payload)
    changed["rows"][0].update(ats_side="home", ats_line=-6.5, ats_probability=.7, favored_side="away")
    capture_ats_predictions(db, NOW+timedelta(minutes=1), payload=changed)
    retain_published_choices(db, changed)
    assert db.query(AtsPrediction).count() == 1
    assert changed["rows"][0]["ats_side"] == "away"
    assert changed["rows"][0]["favored_side"] == "home"
    assert changed["rows"][0]["ats_published_at"] == NOW.isoformat()


@pytest.mark.parametrize("frozen_gap", [8, -8, None])
def test_retained_support_uses_frozen_model_inputs_and_clears_fresh_swap_flags(db, frozen_gap):
    from spe.desk.best_bets import spread_shortlist
    game, payload = board(db)
    payload["rows"][0].update(model_vs_market=frozen_gap, ats_cover_margin=8)
    capture_ats_predictions(db, NOW, payload=payload)
    pred = db.query(AtsPrediction).one()
    # Existing freezes predate the additional display metadata.
    legacy = deepcopy(pred.components)
    for key in ("ats_close_swapped", "ats_support_contract", "model_vs_market"):
        legacy["display_selection"].pop(key, None)
    pred.components = legacy
    db.flush()
    original = deepcopy(pred.components)
    fresh = deepcopy(payload)
    fresh["rows"][0].update(model_vs_market=99, predicted_margin=42,
        ats_side="home", ats_close_swapped=True, ats_cover_margin=99, pick_edge_points=99)
    retain_published_choices(db, fresh)
    kept = fresh["rows"][0]
    assert kept["ats_side"] == "away" and kept["ats_probability"] == .58
    assert kept["predicted_margin"] == 4
    assert kept["model_vs_market"] == frozen_gap
    assert kept["ats_close_swapped"] is False
    expected = None if frozen_gap is None else -frozen_gap
    assert kept["ats_cover_margin"] == expected
    assert spread_shortlist([kept], date="2026-12-01", now=NOW)[0]["edge_points"] == expected
    assert pred.components == original


def test_retained_original_side_is_graded_after_fresh_opposing_selection(db):
    game, payload = board(db)
    capture_ats_predictions(db, NOW, payload=payload)
    fresh = deepcopy(payload)
    fresh["rows"][0].update(game_status="final", home_score=28, away_score=24,
        ats_side="home", ats_line=-6.5, ats_pick_result="miss")
    retain_published_choices(db, fresh)
    assert fresh["rows"][0]["ats_side"] == "away"
    assert fresh["rows"][0]["ats_pick_result"] == "correct"
    assert db.query(AtsSettlement).count() == 0


def test_capture_rejects_wrong_book_line_or_future_observation(db):
    game, payload = board(db)
    payload["rows"][0]["sportsbook"] = "different-book"
    assert capture_ats_predictions(db,NOW,payload=payload)["written"] == 0
    payload["rows"][0]["sportsbook"] = "book"
    payload["rows"][0]["ats_line"] = 7
    assert capture_ats_predictions(db,NOW,payload=payload)["written"] == 0
    payload["rows"][0]["ats_line"] = 6.5
    for tick in db.query(OddsTick):
        tick.observed_at = NOW+timedelta(minutes=1)
    db.flush()
    assert capture_ats_predictions(db,NOW,payload=payload)["written"] == 0


def test_ats_corrected_scores_void_and_withdrawal_append_and_reconcile_views(db):
    game,payload = board(db)
    capture_ats_predictions(db,NOW,payload=payload)
    game.status="final"; game.home_score=28; game.away_score=24
    db.flush()
    settle_ats_predictions(db,NOW+timedelta(hours=4))
    original = db.query(AtsSettlement).one()
    assert original.result == "cover"
    game.home_score=35; db.flush()
    settle_ats_predictions(db,NOW+timedelta(days=20))
    assert ledger.ats_history(db)["rows"][0]["result"] == "loss"
    assert original.result == "cover" and db.query(AtsCorrection).count() == 1
    assert "2026-12-01" in ledger.slate_dates(db)
    assert ledger.ledger_calendar(db,"2026-12")["units"]["2026-12-01"] == -1
    game.status="canceled"; db.flush()
    settle_ats_predictions(db,NOW+timedelta(days=21))
    assert ledger.ats_history(db)["rows"][0]["result"] == "void"
    assert list(ats_track_record(db)["buckets"].values())[0]["void"] == 1
    game.status="scheduled"; game.home_score=None; game.away_score=None; db.flush()
    settle_ats_predictions(db,NOW+timedelta(days=22))
    assert ledger.ats_history(db)["rows"][0]["result"] == "pending"
    assert ledger.ats_history(db)["rows"][0]["units"] is None
    assert settle_ats_predictions(db,NOW+timedelta(days=23))["corrected"] == 0


def test_moneyline_original_quote_and_corrections_use_official_final_score(db):
    game,payload = board(db)
    assert publish_moneylines(db,payload,now=NOW) == 1
    original = db.query(PublishedPick).one()
    payload["rows"][0]["home_moneyline"] = 250
    assert publish_moneylines(db,payload,now=NOW+timedelta(minutes=1)) == 0
    game.status="final"; game.home_score=28; game.away_score=24; db.flush()
    ledger.settle(db,NOW+timedelta(hours=4))
    day = ledger.ledger_day(db,"2026-12-01")
    assert day["rows"][0]["units"] == 1.5
    game.home_score=21; db.flush()
    ledger.settle(db,NOW+timedelta(days=30))
    assert ledger.ledger_day(db,"2026-12-01")["rows"][0]["result"] == "loss"
    assert db.query(PublishedResult).one().result == "win"
    assert original.snapshot["book_price"] == 150


def test_unpriced_moneyline_counts_outcome_without_inventing_returns(db):
    game,payload = board(db)
    payload["rows"][0].pop("home_moneyline_tick_id")
    publish_moneylines(db,payload,now=NOW)
    game.status="final"; game.home_score=28; game.away_score=24; db.flush()
    ledger.settle(db,NOW+timedelta(hours=4))
    day = ledger.ledger_day(db,"2026-12-01")
    assert day["summary"]["win"] == 1 and day["summary"]["priced_bets"] == 0
    assert day["rows"][0]["units"] is None
    assert ledger.history(db)["summaries"][0]["roi"] is None


def test_verified_archive_fills_moneyline_and_ats_but_after_game_archive_does_not(db):
    game,payload = board(db)
    archive_days(db,payload,now=NOW)
    game.status="final"; game.home_score=28; game.away_score=24; db.flush()
    before = deepcopy(db.get(BoardSnapshot,"ats-day:2026-12-01").payload)
    day = ledger.ledger_day(db,"2026-12-01")
    assert {r["market_id"] for r in day["rows"]} == {"point_spread","moneyline"}
    assert day["summary"]["win"] == 2
    assert ledger._ledger_days(db,["2026-12-01"],"all")["2026-12-01"] == day["rows"]
    assert db.get(BoardSnapshot,"ats-day:2026-12-01").payload == before
    invalid = deepcopy(before); invalid["rows"][0]["saved_at"] = (NOW+timedelta(hours=4)).isoformat()
    db.get(BoardSnapshot,"ats-day:2026-12-01").payload = invalid; db.flush()
    assert ledger.ledger_day(db,"2026-12-01")["rows"] == []


def test_postgame_download_is_not_backdated_or_eligible_for_capture(db):
    from spe.ingest.espn_spreads import store_public_spreads
    game,payload = board(db)
    late = NOW+timedelta(hours=4)
    store_public_spreads(db,now=late,quotes=[{"game_id":game.game_id,"bookmaker_id":"book",
        "home_line":-3.5,"away_line":3.5,"home_price":-110,"away_price":-110}])
    latest = db.query(OddsTick).order_by(OddsTick.captured_at.desc()).first()
    assert as_utc(latest.captured_at) == as_utc(latest.observed_at) == late
    assert latest.is_live is True
    assert capture_ats_predictions(db,late,payload=payload)["written"] == 0


def test_free_payload_parses_moneylines_and_does_not_invent_missing_prices():
    from spe.ingest.espn_spreads import quotes_from_scoreboard
    odds = {"provider":{"name":"Book"}, "pointSpread":{
        "home":{"close":{"line":"-6.5","odds":"-115"}},
        "away":{"close":{"line":"+6.5","odds":"-105"}}},
        "moneyline":{"home":{"close":{"odds":"+150"}},"away":{"close":{"odds":"-170"}}}}
    payload = {"events":[{"id":"1","competitions":[{"odds":[odds]}]}]}
    quote = quotes_from_scoreboard(payload,"nfl")[0]
    assert (quote["home_moneyline"],quote["away_moneyline"]) == (150,-170)
    del odds["moneyline"]
    assert "home_moneyline" not in quotes_from_scoreboard(payload,"nfl")[0]


def test_two_books_cannot_form_one_spread_quote():
    import pandas as pd
    from spe.models.ats.predict import _coherent_spread_quotes
    data = pd.DataFrame([
        {"game_id":"g","side":"home","line":-6.5,"price_american":-110,"bookmaker_id":"a","captured_at":NOW},
        {"game_id":"g","side":"away","line":6.5,"price_american":120,"bookmaker_id":"b","captured_at":NOW},
    ])
    quote = _coherent_spread_quotes(data).iloc[0]
    assert quote["bookmaker_id"] == "a" and pd.isna(quote["away_spread_price"])


def test_worker_captures_exact_refreshed_board_without_second_prediction(db,monkeypatch):
    from spe.shadow.ats import refresh_and_capture_ats
    game,payload = board(db)
    monkeypatch.setattr("spe.models.ats.board_cache.refresh_board",lambda session:payload)
    monkeypatch.setattr("spe.shadow.ats.predict_upcoming_ats",lambda *a,**kw:pytest.fail("second prediction run"))
    result = refresh_and_capture_ats(db,NOW)
    assert result["written"] == result["moneylines_published"] == 1
    assert db.get(BoardSnapshot,"ats").payload["rows"][0]["ats_side"] == "away"


@pytest.mark.parametrize("targeted", [False, True])
def test_game_publications_do_not_enter_player_box_ingestion(db, monkeypatch, targeted):
    from spe.db.models import Player, PublishedStat
    from spe.publishing import boxes

    game, payload = board(db)
    assert publish_moneylines(db, payload, now=NOW) == 1
    game.status = "final"
    game.home_score, game.away_score = 28, 24
    db.flush()
    monkeypatch.setattr(boxes, "_espn_event_id", lambda *_: "event")
    options = {"game_ids": [game.game_id]} if targeted else {}
    empty = boxes.ingest(db, fetch=lambda *_: pytest.fail("Game-only picks need no player box"), **options)
    assert empty["written"] == empty["reconciled_archive_games"] == 0

    db.add(Player(player_id="espn:123", name="Runner", position="RB", position_group="RB"))
    db.add(PublishedPick(pick_id="prop", game_id=game.game_id, league_id=game.league_id,
        market_id="rushing_yards", published_at=NOW, kickoff_utc=game.kickoff_utc,
        snapshot={"player_id": "espn:123", "player_name": "Runner", "side": "over", "line": 60.5}))
    db.flush()
    official = {"boxscore": {"players": [{"statistics": [{"name": "rushing", "labels": ["YDS", "TD"],
        "athletes": [{"athlete": {"id": "123", "displayName": "Runner"}, "stats": ["80", "1"]}]}]}]}}
    assert boxes.ingest(db, fetch=lambda *_: official, **options)["written"] == 2
    assert db.get(PublishedStat, f"{game.game_id}|espn:123|rushing_yards").actual == 80
    assert {stat.player_id for stat in db.query(PublishedStat)} == {"espn:123"}
