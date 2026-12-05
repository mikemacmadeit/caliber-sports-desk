import fs from "node:fs";
import path from "node:path";
import type { AtsRow } from "@/components/AtsBoard";
import type { LedgerCard, YearRecord } from "@/components/LedgerRecord";
import type { LedgerRow } from "@/components/LedgerDay";
import { apiGet } from "@/lib/api";
import { closeFinished } from "@/lib/closeLedger";
import type { Grade } from "@/lib/calls";
import { keepDogWeLiked, postedSpread } from "@/lib/gradeCalls";
import { withMoneylinePrices } from "@/lib/moneylinePrices";
import { stakeUnits } from "@/lib/stake";

const PROP_MARKETS = new Set(["receptions", "rushing_yards", "receiving_yards"]);

type SpreadRow = {
  game_id?: string;
  league_id?: string;
  kickoff_utc?: string;
  ats_pick_label?: string | null;
  ats_side?: "home" | "away" | null;
  ats_line?: number | null;
  ats_basis?: string | null;
  ats_pick_result?: string | null;
  pick_label?: string | null;
  pick_market?: string | null;
  pick_result?: Grade;
  favored_side?: string | null;
  home_handicap?: number | null;
  home_spread_price?: number | null;
  away_spread_price?: number | null;
  home_moneyline?: number | null;
  away_moneyline?: number | null;
  price_american?: number | null;
  home_team?: string;
  away_team?: string;
  home_abbr?: string | null;
  away_abbr?: string | null;
  home_score?: number | null;
  away_score?: number | null;
  game_status?: string | null;
};

export type SpreadDelta = {
  win: number;
  loss: number;
  push: number;
  pending: number;
  units: number;
  priced: number;
  days: number;
};

type PropCall = {
  outcome_id?: string | null;
  game_id?: string | null;
  league_id?: string | null;
  kickoff_utc?: string | null;
  market_id?: string | null;
  pick?: string | null;
  player_name?: string | null;
  result?: string | null;
  book_price?: number | null;
  bookmaker?: string | null;
  actual?: number | null;
  line?: number | null;
  side?: string | null;
};

/** A half-yard or one-catch line is not a counting prop on the ledger. */
function isTrivialProp(row: {
  market_id?: string | null;
  line?: number | null;
  side?: string | null;
  sentence?: string | null;
  pick?: string | null;
}): boolean {
  if (!row.market_id || !PROP_MARKETS.has(row.market_id)) return false;
  let line = typeof row.line === "number" ? row.line : null;
  let side = String(row.side || "").toLowerCase();
  if (line == null || (side !== "over" && side !== "under")) {
    const match = String(row.sentence || row.pick || "").match(/\b(over|under)\s+(\d+(?:\.\d+)?)\b/i);
    if (!match) return false;
    side = match[1].toLowerCase();
    line = Number(match[2]);
  }
  if (side === "over" && line < 1.5) return true;
  return side === "under" && line <= 1.5;
}

function american(value: unknown): number | null {
  const price = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
  return Number.isFinite(price) && Math.abs(price) >= 100 ? price : null;
}

function priceInDetail(detail?: string | null): number | null {
  const match = (detail || "").match(/[+-]\d{3,}/);
  return match ? american(Number(match[0])) : null;
}

function graded(result: string): "win" | "loss" | "push" | "pending" {
  if (result === "correct" || result === "win" || result === "scored") return "win";
  if (result === "miss" || result === "loss" || result === "blank") return "loss";
  if (result === "push") return "push";
  return "pending";
}

function unitsFor(result: string, price: number | null): number | null {
  const mark = graded(result);
  if (mark === "pending" || price == null) return null;
  if (mark === "push") return 0;
  return Math.round(stakeUnits(price, mark === "win") * 10000) / 10000;
}

function withPricedRows(rows: LedgerRow[]): LedgerRow[] {
  return rows.map((row) => {
    const price = priceInDetail(row.detail);
    // A win with no saved price is not a unit. A stored +1 would invent the payout.
    if (graded(row.result) === "win" && price == null) return { ...row, units: null };
    if (row.units != null && Number.isFinite(row.units)) return row;
    return { ...row, units: unitsFor(row.result, price) };
  });
}

