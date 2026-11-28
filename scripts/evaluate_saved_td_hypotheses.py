"""Evaluate fixed probability hypotheses against saved pregame candidate rows.

Predictions are written before outcomes are opened. No fit, threshold search,
production write, or automatic model promotion is performed by this script.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from spe.db.base import as_utc
from spe.models.player_td.desk_combined import combined_prediction, team_vector
from spe.models.player_td.desk_opportunity import inference_features
from spe.models.player_td.decision_evaluation import frozen_quote
from audit_td_probability_quality import bucket_report, selected
from train_scorer_candidate import metrics, paired_hits, paired_brier_interval


PLAN = {
    "version": "saved_td_probability_hypotheses_v2",
    "date_timezone": "America/Chicago",
    "development": ["2026-11-14", "2026-11-21"],
    "holdout": ["2026-11-21", "2026-11-28"],
    "excluded": "All games kicking off on or after November 28; no current-day tuning.",
    "variants": ["saved_v3", "corrected_missing_v3", "frozen_v8_legacy"],
    "selection": "No tuning or winner-based model choice. Report every predeclared hypothesis separately.",
    "comparison": "One highest-probability scorer per identical saved game universe; probability scores use identical candidates.",
    "metrics": ["candidate Brier", "candidate log loss", "one-per-game scorer count and rate",
        "selected-player Brier", "predicted versus observed rates", "fixed decile calibration buckets",
        "hypothetical flat-one-unit returns on common games with original fresh quotes and verified participation"],
    "uncertainty": "Paired differences versus saved v3; resample whole games for 95% intervals (5,000 winner bootstraps, 2,000 Brier bootstraps, fixed seeds).",
    "promotion": "No automatic promotion. Probability quality, scorer accuracy, outcome provenance and sample uncertainty must all be reviewed.",
    "pre_outcome_amendment": "v2 adds hypothetical units at the user's requested metric, before reading any labels; v1 plan is retained. Variants, periods and selection rules are unchanged.",
    "units_rules": "Pick each model's highest-probability player before filtering outcomes. Compare only identical games where all three selected players have their original frozen_quote(max_age_hours=2) and recorded activity. No price fills; no absence-as-loss. 5,000 paired game resamples, fixed seed; no interval for fewer than 20 games.",
    "limits": [
        "Changing inference retrospectively is a counterfactual study, not a prospectively issued prediction.",
        "Original candidate collection timestamp must precede kickoff; model reconstruction must reproduce saved probabilities.",
        "Team feature replacement reuses player-model training centers because separate team centers are not serialized.",
        "Complete scorer lists label non-scorers as zero for probability evaluation. DNP or unknown participation is excluded from hypothetical units.",
        "Hypothetical units assume one unit risked per included pick; no actual execution, limits, fees or slippage are modeled. This does not establish a profitable strategy.",
    ],
}


def probability_variants(candidate, baseline, challenger):
    analysis = candidate.get("desk_analysis") or {}
    features = analysis.get("features") or {}
    combination = analysis.get("combination") or {}
    pid = candidate["player_id"]
    if not features or not all(k in combination for k in ("rush_lambda", "rec_lambda", "team_expected_tds", "unassigned_expected_tds")):
        raise ValueError("missing_saved_feature_or_allocation")
    if any(not isinstance(combination[k], (int, float)) or not math.isfinite(combination[k]) or combination[k] < 0
           for k in ("rush_lambda", "rec_lambda")):
        raise ValueError("invalid_saved_allocation")
    allocation = {"players": {pid: {k: combination[k] for k in ("rush_lambda", "rec_lambda")}},
        "team_expected_tds": deepcopy(combination["team_expected_tds"]),
        "unassigned_expected_tds": deepcopy(combination["unassigned_expected_tds"]),
        "pool_size": combination.get("pool_size"), "excluded_players": combination.get("excluded_players", [])}
    allocation["players"][pid]["probability"] = -math.expm1(-combination["rush_lambda"]-combination["rec_lambda"])
    legacy = combined_prediction(baseline, features, allocation, pid, missing_policy="legacy_zero_v1")
    saved = float((candidate.get("forecast") or {}).get("p_estimate", combination["probability"]))
    if not math.isfinite(saved) or not 0 < saved < 1:
        raise ValueError("invalid_saved_probability")
    if abs(saved-legacy["probability"]) > 1e-6:
        raise ValueError("saved_model_probability_does_not_reproduce")
    old_f, _ = inference_features(baseline["player_model"], features, missing_policy="legacy_zero_v1")
    new_f, diagnostics = inference_features(baseline["player_model"], features, missing_policy="training_center_missing_rich_v1")
    old_vector = team_vector(old_f, baseline.get("market_features", False), baseline.get("rich_features", False), baseline.get("situational_features", False))
    new_vector = team_vector(new_f, baseline.get("market_features", False), baseline.get("rich_features", False), baseline.get("situational_features", False))
    corrected_allocation = deepcopy(allocation)
    for kind in ("rush", "rec"):
        coef = np.asarray(baseline["team_coefficients"][kind])
        old_total = float(np.exp(np.clip(old_vector @ coef, -8, 3)))
        new_total = float(np.exp(np.clip(new_vector @ coef, -8, 3)))
        saved_total = combination["team_expected_tds"][kind]
        if not math.isclose(old_total, saved_total, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError("saved_team_allocation_does_not_reproduce")
        ratio = new_total/old_total
        corrected_allocation["team_expected_tds"][kind] *= ratio
        corrected_allocation["unassigned_expected_tds"][kind] *= ratio
        corrected_allocation["players"][pid][kind+"_lambda"] *= ratio
    p = corrected_allocation["players"][pid]
    p["probability"] = -math.expm1(-p["rush_lambda"]-p["rec_lambda"])
    corrected = combined_prediction(baseline, features, corrected_allocation, pid, missing_policy="training_center_missing_rich_v1")
    nonlinear = combined_prediction(challenger, features, allocation, pid, missing_policy="legacy_zero_v1")
    return {"saved_v3": saved, "corrected_missing_v3": corrected["probability"],
        "frozen_v8_legacy": nonlinear["probability"]}, diagnostics


def build_predictions(source, baseline, challenger, baseline_hashes):
    rows, excluded = [], Counter()
    seen = set()
    for snapshot in source.get("snapshots", source.get("rows", [])):
        payload = snapshot["payload"]
        kickoff = as_utc(payload.get("kickoff_utc"))
        captured = as_utc(payload.get("captured_at"))
        if not kickoff or not captured or captured >= kickoff:
            excluded["not_saved_before_kickoff"] += 1
            continue
        observed_game = snapshot.get("observed_game") or {}
        actual_kickoff = as_utc(observed_game.get("kickoff_utc"))
        if actual_kickoff and captured >= actual_kickoff:
            excluded["captured_after_observed_kickoff"] += 1
            continue
        updated_at = as_utc(snapshot.get("updated_at"))
        if updated_at and updated_at >= (actual_kickoff or kickoff):
            excluded["snapshot_last_saved_after_kickoff"] += 1
            continue
        if observed_game.get("data_tier") in ("demo", "alias"):
            excluded["demo_or_alias_game"] += 1
            continue
        day = kickoff.astimezone(ZoneInfo(PLAN["date_timezone"])).date().isoformat()
        if not PLAN["development"][0] <= day < PLAN["holdout"][1]:
            excluded["outside_predeclared_dates"] += 1
            continue
        gid = payload["game_id"]
        if ":fbs:" not in gid and not gid.startswith("fbs:"):
            excluded["not_fbs"] += 1
            continue
        if payload.get("model_artifact_sha256") not in baseline_hashes:
            excluded["different_or_missing_original_model_hash"] += 1
            continue
        if gid in seen:
            raise ValueError("Multiple saved snapshots for one game must be resolved without outcomes")
        seen.add(gid)
        pending = []
        failed = None
        player_ids = [c.get("player_id") for c in payload.get("candidates", [])]
        if len(set(player_ids)) != len(player_ids) or any(not p for p in player_ids):
            excluded["duplicate_or_missing_candidate_identity"] += 1
            continue
        for candidate in payload.get("candidates", []):
            forecast = candidate.get("forecast") or {}
            information_times = [as_utc(forecast.get(k)) for k in ("data_cutoff", "prediction_as_of")]
            if any(t is None or t > captured for t in information_times):
                failed = "missing_or_future_candidate_information_time"
                break
            try:
                probabilities, diagnostics = probability_variants(candidate, baseline, challenger)
            except (KeyError, TypeError, ValueError) as error:
                failed = str(error)
                break
            quote, quote_exclusion = frozen_quote(candidate)
            pending.append({"game_id": gid, "kickoff_utc": kickoff.isoformat(), "local_date": day, "captured_at": captured.isoformat(),
                "player_id": candidate["player_id"], "player_name": candidate.get("player_name"),
                "position": candidate.get("position"), "original_selected": candidate["player_id"] == payload.get("selected_player_id"),
                "book_price": candidate.get("book_price"), "price_source_at": candidate.get("price_source_at"),
                "quote": quote, "quote_exclusion": quote_exclusion,
                "missing_features": diagnostics["missing_features"], **probabilities})
        if failed:
            # Never change a game's candidate pool to the subset that reproduces.
            excluded[failed] += 1
        elif not pending:
            excluded["empty_saved_universe"] += 1
        else:
            rows.extend(pending)
    return rows, dict(excluded)


def run(source_path, outcomes_path, root, output):
    output.mkdir(parents=True, exist_ok=True)
    plan_path = output/"saved-hypotheses-plan.json"
    if plan_path.exists() and json.loads(plan_path.read_text()) != PLAN:
        raise ValueError("Predeclared design changed")
    if not plan_path.exists():
        plan_path.write_text(json.dumps(PLAN, indent=2))
    paths = {"baseline": root/"data/parquet/models/fbs_desk_combined_v3.json",
        "challenger": root/"data/parquet/models/fbs_desk_combined_v8_candidate.json"}
    models = {k: json.loads(p.read_text()) for k, p in paths.items()}
    hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}
    # Git's Windows checkout adds CRLF while the Linux deployment reads LF.
    # Accept only these exact two byte representations of the same frozen JSON.
    baseline_lf_hash = hashlib.sha256(paths["baseline"].read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    hashes["baseline_linux_lf"] = baseline_lf_hash
    source = json.loads(source_path.read_text())
    rows, excluded = build_predictions(source, models["baseline"], models["challenger"], {hashes["baseline"], baseline_lf_hash})
    body = json.dumps({"plan": PLAN, "artifact_hashes": hashes, "excluded": excluded, "rows": rows}, sort_keys=True).encode()
    predictions_path = output/"saved-hypotheses-predictions.json"
    if predictions_path.exists() and predictions_path.read_bytes() != body:
        raise ValueError("Frozen prediction file differs; use a new output directory for a new source export")
    predictions_path.write_bytes(body)
    print(json.dumps({"prediction_rows": len(rows), "games": len({r["game_id"] for r in rows}), "excluded": excluded}), flush=True)
    if outcomes_path is None:
        return
    # This is deliberately the first outcome read, after fixed predictions persist.
    outcomes = json.loads(outcomes_path.read_text())
    if "games" in outcomes:
        outcomes = outcomes["games"]
    labeled = []
    missing = set()
    for row in rows:
        outcome = outcomes.get(row["game_id"])
        if not outcome or not outcome.get("complete"):
            missing.add(row["game_id"])
            continue
        participants = outcome.get("participant_ids")
        labeled.append({**row, "label": int(row["player_id"] in outcome["scorers"]),
            "in_outcome_box": row["player_id"] in participants if participants is not None else None})
    report = {"plan": PLAN, "artifacts": hashes, "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "predictions_sha256": hashlib.sha256(body).hexdigest(), "outcomes_sha256": hashlib.sha256(outcomes_path.read_bytes()).hexdigest(),
        "excluded": excluded, "games_without_complete_labels": sorted(missing), "periods": {}, "promoted": False}
    report["source_coverage"] = {"exported_games": len(source.get("rows", source.get("snapshots", []))),
        "available_games": source.get("expected_available_games"), "source_note": source.get("source"),
        "included_games": len({r["game_id"] for r in rows}), "included_candidates": len(rows),
        "actual_local_dates": sorted({r["local_date"] for r in rows}),
        "warning": "The available export is partial; this is not a complete evaluation of the declared date range."}
    for period in ("development", "holdout"):
        start, end = PLAN[period]
        rr = [r for r in labeled if start <= r["local_date"] < end]
        if not rr:
            report["periods"][period] = {"status": "no_labeled_samples"}
            continue
        old = np.array([r["saved_v3"] for r in rr])
        variants = {}
        selections = {}
        published = [r for r in rr if r["original_selected"]]
        report.setdefault("original_published_selection", {})[period] = {
            "games_with_saved_selection": len(published), "scorers": sum(r["label"] for r in published),
            "without_recorded_activity": sum(r["in_outcome_box"] is False for r in published),
            "note": "Published selection may differ from highest probability; model comparisons below use the same declared highest-probability rule."}
        for model in PLAN["variants"]:
            p = np.array([r[model] for r in rr])
            selected_rows = {}
            for r in rr:
                if r["game_id"] not in selected_rows or (r[model], r["player_id"]) > (selected_rows[r["game_id"]][model], selected_rows[r["game_id"]]["player_id"]):
                    selected_rows[r["game_id"]] = r
            selections[model] = selected_rows
            variants[model] = {"all_candidates": metrics(rr, p), "selected_candidates": selected(rr, p),
                "calibration_buckets": bucket_report(rr, p), "paired_hits_vs_original": paired_hits(rr, p, old),
                "paired_brier_vs_original": paired_brier_interval(rr, p, old),
                "candidates_absent_from_outcome_box": sum(r["in_outcome_box"] is False for r in rr),
                "candidates_without_participant_provenance": sum(r["in_outcome_box"] is None for r in rr),
                "selected_without_recorded_activity": sum(r["in_outcome_box"] is False for r in selected_rows.values()),
                "label_interpretation": "Observed rushing/receiving scorer occurrence, not bet win/loss settlement. No recorded activity may be a void or unresolved participation."}
        report["periods"][period] = variants
        eligible, quote_exclusions, participation_exclusions = [], Counter(), Counter()
        for gid in sorted(selections["saved_v3"]):
            invalid = False
            for model in PLAN["variants"]:
                row = selections[model][gid]
                if row["quote"] is None:
                    quote_exclusions[model+":"+str(row["quote_exclusion"])] += 1
                    invalid = True
                if row["in_outcome_box"] is not True:
                    participation_exclusions[model] += 1
                    invalid = True
            if not invalid:
                eligible.append(gid)
        unit_vectors = {model: np.array([selections[model][gid]["quote"]["profit_on_win"]
            if selections[model][gid]["label"] else -1. for gid in eligible]) for model in PLAN["variants"]}
        units = {"common_games": len(eligible), "scheduled_comparison_games": len(selections["saved_v3"]),
            "excluded_games": len(selections["saved_v3"])-len(eligible),
            "quote_exclusions_by_variant": dict(quote_exclusions),
            "missing_participation_by_variant": dict(participation_exclusions),
            "variant_results": {}, "qualification": "Hypothetical one unit risk per pick; selected first, then evaluated on identical games with verified original fresh quotes and recorded activity. Not approved-bet performance."}
        for model, vector in unit_vectors.items():
            differences = vector-unit_vectors["saved_v3"]
            interval = None
            if len(eligible) >= 20:
                boot = np.random.default_rng(20261128).choice(differences, (5000, len(eligible))).mean(axis=1)
                interval = np.quantile(boot, [.025, .975]).tolist()
            units["variant_results"][model] = {"risked_units": len(eligible), "net_units": float(vector.sum()) if eligible else None,
                "scorers": sum(selections[model][gid]["label"] for gid in eligible),
                "net_units_difference_vs_saved_v3": float(differences.sum()) if eligible else None,
                "mean_units_difference_95_game_bootstrap_interval": interval,
                "interval_status": "estimated" if interval is not None else "fewer_than_20_common_games"}
        report.setdefault("hypothetical_units", {})[period] = units
    (output/"saved-hypotheses-report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report["periods"], indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--outcomes", type=Path)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.outcomes, args.root, args.output)
