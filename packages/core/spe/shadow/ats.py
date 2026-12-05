"""ATS prediction freeze + auto-grading. Parallel to prop shadow; does not modify ATD rows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from spe.db.base import as_utc, new_id, utcnow
from spe.db.models import AtsPrediction, AtsSettlement, Game
from spe.market.odds import american_to_decimal
from spe.models.ats.labels import grade_side
from spe.models.ats.predict import predict_upcoming_ats
from spe.models.ats.research_bundle import CLEAN_PROSPECTIVE_COHORT, PIPELINE_VERSION
from spe.models.ats.spread_contract import classify_spread_source, to_home_handicap


def capture_ats_predictions(session: Session, now: datetime | None = None, *, payload=None) -> dict[str, Any]:
    """Freeze the displayed spread with the probability and quote for that same side."""
    import math
    from spe.publishing.game_records import SPREAD_SELECTION_CONTRACT, current_quotes, valid_price, publish_moneylines
    now = as_utc(now) or datetime.now(UTC)
    payload = payload if payload is not None else predict_upcoming_ats(session, now=now, include_simulation=False)
    rows = payload.get("rows") or []
    stamp = as_utc(payload.get("as_of") or payload.get("board_cached_at"))
    if stamp is None or stamp > now or now-stamp > timedelta(hours=2):
        return {"status":"stale_board", "written":0, "moneylines_published":0, "skipped":len(rows)}
    game_ids = {r["game_id"] for r in rows}
    # Serialize freezes for the same games on PostgreSQL; price provenance and
    # the first qualifying selection cannot race across overlapping workers.
    games = {g.game_id:g for g in session.query(Game).filter(Game.game_id.in_(game_ids)).with_for_update()}
    existing = {p.game_id for p in session.query(AtsPrediction.game_id).filter(
        AtsPrediction.game_id.in_(game_ids),
        AtsPrediction.components["selection_contract"].as_string() == SPREAD_SELECTION_CONTRACT)}
    quotes = current_quotes(session, game_ids, now)
    written = unchanged = skipped = 0
    for row in rows:
        game = games.get(row["game_id"])
        kick = as_utc(game.kickoff_utc) if game else None
        side, line, probability = row.get("ats_side"), row.get("ats_line"), row.get("ats_probability")
        if row["game_id"] in existing:
            unchanged += 1
            continue
        if (not game or not kick or kick <= now or game.data_tier == "demo"
            or as_utc(row.get("kickoff_utc")) != kick
            or game.status not in {"scheduled", "pre", "preview", "pregame", "upcoming"}
            or side not in {"home", "away"} or row.get("projection_withheld")
            or not isinstance(line, (int,float)) or not math.isfinite(line)
            or not isinstance(probability, (int,float)) or not math.isfinite(probability) or not 0 < probability < 1
            or not row.get("cover_probs_enabled")):
            skipped += 1
            continue
        price = row.get(f"{side}_spread_price")
        tick = next((t for o,t in quotes if o.game_id == game.game_id and o.market_id == "point_spread"
            and o.side == side and o.line is not None and abs(o.line-line) < 1e-8
            and t.price_american == price and t.bookmaker_id == row.get("sportsbook") and valid_price(price)), None)
        if tick is None:
            skipped += 1
            continue
        display = {k:row.get(k) for k in ("ats_side", "ats_line", "ats_team", "ats_pick_label", "ats_probability",
            "ats_basis", "ats_cover_margin", "ats_support_contract", "ats_close_swapped", "model_vs_market",
            "home_handicap", "home_spread_price", "away_spread_price", "sportsbook")}
        home_h = float(line) if side == "home" else -float(line)
        session.add(AtsPrediction(ats_id=new_id(), game_id=game.game_id, league_id=game.league_id,
            home_team_id=game.home_team_id, away_team_id=game.away_team_id, bookmaker_id=tick.bookmaker_id,
            market_id="point_spread", side=side, spread_line=float(line), price_american=int(price), odds_tick_id=tick.tick_id,
            predicted_margin=float(row["predicted_margin"]), predicted_home_score=float(row["predicted_home_score"]),
            predicted_away_score=float(row["predicted_away_score"]), p_cover=float(probability),
            p_push=float(row.get("ats_push_probability") or 0), margin_sigma=float(row["margin_sigma"]),
            model_vs_market=row.get("model_vs_market"), expected_value=float(probability)*(american_to_decimal(price))-1,
            model_version_id=row["model_version_id"], predicted_at=now, data_quality_status="research",
            confidence=float(row.get("confidence") or .5), warnings=list(row.get("warnings") or []),
            components={"selection_contract":SPREAD_SELECTION_CONTRACT, "display_selection":display,
                "home_handicap":home_h, "spread_contract":"nflverse_L_v1", "pipeline_version":PIPELINE_VERSION,
                "cohort_version":CLEAN_PROSPECTIVE_COHORT, "eligibility":"clean_prospective",
                "quote_source_class":"live_book", "quote_observed_at":as_utc(tick.observed_at).isoformat(),
                "prediction_input_cutoff":now.isoformat(), "research_bundle":row.get("research_bundle") or {},
                "home_spread_price":row.get("home_spread_price"), "away_spread_price":row.get("away_spread_price")},
            research_only=True, play_enabled=False))
        existing.add(game.game_id)
        written += 1
    session.flush()
    moneylines = publish_moneylines(session, payload, now=now)
    return {"status":"ok", "written":written, "written_clean_prospective":written,
        "written_consensus_research":0, "moneylines_published":moneylines, "unchanged":unchanged,
        "skipped":skipped, "cohort_version":CLEAN_PROSPECTIVE_COHORT, "pipeline_version":PIPELINE_VERSION,
        "research_only":True, "play_enabled":False, "as_of":now.isoformat()}


def refresh_and_capture_ats(session, now=None):
    """Capture the exact board run shown to customers, then retain its published terms."""
    from spe.models.ats.board_cache import refresh_board, archive_days
    from spe.publishing.store import write
    from spe.publishing.game_records import retain_published_choices
    payload = refresh_board(session)
    now = as_utc(now) or datetime.now(UTC)
    result = capture_ats_predictions(session, now=now, payload=payload)
    retain_published_choices(session, payload)
    write("ats", payload, session)
    archive_days(session, payload, now=now)
    return result


def settle_ats_predictions(session: Session, now: datetime | None = None) -> dict[str, Any]:
    """Append corrected official outcomes without rewriting any frozen prediction."""
    from spe.db.models import AtsCorrection
    from spe.shadow.ats_results import result_query
    from spe.publishing.game_records import grade_game_pick, valid_price
    now = as_utc(now) or datetime.now(UTC)
    settled = corrected = voided = skipped = settled_clean = 0
    for pred, original, correction, game in result_query(session).yield_per(200):
        previous = correction or original
        result, margin = grade_game_pick(game, pred.side, pred.spread_line)
        mapped = "cover" if result == "win" else result
        if mapped == "pending" and previous is None:
            skipped += 1
            continue
        profit = None if mapped == "pending" or not valid_price(pred.price_american) else (
            american_to_decimal(pred.price_american)-1 if mapped == "cover" else -1.0 if mapped == "loss" else 0.0)
        values = dict(result=mapped, home_score=game.home_score, away_score=game.away_score,
            actual_margin=float(game.home_score-game.away_score) if margin is not None else None,
            settled_at=now, official_source="games.status" if mapped in {"void", "pending"} else "games.final_score",
            void_reason=game.status if mapped == "void" else None, flat_stake_return=profit,
            evidence={"side":pred.side, "spread_line":pred.spread_line, "grading_note":"immutable_published_line",
                "eligibility":(pred.components or {}).get("eligibility"), "cohort_version":(pred.components or {}).get("cohort_version")})
        if previous is not None:
            fields = ("result", "home_score", "away_score", "actual_margin", "flat_stake_return")
            if all(getattr(previous,key) == values[key] for key in fields):
                continue
            session.add(AtsCorrection(ats_id=pred.ats_id, **values))
            corrected += 1
        else:
            session.add(AtsSettlement(settlement_id=new_id(), ats_id=pred.ats_id, **values))
            settled += 1
        if mapped == "void":
            voided += 1
        if (pred.components or {}).get("eligibility") == "clean_prospective":
            settled_clean += 1
    session.flush()
    return {"status":"ok", "settled":settled, "corrected":corrected, "settled_clean_prospective":settled_clean,
        "voided":voided, "skipped_open":skipped, "as_of":now.isoformat(), "research_only":True, "play_enabled":False}


def ats_track_record(session: Session, league_id: str | None = None) -> dict[str, Any]:
    from spe.shadow.ats_results import result_query
    q = result_query(session)
    if league_id:
        q = q.filter(AtsPrediction.league_id == league_id)
    rows = q.all()
    by_bucket: dict[str, Any] = {}
    for pred, original, correction, game in rows:
        settle = correction or original
        if settle is None:
            continue
        comps = pred.components or {}
        eligibility = comps.get("eligibility") or "legacy_excluded"
        cohort = comps.get("cohort_version") or "legacy_pre_contract"
        key = f"{pred.league_id}|{cohort}|{eligibility}"
        bucket = by_bucket.setdefault(
            key,
            {
                "league_id": pred.league_id,
                "cohort_version": cohort,
                "eligibility": eligibility,
                "n": 0,
                "cover": 0,
                "loss": 0,
                "push": 0,
                "void": 0,
                "returns": [],
                "brier_terms": [],
                "included_in_clean_prospective_eval": eligibility == "clean_prospective",
            },
        )
        bucket["n"] += 1
        bucket[settle.result] = bucket.get(settle.result, 0) + 1
        if settle.flat_stake_return is not None and settle.result in {"cover", "loss"}:
            bucket["returns"].append(float(settle.flat_stake_return))
        if settle.result in {"cover", "loss"} and pred.p_cover is not None:
            y = 1.0 if settle.result == "cover" else 0.0
            bucket["brier_terms"].append((float(pred.p_cover) - y) ** 2)
    summary = {}
    for key, b in by_bucket.items():
        graded = b["cover"] + b["loss"]
        summary[key] = {
            "league_id": b["league_id"],
            "cohort_version": b["cohort_version"],
            "eligibility": b["eligibility"],
            "included_in_clean_prospective_eval": b["included_in_clean_prospective_eval"],
            "n": b["n"],
            "cover": b["cover"],
            "loss": b["loss"],
            "push": b["push"],
            "void": b["void"],
            "cover_rate": (b["cover"] / graded) if graded else None,
            "flat_stake_roi": (sum(b["returns"]) / len(b["returns"])) if b["returns"] else None,
            "brier": (sum(b["brier_terms"]) / len(b["brier_terms"])) if b["brier_terms"] else None,
            "research_only": True,
            "play_enabled": False,
        }
    return {
        "as_of": utcnow().isoformat(),
        "buckets": summary,
        "note": (
            "Clean prospective eval uses eligibility=clean_prospective only. "
            "Legacy freezes and consensus_research are excluded from that comparison. "
            "Prior 0.1568 claim is superseded."
        ),
        "superseded_claims": [
            {
                "claim": "NFL holdout cover Brier ≈ 0.1568",
                "status": "superseded",
                "reason": "inverted nflverse spread-sign",
            }
        ],
        "research_only": True,
        "play_enabled": False,
    }
