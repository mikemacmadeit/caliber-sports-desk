"""Read-only, outcome-blind evaluation of frozen TD decision receipts.

This module never recomputes a historical choice, changes a probability, or
promotes a model. Candidate calibration and selected-pick performance are
different reports. Prices must have been present in the original receipt.
"""
from collections import Counter, defaultdict
from datetime import UTC, datetime
import hashlib
import json
import math
import random


SCHEMA = "td_decision_receipt_v1"
MIN_INTERVAL_GAMES = 20
BOOTSTRAP_DRAWS = 1000
LANES = ("baseline_selected", "research_candidate", "recommended_bet", "most_likely", "selected")
CHAIN_FIELDS = ("base_model_sha256", "simulation_version", "simulation_config_sha256",
                "simulation_calibration_sha256", "policy_version")
INFERENCE_CHAIN_FIELDS = ("inference_policy_version", "inference_policy_sha256")


def timestamp(value):
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _inference_policy(source, error):
    """Absence means legacy/unspecified; partial or null declarations do not."""
    if not any(key in source for key in INFERENCE_CHAIN_FIELDS):
        return None
    version, digest = (source.get(key) for key in INFERENCE_CHAIN_FIELDS)
    if not isinstance(version, str) or not version.strip() or not _hash(digest):
        raise ValueError(error)
    return version, digest


def inference_chain(candidates):
    """Require one honest inference identity across the entire frozen universe.

    Fitted weights alone do not identify predictions when missing-input handling
    changes. Legacy captures without any declared inference metadata remain
    readable, but cannot be pooled with a declared inference policy.
    """
    identities = set()
    for row in candidates:
        forecast = row.get('forecast') or {}
        identity = _inference_policy(forecast, 'invalid_candidate_inference_policy')
        analysis = row.get('desk_analysis') or {}
        combination = analysis.get('combination') or {}
        diagnostics = [forecast.get('probability_inference'), analysis.get('probability_inference'),
                       combination.get('inference_diagnostics')]
        has_diagnostic = False
        while diagnostics:
            diagnostic = diagnostics.pop()
            if diagnostic is None:
                continue
            if not isinstance(diagnostic, dict):
                raise ValueError('invalid_candidate_inference_diagnostic')
            if not diagnostic:
                continue
            has_diagnostic = True
            if identity is None:
                raise ValueError('missing_candidate_inference_policy')
            if (diagnostic.get('version'), diagnostic.get('policy_sha256')) != identity:
                raise ValueError('candidate_inference_diagnostic_mismatch')
            diagnostics.extend(diagnostic.get(key) for key in ('player', 'team'))
        if identity is not None and not has_diagnostic:
            raise ValueError('missing_candidate_inference_diagnostic')
        identities.add(identity)
    if len(identities) > 1:
        raise ValueError('mixed_candidate_inference_policies')
    identity = next(iter(identities), None)
    return dict(zip(INFERENCE_CHAIN_FIELDS, identity)) if identity else {}


