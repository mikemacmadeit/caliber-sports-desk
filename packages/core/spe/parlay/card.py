"""Assemble a day's parlay card from props that already clear their price.

Soft lines, where the model is in the 80s or 90s because the number sits far
from the projection, stay off the card. Cross-game tickets multiply leg
chances. A same-game ticket can mix a side, a scorer, and a prop from one
game. Two anytime touchdowns in one game still need a shared-draw joint.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from spe.db.base import as_utc
from spe.market.odds import american_to_decimal, american_to_implied

CARD_MARKETS = ("anytime_td", "receptions", "receiving_yards", "rushing_yards")
SKILL_POSITIONS = {"RB", "WR", "TE"}
MIN_HAIRCUT = 0.0
# A leg above this is a soft number. It clears the price because the line is
# easy, and it makes a parlay read like a lock.
MAX_LEG_P = 0.66
STANDARD_MIN_P = 0.50
LONG_MIN_P = 0.30
LOTTERY_MIN_P = 0.18
LOTTERY_MAX_P = 0.42
LOTTERY_MIN_PRICE = 300
# A model chance more than this many times the price is too far from the number to print.
MAX_PRICE_GAP = 2.75
TD_MIN_P = 0.18
TD_MAX_P = 0.75
TD_LONG_MIN_PRICE = 150
TD_LONG_LEGS = 6
# A quote can sit past the bet-now window and still be the last number for a game that has not kicked off.
DISPLAY_PRICE_MINUTES = 180.0


def build_parlay_card(
    rows: list[dict[str, Any]],
    joints: dict[tuple[str, str, str], float] | None = None,
    spreads: list[dict[str, Any]] | None = None,
    *,
    now: datetime | None = None,
    posted: bool = False,
) -> dict[str, Any]:
    """Return the tickets for one slate.

    ``joints`` maps ``(game_id, player_lo, player_hi)`` to a same-draw
    anytime-touchdown joint. Pairs without an entry are left off the card.

    ``posted`` keeps the last number on a slate that has already kicked off.
    The chance still has to sit near that price. A ruled-out player stays off.
    """
    standard = _collapse(_priced(rows, _standard))
    long_pool = _collapse(_priced(rows, _longshot))
    lottery_pool = _priced(rows, _lottery)
    tickets: list[dict[str, Any]] = []
    used_players: set[str] = set()

    pair = _best_pair(standard)
    if pair is not None:
        tickets.append(
            _cross_ticket(
                pair,
                ticket_id="best-chance",
                kind="best_chance",
                title="Best chance",
                summary="Two games. The pair whose chances multiply the highest. Each leg is the best price in its game.",
            )
        )
        used_players.update(str(row["player_id"]) for row in pair)

    mix = _mix(standard, avoid_players=used_players)
    if mix is None:
        mix = _mix(standard, avoid_players=set())
    if mix is not None and not _same_legs_as(mix, tickets):
        tickets.append(
            _cross_ticket(
                mix,
                ticket_id="mix",
                kind="mix",
                title="Mix",
                summary="Three games. The chance they all hit is the product of the legs.",
            )
        )
        used_players.update(str(row["player_id"]) for row in mix)

    long_rows = _long_ticket(long_pool, standard, avoid_players=used_players)
    if long_rows is not None and not _same_legs_as(long_rows, tickets):
        tickets.append(
            _cross_ticket(
                long_rows,
                ticket_id="long-shot",
                kind="long_shot",
                title="Long shot",
                summary="Plus-money legs from different games. Stacking them is what makes the ticket long.",
            )
        )

    lottery_rows = _lottery_ticket(lottery_pool)
    if lottery_rows is not None:
        tickets.append(
            _cross_ticket(
                lottery_rows,
                ticket_id="lottery",
                kind="lottery",
                title="Lottery",
                summary="One anytime touchdown from each game, all at a long plus-money price.",
            )
        )

    same = _same_game_ticket(standard, joints or {})
    if same is not None:
        tickets.append(same)

    moment = now or datetime.now(UTC)
    tickets.extend(_game_tickets(rows, spreads or [], now=moment, posted=posted))
    tickets.extend(_anytime_tickets(rows, now=moment, posted=posted))
    tickets.extend(_spread_tickets(spreads or [], now=moment, posted=posted))

    on_tickets = [leg for ticket in tickets for leg in ticket["legs"]]
    priced_legs = len(standard) + len(long_pool) + len({str(row["player_id"]) for row in lottery_pool})
    return {
        "tickets": tickets,
        "eligible_legs": len({str(leg.get("outcome_id")) for leg in on_tickets}) if posted else priced_legs,
        "games_with_legs": len({str(leg.get("game_id")) for leg in on_tickets}) if posted else len({str(row["game_id"]) for row in standard}),
        "posted": posted,
    }


def best_same_game_pair(rows: list[dict[str, Any]]) -> tuple[str, str, str] | None:
    """The skill-position anytime pair in the believable chance band."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in _collapse(_priced(rows, _standard)):
        if row.get("market_id") != "anytime_td" or not _skill_position(row):
            continue
        grouped.setdefault(str(row["game_id"]), []).append(row)

    best: tuple[str, str, str] | None = None
    best_product = -1.0
    for game_id, group in grouped.items():
        seen: dict[str, dict[str, Any]] = {}
        for row in sorted(group, key=lambda item: -_p(item)):
            player_id = str(row.get("player_id") or "")
            if not player_id or player_id in seen:
                continue
            seen[player_id] = row
        top = list(seen.values())[:2]
        if len(top) < 2:
            continue
        product = _p(top[0]) * _p(top[1])
        if product > best_product:
            best_product = product
            best = (game_id, str(top[0]["player_id"]), str(top[1]["player_id"]))
    return best


