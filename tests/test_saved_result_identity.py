from datetime import timedelta

from sqlalchemy import event

from spe.accounts.saved_results import grade_saved, identities, refresh_saved_stats
from spe.db.base import utcnow
from spe.db.models import Player, PublishedStat, Outcome, Market, WatchlistEntry
from spe.publishing.bookmark_identity import selection_key, legacy_home_ids
from test_publication_pipeline import seed


def saved(player="p", market="anytime_td", side="yes", line=None):
    row = dict(game_id="g", player_id=player, market_id=market, side=side, line=line,
               player="Same Name", pick="Anytime TD", kickoff="2026-12-05T18:00:00Z", price=150)
    return {**row, "id": selection_key(row)}


def stat(db, player="p", market="anytime_td", actual=1, source="espn.summary.final"):
    row = PublishedStat(key=f"g|{player}|{market}", game_id="g", player_id=player,
                        market_id=market, actual=actual, source=source, observed_at=utcnow())
    db.add(row)
    db.flush()
    return row


def test_saved_research_props_and_td_alternates_grade_without_any_desk_card(db):
    game = seed(db); game.status = "final"
    prop, alternate = saved(market="receptions", side="over", line=4.5), saved(player="alternate")
    stat(db, market="receptions", actual=5); stat(db, player="alternate")
    result = grade_saved(db, [prop, alternate])
    assert [result[r["id"]]["result"] for r in [prop, alternate]] == ["win", "win"]
    game.status = "in_progress"; db.flush()
    assert grade_saved(db, [alternate])[alternate["id"]]["result"] == "pending"


def test_missing_participation_inactive_canceled_and_corrections(db):
    game = seed(db); game.status = "final"
    pick = saved()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "pending"
    official = stat(db, actual=0, source="espn.summary.participation_unconfirmed")
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "pending"
    official.source = "espn.summary.confirmed_inactive"; db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "void"
    official.source = "espn.summary.final"; db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "loss"
    official.actual = 1; db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "win"
    game.status = "canceled"; db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "void"


def test_identity_mismatch_and_unverified_source_never_borrow_another_players_result(db):
    game = seed(db); game.status = "final"
    pick, other = saved(), saved(player="other")
    stat(db, player="other"); stat(db, source="demo")
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "pending"
    wrong = {**other, "id": pick["id"]}
    assert grade_saved(db, [wrong])[wrong["id"]]["result_reason"] == "identity_unconfirmed"


def test_legacy_canonical_keys_and_only_unambiguous_aliases_are_resolved(db):
    seed(db)
    db.add(Market(market_id="anytime_td", market_type="prop", stat="td", grading_rule="anytime"))
    db.add_all([Player(player_id=p, name="Same Name", position="RB", position_group="RB") for p in ["p", "other"]]); db.flush()
    pick = saved()
    db.add(Outcome(outcome_id="o", game_id="g", player_id="p", market_id="anytime_td", side="yes")); db.flush()
    legacy = {"game_id": "g", "id": legacy_home_ids({**pick, "player_name": "Same Name"})[0]}
    assert identities(db, [legacy])[legacy["id"]]["player_id"] == "p"
    db.add(Outcome(outcome_id="o2", game_id="g", player_id="other", market_id="anytime_td", side="yes")); db.flush()
    assert not identities(db, [legacy])
    assert identities(db, [{"game_id": "g", "id": pick["id"]}])[pick["id"]]["player_id"] == "p"


def test_watchlist_results_are_account_scoped_and_cannot_be_supplied_by_client(db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.deps import db_session
    from spe.accounts.auth import register_user, open_session
    game = seed(db); game.status = "final"
    first, second = [register_user(db, address, "long-password") for address in ["one@example.com", "two@example.com"]]
    tokens = [open_session(db, user) for user in [first, second]]
    pick = saved(); stat(db, actual=0); db.commit()
    app.dependency_overrides[db_session] = lambda: db
    try:
        client = TestClient(app)
        headers = {"authorization": f"Bearer {tokens[0]}"}
        response = client.post("/v1/watchlist", headers=headers, json={"action": "save", "id": pick["id"], "selection": {**pick, "result": "win"}})
        assert response.status_code == 200
        assert response.json()["saved"][0]["result"] == "loss"
        assert response.json()["saved"][0]["player_id"] == "p"
        assert client.get("/v1/watchlist").status_code == 401
        assert client.get("/v1/watchlist", headers={"authorization": f"Bearer {tokens[1]}"}).json()["saved"] == []
    finally:
        app.dependency_overrides.clear()


def test_grade_saved_queries_do_not_grow_per_bookmark(db):
    game = seed(db); game.status = "final"
    picks = [saved(player=f"p{i}") for i in range(100)]
    queries = []
    def record(*args): queries.append(args[2])
    event.listen(db.get_bind(), "before_cursor_execute", record)
    try:
        assert len(grade_saved(db, picks)) == 100
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", record)
    assert len([q for q in queries if q.lstrip().upper().startswith("SELECT")]) == 2


def test_saved_worker_ingests_private_alternative_and_never_counts_passing_tds(db, monkeypatch):
    from spe.accounts.auth import register_user
    game = seed(db); game.status = "final"; game.kickoff_utc = utcnow() - timedelta(days=1)
    db.add(Player(player_id="espn:123", name="Same Name", position="QB", position_group="QB")); db.flush()
    user = register_user(db, "private@example.com", "long-password")
    pick = saved(player="espn:123")
    db.add(WatchlistEntry(user_id=user.user_id, selection_id=pick["id"], payload=pick, saved_at=utcnow())); db.flush()
    monkeypatch.setattr("spe.ingest.espn_box._espn_event_id", lambda *_: "event")
    box = {"header": {"competitions": [{"status": {"type": {"name": "STATUS_FINAL"}}, "competitors": [{"homeAway": "home", "score": "28"}, {"homeAway": "away", "score": "21"}]}]},
           "boxscore": {"players": [{"statistics": [{"name": "passing", "labels": ["C/ATT", "TD"], "athletes": [{"athlete": {"id": "123", "displayName": "Same Name"}, "stats": ["20/30", "4"]}]}]}]}}
    assert refresh_saved_stats(db, fetch=lambda *_: box)["written"] == 1
    db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "loss"
    box["boxscore"]["players"][0]["statistics"].append({"name": "rushing", "labels": ["YDS", "TD"], "athletes": [{"athlete": {"id": "123", "displayName": "Same Name"}, "stats": ["10", "1"]}]})
    refresh_saved_stats(db, fetch=lambda *_: box); db.flush()
    assert grade_saved(db, [pick])[pick["id"]]["result"] == "win"
