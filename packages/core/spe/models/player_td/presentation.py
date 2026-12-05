"""Trim internal feature matrices from customer cards without changing saved predictions."""
from spe.publishing.bookmark_identity import bookmark_fields, unambiguous_aliases


def _public_candidate(candidate):
    kept = {k: v for k, v in candidate.items() if k not in {"eligibility_inputs", "features", "scoring_paths", "research_rank", "football_case"}}
    research = candidate.get("research") or {}
    kept["research"] = {k: research[k] for k in ("opponent_games", "quarterback", "opponent") if k in research}
    case = candidate.get("football_case") or {}
    if case:
        kept["football_case"] = {"supported": bool(case.get("supported")), "reasons": case.get("reasons") or [],
            "cautions": case.get("cautions") or [], "missing": case.get("missing") or [],
            "evidence_tier": case.get("evidence_tier"), "measured_games": case.get("measured_games")}
    rank = candidate.get("research_rank") or {}
    kept["research_rank"] = {"advantages": rank.get("advantages") or [], "supported": bool(rank.get("supported")),
        "scoring_area_opportunities": rank.get("scoring_area_opportunities")}
    return kept


def card_payload(payload):
    result = dict(payload)
    result["rows"] = []
    aliases = unambiguous_aliases([{**row, "market_id": "anytime_td", "side": "yes", "line": None}
                                  for row in payload.get("rows", [])])
    for original in payload.get("rows", []):
        row = {**original, **bookmark_fields(original, touchdown=True)}
        row["legacy_selection_ids"] = aliases.get(row.get("selection_id"), [])
        analysis = original.get("desk_analysis") or {}
        row["desk_analysis"] = {k: analysis[k] for k in (
            "scouting_report", "reasons", "risks", "sources", "evidence_timing",
            "combination_status", "situational_features_active",
        ) if k in analysis}
        report = analysis.get("scouting_report") or {}
        if report:
            row["desk_analysis"]["scouting_report"] = {"customer": report.get("customer")}
        context = analysis.get("current_context") or {}
        if context.get("weather"):
            row["desk_analysis"]["current_context"] = {"weather": context["weather"]}
        row["decision"] = {k: v for k, v in (original.get("decision") or {}).items()
                           if k not in {"alternatives", "selected", "most_likely", "value_candidate",
                                        "recommended_bet", "research_candidate", "runner_up", "baseline_selected"}}
        decision = original.get("decision") or {}
        for lane in ("most_likely", "value_candidate", "selected", "recommended_bet", "research_candidate", "runner_up", "baseline_selected"):
            candidate = decision.get(lane)
            if candidate:
                row["decision"][lane] = _public_candidate(candidate)
            elif lane in decision:
                row["decision"][lane] = None
        row["decision"]["alternatives"] = [_public_candidate(c) for c in decision.get("alternatives", [])]
        result["rows"].append(row)
    return result
