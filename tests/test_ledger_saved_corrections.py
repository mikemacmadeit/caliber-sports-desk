import pytest

from spe.publishing import ledger


def selection(**changes):
    return {"pick_id": "original", "game_id": "nfl:game-one", "league_id": "nfl",
            "kickoff_utc": "2026-11-15T18:00:00Z", "market_id": "anytime_td",
            "sentence": "Player anytime touchdown", "result": "pending", "units": None,
            "detail": "Actual 0", **changes}


@pytest.mark.parametrize("result,expected", [("pending", None), ("void", None), ("loss", -1.0), ("win", 1.5)])
def test_saved_quote_never_overwrites_official_correction(result, expected):
    current = selection(result=result)
    old = selection(pick_id="saved", detail="DraftKings · +150 · Actual 1", result="win", units=1.5)
    merged = ledger._merge_saved([current], [old])
    assert len(merged) == 1
    assert merged[0]["result"] == result
    assert merged[0]["units"] == expected
    assert merged[0]["book_price"] == 150
    assert "Actual 0" in merged[0]["detail"]
    assert "Actual 1" not in merged[0]["detail"]
    assert current["units"] is None  # Reads cannot mutate either source.


def test_same_named_pick_in_another_game_does_not_merge():
    rows = ledger._merge_saved([selection()], [selection(game_id="nfl:game-two", pick_id="another", result="win", units=2)])
    assert len(rows) == 2
    assert rows[0]["result"] == "pending"


@pytest.mark.parametrize("detail", ["Final 28–14", "Actual 150", "Player -3.5", "", "DraftKings · +99"])
def test_numeric_details_cannot_invent_a_saved_price(detail):
    rows = ledger._merge_saved([selection(result="win")], [selection(detail=detail, result="win", units=8)])
    assert rows[0]["units"] is None
    assert ledger._recorded_price({"detail": detail}) is None


def test_original_recorded_price_wins_over_other_saved_quote():
    current = selection(result="win", book_price=120, units=1.2, detail="DraftKings · +120")
    old = selection(result="win", book_price=-250, units=.4, detail="Other · -250")
    merged = ledger._merge_saved([current], [old])
    assert merged == [current]


def test_year_moneyline_breakdown_matches_total_without_reconstruction(monkeypatch):
    rows = [selection(market_id="moneyline", result="win", units=1.2)]
    monkeypatch.setattr(ledger, "slate_dates", lambda *a, **k: ["2026-11-15"])
    monkeypatch.setattr(ledger, "_ledger_days", lambda *a, **k: {"2026-11-15": rows})
    result = ledger.ledger_year(None, 2026, "nfl")
    assert result["win"] == 1
    assert result["units"] == 1.2
    assert result["markets"] == [{"label": "Moneyline", "win": 1, "loss": 0, "push": 0, "pending": 0, "units": 1.2, "priced": 1}]


def test_exact_pick_id_survives_corrected_display_without_duplicate_or_foreign_price():
    current = selection(market_id="point_spread", sentence="nfl:CAR -2.5", result="loss")
    old = selection(market_id="point_spread", sentence="Carolina Panthers -3.5", result="win", detail="Old book · -110", units=1)
    merged = ledger._merge_saved([current], [old])
    assert len(merged) == 1
    assert merged[0]["sentence"] == "nfl:CAR -2.5"
    assert merged[0]["result"] == "loss"
    assert merged[0]["units"] is None
    assert not merged[0].get("book_price")


def test_nfl_team_id_and_saved_full_name_match_same_spread():
    current = selection(market_id="point_spread", sentence="nfl:CAR -2.5", result="loss")
    old = selection(pick_id="old", market_id="point_spread", sentence="Carolina Panthers -2.50", result="win", detail="Old book · -110", units=1)
    merged = ledger._merge_saved([current], [old])
    assert len(merged) == 1
    assert merged[0]["result"] == "loss"
    assert merged[0]["book_price"] == -110
    assert merged[0]["units"] == -1


@pytest.mark.parametrize("sentence", ["Carolina Panthers -3.5", "Buffalo Bills -2.5"])
def test_distinct_lines_and_teams_are_not_collapsed(sentence):
    current = selection(market_id="point_spread", sentence="nfl:CAR -2.5")
    old = selection(pick_id="other", market_id="point_spread", sentence=sentence)
    assert len(ledger._merge_saved([current], [old])) == 2


def test_same_source_id_cannot_merge_known_different_games_or_players():
    current = selection(player_id="one")
    for other in [selection(game_id="nfl:another", player_id="one"), selection(player_id="two")]:
        assert len(ledger._merge_saved([current], [other])) == 2


def test_team_metadata_aliases_are_exact_and_league_scoped(db):
    from spe.db.models import Team, League, Sport
    db.add(Sport(sport_id="football", name="Football"))
    db.flush()
    db.add_all([League(league_id="nfl", sport_id="football", name="NFL", classification="pro"), League(league_id="fbs", sport_id="football", name="FBS", classification="college")])
    db.flush()
    db.add_all([Team(team_id="fbs:61", league_id="fbs", name="Georgia Bulldogs", abbreviation="UGA", aliases=["Georgia"]),
                Team(team_id="fbs:um1", league_id="fbs", name="Miami One", abbreviation="UM"),
                Team(team_id="fbs:um2", league_id="fbs", name="Miami Two", abbreviation="UM")])
    db.flush()
    aliases = ledger._ledger_team_aliases(db)
    current = selection(league_id="fbs", market_id="point_spread", sentence="fbs:61 +3")
    saved = selection(pick_id="old", league_id="fbs", market_id="point_spread", sentence="Georgia +3.0")
    assert len(ledger._merge_saved([current], [saved], team_aliases=aliases)) == 1
    assert ("fbs", "um") not in aliases
    assert ("fbs", "car") not in aliases
    assert len(ledger._merge_saved([current], [{**saved, "sentence": "Georgia Tech +3"}], team_aliases=aliases)) == 2


def test_rows_without_positive_identity_remain_separate():
    anonymous = {"result": "win", "units": 1}
    assert len(ledger._merge_saved([anonymous], [anonymous])) == 2


def test_ambiguous_market_matches_keep_saved_selection():
    live = [selection(pick_id="one", player_id="one"), selection(pick_id="two", player_id="two")]
    old = selection(pick_id="legacy")
    assert len(ledger._merge_saved(live, [old])) == 3


def test_ledger_serialization_keeps_explicit_player_identity():
    current = ledger._ledger_rows([], [], [selection(player_id="one")])[0]
    other = ledger._ledger_rows([], [], [selection(pick_id="other", player_id="two")])[0]
    assert current["player_id"] == "one"
    assert len(ledger._merge_saved([current], [other])) == 2
