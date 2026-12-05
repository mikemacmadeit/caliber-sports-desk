"""Private bookmark outcomes from recorded official results, never desk membership.

This module does not publish picks or infer participation from missing statistics.
Reads are bounded to the account's saved games and never fetch external data.
"""
from datetime import timedelta
import math

from sqlalchemy import select

from spe.db.base import utcnow
from spe.db.models import Game, Outcome, Player, PublishedStat, WatchlistEntry
from spe.publishing.bookmark_identity import selection_key, legacy_home_ids, legacy_home_key
from spe.desk.day_results import ABSENT_BOX, UNKNOWN_BOX
from spe.shadow.settle import _grade

MARKETS = {"anytime_td", "receptions", "receiving_yards", "rushing_yards"}
FINALS = {"final", "post"}
VOID = {"canceled", "cancelled"}


def identities(db, saved):
    """Resolve explicit structured identities or exact persisted canonical keys.

    Legacy TD aliases are accepted only if they map to one canonical player.
    Display-name similarity is never sufficient evidence of identity.
    """
    found, unresolved = {}, []
    for item in saved:
        market, side, line = item.get("market_id"), item.get("side"), item.get("line")
        if market == "spread" and side in {"home", "away"} and isinstance(line, (int, float)) and math.isfinite(line):
            expected = legacy_home_key(f"{item.get('game_id')}|spread|{item.get('pick')}")
            if item.get("id") == expected:
                found[item["id"]] = item
                continue
        if market in MARKETS and item.get("player_id"):
            valid = (market == "anytime_td" and side in {"yes", "no"} and line is None) or (
                market != "anytime_td" and side in {"over", "under"} and isinstance(line, (int, float)) and math.isfinite(line))
            if valid and selection_key(item) == item.get("id"):
                found[item["id"]] = item
                continue
            # A contradictory structured identity must not fall back to a name/alias.
            continue
        unresolved.append(item)
    if not unresolved:
        return found
    gids = {item.get("game_id") for item in unresolved if item.get("game_id")}
    candidates = {}
    rows = db.execute(select(Outcome.game_id, Outcome.player_id, Outcome.market_id, Outcome.side, Outcome.line, Player.name)
        .join(Player, Outcome.player_id == Player.player_id).where(Outcome.game_id.in_(gids), Outcome.market_id.in_(MARKETS)))
    for game, player, market, side, line, name in rows:
        row = dict(game_id=game, player_id=player, market_id=market, side=side, line=line, player_name=name)
        keys = [selection_key(row)]
        if market == "anytime_td" and side == "yes" and line is None:
            keys += legacy_home_ids(row)
        for key in keys:
            candidates.setdefault((game, key), {})[selection_key(row)] = row
    for item in unresolved:
        matches = candidates.get((item.get("game_id"), item.get("id")), {})
        if len(matches) == 1:
            found[item["id"]] = next(iter(matches.values()))
    return found


def grade_saved(db, saved):
    identity = identities(db, saved)
    gids = {row.get("game_id") for row in identity.values()}
    games = {row.game_id: row for row in db.scalars(select(Game).where(Game.game_id.in_(gids)))} if gids else {}
    stats = {(row.game_id, row.player_id, row.market_id): row for row in db.scalars(
        select(PublishedStat).where(PublishedStat.game_id.in_(gids), PublishedStat.market_id.in_(MARKETS))
        .order_by(PublishedStat.observed_at))} if gids else {}
    results = {}
    for item in saved:
        row = identity.get(item["id"])
        result = dict(result="pending", result_reason="identity_unconfirmed", actual=None, result_source=None)
        results[item["id"]] = result
        if row is None:
            continue
        game = games.get(row["game_id"])
        result["result_reason"] = "awaiting_final"
        if game is None:
            continue
        status = str(game.status or "").lower()
        if status in VOID:
            result.update(result="void", result_reason="game_canceled", result_source="official_game_status")
            continue
        if status not in FINALS:
            continue
        if row["market_id"] == "spread":
            if game.home_score is None or game.away_score is None:
                continue
            margin = game.home_score - game.away_score
            covered = (margin if row["side"] == "home" else -margin) + row["line"]
            result.update(result="push" if abs(covered) < 1e-9 else "win" if covered > 0 else "loss",
                          result_reason=None, actual=margin, result_source="official_game_score")
            continue
        stat = stats.get((row["game_id"], row["player_id"], row["market_id"]))
        result["result_reason"] = "awaiting_official_stat"
        if stat is None:
            continue
        source = str(stat.source or "")
        if source == ABSENT_BOX:
            result.update(result="void", result_reason="confirmed_inactive", result_source=source)
        elif source in {UNKNOWN_BOX, "espn.summary.absent"}:
            result["result_reason"] = "participation_unconfirmed"
        elif (source.startswith("espn.summary:") or source.startswith("espn.summary.omitted:") or source in {"espn.summary.final", "espn.summary.counted"}) and math.isfinite(stat.actual):
            result.update(result=_grade(row["side"], row.get("line"), float(stat.actual), row["market_id"]),
                          result_reason=None, actual=stat.actual, result_source=source)
    return results


