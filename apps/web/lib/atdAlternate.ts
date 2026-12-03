import type { PropRow, TdCustomerExplanation, TdDecisionCandidate } from "@/lib/api";

/** Finished games keep the saved name. An open game follows the scoring-role rule. */
export function withScoringRole(row: PropRow): PropRow {
  if (closed(row) || !row.decision?.alternatives?.length) return row;
  const decision = row.decision;
  const main = decision.most_likely;
  const roles = decision.alternatives.filter((candidate) => candidate.football_case?.supported);
  if (main?.football_case?.supported === false && roles.length) {
    const better = [...roles].sort(byChance)[0];
    const second = roles.filter((candidate) => candidate.player_id !== better.player_id).sort(byRole)[0];
    return {
      ...row,
      player_name: better.name,
      position: better.position || row.position,
      book_price: better.american,
      bookmaker: better.bookmaker || row.bookmaker,
      forecast: { ...row.forecast, p_estimate: better.probability },
      desk_analysis: withReason(row, roleCopy(better, row.player_name)),
      decision: {
        ...decision,
        most_likely: better,
        selected: better,
        value_candidate: second ? shownAlternate(second, better, main) : null,
        alternative_status: second ? (second.price_supported ? "qualified" : "research_only") : "no_supported_alternative",
        alternative_note: second
          ? "The alternate has a measured scoring-area role. Closer chances count more than a larger pile of red-zone targets."
          : `${row.player_name} stays off the card. His chance does not come from goal-line or red-zone work.`,
      },
    };
  }
  return withScoringRoleAlternate(row);
}

/** A saved card keeps its graded alternate. An open game uses a real scoring-area role. */
export function withScoringRoleAlternate(row: PropRow): PropRow {
  const decision = row.decision;
  const current = decision?.value_candidate;
  if (!decision || !decision.most_likely || closed(row)) return row;
  if (current && current.player_id !== row.player_id && current.football_case?.supported !== false && !decision.alternatives.some((candidate) => candidate.football_case)) {
    return row;
  }
  const main = decision.most_likely;
  const role = decision.alternatives
    .filter((candidate) => candidate.player_id !== row.player_id && candidate.player_id !== main?.player_id && candidate.football_case?.supported)
    .sort(byRole)[0];
  if (!role) {
    if (current?.football_case?.supported !== false) return row;
    return {
      ...row,
      decision: {
        ...decision,
        value_candidate: null,
        alternative_status: "no_supported_alternative",
        alternative_note: "No second name. Nobody else has a measured goal-line or red-zone role.",
      },
    };
  }
  if (current?.player_id === role.player_id && current.football_case?.supported) return row;
  const value = shownAlternate(role, main, current || main);
  const report = row.desk_analysis?.scouting_report;
  const comparison = report?.customer?.comparison;
  const customer = comparison?.heading.includes(current?.name || "") && report?.customer
    ? {
        ...report.customer,
        comparison: {
          heading: `Why ${row.player_name} over ${role.name}?`,
          text: `${role.name} is the alternate because he has a measured scoring-area role. ${current?.name || "The other player"} stays off that spot: his chance does not come from goal-line or red-zone work.`,
        },
      }
    : report?.customer;
  return {
    ...row,
    decision: {
      ...decision,
      value_candidate: value,
      alternative_status: value.price_supported ? "qualified" : "research_only",
      alternative_note: "The alternate has a measured scoring-area role. A higher chance from ordinary touches is not used.",
    },
    desk_analysis: report ? { ...row.desk_analysis, scouting_report: { ...report, customer } } : row.desk_analysis,
  };
}

function closed(row: PropRow): boolean {
  if (row.result === "scored" || row.result === "blank" || row.result === "void") return true;
  const status = row.game_status || "";
  return status === "final" || status === "post" || status === "in_progress";
}

function byChance(a: TdDecisionCandidate, b: TdDecisionCandidate): number {
  return b.probability - a.probability || a.player_id.localeCompare(b.player_id);
}

function byRole(a: TdDecisionCandidate, b: TdDecisionCandidate): number {
  return (b.research_rank?.scoring_area_opportunities ?? 0) - (a.research_rank?.scoring_area_opportunities ?? 0)
    || b.probability - a.probability
    || a.player_id.localeCompare(b.player_id);
}

function shownAlternate(pick: TdDecisionCandidate, leader: TdDecisionCandidate, replaced: TdDecisionCandidate): TdDecisionCandidate {
  return {
    ...pick,
    research_selected: true,
    customer: pick.customer ?? alternateCopy(pick, leader, replaced),
  };
}

function withReason(row: PropRow, customer: TdCustomerExplanation): PropRow["desk_analysis"] {
  const report = row.desk_analysis?.scouting_report;
  if (!row.desk_analysis || !report) return row.desk_analysis;
  return {
    ...row.desk_analysis,
    scouting_report: { ...report, customer },
  };
}

function roleCopy(pick: TdDecisionCandidate, replaced: string): TdCustomerExplanation {
  const reasons = pick.football_case?.reasons ?? [];
  const scoring = reasons.find((reason) => reason.kind === "scoring_area")?.text;
  const texts = reasons.map((reason) => reason.text).filter(Boolean);
  const chance = Math.round(pick.probability * 100);
  return {
    version: "customer_td_v1",
    label: "Our touchdown pick",
    chance: `We estimate a ${chance}% chance of a touchdown.`,
    why: scoring || texts[0] || "He has a measured role close to the end zone.",
    matchup: texts.find((text) => text !== scoring) || "The case is his goal-line or red-zone work.",
    caution: `${replaced} is not the pick. That chance does not come from goal-line or red-zone work.`,
    price: pick.american != null
      ? `Saved price ${pick.american > 0 ? "+" : ""}${pick.american}. The price is checked separately from the role.`
      : "We do not have a usable saved price for this player.",
    evidence: texts,
    comparison: null,
    research_note: "These estimates are still being tested; better results have not yet been demonstrated.",
  };
}

function alternateCopy(pick: TdDecisionCandidate, leader: TdDecisionCandidate, replaced: TdDecisionCandidate): TdCustomerExplanation {
  const reasons = pick.football_case?.reasons ?? [];
  const scoring = reasons.find((reason) => reason.kind === "scoring_area")?.text;
  const texts = reasons.map((reason) => reason.text).filter(Boolean);
  const chance = Math.round(pick.probability * 100);
  const price = pick.american != null && pick.break_even != null
    ? `The saved price needs ${Math.round(pick.break_even * 100)}% to break even; our estimate is ${chance}%. We have not established that this price is worth betting.`
    : "We do not have a usable saved price to judge whether this player is worth betting.";
  return {
    version: "customer_td_v1",
    label: "Alternate pick",
    chance: `We estimate a ${chance}% chance of a touchdown.`,
    why: scoring || texts[0] || "He has a measured role close to the end zone.",
    matchup: texts.find((text) => text !== scoring) || "The case is his scoring-area role, not his total touches.",
    caution: `${leader.name} remains the more likely scorer at ${Math.round(leader.probability * 100)}%. ${replaced.name} is not the alternate because that chance does not come from goal-line or red-zone work.`,
    price,
    evidence: texts,
    comparison: {
      heading: `Why ${pick.name} over ${replaced.name}?`,
      text: `${replaced.name} is estimated at ${Math.round(replaced.probability * 100)}%. ${pick.name} is the alternate because the closer scoring chances are his.`,
    },
    research_note: "These estimates are still being tested; better results have not yet been demonstrated.",
  };
}
