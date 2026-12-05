"""Market-specific results for published picks; incomplete rows stay pending."""

from datetime import UTC, datetime, timedelta
from sqlalchemy import or_
from spe.db.models import PublishedPick, PublishedResult, PublishedStat, Game
from spe.identity.match import match_name
from spe.ingest.espn_box import _fetch_summary, _espn_event_id


def parse(payload):
    people = {}
    for team in (payload.get("boxscore") or {}).get("players") or []:
        for group in team.get("statistics") or []:
            kind = str(group.get("name", "")).lower()
            if kind not in {"passing", "rushing", "receiving", "kickreturns", "puntreturns"}:
                continue
            labels = [str(s).upper() for s in group.get("labels") or []]
            for item in group.get("athletes") or []:
                athlete = item.get("athlete") or {}
                name = athlete.get("displayName")
                if not name:
                    continue
                values = dict(zip(labels, item.get("stats") or []))
                if kind == "passing":
                    # A QB with actual pass attempts participated even without a
                    # rushing/receiving row. Passing TDs never count as ATD.
                    try:
                        attempts = int(str(values.get("C/ATT", "")).split("/")[1])
                    except (IndexError, ValueError):
                        continue
                    if attempts <= 0:
                        continue
                row = people.setdefault(
                    str(athlete.get("id") or name),
                    {
                        "name": name,
                        "espn_id": str(athlete.get("id") or ""),
                        "team": (team.get("team") or {}).get("abbreviation"),
                        "markets": {},
                        "td": 0,
                        "td_complete": True,
                    },
                )
                if kind == "passing":
                    continue

                def number(label):
                    try:
                        value = float(values[label])
                        import math

                        return value if math.isfinite(value) else None
                    except (ValueError, TypeError, KeyError):
                        return None

                td = number("TD")
                row["td_complete"] &= td is not None
                row["td"] += td or 0
                if kind == "rushing" and number("YDS") is not None:
                    row["markets"]["rushing_yards"] = number("YDS")
                if kind == "receiving":
                    for label, market in (("YDS", "receiving_yards"), ("REC", "receptions")):
                        if number(label) is not None:
                            row["markets"][market] = number(label)
    for row in people.values():
        if row["td_complete"]:
            row["markets"]["anytime_td"] = row["td"]
    return list(people.values())


def box_actual(markets: dict | None, market: str, *, final: bool) -> float | None:
    """Use the listed number.

    A box that never loaded stays unknown. A player who never appears is not a
    counting zero — he may not have played. A listed player who has no line for
    that counting stat recorded zero. A missing touchdown column stays unknown,
    because that box is incomplete. A missing player does not establish participation.
    """
    if markets is not None and market in markets:
        return float(markets[market])
    if not final:
        return None
    if markets is None:
        return None
    if market == "anytime_td":
        return None
    return 0.0


def _matched_player(person: dict, catalog: list[tuple[str, str]]) -> str | None:
    espn_id = str(person.get("espn_id") or "")
    if espn_id:
        for player_id, _name in catalog:
            if str(player_id).split(":")[-1] == espn_id:
                return str(player_id)
    match = match_name(str(person.get("name") or ""), catalog)
    if match and match.review_status == "auto" and match.canonical_id:
        return str(match.canonical_id)
    return None


def _pending_stat(db, key: str):
    stat = db.get(PublishedStat, key)
    if stat is not None:
        return stat
    for obj in db.new:
        if isinstance(obj, PublishedStat) and obj.key == key:
            return obj
    return None


def _put_stat(db, game_id: str, player_id: str, market: str, actual: float, source: str, *, only_missing: bool = False) -> bool:
    key = f"{game_id}|{player_id}|{market}"
    stat = _pending_stat(db, key)
    if stat is not None and only_missing:
        return False
    if stat is None:
        stat = PublishedStat(key=key, game_id=game_id, player_id=player_id, market_id=market)
        db.add(stat)
    stat.actual = float(actual)
    stat.observed_at = datetime.now(UTC)
    stat.source = source
    return True