function spreadPrice(row: SpreadRow): number | null {
  const raw = row.ats_side === "away" ? row.away_spread_price : row.ats_side === "home" ? row.home_spread_price : row.price_american;
  return american(raw);
}

function spreadLine(row: SpreadRow): LedgerRow | null {
  const savedResult: Grade = row.ats_pick_result === "correct" || row.ats_pick_result === "miss" || row.ats_pick_result === "push" ? row.ats_pick_result : null;
  const named = keepDogWeLiked(postedSpread({
    ...row,
    home_team: row.home_team || "",
    away_team: row.away_team || "",
    ats_pick_result: savedResult,
  }));
  const side = named.ats_side === "home" || named.ats_side === "away" ? named.ats_side : null;
  if (!named.game_id || !named.ats_pick_label || !side) return null;
  const priced: SpreadRow = { ...row, ats_side: side, ats_pick_label: named.ats_pick_label, ats_line: named.ats_line ?? row.ats_line };
  const price = spreadPrice(priced);
  const final = row.away_score != null && row.home_score != null && ["final", "post"].includes(String(row.game_status || "").toLowerCase())
    ? `Final ${row.away_score}–${row.home_score}`
    : "";
  const priceText = price == null ? "" : `${price > 0 ? "+" : ""}${price}`;
  const result = graded(named.ats_pick_result || savedResult || "");
  return {
    pick_id: `${named.game_id}:spread`,
    game_id: named.game_id,
    market_id: "point_spread",
    league_id: row.league_id || "",
    sentence: named.ats_pick_label,
    detail: [row.away_team && row.home_team ? `${row.away_team} at ${row.home_team}` : "", priceText, final].filter(Boolean).join(" · "),
    result,
    kickoff_utc: row.kickoff_utc,
    units: unitsFor(result, price),
  };
}

function moneylinePrice(row: SpreadRow): number | null {
  const raw = row.favored_side === "away" ? row.away_moneyline : row.favored_side === "home" ? row.home_moneyline : null;
  return american(raw);
}

/** The outright winner the matchup card named. Kept beside the spread, not instead of it. */
function moneylineLine(row: SpreadRow): LedgerRow | null {
  if (!row.game_id || !row.pick_label || row.pick_market === "withheld") return null;
  const finished = ["final", "post"].includes(String(row.game_status || "").toLowerCase());
  const result = finished ? graded(row.pick_result || "") : "pending";
  if (finished && result === "pending" && row.pick_result == null) return null;
  const price = moneylinePrice(row);
  const priceText = price == null ? "" : `${price > 0 ? "+" : ""}${price}`;
  const final = row.away_score != null && row.home_score != null && finished
    ? `Final ${row.away_score}–${row.home_score}`
    : "";
  return {
    pick_id: `${row.game_id}:moneyline`,
    game_id: row.game_id,
    market_id: "moneyline",
    league_id: row.league_id || "",
    sentence: row.pick_label,
    detail: [row.away_team && row.home_team ? `${row.away_team} at ${row.home_team}` : "", priceText, final].filter(Boolean).join(" · "),
    result,
    kickoff_utc: row.kickoff_utc,
    units: unitsFor(result, price),
  };
}

function propLine(call: PropCall): LedgerRow | null {
  if (!call.pick || !call.market_id || !PROP_MARKETS.has(call.market_id)) return null;
  if (isTrivialProp(call)) return null;
  const price = american(call.book_price);
  const priceText = price == null ? "" : `${price > 0 ? "+" : ""}${price}`;
  const actual = call.actual == null ? "" : `Actual ${call.actual}`;
  const result = graded(call.result || "");
  return {
    pick_id: call.outcome_id || `${call.game_id}:${call.market_id}:${call.player_name}`,
    game_id: call.game_id,
    market_id: call.market_id,
    league_id: call.league_id || "",
    sentence: call.pick,
    detail: [call.bookmaker || "", priceText, actual].filter(Boolean).join(" · "),
    result,
    kickoff_utc: call.kickoff_utc,
    units: unitsFor(result, price),
  };
}