def refresh_saved_stats(db, *, fetch=None, max_games=5):
    """Worker-only bounded recent finals, including corrections and private saves."""
    from spe.desk.day_results import _apply_summary
    from spe.ingest.espn_box import _fetch_summary, _espn_event_id
    from spe.identity.results import espn_player_ids, match_result
    from spe.publishing.boxes import parse, box_actual, _put_stat
    from spe.publishing.store import read, write
    from spe.db.models import InjuryEvent
    from spe.models.player_td.availability_status import resolved_reports, INACTIVE

    cutoff = utcnow() - timedelta(days=14)
    games = {g.game_id: g for g in db.scalars(select(Game).where(Game.status.in_(FINALS), Game.kickoff_utc >= cutoff))}
    if not games:
        return {"games": 0, "selections": 0, "failed_games": 0}
    saved_game = WatchlistEntry.payload["game_id"].as_string()
    candidates = list(db.scalars(select(saved_game).where(saved_game.in_(games)).distinct().order_by(saved_game)))
    key = "operations:saved-result-refresh"
    after = (read(key, db=db) or {}).get("after", "")
    selected = ([gid for gid in candidates if gid > after] or candidates)[:max(1, min(max_games, 20))]
    # Project/deduplicate identity columns in SQL, not account payloads in memory.
    fields = ("game_id", "player_id", "market_id", "side", "line")
    query = select(WatchlistEntry.selection_id, *[WatchlistEntry.payload[k].as_string() for k in fields])
    rows = db.execute(query.where(saved_game.in_(selected)).distinct())
    saved = []
    for ident, game, player, market, side, line in rows:
        saved.append(dict(id=ident, game_id=game, player_id=player, market_id=market, side=side,
                          line=float(line) if line is not None else None))
    identity = identities(db, saved)
    wanted = [r for r in identity.values() if r["market_id"] in MARKETS]
    pids = {r["player_id"] for r in wanted}
    names = {r.player_id: r.name for r in db.scalars(select(Player).where(Player.player_id.in_(pids)))}
    external = espn_player_ids(db, pids)
    failed = written = 0
    loader = fetch or _fetch_summary
    for gid in selected:
        game = games[gid]
        event = _espn_event_id(db, game)
        if not event:
            continue
        try:
            payload = loader(game.league_id, event)
        except Exception:
            payload = None
        competition = ((payload or {}).get("header") or {}).get("competitions") or []
        status = (((competition[0].get("status") or {}).get("type") or {}).get("name")) if competition else None
        if status not in {"STATUS_FINAL", "STATUS_FULL_TIME"} or not _apply_summary(game, payload):
            failed += 1
            continue
        people = parse(payload)
        if not people:
            failed += 1
            continue
        reports = db.scalars(select(InjuryEvent).where(InjuryEvent.game_id == gid,
            InjuryEvent.reported_at <= utcnow(), InjuryEvent.observed_at <= utcnow(),
            InjuryEvent.quality_status.notin_(("invalid", "quarantined")))).all()
        inactive = {pid for pid, report in resolved_reports(reports).items() if report["status"] in INACTIVE}
        for row in wanted:
            if row["game_id"] != gid:
                continue
            pid, market = row["player_id"], row["market_id"]
            person = match_result(people, pid, names.get(pid, ""), external)
            actual = box_actual(person["markets"] if person else None, market, final=True)
            source = "espn.summary.final"
            if actual is None:
                source, actual = (ABSENT_BOX if pid in inactive else UNKNOWN_BOX), 0
            written += int(_put_stat(db, gid, pid, market, actual, source))
    if selected:
        write(key, {"after": selected[-1]}, db=db)
    return {"games": len(selected), "selections": len(wanted), "written": written, "failed_games": failed,
            "status": "degraded" if failed else "ok"}
