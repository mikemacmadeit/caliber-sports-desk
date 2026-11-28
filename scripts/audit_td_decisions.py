"""Audit frozen TD decisions against stored outcomes; SQLite is opened read-only.

No provider calls, migrations, database writes, training-data reconstruction, or
model promotion occur. Optional calibration fits are report-only candidates.
"""
import argparse
from collections import defaultdict
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sqlite3

from spe.models.player_td.decision_evaluation import evaluate, timestamp


def _batches(values, size=400):
    values = list(values)
    for offset in range(0, len(values), size):
        yield values[offset:offset+size]


def _grade(game, player, official, stats):
    """Match stored Desk evidence semantics without importing feed/refresh code."""
    status = game.get("status")
    base = {"game_status": status, "result": "pending", "source": "missing"}
    if status in {"canceled", "cancelled"}:
        return {**base, "result": "void", "source": "game_status"}
    if status not in {"final", "post"}:
        return base  # A live TD is not a final audit outcome.
    evidence = official.get((game["game_id"], player))
    source = str(evidence.get("source") or "") if evidence else ""
    if source in {"espn.summary.participation_unconfirmed", "espn.summary.absent"}:
        return {**base, "result": "awaiting_box", "source": source}
    if source == "espn.summary.confirmed_inactive":
        return {**base, "result": "void", "source": source}
    if evidence and (source.startswith("espn.summary") or (source.startswith("espn.") and (evidence["actual"] or 0) > 0)):
        return {**base, "result": "win" if (evidence["actual"] or 0) > 0 else "loss", "source": source}
    rows = stats.get((game["game_id"], player)) or []
    if not rows:
        return {**base, "result": "awaiting_box"}
    row = max(rows, key=lambda s: (s["provider"] in {"nflverse", "cfbd"}, s.get("revision") or 0,
                                  timestamp(s.get("ingested_at")) or datetime.min.replace(tzinfo=UTC)))
    return {**base, "result": "win" if (row.get("rush_td") or 0)+(row.get("rec_td") or 0) > 0 else "loss",
            "source": row["provider"]}


def audit(database, *, now=None, expected_model_sha256=None, fit_calibration=False):
    database = Path(database).resolve(strict=True)
    receipts, games = [], {}
    with sqlite3.connect(database.as_uri()+"?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")  # One consistent read snapshot for receipts and results.
        rows = conn.execute("""SELECT key,payload FROM board_snapshots
          WHERE key LIKE 'td-decision-receipt-v1:%' OR key LIKE 'td-pregame-candidates-v1:%'""").fetchall()
        parsed, receipt_games = [], set()
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (ValueError, TypeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            immutable = row["key"].startswith("td-decision-receipt-v1:")
            parsed.append((payload, immutable))
            if immutable and payload.get("game_id"):
                receipt_games.add(payload["game_id"])
        # Never mix a mutable latest snapshot into a game's immutable history.
        receipts = [p for p, immutable in parsed if immutable or p.get("game_id") not in receipt_games]
        ids = sorted({r["game_id"] for r in receipts if r.get("game_id")})
        official, stats = {}, defaultdict(list)
        for batch in _batches(ids):
            placeholders = ",".join("?" for _ in batch)
            for row in conn.execute(f"SELECT game_id,league_id,kickoff_utc,status,data_tier FROM games WHERE game_id IN ({placeholders})", batch):
                games[row["game_id"]] = dict(row)
            for row in conn.execute(f"SELECT game_id,player_id,actual,source FROM published_stats WHERE market_id='anytime_td' AND game_id IN ({placeholders})", batch):
                official[(row["game_id"], row["player_id"])] = dict(row)
            for row in conn.execute(f"""SELECT game_id,player_id,provider,revision,ingested_at,rush_td,rec_td
              FROM player_game_stats WHERE quality_status NOT IN ('invalid','quarantined') AND game_id IN ({placeholders})""", batch):
                stats[(row["game_id"], row["player_id"])].append(dict(row))
        outcomes = {}
        for receipt in receipts:
            gid = receipt.get("game_id")
            game = games.get(gid)
            if game:
                receipt["observed_game"] = game
                for row in receipt.get("candidates") or []:
                    if isinstance(row, dict) and row.get("player_id"):
                        outcomes[(gid, row["player_id"])] = _grade(game, row["player_id"], official, stats)
            elif receipt.get("schema_version"):
                receipt["observed_game"] = {"data_tier": "alias"}  # Missing actual game cannot certify provenance.
        result = evaluate(receipts, outcomes, now=now, expected_model_sha256=expected_model_sha256,
                          fit_calibration=fit_calibration)
    result["source"] = {"database": database.name, "access": "SQLite mode=ro; PRAGMA query_only=ON; consistent read transaction",
                        "stored_receipts_and_snapshots": len(rows), "legacy_superseded_by_immutable_history": len(parsed)-len(receipts),
                        "outcome_evidence": "Final stored ESPN participation/scoring evidence, otherwise latest valid official player box; passing TDs excluded"}
    candidate = Path(__file__).resolve().parents[1]/"deploy/runtime-data/parquet/models/nfl_desk_combined_v11_candidate.json"
    if candidate.exists():
        body = candidate.read_bytes()
        artifact = json.loads(body)
        result["existing_v11_research_artifact"] = {"file": candidate.name, "sha256": hashlib.sha256(body).hexdigest(),
            "version": artifact.get("version"), "note": "Existing research artifact remains unchanged. Its own validation/promotion status is independent of this audit."}
        def gates(value, path=""):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == "promotion_gate_passed":
                        yield {"path": path+key, "value": item}
                    else:
                        yield from gates(item, path+key+".")
        result["existing_v11_research_artifact"]["stored_promotion_gates"] = list(gates(artifact))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, nargs="?", default=Path("data/caliber.db"))
    parser.add_argument("--output", type=Path, default=Path("data/release_readiness/td-decision-audit.json"))
    parser.add_argument("--expected-model-sha256", help="Optionally restrict evidence to one exact base-model artifact")
    parser.add_argument("--fit-calibration", action="store_true", help="Fit a report-only candidate only if chronological evidence gates are satisfied")
    args = parser.parse_args()
    result = audit(args.database, expected_model_sha256=args.expected_model_sha256, fit_calibration=args.fit_calibration)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "accepted_latest_receipts": result["accepted_latest_receipts"],
                      "excluded_receipts": result["excluded_receipts"], "probability_chains": len(result["groups"]),
                      "promotion_performed": False, "profitability_established": False}))
