import type { LedgerCard, YearRecord } from "@/components/LedgerRecord";

const MARKET_ORDER = ["point_spread", "anytime_td", "anytime_td_secondary", "receptions", "rushing_yards", "receiving_yards"];

const MARKET_LABEL: Record<string, string> = {
  point_spread: "Spreads",
  anytime_td: "Anytime TD",
  receptions: "Receptions",
  rushing_yards: "Rushing yards",
  receiving_yards: "Receiving yards",
};

export type SavedSpread = {
  game_id?: string | null;
  league_id?: string | null;
  kickoff_utc?: string | null;
  ats_pick_label?: string | null;
  ats_pick_result?: string | null;
  book_price?: number | null;
  away_team?: string | null;
  home_team?: string | null;
  away_score?: number | null;
  home_score?: number | null;
};

export type SavedProp = {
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
};

/** Compatibility only: bundled archives cannot amend an API record. */
export function withSavedPlays(card: LedgerCard | null, _date: string, _league: string): LedgerCard | null {
  return card;
}

/** Current research boards cannot establish original publication or grading. */
export function withBoardPlays(card: LedgerCard | null, _spreads: SavedSpread[], _calls: SavedProp[]): LedgerCard | null {
  return card;
}

/** For explicitly verified snapshots only; customer totals come from the API. */
export function yearFromCards(year: string, cards: Array<LedgerCard | null | undefined>): YearRecord {
  const present = cards.filter((card): card is LedgerCard => card?.record_status === "saved_pregame" && (card.rows?.length ?? 0) > 0);
  const rows = present.flatMap((card) => card.rows ?? []);
  const pricedRows = rows.filter((row) => row.units != null && isPriced(row.result));
  const markets = MARKET_ORDER.filter((id) => MARKET_LABEL[id]).flatMap((id) => {
    const group = rows.filter((row) => row.market_id === id);
    const win = group.filter((row) => row.result === "win").length;
    const loss = group.filter((row) => row.result === "loss").length;
    const push = group.filter((row) => row.result === "push").length;
    const pending = group.filter((row) => !graded(row.result)).length;
    if (!win && !loss && !push && !pending) return [];
    const pricedGroup = group.filter((row) => row.units != null && isPriced(row.result));
    return [{
      label: MARKET_LABEL[id],
      win,
      loss,
      push,
      pending,
      units: round4(pricedGroup.reduce((sum, row) => sum + Number(row.units), 0)),
      priced: pricedGroup.length,
    }];
  });
  return {
    year,
    days: present.length,
    win: rows.filter((row) => row.result === "win").length,
    loss: rows.filter((row) => row.result === "loss").length,
    push: rows.filter((row) => row.result === "push").length,
    pending: rows.filter((row) => !graded(row.result)).length,
    units: round4(pricedRows.reduce((sum, row) => sum + Number(row.units), 0)),
    priced: pricedRows.length,
    markets,
  };
}

export function unitsForCard(card: LedgerCard | null | undefined): number | null {
  if (card?.record_status !== "saved_pregame") return null;
  const pricedRows = (card?.rows ?? []).filter((row) => row.units != null && isPriced(row.result));
  if (!pricedRows.length) return null;
  return round4(pricedRows.reduce((sum, row) => sum + Number(row.units), 0));
}

function isPriced(result: string): boolean {
  return result === "win" || result === "loss" || result === "push";
}

function graded(result: string): boolean {
  return result === "win" || result === "loss" || result === "push" || result === "void";
}

function round4(value: number): number {
  return Math.round(value * 10000) / 10000;
}
