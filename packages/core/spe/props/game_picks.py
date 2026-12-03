"""One prop call per game, from lines that already have a fresh price.

A chance several times the book's number stays off. A soft line in the 80s or 90s
stays off. Only verified prices with sufficient conservative value qualify.
An empty card is a valid outcome.
"""

from __future__ import annotations

import math
from typing import Any
from datetime import datetime
from spe.publishing.policy import assess

from spe.market.odds import american_to_implied
from spe.shadow.atd_desk_takes import desk_pick_score

MARKETS = ("anytime_td", "rushing_yards", "receiving_yards", "receptions")
# The props desk grades counting lines. Touchdowns stay on the anytime page.
DESK_MARKETS = ("receptions", "receiving_yards", "rushing_yards")
MARKET_LABEL = {
    "anytime_td": "anytime touchdown",
    "rushing_yards": "rushing yards",
    "receiving_yards": "receiving yards",
    "receptions": "receptions",
}
MAX_PRICE_GAP = 2.75
ANYTIME_MIN_P = 0.18
ANYTIME_MAX_P = 0.75
COUNT_MIN_P = 0.42
COUNT_MAX_P = 0.66
TARGET_P = 0.58
# A chance above this is a line sitting far from the player's average.
# Those sides have not held. Under the cap, extra certainty the price does
# not share does not outrank a line closer to the posted number.
DESK_MAX_P = 0.90
# A model chance only counts this far above the book's implied chance.
DESK_PRICE_PULL = 0.12
# A catch line this short flips on one reception, so it has to be clearly
# better than a yardage line before it becomes the game's pick.
DESK_SHORT_RECEPTION = 3.5
DESK_SHORT_PENALTY = 0.06


def attach_team_spreads(
    rows: list[dict[str, Any]],
    home_team_by_game: dict[str, str],
    home_spread_by_game: dict[str, float],
) -> None:
    """Stamp each row with its team's point spread. Negative means favored."""
    for row in rows:
        game_id = str(row.get("game_id") or "")
        home_line = home_spread_by_game.get(game_id)
        home_team = home_team_by_game.get(game_id)
        team_id = row.get("team_id")
        if home_line is None or not home_team or not team_id:
            continue
        row["team_spread"] = float(home_line) if team_id == home_team else -float(home_line)


DESK_CARD_PREFIX = "prop-desk-card-v3:"


def desk_card_key(date: str, league: str) -> str:
    return f"{DESK_CARD_PREFIX}{date}:{league or 'all'}"


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def saved_desk_props(session, league: str, date: str) -> list[dict[str, Any]] | None:
    """Picks already chosen for this day. Missing card means they have not been saved yet."""
    from spe.db.models import BoardSnapshot

    saved = session.get(BoardSnapshot, desk_card_key(date, league))
    rows = (saved.payload or {}).get("rows") if saved is not None else None
    if not rows:
        return None
    return [dict(row) for row in rows]


