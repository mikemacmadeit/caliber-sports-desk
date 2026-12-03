import type { AtsRow } from "@/components/AtsBoard";
import type { QualifiedPrice } from "@/components/QualifiedBoard";
import type { PropDeskCall } from "@/components/PropDesk";
import type { ParlayLeg, ParlayTicket, PropRow } from "@/lib/api";

const PROP_MIN = 0.3;
const PROP_MAX = 0.66;
const SIDE_MIN = 0.18;
const SIDE_MAX = 0.75;
const MAX_GAP = 2.75;
const ABBR: Record<string, string> = { LA: "LAR", WSH: "WAS", JAC: "JAX" };

type Priced = AtsRow & {
  ats_probability?: number | null;
  p_home_cover?: number | null;
  p_away_cover?: number | null;
  p_home_win?: number | null;
  p_away_win?: number | null;
};

export function gameParlays(input: {
  spreads?: Priced[] | null;
  props?: PropDeskCall[] | null;
  prices?: QualifiedPrice[] | null;
  scorers?: PropRow[] | null;
}): ParlayTicket[] {
  const sides = new Map<string, ParlayLeg>();
  const moneylines = new Map<string, ParlayLeg>();
  const scorers = new Map<string, ParlayLeg>();
  const props = new Map<string, ParlayLeg[]>();

  for (const row of input.spreads ?? []) {
    const spread = spreadLeg(row);
    if (spread) keepHigher(sides, spread);
    const moneyline = moneylineLeg(row);
    if (moneyline) keepHigher(moneylines, moneyline);
  }
  for (const row of input.scorers ?? []) {
    for (const leg of scorerLegs(row)) keepHigher(scorers, leg);
  }
  for (const row of input.props ?? []) {
    const leg = countingLeg(row);
    if (leg) bucket(props, leg);
  }
  for (const row of input.prices ?? []) {
    const leg = priceLeg(row);
    if (leg) bucket(props, leg);
  }

  const games = new Set([...sides.keys(), ...moneylines.keys(), ...scorers.keys(), ...props.keys()]);
  const tickets: ParlayTicket[] = [];
  for (const game of [...games].sort()) {
    const scorer = scorers.get(game) ?? null;
    const prop = bestProp(props.get(game) ?? [], scorer);
    const ticket = mix(sides.get(game) ?? moneylines.get(game) ?? null, scorer, prop, `game-${game}`, "Same game");
    if (ticket) tickets.push(ticket);
  }
  return tickets;
}

function mix(side: ParlayLeg | null, scorer: ParlayLeg | null, prop: ParlayLeg | null, id: string, title: string): ParlayTicket | null {
  const legs = [side, scorer, prop].filter((leg): leg is ParlayLeg => leg != null);
  const markets = new Set(legs.map((leg) => leg.market_id));
  const playerMarkets = ["anytime_td", "receptions", "receiving_yards", "rushing_yards"];
  if (legs.length < 2 || markets.size < 2 || !playerMarkets.some((market) => markets.has(market))) return null;
  const sample = legs[0];
  let joint = 1;
  let decimal = 1;
  for (const leg of legs) {
    joint *= leg.p;
    decimal *= americanDecimal(leg.book_price ?? 0);
  }
  return {
    id,
    kind: "game",
    title,
    summary: `${sample.away_abbr || "Away"} at ${sample.home_abbr || "Home"}. A side, a scorer, and a prop from this game when each has a posted price. The printed chance multiplies the legs. Legs in one game can move together.`,
    method: "independent_product",
    joint_probability: joint,
    independent_probability: joint,
    price_american: americanFromDecimal(decimal),
    ev: joint * (decimal - 1) - (1 - joint),
    legs,
  };
}

function spreadLeg(row: Priced): ParlayLeg | null {
  if (row.projection_withheld || row.locked) return null;
  const side = row.ats_side;
  if (side !== "home" && side !== "away") return null;
  const price = side === "away" ? row.away_spread_price : row.home_spread_price;
  const line = row.ats_line;
  const chance = row.ats_probability ?? (side === "away" ? row.p_away_cover : row.p_home_cover) ?? (row.pick_market === "spread" ? row.pick_probability : null);
  if (!near(chance, price, SIDE_MIN, SIDE_MAX) || line == null || chance == null || price == null) return null;
  const away = abbr(row.away_abbr);
  const home = abbr(row.home_abbr);
  const team = row.ats_team || (side === "away" ? row.away_team : row.home_team);
  return leg({
    outcomeId: `${row.game_id}:spread:${side}`,
    gameId: row.game_id,
    leagueId: row.league_id,
    playerId: `spread:${side}`,
    playerName: team,
    team: (side === "away" ? away : home) || team,
    opponent: side === "away" ? row.home_team : row.away_team,
    away,
    home,
    kickoff: row.kickoff_utc,
    marketId: "point_spread",
    side,
    line,
    price,
    chance,
  });
}

