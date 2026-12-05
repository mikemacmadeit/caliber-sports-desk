"""Game picks retain their pregame identity, quote and probability through grading."""
from datetime import UTC, datetime, timedelta
import math

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from spe.db.base import as_utc, new_id
from spe.db.models import BoardSnapshot, Game, OddsTick, Outcome, PublishedPick, AtsPrediction

SPREAD_SELECTION_CONTRACT = "displayed_spread_v1"


def valid_price(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and abs(value) >= 100


def grade_game_pick(game, side, line=None):
    if game is None or side not in {"home", "away"}:
        return "pending", None
    if game.status in {"canceled", "cancelled"}:
        return "void", None
    if game.status not in {"final", "post"} or game.home_score is None or game.away_score is None:
        return "pending", None
    margin = float(game.home_score - game.away_score) * (1 if side == "home" else -1)
    value = margin + (float(line) if line is not None else 0)
    return ("win" if value > 0 else "loss" if value < 0 else "push"), margin


def current_quotes(db, game_ids, now):
    """Observed pregame quotes only; a later download cannot become pregame evidence."""
    if not game_ids:
        return []
    return db.execute(select(Outcome, OddsTick).join(OddsTick, OddsTick.outcome_id == Outcome.outcome_id)
        .join(Game, Game.game_id == Outcome.game_id).where(
            Outcome.game_id.in_(game_ids), Outcome.market_id.in_(("point_spread", "moneyline")),
            OddsTick.is_live.is_(False), OddsTick.quality_status.notin_(("invalid", "quarantined")),
            OddsTick.captured_at <= now, OddsTick.observed_at <= now,
            OddsTick.captured_at < Game.kickoff_utc, OddsTick.observed_at < Game.kickoff_utc,
            OddsTick.observed_at >= now - timedelta(hours=6))
        .order_by(OddsTick.observed_at.desc(), OddsTick.captured_at.desc(), OddsTick.tick_id.desc())).all()


def attach_moneyline_quotes(db, rows, *, now):
    quotes = current_quotes(db, {r["game_id"] for r in rows}, now)
    found = {}
    for outcome, tick in quotes:
        if outcome.market_id == "moneyline" and valid_price(tick.price_american):
            found.setdefault((outcome.game_id, outcome.side), tick)
    for row in rows:
        for side in ("home", "away"):
            tick = found.get((row["game_id"], side))
            if tick is not None:
                row[f"{side}_moneyline"] = tick.price_american
                row[f"{side}_moneyline_bookmaker"] = tick.bookmaker_id
                row[f"{side}_moneyline_tick_id"] = tick.tick_id
                row[f"{side}_moneyline_observed_at"] = as_utc(tick.observed_at).isoformat()


def publish_moneylines(db, payload, *, now):
    """Freeze the displayed winner; an absent quote is explicitly an unpriced call."""
    written = 0
    for row in payload.get("rows", []):
        game = db.get(Game, row.get("game_id"))
        kick = as_utc(game.kickoff_utc) if game else None
        stamp = as_utc(payload.get("as_of") or payload.get("board_cached_at"))
        side = row.get("favored_side")
        if (not game or game.data_tier == "demo" or not kick or kick <= now or not stamp
            or stamp > now or stamp >= kick or now-stamp > timedelta(hours=2)
            or game.status not in {"scheduled", "pre", "preview", "pregame", "upcoming"}
            or side not in {"home", "away"} or row.get("pick_market") == "withheld"):
            continue
        if db.query(PublishedPick.pick_id).filter_by(game_id=game.game_id, market_id="moneyline").first():
            continue
        tick = db.get(OddsTick, row.get(f"{side}_moneyline_tick_id")) if row.get(f"{side}_moneyline_tick_id") else None
        outcome = db.get(Outcome, tick.outcome_id) if tick else None
        price = row.get(f"{side}_moneyline")
        verified = bool(tick and outcome and outcome.game_id == game.game_id and outcome.market_id == "moneyline"
            and outcome.side == side and tick.price_american == price and valid_price(price) and not tick.is_live
            and tick.quality_status not in {"invalid", "quarantined"}
            and as_utc(tick.captured_at) <= stamp and as_utc(tick.observed_at) <= stamp
            and as_utc(tick.observed_at) >= stamp-timedelta(hours=6))
        team_id = game.home_team_id if side == "home" else game.away_team_id
        team_name = row.get(f"{side}_team") or team_id
        snapshot = {"game_id": game.game_id, "league_id": game.league_id, "market_id": "moneyline",
            "side": side, "team_id": team_id, "player_name": team_name, "sentence": f"{team_name} to win",
            "book_price": price if verified else None, "bookmaker": tick.bookmaker_id if verified else None,
            "odds_tick_id": tick.tick_id if verified else None, "p": row.get("pick_probability"),
            "kickoff_utc": kick.isoformat(), "selection_contract": "displayed_moneyline_v1",
            "quote_observed_at": as_utc(tick.observed_at).isoformat() if verified else None,
            "forecast": {"model_version": row.get("model_version_id")}}
        try:
            with db.begin_nested():
                db.add(PublishedPick(pick_id=new_id(), game_id=game.game_id, league_id=game.league_id,
                    market_id="moneyline", published_at=stamp, kickoff_utc=kick, snapshot=snapshot))
                db.flush()
            written += 1
        except IntegrityError:
            if not db.query(PublishedPick.pick_id).filter_by(game_id=game.game_id, market_id="moneyline").first():
                raise
    return written


def saved_game_records(db, dates, league=None):
    """Read verifiable pregame archives, never infer a past choice from a current model."""
    keys = {f"ats-day:{day}": day for day in dates}
    fields = ("game_id", "saved_at", "kickoff_utc", "ats_side", "ats_line", "favored_side", "pick_market",
              "home_team", "away_team", "home_spread_price", "away_spread_price", "home_moneyline",
              "away_moneyline", "home_moneyline_bookmaker", "away_moneyline_bookmaker", "sportsbook")
    candidates = []
    for saved in db.scalars(select(BoardSnapshot).where(BoardSnapshot.key.in_(keys))).yield_per(5):
        candidates.extend((keys[saved.key], {k:r.get(k) for k in fields})
            for r in (saved.payload or {}).get("rows", [])
            if isinstance(r, dict) and r.get("record_status") == "saved_pregame")
    if not candidates:
        return {day:[] for day in dates}
    games = {g.game_id:g for g in db.scalars(select(Game).where(Game.game_id.in_(
        {r.get("game_id") for _,r in candidates} or {"__none__"})))}
    result = {day:[] for day in dates}
    for day, row in candidates:
        game = games.get(row.get("game_id"))
        stamp, kick = as_utc(row.get("saved_at")), as_utc(row.get("kickoff_utc"))
        if not game or not stamp or not kick or stamp >= kick or stamp >= as_utc(game.kickoff_utc):
            continue
        if league not in {None, "all", game.league_id}:
            continue
        for market, side, line in (("point_spread", row.get("ats_side"), row.get("ats_line")),
                                   ("moneyline", row.get("favored_side"), None)):
            if side not in {"home", "away"} or row.get("pick_market") == "withheld":
                continue
            if market == "point_spread" and (not isinstance(line, (int,float)) or not math.isfinite(line)):
                continue
            name = row.get(f"{side}_team") or (game.home_team_id if side == "home" else game.away_team_id)
            sentence = f"{name} {line:+g}" if market == "point_spread" else f"{name} to win"
            price = row.get(f"{side}_spread_price" if market == "point_spread" else f"{side}_moneyline")
            grade, actual = grade_game_pick(game, side, line)
            result[day].append({"pick_id":f"{game.game_id}:saved:{market}", "game_id":game.game_id,
                "league_id":game.league_id, "market_id":market, "side":side, "line":line,
                "sentence":sentence, "book_price":price if valid_price(price) else None,
                "bookmaker":row.get(f"{side}_moneyline_bookmaker") if market == "moneyline" else row.get("sportsbook"),
                "result":grade, "actual":actual, "kickoff_utc":kick.isoformat(), "published_at":stamp.isoformat()})
    return result


def retain_published_choices(db, payload):
    """The board and the first published call must show the same side and original price."""
    ids = {r["game_id"] for r in payload.get("rows", [])}
    spreads = {p.game_id:p for p in db.query(AtsPrediction).filter(AtsPrediction.game_id.in_(ids),
        AtsPrediction.components["selection_contract"].as_string() == SPREAD_SELECTION_CONTRACT)}
    winners = {p.game_id:p for p in db.query(PublishedPick).filter(PublishedPick.game_id.in_(ids),
        PublishedPick.market_id == "moneyline")}
    for row in payload.get("rows", []):
        spread = spreads.get(row["game_id"])
        if spread:
            display = (spread.components or {}).get("display_selection") or {}
            row.update(display)
            row["ats_published_at"] = as_utc(spread.predicted_at).isoformat()
            # Current calculations must not supply the support or explanation
            # for a frozen side. Derive view metadata from the original record;
            # never modify its stored snapshot, selection or settled result.
            row["model_vs_market"] = spread.model_vs_market
            row["predicted_margin"] = spread.predicted_margin
            row["ats_close_swapped"] = bool(display.get("ats_close_swapped"))
            if spread.model_vs_market is not None and math.isfinite(spread.model_vs_market):
                row["ats_cover_margin"] = spread.model_vs_market if spread.side == "home" else -spread.model_vs_market
            elif display.get("ats_support_contract") != "selected_side_v1":
                row["ats_cover_margin"] = None
            row["ats_support_contract"] = "selected_side_v1"
        winner = winners.get(row["game_id"])
        if winner:
            snap = winner.snapshot
            side = snap.get("side")
            row.update(favored_side=side, pick_label=snap.get("sentence"), pick_team=snap.get("player_name"),
                pick_probability=snap.get("p"), pick_market="straight_up")
            if side in {"home", "away"}:
                row[f"{side}_moneyline"] = snap.get("book_price")
                row[f"{side}_moneyline_bookmaker"] = snap.get("bookmaker")
        if spread or winner:
            from spe.models.ats.predict import apply_recorded_result
            apply_recorded_result(row, status=None, home_score=None, away_score=None)
    return payload
