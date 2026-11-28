"""Reproduce fixed FBS models on prior-only candidates; no model publication.

This study deliberately labels old, previously examined seasons as retrospective.
It does not read November 28 outcomes, tune thresholds, or modify live artifacts.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np

from spe.models.player_td import scorer_candidate as scorer
from spe.models.player_td.calibration import stable_platt
from spe.models.player_td.desk_combined import logit, sigmoid
import train_scorer_candidate as prior


PLAN = {
    "purpose": "Audit full pregame candidate probability calibration and frozen nonlinear challenger.",
    "data_cutoff_exclusive": "2026-11-14",
    "calibration_start": "2025-10-15",
    "calibration_end": "2025-11-01",
    "validation_start": "2025-11-01",
    "validation_end": "2026-02-15",
    "replay_start": "2026-08-01",
    "models": ["frozen_v3", "frozen_v8", "v3_pool_recalibration"],
    "candidate_calibration": "Fit global monotone Platt recalibration of frozen v3 on calibration period only; no ranking changes.",
    "no_tuning": "No November 28 data read. No fitting, parameter selection or promotion using validation/replay results.",
    "limitations": [
        "All old historical evaluation periods have already been examined; this is not untouched prospective validation.",
        "Historical game-day active lists and verified executable prop prices are absent; no betting ROI claims.",
        "Revised historical sources reconstructed under six-hour box and 48-hour PBP availability assumptions.",
        "Candidates use only prior same-team appearances; missing target boxes are treated as no TD after complete scorer reconciliation.",
    ],
}


def bucket_report(rows, probabilities):
    result = []
    y = np.array([r["label"] for r in rows])
    for low, high in zip([0., .1, .2, .3, .4, .5, .6, .7, .8, .9], [.1, .2, .3, .4, .5, .6, .7, .8, .9, 1.00001]):
        mask = (probabilities >= low) & (probabilities < high)
        if mask.any():
            result.append({"low": low, "high": min(high, 1.), "count": int(mask.sum()),
                "predicted": float(probabilities[mask].mean()), "actual": float(y[mask].mean())})
    return result


def selected(rows, probabilities):
    picks = {}
    for r, p in zip(rows, probabilities):
        key = (float(p), r["player_id"])
        if r["game_id"] not in picks or key > picks[r["game_id"]][0]:
            picks[r["game_id"]] = (key, r)
    rr = [picks[g][1] for g in sorted(picks)]
    pp = np.array([picks[g][0][0] for g in sorted(picks)])
    yy = np.array([r["label"] for r in rr])
    return {"games": len(rr), "wins": int(yy.sum()), "hit_rate": float(yy.mean()),
        "mean_probability": float(pp.mean()), "brier": float(((pp-yy)**2).mean()),
        "calibration_buckets": bucket_report(rr, pp)}


def run(root: Path, output: Path, reuse: bool = False):
    output.mkdir(parents=True, exist_ok=True)
    plan_path = output / "probability-plan.json"
    if plan_path.exists() and json.loads(plan_path.read_text()) != PLAN:
        raise ValueError("Existing study plan cannot be changed after evaluation")
    if not plan_path.exists():
        plan_path.write_text(json.dumps(PLAN, indent=2))
    baseline_path = root / "data/parquet/models/fbs_desk_combined_v3.json"
    challenger_path = root / "data/parquet/models/fbs_desk_combined_v8_candidate.json"
    baseline = json.loads(baseline_path.read_text())
    challenger = json.loads(challenger_path.read_text())
    dataset_dir = output / "candidate-dataset"
    dataset_dir.mkdir(exist_ok=True)
    if reuse:
        rows = json.loads((dataset_dir / "rows.json").read_text())
        x = np.load(dataset_dir / "dataset.npz")["x"]
        audit = json.loads((dataset_dir / "dataset-audit.json").read_text())
    else:
        # Explicit reconstruction for historical training only. Serving continues
        # to require original information timestamps and cannot use this bypass.
        prior.HISTORY_SQL = prior.HISTORY_SQL.replace(":reconstructed", "1").replace(":information_cutoff", "'2026-11-14'")
        original_allocator = prior.AllocationHistory
        original_prediction = prior.combined_prediction
        class LegacyAllocationHistory(original_allocator):
            def allocate(self, *args, **kwargs):
                return super().allocate(*args, **kwargs, missing_policy="legacy_zero_v1")
        prior.AllocationHistory = LegacyAllocationHistory
        prior.combined_prediction = lambda *args, **kwargs: original_prediction(*args, **kwargs, missing_policy="legacy_zero_v1")
        rows, x, audit = prior.build_dataset(root / "data/caliber.db", dataset_dir, baseline)
    assert all(r["kickoff_utc"] < PLAN["data_cutoff_exclusive"] for r in rows)
    old = np.array([r["baseline_probability"] for r in rows])
    raw = np.array([r["baseline_raw_logit"] for r in rows])
    print("Computing frozen challenger predictions", flush=True)
    new = []
    for vector, raw_logit in zip(x, raw):
        f = {k: (float(v) if np.isfinite(v) else None) for k, v in zip(scorer.FEATURES, vector)}
        f["context_game_total"] = f["market_game_total"]
        new.append(scorer.predict(challenger["scorer_model"], f, raw_logit))
    new = np.array(new)
    times = np.array([r["kickoff_utc"] for r in rows])
    labels = np.array([r["label"] for r in rows])
    cal = (times >= PLAN["calibration_start"]) & (times < PLAN["calibration_end"])
    a, b = stable_platt(old[cal], labels[cal])
    if b <= 0:
        raise ValueError("Monotone recalibration required")
    recal = sigmoid(a + b*logit(old))
    predictions = {"frozen_v3": old, "frozen_v8": new, "v3_pool_recalibration": recal}
    masks = {
        "examined_2025_validation": (times >= PLAN["validation_start"]) & (times < PLAN["validation_end"]),
        "examined_2026_replay": times >= PLAN["replay_start"],
    }
    report = {"plan": PLAN, "dataset": audit,
        "artifact_hashes": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (baseline_path, challenger_path)},
        "pool_recalibration": {"intercept": a, "slope": b, "samples": int(cal.sum())},
        "periods": {}, "promoted": False, "production_artifacts_changed": False}
    exported = []
    for name, mask in masks.items():
        rr = [r for r, keep in zip(rows, mask) if keep]
        report["periods"][name] = {}
        for model, p in predictions.items():
            pp = p[mask]
            report["periods"][name][model] = {"all_candidates": prior.metrics(rr, pp),
                "selected_candidates": selected(rr, pp), "calibration_buckets": bucket_report(rr, pp),
                "paired_hits_vs_v3": prior.paired_hits(rr, pp, old[mask]),
                "paired_brier_vs_v3": prior.paired_brier_interval(rr, pp, old[mask])}
        for index in np.flatnonzero(mask):
            exported.append({**rows[index], **{k: float(p[index]) for k, p in predictions.items()}})
    (output / "probability-report.json").write_text(json.dumps(report, indent=2))
    (output / "probability-predictions.json").write_text(json.dumps(exported))
    print(json.dumps({k: {m: {"all": v["all_candidates"], "selected": {kk: vv for kk, vv in v["selected_candidates"].items() if kk != "calibration_buckets"}} for m, v in values.items()} for k, values in report["periods"].items()}, indent=2), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reuse-dataset", action="store_true")
    args = parser.parse_args()
    run(args.root, args.output, args.reuse_dataset)