def _receipt_error(receipt, now, expected_model_sha256):
    if not isinstance(receipt, dict) or receipt.get("schema_version") != SCHEMA:
        return "legacy_or_unverified_receipt"
    if receipt.get("retrospective") is not False or receipt.get("prospective") is not True or receipt.get("sample_type") != "prospective":
        return "replay_or_missing_prospective_provenance"
    capture, kickoff, cutoff = (timestamp(receipt.get(k)) for k in ("captured_at", "kickoff_utc", "data_cutoff"))
    if not all((capture, kickoff, cutoff)) or not cutoff <= capture < kickoff or capture > now:
        return "invalid_pregame_timestamps"
    if not receipt.get("game_id") or receipt.get("league_id") not in {"nfl", "fbs"}:
        return "missing_game_or_league"
    observed = receipt.get("observed_game") or {}
    actual_kick = timestamp(observed.get("kickoff_utc"))
    if observed.get("data_tier") in {"demo", "alias"} or (actual_kick and capture >= actual_kick):
        return "demo_or_captured_after_actual_kickoff"
    if observed.get("league_id") and observed["league_id"] != receipt["league_id"]:
        return "game_league_mismatch"
    model = receipt.get("model_artifact_sha256")
    chain = receipt.get("probability_chain") or {}
    if not _hash(model) or chain.get("base_model_sha256") != model:
        return "missing_or_mismatched_model_hash"
    if expected_model_sha256 and model != expected_model_sha256:
        return "unexpected_model_hash"
    if any(k not in chain for k in CHAIN_FIELDS):
        return "incomplete_probability_chain"
    decision = receipt.get("decision") or {}
    policy = receipt.get("policy_version")
    if policy not in {"scoring_case_v6", "scoring_case_v7", "scoring_case_v8"} or chain.get("policy_version") != policy or decision.get("version") != policy:
        return "missing_or_mismatched_selection_policy"
    simulation = receipt.get("simulation") or {}
    if chain["simulation_version"]:
        if simulation.get("status") != "active" or simulation.get("model_artifact_sha256") != model:
            return "simulation_model_hash_mismatch"
        if simulation.get("version") != chain["simulation_version"] or not _hash(chain["simulation_config_sha256"]):
            return "simulation_chain_mismatch"
        if "simulation_config" not in receipt or sha256(receipt["simulation_config"]) != chain["simulation_config_sha256"]:
            return "simulation_config_mismatch"
        sim_cutoff = timestamp(simulation.get("information_cutoff"))
        if sim_cutoff and sim_cutoff > capture:
            return "simulation_information_after_capture"
        completed = timestamp(simulation.get("completed_at"))
        if completed and completed > capture:
            return "simulation_completed_after_capture"
    elif chain["simulation_config_sha256"] or chain["simulation_calibration_sha256"]:
        return "simulation_chain_mismatch"
    calibration = (simulation.get("calibration") or {}).get("sha256")
    if calibration != chain["simulation_calibration_sha256"]:
        return "simulation_calibration_mismatch"
    candidates = receipt.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return "empty_candidate_universe"
    try:
        candidate_inference = inference_chain(candidates)
        declared_inference = _inference_policy(chain, 'invalid_inference_probability_chain')
    except ValueError as error:
        return str(error)
    expected_inference = tuple(candidate_inference[key] for key in INFERENCE_CHAIN_FIELDS) if candidate_inference else None
    if declared_inference != expected_inference:
        return 'candidate_inference_chain_mismatch'
    seen, cutoffs = {}, []
    for row in candidates:
        if not isinstance(row, dict) or not row.get("player_id") or row["player_id"] in seen:
            return "invalid_or_duplicate_candidate"
        forecast = row.get("forecast") or {}
        probability = forecast.get("p_estimate")
        data_cutoff = timestamp(forecast.get("data_cutoff"))
        issued = timestamp(forecast.get("prediction_as_of"))
        if not finite(probability) or not 0 <= probability <= 1:
            return "invalid_candidate_probability"
        if not data_cutoff or data_cutoff > capture or (issued and issued > capture):
            return "candidate_information_after_capture"
        if forecast.get("model_artifact_sha256") != model:
            return "candidate_model_hash_mismatch"
        if row.get("retrospective") or forecast.get("retrospective"):
            return "retrospective_candidate"
        row_sim = (row.get("desk_analysis") or {}).get("simulation") or {}
        if row_sim.get("status") == "active" and row_sim.get("version") != chain["simulation_version"]:
            return "candidate_simulation_mismatch"
        cutoffs.append(data_cutoff)
        seen[row["player_id"]] = row
    if max(cutoffs) != cutoff:
        return "candidate_cutoff_envelope_mismatch"
    # A selection must reference the same frozen universe and point probability.
    for lane in LANES:
        selection = decision.get(lane)
        if selection is None:
            continue
        if not isinstance(selection, dict) or selection.get("player_id") not in seen:
            return "selection_outside_candidate_universe"
        p = selection.get("probability")
        if p is not None and (not finite(p) or abs(p - seen[selection["player_id"]]["forecast"]["p_estimate"]) > 1e-10):
            return "selection_probability_mismatch"
    if not decision.get("baseline_selected") or not decision.get("most_likely"):
        return "missing_baseline_or_forecast"
    return None


def frozen_quote(candidate, *, max_age_hours=2):
    """One-unit payouts from an actual pre-cutoff quote, never inferred odds."""
    price = candidate.get("book_price")
    cutoff = timestamp((candidate.get("forecast") or {}).get("data_cutoff"))
    captured = timestamp(candidate.get("source_timestamp"))
    source = timestamp(candidate.get("price_source_at"))
    if not finite(price) or abs(price) < 100 or not candidate.get("bookmaker"):
        return None, "missing_or_invalid_price"
    if source is None:
        return None, "missing_provider_price_timestamp"
    if not all((cutoff, captured, source)) or not source <= captured <= cutoff:
        return None, "invalid_price_timing"
    if (cutoff - source).total_seconds() > max_age_hours * 3600:
        return None, "stale_price"
    profit = price / 100 if price > 0 else 100 / abs(price)
    return {"american": price, "profit_on_win": profit, "break_even": 1 / (1 + profit)}, None