function completeCard(card: LedgerCard | null, spreads: SpreadRow[], calls: PropCall[]): LedgerCard {
  // Drop half-yard published props so a real desk line can occupy that game.
  const rows = [...(card?.rows ?? [])].filter((row) => !isTrivialProp(row));
  const games = new Set(rows.filter((row) => row.market_id === "point_spread").map((row) => row.game_id));
  const moneylines = new Set(rows.filter((row) => row.market_id === "moneyline").map((row) => row.game_id));
  const sentences = new Set(rows.map((row) => row.sentence));
  const counted = new Set(rows.filter((row) => PROP_MARKETS.has(row.market_id) && row.game_id).map((row) => row.game_id));
  for (const row of spreads) {
    const line = spreadLine(row);
    if (!line || games.has(line.game_id)) continue;
    games.add(line.game_id);
    sentences.add(line.sentence);
    rows.push(line);
  }
  for (const row of spreads) {
    const line = moneylineLine(row);
    if (!line || moneylines.has(line.game_id)) continue;
    moneylines.add(line.game_id);
    sentences.add(line.sentence);
    rows.push(line);
  }
  for (const call of calls) {
    const line = propLine(call);
    // One counting prop per game. The saved play stays. A second desk line does not.
    if (!line || sentences.has(line.sentence) || (line.game_id && counted.has(line.game_id))) continue;
    if (line.game_id) counted.add(line.game_id);
    sentences.add(line.sentence);
    rows.push(line);
  }
  return { ...(card ?? {}), rows: withPricedRows(rows) };
}

async function boards(day: string, league: string): Promise<{ spreads: SpreadRow[]; calls: PropCall[] }> {
  const [ats, desk] = await Promise.all([
    apiGet<{ rows?: SpreadRow[] }>(`/v1/ats?league=${league}&date=${day}`, 20000).catch(() => null),
    apiGet<{ calls?: PropCall[] }>(`/v1/props/desk?league=${league}&date=${day}`, 20000).catch(() => null),
  ]);
  const priced = await withMoneylinePrices((ats?.rows ?? []) as AtsRow[], day);
  return { spreads: priced, calls: desk?.calls ?? [] };
}

/** Fill one day's card from the live ATS board and desk. Always finish this for the open day. */
export async function completeDayCard(
  card: LedgerCard | null,
  day: string,
  league: string,
): Promise<LedgerCard | null> {
  try {
    const board = await boards(day, league);
    const completed = await closeFinished(day, completeCard(card, board.spreads, board.calls));
    return completed.rows?.length ? completed : card;
  } catch {
    return card;
  }
}

function mark(rows: LedgerRow[]): { units?: number; record?: string } {
  const priced = rows.filter((row) => row.units != null && (row.result === "win" || row.result === "loss" || row.result === "push"));
  if (priced.length) {
    return { units: Math.round(priced.reduce((sum, row) => sum + Number(row.units), 0) * 10000) / 10000 };
  }
  const wins = rows.filter((row) => row.result === "win").length;
  const losses = rows.filter((row) => row.result === "loss").length;
  return wins || losses ? { record: `${wins}–${losses}` } : {};
}

/** Saved spreads and props belong on the day, and a posted price is the unit. */
export async function marksForMonth(
  month: string,
  league: string,
  units: Record<string, number>,
  card: LedgerCard | null,
  selected: string,
): Promise<{ units: Record<string, number>; records: Record<string, string>; card: LedgerCard | null }> {
  const cards = new Map<string, LedgerCard>();
  const days = new Set<string>([selected]);
  for (const day of [...(card?.dates ?? []), ...Object.keys(units)]) {
    if (day.startsWith(`${month}-`)) days.add(day);
  }
  const queue = [...days];
  const workers = Array.from({ length: Math.min(4, queue.length) }, async () => {
    while (queue.length) {
      const day = queue.shift();
      if (!day) return;
      try {
        const saved = day === selected ? card : await apiGet<LedgerCard>(`/v1/published/day?date=${day}&league=${league}`, 20000).catch(() => null);
        const board = await boards(day, league);
        const completed = await closeFinished(day, completeCard(saved, board.spreads, board.calls));
        if (completed.rows?.length) cards.set(day, completed);
      } catch {
        // A missed day keeps the saved total. It does not blank the page.
      }
    }
  });
  await Promise.all(workers);
  const records: Record<string, string> = {};
  const filled = { ...units };
  for (const [day, body] of cards) {
    const noted = mark(body.rows ?? []);
    if (noted.units != null) filled[day] = noted.units;
    else if (noted.record) records[day] = noted.record;
  }
  return { units: filled, records, card: cards.get(selected) ?? card };
}

