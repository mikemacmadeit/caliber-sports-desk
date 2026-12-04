"""Canonical game identity across ESPN and nflverse (and CFBD) providers.

Historical game rows are preserved. Duplicate upcoming rows are linked to one
canonical id; child facts are retargeted when safe; alias rows stay as
``data_tier='alias'`` for traceability.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, joinedload

from spe.db.base import as_utc, new_id
from spe.db.models import (
    FeatureRow,
    Game,
    InjuryEvent,
    Outcome,
    ProviderIdMap,
    SimulationRun,
    Team,
    WeatherSnapshot,
)
from spe.ingest.store import map_provider
from spe.integrity.assignments import linked_team_ids

SLATE_TZ = ZoneInfo("America/Chicago")
ALIAS_TIER = "alias"

# Same NFL club under nflverse vs ESPN abbreviations.
_NFL_TEAM_CANON = {
    "nfl:LAR": "nfl:LA",
    "nfl:WSH": "nfl:WAS",
    "nfl:JAC": "nfl:JAX",
}


def normalize_team_id(team_id: str) -> str:
    return _NFL_TEAM_CANON.get(team_id, team_id)


def kickoff_day(kickoff: datetime) -> str:
    aware = as_utc(kickoff)
    if aware is None:
        return ""
    return aware.astimezone(SLATE_TZ).date().isoformat()


PLACEHOLDER_NAMES = {"", "tbd", "tba", "unknown"}


def club_name_token(value: object) -> str:
    """A club name with punctuation removed. A placeholder such as TBD is not a club."""
    token = re.sub(r"[^a-z0-9]", "", str(value or "").lower())
    return "" if token in PLACEHOLDER_NAMES else token


def _club_token(team_id: str, teams: dict[str, Team] | None) -> str:
    """One token per club. A display name beats a provider-specific id.

    A placeholder name (TBD) falls back to the id, so two unrelated TBD games
    on one day never look like the same matchup.
    """
    team = teams.get(team_id) if teams else None
    name = getattr(team, "name", None) if team is not None else None
    token = club_name_token(name)
    if token:
        return token
    if teams:
        links = linked_team_ids(teams.get(team_id)) or {team_id}
        team_id = sorted(links, key=_team_sort_key)[0]
    return normalize_team_id(team_id)


def matchup_key(game: Game, teams: dict[str, Team] | None = None) -> tuple[str, str, str, str] | None:
    day = kickoff_day(game.kickoff_utc)
    if not day:
        return None
    home = _club_token(game.home_team_id, teams)
    away = _club_token(game.away_team_id, teams)
    return (game.league_id, day, home, away)


def _team_sort_key(team_id: str) -> tuple[int, str]:
    # Prefer nfl:LA over nfl:LAR, nfl:WAS over nfl:WSH, non-espn prefixes.
    prefer = 0 if team_id.startswith("nfl:") and team_id not in _NFL_TEAM_CANON else 1
    return (prefer, team_id)


def choose_canonical(games: list[Game]) -> Game:
    """Prefer nflverse-style ids for NFL; otherwise the non-espn / richest row."""

    def score(game: Game) -> tuple[int, int, str]:
        gid = game.game_id
        provider_rank = 0
        if gid.startswith("nfl:") and not gid.startswith("nfl:-"):
            provider_rank = 3
        elif gid.startswith("fbs:") and not gid.startswith("espn:"):
            provider_rank = 3
        elif gid.startswith("espn:"):
            provider_rank = 1
        elif gid.startswith("nfl-") or gid.startswith("fbs-"):
            provider_rank = 0  # seed demo
        else:
            provider_rank = 2
        tier_rank = 0 if game.data_tier in {"demo", ALIAS_TIER} else 1
        return (tier_rank, provider_rank, gid)

    return sorted(games, key=score, reverse=True)[0]


def resolve_canonical_game_id(session: Session, game_id: str) -> str:
    """Follow provider_id_map alias → canonical when present."""
    row = (
        session.query(ProviderIdMap)
        .filter(
            ProviderIdMap.entity_type == "game_alias",
            ProviderIdMap.external_id == game_id,
        )
        .one_or_none()
    )
    if row and row.canonical_id:
        return row.canonical_id
    game = session.get(Game, game_id)
    if game is None:
        return game_id
    if game.data_tier == ALIAS_TIER:
        mapped = (
            session.query(ProviderIdMap)
            .filter(
                ProviderIdMap.entity_type == "game_alias",
                ProviderIdMap.external_id == game_id,
            )
            .one_or_none()
        )
        if mapped:
            return mapped.canonical_id
    return game_id


def remap_provider(
    session: Session,
    provider: str,
    entity_type: str,
    external_id: str,
    canonical_id: str,
    *,
    confidence: float = 1.0,
    notes: str | None = None,
) -> None:
    """Insert or update a provider map so external ids always resolve to canonical."""
    existing = (
        session.query(ProviderIdMap)
        .filter_by(provider=provider, entity_type=entity_type, external_id=str(external_id))
        .one_or_none()
    )
    if existing:
        if existing.canonical_id != canonical_id:
            existing.canonical_id = canonical_id
            existing.confidence = confidence
            if notes:
                existing.notes = notes
        return
    session.add(
        ProviderIdMap(
            map_id=new_id(),
            provider=provider,
            entity_type=entity_type,
            external_id=str(external_id),
            canonical_id=canonical_id,
            confidence=confidence,
            review_status="auto",
            notes=notes,
        )
    )


def find_duplicate_groups(session: Session, *, upcoming_only: bool = True) -> list[list[Game]]:
    """Cluster same clubs within a kickoff window.

    ESPN placeholder kickoffs sometimes land on the prior calendar day in
    America/Chicago, so day-only keys miss true duplicates.
    """
    teams = {t.team_id: t for t in session.query(Team).all()}
    q = session.query(Game).options(joinedload(Game.home_team), joinedload(Game.away_team))
    if upcoming_only:
        q = q.filter(Game.data_tier.in_(("upcoming", "season", "experimental", ALIAS_TIER)))
        q = q.filter(Game.status.notin_(("final", "canceled", "cancelled")))
    by_clubs: dict[tuple[str, str, str], list[Game]] = defaultdict(list)
    for game in q.all():
        if game.data_tier == "demo":
            continue
        key = matchup_key(game, teams)
        if key is None:
            continue
        league, _day, home, away = key
        by_clubs[(league, home, away)].append(game)

    groups: list[list[Game]] = []
    window = timedelta(hours=20)
    for rows in by_clubs.values():
        rows = sorted(rows, key=lambda g: as_utc(g.kickoff_utc) or g.kickoff_utc)
        cluster: list[Game] = []
        cluster_anchor: datetime | None = None
        for game in rows:
            kick = as_utc(game.kickoff_utc) or game.kickoff_utc
            if not cluster:
                cluster = [game]
                cluster_anchor = kick
                continue
            assert cluster_anchor is not None
            if abs(kick - cluster_anchor) <= window:
                cluster.append(game)
                # Prefer the later / more precise kickoff as anchor when merging.
                if kick > cluster_anchor:
                    cluster_anchor = kick
            else:
                if len(cluster) > 1:
                    groups.append(cluster)
                cluster = [game]
                cluster_anchor = kick
        if len(cluster) > 1:
            groups.append(cluster)
    return groups


def repair_canonical_games(session: Session, *, upcoming_only: bool = True) -> dict[str, Any]:
    """Link duplicates, retarget child rows onto the canonical game, mark aliases."""
    summary: dict[str, Any] = {
        "groups": 0,
        "aliases_marked": 0,
        "outcomes_moved": 0,
        "outcomes_skipped_dup": 0,
        "injuries_moved": 0,
        "weather_moved": 0,
        "features_moved": 0,
        "simulations_moved": 0,
        "maps_written": 0,
        "examples": [],
    }
    for group in find_duplicate_groups(session, upcoming_only=upcoming_only):
        summary["groups"] += 1
        canonical = choose_canonical(group)
        aliases = [g for g in group if g.game_id != canonical.game_id]
        for alias in aliases:
            moved = _retarget_children(session, alias.game_id, canonical.game_id)
            summary["outcomes_moved"] += moved["outcomes_moved"]
            summary["outcomes_skipped_dup"] += moved["outcomes_skipped_dup"]
            summary["injuries_moved"] += moved["injuries_moved"]
            summary["weather_moved"] += moved["weather_moved"]
            summary["features_moved"] += moved["features_moved"]
            summary["simulations_moved"] += moved["simulations_moved"]

            remap_provider(
                session,
                "caliber",
                "game_alias",
                alias.game_id,
                canonical.game_id,
                notes="phase1_canonical_repair",
            )
            summary["maps_written"] += 1
            # Preserve ESPN external id → canonical.
            if alias.game_id.startswith("espn:"):
                espn_ext = alias.game_id.rsplit(":", 1)[-1]
                remap_provider(
                    session,
                    "espn",
                    "game",
                    espn_ext,
                    canonical.game_id,
                    notes="phase1_canonical_repair",
                )
                summary["maps_written"] += 1
            if canonical.game_id.startswith("nfl:"):
                map_provider(session, "nflverse", "game", canonical.game_id.split("nfl:", 1)[-1], canonical.game_id)
            if alias.data_tier != ALIAS_TIER:
                alias.data_tier = ALIAS_TIER
                summary["aliases_marked"] += 1
            if len(summary["examples"]) < 12:
                summary["examples"].append(
                    {
                        "canonical": canonical.game_id,
                        "alias": alias.game_id,
                        "kickoff": str(canonical.kickoff_utc),
                        "moved": moved,
                    }
                )
        # Ensure canonical is slate-visible when it was upcoming.
        if canonical.data_tier == ALIAS_TIER:
            canonical.data_tier = "upcoming"
        session.flush()
    return summary


def _retarget_children(session: Session, alias_id: str, canonical_id: str) -> dict[str, int]:
    out = {
        "outcomes_moved": 0,
        "outcomes_skipped_dup": 0,
        "injuries_moved": 0,
        "weather_moved": 0,
        "features_moved": 0,
        "simulations_moved": 0,
    }
    existing_keys = {
        (
            o.market_id,
            o.player_id,
            o.side,
            o.line,
            (o.description or "")[:256],
        )
        for o in session.query(Outcome).filter(Outcome.game_id == canonical_id).all()
    }
    for outcome in session.query(Outcome).filter(Outcome.game_id == alias_id).all():
        key = (
            outcome.market_id,
            outcome.player_id,
            outcome.side,
            outcome.line,
            (outcome.description or "")[:256],
        )
        if key in existing_keys:
            # Keep the alias outcome row (historical), but stop treating it as the live game.
            # Forecasts on the alias remain for audit; slate uses canonical.
            out["outcomes_skipped_dup"] += 1
            continue
        outcome.game_id = canonical_id
        existing_keys.add(key)
        out["outcomes_moved"] += 1

    for injury in session.query(InjuryEvent).filter(InjuryEvent.game_id == alias_id).all():
        injury.game_id = canonical_id
        out["injuries_moved"] += 1

    for weather in session.query(WeatherSnapshot).filter(WeatherSnapshot.game_id == alias_id).all():
        weather.game_id = canonical_id
        out["weather_moved"] += 1

    for feat in session.query(FeatureRow).filter(FeatureRow.game_id == alias_id).all():
        feat.game_id = canonical_id
        out["features_moved"] += 1

    for run in session.query(SimulationRun).filter(SimulationRun.game_id == alias_id).all():
        run.game_id = canonical_id
        out["simulations_moved"] += 1

    session.flush()
    return out


def exclude_non_canonical_tiers() -> tuple[str, ...]:
    return ("demo", ALIAS_TIER, "historical", "season")


def _record_games(record: object) -> int:
    if not isinstance(record, str) or "-" not in record:
        return 0
    total = 0
    for part in record.split("-"):
        part = part.strip()
        if not part.isdigit():
            return 0
        total += int(part)
    return total


def board_matchup_key(row: dict[str, Any]) -> tuple[str, str, tuple[str, str]] | None:
    """Same clubs on the same Chicago slate day, whatever id the provider used."""
    home = club_name_token(row.get("home_team"))
    away = club_name_token(row.get("away_team"))
    kick = row.get("kickoff_utc")
    if not home or not away or not kick:
        return None
    try:
        stamp = datetime.fromisoformat(str(kick).replace("Z", "+00:00"))
    except ValueError:
        return None
    day = kickoff_day(stamp)
    if not day:
        return None
    return (str(row.get("league_id") or ""), day, tuple(sorted((home, away))))


def _board_rank(row: dict[str, Any]) -> tuple[int, float, int]:
    try:
        sample = float(row.get("sample_size") or 0)
    except (TypeError, ValueError):
        sample = 0.0
    games = _record_games(row.get("home_record")) + _record_games(row.get("away_record"))
    gid = str(row.get("game_id") or "")
    provider = 2 if gid.startswith("nfl:") else 1 if gid.startswith("espn:") else 0
    return (games, sample, provider)


_ABBR_CANON = {"LA": "LAR", "WSH": "WAS", "JAC": "JAX"}


def _useful_mark(mark: object) -> bool:
    if not isinstance(mark, dict):
        return False
    return bool(mark.get("nick") or mark.get("location") or mark.get("primary"))


def _prefer_mark(kept: dict[str, Any], other: dict[str, Any], side: str) -> None:
    kept_key = f"{side}_mark"
    abbr_key = f"{side}_abbr"
    if not _useful_mark(kept.get(kept_key)) and _useful_mark(other.get(kept_key)):
        kept[kept_key] = other.get(kept_key)
    abbr = str(kept.get(abbr_key) or "").upper()
    other_abbr = str(other.get(abbr_key) or "").upper()
    if abbr in _ABBR_CANON and other_abbr == _ABBR_CANON[abbr]:
        kept[abbr_key] = other_abbr
    elif not abbr and other_abbr:
        kept[abbr_key] = other.get(abbr_key)


def _half_point_quote(cluster: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The half-point number wins when a second quote is the neighboring whole number."""
    numbered: list[tuple[float, dict[str, Any]]] = []
    for row in cluster:
        try:
            handicap = float(row.get("home_handicap"))
        except (TypeError, ValueError):
            continue
        numbered.append((handicap, row))
    for handicap, row in numbered:
        if abs(abs(handicap) % 1 - 0.5) > 1e-6:
            continue
        if any(abs(other - handicap) == 0.5 and abs(other - round(other)) < 1e-6 for other, _ in numbered):
            return row
    return None