def store_desk_props(session, league: str, date: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    from datetime import UTC, datetime as clock
    from spe.db.models import BoardSnapshot

    key = desk_card_key(date, league)
    payload = {"rows": _jsonable(rows)}
    saved = session.get(BoardSnapshot, key)
    now = clock.now(UTC)
    if saved is None:
        session.add(BoardSnapshot(key=key, payload=payload, updated_at=now))
    else:
        saved.payload, saved.updated_at = payload, now


def load_desk_props(session, league: str, date: str) -> list[dict[str, Any]]:
    """The prop calls the desk gives out: the best counting prop in each game."""
    from sqlalchemy import select

    from spe.db.models import ClosingLine, Game
    from spe.models.prop_projection import apply_matchup, load_defense
    from spe.props.board_cache import load_slate_props

    rows = load_slate_props(session, league, date)
    game_ids = {row.get("game_id") for row in rows if row.get("game_id")}
    home_team = {
        game.game_id: game.home_team_id
        for game in session.scalars(select(Game).where(Game.game_id.in_(game_ids or {"__none__"})))
    }
    home_spread: dict[str, float] = {}
    for line in session.scalars(
        select(ClosingLine).where(ClosingLine.market_id == "point_spread", ClosingLine.game_id.in_(game_ids or {"__none__"}))
    ):
        if line.home_line is not None:
            home_spread.setdefault(line.game_id, float(line.home_line))
    attach_team_spreads(rows, home_team, home_spread)
    tables = {
        league_id: load_defense(session, league_id)
        for league_id in {str(row.get("league_id") or "") for row in rows if row.get("league_id")}
    }
    for row in rows:
        table = tables.get(str(row.get("league_id") or ""))
        if table is not None:
            apply_matchup(row, table)
    return select_desk_props(rows)


def select_desk_props(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One counting prop per game.

    The strongest chance under 90%. A touchdown row stays off.
    """
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not _desk_prop(row):
            continue
        game_id = str(row.get("game_id") or "")
        if not game_id:
            continue
        prior = best.get(game_id)
        if prior is None or _desk_rank(row) > _desk_rank(prior):
            best[game_id] = row
    chosen = [_same_player_yardage(rows, row) for row in best.values()]
    chosen.sort(key=lambda row: (str(row.get("kickoff_utc") or ""), str(row.get("player_name") or "")))
    return chosen


def build_game_prop_picks(rows: list[dict[str, Any]], game_ids: set[str] | None = None, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Return the published prop calls. One game gets one pick, the best qualifying prop.

    ``game_ids`` limits the slate to games still open.
    """
    allowed = None if game_ids is None else {str(gid) for gid in game_ids}
    pools: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if not _publishable(row) or not assess(row, now)["eligible"]:
            continue
        game_id = str(row.get("game_id") or "")
        if allowed is not None and game_id not in allowed:
            continue
        key = (game_id, str(row.get("market_id")), str(row.get("player_id")))
        pools.setdefault(key, []).append(row)

    by_market: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for (game_id, market_id, _player_id), group in pools.items():
        chosen = min(group, key=_line_rank)
        by_market.setdefault((game_id, market_id), []).append(chosen)

    best_for_game: dict[str, tuple[tuple[float, str], dict[str, Any]]] = {}
    for (game_id, _market_id), group in by_market.items():
        winner = max(group, key=lambda row: (desk_pick_score(row)["total"], str(row.get("player_name") or "")))
        rank = (desk_pick_score(winner)["total"], str(winner.get("player_name") or ""))
        prior = best_for_game.get(game_id)
        if prior is None or rank > prior[0]:
            best_for_game[game_id] = (rank, winner)

    picks: list[dict[str, Any]] = []
    for _game_id, (_rank, winner) in best_for_game.items():
        pick = _public_pick(winner, price_ahead=False, stale=False)
        pick.update(outcome_id=winner.get("outcome_id"), player_id=winner.get("player_id"),
                    bookmaker=winner.get("bookmaker"), qualification=assess(winner, now),
                    forecast=winner.get("forecast"), price_freshness=winner.get("price_freshness"),
                    data_tier=winner.get("data_tier"))
        picks.append(pick)

    picks.sort(key=lambda pick: (str(pick.get("kickoff_utc") or ""), str(pick.get("game_id")), MARKETS.index(pick["market_id"])))
    return picks


def _short_reception(row: dict[str, Any]) -> bool:
    line = row.get("line")
    return str(row.get("market_id") or "") == "receptions" and line is not None and float(line) <= DESK_SHORT_RECEPTION


def _same_player_yardage(rows: list[dict[str, Any]], chosen: dict[str, Any]) -> dict[str, Any]:
    """A catch line of 3.5 or shorter gives way to that player's yardage line."""
    if not _short_reception(chosen):
        return chosen
    player = str(chosen.get("player_id") or "")
    game = str(chosen.get("game_id") or "")
    yardage = [
        row
        for row in rows
        if _desk_prop(row)
        and str(row.get("game_id") or "") == game
        and str(row.get("player_id") or "") == player
        and str(row.get("market_id") or "") in {"receiving_yards", "rushing_yards"}
    ]
    if not yardage:
        return chosen
    return max(yardage, key=_desk_rank)


def _desk_rank(row: dict[str, Any]) -> tuple[int, float, float]:
    chance = _p(row)
    if chance > DESK_MAX_P:
        return (0, -chance, 0.0)
    return (1, _desk_support(row), chance)


def _desk_support(row: dict[str, Any]) -> float:
    """How much of the model chance the posted price also supports."""
    chance = _p(row)
    implied = american_to_implied(int(row["book_price"]))
    support = min(chance, implied + DESK_PRICE_PULL)
    line = row.get("line")
    short_reception = (
        str(row.get("market_id") or "") == "receptions"
        and line is not None
        and float(line) <= DESK_SHORT_RECEPTION
    )
    if short_reception:
        support -= DESK_SHORT_PENALTY
    return support


def _desk_prop(row: dict[str, Any]) -> bool:
    market = str(row.get("market_id") or "")
    if market not in DESK_MARKETS or not row.get("player_id") or row.get("model_lean") is not True:
        return False
    if row.get("book_price") is None or row.get("line") is None or _trivial_floor(row):
        return False
    forecast = row.get("forecast") or {}
    if str(forecast.get("availability_status") or "").lower() in {"out", "doubtful"}:
        return False
    chance = _p(row)
    if chance is None or chance <= 0.50:
        return False
    implied = american_to_implied(int(row["book_price"]))
    return implied > 0 and chance <= implied * MAX_PRICE_GAP


def _publishable(row: dict[str, Any]) -> bool:
    market = str(row.get("market_id") or "")
    if market not in MARKETS or not row.get("player_id"):
        return False
    if market == "anytime_td" and str(row.get("side") or "yes") not in {"yes", "over"}:
        return False
    if row.get("book_price") is None or _trivial_floor(row):
        return False
    forecast = row.get("forecast") or {}
    if str(forecast.get("availability_status") or "").lower() in {"out", "doubtful"}:
        return False
    p = _p(row)
    if p is None:
        return False
    if market == "anytime_td":
        if not ANYTIME_MIN_P <= p <= ANYTIME_MAX_P:
            return False
    elif not COUNT_MIN_P <= p <= COUNT_MAX_P:
        return False
    implied = american_to_implied(int(row["book_price"]))
    return implied > 0 and p <= implied * MAX_PRICE_GAP


def _public_pick(row: dict[str, Any], *, price_ahead: bool, stale: bool) -> dict[str, Any]:
    p = float(_p(row) or 0)
    loud = (not price_ahead) and (not stale) and p >= 0.55
    return {
        "game_id": row.get("game_id"),
        "league_id": row.get("league_id"),
        "away_abbr": row.get("away_abbr"),
        "home_abbr": row.get("home_abbr"),
        "kickoff_utc": _iso(row.get("kickoff_utc")),
        "market_id": row.get("market_id"),
        "player_name": row.get("player_name"),
        "team": row.get("team"),
        "side": row.get("side"),
        "line": row.get("line"),
        "p": p,
        "book_price": int(row["book_price"]),
        "loud": loud,
        "price_ahead": price_ahead,
        "stale": stale,
        "sentence": _sentence(row, price_ahead=price_ahead, stale=stale),
        "research_only": True,
    }


def _fresh(row: dict[str, Any]) -> bool:
    freshness = row.get("price_freshness") or (row.get("forecast") or {}).get("price_freshness") or {}
    return freshness.get("status") == "fresh" and bool(freshness.get("is_current_opportunity"))


def _sentence(row: dict[str, Any], *, price_ahead: bool, stale: bool) -> str:
    p = float(_p(row) or 0)
    times = _times(p)
    price = _american(int(row["book_price"]))
    market = str(row.get("market_id"))
    name = str(row.get("player_name") or "Player")
    if market == "anytime_td":
        text = f"{name} anytime touchdown, {times}, pays {price}."
    else:
        side = "under" if str(row.get("side") or "") == "under" else "over"
        line = _line(row.get("line"))
        label = MARKET_LABEL[market]
        text = f"{name} {side} {line} {label}, {times}, pays {price}."
    notes: list[str] = []
    if stale:
        notes.append("The last price is stale.")
    if price_ahead:
        notes.append("The price is ahead of this chance.")
    if not notes:
        return text
    return text[:-1] + ". " + " ".join(notes)


def _line_rank(row: dict[str, Any]) -> tuple[float, float]:
    p = _p(row) or 0.0
    return (abs(p - TARGET_P), -_haircut(row))


def _haircut(row: dict[str, Any]) -> float:
    forecast = row.get("forecast") or {}
    value = forecast.get("ev_after_haircut")
    if value is None:
        value = forecast.get("ev")
    if value is None:
        return -1.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return -1.0
    if math.isnan(number):
        return -1.0
    return number


def _p(row: dict[str, Any]) -> float | None:
    forecast = row.get("forecast") or {}
    value = forecast.get("p_estimate")
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return number


def _trivial_floor(row: dict[str, Any]) -> bool:
    """A line that flips on one catch or one yard is not a published call."""
    market = row.get("market_id")
    if market not in {"receptions", "rushing_yards", "receiving_yards"} or row.get("line") is None:
        return False
    number = float(row["line"])
    side = str(row.get("side") or "")
    if side == "over" and number < 1.5:
        return True
    return side == "under" and number <= 1.5


def _times(p: float) -> str:
    n = int(round(p * 100))
    n = max(0, min(100, n))
    if n <= 0:
        return "almost never in 100"
    if n >= 100:
        return "almost always"
    return f"about {n} times in 100"


def _american(price: int) -> str:
    return f"+{price}" if price > 0 else str(price)


def _line(value: Any) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
