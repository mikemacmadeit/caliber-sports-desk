from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from datetime import date as calendar_date
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import OperationalError, TimeoutError as DatabaseTimeout
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from spe.adapters.registry import get_adapter, list_adapters
from spe.config import settings
from spe.db.models import (
    FeatureRow,
    Forecast,
    Game,
    InjuryEvent,
    ModelHealthSnapshot,
    ModelVersion,
    Outcome,
    Player,
    Recommendation,
    Settlement,
    SimulationRun,
    Team,
)
from spe.db.session import init_db
from spe.licensing import LICENSES
from spe.market.odds import american_to_decimal, ev_per_dollar
from spe.simulate.engine import PlayerRole, simulate_game

from app.query_types import IsoDay, IsoMonth, League
from app.auth_routes import router as auth_router
from app.deps import db_session, disclaimer
from app.gate import board_query_for, redact, should_redact, subscription_required
from app.queries import (
    eligible_roster_index,
    forecast_payload,
    games_for_slate,
    grade_parlay_tickets,
    kickoff_day,
    latest_forecast,
    latest_tick,
    latest_weather,
    list_called_scorers,
    list_desk_calls,
    list_props,
    prop_row,
    published_game_props,
    recent_kickoff_days,
    ruled_out_keys,
    slate_game,
    slate_today,
    without_duplicate_props,
)
from app.schemas import ParlayEvaluate, SimulationCreate

_public_docs = settings.app_env not in {"prod", "production"}
app = FastAPI(
    title="Caliber API",
    version="0.1.0",
    description="Odds-aware calibrated probability engine for NFL and FBS. Research forecasts only.",
    docs_url="/docs" if _public_docs else None,
    redoc_url="/redoc" if _public_docs else None,
    openapi_url="/openapi.json" if _public_docs else None,
)

_cors_origins = []
for part in str(settings.web_origin or "").split(","):
    origin = part.strip()
    if origin and origin not in _cors_origins:
        _cors_origins.append(origin)
for origin in (("http://localhost:3000", "http://127.0.0.1:3000") if _public_docs else ()):
    if origin not in _cors_origins:
        _cors_origins.append(origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
from app.watchlist import router as watchlist_router
app.include_router(watchlist_router)


def _viewer_is_subscribed(request: Request) -> bool:
    cached = getattr(request.state, "subscription_verified", None)
    if cached is not None:
        return cached
    # The local desk is the operator's own board. Production still requires a subscription.
    if settings.app_env == "dev":
        return True
    from app.access import token_from_request
    if not token_from_request(request):
        return False
    from spe.db.session import session_factory

    from app.access import request_is_subscribed

    db = session_factory()
    try:
        subscribed = request_is_subscribed(request, db)
        request.state.subscription_verified = subscribed
        return subscribed
    except (OperationalError, DatabaseTimeout):
        raise HTTPException(503, "Account access is temporarily unavailable. Please retry.", headers={"Retry-After": "5"}) from None
    except Exception:
        return False
    finally:
        db.close()


@app.middleware("http")
async def hide_calls_until_kickoff(request: Request, call_next):
    """Free accounts see the schedule and the ledger. The call waits for kickoff."""
    path = request.url.path
    needs_sub = subscription_required(request.method, path)
    redact_body = request.method == "GET" and should_redact(path)
    from starlette.concurrency import run_in_threadpool
    try:
        subscribed = await run_in_threadpool(_viewer_is_subscribed, request) if needs_sub or redact_body else False
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
    if needs_sub and not subscribed:
        return JSONResponse({"detail": "subscription_required", "price_usd": "19.99"}, status_code=402)
    response = await call_next(request)
    if not redact_body or subscribed or response.status_code >= 400:
        return response
    media = response.headers.get("content-type") or ""
    if "application/json" not in media:
        return response
    body = getattr(response, "body", None)
    if not body:
        chunks = [chunk async for chunk in response.body_iterator]
        body = b"".join(chunks)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return Response(content=body, status_code=response.status_code, media_type="application/json")
    if not isinstance(payload, dict):
        return Response(content=body, status_code=response.status_code, media_type="application/json")
    return JSONResponse(redact(path, payload, subscribed=False), status_code=response.status_code)


@app.middleware("http")
async def private_api_responses(request: Request, call_next):
    # Direct API cookie clients need the same origin boundary as the web proxy.
    # Bearer clients prove possession explicitly; Stripe webhooks do not use sessions.
    bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.cookies.get("caliber_session") and not bearer:
        origin = request.headers.get("origin")
        if origin and origin not in _cors_origins:
            return JSONResponse({"detail": "Request origin is not allowed."}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = ", ".join(filter(None, [response.headers.get("Vary"), "Cookie", "Authorization"]))
    return response


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.exception_handler(DatabaseTimeout)
@app.exception_handler(OperationalError)
async def sqlite_operational_error_handler(request, exc: OperationalError):  # type: ignore[no-untyped-def]
    """Map SQLite lock waits to 503 instead of an opaque 500 after the web aborts."""
    from fastapi.responses import JSONResponse

    msg = str(getattr(exc, "orig", None) or exc).lower()
    if "locked" in msg or "busy" in msg:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "database_busy",
                "message": "SQLite is busy with an ingest/write job. Retry shortly; data was not replaced with empty rows.",
                "path": str(request.url.path),
            },
        )
    # The driver text includes the database host. Callers only need to retry.
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "5"},
        content={"detail": "database_error", "message": "The database is unavailable. Retry shortly."},
    )


def _research_detail(session: Session, game_id: str):
    from spe.intelligence.present import research_detail

    return research_detail(session, game_id)


def _intelligence_usage(session: Session):
    from spe.intelligence.present import improvement_summary, usage_summary

    summary = usage_summary(session)
    summary["configured"] = bool(settings.openai_api_key)
    summary["improvement"] = improvement_summary(session)
    return summary


def _research_reviews(session: Session):
    from spe.intelligence.present import review_rows

    return review_rows(session)


@app.get("/health")
def health():
    """Cheap database readiness for routing. /ready separately monitors feed freshness."""
    from sqlalchemy import text
    from spe.db.session import get_engine
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True, "service": "caliber-api", "env": settings.app_env}
    except Exception:
        return JSONResponse({"ok": False, "service": "caliber-api"}, status_code=503)