def _outcome(value):
    if not isinstance(value, dict):
        return "pending"
    status = value.get("game_status")
    if status in {"canceled", "cancelled"}:
        return "void"
    if status not in {"final", "post"}:
        return "pending"
    result = value.get("result")
    return {"scored": "win", "blank": "loss"}.get(result, result) if result in {"win", "loss", "scored", "blank", "void", "awaiting_box"} else "pending"


def _units(row):
    if row["result"] == "void":
        return 0.
    return row["quote"]["profit_on_win"] if row["result"] == "win" else -1.


def _interval(records, value, *, ratio=None):
    clusters = defaultdict(list)
    for row in records:
        clusters[row["game_id"]].append(row)
    if len(clusters) < MIN_INTERVAL_GAMES:
        return None
    groups, rng, draws = list(clusters.values()), random.Random(20261128), []
    for _ in range(BOOTSTRAP_DRAWS):
        sampled = [r for cluster in rng.choices(groups, k=len(groups)) for r in cluster]
        denominator = sum(ratio(r) for r in sampled) if ratio else len(sampled)
        if denominator:
            draws.append(sum(value(r) for r in sampled) / denominator)
    if not draws:
        return None
    draws.sort()
    return [draws[int(.025 * (len(draws)-1))], draws[int(.975 * (len(draws)-1))]]


def calibration(records):
    settled = [r for r in records if r["result"] in {"win", "loss"}]
    bins = []
    for index in range(10):
        rows = [r for r in settled if min(9, int(r["probability"] * 10)) == index]
        if rows:
            bins.append({"lower": index / 10, "upper": (index + 1) / 10, "n": len(rows),
                         "games": len({r["game_id"] for r in rows}),
                         "mean_probability": sum(r["probability"] for r in rows) / len(rows),
                         "observed_rate": sum(r["result"] == "win" for r in rows) / len(rows)})
    brier = lambda r: (r["probability"] - int(r["result"] == "win")) ** 2
    loss = lambda r: -math.log(max(1e-12, r["probability"] if r["result"] == "win" else 1 - r["probability"]))
    return {"n": len(settled), "games": len({r["game_id"] for r in settled}),
            "unsettled_or_void": len(records) - len(settled),
            "brier": sum(map(brier, settled)) / len(settled) if settled else None,
            "log_loss": sum(map(loss, settled)) / len(settled) if settled else None,
            "brier_95_game_cluster_interval": _interval(settled, brier), "bins": bins}


def betting(records):
    priced = [r for r in records if r["quote"]]
    settled = [r for r in priced if r["result"] in {"win", "loss", "void"}]
    risked = sum(r["result"] != "void" for r in settled)
    units = sum(_units(r) for r in settled)
    blocks = defaultdict(float)
    for row in settled:
        blocks[row["kickoff_utc"]] += _units(row)
    equity = peak = drawdown = 0.
    for _, change in sorted(blocks.items()):
        equity += change
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {"selections": len(records), "fresh_priced": len(priced),
            "price_exclusions": dict(Counter(r["price_error"] for r in records if r["price_error"])),
            "wins": sum(r["result"] == "win" for r in settled),
            "losses": sum(r["result"] == "loss" for r in settled),
            "voids": sum(r["result"] == "void" for r in settled),
            "pending_or_awaiting_box": sum(r["result"] not in {"win", "loss", "void"} for r in priced),
            "settled_risked_units": risked, "net_units": units, "roi": units / risked if risked else None,
            "max_drawdown_units": drawdown,
            "roi_95_game_cluster_interval": _interval(settled, _units, ratio=lambda r: int(r["result"] != "void"))}


def _price_band(row):
    if not row["quote"]:
        return "missing_or_stale"
    price = row["quote"]["american"]
    return "-200_or_shorter" if price <= -200 else "-199_to_-100" if price < 0 else "+100_to_+199" if price < 200 else "+200_to_+499" if price < 500 else "+500_or_longer"


def _groups(records, key, *, include_betting=True):
    groups = defaultdict(list)
    for row in records:
        groups[key(row)].append(row)
    return {k: {"calibration": calibration(v), **({"betting": betting(v)} if include_betting else {})}
            for k, v in sorted(groups.items())}