def _priced(rows: list[dict[str, Any]], pred) -> list[dict[str, Any]]:
    return [row for row in rows if _base_ok(row) and pred(row)]


def _base_ok(row: dict[str, Any]) -> bool:
    if row.get("market_id") not in CARD_MARKETS or not row.get("player_id"):
        return False
    if row.get("market_id") == "anytime_td" and str(row.get("side") or "yes") not in {"yes", "over"}:
        return False
    if _trivial_floor(row) or row.get("book_price") is None:
        return False
    freshness = row.get("price_freshness") or (row.get("forecast") or {}).get("price_freshness") or {}
    if freshness.get("status") != "fresh" or not freshness.get("is_current_opportunity"):
        return False
    forecast = row.get("forecast") or {}
    if str(forecast.get("availability_status") or "") == "out":
        return False
    if forecast.get("p_estimate") is None:
        return False
    haircut = forecast.get("ev_after_haircut")
    if haircut is None or float(haircut) < MIN_HAIRCUT:
        return False
    implied = american_to_implied(int(row["book_price"]))
    return implied > 0 and _p(row) <= implied * MAX_PRICE_GAP


def _standard(row: dict[str, Any]) -> bool:
    return STANDARD_MIN_P <= _p(row) <= MAX_LEG_P


def _longshot(row: dict[str, Any]) -> bool:
    price = int(row["book_price"])
    return price > 0 and LONG_MIN_P <= _p(row) < STANDARD_MIN_P


def _lottery(row: dict[str, Any]) -> bool:
    price = int(row["book_price"])
    return (
        row.get("market_id") == "anytime_td"
        and price >= LOTTERY_MIN_PRICE
        and LOTTERY_MIN_P <= _p(row) <= LOTTERY_MAX_P
    )