const EMPTY_DELTA: SpreadDelta = { win: 0, loss: 0, push: 0, pending: 0, units: 0, priced: 0, days: 0 };

function deltaFile(date: string, league: string): string {
  return path.join(process.cwd(), ".cache", "spread-days", `${date}-${league}.json`);
}

function readDelta(date: string, league: string): SpreadDelta | null {
  try {
    return JSON.parse(fs.readFileSync(deltaFile(date, league), "utf8")) as SpreadDelta;
  } catch {
    return null;
  }
}

function writeDelta(date: string, league: string, delta: SpreadDelta): void {
  try {
    const file = deltaFile(date, league);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(delta));
  } catch {
    // The year still adds up from the days that did save.
  }
}

function tallyAdded(rows: LedgerRow[], newDay: boolean): SpreadDelta {
  const delta = { ...EMPTY_DELTA, days: newDay && rows.length ? 1 : 0 };
  for (const row of rows) {
    if (row.result === "win") delta.win += 1;
    else if (row.result === "loss") delta.loss += 1;
    else if (row.result === "push") delta.push += 1;
    else if (row.result === "pending") delta.pending += 1;
    else continue;
    if (row.units == null || !Number.isFinite(row.units)) continue;
    delta.priced += 1;
    delta.units += row.units;
  }
  delta.units = Math.round(delta.units * 10000) / 10000;
  return delta;
}

function addedOnCard(card: LedgerCard | null, spreads: SpreadRow[]): LedgerRow[] {
  const games = new Set((card?.rows ?? []).filter((row) => row.market_id === "point_spread").map((row) => row.game_id));
  const added: LedgerRow[] = [];
  for (const row of spreads) {
    const line = spreadLine(row);
    if (!line || games.has(line.game_id)) continue;
    games.add(line.game_id);
    added.push(line);
  }
  return added;
}

async function dayDelta(date: string, league: string): Promise<SpreadDelta | null> {
  const saved = readDelta(date, league);
  if (saved && saved.pending === 0) return saved;
  const [card, board] = await Promise.all([
    apiGet<LedgerCard>(`/v1/published/day?date=${date}&league=${league}`, 20000).catch(() => null),
    apiGet<{ rows?: SpreadRow[] }>(`/v1/ats?league=${league}&date=${date}`, 20000).catch(() => null),
  ]);
  if (!board) return saved;
  const delta = tallyAdded(addedOnCard(card, board.rows ?? []), !(card?.rows ?? []).length);
  if (delta.pending === 0) writeDelta(date, league, delta);
  return delta;
}

/** Named spread sides that never made the saved record. A game already on the record stays as it was. */
export async function addedSpreads(dates: string[], league: string, today: string): Promise<SpreadDelta> {
  const past = [...new Set(dates.filter((date) => date < today))].sort();
  const totals = { ...EMPTY_DELTA };
  for (let start = 0; start < past.length; start += 3) {
    const batch = await Promise.all(past.slice(start, start + 3).map((date) => dayDelta(date, league)));
    for (const delta of batch) {
      if (!delta || (!delta.win && !delta.loss && !delta.push && !delta.pending)) continue;
      totals.win += delta.win;
      totals.loss += delta.loss;
      totals.push += delta.push;
      totals.pending += delta.pending;
      totals.units += delta.units;
      totals.priced += delta.priced;
      totals.days += delta.days;
    }
  }
  totals.units = Math.round(totals.units * 10000) / 10000;
  return totals;
}