def chronological_calibration(records, *, enabled=False):
    """Optional candidate fit; all candidates, no selection tuning or promotion."""
    result = {"status": "not_requested" if not enabled else "insufficient_evidence", "promotion_performed": False,
              "promotion_gate_passed": False, "candidate_only": True,
              "requirements": {"minimum_games": 60, "training_player_games": 400, "heldout_player_games": 200,
                               "minimum_class_count_in_each_partition": 20}}
    if not enabled:
        return result
    settled = [r for r in records if r["result"] in {"win", "loss"}]
    games = {r["game_id"] for r in settled}
    times = sorted({r["kickoff_utc"] for r in settled})
    if len(games) < 60 or len(times) < 2:
        result["reason"] = "Too few settled games for a chronological fit and untouched held-out evaluation"
        return result
    boundary = times[min(len(times)-1, int(len(times)*.7))]
    train = [r for r in settled if r["kickoff_utc"] < boundary]
    heldout = [r for r in settled if r["kickoff_utc"] >= boundary]
    result.update(training_n=len(train), heldout_n=len(heldout), heldout_start=boundary,
                  training_games=len({r["game_id"] for r in train}), heldout_games=len({r["game_id"] for r in heldout}))
    if len(train) < 400 or len(heldout) < 200 or result["heldout_games"] < 20 or any(
        sum(r["result"] == outcome for r in partition) < 20 for partition in (train, heldout) for outcome in ("win", "loss")
    ):
        result["reason"] = "Insufficient chronological partition size, independent held-out games, or outcome classes"
        return result
    from spe.models.player_td.calibration import stable_platt
    intercept, slope = stable_platt([r["probability"] for r in train], [int(r["result"] == "win") for r in train])
    if slope < 0:
        result.update(status="rejected_candidate", reason="Negative calibration slope reverses the original forecast ordering")
        return result
    adjusted = []
    for row in heldout:
        p = min(1-1e-6, max(1e-6, row["probability"]))
        z = min(35, max(-35, intercept + slope*math.log(p/(1-p))))
        adjusted.append({**row, "probability": 1/(1+math.exp(-z)), "original_probability": row["probability"]})
    delta = lambda r: (r["probability"] - int(r["result"] == "win"))**2 - (r["original_probability"] - int(r["result"] == "win"))**2
    result.update(status="research_candidate_fitted", coefficients={"intercept": intercept, "slope": slope},
                  trained_through=max(r["kickoff_utc"] for r in train), evaluation_end=max(r["kickoff_utc"] for r in heldout),
                  heldout_original=calibration(heldout), heldout_recalibrated=calibration(adjusted),
                  heldout_brier_delta_95_game_cluster_interval=_interval(adjusted, delta),
                  reason="This split was used to evaluate a new candidate. Future independent evidence and explicit review remain required.")
    return result


