import fs from "node:fs";
import path from "node:path";
import type { AtsRow } from "@/components/AtsBoard";
import type { YearMarket } from "@/components/LedgerRecord";
import { apiGet } from "@/lib/api";
import { withMoneylinePrices } from "@/lib/moneylinePrices";
import { stakeUnits } from "@/lib/stake";

type AtsLine = {
  pick_label?: string | null;
  pick_market?: string | null;
  pick_result?: "correct" | "miss" | "push" | null;
  game_status?: string | null;
  favored_side?: string | null;
  home_moneyline?: number | null;
  away_moneyline?: number | null;
};

type DayTally = { win: number; loss: number; push: number; pending: number; units: number; priced: number };

const EMPTY: DayTally = { win: 0, loss: 0, push: 0, pending: 0, units: 0, priced: 0 };

function cacheFile(date: string, league: string): string {
  return path.join(process.cwd(), ".cache", "ml-days", `${date}-${league}.json`);
}

function readTally(date: string, league: string): DayTally | null {
  try {
    return JSON.parse(fs.readFileSync(cacheFile(date, league), "utf8")) as DayTally;
  } catch {
    return null;
  }
}

function writeTally(date: string, league: string, tally: DayTally): void {
  try {
    const file = cacheFile(date, league);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(tally));
  } catch {
    // The year still renders without a saved copy of this day.
  }
}

function priceOf(row: AtsLine): number | null {
  const raw = row.favored_side === "away" ? row.away_moneyline : row.favored_side === "home" ? row.home_moneyline : null;
  return raw != null && Number.isFinite(raw) && Math.abs(raw) >= 100 ? raw : null;
}

function tallyRows(rows: AtsLine[]): DayTally {
  const tally = { ...EMPTY };
  for (const row of rows) {
    if (row.pick_market === "withheld" || !row.pick_label) continue;
    const result = row.pick_result;
    const final = String(row.game_status || "").toLowerCase() === "final";
    if (!final || (result !== "correct" && result !== "miss" && result !== "push")) {
      tally.pending += 1;
      continue;
    }
    if (result === "correct") tally.win += 1;
    else if (result === "miss") tally.loss += 1;
    else tally.push += 1;
    const price = priceOf(row);
    if (price == null) continue;
    tally.priced += 1;
    if (result === "correct") tally.units += stakeUnits(price, true);
    else if (result === "miss") tally.units += stakeUnits(price, false);
  }
  tally.units = Math.round(tally.units * 10000) / 10000;
  return tally;
}

function usable(tally: DayTally): boolean {
  return tally.priced > 0 || tally.win + tally.loss === 0;
}

async function dayTally(date: string, league: string): Promise<DayTally | null> {
  const saved = readTally(date, league);
  if (saved && usable(saved)) return saved;
  const board = await apiGet<{ rows?: AtsLine[] }>(`/v1/ats?league=${league}&sort=kickoff&date=${date}`, 8000).catch(() => null);
  if (!board) return saved;
  const priced = await withMoneylinePrices((board.rows ?? []) as AtsRow[], date);
  const tally = tallyRows(priced);
  if (usable(tally)) writeTally(date, league, tally);
  return tally;
}

/** Every moneyline the matchup card named. Kept separate from the saved spread, touchdown, and prop total. */
export async function moneylineYear(dates: string[], league: string, today: string): Promise<YearMarket | null> {
  const past = [...new Set(dates.filter((date) => date < today))].sort();
  const tallies: DayTally[] = [];
  for (let start = 0; start < past.length; start += 2) {
    const batch = await Promise.all(past.slice(start, start + 2).map((date) => dayTally(date, league)));
    for (const tally of batch) if (tally) tallies.push(tally);
  }
  if (!tallies.length) return null;
  const totals = tallies.reduce((sum, tally) => ({
    win: sum.win + tally.win,
    loss: sum.loss + tally.loss,
    push: sum.push + tally.push,
    pending: sum.pending + tally.pending,
    units: sum.units + tally.units,
    priced: sum.priced + tally.priced,
  }), { ...EMPTY });
  if (!totals.win && !totals.loss && !totals.push && !totals.pending) return null;
  return {
    label: "Moneyline",
    win: totals.win,
    loss: totals.loss,
    push: totals.push,
    pending: totals.pending,
    units: Math.round(totals.units * 10000) / 10000,
    priced: totals.priced,
  };
}
