import type { LedgerCard, YearMarket, YearRecord } from "@/components/LedgerRecord";
import { apiGet } from "@/lib/api";
import { slateToday } from "@/lib/days";
import { addedProps, addedSpreads, applyPropDelta, applySpreadDelta } from "@/lib/ledgerMarks";
import { moneylineYear } from "@/lib/moneylineYear";

const memory = new Map<string, { at: number; value: YearRecord }>();

function previousDay(iso: string) {
  const [year, month, day] = iso.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  date.setUTCDate(date.getUTCDate() - 1);
  return date.toISOString().slice(0, 10);
}

function includeMoneyline(year: YearRecord, moneyline: YearMarket | null): YearRecord {
  if (!moneyline) return year;
  const markets = year.markets.some((market) => market.label === "Moneyline")
    ? year.markets
    : insertMoneyline(year.markets, moneyline);
  return {
    ...year,
    win: year.win + moneyline.win,
    loss: year.loss + moneyline.loss,
    push: year.push + (moneyline.push ?? 0),
    pending: year.pending + (moneyline.pending ?? 0),
    units: Math.round((year.units + (moneyline.priced ? moneyline.units : 0)) * 10000) / 10000,
    priced: year.priced + moneyline.priced,
    markets,
  };
}

function insertMoneyline(markets: YearRecord["markets"], moneyline: YearMarket) {
  const next = [...markets];
  const spreads = next.findIndex((market) => market.label === "Spreads");
  next.splice(spreads + 1, 0, moneyline);
  return next;
}

/** The same year the ledger shows: saved picks plus every named spread, moneyline, and prop. */
export async function completeYear(official: YearRecord | null, dates: string[], league: string, today = slateToday()): Promise<YearRecord | null> {
  if (!official) return null;
  const [moneyline, spreadDelta, propDelta] = await Promise.all([
    moneylineYear(dates, league, today),
    addedSpreads(dates, league, today),
    addedProps(dates, league, today),
  ]);
  return includeMoneyline(applyPropDelta(applySpreadDelta(official, spreadDelta), propDelta), moneyline);
}

export async function fullYear(league: string, year: string): Promise<YearRecord | null> {
  const key = `${year}:${league}`;
  const hit = memory.get(key);
  if (hit && Date.now() - hit.at < 60_000) return hit.value;
  const today = slateToday();
  const probe = today.startsWith(year) ? today : `${year}-12-31`;
  const fallback = previousDay(probe);
  const [official, first, second] = await Promise.all([
    apiGet<YearRecord>(`/v1/published/year?year=${year}&league=${league}`, 20000).catch(() => null),
    apiGet<LedgerCard>(`/v1/published/day?date=${probe}&league=${league}`, 20000).catch(() => null),
    apiGet<LedgerCard>(`/v1/published/day?date=${fallback}&league=${league}`, 20000).catch(() => null),
  ]);
  const dates = (first?.dates?.length ? first.dates : second?.dates ?? []).filter((date) => date.startsWith(year) && date < today);
  const value = await completeYear(official, dates, league, today);
  if (value) memory.set(key, { at: Date.now(), value });
  return value;
}