const PROP_LABELS: Record<string, string> = {
  receptions: "Receptions",
  rushing_yards: "Rushing yards",
  receiving_yards: "Receiving yards",
};

type PropDay = {
  days: number;
  added: Record<string, SpreadDelta>;
  savedPending: Record<string, number>;
};

function emptyPropDay(): PropDay {
  return {
    days: 0,
    added: Object.fromEntries(Object.values(PROP_LABELS).map((label) => [label, { ...EMPTY_DELTA }])),
    savedPending: Object.fromEntries(Object.values(PROP_LABELS).map((label) => [label, 0])),
  };
}

function propFile(date: string, league: string): string {
  return path.join(process.cwd(), ".cache", "prop-days", `${date}-${league}.json`);
}

function readPropDay(date: string, league: string): PropDay | null {
  try {
    return JSON.parse(fs.readFileSync(propFile(date, league), "utf8")) as PropDay;
  } catch {
    return null;
  }
}

function writePropDay(date: string, league: string, day: PropDay): void {
  try {
    const file = propFile(date, league);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(day));
  } catch {
    // The year still adds up from the days that did save.
  }
}

function addedPropsOnCard(card: LedgerCard | null, calls: PropCall[]): LedgerRow[] {
  const rows = card?.rows ?? [];
  const sentences = new Set(rows.map((row) => row.sentence));
  const counted = new Set(rows.filter((row) => PROP_MARKETS.has(row.market_id) && row.game_id).map((row) => row.game_id));
  const added: LedgerRow[] = [];
  for (const call of calls) {
    const line = propLine(call);
    // One counting prop per game. The saved play stays. A second desk line does not.
    if (!line || sentences.has(line.sentence) || (line.game_id && counted.has(line.game_id))) continue;
    if (line.game_id) counted.add(line.game_id);
    sentences.add(line.sentence);
    added.push(line);
  }
  return added;
}

function propDayFrom(card: LedgerCard | null, calls: PropCall[]): PropDay {
  const day = emptyPropDay();
  for (const row of card?.rows ?? []) {
    const label = PROP_LABELS[row.market_id];
    if (label && row.result === "pending") day.savedPending[label] += 1;
  }
  const added = addedPropsOnCard(card, calls);
  if (!(card?.rows ?? []).length && added.length) day.days = 1;
  for (const row of added) {
    const label = PROP_LABELS[row.market_id];
    if (!label) continue;
    const bucket = day.added[label];
    if (row.result === "win") bucket.win += 1;
    else if (row.result === "loss") bucket.loss += 1;
    else if (row.result === "push") bucket.push += 1;
    else if (row.result === "pending") bucket.pending += 1;
    else continue;
    if (row.units == null || !Number.isFinite(row.units)) continue;
    bucket.priced += 1;
    bucket.units += row.units;
  }
  for (const bucket of Object.values(day.added)) bucket.units = Math.round(bucket.units * 10000) / 10000;
  return day;
}

function propDayOpen(day: PropDay): boolean {
  return Object.values(day.added).some((bucket) => bucket.pending > 0);
}

async function propsForDay(date: string, league: string): Promise<PropDay | null> {
  const saved = readPropDay(date, league);
  if (saved && !propDayOpen(saved)) return saved;
  const [card, desk] = await Promise.all([
    apiGet<LedgerCard>(`/v1/published/day?date=${date}&league=${league}`, 20000).catch(() => null),
    apiGet<{ calls?: PropCall[] }>(`/v1/props/desk?league=${league}&date=${date}`, 20000).catch(() => null),
  ]);
  if (!desk) return saved;
  const day = propDayFrom(card, desk.calls ?? []);
  if (!propDayOpen(day)) writePropDay(date, league, day);
  return day;
}

export type PropDelta = { days: number; markets: Record<string, SpreadDelta>; savedPending: Record<string, number> };

