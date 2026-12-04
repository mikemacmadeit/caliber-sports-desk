import type { AtsRow } from "@/components/AtsBoard";
import type { ParlayTicket, PropPick, SlateGame } from "@/lib/api";
import { spreadLineText } from "@/lib/calls";
import { kickoffDate } from "@/lib/format";
import type { TeamMarkInfo } from "@/lib/teams";

const ABBR_CANON: Record<string, string> = { LA: "LAR", WSH: "WAS", JAC: "JAX" };
const PLACEHOLDER = new Set(["", "tbd", "tba", "unknown"]);

/** A club name with punctuation removed. TBD is a placeholder, not a club. */
function club(value: string | null | undefined): string {
  const token = (value || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  return PLACEHOLDER.has(token) ? "" : token;
}

function gamesPlayed(record: string | null | undefined): number {
  if (!record || !record.includes("-")) return 0;
  const parts = record.split("-").map((part) => Number(part.trim()));
  if (parts.some((part) => !Number.isInteger(part))) return 0;
  return parts.reduce((sum, part) => sum + part, 0);
}

/** Null when either club is still a placeholder, so unrelated TBD games never merge. */
function matchupKey(league: string, kickoff: string, home: string, away: string): string | null {
  const left = club(home);
  const right = club(away);
  if (!left || !right || !kickoff) return null;
  const day = kickoffDate(kickoff);
  const pair = [left, right].sort().join("|");
  return `${league}:${day}:${pair}`;
}

function usefulMark(mark: TeamMarkInfo | null | undefined): boolean {
  return Boolean(mark?.nick || mark?.location || mark?.primary);
}

function canonAbbr(value: string | null | undefined): string | null | undefined {
  if (!value) return value;
  return ABBR_CANON[value.toUpperCase()] || value;
}

/** One card per kickoff. The season record stays. A complete crest fills an empty one. */
export function collapseAtsRows(rows: AtsRow[]): AtsRow[] {
  const grouped = new Map<string, AtsRow[]>();
  const loose: AtsRow[] = [];
  for (const row of rows) {
    const key = matchupKey(row.league_id, row.kickoff_utc, row.home_team, row.away_team);
    if (!key) {
      loose.push(row);
      continue;
    }
    const bucket = grouped.get(key);
    if (bucket) bucket.push(row);
    else grouped.set(key, [row]);
  }
  const kept = [...grouped.values()].map((cluster) => preferAts(cluster));
  return [...loose, ...kept].sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc));
}

function preferAts(cluster: AtsRow[]): AtsRow {
  const ranked = [...cluster].sort((a, b) => rankAts(b) - rankAts(a));
  const kept: AtsRow = { ...ranked[0] };
  for (const other of ranked.slice(1)) {
    if (!usefulMark(kept.home_mark) && usefulMark(other.home_mark)) kept.home_mark = other.home_mark;
    if (!usefulMark(kept.away_mark) && usefulMark(other.away_mark)) kept.away_mark = other.away_mark;
    kept.home_abbr = betterAbbr(kept.home_abbr, other.home_abbr);
    kept.away_abbr = betterAbbr(kept.away_abbr, other.away_abbr);
  }
  takeHalfPoint(kept, halfPointQuote(cluster));
  kept.home_abbr = canonAbbr(kept.home_abbr);
  kept.away_abbr = canonAbbr(kept.away_abbr);
  return kept;
}

function rankAts(row: AtsRow & { sample_size?: number | null }): number {
  const games = gamesPlayed(row.home_record) + gamesPlayed(row.away_record);
  const sample = typeof row.sample_size === "number" ? row.sample_size : 0;
  const provider = row.game_id.startsWith("nfl:") ? 2 : row.game_id.startsWith("espn:") ? 1 : 0;
  return games * 100 + sample + provider;
}

/** A half point next to a whole number is the quote. +2.5 stays; +2 does not replace it. */
function halfPointQuote(cluster: AtsRow[]): AtsRow | null {
  const numbered = cluster.filter((row) => row.home_handicap != null && !Number.isNaN(row.home_handicap));
  for (const row of numbered) {
    const handicap = row.home_handicap as number;
    if (!isHalf(handicap)) continue;
    if (numbered.some((other) => other !== row && isWhole(other.home_handicap as number) && Math.abs((other.home_handicap as number) - handicap) === 0.5)) {
      return row;
    }
  }
  return null;
}