def _take_half_point(kept: dict[str, Any], quote: dict[str, Any] | None) -> None:
    if quote is None:
        return
    try:
        handicap = float(quote.get("home_handicap"))
    except (TypeError, ValueError):
        return
    if kept.get("home_handicap") == handicap:
        return
    kept["home_handicap"] = handicap
    for key in ("home_spread_price", "away_spread_price", "sportsbook"):
        if quote.get(key) is not None:
            kept[key] = quote.get(key)
    side = kept.get("ats_side")
    if side in {"home", "away"}:
        line = handicap if side == "home" else -handicap
        kept["ats_line"] = line
        team = kept.get("ats_team")
        if team:
            from spe.models.ats.predict import format_spread_line

            kept["ats_pick_label"] = f"{team} {format_spread_line(line)}"
    if kept.get("pick_market") == "spread" and kept.get("favored_side") in {"home", "away"}:
        kept["pick_line"] = handicap if kept.get("favored_side") == "home" else -handicap


def collapse_board_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per matchup. Keep the season record, and borrow a complete mark."""
    grouped: dict[tuple[str, str, tuple[str, str]], list[dict[str, Any]]] = {}
    order: list[tuple[str, str, tuple[str, str]] | None] = []
    loose: list[dict[str, Any]] = []
    for row in rows:
        key = board_matchup_key(row)
        if key is None:
            loose.append(row)
            order.append(None)
            continue
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(row)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, tuple[str, str]]] = set()
    loose_at = 0
    for key in order:
        if key is None:
            out.append(loose[loose_at])
            loose_at += 1
            continue
        if key in seen:
            continue
        seen.add(key)
        cluster = grouped[key]
        kept = dict(max(cluster, key=_board_rank))
        for other in cluster:
            if other is kept or other.get("game_id") == kept.get("game_id"):
                continue
            _prefer_mark(kept, other, "home")
            _prefer_mark(kept, other, "away")
        abbr = str(kept.get("home_abbr") or "").upper()
        if abbr in _ABBR_CANON:
            kept["home_abbr"] = _ABBR_CANON[abbr]
        abbr = str(kept.get("away_abbr") or "").upper()
        if abbr in _ABBR_CANON:
            kept["away_abbr"] = _ABBR_CANON[abbr]
        _take_half_point(kept, _half_point_quote(cluster))
        out.append(kept)
    return out