/** Desk props for games that have no counting prop on the record yet. */
export async function addedProps(dates: string[], league: string, today: string): Promise<PropDelta> {
  const past = [...new Set(dates.filter((date) => date < today))].sort();
  const markets = Object.fromEntries(Object.values(PROP_LABELS).map((label) => [label, { ...EMPTY_DELTA }])) as Record<string, SpreadDelta>;
  const savedPending = Object.fromEntries(Object.values(PROP_LABELS).map((label) => [label, 0])) as Record<string, number>;
  let days = 0;
  for (let start = 0; start < past.length; start += 3) {
    const batch = await Promise.all(past.slice(start, start + 3).map((date) => propsForDay(date, league)));
    for (const day of batch) {
      if (!day) continue;
      days += day.days;
      for (const [label, bucket] of Object.entries(day.added)) {
        const total = markets[label];
        total.win += bucket.win;
        total.loss += bucket.loss;
        total.push += bucket.push;
        total.pending += bucket.pending;
        total.units += bucket.units;
        total.priced += bucket.priced;
      }
      for (const [label, pending] of Object.entries(day.savedPending)) savedPending[label] = (savedPending[label] ?? 0) + pending;
    }
  }
  for (const bucket of Object.values(markets)) bucket.units = Math.round(bucket.units * 10000) / 10000;
  return { days, markets, savedPending };
}

export function applyPropDelta(year: YearRecord, delta: PropDelta): YearRecord {
  let next = year;
  for (const [label, bucket] of Object.entries(delta.markets)) {
    next = applyMarket(next, label, { ...bucket, days: 0 });
    const saved = delta.savedPending[label] ?? 0;
    if (!saved) continue;
    next = {
      ...next,
      markets: next.markets.map((item) => (item.label === label ? { ...item, pending: (item.pending ?? 0) + saved } : item)),
    };
  }
  return { ...next, days: next.days + delta.days };
}

function applyMarket(year: YearRecord, label: string, delta: SpreadDelta): YearRecord {
  if (!delta.win && !delta.loss && !delta.push && !delta.pending && !delta.priced) return year;
  const current = year.markets.find((market) => market.label === label);
  const nextMarket = {
    label,
    win: (current?.win ?? 0) + delta.win,
    loss: (current?.loss ?? 0) + delta.loss,
    push: (current?.push ?? 0) + delta.push,
    pending: (current?.pending ?? 0) + delta.pending,
    units: Math.round(((current?.units ?? 0) + delta.units) * 10000) / 10000,
    priced: (current?.priced ?? 0) + delta.priced,
  };
  const markets = current
    ? year.markets.map((market) => (market.label === label ? nextMarket : market))
    : [...year.markets, nextMarket];
  return {
    ...year,
    days: year.days + delta.days,
    win: year.win + delta.win,
    loss: year.loss + delta.loss,
    push: year.push + delta.push,
    pending: year.pending + delta.pending,
    units: Math.round((year.units + delta.units) * 10000) / 10000,
    priced: year.priced + delta.priced,
    markets,
  };
}

export function applySpreadDelta(year: YearRecord, delta: SpreadDelta): YearRecord {
  if (!delta.win && !delta.loss && !delta.push && !delta.pending) return year;
  const spreads = year.markets.find((market) => market.label === "Spreads");
  const nextSpreads = {
    label: "Spreads",
    win: (spreads?.win ?? 0) + delta.win,
    loss: (spreads?.loss ?? 0) + delta.loss,
    push: (spreads?.push ?? 0) + delta.push,
    pending: (spreads?.pending ?? 0) + delta.pending,
    units: Math.round(((spreads?.units ?? 0) + delta.units) * 10000) / 10000,
    priced: (spreads?.priced ?? 0) + delta.priced,
  };
  const markets = spreads
    ? year.markets.map((market) => (market.label === "Spreads" ? nextSpreads : market))
    : [nextSpreads, ...year.markets];
  return {
    ...year,
    days: year.days + delta.days,
    win: year.win + delta.win,
    loss: year.loss + delta.loss,
    push: year.push + delta.push,
    pending: year.pending + delta.pending,
    units: Math.round((year.units + delta.units) * 10000) / 10000,
    priced: year.priced + delta.priced,
    markets,
  };
}