def ingest(db, fetch=_fetch_summary, *, reconcile_limit=5, game_ids=None):
    """Refresh recent/unsettled picks plus a bounded rotating slice of old finals.

    The settlement lane owns the transaction/lock. A persistent cursor makes late
    official revisions discoverable without refetching the whole archive each run.
    Explicit game_ids support targeted operator reconciliation without a cursor.
    """
    from spe.publishing.store import read, write

    # Game selections settle from official scores and have no player identity.
    # Keep them out of every player-box query, including archive rotation.
    player_id = PublishedPick.snapshot["player_id"].as_string()
    player_pick = player_id.is_not(None) & (player_id != "")
    cutoff = datetime.now(UTC) - timedelta(days=7)
    cursor_key = "operations:published-box-reconciliation"
    archive_ids = []
    if game_ids is None and reconcile_limit > 0:
        cursor = (read(cursor_key, db=db) or {}).get("after", "")
        archive = db.query(PublishedPick.game_id).join(Game, Game.game_id == PublishedPick.game_id).filter(
            player_pick, PublishedPick.kickoff_utc < cutoff, Game.status.in_(("final", "post")),
        ).distinct()
        archive_ids = [r[0] for r in archive.filter(PublishedPick.game_id > cursor).order_by(PublishedPick.game_id).limit(min(reconcile_limit, 100))]
        if not archive_ids and cursor:
            archive_ids = [r[0] for r in archive.order_by(PublishedPick.game_id).limit(min(reconcile_limit, 100))]
    pending = (
        db.query(PublishedPick)
        .filter(player_pick)
        .filter(or_(~db.query(PublishedResult.pick_id).filter(
                        PublishedResult.pick_id == PublishedPick.pick_id).exists(),
                    PublishedPick.kickoff_utc >= cutoff,
                    PublishedPick.game_id.in_(archive_ids)))
        .all()
    )
    if game_ids is not None:
        pending = db.query(PublishedPick).filter(player_pick, PublishedPick.game_id.in_(game_ids)).all()
    games = {r.game_id for r in pending}
    written = failed = unmapped = 0
    for gid in games:
        game = db.get(Game, gid)
        if not game or game.status not in {"final", "post"}:
            continue
        event_id = _espn_event_id(db, game)
        if not event_id:
            # No ESPN event is mapped to this game. Nothing to fetch, so it is a
            # data gap rather than an outage: report it without degrading the step.
            unmapped += 1
            continue
        try:
            payload = fetch(game.league_id, event_id)
        except Exception:
            payload = None
        if not payload:
            failed += 1
            continue
        picks = [r for r in pending if r.game_id == gid]
        catalog = list({(r.snapshot["player_id"], r.snapshot["player_name"]) for r in picks})
        people = parse(payload)
        if not people:
            failed += 1
            continue
        from spe.identity.results import espn_player_ids, match_result
        identities = espn_player_ids(db, {pid for pid, _ in catalog})
        found: dict[str, dict] = {}
        for player_id, name in catalog:
            row = match_result(people, player_id, name, identities)
            if row is None:
                continue
            found[player_id] = row["markets"]
            for market, value in row["markets"].items():
                if _put_stat(db, gid, player_id, market, value, f"espn.summary:{event_id}"):
                    written += 1
        for pick in picks:
            player_id = str(pick.snapshot.get("player_id") or "")
            if not player_id:
                continue
            actual = box_actual(found.get(player_id), pick.market_id, final=True)
            if actual is None:
                continue
            if _put_stat(db, gid, player_id, pick.market_id, actual, f"espn.summary.omitted:{event_id}", only_missing=True):
                written += 1
    db.flush()
    if archive_ids:
        write(cursor_key, {"after": archive_ids[-1]}, db=db)
    return {"status": "degraded" if failed else "ok", "written": written, "failed_games": failed, "unmapped_games": unmapped,
            "reconciled_archive_games": len(archive_ids)}
