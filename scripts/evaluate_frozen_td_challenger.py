"""One frozen challenger on previously unopened saved November games.

The first 26 examined games are excluded by identity before prediction. This
script cannot fit a model and writes predictions before it opens outcome labels.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from threadpoolctl import threadpool_limits

from spe.models.player_td.desk_combined import logit, sigmoid
from spe.models.player_td.scorer_candidate import FEATURES, vector
from audit_td_probability_quality import selected, bucket_report
import evaluate_saved_td_hypotheses as saved_study
from train_td_quality_challenger import raw_score
from train_scorer_candidate import metrics, paired_hits, paired_brier_interval

PLAN = {
    "version": "frozen_td_quality_unopened_holdout_v1",
    "variants": ["saved_v3", "frozen_trained_challenger"],
    "model_sha256": "e13156ad72263ff5214e4dbe4bb9c6f85c174b7a781c78c1be2961596696ff4d",
    "model": "One histogram gradient booster selected at weight0.5 using Jan1-Oct14,2025 only; calibrated Oct15-31,2025.",
    "baseline_inference": "Exact original legacy_zero_v1 raw player/allocation blend, identical to training. No center correction substituted.",
    "holdout_local_dates": ["2026-11-21", "2026-11-28"], "timezone": "America/Chicago",
    "excluded": "All first26 examined games by explicit game_id; all Nov28 and later games; nonpregame or unreproducible snapshots.",
    "candidate_universe": "Every candidate in each original eligible saved snapshot; never remove losers or players absent from the result box.",
    "selection": "Highest probability per original game universe; select before outcomes, prices, participation or any result filter.",
    "metrics": ["all-candidate Brier/log loss", "one-per-game scorer count/rate", "selected-player Brier",
        "predicted versus observed rates", "fixed decile calibration", "original published selection counts",
        "paired hypothetical flat-one-unit returns on original fresh quotes with verified activity"],
    "uncertainty": "Paired game bootstrap:5000 for scorer differences,2000 for Brier,5000 for units. Fixed seeds. Units interval only for>=20 games.",
    "price_and_participation": "Reuse frozen_quote max_age_hours=2 from original saved candidate; common games require both selected quotes valid and both selected players with recorded activity. No inferred prices or absence-as-loss.",
    "promotion": "No automatic publication; no parameter or threshold changes after outcomes are read.",
    "limitations": ["Counterfactual predictions on authentic saved pregame inputs, not originally issued predictions.",
        "Remaining57 games are a new chronological follow-up after the first26 were examined; not a claim of complete all-season validation.",
        "Earlier fixedv8 failed the first14 heldout games, with7 scorers versus9 original; that result is retained in the separate previous study.",
        "Hypothetical units do not establish executable profit; no fees, limits, slippage or compounding.",
        "Scorer occurrence treats complete non-scorers as0 for probability scoring. Unverified activity is excluded from unit settlement."],
}


def apply_saved_write_metadata(rows, snapshots, metadata_path):
    """Apply the existing last-write rule, without consulting any outcome labels."""
    audit = json.loads(metadata_path.read_text())
    metadata = {}
    for item in audit["rows"]:
        gid = item["game_id"]
        if gid in metadata:
            raise ValueError("Duplicate saved-write metadata game")
        if item.get("key") != "td-pregame-candidates-v1:"+gid:
            raise ValueError("Saved-write metadata identity does not match")
        metadata[gid] = item
    source = {s["payload"]["game_id"]: s for s in snapshots}
    exclusions = {}
    for gid in sorted({r["game_id"] for r in rows}):
        item = metadata.get(gid)
        if item is None:
            exclusions[gid] = "missing_saved_write_metadata"
            continue
        snapshot = source[gid]
        payload = snapshot["payload"]
        kickoff = saved_study.as_utc((snapshot.get("observed_game") or {}).get("kickoff_utc"))
        kickoff = kickoff or saved_study.as_utc(payload.get("kickoff_utc"))
        captured = saved_study.as_utc(payload.get("captured_at"))
        if (saved_study.as_utc(item.get("captured_at")) != captured
                or saved_study.as_utc(item.get("actual_kickoff") or item.get("kickoff_utc")) != kickoff):
            raise ValueError("Saved-write metadata does not match frozen snapshot timing")
        updated = saved_study.as_utc(item.get("updated_at"))
        if updated is None:
            exclusions[gid] = "missing_saved_write_timestamp"
        elif updated >= kickoff:
            exclusions[gid] = "snapshot_last_saved_after_kickoff"
    return [r for r in rows if r["game_id"] not in exclusions], {
        "metadata_sha256": hashlib.sha256(metadata_path.read_bytes()).hexdigest(),
        "rule": "Existing pregame rule: saved-write timestamp must precede observed actual kickoff (saved kickoff fallback). Applied before reading outcomes.",
        "checked_frozen_games": len({r["game_id"] for r in rows}),
        "eligible_games": len({r["game_id"] for r in rows})-len(exclusions),
        "excluded_games": exclusions,
    }


def run(source_path, excluded_path, model_path, root, output, outcomes_path=None, saved_write_metadata=None):
    output.mkdir(parents=True, exist_ok=True)
    plan_path = output/"plan.json"
    if plan_path.exists() and json.loads(plan_path.read_text()) != PLAN:
        raise ValueError("Frozen holdout plan changed")
    if not plan_path.exists():
        plan_path.write_text(json.dumps(PLAN, indent=2))
    model_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
    if model_hash != PLAN["model_sha256"]:
        raise ValueError("Unapproved challenger weights differ from the predeclared model")
    model = joblib.load(model_path)
    if model.get("features") != FEATURES:
        raise ValueError("Frozen challenger feature order does not match inference")
    excluded_ids = {r["payload"]["game_id"] for r in json.loads(excluded_path.read_text())["rows"]}
    source = json.loads(source_path.read_text())
    original = source.get("rows", source.get("snapshots", []))
    snapshots = [r for r in original if r["payload"]["game_id"] not in excluded_ids]
    baseline_path = root/"data/parquet/models/fbs_desk_combined_v3.json"
    baseline = json.loads(baseline_path.read_text())
    baseline_hashes = {hashlib.sha256(baseline_path.read_bytes()).hexdigest(),
        hashlib.sha256(baseline_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
    # Reuse audited original-probability/team-allocation/time/price validation.
    # Passing baseline twice yields no unselected nonlinear alternative here.
    rows, excluded = saved_study.build_predictions({"rows": snapshots}, baseline, baseline, baseline_hashes)
    rows = [r for r in rows if PLAN["holdout_local_dates"][0] <= r["local_date"] < PLAN["holdout_local_dates"][1]]
    if not rows:
        raise ValueError("No previously unopened saved holdout games")
    original_candidates = {(s["payload"]["game_id"], c["player_id"]): c
        for s in snapshots for c in s["payload"].get("candidates", [])}
    matrices, raw = [], []
    for row in rows:
        c = original_candidates[(row["game_id"], row["player_id"])]
        combination = c["desk_analysis"]["combination"]
        weight = baseline["allocation_weight"]
        raw.append(float((1-weight)*logit(combination["player_probability"])+weight*logit(combination["allocation_probability"])))
        matrices.append(vector(c["desk_analysis"]["features"]))
    with threadpool_limits(limits=4):
        scores = raw_score(model, np.array(matrices), np.array(raw))
    p = sigmoid(model["calibration_intercept"]+model["calibration_slope"]*scores)
    for row, chance in zip(rows, p):
        row.pop("corrected_missing_v3", None)
        row.pop("frozen_v8_legacy", None)
        row["frozen_trained_challenger"] = float(chance)
    body = json.dumps({"plan": PLAN, "model_sha256": model_hash, "rows": rows,
        "excluded": excluded, "already_examined_game_ids": sorted(excluded_ids)}, sort_keys=True).encode()
    frozen_path = output/"frozen-predictions.json"
    if frozen_path.exists() and frozen_path.read_bytes() != body:
        raise ValueError("Previously frozen holdout predictions cannot change")
    frozen_path.write_bytes(body)
    print(json.dumps({"frozen_games": len({r["game_id"] for r in rows}), "candidate_rows": len(rows),
        "prediction_sha256": hashlib.sha256(body).hexdigest(), "model_sha256": model_hash, "excluded": excluded}), flush=True)
    frozen_games = len({r["game_id"] for r in rows})
    write_provenance = None
    if saved_write_metadata is not None:
        rows, write_provenance = apply_saved_write_metadata(rows, snapshots, saved_write_metadata)
        excluded = dict(Counter(excluded)+Counter(write_provenance["excluded_games"].values()))
    report_path = output/("report-provenance-verified.json" if saved_write_metadata is not None else "report.json")
    if outcomes_path is None:
        return
    # No outcomes have been opened before this point.
    outcomes = json.loads(outcomes_path.read_text())["games"]
    rr, unresolved = [], set()
    for row in rows:
        label = outcomes.get(row["game_id"])
        if not label or not label.get("complete"):
            unresolved.add(row["game_id"])
            continue
        participants = label.get("participant_ids")
        rr.append({**row, "label": int(row["player_id"] in label["scorers"]),
            "recorded_activity": row["player_id"] in participants if participants is not None else None})
    report = {"plan": PLAN, "model_sha256": model_hash, "predictions_sha256": hashlib.sha256(body).hexdigest(),
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "outcomes_sha256": hashlib.sha256(outcomes_path.read_bytes()).hexdigest(),
        "coverage": {"received_snapshots": len(original), "previously_examined_excluded": len(original)-len(snapshots),
            "frozen_games": frozen_games, "evaluated_games": len({r["game_id"] for r in rr}),
            "candidate_rows": len(rr), "actual_local_dates": sorted({r["local_date"] for r in rr}),
            "excluded": excluded, "unresolved_result_games": sorted(unresolved)},
        "promoted": False, "variant_results": {}}
    if write_provenance is not None:
        report["saved_write_provenance"] = write_provenance
    if not rr:
        report["status"] = "no_completed_labeled_games"
        report_path.write_text(json.dumps(report, indent=2))
        return
    selections = {}
    old = np.array([r["saved_v3"] for r in rr])
    for name in PLAN["variants"]:
        probability = np.array([r[name] for r in rr])
        picks = {}
        for row in rr:
            if row["game_id"] not in picks or (row[name], row["player_id"]) > (picks[row["game_id"]][name], picks[row["game_id"]]["player_id"]):
                picks[row["game_id"]] = row
        selections[name] = picks
        report["variant_results"][name] = {"all_candidates": metrics(rr, probability),
            "selected_candidates": selected(rr, probability), "calibration_buckets": bucket_report(rr, probability),
            "paired_hits_vs_original": paired_hits(rr, probability, old),
            "paired_brier_vs_original": paired_brier_interval(rr, probability, old),
            "selected_without_recorded_activity": sum(r["recorded_activity"] is not True for r in picks.values())}
    published = [r for r in rr if r["original_selected"]]
    report["original_published_selection"] = {"games": len(published), "scorers": sum(r["label"] for r in published),
        "without_recorded_activity": sum(r["recorded_activity"] is not True for r in published)}
    eligible, quote_exclusions, participation_exclusions = [], Counter(), Counter()
    for gid in sorted(selections["saved_v3"]):
        invalid = False
        for name in PLAN["variants"]:
            row = selections[name][gid]
            if row["quote"] is None:
                invalid = True
                quote_exclusions[name+":"+str(row["quote_exclusion"])] += 1
            if row["recorded_activity"] is not True:
                invalid = True
                participation_exclusions[name] += 1
        if not invalid:
            eligible.append(gid)
    vectors = {name: np.array([selections[name][gid]["quote"]["profit_on_win"]
        if selections[name][gid]["label"] else -1. for gid in eligible]) for name in PLAN["variants"]}
    units = {"common_games": len(eligible), "excluded_games": len(selections["saved_v3"])-len(eligible),
        "quote_exclusions": dict(quote_exclusions), "participation_exclusions": dict(participation_exclusions), "variants": {}}
    for name, values in vectors.items():
        diff = values-vectors["saved_v3"]
        interval = None
        if len(eligible) >= 20:
            bootstrap = np.random.default_rng(20261128).choice(diff, (5000, len(eligible))).mean(axis=1)
            interval = np.quantile(bootstrap, [.025, .975]).tolist()
        units["variants"][name] = {"risked_units": len(eligible), "net_units": float(values.sum()) if eligible else None,
            "scorers": sum(selections[name][gid]["label"] for gid in eligible),
            "net_units_difference_vs_original": float(diff.sum()) if eligible else None,
            "mean_units_difference_95_game_bootstrap_interval": interval,
            "interval_status": "estimated" if interval is not None else "fewer_than_20_common_games"}
    report["hypothetical_units"] = units
    report_path.write_text(json.dumps(report, indent=2))
    concise = {name: {"scorers": result["selected_candidates"]["wins"], "games": result["selected_candidates"]["games"],
        "brier": result["all_candidates"]["brier"], "log_loss": result["all_candidates"]["log_loss"],
        "paired_hits": result["paired_hits_vs_original"], "paired_brier": result["paired_brier_vs_original"]}
        for name, result in report["variant_results"].items()}
    print(json.dumps({"coverage": report["coverage"], "models": concise, "units": units}, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("source", "exclude-source", "model", "root", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--outcomes", type=Path)
    parser.add_argument("--saved-write-metadata", type=Path)
    args = parser.parse_args()
    run(args.source, args.exclude_source, args.model, args.root, args.output, args.outcomes, args.saved_write_metadata)
