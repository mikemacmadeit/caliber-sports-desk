import type { YearRecord } from "@/components/LedgerRecord";
import { apiGet } from "@/lib/api";
/** Saved selections and original prices, including the latest official corrections. */
export async function fullYear(league: string, year: string): Promise<YearRecord | null> {
  return apiGet<YearRecord>(`/v1/published/year?year=${year}&league=${league}`, 20000).catch(() => null);
}