function takeHalfPoint(kept: AtsRow, quote: AtsRow | null) {
  if (!quote || quote.home_handicap == null || quote.home_handicap === kept.home_handicap) return;
  const handicap = quote.home_handicap;
  kept.home_handicap = handicap;
  if (quote.home_spread_price != null) kept.home_spread_price = quote.home_spread_price;
  if (quote.away_spread_price != null) kept.away_spread_price = quote.away_spread_price;
  if (quote.sportsbook) kept.sportsbook = quote.sportsbook;
  const side = kept.ats_side === "home" || kept.ats_side === "away" ? kept.ats_side : null;
  if (!side) return;
  const line = side === "home" ? handicap : -handicap;
  kept.ats_line = line;
  const text = spreadLineText(line);
  if (kept.ats_team && text) kept.ats_pick_label = `${kept.ats_team} ${text}`;
  if (kept.pick_market === "spread" && (kept.favored_side === "home" || kept.favored_side === "away")) {
    kept.pick_line = kept.favored_side === "home" ? handicap : -handicap;
  }
}

function isHalf(value: number): boolean {
  return Math.abs(Math.abs(value) % 1 - 0.5) < 1e-6;
}

function isWhole(value: number): boolean {
  return Math.abs(value - Math.round(value)) < 1e-6;
}

function betterAbbr(current: string | null | undefined, other: string | null | undefined): string | null | undefined {
  const canon = canonAbbr(current);
  if (canon && canon !== current) return canon;
  if (!current && other) return other;
  return current;
}

function blank(value: string | null | undefined): boolean {
  const text = (value || "").trim().toLowerCase();
  return !text || text === "unknown";
}

/** One listing per kickoff. A real field and a real crest win over an empty copy. */
export function collapseSlateGames(games: SlateGame[]): SlateGame[] {
  const grouped = new Map<string, SlateGame[]>();
  const loose: SlateGame[] = [];
  for (const game of games) {
    const key = matchupKey(game.league_id, game.kickoff_utc, game.home.name, game.away.name);
    if (!key) {
      loose.push(game);
      continue;
    }
    const bucket = grouped.get(key);
    if (bucket) bucket.push(game);
    else grouped.set(key, [game]);
  }
  const kept = [...grouped.values()].map((cluster) => preferSlate(cluster));
  return [...loose, ...kept].sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc));
}

function preferSlate(cluster: SlateGame[]): SlateGame {
  const ranked = [...cluster].sort((a, b) => rankSlate(b) - rankSlate(a));
  const kept: SlateGame = {
    ...ranked[0],
    home: { ...ranked[0].home },
    away: { ...ranked[0].away },
    venue: { ...ranked[0].venue },
  };
  for (const other of ranked.slice(1)) {
    if (blank(kept.venue.surface) && !blank(other.venue.surface)) kept.venue.surface = other.venue.surface;
    if (blank(kept.venue.name) && !blank(other.venue.name)) kept.venue.name = other.venue.name;
    if (blank(kept.venue.roof_type) && !blank(other.venue.roof_type)) kept.venue.roof_type = other.venue.roof_type;
    if (!kept.weather && other.weather) kept.weather = other.weather;
    fillSide(kept, other, "home");
    fillSide(kept, other, "away");
  }
  kept.home.abbreviation = canonAbbr(kept.home.abbreviation) || kept.home.abbreviation;
  kept.away.abbreviation = canonAbbr(kept.away.abbreviation) || kept.away.abbreviation;
  return kept;
}

function fillSide(kept: SlateGame, other: SlateGame, side: "home" | "away") {
  const current = kept[side];
  const alt = other[side];
  if (!usefulMark(current.mark) && usefulMark(alt.mark)) current.mark = alt.mark;
  const canon = canonAbbr(current.abbreviation);
  if (canon && canon !== current.abbreviation) current.abbreviation = canon;
  else if (blank(current.abbreviation) && alt.abbreviation) current.abbreviation = alt.abbreviation;
}

function rankSlate(game: SlateGame): number {
  const surface = blank(game.venue.surface) ? 0 : 20;
  const name = blank(game.venue.name) ? 0 : 5;
  const marks = (usefulMark(game.home.mark) ? 10 : 0) + (usefulMark(game.away.mark) ? 10 : 0);
  const provider = game.game_id.startsWith("nfl:") ? 3 : game.game_id.startsWith("espn:") ? 1 : 0;
  return surface + name + marks + provider;
}

function spreadMatchup(leg: ParlayTicket["legs"][number]): string | null {
  if (leg.market_id !== "point_spread") return null;
  const names = [club(leg.player_name), club(leg.opponent)].filter(Boolean).sort();
  if (names.length < 2) return null;
  return names.join("|");
}

/** A ticket that bets both sides of one number is not a parlay. */
export function withoutSameGameSpreads(tickets: ParlayTicket[]): ParlayTicket[] {
  return tickets.filter((ticket) => {
    const keys = ticket.legs.map(spreadMatchup).filter((key): key is string => key != null);
    return new Set(keys).size === keys.length;
  });
}

/** Over 0.5 yards flips on a single rush or catch. That is not a call. */
export function withoutTrivialLines(picks: PropPick[]): PropPick[] {
  return picks.filter((pick) => {
    if (pick.market_id !== "rushing_yards" && pick.market_id !== "receiving_yards") return true;
    if (pick.line == null) return true;
    return pick.line >= 1.5;
  });
}