def _collapse(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One quote per player and market, the line closest to a real pick."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (str(row["game_id"]), str(row["player_id"]), str(row["market_id"]))
        groups.setdefault(key, []).append(row)
    chosen = []
    for group in groups.values():
        group.sort(key=_standard_rank)
        chosen.append(group[0])
    return chosen


def _trivial_floor(row: dict[str, Any]) -> bool:
    """A half-catch, or a fade of a one-catch line, is not a ticket leg."""
    if row.get("market_id") != "receptions":
        return False
    line = row.get("line")
    if line is None:
        return False
    side = str(row.get("side") or "")
    number = float(line)
    if side == "over" and number < 1.5:
        return True
    return side == "under" and number <= 1.5


def _best_pair(legs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    pool = _one_per_game(legs)
    best: list[dict[str, Any]] | None = None
    best_key: tuple[float, int] | None = None
    for i, left in enumerate(pool):
        for right in pool[i + 1 :]:
            product = _p(left) * _p(right)
            same_market = 0 if left["market_id"] != right["market_id"] else 1
            key = (-product, same_market)
            if best_key is None or key < best_key:
                best_key = key
                best = [left, right]
    return best


def _mix(legs: list[dict[str, Any]], *, avoid_players: set[str]) -> list[dict[str, Any]] | None:
    """The three best prices from three games. Two markets still make a ticket."""
    pool = [row for row in legs if str(row["player_id"]) not in avoid_players]
    ranked = sorted(_one_per_game(pool), key=_standard_rank)
    if len(ranked) < 3:
        return None
    return ranked[:3]


def _long_ticket(
    long_pool: list[dict[str, Any]],
    standard: list[dict[str, Any]],
    *,
    avoid_players: set[str],
) -> list[dict[str, Any]] | None:
    plus = [row for row in standard if int(row["book_price"]) > 0]
    pool = long_pool + plus
    chosen = _diverse_plus(pool, avoid_players)
    if chosen is not None:
        return chosen
    return _diverse_plus(pool, set())


def _diverse_plus(pool: list[dict[str, Any]], avoid_players: set[str]) -> list[dict[str, Any]] | None:
    """Up to three plus-money legs from different games, best price first."""
    available = [row for row in pool if str(row["player_id"]) not in avoid_players]
    available.sort(key=_standard_rank)
    chosen: list[dict[str, Any]] = []
    used_games: set[str] = set()
    used_players: set[str] = set()
    for row in available:
        if len(chosen) >= 3:
            break
        if str(row["game_id"]) in used_games or str(row["player_id"]) in used_players:
            continue
        chosen.append(row)
        used_games.add(str(row["game_id"]))
        used_players.add(str(row["player_id"]))
    if len(chosen) < 2:
        return None
    return chosen


def _anytime_tickets(rows: list[dict[str, Any]], *, now: datetime, posted: bool = False) -> list[dict[str, Any]]:
    """Scorer tickets. A positive price edge is not required. An out player is."""
    by_game: dict[str, dict[str, Any]] = {}
    long_by_game: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not _td_leg(row, now, posted=posted):
            continue
        game_id = str(row["game_id"])
        current = by_game.get(game_id)
        if current is None or _p(row) > _p(current):
            by_game[game_id] = row
        if int(row["book_price"]) >= TD_LONG_MIN_PRICE:
            current_long = long_by_game.get(game_id)
            if current_long is None or _p(row) > _p(current_long):
                long_by_game[game_id] = row

    ranked = sorted(by_game.values(), key=lambda row: -_p(row))
    tickets: list[dict[str, Any]] = []
    if len(ranked) >= 2:
        tickets.append(
            _cross_ticket(
                ranked[:2],
                ticket_id="anytime-two",
                kind="anytime",
                title="Anytime TD",
                summary="The most likely scorer in two different games. The chance both score is the product of the two chances. The price is the last number posted.",
            )
        )
    if len(ranked) >= 3:
        tickets.append(
            _cross_ticket(
                ranked[:3],
                ticket_id="anytime-three",
                kind="anytime_three",
                title="Anytime TD, three",
                summary="Three games, the most likely scorer in each. All three have to find the end zone. The price is the last number posted.",
            )
        )
    long_ranked = sorted(long_by_game.values(), key=lambda row: -_p(row))
    if len(long_ranked) >= TD_LONG_LEGS:
        tickets.append(
            _cross_ticket(
                long_ranked[:TD_LONG_LEGS],
                ticket_id="anytime-six",
                kind="anytime_long",
                title="Anytime TD, six",
                summary="Six players, six games, each at plus money. Every one has to score. A price the chance cannot explain stays off.",
            )
        )
    return tickets


def _td_leg(row: dict[str, Any], now: datetime, *, posted: bool = False) -> bool:
    if row.get("market_id") != "anytime_td" or not row.get("player_id"):
        return False
    if str(row.get("side") or "yes") not in {"yes", "over"}:
        return False
    if not _skill_position(row) or row.get("book_price") is None:
        return False
    forecast = row.get("forecast") or {}
    if str(forecast.get("availability_status") or "") == "out":
        return False
    if not posted and not _price_still_posted(row, now):
        return False
    if not (TD_MIN_P <= _p(row) <= TD_MAX_P):
        return False
    implied = american_to_implied(int(row["book_price"]))
    return implied > 0 and _p(row) <= implied * MAX_PRICE_GAP


def _price_still_posted(row: dict[str, Any], now: datetime) -> bool:
    """Fresh, or the last quote for a game that has not started."""
    freshness = row.get("price_freshness") or (row.get("forecast") or {}).get("price_freshness") or {}
    if freshness.get("status") == "fresh" and freshness.get("is_current_opportunity"):
        return True
    age = freshness.get("age_minutes")
    if age is None or float(age) > DISPLAY_PRICE_MINUTES:
        return False
    kick = _kickoff(row.get("kickoff_utc"))
    return kick is not None and kick > as_utc(now)


def _matchup_clubs(leg: dict[str, Any]) -> tuple[str, str] | None:
    def club(value: object) -> str:
        return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

    names = tuple(sorted(name for name in (club(leg.get("player_name")), club(leg.get("opponent"))) if name))
    if len(names) != 2:
        return None
    return names


def _one_spread_per_matchup(legs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Both sides of one game are the same bet. Keep the higher chance."""
    kept: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for leg in legs:
        if str(leg.get("market_id") or "") != "point_spread":
            kept.append(leg)
            continue
        matchup = _matchup_clubs(leg)
        if matchup is None or matchup in seen:
            continue
        seen.add(matchup)
        kept.append(leg)
    return kept


def _game_tickets(
    rows: list[dict[str, Any]],
    spreads: list[dict[str, Any]],
    *,
    now: datetime,
    posted: bool = False,
) -> list[dict[str, Any]]:
    """One mix per game: a side, a scorer, and a counting prop when each is priced."""
    props = [row for row in rows if _counting_leg(row, now, posted=posted)]
    scorers = [row for row in rows if _td_leg(row, now, posted=posted)]
    sides = _best_by_game([leg for leg in (_spread_leg(row, now, posted=posted) for row in spreads) if leg is not None])
    moneylines = _best_by_game([leg for leg in (_moneyline_leg(row, now, posted=posted) for row in spreads) if leg is not None])
    games = set(sides) | set(moneylines) | {_game_key(row) for row in [*props, *scorers]}
    tickets: list[dict[str, Any]] = []
    for game_id in sorted(games):
        scorer = _best_row([row for row in scorers if _game_key(row) == game_id])
        prop_pool = [row for row in props if _game_key(row) == game_id]
        other = [row for row in prop_pool if scorer is None or str(row.get("player_id")) != str(scorer.get("player_id"))]
        prop = _best_row(other or prop_pool)
        side = sides.get(game_id) or moneylines.get(game_id)
        built = _game_mix(side, scorer, prop, ticket_id=f"game-{game_id}", title="Same game")
        if built is not None:
            tickets.append(built)
    return tickets


def _game_mix(
    side: dict[str, Any] | None,
    scorer: dict[str, Any] | None,
    prop: dict[str, Any] | None,
    *,
    ticket_id: str,
    title: str,
) -> dict[str, Any] | None:
    legs = [leg for leg in (side, scorer, prop) if leg is not None]
    families = {str(leg.get("market_id")) for leg in legs}
    if len(legs) < 2 or len(families) < 2 or not families & set(CARD_MARKETS):
        return None
    sample = side or scorer or prop or {}
    away = sample.get("away_abbr") or "Away"
    home = sample.get("home_abbr") or "Home"
    return _cross_ticket(
        legs,
        ticket_id=ticket_id,
        kind="game",
        title=title,
        summary=(
            f"{away} at {home}. A side, a scorer, and a prop from this game when each has a posted price. "
            "The printed chance multiplies the legs. Legs in one game can move together."
        ),
    )


def _best_by_game(legs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for leg in legs:
        key = _game_key(leg)
        current = best.get(key)
        if current is None or _p(leg) > _p(current):
            best[key] = leg
    return best


def _game_key(row: dict[str, Any]) -> str:
    away = str(row.get("away_abbr") or "").upper()
    home = str(row.get("home_abbr") or "").upper()
    if away.isalpha() and home.isalpha() and 2 <= len(away) <= 4 and 2 <= len(home) <= 4:
        canon = {"LA": "LAR", "WSH": "WAS", "JAC": "JAX"}
        return f"{canon.get(away, away)}@{canon.get(home, home)}"
    return str(row.get("game_id") or "")


def _counting_leg(row: dict[str, Any], now: datetime, *, posted: bool = False) -> bool:
    if row.get("market_id") not in {"receptions", "receiving_yards", "rushing_yards"} or not row.get("player_id"):
        return False
    if _trivial_floor(row) or row.get("book_price") is None:
        return False
    if str((row.get("forecast") or {}).get("availability_status") or "") == "out":
        return False
    if not (LONG_MIN_P <= _p(row) <= MAX_LEG_P):
        return False
    if not posted and not _price_still_posted(row, now):
        return False
    implied = american_to_implied(int(row["book_price"]))
    return implied > 0 and _p(row) <= implied * MAX_PRICE_GAP


def _best_row(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    return sorted(rows, key=_standard_rank)[0]


def _moneyline_leg(row: dict[str, Any], now: datetime, *, posted: bool = False) -> dict[str, Any] | None:
    if row.get("projection_withheld") or row.get("pick_market") == "withheld":
        return None
    status = str(row.get("game_status") or "scheduled")
    if status in {"canceled", "cancelled"}:
        return None
    kick = _kickoff(row.get("kickoff_utc"))
    if not posted:
        if status not in {"scheduled", "preview", "pregame"}:
            return None
        if kick is None or kick <= as_utc(now):
            return None
    side = row.get("favored_side")
    if side not in {"home", "away"}:
        return None
    chance = row.get("pick_probability")
    if chance is None:
        chance = row.get("p_away_win") if side == "away" else row.get("p_home_win")
    price = row.get("away_moneyline") if side == "away" else row.get("home_moneyline")
    if chance is None or price is None or abs(int(price)) < 100:
        return None
    if not (TD_MIN_P <= float(chance) <= TD_MAX_P):
        return None
    implied = american_to_implied(int(price))
    if implied <= 0 or float(chance) > implied * MAX_PRICE_GAP:
        return None
    team = row.get("pick_team") or (row.get("away_team") if side == "away" else row.get("home_team"))
    other = row.get("home_team") if side == "away" else row.get("away_team")
    away_abbr, home_abbr = _side_abbrs(row)
    return {
        "outcome_id": f"{row.get('game_id')}:moneyline:{side}",
        "game_id": row.get("game_id"),
        "league_id": row.get("league_id"),
        "player_id": f"moneyline:{side}",
        "player_name": team or "Side",
        "position": None,
        "team": (away_abbr if side == "away" else home_abbr) or team or "",
        "opponent": other or "",
        "away_abbr": away_abbr,
        "home_abbr": home_abbr,
        "kickoff_utc": row.get("kickoff_utc"),
        "market_id": "moneyline",
        "side": side,
        "line": None,
        "book_price": int(price),
        "forecast": {"p_estimate": float(chance), "availability_status": "probable"},
    }


def _spread_tickets(rows: list[dict[str, Any]], *, now: datetime, posted: bool = False) -> list[dict[str, Any]]:
    legs = [leg for leg in (_spread_leg(row, now, posted=posted) for row in rows) if leg is not None]
    legs.sort(key=lambda row: (-_p(row), str(row.get("kickoff_utc") or "")))
    legs = _one_spread_per_matchup(legs)
    summary = (
        "The model's side against the number. The highest cover chances are on the two-team ticket. "
        "It is a research lean, not a play."
    )
    tickets: list[dict[str, Any]] = []
    if len(legs) >= 2:
        tickets.append(
            _cross_ticket(
                legs[:2],
                ticket_id="spread-two",
                kind="spread",
                title="Spread, two teams",
                summary=summary,
            )
        )
    if len(legs) >= 5:
        tickets.append(
            _cross_ticket(
                legs[2:5],
                ticket_id="spread-three",
                kind="spread_three",
                title="Spread, three teams",
                summary=summary,
            )
        )
    return tickets


def _spread_leg(row: dict[str, Any], now: datetime, *, posted: bool = False) -> dict[str, Any] | None:
    if row.get("projection_withheld"):
        return None
    status = str(row.get("game_status") or "scheduled")
    if status in {"canceled", "cancelled"}:
        return None
    kick = _kickoff(row.get("kickoff_utc"))
    if not posted:
        if status not in {"scheduled", "preview", "pregame"}:
            return None
        if kick is None or kick <= as_utc(now):
            return None
    side = row.get("ats_side") or row.get("favored_side")
    if side not in {"home", "away"}:
        return None
    chance = row.get("ats_probability")
    if chance is None:
        chance = row.get("p_away_cover") if side == "away" else row.get("p_home_cover")
    price = row.get("away_spread_price") if side == "away" else row.get("home_spread_price")
    line = row.get("ats_line")
    if line is None:
        line = row.get("favored_side_line")
    if chance is None or price is None or line is None:
        return None
    team = row.get("ats_team") or (row.get("away_team") if side == "away" else row.get("home_team"))
    other = row.get("home_team") if side == "away" else row.get("away_team")
    away_abbr, home_abbr = _side_abbrs(row)
    return {
        "outcome_id": f"{row.get('game_id')}:spread:{side}",
        "game_id": row.get("game_id"),
        "league_id": row.get("league_id"),
        "player_id": f"spread:{side}",
        "player_name": team or "Side",
        "position": None,
        "team": (away_abbr if side == "away" else home_abbr) or team or "",
        "opponent": other or "",
        "away_abbr": away_abbr,
        "home_abbr": home_abbr,
        "kickoff_utc": row.get("kickoff_utc"),
        "market_id": "point_spread",
        "side": side,
        "line": float(line),
        "book_price": int(price),
        "forecast": {"p_estimate": float(chance), "availability_status": "probable"},
    }


def _side_abbrs(row: dict[str, Any]) -> tuple[str, str]:
    away = str(row.get("away_abbr") or "")
    home = str(row.get("home_abbr") or "")
    if away.isalpha() and home.isalpha() and 2 <= len(away) <= 4 and 2 <= len(home) <= 4:
        return away.upper(), home.upper()
    return _matchup_abbrs(str(row.get("game_id") or ""), str(row.get("away_team") or ""), str(row.get("home_team") or ""))


def _matchup_abbrs(game_id: str, away: str, home: str) -> tuple[str, str]:
    parts = game_id.split(":")[-1].split("_")
    if len(parts) >= 2 and parts[-2].isalpha() and parts[-1].isalpha():
        return parts[-2], parts[-1]
    return away, home


def _kickoff(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return as_utc(value)
    if isinstance(value, str) and value:
        return as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    return None


def _lottery_ticket(rows: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    by_game: dict[str, dict[str, Any]] = {}
    for row in rows:
        game_id = str(row["game_id"])
        current = by_game.get(game_id)
        if current is None or _p(row) > _p(current):
            by_game[game_id] = row
    chosen = sorted(by_game.values(), key=lambda row: -_p(row))[:3]
    if len(chosen) < 3:
        return None
    return chosen


def _one_per_game(legs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for row in legs:
        game_id = str(row["game_id"])
        current = best.get(game_id)
        if current is None or _standard_rank(row) < _standard_rank(current):
            best[game_id] = row
    return list(best.values())


def _same_legs_as(rows: list[dict[str, Any]], tickets: list[dict[str, Any]]) -> bool:
    ids = frozenset(str(row.get("outcome_id")) for row in rows)
    return any(frozenset(str(leg.get("outcome_id")) for leg in ticket["legs"]) == ids for ticket in tickets)


def _same_game_ticket(
    legs: list[dict[str, Any]],
    joints: dict[tuple[str, str, str], float],
) -> dict[str, Any] | None:
    pair = best_same_game_pair(legs)
    if pair is None:
        return None
    game_id, player_a, player_b = pair
    lo, hi = sorted((player_a, player_b))
    joint = joints.get((game_id, lo, hi))
    if joint is None:
        return None
    by_player = {
        str(row["player_id"]): row
        for row in legs
        if str(row["game_id"]) == game_id and row.get("market_id") == "anytime_td"
    }
    first = by_player.get(player_a)
    second = by_player.get(player_b)
    if first is None or second is None:
        return None
    ordered = sorted((first, second), key=lambda row: -_p(row))
    independent = _p(ordered[0]) * _p(ordered[1])
    away = ordered[0].get("away_abbr") or "Away"
    home = ordered[0].get("home_abbr") or "Home"
    return {
        "id": "same-game",
        "kind": "same_game",
        "title": "Same game",
        "summary": (
            f"Both score in {away} at {home}. The chance is counted on shared draws. "
            f"Multiplying the two chances would read {independent * 100:.0f}%."
        ),
        "method": "same_draw_joint",
        "joint_probability": float(joint),
        "independent_probability": independent,
        "price_american": None,
        "ev": None,
        "legs": [_leg_out(row) for row in ordered],
    }


def _cross_ticket(
    rows: list[dict[str, Any]],
    *,
    ticket_id: str,
    kind: str,
    title: str,
    summary: str,
) -> dict[str, Any]:
    ordered = sorted(rows, key=lambda row: (str(row.get("kickoff_utc") or ""), str(row.get("player_name") or "")))
    joint = 1.0
    decimal = 1.0
    for row in ordered:
        joint *= _p(row)
        decimal *= american_to_decimal(int(row["book_price"]))
    ev = joint * (decimal - 1.0) - (1.0 - joint)
    return {
        "id": ticket_id,
        "kind": kind,
        "title": title,
        "summary": summary,
        "method": "independent_product",
        "joint_probability": joint,
        "independent_probability": joint,
        "price_american": _decimal_to_american(decimal),
        "ev": ev,
        "legs": [_leg_out(row) for row in ordered],
    }


def _leg_out(row: dict[str, Any]) -> dict[str, Any]:
    kick = row.get("kickoff_utc")
    if hasattr(kick, "isoformat"):
        kick = kick.isoformat()
    return {
        "outcome_id": row.get("outcome_id"),
        "game_id": row.get("game_id"),
        "league_id": row.get("league_id"),
        "player_id": row.get("player_id"),
        "player_name": row.get("player_name"),
        "position": row.get("position"),
        "team": row.get("team"),
        "opponent": row.get("opponent"),
        "away_abbr": row.get("away_abbr"),
        "home_abbr": row.get("home_abbr"),
        "kickoff_utc": kick,
        "market_id": row.get("market_id"),
        "side": row.get("side"),
        "line": row.get("line"),
        "book_price": row.get("book_price"),
        "p": _p(row),
    }


def _skill_position(row: dict[str, Any]) -> bool:
    position = str(row.get("position") or "").upper()
    if not position:
        return True
    return position in SKILL_POSITIONS


def _p(row: dict[str, Any]) -> float:
    return float((row.get("forecast") or {}).get("p_estimate") or 0.0)


def _standard_rank(row: dict[str, Any]) -> tuple[float, float, str]:
    """Smaller is better. The gap between the chance and the price comes first."""
    haircut = float((row.get("forecast") or {}).get("ev_after_haircut") or 0.0)
    return (-_edge(row), -haircut, str(row.get("outcome_id") or ""))


def _edge(row: dict[str, Any]) -> float:
    price = row.get("book_price")
    if price is None:
        return -1.0
    try:
        implied = american_to_implied(int(price))
    except (TypeError, ValueError):
        return -1.0
    if implied <= 0:
        return -1.0
    return _p(row) - implied


def _decimal_to_american(decimal: float) -> int:
    if decimal >= 2.0:
        return int(round((decimal - 1.0) * 100))
    return int(round(-100.0 / (decimal - 1.0)))

