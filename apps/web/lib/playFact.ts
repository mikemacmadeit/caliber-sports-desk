/** One football fact for a play. A missing number leaves the line out. */

export function firstSentence(text: string | null | undefined): string | null {
  const trimmed = (text || "").trim();
  if (!trimmed) return null;
  const match = trimmed.match(/^(.+?[.!?])(?:\s|$)/);
  return match ? match[1] : trimmed;
}

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function shown(value: number): string {
  const rounded = Math.round(value * 10) / 10;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

export type SpreadFactInput = {
  ats_team?: string | null;
  ats_side?: string | null;
  ats_line?: number | null;
  predicted_margin?: number | null;
};

/** The model's margin for the side, set against the line the book asks for. */
export function spreadFact(row: SpreadFactInput): string | null {
  const side = row.ats_side;
  const team = (row.ats_team || "").trim();
  if ((side !== "home" && side !== "away") || !team) return null;
  if (!finite(row.predicted_margin) || !finite(row.ats_line)) return null;
  const margin = side === "home" ? row.predicted_margin : -row.predicted_margin;
  const line = row.ats_line;
  const model = Math.abs(margin) < 0.05
    ? `Caliber has ${team} even in this game.`
    : margin > 0
      ? `Caliber has ${team} winning by ${shown(margin)}.`
      : `Caliber has ${team} losing by ${shown(-margin)}.`;
  const book = line < 0
    ? `The book has them laying ${shown(-line)}.`
    : line > 0
      ? `The book has them getting ${shown(line)}.`
      : "The book has them even.";
  return `${model} ${book}`;
}

export type PropFactInput = {
  projection?: number | null;
  projection_games?: number | null;
  projection_unit?: string | null;
  projection_source?: string | null;
  player_average?: number | null;
  line?: number | null;
  market_id?: string | null;
};

const UNIT: Record<string, string> = {
  receptions: "receptions",
  receiving_yards: "receiving yards",
  rushing_yards: "rushing yards",
};

/** The player's own number, set against the line. */
export function propFact(row: PropFactInput): string | null {
  if (!finite(row.line)) return null;
  const unit = (row.projection_unit || UNIT[row.market_id || ""] || "").trim();
  if (!unit) return null;
  if (finite(row.projection) && row.projection > 0) {
    const games = finite(row.projection_games) && row.projection_games > 0 && row.projection_source === "recent"
      ? ` over his last ${Math.round(row.projection_games)} ${Math.round(row.projection_games) === 1 ? "game" : "games"}`
      : "";
    return `Projects for ${shown(row.projection)} ${unit}${games}. The line is ${shown(row.line)}.`;
  }
  if (finite(row.player_average) && row.player_average > 0) {
    return `Averages ${shown(row.player_average)} ${unit}. The line is ${shown(row.line)}.`;
  }
  return null;
}

export type ScoreFactInput = {
  desk_analysis?: { scouting_report?: { customer?: { why?: string | null; matchup?: string | null } | null } | null } | null;
};

/** The scorer's workload sentence from the saved scouting report. */
export function scoreFact(row: ScoreFactInput): string | null {
  const customer = row.desk_analysis?.scouting_report?.customer;
  return firstSentence(customer?.why) || firstSentence(customer?.matchup);
}

export type PlayLink = { kind: "spread" | "prop" | "td"; date: string; player?: string | null; market?: string | null };

/** The game page opens on this play. Only identifiers travel in the address. */
export function playHref(gameId: string, play: PlayLink): string {
  const query = new URLSearchParams({ play: play.kind, date: play.date });
  if (play.player) query.set("player", play.player);
  if (play.market) query.set("market", play.market);
  return `/games/${encodeURIComponent(gameId)}?${query}`;
}

const IDENT = /^[A-Za-z0-9:_.\-]{1,80}$/;

export function cleanPlayQuery(raw: { play?: string; player?: string; market?: string; date?: string }) {
  const kind = raw.play === "spread" || raw.play === "prop" || raw.play === "td" ? raw.play : null;
  if (!kind) return null;
  const date = /^\d{4}-\d{2}-\d{2}$/.test(raw.date || "") ? (raw.date as string) : null;
  const player = raw.player && IDENT.test(raw.player) ? raw.player : null;
  const market = raw.market && IDENT.test(raw.market) ? raw.market : null;
  if (!date) return null;
  if (kind !== "spread" && !player) return null;
  if (kind === "prop" && !market) return null;
  return { kind, date, player, market };
}
