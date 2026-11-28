"""Two predeclared offline TD challengers; no deployment or current-game labels.

Selection uses only the early-2025 blend interval. Later, already examined
periods are diagnostics. The saved November holdout is never read by this file.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import warnings

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

from spe.models.player_td import scorer_candidate
from spe.models.player_td.calibration import stable_platt
from spe.models.player_td.desk_combined import logit, sigmoid
from train_scorer_candidate import metrics, paired_hits, paired_brier_interval

RESIDUAL_FEATURES = ["carries", "receptions", "carry_trend", "receiving_trend",
    "carry_share", "receiving_share", "role_carries", "role_receptions",
    "role_recent_appearance_rate", "days_since_appearance", "team_implied_points",
    "defense_rush_epa", "defense_pass_epa", "pos_rb", "pos_qb", "pos_te"]
PLAN = {
    "version": "td_quality_two_family_20261128_v1",
    "created_before_remaining_saved_holdout_unblinding": True,
    "fit_before": "2025-01-01", "blend_before": "2025-10-15", "calibration_before": "2025-11-01",
    "historical_diagnostic_before": "2026-11-14",
    "families": {
        "histogram_boost": {"max_iter": 160, "learning_rate": .04, "max_leaf_nodes": 7,
            "min_samples_leaf": 120, "l2_regularization": 20., "max_bins": 63,
            "early_stopping": False, "random_state": 20261128},
        "logistic_residual": {"features": RESIDUAL_FEATURES, "l2": 100.,
            "baseline_raw_logit_offset": "fixed coefficient 1",
            "transform": "Training-only median fills, means/scales; explicit missing indicators; unpenalized intercept."},
    },
    "blend_weights": [.25, .5, .75, 1.],
    "selection": "Most one-per-game blend-period scorers, then lowest blend log loss; deterministic name and weight tie-break.",
    "calibration": "Positive-slope global Platt fitted once on Oct15-31,2025 for the single selected family/weight.",
    "no_tuning": "No labels from November 2026 saved snapshots or November 28 are read. No parameter changes after fresh holdout is opened.",
    "promotion": "No automatic publication. Freeze weights and hashes before evaluating remaining previously unopened saved November games.",
    "limits": ["Historical source revisions and candidate coverage are inherited from the cached audited dataset.",
        "2025 validation, 2026 through Nov13, and the first26 saved recent games have been examined; they cannot be claimed as fresh holdouts.",
        "All-candidate labels measure scorer occurrence; absent target boxes are not proof of sportsbook loss settlement.",
        "The previously tested v8 had fewer scorers on14 fresh Nov21 games and remains rejected; it is not omitted or renamed."],
}


def residual_matrix(x, model):
    indexes = [scorer_candidate.FEATURES.index(k) for k in RESIDUAL_FEATURES]
    values = x[:, indexes]
    missing = ~np.isfinite(values)
    values = np.where(missing, np.array(model["medians"]), values)
    standardized = (values-np.array(model["center"]))/np.array(model["scale"])
    return np.column_stack([np.ones(len(x)), standardized, missing.astype(float)])


def fit_residual(x, y, baseline_raw):
    indexes = [scorer_candidate.FEATURES.index(k) for k in RESIDUAL_FEATURES]
    values = x[:, indexes]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        medians = np.nanmedian(values, axis=0)
    medians = np.where(np.isfinite(medians), medians, 0.)
    filled = np.where(np.isfinite(values), values, medians)
    center, scale = filled.mean(axis=0), filled.std(axis=0)
    scale = np.where(scale > 1e-8, scale, 1.)
    result = {"features": RESIDUAL_FEATURES, "medians": medians.tolist(),
        "center": center.tolist(), "scale": scale.tolist()}
    z = residual_matrix(x, result)
    coef = np.zeros(z.shape[1])
    penalty = np.eye(len(coef))*PLAN["families"]["logistic_residual"]["l2"]
    penalty[0, 0] = 0.
    objective = lambda b: float(np.sum(np.logaddexp(0., baseline_raw+z@b)-y*(baseline_raw+z@b))+.5*b@penalty@b)
    for _ in range(100):
        p = sigmoid(baseline_raw+z@coef)
        gradient = z.T@(p-y)+penalty@coef
        hessian = z.T@(z*(p*(1-p))[:, None])+penalty+np.eye(len(coef))*1e-8
        step = np.linalg.solve(hessian, gradient)
        fraction, old = 1., objective(coef)
        while fraction > 1e-8 and objective(coef-fraction*step) > old:
            fraction *= .5
        coef -= fraction*step
        if np.max(np.abs(fraction*step)) < 1e-7:
            break
    if not np.isfinite(coef).all():
        raise ValueError("Nonfinite residual weights")
    result["coefficients"] = coef.tolist()
    return result


def raw_score(artifact, x, baseline_raw):
    if artifact["family"] == "histogram_boost":
        p = artifact["estimator"].predict_proba(x)[:, 1]
        score = logit(p)
    elif artifact["family"] == "logistic_residual":
        score = baseline_raw+residual_matrix(x, artifact["residual_model"])@np.array(artifact["residual_model"]["coefficients"])
    else:
        raise ValueError("Unknown frozen challenger family")
    return artifact["weight"]*score+(1-artifact["weight"])*baseline_raw


def predict_features(artifact, features, baseline_raw_logit):
    if artifact["features"] != scorer_candidate.FEATURES:
        raise ValueError("Scorer feature order changed since challenger fitting")
    x = scorer_candidate.vector(features)[None, :]
    score = raw_score(artifact, x, np.array([baseline_raw_logit]))
    return float(sigmoid(artifact["calibration_intercept"]+artifact["calibration_slope"]*score)[0])


def run(dataset, output):
    output.mkdir(parents=True, exist_ok=True)
    plan_path = output/"plan.json"
    if plan_path.exists() and json.loads(plan_path.read_text()) != PLAN:
        raise ValueError("Do not change a predeclared study after fitting")
    if not plan_path.exists():
        plan_path.write_text(json.dumps(PLAN, indent=2))
    if (output/"frozen-challenger.joblib").exists():
        raise ValueError("Never overwrite frozen challenger; use the existing artifact for evaluation")
    rows = json.loads((dataset/"rows.json").read_text())
    x = np.load(dataset/"dataset.npz")["x"]
    if x.shape != (len(rows), len(scorer_candidate.FEATURES)):
        raise ValueError("Dataset feature shape mismatch")
    times = np.array([r["kickoff_utc"] for r in rows])
    if (times >= PLAN["historical_diagnostic_before"]).any():
        raise ValueError("Dataset contains excluded recent outcomes")
    y = np.array([r["label"] for r in rows])
    raw = np.array([r["baseline_raw_logit"] for r in rows])
    old = np.array([r["baseline_probability"] for r in rows])
    masks = {"fit": times < PLAN["fit_before"],
        "blend": (times >= PLAN["fit_before"]) & (times < PLAN["blend_before"]),
        "calibration": (times >= PLAN["blend_before"]) & (times < PLAN["calibration_before"]),
        "examined_2025": (times >= PLAN["calibration_before"]) & (times < "2026-02-15"),
        "examined_2026": times >= "2026-08-01"}
    part = lambda name: [r for r, keep in zip(rows, masks[name]) if keep]
    if min(int(m.sum()) for m in masks.values()) < 100:
        raise ValueError("Insufficient chronological intervals")
    print("Fitting two predeclared families", flush=True)
    with threadpool_limits(limits=4):
        hgb = HistGradientBoostingClassifier(**PLAN["families"]["histogram_boost"])
        hgb.fit(x[masks["fit"]], y[masks["fit"]])
        residual = fit_residual(x[masks["fit"]], y[masks["fit"]], raw[masks["fit"]])
        fitted = {
            "histogram_boost": {"family": "histogram_boost", "estimator": hgb},
            "logistic_residual": {"family": "logistic_residual", "residual_model": residual},
        }
        trials = []
        for family, model in fitted.items():
            for weight in PLAN["blend_weights"]:
                a = {**model, "weight": weight}
                p = sigmoid(raw_score(a, x[masks["blend"]], raw[masks["blend"]]))
                trials.append({"family": family, "weight": weight, "metrics": metrics(part("blend"), p)})
        choice = min(trials, key=lambda trial: (-trial["metrics"]["one_per_game"]["hits"],
            trial["metrics"]["log_loss"], trial["family"], trial["weight"]))
        artifact = {**fitted[choice["family"]], "weight": choice["weight"], "features": scorer_candidate.FEATURES,
            "plan_version": PLAN["version"], "promoted": False, "research_only": True}
        calibration_score = raw_score(artifact, x[masks["calibration"]], raw[masks["calibration"]])
        a, b = stable_platt(sigmoid(calibration_score), y[masks["calibration"]])
        if b <= 0:
            raise ValueError("Selected family failed positive monotone calibration; do not swap families")
        artifact.update(calibration_intercept=a, calibration_slope=b)
        # Freeze the complete selected pipeline before any later evaluation.
        model_path = output/"frozen-challenger.joblib"
        joblib.dump(artifact, model_path)
        manifest = {"frozen_at": datetime.now(UTC).isoformat(), "plan": PLAN,
            "choice": choice, "trials": trials, "calibration": {"intercept": a, "slope": b},
            "dataset_sha256": hashlib.sha256((dataset/"dataset.npz").read_bytes()).hexdigest(),
            "rows_sha256": hashlib.sha256((dataset/"rows.json").read_bytes()).hexdigest(),
            "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
            "samples": {name: int(mask.sum()) for name, mask in masks.items()}, "promoted": False}
        (output/"frozen-manifest.json").write_text(json.dumps(manifest, indent=2))
        print(json.dumps({"frozen": str(model_path), "sha256": manifest["model_sha256"], "choice": choice}), flush=True)
        p = sigmoid(a+b*raw_score(artifact, x, raw))
        restored = joblib.load(model_path)
        restored_p = sigmoid(a+b*raw_score(restored, x, raw))
        if not np.allclose(p, restored_p, atol=1e-12, rtol=0):
            raise ValueError("Frozen serialization changed predictions")
        report = {"manifest": manifest, "examined_diagnostics": {}, "maximum_serialization_error": float(np.max(np.abs(p-restored_p)))}
        for period in ("examined_2025", "examined_2026"):
            mask = masks[period]
            rr = part(period)
            report["examined_diagnostics"][period] = {"candidate": metrics(rr, p[mask]),
                "baseline": metrics(rr, old[mask]), "paired_hits": paired_hits(rr, p[mask], old[mask]),
                "paired_brier": paired_brier_interval(rr, p[mask], old[mask])}
        (output/"examined-diagnostics.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report["examined_diagnostics"], indent=2), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.dataset, args.output)