def evaluate(receipts, outcomes, *, now=None, expected_model_sha256=None, fit_calibration=False):
    """Evaluate latest valid receipt per exact chain/game, chosen before outcomes.

    `outcomes` maps (game_id, player_id) to result plus actual game_status. Receipts
    must carry the immutable writer's schema/prospective markers. Those markers
    are traceability, not cryptographic proof that upstream facts were available.
    """
    now = timestamp(now) if now is not None else datetime.now(UTC)
    if now is None:
        raise ValueError("Invalid evaluation time")
    best, excluded, received = {}, Counter(), 0
    for receipt in receipts:
        received += 1
        try:
            error = _receipt_error(receipt, now, expected_model_sha256)
        except (TypeError, ValueError, KeyError, AttributeError):
            error = "malformed_receipt"
        if error:
            excluded[error] += 1
            continue
        chain = receipt["probability_chain"]
        key = (receipt["league_id"], receipt["game_id"], *(chain[k] for k in CHAIN_FIELDS),
               *(chain.get(k) for k in INFERENCE_CHAIN_FIELDS))
        rank = (timestamp(receipt["captured_at"]), sha256({k: v for k, v in receipt.items() if k != "observed_game"}))
        if key not in best or rank > best[key][0]:
            best[key] = (rank, receipt)
    groups = defaultdict(list)
    for _, receipt in best.values():
        chain = receipt["probability_chain"]
        key = (receipt["league_id"], *(chain[k] for k in CHAIN_FIELDS),
               *(chain.get(k) for k in INFERENCE_CHAIN_FIELDS))
        groups[key].append(receipt)
    reports = []
    for _, group in sorted(groups.items(), key=lambda item: repr(item[0])):
        group.sort(key=lambda r: (r["kickoff_utc"], r["game_id"]))
        all_candidates, lanes, by_game = [], defaultdict(list), {}
        for receipt in group:
            candidates = {}
            for candidate in receipt["candidates"]:
                pid = candidate["player_id"]
                quote, price_error = frozen_quote(candidate)
                row = {"game_id": receipt["game_id"], "player_id": pid,
                       "kickoff_utc": timestamp(receipt["kickoff_utc"]).isoformat(),
                       "position": candidate.get("position") or "unknown", "probability": candidate["forecast"]["p_estimate"],
                       "result": _outcome(outcomes.get((receipt["game_id"], pid))), "quote": quote, "price_error": price_error}
                candidates[pid] = row
                all_candidates.append(row)
            selected = {}
            for lane in LANES:
                selection = receipt["decision"].get(lane)
                if selection:
                    selected[lane] = candidates[selection["player_id"]]
                    lanes[lane].append(selected[lane])
            by_game[receipt["game_id"]] = selected
        paired, pair_exclusions = [], Counter()
        for gid, selections in by_game.items():
            baseline, research = selections.get("baseline_selected"), selections.get("research_candidate")
            if not baseline or not research:
                pair_exclusions["policy_pass"] += 1
            elif not baseline["quote"] or not research["quote"]:
                pair_exclusions["missing_invalid_or_stale_price"] += 1
            elif any(r["result"] not in {"win", "loss", "void"} for r in (baseline, research)):
                pair_exclusions["pending_or_awaiting_box"] += 1
            else:
                paired.append({"game_id": gid, "baseline": baseline, "research": research,
                               "difference": _units(research)-_units(baseline)})
        lane_reports = {lane: {"coverage": len(lanes[lane])/len(group), "passes": len(group)-len(lanes[lane]),
                              "calibration": calibration(lanes[lane]), "betting": betting(lanes[lane]),
                              "by_position": _groups(lanes[lane], lambda r: r["position"]),
                              "by_price": _groups(lanes[lane], _price_band)} for lane in LANES}
        settled_games = len({r["game_id"] for r in all_candidates if r["result"] in {"win", "loss"}})
        reports.append({"league": group[0]["league_id"], "probability_chain": group[0]["probability_chain"],
                        "frozen_games": len(group), "full_candidate_calibration": calibration(all_candidates),
                        "full_candidates_by_position": _groups(all_candidates, lambda r: r["position"], include_betting=False),
                        "full_candidates_by_price": _groups(all_candidates, _price_band, include_betting=False), "policies": lane_reports,
                        "paired_baseline_vs_research": {"games": len(paired), "excluded_games": dict(pair_exclusions),
                            "baseline": betting([r["baseline"] for r in paired]), "research": betting([r["research"] for r in paired]),
                            "net_units_difference": sum(r["difference"] for r in paired),
                            "mean_units_difference_95_game_cluster_interval": _interval(paired, lambda r: r["difference"]),
                            "changed_names": sum(r["baseline"]["player_id"] != r["research"]["player_id"] for r in paired)},
                        "evidence_status": "insufficient_evidence" if settled_games < MIN_INTERVAL_GAMES or len(paired) < MIN_INTERVAL_GAMES else "descriptive_evidence_review_required",
                        "calibration_candidate": chronological_calibration(all_candidates, enabled=fit_calibration),
                        "promotion_gate_passed": False})
    return {"generated_at": now.isoformat(), "schema_version": "td_decision_audit_v1", "received_receipts": received,
            "accepted_latest_receipts": len(best), "superseded_valid_receipts": received-sum(excluded.values())-len(best),
            "excluded_receipts": dict(excluded), "groups": reports, "promotion_performed": False,
            "profitability_established": False,
            "coverage_scope": "Games with a valid frozen candidate universe and named baseline/most-likely selection. Games with no eligible baseline are excluded; this is not total scheduled-game coverage.",
            "method": "Latest pregame receipt per league, game, exact model/inference/simulation/calibration/selection chain, chosen without outcomes. Legacy unspecified inference stays separate. No historical choices or prices reconstructed.",
            "limitations": ["Hypothetical flat one-unit risk per selection; void stakes returned. No actual executions, limits, slippage, fees or bankroll compounding.",
                "Policy returns describe different selection coverage. Paired comparison uses only the same games with both original fresh prices and resolved outcomes.",
                "Full-candidate calibration measures the entire frozen universe; selected-only calibration must not be presented as model-wide improvement.",
                "Intervals use 1,000 game-clustered resamples only with at least 20 games. Same-team players are not independent observations.",
                "Drawdown groups simultaneous kickoffs; it is not an intragame cash-flow or bankroll simulation.",
                "Receipt timestamps and hashes preserve traceability but do not independently authenticate every upstream source.",
                "No result from this audit promotes a model or establishes a profitable betting strategy."]}
