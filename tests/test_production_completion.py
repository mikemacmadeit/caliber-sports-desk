from datetime import UTC, datetime, timedelta
import ssl

import pytest


def test_mail_uses_verified_tls_and_closes_without_waiting_for_quit(monkeypatch):
    from app import mail
    from spe.config import settings
    for key, value in dict(smtp_host="mail.example.test", smtp_port=587, smtp_from="desk@example.test",
                           smtp_user="", web_origin="https://desk.example.test").items():
        monkeypatch.setattr(settings, key, value)
    calls = []

    class SMTP:
        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] < 14
        def starttls(self, context):
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        def send_message(self, message):
            calls.append(message["To"])
        def close(self):
            calls.append("closed")

    monkeypatch.setattr(mail, "DeadlineSMTP", SMTP)
    mail.send_password_reset("recipient@example.test", "test-token")
    assert calls == ["recipient@example.test", "closed"]


def test_mail_deadline_prevents_another_network_operation(monkeypatch):
    from app.mail import DeadlineSMTP
    smtp = DeadlineSMTP()
    smtp.deadline = 0
    with pytest.raises(TimeoutError):
        smtp._remaining()


def test_old_results_are_refetched_in_bounded_rotation(db, monkeypatch):
    from spe.publishing import boxes
    from spe.db.models import Game, PublishedPick, PublishedResult, PublishedStat
    from test_publication_pipeline import seed, row, NOW
    from spe.publishing.ledger import publish, settle, history
    game = seed(db)
    publish(db, [row()], NOW)
    db.flush()
    pick = db.query(PublishedPick).one()
    game.status = "final"
    game.kickoff_utc = NOW - timedelta(days=60)
    db.add(PublishedResult(pick_id=pick.pick_id, result="loss", actual=0, units=-1, settled_at=NOW, evidence={}))
    db.flush()
    monkeypatch.setattr(boxes, "_espn_event_id", lambda *_: "event")
    monkeypatch.setattr(boxes, "parse", lambda _: [{"name": "Player", "espn_id": "p", "markets": {"rushing_yards": 80}}])
    monkeypatch.setattr("spe.identity.results.match_result", lambda people, *args: people[0])
    seen = []
    def fetch(*args):
        seen.append(args)
        return {"boxscore": {}}
    assert boxes.ingest(db, fetch=fetch, reconcile_limit=1)["reconciled_archive_games"] == 1
    db.flush()
    assert db.get(PublishedStat, "g|p|rushing_yards").actual == 80
    settle(db)
    db.flush()
    assert history(db)["rows"][0]["result"] == "win"
    # A targeted recheck is available even without advancing the rotating scan.
    assert boxes.ingest(db, fetch=fetch, game_ids=["g"])["written"] == 1
    assert len(seen) == 2


def test_a_final_game_with_no_espn_event_is_a_data_gap_not_an_outage(db, monkeypatch):
    from spe.publishing import boxes
    from test_publication_pipeline import seed, row, NOW
    from spe.publishing.ledger import publish

    game = seed(db)
    publish(db, [row()], NOW)
    db.flush()
    game.status = "final"
    game.kickoff_utc = NOW - timedelta(days=1)
    db.flush()
    monkeypatch.setattr(boxes, "_espn_event_id", lambda *_: None)
    result = boxes.ingest(db, fetch=lambda *_: pytest.fail("No event means nothing to fetch"), reconcile_limit=0)
    assert result["status"] == "ok"
    assert result["unmapped_games"] == 1
    assert result["failed_games"] == 0


def test_reconciliation_can_be_disabled_without_external_reads(db):
    from spe.publishing.boxes import ingest
    assert ingest(db, fetch=lambda *_: pytest.fail("No games should be fetched"), reconcile_limit=0)["written"] == 0


def test_direct_api_cookie_mutation_rejects_foreign_origin(db):
    from app.main import app
    from app.deps import db_session
    from fastapi.testclient import TestClient
    from spe.accounts.auth import register_user, open_session, user_for_token
    user = register_user(db, "origin@example.test", "Origin-test-password")
    token = open_session(db, user)
    db.commit()
    app.dependency_overrides[db_session] = lambda: db
    try:
        with TestClient(app) as client:
            client.cookies.set("caliber_session", token)
            response = client.post("/v1/auth/logout", headers={"Origin": "https://attacker.example"})
            assert response.status_code == 403
            assert user_for_token(db, token) is not None
            response = client.post("/v1/auth/logout", headers={"Origin": "https://attacker.example", "Authorization": "Basic ignored"})
            assert response.status_code == 403
            assert user_for_token(db, token) is not None
            # An explicit bearer credential is independent of browser cookie trust.
            response = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == 200
    finally:
        app.dependency_overrides.pop(db_session, None)


def test_release_preflight_flags_development_and_does_not_expose_values():
    from check_release_config import check
    import json
    report = check({"APP_ENV": "dev", "STRIPE_SECRET_KEY": "secret-do-not-print"})
    assert not report["ok"] and any("APP_ENV" in problem for problem in report["errors"])
    assert "secret-do-not-print" not in json.dumps(report)


def test_public_research_cannot_trigger_paid_ai(db, monkeypatch):
    from app.main import app
    from app.deps import db_session
    from fastapi.testclient import TestClient
    from spe.accounts.auth import register_user, open_session
    monkeypatch.setattr("spe.models.ats.board_cache.load_board", lambda *_: pytest.fail("Denied before research generation"))
    user = register_user(db, "research@example.test", "Research-password-123")
    token = open_session(db, user)
    db.commit()
    app.dependency_overrides[db_session] = lambda: db
    try:
        with TestClient(app) as client:
            assert client.get("/v1/ats/test/research?use_ai=true").status_code == 403
            assert client.get("/v1/ats/test/research?use_ai=true", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    finally:
        app.dependency_overrides.pop(db_session, None)
