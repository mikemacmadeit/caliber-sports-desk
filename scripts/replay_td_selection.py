"""Apply the current TD selector to exported frozen inputs, without app writes.

This is a retrospective selection experiment, not a new probability forecast or
a prospective decision receipt. Only output JSON/HTML files are written.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
from html import escape
import json
from pathlib import Path

from spe.models.player_td import scoring_decision
from spe.models.player_td.decision_evaluation import betting, calibration, finite, frozen_quote, timestamp
if __package__:
    from .audit_td_decisions import _grade
else:
    from audit_td_decisions import _grade


def _digest(value):
    # Invalid numerical inputs are still fingerprinted before validation rejects
    # their entire game; they never enter forecasts or output probability fields.
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True).encode()).hexdigest()


def _snapshot_error(payload, game):
    capture, kickoff = timestamp(payload.get("captured_at")), timestamp(game.get("kickoff_utc"))
    frozen_kick = timestamp(payload.get("kickoff_utc"))
    if not capture or not kickoff or not capture < kickoff or (frozen_kick and capture >= frozen_kick):
        return "Snapshot was not demonstrably captured before kickoff"
    envelope_cutoff = timestamp(payload.get("data_cutoff"))
    if envelope_cutoff and envelope_cutoff > capture:
        return "Snapshot information cutoff exceeds its capture"
    if payload.get("retrospective") is True or "replay" in str(payload.get("sample_type", "")).lower():
        return "Source candidate universe is already a replay"
    if payload.get("game_id") and payload["game_id"] != game["game_id"]:
        return "Snapshot game does not match the exported game"
    if payload.get("league_id") and payload["league_id"] != game.get("league_id"):
        return "Snapshot league does not match the exported game"
    rows = payload.get("candidates")
    if not isinstance(rows, list) or not rows:
        return "Complete frozen candidate universe is missing"
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or not row.get("player_id") or row["player_id"] in ids:
            return "Candidate identifiers are missing or duplicated"
        ids.add(row["player_id"])
        if not row.get("player_name") or not row.get("team"):
            return "Candidate identity is incomplete"
        if row.get("game_id") and row["game_id"] != game["game_id"]:
            return "Candidate belongs to another game"
        if row.get("league_id") and row["league_id"] != game.get("league_id"):
            return "Candidate belongs to another league"
        forecast = row.get("forecast") or {}
        p = forecast.get("p_estimate")
        cutoff, issued = timestamp(forecast.get("data_cutoff")), timestamp(forecast.get("prediction_as_of"))
        if not finite(p) or not 0 <= p <= 1:
            return "Candidate probability is missing or invalid"
        if not cutoff or cutoff > capture or (issued and issued > capture):
            return "Candidate cutoff or issue time exceeds the original capture"
        model = forecast.get("model_artifact_sha256")
        if model and payload.get("model_artifact_sha256") and model != payload["model_artifact_sha256"]:
            return "Candidate model hash differs from the frozen universe"
        if row.get("retrospective") is True or forecast.get("retrospective") is True:
            return "Candidate forecast is already retrospective"
        for field in ("source_timestamp", "price_source_at"):
            value = timestamp(row.get(field))
            if value and value > cutoff:
                return "Candidate quote contains information after its forecast cutoff"
        analysis = row.get("desk_analysis") or {}
        if not isinstance(analysis, dict) or not isinstance(analysis.get("features", {}), dict):
            return "Candidate feature inputs are malformed or unavailable"
        for section in (analysis.get("current_context") or {}).values():
            if isinstance(section, dict):
                for field in ("reported_at", "observed_at"):
                    value = timestamp(section.get(field))
                    if value and value > cutoff:
                        return "Candidate context contains information after its forecast cutoff"
        simulation = analysis.get("simulation") or {}
        info, finished = timestamp(simulation.get("information_cutoff")), timestamp(simulation.get("completed_at"))
        if (info and info > cutoff) or (finished and finished > capture):
            return "Candidate simulation was not complete within the saved information boundary"
    simulation = payload.get("simulation") or {}
    finished = timestamp(simulation.get("completed_at"))
    if finished and finished > capture:
        return "Simulation completed after the original candidate capture"
    return None


def _row(candidate, game, official, stats):
    quote, error = frozen_quote(candidate)
    outcome = _grade(game, candidate["player_id"], official, stats)
    live = official.get((game["game_id"], candidate["player_id"])) or {}
    live_scored = (game.get("status") not in {"final", "post", "cancelled", "canceled"}
                   and str(live.get("source", "")).startswith("espn.") and finite(live.get("actual")) and live["actual"] > 0)
    result = outcome["result"]
    profit = None
    if quote and result in {"win", "loss", "void"}:
        profit = quote["profit_on_win"] if result == "win" else -1. if result == "loss" else 0.
    return {"game_id": game["game_id"], "player_id": candidate["player_id"], "name": candidate.get("player_name"),
            "position": candidate.get("position"), "kickoff_utc": timestamp(game["kickoff_utc"]).isoformat(),
            "probability": candidate["forecast"]["p_estimate"], "american": candidate.get("book_price"),
            "bookmaker": candidate.get("bookmaker"), "price_source_at": candidate.get("price_source_at"),
            "price_captured_at": candidate.get("source_timestamp"), "quote": quote, "price_error": error,
            "result": result, "result_source": outcome["source"], "hypothetical_net_units": profit,
            "provisional_live_result": "touchdown_observed" if live_scored else None}


def _scorer_record(rows):
    wins, losses = sum(r["result"] == "win" for r in rows), sum(r["result"] == "loss" for r in rows)
    return {"names": len(rows), "wins": wins, "losses": losses, "voids": sum(r["result"] == "void" for r in rows),
            "pending_or_unresolved": sum(r["result"] not in {"win", "loss", "void"} for r in rows),
            "provisional_live_touchdowns": sum(r.get("provisional_live_result") == "touchdown_observed" for r in rows),
            "hit_rate": wins/(wins+losses) if wins+losses else None}


def _research_row(graded, case):
    """Attach the mechanism after selection; outcome data never enters the selector."""
    return {**graded, **{key: case.get(key) for key in (
        "research_basis", "research_provisional", "research_expected_return", "evidence_tier",
        "stress_low", "stress_high", "conservative_expected_return")}, "bet_qualified": False}


def _summary(rows, full_candidates):
    baseline = [r["baseline"] for r in rows if r.get("baseline")]
    research = [r["research_candidate"] for r in rows if r.get("research_candidate")]
    forecasts = [r["forecast_fallback"] for r in rows if r.get("forecast_fallback")]
    shown = [(r["baseline"], r["displayed_selection"]) for r in rows if r.get("baseline") and r.get("displayed_selection")]
    settled_shown = [(a, b) for a, b in shown if a["result"] in {"win", "loss"} and b["result"] in {"win", "loss"}]
    published = [r for r in rows if (r.get("original_published") or {}).get("player_id")]
    compared_published = [r for r in published if r.get("displayed_selection")]
    paired, excluded = [], Counter()
    for row in rows:
        before, after = row.get("baseline"), row.get("research_candidate")
        if row.get("replay_status") != "replayed":
            excluded["missing_or_invalid_candidate_universe"] += 1
        elif before is None:
            excluded["missing_original_snapshot_selection"] += 1
        elif after is None:
            excluded["new_policy_pass"] += 1
        elif before["quote"] is None or after["quote"] is None:
            excluded["missing_stale_or_unverified_original_price"] += 1
        elif any(r["result"] not in {"win", "loss", "void"} for r in (before, after)):
            excluded["pending_or_unresolved_outcome"] += 1
        else:
            paired.append((before, after))
    research_by_basis = {}
    for basis in sorted({r.get("research_basis") or "unspecified" for r in research}):
        subset = [r for r in research if (r.get("research_basis") or "unspecified") == basis]
        matched = [(a, b) for a, b in paired if (b.get("research_basis") or "unspecified") == basis]
        research_by_basis[basis] = {"selections": len(subset), "scorer_outcomes": _scorer_record(subset),
            "calibration": calibration(subset), "hypothetical_betting": betting(subset),
            "paired_games": len(matched), "paired_net_units_difference": sum(b["hypothetical_net_units"]-a["hypothetical_net_units"] for a, b in matched) if matched else None,
            "note": "Unvalidated point-estimate research; no conservative probability range or approved betting edge." if basis == "point_estimate" else "Conservative-scenario research; still retrospective and not an approved betting record."}
    return {"scheduled_exported_games": len(rows), "replayed_games": sum(r["replay_status"] == "replayed" for r in rows),
            "unavailable_games": sum(r["replay_status"] != "replayed" for r in rows),
            "new_research_selections": len(research), "new_policy_passes": sum(r["replay_status"] == "replayed" and not r.get("research_candidate") for r in rows),
            "research_matches_most_likely": sum(bool(r.get("research_candidate")) and r["research_candidate"]["player_id"] == (r.get("most_likely") or {}).get("player_id") for r in rows),
            "forecast_fallbacks": len(forecasts), "baseline": {"calibration": calibration(baseline), "hypothetical_betting": betting(baseline)},
            "original_published_comparison": {"exported_published_names": len(published),
                "replayed_with_published_name": len(compared_published),
                "snapshot_only_baselines": sum(bool(r.get("baseline")) and not (r.get("original_published") or {}).get("player_id") for r in rows),
                "same_name_as_snapshot": sum(bool(r.get("baseline")) and r["baseline"]["player_id"] == r["original_published"]["player_id"] for r in published),
                "same_name_as_new_displayed": sum(r["displayed_selection"]["player_id"] == r["original_published"]["player_id"] for r in compared_published),
                "changed_names_from_published": sum(r["displayed_selection"]["player_id"] != r["original_published"]["player_id"] for r in compared_published),
                "capture_mismatch_count": sum(bool(r["original_published"].get("capture_differs_from_snapshot")) for r in published)},
            "model_provenance": {"per_candidate_hash_verified_games": sum(r.get("model_hash_verified") is True for r in rows),
                "envelope_hash_only_games": sum(r.get("replay_status") == "replayed" and r.get("model_hash_verified") is False
                    and bool((r.get("source_snapshot") or {}).get("model_artifact_sha256")) for r in rows)},
            "displayed_names_informational": {"same_universe_games": len(shown), "settled_same_games": len(settled_shown),
                "all_baseline": _scorer_record([a for a, _ in shown]), "all_new_displayed": _scorer_record([b for _, b in shown]),
                "paired_final_baseline": _scorer_record([a for a, _ in settled_shown]),
                "paired_final_new_displayed": _scorer_record([b for _, b in settled_shown]),
                "note": "Scorer-name comparison only, including forecast fallbacks; these hit counts are not betting returns."},
            "approved_bets": {"selections": 0, "note": "Retrospective reruns cannot issue approved bets or enter the production betting record."},
            "research": {"calibration": calibration(research), "hypothetical_betting": betting(research),
                "by_basis": research_by_basis, "mixed_mechanisms": len(research_by_basis) > 1,
                "note": "Retrospective hypotheses, not approved bets. Compare each research mechanism separately; changed names do not establish improvement."},
            "forecast_fallback_calibration": calibration(forecasts), "full_candidate_calibration": calibration(full_candidates),
            "paired": {"games": len(paired), "excluded_games": dict(excluded),
                       "baseline": betting([a for a, _ in paired]), "research": betting([b for _, b in paired]),
                       "net_units_difference": sum(b["hypothetical_net_units"]-a["hypothetical_net_units"] for a, b in paired) if paired else None,
                       "changed_names": sum(a["player_id"] != b["player_id"] for a, b in paired)}}


def replay(export, *, now=None, export_sha256=None):
    """Pure selection replay. No sessions, providers or mutable app state."""
    now = timestamp(now) if now is not None else datetime.now(UTC)
    if now is None:
        raise ValueError("Invalid report time")
    snapshots = defaultdict(list)
    for item in export.get("snapshots") or []:
        payload = item.get("payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                continue
        if isinstance(payload, dict) and payload.get("game_id") and "candidates" in payload:
            snapshots[payload["game_id"]].append({**item, "payload": payload})
    originals = {r["game_id"]: r for r in (export.get("original_card") or {}).get("rows", []) if r.get("game_id")}
    # The export query may already be scoped to anytime_td and omit market_id.
    # Explicit other markets must never be mistaken for touchdown evidence.
    official = {(r["game_id"], r["player_id"]): r for r in export.get("official") or []
                if r.get("market_id", "anytime_td") == "anytime_td"}
    stats = defaultdict(list)
    for row in export.get("stats") or []:
        if row.get("quality_status") not in {"invalid", "quarantined"}:
            stats[(row["game_id"], row["player_id"])].append(row)
    output, all_candidates = [], []
    for game in sorted(export.get("games") or [], key=lambda g: (str(g.get("kickoff_utc")), str(g.get("game_id")))):
        gid = game["game_id"]
        original = originals.get(gid) or {}
        result = {"game_id": gid, "league_id": game.get("league_id"), "away_abbr": game.get("away_abbr"),
                  "home_abbr": game.get("home_abbr"), "kickoff_utc": game.get("kickoff_utc"), "game_status": game.get("status"),
                  "replay_status": "unavailable", "original_published": {"player_id": original.get("player_id"),
                    "name": original.get("player_name"), "probability": (original.get("forecast") or {}).get("p_estimate"),
                    "american": original.get("book_price"), "prediction_as_of": (original.get("forecast") or {}).get("prediction_as_of"),
                    "display_result": original.get("result")}, "research_candidate": None, "baseline": None, "forecast_fallback": None}
        output.append(result)
        choices = snapshots.get(gid) or []
        if not choices:
            result["reason"] = "Complete frozen candidate universe is missing; public card names cannot reconstruct it"
            continue
        source = max(choices, key=lambda item: (timestamp(item["payload"].get("captured_at")) or datetime.min.replace(tzinfo=UTC), str(item.get("key"))))
        saved = source["payload"]
        result["source_snapshot"] = {"key": source.get("key"), "captured_at": saved.get("captured_at"),
                                     "model_artifact_sha256": saved.get("model_artifact_sha256"),
                                     "sha256": _digest(saved), "available_captures": len(choices)}
        try:
            error = _snapshot_error(saved, game)
        except (TypeError, ValueError, AttributeError, KeyError):
            error = "Frozen candidate inputs are malformed"
        if timestamp(export.get("exported_at")) and timestamp(saved.get("captured_at")) and timestamp(saved["captured_at"]) > timestamp(export["exported_at"]):
            error = "Snapshot capture is after the export time"
        if error or game.get("data_tier") in {"demo", "alias"}:
            result["reason"] = error or "Demo/alias games are excluded"
            continue
        rows = deepcopy(saved["candidates"])
        for row in rows:
            row.update(game_id=gid, league_id=game.get("league_id"), retrospective=True)
        before = [(r["player_id"], r["forecast"]["p_estimate"]) for r in rows]
        try:
            chosen = scoring_decision.choose(rows)
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            result["reason"] = "Saved inputs cannot run the current selector: "+type(exc).__name__
            continue
        if before != [(r["player_id"], r["forecast"]["p_estimate"]) for r in rows]:
            raise RuntimeError("The selector changed the frozen probability universe")
        candidates = {r["player_id"]: _row(r, game, official, stats) for r in rows}
        all_candidates.extend({**r, "league_id": game.get("league_id"), "model_artifact_sha256": saved.get("model_artifact_sha256")} for r in candidates.values())
        baseline_id = saved.get("selected_player_id") or ((saved.get("decision") or {}).get("selected") or {}).get("player_id")
        baseline = candidates.get(baseline_id)
        result.update(replay_status="replayed", baseline=baseline, candidate_count=len(rows), original_probabilities_unchanged=True,
                      model_hash_verified=bool(saved.get("model_artifact_sha256") and all((r.get("forecast") or {}).get("model_artifact_sha256") == saved["model_artifact_sha256"] for r in rows)))
        published_at = timestamp((original.get("forecast") or {}).get("prediction_as_of"))
        result["original_published"].update(in_frozen_universe=original.get("player_id") in candidates,
            identity_differs_from_snapshot=bool(original.get("player_id") and baseline_id and original["player_id"] != baseline_id),
            capture_differs_from_snapshot=bool(published_at and published_at != timestamp(saved.get("captured_at"))))
        if not chosen:
            result.update(selection_kind="no_eligible_scorer", policy_status="pass", reason="No frozen candidate passes current eligibility checks", dominant_blockers=["No eligible scorer"])
            continue
        decision = chosen["decision"]
        if decision.get("recommended_bet"):
            raise RuntimeError("A retrospective selection was incorrectly labeled a live recommendation")
        research = decision.get("research_candidate")
        researched = _research_row(candidates[research["player_id"]], research) if research else None
        forecast = decision.get("most_likely")
        blocked = Counter(b for c in decision.get("alternatives") or [] for b in c.get("research_blockers") or [])
        result.update(selection_kind=decision["selection_kind"], policy_status=decision["status"],
            displayed_selection=researched if research else {**candidates[chosen["player_id"]], "hypothetical_net_units": None},
            most_likely={**candidates[forecast["player_id"]], "hypothetical_net_units": None} if forecast else None,
            research_candidate=researched,
            forecast_fallback={**candidates[chosen["player_id"]], "hypothetical_net_units": None} if research is None else None,
            reason=decision.get("reason"), no_bet_reason=decision.get("no_bet_reason"),
            dominant_blockers=[{"reason": key, "candidates": count} for key, count in blocked.most_common()],
            selected_case=decision.get("selected"), comparison=decision.get("comparison"), most_likely_comparison=decision.get("most_likely_comparison"),
            research_pass=research is None, recommended_bet=None)
    groups = {}
    for league in sorted({r.get("league_id") or "unknown" for r in output}):
        groups[league] = _summary([r for r in output if (r.get("league_id") or "unknown") == league],
                                  [r for r in all_candidates if (r.get("league_id") or "unknown") == league])
    selector_source = Path(scoring_decision.__file__).read_bytes()
    return {"schema_version": "td_selection_replay_v1", "date": export.get("date"), "generated_at": now.isoformat(),
            "source_exported_at": export.get("exported_at"), "data_as_of": export.get("exported_at"),
            "input_export_sha256": export_sha256 or _digest(export),
            "selector_version": scoring_decision.VERSION, "selector_source_sha256": hashlib.sha256(selector_source).hexdigest(),
            "experiment_type": "retrospective_selection_replay", "retrospective": True, "prospective": False,
            "application_writes": False, "model_artifacts_changed": False, "promotion_performed": False,
            "summary": _summary(output, all_candidates), "by_league": groups, "games": output,
            "limitations": ["The new selector runs now on saved old inputs. This is not a prediction issued before kickoff or proof of improved betting performance.",
                "Original model probabilities, quotes and contextual inputs are unchanged. Missing evidence is not hydrated or invented.",
                "Latest captured universe is chosen before outcomes; invalid candidates reject the entire game replay rather than selectively disappearing.",
                "The baseline is the same snapshot's selected player, which can differ from the publicly displayed pick or its capture time.",
                "Research PASS is separate from the most-likely forecast fallback. Neither is a qualified live betting recommendation.",
                "College point-estimate research and conservative-scenario research are different mechanisms. Missing scenario ranges stay unknown; point estimates are not conservative bounds.",
                "A changed name is a different research choice, not proof of improvement. Research outcomes and hypothetical returns never enter the approved betting record.",
                "Units are hypothetical at verified original prices; paired totals require both prices and resolved outcomes in the same games.",
                "Live games remain pending for final metrics; unconfirmed participation and missing boxes are unresolved, and passing TDs are excluded.",
                "An envelope model hash alone does not verify every candidate's exact model. The report separately counts games whose candidate hashes are missing.",
                "Aggregates can include different original model artifacts; inspect each source hash. No new model or calibration is fitted."]}


def render_html(report):
    def cell(value):
        return escape(str(value if value is not None else "—"))
    def pick(value, missing="PASS"):
        if not value:
            return missing
        price = value.get("american")
        odds = f"{price:+g}" if finite(price) else "no odds"
        live = " (live touchdown observed; provisional)" if value.get("provisional_live_result") else ""
        return f"{value.get('name') or value['player_id']} · {value['probability']:.1%} · {odds} · {value['result']}{live}"
    rows = []
    for game in report["games"]:
        blockers = game.get("dominant_blockers") or []
        reasons = "; ".join(f"{b['reason']} ({b['candidates']})" if isinstance(b, dict) else str(b) for b in blockers[:3])
        if not reasons:
            reasons = game.get("reason", "")
        research = game.get("research_candidate")
        selected_case = game.get("selected_case") or {}
        if research:
            reasons = " ".join(filter(None, [
                (game.get("comparison") or {}).get("text") or game.get("reason"),
                (game.get("most_likely_comparison") or {}).get("text") if (game.get("most_likely_comparison") or {}).get("player_id") != (game.get("comparison") or {}).get("player_id") else None,
                "Main risk: "+selected_case["main_risk"] if selected_case.get("main_risk") else None,
                "No approved bet: "+game["no_bet_reason"] if game.get("no_bet_reason") else None]))
        basis = research.get("research_basis") if research else None
        mechanism = ("Unvalidated point-estimate research; conservative range unavailable" if basis == "point_estimate"
                     else "Conservative-scenario research; not an approved bet" if basis == "conservative_scenario"
                     else "No qualifying research choice" if not research else "Research mechanism not recorded")
        if research and research.get("research_provisional"):
            mechanism += "; availability or role confirmation pending"
        facts = ((selected_case.get("evidence") or {}).get("facts") or []) if research else []
        evidence = " ".join(f"{fact.get('text', '')} [{'; '.join(str(fact[k]) for k in ('source', 'window') if fact.get(k))}]"
                            for fact in facts[:3])
        quote = research or game.get("baseline") or {}
        price_status = "original quote verified" if quote.get("quote") else quote.get("price_error") or "No usable saved quote"
        price_note = f"{quote.get('price_source_at') or 'No provider timestamp'}; {price_status}"
        mismatch = game.get("original_published") or {}
        original_note = " · snapshot differs" if mismatch.get("identity_differs_from_snapshot") or mismatch.get("capture_differs_from_snapshot") else ""
        columns = [f"{game.get('away_abbr') or '?'} at {game.get('home_abbr') or '?'} ({game.get('league_id')})",
                   game.get("game_status"), (mismatch.get("name") or "Not exported")+original_note,
                   pick(game.get("baseline"), "Unavailable"), pick(research), pick(game.get("most_likely"), "Unavailable"),
                   mechanism+(". "+evidence if evidence else ""), price_note, reasons]
        rows.append("<tr>"+"".join("<td>"+cell(v)+"</td>" for v in columns)+"</tr>")
    summary = report["summary"]
    paired = summary["paired"]
    intro = (f"{summary['replayed_games']} of {summary['scheduled_exported_games']} exported games replayed; "
             f"{summary['unavailable_games']} missing or invalid frozen universes. "
             f"{summary['new_research_selections']} research selections; {summary['new_policy_passes']} passes. ")
    if paired["games"]:
        intro += f"Paired resolved games: {paired['games']}; research minus snapshot baseline: {paired['net_units_difference']:+.2f} hypothetical units. This retrospective difference is not proof of improvement."
    else:
        intro += "No eligible paired betting comparison."
    mechanisms = summary["research"]["by_basis"]
    if mechanisms:
        intro += " Research mechanisms: "+"; ".join(
            f"{value['selections']} {'unvalidated point-estimate' if key == 'point_estimate' else 'conservative-scenario' if key == 'conservative_scenario' else key}"
            for key, value in mechanisms.items())+". No selections count toward the approved betting record."
    published = summary["original_published_comparison"]
    intro += (f" Of {published['replayed_with_published_name']} replayed games with an exported published name, "
              f"{published['same_name_as_new_displayed']} retain that name; {published['snapshot_only_baselines']} additional baselines exist only in candidate snapshots.")
    provenance = summary["model_provenance"]
    if provenance["envelope_hash_only_games"]:
        intro += (f" {provenance['envelope_hash_only_games']} replayed games have a source-envelope model hash but no matching hash on every candidate; "
                  "per-candidate exact-model provenance is unverified.")
    names = summary["displayed_names_informational"]
    intro += (f" Informational scorer comparison on {names['settled_same_games']} final games: "
              f"baseline {names['paired_final_baseline']['wins']} hits, new displayed names {names['paired_final_new_displayed']['wins']} hits. "
              f"Data as of {report.get('data_as_of') or 'unknown'}. Unsettled live touchdowns are provisional.")
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TD selection replay</title><style>body{font:15px system-ui,sans-serif;max-width:1700px;margin:32px auto;padding:0 20px;color:#172333;background:#f8fafc}h1{font-size:28px}p,li{line-height:1.5}.notice{background:#fff4ce;padding:16px;border-left:4px solid #c38a00}.scroll{overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:13px}th,td{text-align:left;vertical-align:top;padding:12px;border:1px solid #d5dde7}th{background:#e8eef5}td{min-width:130px}code{overflow-wrap:anywhere}</style><h1>"""+cell(report["date"])+" TD selection replay</h1><p class='notice'>Retrospective research using frozen inputs. Original picks and probabilities are unchanged. No live bets are issued.</p><p>"+cell(intro)+"</p><div class='scroll'><table><thead><tr>"+"".join("<th>"+cell(h)+"</th>" for h in ["Game", "Status", "Published original", "Snapshot baseline", "Research choice (not an approved bet)", "Most likely scorer (forecast only)", "Research basis and frozen evidence", "Saved price evidence", "Main blockers / explanation"])+"</tr></thead><tbody>"+"".join(rows)+"</tbody></table></div><ul>"+"".join("<li>"+cell(v)+"</li>" for v in report["limitations"])+"</ul><p>Selector: <code>"+cell(report["selector_version"])+"</code><br>Selector SHA256: <code>"+cell(report["selector_source_sha256"])+"</code><br>Input SHA256: <code>"+cell(report["input_export_sha256"])+"</code></p></html>"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--output-prefix", type=Path, required=True)
    args = parser.parse_args()
    raw = args.export.read_bytes()
    report = replay(json.loads(raw), export_sha256=hashlib.sha256(raw).hexdigest())
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path, html_path = Path(str(args.output_prefix)+".json"), Path(str(args.output_prefix)+".html")
    json_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    html_path.write_text(render_html(report), encoding="utf-8")
    print(json.dumps({"json": str(json_path), "html": str(html_path),
                      "replayed_games": report["summary"]["replayed_games"], "research_selections": report["summary"]["new_research_selections"],
                      "paired_games": report["summary"]["paired"]["games"], "application_writes": False}))
