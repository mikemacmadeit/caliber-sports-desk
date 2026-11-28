"""Saved display archives cannot establish a verified pregame betting record."""

from datetime import timedelta

import pytest

from spe.db.models import PublishedStat
from spe.publishing import ledger
from test_publication_pipeline import NOW, row, seed


def test_saturday_archive_stays_visible_without_verified_returns(db):
    card = ledger.ledger_day(db, "2026-11-14", "all")
    rows = card["rows"]
    assert card["record_status"] == "archived_unverified"
    assert "Excluded from verified performance and returns" in card["note"]
    assert len(rows) == 97
    charlotte = next(row for row in rows if row["sentence"] == "Charlotte +11.5")
    assert charlotte["result"] == "win"
    assert charlotte["detail"].startswith("East Carolina at Charlotte")
    henry = next(row for row in rows if row["sentence"] == "Tyrell Henry under 3.5 receptions")
    assert "-160" in henry["detail"]
    assert not any("Cole Tabb" in row["sentence"] for row in rows)
    spreads = [row for row in rows if row["market_id"] == "point_spread"]
    assert sum(row["result"] == "win" for row in spreads) == 22
    assert sum(row["result"] == "loss" for row in spreads) == 9
    assert all(row["units"] is None for row in rows)
    assert card["summary"]["priced_bets"] == 0
    assert "2026-11-14" in ledger.slate_dates(db)
    assert "2026-11-14" not in ledger.ledger_calendar(db, "2026-11", "all")["units"]
    year = ledger.ledger_year(db, 2026, "all")
    assert year["days"] == 0
    assert year["priced"] == 0
    assert year["units"] == 0


def test_archive_cannot_replace_pending_grade_original_price_or_add_a_pick(db, monkeypatch):
    game = seed(db)
    assert ledger.publish(db, [row()], NOW)["published"] == 1
    db.commit()
    archive = {"rows": [
        {"game_id": "g", "market_id": "rushing_yards", "league_id": "nfl",
         "sentence": "Player over 60.5 rushing yards", "detail": "Other book -135",
         "result": "win", "units": 999},
        {"game_id": "g", "market_id": "anytime_td", "league_id": "nfl",
         "sentence": "Player anytime touchdown", "detail": "Other book +200",
         "result": "win", "units": 2},
    ]}
    monkeypatch.setattr(ledger, "_packaged_day", lambda *a, **kw: archive)

    pending = ledger.ledger_day(db, "2026-11-15", "all")
    assert pending["record_status"] == "saved_pregame"
    assert len(pending["rows"]) == 1
    pick = pending["rows"][0]
    assert pick["result"] == "pending"
    assert pick["units"] is None
    assert "+110" in pick["detail"] and "-135" not in pick["detail"]
    assert ledger.ledger_calendar(db, "2026-11", "all")["units"] == {}

    game.status = "final"
    db.add(PublishedStat(key="g|p|rushing_yards", game_id="g", player_id="p",
                         market_id="rushing_yards", actual=80, source="test.official",
                         observed_at=NOW + timedelta(hours=5)))
    db.commit()
    assert ledger.settle(db, NOW + timedelta(hours=5))["settled"] == 1
    db.commit()
    settled = ledger.ledger_day(db, "2026-11-15", "all")
    assert len(settled["rows"]) == 1
    assert settled["rows"][0]["result"] == "win"
    assert settled["rows"][0]["units"] == pytest.approx(1.1)
    assert ledger.ledger_calendar(db, "2026-11", "all")["units"] == {"2026-11-15": 1.1}
    year = ledger.ledger_year(db, 2026, "all")
    assert year["days"] == 1 and year["priced"] == 1
    assert year["win"] == 1 and year["units"] == pytest.approx(1.1)


@pytest.mark.parametrize("policy", ["scoring_case_v6", "scoring_case_v7", "scoring_case_v8"])
def test_research_only_scorer_cannot_become_a_bet_through_archive(db, monkeypatch, policy):
    from spe.db.models import BoardSnapshot
    from spe.models.player_td.desk_replay import day_card_key

    seed(db)
    card = {"rows": [{"game_id": "g", "league_id": "nfl", "player_id": "p",
                      "player_name": "Player", "retrospective": False,
                      "kickoff_utc": (NOW + timedelta(hours=1)).isoformat(),
                      "decision": {"version": policy, "recommended_bet": None,
                                   "research_candidate": {"player_id": "p", "name": "Player"}}}]}
    db.add(BoardSnapshot(key=day_card_key("2026-11-15", "all"), payload=card, updated_at=NOW))
    db.commit()
    monkeypatch.setattr(ledger, "_packaged_day", lambda *a, **kw: {
        "rows": [{"game_id": "g", "market_id": "anytime_td", "league_id": "nfl",
                  "sentence": "Player anytime touchdown", "detail": "Book +200",
                  "result": "win", "units": 2}]})
    displayed = ledger.ledger_day(db, "2026-11-15", "all")
    assert displayed["record_status"] == "archived_unverified"
    assert displayed["rows"][0]["units"] is None
    assert displayed["summary"]["priced_bets"] == 0
    assert ledger.ledger_calendar(db, "2026-11", "all")["units"] == {}
    assert ledger.ledger_year(db, 2026, "all")["priced"] == 0