function moneylineLeg(row: Priced): ParlayLeg | null {
  if (row.projection_withheld || row.locked || row.pick_market === "withheld") return null;
  const side = row.favored_side;
  if (side !== "home" && side !== "away") return null;
  const price = side === "away" ? row.away_moneyline : row.home_moneyline;
  const win = side === "away" ? row.p_away_win : row.p_home_win;
  const chance = row.pick_market === "straight_up" || row.pick_market === "moneyline" ? row.pick_probability : win;
  if (!near(chance, price, SIDE_MIN, SIDE_MAX) || chance == null || price == null) return null;
  const away = abbr(row.away_abbr);
  const home = abbr(row.home_abbr);
  const team = row.pick_team || (side === "away" ? row.away_team : row.home_team);
  return leg({
    outcomeId: `${row.game_id}:moneyline:${side}`,
    gameId: row.game_id,
    leagueId: row.league_id,
    playerId: `moneyline:${side}`,
    playerName: team,
    team: (side === "away" ? away : home) || team,
    opponent: side === "away" ? row.home_team : row.away_team,
    away,
    home,
    kickoff: row.kickoff_utc,
    marketId: "moneyline",
    side,
    line: null,
    price,
    chance,
  });
}

function scorerLegs(row: PropRow): ParlayLeg[] {
  if (row.locked || row.market_id !== "anytime_td") return [];
  const found: ParlayLeg[] = [];
  const main = scorer(row, row.player_id || row.player_name, row.player_name, row.team, row.book_price, row.forecast?.p_estimate);
  if (main) found.push(main);
  for (const alt of [row.decision?.selected, row.decision?.value_candidate, row.decision?.recommended_bet]) {
    if (!alt) continue;
    const next = scorer(row, alt.player_id || alt.name, alt.name, alt.team, alt.american, alt.probability);
    if (next) found.push(next);
  }
  return found;
}

function scorer(row: PropRow, playerId: string | null, name: string, team: string, price: number | null, chance: number | null | undefined): ParlayLeg | null {
  if (row.forecast?.availability_status === "out") return null;
  if (!name || !near(chance, price, SIDE_MIN, SIDE_MAX) || chance == null || price == null) return null;
  return leg({
    outcomeId: row.outcome_id ? `${row.outcome_id}:${playerId || name}` : `${row.game_id}:td:${playerId || name}`,
    gameId: row.game_id,
    leagueId: row.league_id,
    playerId: playerId || name,
    playerName: name,
    team: team || row.team,
    opponent: row.opponent,
    away: abbr(row.away_abbr),
    home: abbr(row.home_abbr),
    kickoff: row.kickoff_utc,
    marketId: "anytime_td",
    side: "yes",
    line: null,
    price,
    chance,
  });
}

function countingLeg(row: PropDeskCall): ParlayLeg | null {
  if (!row.player_name || !row.game_id || !row.market_id) return null;
  if (row.market_id !== "receptions" && row.market_id !== "receiving_yards" && row.market_id !== "rushing_yards") return null;
  if (trivial(row.market_id, row.side, row.line)) return null;
  if (!near(row.p, row.book_price, PROP_MIN, PROP_MAX) || row.p == null || row.book_price == null) return null;
  return leg({
    outcomeId: row.outcome_id || `${row.game_id}:${row.market_id}:${row.player_name}`,
    gameId: row.game_id,
    leagueId: "",
    playerId: row.player_name,
    playerName: row.player_name,
    team: row.team_abbr || "",
    opponent: "",
    away: abbr(row.away_abbr),
    home: abbr(row.home_abbr),
    kickoff: row.kickoff_utc || "",
    marketId: row.market_id,
    side: row.side || "over",
    line: row.line ?? null,
    price: row.book_price,
    chance: row.p,
  });
}

