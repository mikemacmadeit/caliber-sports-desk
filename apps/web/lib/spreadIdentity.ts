type Spread = {
  game_id?: string; ats_side?: string | null; ats_line?: number | null;
  model_version?: string | null; prediction_at?: string | null;
};

/** Enrichment may describe only the same wager and saved prediction. */
export function matchingSpread<T extends Spread>(pick: Spread, rows: T[]): T | undefined {
  if (!pick.game_id || !pick.prediction_at || !["home", "away"].includes(pick.ats_side || "") || !Number.isFinite(pick.ats_line)) return;
  const matches = rows.filter(row => row.game_id === pick.game_id && row.ats_side === pick.ats_side && row.ats_line === pick.ats_line
    && (!pick.model_version || row.model_version === pick.model_version)
    && (!pick.prediction_at || row.prediction_at === pick.prediction_at));
  return matches.length === 1 ? matches[0] : undefined;
}
