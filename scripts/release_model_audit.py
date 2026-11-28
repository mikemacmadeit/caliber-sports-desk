"""Read-only evaluation of existing frozen ATD predictions; never trains or promotes.

SQLite is opened mode=ro, with no production credentials or external feed calls.
Latest pre-kickoff prediction per player/game/exact model version is selected
before looking at outcomes, including pending freezes. NFL/FBS stay separate.
"""
import argparse
from collections import Counter, defaultdict
from datetime import UTC, datetime
import hashlib
import json
import math
from pathlib import Path
import random
import sqlite3


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except (ValueError, TypeError):
        return None


def probability(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= 1


def evaluate(rows):
    best, excluded = {}, Counter()
    for row in rows:
        r = dict(row)
        issued, kickoff = timestamp(r.get("forecast_as_of")), timestamp(r.get("kickoff_utc"))
        if not issued or not kickoff or issued >= kickoff:
            excluded["missing_or_nonpregame_timestamp"] += 1
            continue
        if r.get("data_tier") in {"demo", "alias"} or r.get("side") != "yes":
            excluded["demo_alias_or_unsupported_side"] += 1
            continue
        try:
            components = json.loads(r.get("components") or "{}") if isinstance(r.get("components"), str) else r.get("components") or {}
        except ValueError:
            excluded["invalid_provenance"] += 1
            continue
        if not isinstance(components, dict) or components.get("retrospective") or "replay" in str(components.get("sample_type", "")).lower():
            excluded["replay_or_invalid_provenance"] += 1
            continue
        key = (r["league_id"], r["model_version_id"], r["game_id"], r["player_id"])
        rank = (issued, str(r.get("shadow_id", "")))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, r)
    groups = defaultdict(list)
    for _, row in best.values():
        groups[(row["league_id"], row["model_version_id"])].append(row)
    reports = []
    for (league, model), units in sorted(groups.items()):
        valid = [r for r in units if r.get("status") in {"final", "post"} and r.get("result") in {"win", "loss"} and probability(r.get("forecast_probability"))]
        n = len(valid)
        calibrated = []
        for low in range(0, 100, 10):
            bucket = [r for r in valid if low / 100 <= r["forecast_probability"] < (low + 10) / 100 or (low == 90 and r["forecast_probability"] == 1)]
            if bucket:
                calibrated.append({"bin": f"{low}-{low+10}%", "n": len(bucket),
                                   "mean_probability": sum(r["forecast_probability"] for r in bucket) / len(bucket),
                                   "observed_rate": sum(r["result"] == "win" for r in bucket) / len(bucket)})
        paired = [r for r in valid if probability(r.get("market_implied_raw"))]
        deltas = defaultdict(list)
        for r in paired:
            y = int(r["result"] == "win")
            deltas[r["game_id"]].append((r["forecast_probability"] - y) ** 2 - (r["market_implied_raw"] - y) ** 2)
        interval = None
        if len(deltas) >= 2:
            rng, clusters = random.Random(42), list(deltas.values())
            boot = []
            for _ in range(500):
                sampled = rng.choices(clusters, k=len(clusters))
                boot.append(sum(sum(c) for c in sampled) / sum(len(c) for c in sampled))
            boot.sort()
            interval = [boot[12], boot[487]]
        brier = sum((r["forecast_probability"] - int(r["result"] == "win")) ** 2 for r in valid) / n if n else None
        games = len({r["game_id"] for r in valid})
        reasons = []
        if n < 200 or games < 20:
            reasons.append("Insufficient settled sample: requires at least 200 player-games across 20 games")
        if interval is None or interval[1] >= 0:
            reasons.append("No clear Brier improvement over paired raw market probabilities at 95% game-clustered interval")
        reports.append({"league": league, "model_version": model, "frozen_units": len(units), "settled": n, "games": games,
                        "ungraded_or_invalid": len(units) - n, "brier": brier,
                        "log_loss": -sum(math.log(max(1e-12, r["forecast_probability"] if r["result"] == "win" else 1-r["forecast_probability"])) for r in valid) / n if n else None,
                        "calibration": calibrated, "paired_market_n": len(paired),
                        "brier_delta_95_game_bootstrap": interval, "evidence_gates_pass": not reasons, "remaining_evidence": reasons})
    return {"generated_at": datetime.now(UTC).isoformat(), "validated_play": False, "promotion_performed": False,
            "method": "Latest pregame freeze per league/exact-model/player/game, selected independently of result; final outcomes only",
            "market_baseline": "Raw implied price, not a de-vigged market; lower Brier is better; no profitability claim",
            "limitations": ["Local database only; no assertion that these versions match the deployed serving models",
                            "Stored timestamps are necessary but do not independently prove historical availability of all features",
                            "500 game-clustered bootstrap replicates; gates are screening criteria, not launch approval"],
            "deduplicated_units": len(best), "excluded_rows": dict(excluded), "models": reports}


def audit(database):
    database = Path(database).resolve()
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        rows = conn.execute("""SELECT s.shadow_id,s.league_id,s.model_version_id,s.game_id,s.player_id,
          s.forecast_as_of,s.forecast_probability,s.market_implied_raw,s.side,s.components,
          g.kickoff_utc,g.status,g.data_tier,st.result
          FROM shadow_predictions s JOIN games g ON g.game_id=s.game_id
          LEFT JOIN shadow_settlements st ON st.shadow_id=s.shadow_id
          WHERE s.market_id='anytime_td'""")
        result = evaluate(rows)
    result["source_database"] = database.name
    artifacts = []
    for path in sorted(Path("deploy/runtime-data/parquet/models").glob("*desk_opportunity*.json")):
        artifacts.append({"file": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    result["bundled_serving_artifacts"] = artifacts
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.database)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "models": len(result["models"]), "units": result["deduplicated_units"],
                      "passing_evidence_gates": sum(r["evidence_gates_pass"] for r in result["models"]), "validated_play": False}))