@app.get("/v1/slate")
def slate(
    date: IsoDay | None = None,
    league: League = Query(default="all"),
    include_historical: bool = Query(default=False),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    games = games_for_slate(
        session,
        date,
        league,
        include_historical=include_historical,
        keep_finished=bool(date),
    )
    versions = {
        league: version_id
        for league in ("nfl", "fbs")
        if (version_id := f"m3-{league}-anytime_td") and session.get(ModelVersion, version_id) is not None
    }
    latest_as_of = session.query(Forecast).order_by(Forecast.as_of.desc()).first()
    freshness = latest_as_of.as_of if latest_as_of else None
    return {
        "date": date or "all",
        "league": league,
        "games": [slate_game(session, g, freshness) for g in games],
        "model_versions": versions,
        "data_status": "live_slate" if not include_historical else "includes_historical",
        "disclaimer": disclaimer(),
    }


def _lab_open(request: Request, session: Session) -> None:
    if settings.app_env == "dev":
        return
    from app.access import request_is_subscribed

    if request_is_subscribed(request, session):
        return
    raise HTTPException(403, "subscription_required")


@app.get("/v1/coverage")
def coverage(request: Request, session: Session = Depends(db_session)) -> dict[str, Any]:
    _lab_open(request, session)
    from spe.ingest.coverage import coverage_report

    payload = coverage_report(session)
    payload["disclaimer"] = disclaimer()
    return payload


@app.get("/v1/analytics/summary")
def analytics_summary(
    league: League = Query(default="nfl"),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    from spe.analytics.definitions import PLAYER_METRICS, TEAM_METRICS, UNAVAILABLE
    from spe.db.models import BacktestRun, FeatureRow, PlayerAnalytics, TeamAnalytics
    from sqlalchemy import func

    top = (
        session.query(TeamAnalytics)
        .filter(TeamAnalytics.league_id == league, TeamAnalytics.grain == "season", TeamAnalytics.split == "all")
        .order_by(TeamAnalytics.season_year.desc())
        .limit(40)
        .all()
    )
    last_bt = (
        session.query(BacktestRun)
        .filter(BacktestRun.league_id == league)
        .order_by(BacktestRun.created_at.desc())
        .first()
    )
    return {
        "league_id": league,
        "team_analytics": session.query(func.count(TeamAnalytics.id)).filter(TeamAnalytics.league_id == league).scalar() or 0,
        "player_analytics": session.query(func.count(PlayerAnalytics.id)).filter(PlayerAnalytics.league_id == league).scalar() or 0,
        "pregame_features": session.query(func.count(FeatureRow.feature_id)).scalar() or 0,
        "metrics_team": list(TEAM_METRICS),
        "metrics_player": list(PLAYER_METRICS),
        "unavailable": list(UNAVAILABLE),
        "season_sample": [
            {
                "team_id": r.team_id,
                "season_year": r.season_year,
                "off_epa_per_play": (r.metrics or {}).get("off_epa_per_play"),
                "adj_off_epa": (r.metrics or {}).get("adj_off_epa"),
                "sample_size": r.sample_size,
            }
            for r in top[:12]
        ],
        "latest_backtest": None
        if not last_bt
        else {
            "run_id": last_bt.run_id,
            "market_id": last_bt.market_id,
            "n": last_bt.n,
            "brier": last_bt.brier,
            "log_loss": last_bt.log_loss,
            "ece": last_bt.ece,
            "notes": last_bt.notes,
        },
        "disclaimer": disclaimer(),
    }


@app.get("/v1/games/{game_id}")
def game_detail(game_id: str, session: Session = Depends(db_session)) -> dict[str, Any]:
    game = session.get(Game, game_id)
    if not game:
        raise HTTPException(404, "game not found")
    latest_as_of = session.query(Forecast).order_by(Forecast.as_of.desc()).first()
    roster = eligible_roster_index(session, game)
    injuries = (
        session.query(InjuryEvent)
        .filter(InjuryEvent.game_id == game_id)
        .order_by(InjuryEvent.reported_at.desc())
        .all()
    )
    props = published_game_props(session, game)
    features = [
        f
        for f in session.query(FeatureRow).filter(FeatureRow.game_id == game_id).all()
        if not f.player_id or f.player_id in roster
    ]
    disagreement = []
    for row in props:
        probability = (row.get("forecast") or {}).get("p_estimate")
        price = row.get("book_price")
        if probability is not None and price is not None:
            from spe.market.odds import american_to_implied

            implied = american_to_implied(price)
            if abs(probability - implied) >= 0.05:
                disagreement.append(
                    {
                        "outcome_id": row["outcome_id"],
                        "model_p": probability,
                        "market_implied": implied,
                        "delta": probability - implied,
                    }
                )
    return {
        "game": slate_game(session, game, latest_as_of.as_of if latest_as_of else None),
        "injuries": [
            {
                "player_id": i.player_id,
                "player_name": (session.get(Player, i.player_id).name if session.get(Player, i.player_id) else i.player_id),
                "designation": i.designation,
                "practice_status": i.practice_status,
                "confidence": i.confidence,
                "source": i.source,
                "coverage_complete": i.coverage_complete,
                "reported_at": i.reported_at.isoformat(),
                "quality_status": i.quality_status,
            }
            for i in injuries
            if i.player_id in roster
        ],
        "weather": latest_weather(session, game),
        "key_features": [
            {
                "player_id": f.player_id,
                "as_of": f.as_of.isoformat(),
                "version": f.feature_version,
                "coverage": f.coverage_mask,
                "missingness": f.missingness,
                "blob": f.feature_blob,
            }
            for f in features
        ],
        "props": props,
        "model_disagreement": disagreement,
        "research": _research_detail(session, game_id),
        "disclaimer": disclaimer(),
    }


@app.get("/v1/days")
def days(
    league: League = Query(default="all"),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    today = slate_today()
    games = games_for_slate(session, None, league)
    finished_today = games_for_slate(session, today, league, keep_finished=True)
    dates = sorted(
        {kickoff_day(g.kickoff_utc) for g in (*games, *finished_today) if kickoff_day(g.kickoff_utc)}
        | recent_kickoff_days(session, league, today)
    )
    return {"today": today, "timezone": "America/Chicago", "dates": dates}


@app.get("/v1/props")
def props(
    market: str | None = None,
    min_odds: int | None = None,
    min_ev: float | None = None,
    league: League | None = Query(default="all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    # Serve the saved board when present. A stale file still returns while one
    # background rebuild refreshes it — same pattern as /v1/ats.
    from spe.props.board_cache import load_props

    rows = load_props(session, market, min_odds, min_ev, league, date)
    from spe.desk.day_results import apply_recorded_results

    try:
        apply_recorded_results(session, [], rows)
    except Exception:
        session.rollback()
    from spe.publishing.ledger import current_picks
    published = {r["outcome_id"]: r["pick_id"] for r in current_picks(session, rows)}
    rows = [{**row, "published_pick_id": published.get(row.get("outcome_id"))} for row in rows]
    from spe.publishing.local_board import ensure_local_board
    refresh_status = ensure_local_board(session, date or slate_today(), league or "all")
    return {"market": market or "all", "date": date or "all", "rows": rows,
            "refresh_status": refresh_status, "disclaimer": disclaimer()}


@app.get("/v1/anytime-td/calls")
def anytime_td_calls(
    league: League | None = Query(default="all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    """The one scorer the desk locked for each game. These rows are the win-loss column."""
    payload = list_desk_calls(session, league, date)
    payload["disclaimer"] = disclaimer()
    return payload


@app.get("/v1/anytime-td/replay")
def combined_replay(date: calendar_date, league: League = Query(default="all", pattern="^(all|nfl|fbs)$"),
                    session: Session = Depends(db_session), detail: str = Query("card", pattern="^(card|full)$"), game_id: str | None = None):
    from spe.models.player_td.presentation import card_payload
    from spe.models.player_td.desk_replay import replay_day, saved_day_card
    from spe.models.player_td.desk_replay_results import ensure_live_touchdowns, ensure_results
    from spe.models.player_td.scorer_refresh import ensure_refresh
    day = date.isoformat()
    from app.queries import attach_game_marks
    from sqlalchemy.exc import IntegrityError
    def present(payload):
        if game_id:
            payload = {**payload, "rows": [r for r in payload.get("rows", []) if r.get("game_id") == game_id],
                "unavailable_games": [r for r in payload.get("unavailable_games", []) if r.get("game_id") == game_id]}
        return card_payload(payload) if detail == "card" else payload
    saved = saved_day_card(session, day, league)
    if settings.app_env in {"prod", "production"}:
        # Public requests never launch model/data workers or rebuild past selections.
        result = saved or {"date": day, "league": league, "rows": [], "unavailable_games": [],
                           "note": "This day's card has not been published yet."}
        attach_game_marks(session, result.get("rows") or [])
        from spe.publishing.pipeline import job_status
        result["refresh_status"] = job_status(session, "production_touchdowns")
        from spe.publishing.pipeline import settlement_status
        result["results_refresh_status"] = settlement_status(session)
        return present(result)
    if saved and saved.get("rows"):
        attach_game_marks(session, saved.get("rows") or [])
        session.commit()
        from spe.db.base import as_utc
        upcoming = any(as_utc(r.get('kickoff_utc')) and as_utc(r['kickoff_utc']) > datetime.now(UTC)
                       for r in saved['rows'])
        saved["refresh_status"] = ensure_refresh(day) if upcoming or saved.get('unavailable_games') else "ready"
        saved["results_refresh_status"] = ensure_live_touchdowns(day)
        return present(saved)
    for attempt in range(2):
        try:
            result = replay_day(session, day, league, cached_only=True)
            attach_game_marks(session, result.get("rows") or [])
            session.commit()
            break
        except IntegrityError as exc:
            session.rollback()
            # Two local requests may finish the same new replay together.
            # Re-read the winner's saved snapshots; never rewrite the ledger.
            if attempt or "board_snapshots.key" not in str(exc.orig):
                raise
    result["refresh_status"] = ensure_refresh(day)
    result["results_refresh_status"] = ensure_results(day)
    return present(result)


@app.get("/v1/anytime-td/called")
def anytime_td_called(
    league: League | None = Query(default="all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    rows = list_called_scorers(session, league, date)
    return {"date": date or slate_today(), "rows": rows, "disclaimer": disclaimer()}


@app.get("/v1/props/desk")
def prop_desk(
    league: League = Query(default="all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    """One receptions, receiving, or rushing call per game. Touchdowns stay off."""
    from spe.desk.day_results import apply_recorded_results
    from spe.props.game_picks import load_desk_props, saved_desk_props, store_desk_props

    selected = date or slate_today()
    chosen = saved_desk_props(session, league, selected)
    if chosen is None:
        chosen = load_desk_props(session, league, selected)
        store_desk_props(session, league, selected, chosen)
    index = {row.get("game_id"): session.get(Game, row.get("game_id")) for row in chosen if row.get("game_id")}
    try:
        # A saved card still replaces a live number once the game is final.
        apply_recorded_results(session, [], chosen)
        session.commit()
    except Exception:
        session.rollback()
    return {
        "date": selected,
        "league": league or "all",
        "calls": [_prop_call(row, index.get(row.get("game_id"))) for row in chosen],
        "disclaimer": disclaimer(),
    }


def _prop_call(row: dict[str, Any], game: Any) -> dict[str, Any]:
    away = row.get("away_abbr")
    home = row.get("home_abbr")
    away_score = None if game is None else game.away_score
    home_score = None if game is None else game.home_score
    final = None
    if away and home and away_score is not None and home_score is not None:
        final = f"{away} {away_score}, {home} {home_score}"
    kick = row.get("kickoff_utc")
    if hasattr(kick, "isoformat"):
        kick = kick.isoformat()
    return {
        "outcome_id": row.get("outcome_id"),
        "game_id": row.get("game_id"),
        "league_id": row.get("league_id"),
        "player_name": row.get("player_name"),
        "position": row.get("position"),
        "team_abbr": row.get("team"),
        "team_mark": row.get("team_mark"),
        "away_abbr": away,
        "home_abbr": home,
        "kickoff_utc": kick,
        "game_status": row.get("game_status") or (None if game is None else game.status),
        "final_score": final,
        "market_id": row.get("market_id"),
        "side": row.get("side"),
        "line": row.get("line"),
        "book_price": row.get("book_price"),
        "bookmaker": row.get("bookmaker"),
        "p": (row.get("forecast") or {}).get("p_estimate"),
        "pick": row.get("pick"),
        "result": row.get("result") or "pending",
        "actual": row.get("actual"),
        "player_average": row.get("player_average"),
        "defense_allowed": row.get("defense_allowed"),
        "defense_baseline": row.get("defense_baseline"),
        "defense_games": row.get("defense_games"),
        "team_spread": row.get("team_spread"),
        "matchup_note": _matchup_note(row),
    }


def _matchup_note(row: dict[str, Any]) -> str | None:
    games = row.get("defense_games") or 0
    allowed = row.get("defense_allowed")
    baseline = row.get("defense_baseline")
    if games < 4 or allowed is None or baseline is None:
        return None
    unit = {
        "rushing_yards": "rush yards",
        "receiving_yards": "receiving yards",
        "receptions": "receptions",
    }.get(str(row.get("market_id") or ""), "yards")
    return f"Defense allowed {allowed:.0f} {unit} a game over {int(games)} games, versus {baseline:.0f}."


@app.get("/v1/props/picks")
def prop_picks(league: League = Query(default="all"), date: IsoDay | None = None,
               session: Session = Depends(db_session)) -> dict[str, Any]:
    from spe.props.board_cache import load_slate_props, slate_entries, WARM_MARKETS
    from spe.publishing.ledger import current_picks, day_picks, record_frozen_desk_picks, settle
    selected = date or slate_today()
    games = games_for_slate(session, selected, league)
    entries = slate_entries(session, league, selected)
    rows = load_slate_props(session, league, selected, entries=entries)
    degraded = bool(games) and any(entries.get(market) is None for market in WARM_MARKETS)
    return {"date": selected, "league": league, "games_on_slate": len(games), "degraded": degraded,
            "picks": current_picks(session, rows),
            "day": [pick for pick in day_picks(session, league, selected)
                    if pick.get("market_id") not in {"moneyline", "point_spread"}],
            "note": "Published research opportunities. The day's card stays up after the price window closes and is graded when the result is recorded.",
            "disclaimer": disclaimer()}


@app.get("/v1/published/history")
def published_history(league: League | None = None, market: str | None = None,
                      offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                      session: Session = Depends(db_session)) -> dict[str, Any]:
    from spe.publishing.ledger import history, ats_history, record_frozen_desk_picks, settle
    if market == "point_spread":
        return ats_history(session, league, offset, limit)
    return history(session, league, market, offset, limit)


@app.get("/v1/published/calendar")
def published_calendar(month: IsoMonth,
                       league: League = Query("all", pattern="^(all|nfl|fbs)$"), session: Session = Depends(db_session)):
    from spe.publishing.ledger import ledger_calendar
    return ledger_calendar(session, month, league)


@app.get("/v1/published/day")
def published_day(
    date: IsoDay,
    league: League = Query(default="all"),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    from spe.publishing.ledger import ledger_day, slate_dates

    payload = ledger_day(session, date, league)
    payload["dates"] = slate_dates(session)
    payload["disclaimer"] = disclaimer()
    return payload


@app.get("/v1/published/year")
def published_year(year: int = Query(ge=2020, le=2100),
                   league: League = Query("all", pattern="^(all|nfl|fbs)$"), session: Session = Depends(db_session)):
    from spe.publishing.ledger import ledger_year
    return ledger_year(session, year, league)


@app.get("/v1/desk")
def today_desk(
    league: League = Query("all", pattern="^(all|nfl|fbs)$"),
    date: IsoDay | None = None,
    book: str | None = Query(None, max_length=100),
    market: str | None = Query(None, pattern="^(anytime_td|receptions|receiving_yards|rushing_yards)$"),
    search: str | None = Query(None, max_length=100),
    saved: str | None = Query(None, max_length=2500),
    offset: int = Query(0, ge=0, le=10000), limit: int = Query(30, ge=1, le=60),
    session: Session = Depends(db_session),
):
    from spe.db.models import BoardSnapshot
    from spe.db.base import as_utc
    from app.queries import _team_mark, desk_club_marks
    from spe.publishing.desk import build, public_mark
    from spe.props.board_cache import WARM_MARKETS, entry_key
    selected = date or slate_today()
    try:
        datetime.strptime(selected, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "Use a date in YYYY-MM-DD format")
    now = datetime.now(UTC)
    keys = ["props:" + entry_key(m, league, selected) for m in WARM_MARKETS]
    snapshots = session.query(BoardSnapshot).filter(BoardSnapshot.key.in_(keys)).all()
    games = games_for_slate(session, selected, league)
    game_index = {g.game_id: g for g in games}
    rows = []
    for snapshot in snapshots:
        for row in snapshot.payload.get("rows", []):
            game = game_index.get(row.get("game_id"))
            if game is not None:
                rows.append({
                    **row,
                    "game_status": game.status,
                    "kickoff_utc": as_utc(game.kickoff_utc).isoformat(),
                    **desk_club_marks(game, row),
                })
    payload = build(rows, now=now, book=book, market=market, search=search,
                    saved=set(saved.split(",")) if saved is not None else None, offset=offset, limit=limit)
    updated = min((as_utc(s.updated_at) for s in snapshots), default=None)
    missing = len(snapshots) < len(keys)
    stale = bool(updated and (now - updated).total_seconds() > 900)
    upcoming = [g for g in games if as_utc(g.kickoff_utc) > now and g.status in {"scheduled", "pre", "upcoming"}]
    status = "warming" if missing and upcoming else ("delayed" if stale and upcoming else "ready")
    from spe.publishing.local_board import ensure_local_board
    refresh_status = ensure_local_board(session, selected, league) if upcoming else "idle"
    if refresh_status == "running":
        status = "warming"
    elif refresh_status == "failed":
        status = "delayed"
    return {**payload, "date": selected, "league": league, "status": status,
            "refresh_status": refresh_status,
            "checked_at": now.isoformat(), "updated_at": updated.isoformat() if updated else None,
            "games": [{"id": g.game_id, "league": g.league_id,
                       "matchup": f"{g.away_team.abbreviation} at {g.home_team.abbreviation}",
                       "away_abbr": g.away_team.abbreviation, "home_abbr": g.home_team.abbreviation,
                       "away_mark": public_mark(_team_mark(g.away_team)),
                       "home_mark": public_mark(_team_mark(g.home_team)),
                       "kickoff": as_utc(g.kickoff_utc).isoformat()} for g in upcoming],
            "note": "Experimental research. Qualification checks data and price; it does not validate the model's predictive accuracy."}


@app.get("/v1/operations/status")
def operations_status(session: Session = Depends(db_session)) -> dict[str, Any]:
    from spe.publishing.pipeline import health
    return health(session)


@app.get("/ready")
def readiness(session: Session = Depends(db_session)):
    from fastapi.responses import JSONResponse
    from spe.publishing.pipeline import health
    try:
        payload = health(session)
        return JSONResponse(payload, status_code=200 if payload["ok"] else 503)
    except Exception:
        return JSONResponse({"ok": False, "alerts": ["database_unavailable"]}, status_code=503)


@app.get("/v1/anytime-td/research")
def anytime_td_research(
    league: League | None = Query(default="all"),
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    """Research Anytime TD Finder payload with dual probs and reliability warnings.

    FBS primary estimate is locked C_recent (experimental research). Rebuilds the
    on-disk finder when missing, stale relative to the C_recent lock, or refresh=1.
    NFL / ATS / official forecasts unchanged. Validated Play stays off.
    """
    import json

    from spe.db.session import session_factory
    from spe.research.atd_guardrails import build_finder_payload, finder_payload_path
    from spe.research.fbs_game_level_scope import SCOPE_VERSION
    from spe.research.m5_fbs_lock_handoff import LOCKED_VERSION

    path = finder_payload_path()
    payload: dict[str, Any] | None = None
    if path.exists() and not refresh:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = None
    # A public read never downloads data or rebuilds a model. Scheduled workers own that work.
    current = bool(payload and payload.get("fbs_primary_model") == "m5_c_recent"
        and (payload.get("fbs_serving") or {}).get("serving", {}).get("locked_version") == LOCKED_VERSION
        and payload.get("fbs_scope_version") == SCOPE_VERSION)
    if payload is None:
        payload = {"status": "unavailable", "games": [], "n_games": 0}
    payload["payload_source"] = "file" if path.exists() else "unavailable"
    payload["model_current"] = current
    payload["refresh_status"] = "ready" if current else "stale"
    if not current:
        payload["note"] = "Saved research is out of date. It is not a current betting recommendation."
    if league and league != "all":
        games = [g for g in (payload.get("games") or []) if g.get("league_id") == league]
        payload = {**payload, "games": games, "n_games": len(games), "league_filter": league}
    # Never claim database verification for a file-only response.
    payload["pregame_only"] = False

    payload["disclaimer"] = payload.get("disclaimer") or disclaimer()
    payload["play_enabled"] = False
    payload["promoted"] = False
    payload["validated_play"] = False
    payload["fbs_primary_model"] = "m5_c_recent"
    payload["fbs_primary_label"] = "player_td_v1 + C_recent blend — experimental research"
    return payload


@app.get("/v1/players/{player_id}/forecast")
def player_forecast(
    player_id: str,
    game_id: str,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    player = session.get(Player, player_id)
    if not player:
        raise HTTPException(404, "player not found")
    outcomes = (
        session.query(Outcome)
        .filter(Outcome.player_id == player_id, Outcome.game_id == game_id)
        .all()
    )
    features = (
        session.query(FeatureRow)
        .filter(FeatureRow.player_id == player_id, FeatureRow.game_id == game_id)
        .order_by(FeatureRow.as_of.desc())
        .first()
    )
    injury = (
        session.query(InjuryEvent)
        .filter(InjuryEvent.player_id == player_id)
        .order_by(InjuryEvent.reported_at.desc())
        .first()
    )
    forecasts = []
    for o in outcomes:
        fc = latest_forecast(session, o.outcome_id)
        tick = latest_tick(session, o.outcome_id)
        if fc:
            payload = forecast_payload(session, fc, tick)
            payload["markets"] = [o.market_id]
            payload["side"] = o.side
            payload["line"] = o.line
            forecasts.append(payload)
    return {
        "player_id": player_id,
        "name": player.name,
        "game_id": game_id,
        "distributions": (features.feature_blob if features else {}),
        "usage": (features.feature_blob.get("usage") if features else {}),
        "injury": {
            "status": injury.designation if injury else "report_missing",
            "confidence": injury.confidence if injury else 0.0,
            "coverage_complete": injury.coverage_complete if injury else False,
            "note": "Missing report is not healthy.",
        },
        "forecasts": forecasts,
        "disclaimer": disclaimer(),
    }


@app.post("/v1/simulations")
def create_simulation(body: SimulationCreate, request: Request, session: Session = Depends(db_session)) -> dict[str, Any]:
    from app.access import user_from_request
    from spe.accounts.limits import consume
    viewer = user_from_request(request, session)
    if viewer is None:
        raise HTTPException(401, 'Sign in to run a scenario.')
    if not consume(session.get_bind(), [(f'simulation:user:{viewer.user_id}', 10)], window_seconds=60):
        raise HTTPException(429, 'Please wait a minute before running another scenario.', headers={'Retry-After':'60'})
    game = session.get(Game, body.game_id)
    if not game:
        raise HTTPException(404, "game not found")
    version = (
        session.query(ModelVersion)
        .filter(ModelVersion.league_id == game.league_id)
        .first()
    )
    if not version:
        raise HTTPException(409, "Model information for this league is not available yet.")
    from app.scenario import run_scenario
    result, player_names, assumptions = run_scenario(session, game, body)
    run = SimulationRun(
        game_id=game.game_id,
        as_of=datetime.fromisoformat(assumptions["captured_at"]),
        seed=body.seed,
        draw_count=result.draw_count,
        assumptions={"rules": game.league_id, **assumptions},
        scenario="research" if result.research_only else "official",
        overrides=result.overrides,
        model_version_id=version.model_version_id,
        summary=_simulation_summary(result, player_names),
        convergence=result.convergence,
        research_only=result.research_only,
    )
    session.add(run)
    session.flush()
    return {
        "run_id": run.run_id,
        "status": "complete",
        "research_only": run.research_only,
        "note": "Based on the saved TD model and team scoring expectations. Research only; these simulations do not replace the saved picks or prove their accuracy.",
        "disclaimer": disclaimer(),
    }


@app.get("/v1/simulations/{run_id}")
def get_simulation(run_id: str, session: Session = Depends(db_session)) -> dict[str, Any]:
    run = session.get(SimulationRun, run_id)
    if not run:
        raise HTTPException(404, "run not found")
    game = session.get(Game, run.game_id)
    home = session.get(Team, game.home_team_id) if game else None
    away = session.get(Team, game.away_team_id) if game else None
    summary = _enrich_simulation_summary(session, run.summary or {})
    return {
        "run_id": run.run_id,
        "game_id": run.game_id,
        "matchup": {
            "away": away.abbreviation if away else "AWAY",
            "home": home.abbreviation if home else "HOME",
            "away_name": away.name if away else "Away",
            "home_name": home.name if home else "Home",
        },
        "as_of": run.as_of,
        "seed": run.seed,
        "draw_count": run.draw_count,
        "scenario": run.scenario,
        "overrides": run.overrides,
        "research_only": run.research_only,
        "model_version": run.model_version_id,
        "summary": summary,
        "convergence": run.convergence,
        "provenance": run.assumptions,
        "disclaimer": disclaimer(),
    }


def _simulation_summary(result: Any, player_names: dict[str, str]) -> dict[str, Any]:
    return {
        "player_td_prob": result.player_td_prob,
        "anytime_td": _anytime_td_rows(result.player_td_prob, player_names),
        "joint_td_pairs": len(result.joint_td),
        "score_quantiles": result.score_quantiles,
    }


def _anytime_td_rows(probs: dict[str, float], names: dict[str, str]) -> list[dict[str, Any]]:
    ranked = sorted(
        (
            {
                "player_id": pid,
                "player_name": names.get(pid, pid),
                "probability": float(prob),
            }
            for pid, prob in probs.items()
            if float(prob) > 0
        ),
        key=lambda row: row["probability"],
        reverse=True,
    )
    return ranked[:12]


def _enrich_simulation_summary(session: Session, summary: dict[str, Any]) -> dict[str, Any]:
    """Attach player names for older runs that only stored raw probability maps."""
    out = dict(summary)
    anytime = out.get("anytime_td")
    if isinstance(anytime, list) and anytime:
        # Keep only the readable shortlist for the desk.
        out["anytime_td"] = [
            row
            for row in anytime
            if isinstance(row, dict) and float(row.get("probability") or 0) > 0
        ][:12]
        return out
    probs = out.get("player_td_prob") or {}
    if not isinstance(probs, dict):
        return out
    names: dict[str, str] = {}
    for pid in probs:
        player = session.get(Player, pid)
        if player:
            names[pid] = player.name
    out["anytime_td"] = _anytime_td_rows({str(k): float(v) for k, v in probs.items()}, names)
    return out


_PARLAY_CARD_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_PARLAY_CARD_TTL_S = 600.0
_PARLAY_CARD_NOTE = (
    "Anytime touchdown tickets use each player's chance. "
    "Spread tickets use the model's cover chance for that side. They are research leans, not plays. "
    "A same-game ticket can mix that side with a scorer and a prop."
)
_POSTED_PARLAY_NOTE = (
    "Built from the last number posted for this slate, including games that have kicked off. "
    "Anytime touchdown tickets use each player's chance. "
    "Spread tickets use the model's cover chance for that side. They are research leans, not plays. "
    "A same-game ticket can mix that side with a scorer and a prop."
)


@app.get("/v1/parlays/card")
def parlay_card(
    league: League = Query(default="all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    """Tickets already built for the slate. The page only reads this."""
    from app.parlay_joint import anytime_td_joint
    from spe.parlay.card import best_same_game_pair, build_parlay_card

    selected = date or slate_today()
    league_id = league or "all"
    key = (league_id, selected)
    now = time.monotonic()

    payload: dict[str, Any] = {
        "date": selected,
        "league": league_id,
        "built_at": datetime.now(UTC).isoformat(),
        "games_on_slate": 0,
        "eligible_legs": 0,
        "games_with_legs": 0,
        "tickets": [],
        "note": _PARLAY_CARD_NOTE,
        "disclaimer": disclaimer(),
    }
    try:
        games = games_for_slate(session, selected, league_id, keep_finished=True)
        payload["games_on_slate"] = len(games)
        if games:
            from spe.props.board_cache import load_slate_props

            rows = load_slate_props(session, league_id, selected)
            from spe.publishing.policy import assess

            eligible = [r for r in rows if assess(r)["eligible"]]
            spreads = _spreads_for_slate(session, league_id, selected)
            source = eligible if eligible and not _slate_has_started(games) else rows
            posted = source is rows
            pair = best_same_game_pair(source if not posted else eligible)
            joints: dict[tuple[str, str, str], float] = {}
            if pair is not None:
                game_id, player_a, player_b = pair
                game = session.get(Game, game_id)
                joint = anytime_td_joint(session, game, player_a, player_b) if game is not None else None
                if joint is not None:
                    lo, hi = sorted((player_a, player_b))
                    joints[(game_id, lo, hi)] = float(joint)
            card = build_parlay_card(source, joints, spreads, posted=posted)
            payload["eligible_legs"] = card["eligible_legs"]
            payload["games_with_legs"] = card["games_with_legs"]
            payload["tickets"] = card["tickets"]
            grade_parlay_tickets(session, payload["tickets"])
            if posted:
                payload["note"] = _POSTED_PARLAY_NOTE
    except Exception:
        payload["degraded"] = True
    _PARLAY_CARD_CACHE[key] = (now, payload)
    return payload


def _slate_has_started(games: list[Any]) -> bool:
    """A slate that has kicked off keeps the tickets from the last posted numbers."""
    now = datetime.now(UTC)
    for game in games:
        status = str(getattr(game, "status", "") or "").lower()
        if status in {"in_progress", "final", "complete", "closed"}:
            return True
        kick = getattr(game, "kickoff_utc", None)
        if isinstance(kick, datetime):
            kickoff = kick if kick.tzinfo else kick.replace(tzinfo=UTC)
            if kickoff <= now:
                return True
    return False


def _spreads_for_slate(session: Session, league_id: str, selected: str) -> list[dict[str, Any]]:
    """Today's spread rows. A board miss leaves the touchdown tickets up."""
    try:
        from spe.models.ats.board_cache import load_board
        from spe.models.ats.predict import attach_spread_pick

        rows = list(load_board(session).get("rows") or [])
    except Exception:
        return []
    from spe.identity.games import collapse_board_rows

    rows = collapse_board_rows(rows)
    out: list[dict[str, Any]] = []
    for row in rows:
        if league_id not in {"all", ""} and row.get("league_id") != league_id:
            continue
        kick = row.get("kickoff_utc")
        if not kick:
            continue
        try:
            kickoff = datetime.fromisoformat(str(kick).replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff_day(kickoff) != selected:
            continue
        out.append(attach_spread_pick(dict(row)))
    return out


@app.post("/v1/parlays/evaluate")
def evaluate_parlay(body: ParlayEvaluate, session: Session = Depends(db_session)) -> dict[str, Any]:
    if len(body.legs) < 2:
        raise HTTPException(400, "parlay requires at least two legs")
    game = session.get(Game, body.game_id)
    if not game:
        raise HTTPException(404, "game not found")
    roster = eligible_roster_index(session, game)
    for leg in body.legs:
        if leg.player_id not in roster:
            raise HTTPException(400, f"player {leg.player_id} is not on the kickoff roster")
    naive = 1.0
    legs_out = []
    for leg in body.legs:
        outcome = (
            session.query(Outcome)
            .filter(
                Outcome.game_id == body.game_id,
                Outcome.player_id == leg.player_id,
                Outcome.market_id == leg.market_id,
            )
            .first()
        )
        fc = latest_forecast(session, outcome.outcome_id) if outcome else None
        p = fc.p if fc else None
        if p is None:
            raise HTTPException(400, f"missing forecast for {leg.player_id} {leg.market_id}")
        naive *= p
        legs_out.append({"player_id": leg.player_id, "market_id": leg.market_id, "p": p})
    joint = None
    method = "joint_unavailable"
    warning = (
        "Correlated joint probability is unavailable. "
        "Independent product is shown for reference only and must not be treated as a priced joint."
    )
    if all(l.market_id == "anytime_td" for l in body.legs) and len(body.legs) == 2:
        from app.parlay_joint import anytime_td_joint

        a, b = body.legs[0].player_id, body.legs[1].player_id
        joint = anytime_td_joint(session, game, a, b)
        if joint is not None:
            method = "same_draw_joint"
            warning = ""
    # Never silently substitute independent product as the joint probability.
    joint_available = joint is not None
    p_use = joint if joint_available else None
    book_dec = body.book_decimal
    if book_dec is None and body.book_american is not None:
        book_dec = american_to_decimal(body.book_american)
    ev = None
    if book_dec is not None and p_use is not None:
        ev = p_use * (book_dec - 1) - (1 - p_use)
    return {
        "game_id": body.game_id,
        "legs": legs_out,
        "joint_probability": p_use,
        "naive_independent": naive,
        "joint_available": joint_available,
        "method": method,
        "warning": warning,
        "book_quote_decimal": book_dec,
        "ev": ev,
        "risk": {
            "dependence": "teammate and game-script correlation is priced only when method=same_draw_joint",
            "payout_size_is_not_edge": True,
            "independent_is_not_joint": True,
        },
        "disclaimer": disclaimer(),
    }


@app.get("/v1/model-health")
def model_health(request: Request, session: Session = Depends(db_session)) -> dict[str, Any]:
    _lab_open(request, session)
    from spe.models.train import is_reportable_health

    rows = [
        row
        for row in session.query(ModelHealthSnapshot).order_by(ModelHealthSnapshot.as_of.desc()).all()
        if is_reportable_health(row.notes)
    ]
    latest: dict[tuple[str, str], ModelHealthSnapshot] = {}
    for row in reversed(rows):
        latest[(row.league_id, row.market_id)] = row
    rows = list(latest.values())
    adapters = {pid: get_adapter(pid).health() for pid in list_adapters()}
    licenses = {
        k: {
            "license_name": v.license_name,
            "commercial_redisplay": v.commercial_redisplay,
            "attribution_required": v.attribution_required,
            "notes": v.notes,
        }
        for k, v in LICENSES.items()
    }
    return {
        "leagues": ["nfl", "fbs"],
        "snapshots": [
            {
                "league_id": r.league_id,
                "market_id": r.market_id,
                "as_of": r.as_of,
                "brier": r.brier,
                "log_loss": r.log_loss,
                "ece": r.ece,
                "skill_vs_novig": r.skill_vs_novig,
                "n": r.n,
                "coverage": r.coverage,
                "freshness_minutes": r.freshness_minutes,
                "clv": r.clv,
                "notes": r.notes,
            }
            for r in rows
        ],
        "adapters": adapters,
        "licenses": licenses,
        "gate": "NFL results cannot conceal weak FBS results. Both must pass independently.",
        "intelligence": _intelligence_usage(session),
        "disclaimer": disclaimer(),
    }


@app.get("/v1/recommendations/history")
def rec_history(session: Session = Depends(db_session)) -> dict[str, Any]:
    recs = session.query(Recommendation).order_by(Recommendation.created_at.desc()).all()
    out = []
    for r in recs:
        fc = session.get(Forecast, r.forecast_id)
        outcome = session.get(Outcome, fc.outcome_id) if fc else None
        player = session.get(Player, outcome.player_id) if outcome and outcome.player_id else None
        game = session.get(Game, outcome.game_id) if outcome else None
        settle = (
            session.query(Settlement).filter(Settlement.outcome_id == outcome.outcome_id).one_or_none()
            if outcome
            else None
        )
        out.append(
            {
                "recommendation_id": r.recommendation_id,
                "created_at": r.created_at,
                "status": (
                    "demo_play" if r.data_tier == "demo" and r.status == "play" else r.status
                ),
                "ev": r.ev,
                "ev_after_haircut": r.ev_after_haircut,
                "reason_codes": r.reason_codes,
                "player": player.name if player else None,
                "market": outcome.market_id if outcome else None,
                "league_id": game.league_id if game else None,
                "game_id": game.game_id if game else None,
                "settlement": settle.result if settle else "open",
                "p": fc.p if fc else None,
                "immutable": r.immutable,
                "data_tier": r.data_tier,
                "status_display": (
                    "demo_play" if r.data_tier == "demo" and r.status == "play" else r.status
                ),
            }
        )
    return {"rows": out, "reviews": _research_reviews(session), "disclaimer": disclaimer()}


@app.get("/v1/shadow/track-record")
def shadow_track_record_endpoint(session: Session = Depends(db_session)) -> dict[str, Any]:
    from spe.shadow.report import shadow_track_record

    payload = shadow_track_record(session)
    payload["disclaimer"] = disclaimer()
    return payload


_DESK_STATUS_CACHE: tuple[float, dict[str, Any]] | None = None
_DESK_STATUS_TTL_S = 60.0


@app.get("/v1/atd/desk-status")
def atd_desk_status(session: Session = Depends(db_session)) -> dict[str, Any]:
    """Compact Anytime TD desk health for the product UI. Play stays off."""
    import json
    from pathlib import Path

    global _DESK_STATUS_CACHE
    now = time.monotonic()
    if _DESK_STATUS_CACHE is not None:
        cached_at, cached_payload = _DESK_STATUS_CACHE
        if now - cached_at < _DESK_STATUS_TTL_S:
            return cached_payload

    from spe.shadow.atd_desk_takes import DESK_TAKE_KIND, is_desk_take
    from spe.shadow.fbs_atd_production_readiness import evaluate_production_readiness
    from spe.db.models import ShadowPrediction, ShadowSettlement

    ready = evaluate_production_readiness(session)
    # Avoid loading the full anytime_td shadow table into RAM (free-tier OOM).
    # Prefer JSON key filters when the dialect supports them; otherwise stream.
    open_takes = 0
    try:
        from sqlalchemy import or_, text

        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            open_takes = int(
                session.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM shadow_predictions p
                        WHERE p.market_id = 'anytime_td'
                          AND (
                            p.components->>'desk_take' IN (:k1, :k2)
                            OR p.components->>'desk_take_kind' IN (:k1, :k2)
                          )
                          AND NOT EXISTS (
                            SELECT 1 FROM shadow_settlements s WHERE s.shadow_id = p.shadow_id
                          )
                        """
                    ),
                    {"k1": DESK_TAKE_KIND, "k2": "at_this_price"},
                ).scalar()
                or 0
            )
        else:
            # SQLite: only rows that look like desk takes, then verify + unsettled.
            candidates = (
                session.query(ShadowPrediction)
                .filter(ShadowPrediction.market_id == "anytime_td")
                .filter(
                    or_(
                        ShadowPrediction.components.contains({"desk_take": DESK_TAKE_KIND}),
                        ShadowPrediction.components.contains({"desk_take": "at_this_price"}),
                        ShadowPrediction.components.contains({"desk_take_kind": DESK_TAKE_KIND}),
                        ShadowPrediction.components.contains({"desk_take_kind": "at_this_price"}),
                    )
                )
                .all()
            )
            settled_ids = {
                sid
                for (sid,) in session.query(ShadowSettlement.shadow_id)
                .filter(ShadowSettlement.shadow_id.in_([p.shadow_id for p in candidates] or ["__none__"]))
                .all()
            }
            open_takes = sum(1 for p in candidates if is_desk_take(p) and p.shadow_id not in settled_ids)
    except Exception:
        open_takes = 0

    odds = None
    ops_path = Path("data") / "atd_sim_dev" / "live_weekend" / "do_now_ops_report.json"
    if ops_path.exists():
        try:
            ops = json.loads(ops_path.read_text(encoding="utf-8"))
            odds = (ops.get("steps") or {}).get("odds")
        except (OSError, json.JSONDecodeError):
            odds = None

    payload = {
        "mode": "official" if ready.get("play_enabled") else "research",
        "play_enabled": bool(ready.get("play_enabled")),
        "validated_play": bool(ready.get("validated_play")),
        "production_ready": bool(ready.get("production_ready")),
        "blend_settled": ready.get("blend_settled"),
        "hard_failures": ready.get("hard_failures") or [],
        "remaining": ready.get("remaining") or [],
        "open_takes": open_takes,
        "odds": odds,
        "note": ready.get("note"),
        "disclaimer": disclaimer(),
    }
    _DESK_STATUS_CACHE = (now, payload)
    return payload


@app.get("/v1/best-bets")
def best_bets(
    league: League = Query("all"),
    date: IsoDay | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    """Spread sides and the saved desk props for one day."""
    from app.queries import attach_game_marks, attach_team_marks
    from spe.desk.best_bets import _price_card, build_best_bets
    from spe.props.game_picks import saved_desk_props

    selected = date or slate_today()
    payload = build_best_bets(league=league, date=selected, with_prices=False)
    saved = saved_desk_props(session, league, selected)
    if not saved and league in {"", "all"}:
        nfl = saved_desk_props(session, "nfl", selected) or []
        fbs = saved_desk_props(session, "fbs", selected) or []
        saved = [*nfl, *fbs] or None
    payload["prices"] = [_price_card(row) for row in (saved or [])]
    from spe.desk.day_results import apply_recorded_results

    apply_recorded_results(session, payload["spreads"], payload["prices"])
    payload["spreads"] = attach_team_marks(session, payload["spreads"])
    # Prop cards only carry abbreviations. Attach the game's college or NFL marks
    # so BUF on an FBS slate is the Bulls, not the Bills.
    attach_game_marks(session, payload["prices"])
    payload["disclaimer"] = disclaimer()
    return payload


@app.get("/v1/ats")
def ats_finder(
    request: Request,
    date: calendar_date | None = None,
    league: League = Query("all"),
    sort: str = Query("kickoff"),
    side: str = Query("all"),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    """ATS Finder board. Research predictions only; Validated Play stays disabled.

    The saved board is served immediately. League and side filters run on that
    file so a page view does not rebuild the strength frame.
    """
    from spe.models.ats.board_cache import load_board

    payload = load_board(session, date=date.isoformat() if date else None)
    sort, side = board_query_for(sort, side, subscribed=_viewer_is_subscribed(request))
    rows = list(payload.get("rows") or [])
    if date is not None:
        rows = [r for r in rows if r.get("kickoff_utc") and kickoff_day(r["kickoff_utc"]) == date.isoformat()]
    from spe.identity.games import collapse_board_rows

    rows = collapse_board_rows(rows)
    rows = _with_recorded_results(session, rows)
    from app.queries import attach_team_marks

    rows = attach_team_marks(session, rows)
    if league not in {"all", ""}:
        rows = [r for r in rows if r.get("league_id") == league]
    # Favorites/dogs use sportsbook handicap h (negative = that side favored).
    # Do not use raw nflverse L (positive = home favored) for this filter.
    def _home_h(r: dict) -> float | None:
        h = r.get("home_handicap")
        if h is not None:
            return float(h)
        return None

    if side == "favorites":
        rows = [
            r
            for r in rows
            if _home_h(r) is not None
            and _spread_side_is(r, _home_h(r), favorite=True)
        ]
    elif side == "underdogs":
        rows = [
            r
            for r in rows
            if _home_h(r) is not None
            and _spread_side_is(r, _home_h(r), favorite=False)
        ]
    if sort == "cover_prob":
        rows.sort(key=lambda r: float(r.get("pick_probability") or r.get("p_cover") or 0), reverse=True)
    elif sort == "model_vs_market":
        rows.sort(key=lambda r: abs(float(r.get("model_vs_market") or 0)), reverse=True)
    elif sort == "ev":
        rows.sort(key=lambda r: float(r.get("expected_value") or -999), reverse=True)
    else:
        rows.sort(key=lambda r: str(r.get("kickoff_utc") or ""))
    payload["rows"] = rows
    payload["filters"] = {"league": league, "sort": sort, "side": side, "date": date.isoformat() if date else None}
    payload["disclaimer"] = disclaimer()
    return payload


def _with_recorded_results(session: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The saved board can be hours old. A finished score still has to grade both calls."""
    from spe.models.ats.predict import apply_recorded_result

    ids = [row.get("game_id") for row in rows if row.get("game_id")]
    games = {
        game.game_id: game
        for game in session.query(Game).filter(Game.game_id.in_(ids or ["__none__"])).all()
    }
    out = []
    for row in rows:
        game = games.get(row.get("game_id"))
        if game is None:
            out.append(apply_recorded_result(dict(row), status=None, home_score=None, away_score=None))
            continue
        out.append(
            apply_recorded_result(
                dict(row),
                status=game.status,
                home_score=game.home_score,
                away_score=game.away_score,
            )
        )
    return out


def _spread_side_is(row: dict[str, Any], home_handicap: float, *, favorite: bool) -> bool:
    """True when the spread pick is the favorite, or the dog when favorite is false."""
    side = row.get("ats_side") or row.get("favored_side")
    laying = (side == "home" and home_handicap < 0) or (side == "away" and home_handicap > 0)
    return laying if favorite else not laying


@app.get("/v1/ats/track-record")
def ats_track_record_endpoint(
    league: League | None = None,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    from spe.shadow.ats import ats_track_record

    payload = ats_track_record(session, league_id=league)
    payload["disclaimer"] = disclaimer()
    return payload


@app.get("/v1/ats/{game_id}/research")
def ats_game_research(
    game_id: str,
    request: Request,
    use_ai: bool = Query(False),
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    from spe.models.ats.board_cache import load_board
    from spe.models.ats.research import explain_ats_matchup

    if use_ai:
        from app.access import user_from_request
        from app.auth_routes import _reserve
        user = user_from_request(request, session)
        if user is None or not user.is_admin:
            raise HTTPException(403, "Administrator access required for AI generation.")
        _reserve(request, session, "ats_ai", user.email)
    board = load_board(session)
    prediction = next((r for r in board.get("rows") or [] if r["game_id"] == game_id), None)
    if prediction is None:
        raise HTTPException(status_code=404, detail="No ATS research row for this game")
    payload = explain_ats_matchup(session, prediction, use_ai=use_ai)
    payload["prediction"] = prediction
    payload["disclaimer"] = disclaimer()
    return payload


from app.telemetry import install as install_telemetry
install_telemetry(app)


@app.get("/v1/ops/metrics")
def operational_metrics(request: Request, session: Session = Depends(db_session)):
    from app.access import user_from_request
    from app.telemetry import snapshot
    user = user_from_request(request, session)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Administrator access required.")
    return snapshot()