function priceLeg(row: QualifiedPrice): ParlayLeg | null {
  const market = row.market_id;
  if (!row.player_name || !row.game_id || !market) return null;
  if (market !== "receptions" && market !== "receiving_yards" && market !== "rushing_yards") return null;
  const chance = row.forecast?.p_estimate;
  if (!near(chance, row.book_price, PROP_MIN, PROP_MAX) || chance == null || row.book_price == null) return null;
  return leg({
    outcomeId: `${row.game_id}:${market}:${row.player_name}`,
    gameId: row.game_id,
    leagueId: "",
    playerId: row.player_name,
    playerName: row.player_name,
    team: "",
    opponent: "",
    away: abbr(row.away_abbr),
    home: abbr(row.home_abbr),
    kickoff: row.kickoff_utc || "",
    marketId: market,
    side: "over",
    line: null,
    price: row.book_price,
    chance,
  });
}

function bestProp(legs: ParlayLeg[], scorer: ParlayLeg | null): ParlayLeg | null {
  const other = legs.filter((leg) => !scorer || leg.player_id !== scorer.player_id);
  const pool = other.length ? other : legs;
  return pool.sort((a, b) => edge(b) - edge(a))[0] ?? null;
}

function keepHigher(map: Map<string, ParlayLeg>, leg: ParlayLeg) {
  const key = gameKey(leg);
  const current = map.get(key);
  if (!current || preferLeg(leg, current) === leg) map.set(key, leg);
}

function preferLeg(next: ParlayLeg, current: ParlayLeg): ParlayLeg {
  if (next.market_id === "point_spread" && current.market_id === "point_spread" && next.side === current.side && next.line != null && current.line != null && Math.abs(next.line - current.line) === 0.5) {
    const half = [next, current].find((leg) => leg.line != null && Math.abs(Math.abs(leg.line) % 1 - 0.5) < 1e-6);
    if (half) return half;
  }
  return next.p > current.p ? next : current;
}

function bucket(map: Map<string, ParlayLeg[]>, leg: ParlayLeg) {
  const key = gameKey(leg);
  const list = map.get(key) ?? [];
  if (!list.some((item) => item.outcome_id === leg.outcome_id)) list.push(leg);
  map.set(key, list);
}

function gameKey(leg: { game_id: string; away_abbr?: string | null; home_abbr?: string | null }): string {
  const away = abbr(leg.away_abbr);
  const home = abbr(leg.home_abbr);
  if (away && home) return `${away}@${home}`;
  return leg.game_id;
}

function abbr(value: string | null | undefined): string | null {
  if (!value || !/^[a-z]{2,4}$/i.test(value)) return null;
  const upper = value.toUpperCase();
  return ABBR[upper] || upper;
}

function near(chance: number | null | undefined, price: number | null | undefined, min: number, max: number): boolean {
  if (chance == null || price == null || !Number.isFinite(chance) || !Number.isFinite(price) || Math.abs(price) < 100) return false;
  if (chance < min || chance > max) return false;
  const implied = price > 0 ? 100 / (price + 100) : Math.abs(price) / (Math.abs(price) + 100);
  return implied > 0 && chance <= implied * MAX_GAP;
}

function edge(leg: ParlayLeg): number {
  const price = leg.book_price;
  if (price == null) return -1;
  const implied = price > 0 ? 100 / (price + 100) : Math.abs(price) / (Math.abs(price) + 100);
  return leg.p - implied;
}

function americanDecimal(price: number): number {
  return price > 0 ? 1 + price / 100 : 1 + 100 / Math.abs(price);
}

function americanFromDecimal(decimal: number): number {
  if (decimal >= 2) return Math.round((decimal - 1) * 100);
  return Math.round(-100 / (decimal - 1));
}

function trivial(market: string, side: string | null | undefined, line: number | null | undefined): boolean {
  if (market !== "receptions" || line == null) return false;
  if ((side || "over") === "over" && line < 1.5) return true;
  return side === "under" && line <= 1.5;
}

function leg(input: {
  outcomeId: string;
  gameId: string;
  leagueId: string;
  playerId: string;
  playerName: string;
  team: string;
  opponent: string;
  away: string | null;
  home: string | null;
  kickoff: string;
  marketId: string;
  side: string;
  line: number | null;
  price: number;
  chance: number;
}): ParlayLeg {
  return {
    outcome_id: input.outcomeId,
    game_id: input.gameId,
    league_id: input.leagueId,
    player_id: input.playerId,
    player_name: input.playerName,
    team: input.team,
    opponent: input.opponent,
    away_abbr: input.away,
    home_abbr: input.home,
    kickoff_utc: input.kickoff,
    market_id: input.marketId,
    side: input.side,
    line: input.line,
    book_price: input.price,
    p: input.chance,
  };
}
