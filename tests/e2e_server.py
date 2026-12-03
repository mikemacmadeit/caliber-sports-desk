"""Disposable loopback API for browser tests. Never imported by production code.

Real routes, accounts, hashing, sessions, gates and database transactions. Only
external mail/payment delivery is replaced; no real credentials are read.
"""
import os
from pathlib import Path
import sys
import tempfile
from datetime import UTC, datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("packages/core", "services/api", "tests")]
temporary = tempfile.TemporaryDirectory(prefix="caliber-e2e-")
os.environ.update(APP_ENV="test", DATABASE_URL=f"sqlite:///{Path(temporary.name).as_posix()}/e2e.db",
                  PARQUET_DIR=f"{temporary.name}/parquet", WEB_ORIGIN="http://127.0.0.1:3119,http://127.0.0.1:8119",
                  SMTP_HOST="", STRIPE_SECRET_KEY="", STRIPE_WEBHOOK_SECRET="",
                  ODDS_API_KEY="", CFBD_API_KEY="", OPENAI_API_KEY="", API_SPORTS_KEY="")

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from app.main import app
from app import auth_routes
from app.billing import apply_subscription, BillingError
from spe.db.session import init_db, session_factory
from spe.db.models import AccountUser, Game, League, Season, Sport, Team, Venue

mailbox = {}
auth_routes.mail_configured = lambda: True
auth_routes.send_email_verification = lambda email, token: mailbox.update({email: {"kind": "verify", "token": token}})
auth_routes.send_password_reset = lambda email, token: mailbox.update({email: {"kind": "reset", "token": token}})


def seed_td_browser_date():
    """Only expose a test slate; the browser supplies its explicit card fixture."""
    with session_factory() as db:
        db.add(Sport(sport_id="football", name="Football")); db.flush()
        db.add(League(league_id="fbs", sport_id="football", name="Test college league", classification="fbs")); db.flush()
        db.add_all([
            Season(season_id="fbs-2099", league_id="fbs", year=2099,
                   start_at=datetime(2099, 1, 1, tzinfo=UTC), end_at=datetime(2099, 12, 31, tzinfo=UTC)),
            Team(team_id="browser-away", league_id="fbs", name="Browser Away", abbreviation="BWA"),
            Team(team_id="browser-home", league_id="fbs", name="Browser Home", abbreviation="BWH"),
            Venue(venue_id="browser-stadium", name="Browser Stadium", lat=0, lon=0, roof_type="dome", surface="turf"),
        ]); db.flush()
        db.add(Game(game_id="browser-td-game", league_id="fbs", season_id="fbs-2099",
                    home_team_id="browser-home", away_team_id="browser-away", venue_id="browser-stadium",
                    kickoff_utc=datetime(2099, 1, 2, 18, tzinfo=UTC), status="scheduled", data_tier="experimental"))
        db.commit()


def checkout(user):
    if not user.email_verified_at:
        raise BillingError("Verify your email before subscribing.", status=403)
    return f"http://127.0.0.1:8119/__test/provider/{user.user_id}"


auth_routes.create_checkout = checkout
auth_routes.create_portal = checkout


@app.get("/__test/mail")
def mail(email: str):
    return mailbox.get(email, {})


@app.get("/__test/provider/{user_id}", response_class=HTMLResponse)
def provider(user_id: str):
    # The local fake provider exists only in this disposable test process.
    with session_factory() as db:
        user = db.get(AccountUser, user_id)
        if not user:
            raise HTTPException(404)
        action = "cancel" if user.subscription_status == "active" else "pay"
    return f'<h1>Test payment provider</h1><form method="post" action="/__test/provider/{user_id}/{action}"><button>{action}</button></form>'


@app.post("/__test/provider/{user_id}/{action}")
def payment(user_id: str, action: str):
    if action not in {"pay", "cancel"}:
        raise HTTPException(400)
    with session_factory() as db:
        user = db.get(AccountUser, user_id)
        if not user or not user.email_verified_at:
            raise HTTPException(403)
        apply_subscription(user, {"id": "sub_test", "customer": "cus_" + user_id,
                           "status": "active" if action == "pay" else "canceled",
                           "current_period_end": int((datetime.now(UTC) + timedelta(days=30)).timestamp())})
        db.commit()
    return RedirectResponse("http://127.0.0.1:3119/account", status_code=303)


if __name__ == "__main__":
    import uvicorn
    init_db()
    seed_td_browser_date()
    try:
        uvicorn.run(app, host="127.0.0.1", port=8119)
    finally:
        from spe.db import session
        if session._engine:
            session._engine.dispose()
        temporary.cleanup()
