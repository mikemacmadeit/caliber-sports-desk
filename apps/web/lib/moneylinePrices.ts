import type { AtsRow } from "@/components/AtsBoard";

type Quote = { home: number | null; away: number | null };

const quotes = new Map<string, Quote>();
const ABBR_ALIAS: Record<string, string> = { LA: "LAR", WSH: "WAS", JAC: "JAX" };

function american(value: unknown): number | null {
  const price = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
  if (!Number.isFinite(price) || Math.abs(price) < 100) return null;
  return price;
}

function abbrKey(value: string | null | undefined): string {
  const raw = (value || "").toUpperCase();
  return ABBR_ALIAS[raw] || raw;
}

function espnEventId(gameId: string): string | null {
  const match = /^espn:(?:fbs|nfl):(\d+)$/.exec(gameId);
  return match ? match[1] : null;
}

function leaguePath(leagueId: string): "college-football" | "nfl" | null {
  if (leagueId === "fbs") return "college-football";
  if (leagueId === "nfl") return "nfl";
  return null;
}

async function readJson(url: string): Promise<unknown> {
  const response = await fetch(url, { next: { revalidate: 3600 }, signal: AbortSignal.timeout(8000) });
  if (!response.ok) return null;
  return response.json();
}

async function quoteFor(league: "college-football" | "nfl", eventId: string): Promise<Quote> {
  const key = `${league}:${eventId}`;
  const saved = quotes.get(key);
  if (saved) return saved;
  const body = await readJson(
    `https://sports.core.api.espn.com/v2/sports/football/leagues/${league}/events/${eventId}/competitions/${eventId}/odds`,
  );
  const item = (body as { items?: Array<{ homeTeamOdds?: { moneyLine?: unknown }; awayTeamOdds?: { moneyLine?: unknown } }> } | null)
    ?.items?.[0];
  const quote = {
    home: american(item?.homeTeamOdds?.moneyLine),
    away: american(item?.awayTeamOdds?.moneyLine),
  };
  quotes.set(key, quote);
  return quote;
}

async function eventsByTeams(league: "college-football" | "nfl", date: string): Promise<Map<string, string>> {
  const body = await readJson(
    `https://site.api.espn.com/apis/site/v2/sports/football/${league}/scoreboard?dates=${date.replaceAll("-", "")}&limit=200`,
  );
  const found = new Map<string, string>();
  const events = (body as { events?: Array<{ id?: string; competitions?: Array<{ competitors?: Array<{ homeAway?: string; team?: { abbreviation?: string } }> }> }> } | null)
    ?.events ?? [];
  for (const event of events) {
    if (!event.id) continue;
    const competitors = event.competitions?.[0]?.competitors ?? [];
    const home = competitors.find((team) => team.homeAway === "home")?.team?.abbreviation;
    const away = competitors.find((team) => team.homeAway === "away")?.team?.abbreviation;
    if (home && away) {
      const key = `${abbrKey(away)}@${abbrKey(home)}`;
      found.set(key, event.id);
      found.set(`${away}@${home}`, event.id);
    }
  }
  return found;
}

/** Posted moneyline for the home and away side. A missing price stays missing. */
export async function withMoneylinePrices(rows: AtsRow[], date: string): Promise<AtsRow[]> {
  const needed = rows.filter((row) => row.pick_result === "correct" || row.pick_result === "miss");
  const leagues = new Set(needed.map((row) => leaguePath(row.league_id)).filter((league): league is "college-football" | "nfl" => league != null));
  const boards = new Map<string, Map<string, string>>();
  await Promise.all([...leagues].map(async (league) => {
    boards.set(league, await eventsByTeams(league, date).catch(() => new Map()));
  }));

  const byGame = new Map<string, Quote>();
  await Promise.all(needed.map(async (row) => {
    const league = leaguePath(row.league_id);
    if (!league || byGame.has(row.game_id)) return;
    const board = boards.get(league);
    const eventId = espnEventId(row.game_id)
      ?? board?.get(`${abbrKey(row.away_abbr)}@${abbrKey(row.home_abbr)}`)
      ?? board?.get(`${row.away_abbr}@${row.home_abbr}`)
      ?? null;
    if (!eventId) return;
    const quote = await quoteFor(league, eventId).catch(() => ({ home: null, away: null }));
    byGame.set(row.game_id, quote);
  }));

  return rows.map((row) => {
    const quote = byGame.get(row.game_id);
    if (!quote) return row;
    return { ...row, home_moneyline: quote.home, away_moneyline: quote.away };
  });
}
