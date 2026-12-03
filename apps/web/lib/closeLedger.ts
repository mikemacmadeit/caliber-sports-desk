import type { LedgerCard } from "@/components/LedgerRecord";
import type { LedgerRow } from "@/components/LedgerDay";
import { stakeUnits } from "@/lib/stake";

const COUNTING = new Set(["receptions", "rushing_yards", "receiving_yards"]);
const CLOSED = new Set(["win", "loss", "push", "void"]);

type Box = {
  final: boolean;
  populated: boolean;
  players: Map<string, Map<string, Map<string, string>>>;
  scores: string[];
};

const boxes = new Map<string, Promise<Box | null>>();
const boards = new Map<string, Promise<Map<string, string>>>();

function norm(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function playerOf(sentence: string): string {
  return sentence.replace(/\s+anytime touchdown\b.*$/i, "").replace(/\s+(over|under)\s+\d.*$/i, "").trim();
}

function priceInDetail(detail?: string | null): number | null {
  const match = (detail || "").match(/[+-]\d{3,}/);
  if (!match) return null;
  const price = Number(match[0]);
  return Number.isFinite(price) && Math.abs(price) >= 100 ? price : null;
}

function unitsFor(result: string, price: number | null): number | null {
  if (result === "void" || result === "pending" || price == null) return null;
  if (result === "push") return 0;
  if (result !== "win" && result !== "loss") return null;
  return Math.round(stakeUnits(price, result === "win") * 10000) / 10000;
}

function withActual(detail: string | null | undefined, actual: number): string {
  const parts = (detail || "").split(" · ").filter((part) => part && !part.startsWith("Actual "));
  parts.push(`Actual ${actual}`);
  return parts.join(" · ");
}

async function readJson(url: string): Promise<unknown | null> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 8000);
  try {
    const res = await fetch(url, { signal: ctrl.signal, headers: { "user-agent": "caliber-desk/1.0" }, cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function readBox(payload: unknown): Box | null {
  if (!payload || typeof payload !== "object") return null;
  const body = payload as {
    header?: { competitions?: { status?: { type?: { name?: string } }; scoringPlays?: { text?: string }[] }[] };
    scoringPlays?: { text?: string }[];
    boxscore?: { players?: { statistics?: { name?: string; labels?: string[]; athletes?: { athlete?: { displayName?: string }; stats?: string[] }[] }[] }[] };
  };
  const status = body.header?.competitions?.[0]?.status?.type?.name || "";
  const players = new Map<string, Map<string, Map<string, string>>>();
  for (const team of body.boxscore?.players || []) {
    for (const group of team.statistics || []) {
      const kind = String(group.name || "").toLowerCase();
      const labels = (group.labels || []).map((label) => String(label).toUpperCase());
      for (const athlete of group.athletes || []) {
        const name = norm(athlete.athlete?.displayName || "");
        if (!name) continue;
        const stats = new Map(labels.map((label, index) => [label, String(athlete.stats?.[index] ?? "")]));
        const groups = players.get(name) ?? new Map<string, Map<string, string>>();
        groups.set(kind, stats);
        players.set(name, groups);
      }
    }
  }
  const scores = [...(body.scoringPlays || []), ...(body.header?.competitions?.[0]?.scoringPlays || [])]
    .map((play) => play.text || "")
    .filter(Boolean);
  return { final: status.startsWith("STATUS_FINAL"), populated: players.size > 0, players, scores };
}

function boxFor(league: "nfl" | "college-football", id: string): Promise<Box | null> {
  const key = `${league}:${id}`;
  const saved = boxes.get(key);
  if (saved) return saved;
  const job = readJson(`https://site.api.espn.com/apis/site/v2/sports/football/${league}/summary?event=${id}`).then(readBox);
  boxes.set(key, job);
  return job;
}

function nflEvents(date: string): Promise<Map<string, string>> {
  const saved = boards.get(date);
  if (saved) return saved;
  const stamp = date.replaceAll("-", "");
  const job = readJson(`https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates=${stamp}&limit=50`).then((payload) => {
    const found = new Map<string, string>();
    const events = (payload as { events?: { id?: string; competitions?: { competitors?: { homeAway?: string; team?: { abbreviation?: string } }[] }[] }[] } | null)?.events || [];
    for (const event of events) {
      const teams = event.competitions?.[0]?.competitors || [];
      const away = teams.find((team) => team.homeAway === "away")?.team?.abbreviation;
      const home = teams.find((team) => team.homeAway === "home")?.team?.abbreviation;
      if (event.id && away && home) found.set(`${away}@${home}`, String(event.id));
    }
    return found;
  });
  boards.set(date, job);
  return job;
}

async function eventFor(row: LedgerRow, date: string): Promise<{ league: "nfl" | "college-football"; id: string } | null> {
  const espn = /^(?:espn:)?(fbs|nfl):(\d+)$/.exec(row.game_id || "");
  if (espn) return { league: espn[1] === "nfl" ? "nfl" : "college-football", id: espn[2] };
  const nfl = /^nfl:\d+_\d+_([A-Za-z]+)_([A-Za-z]+)$/.exec(row.game_id || "");
  if (!nfl) return null;
  const id = (await nflEvents(date)).get(`${nfl[1].toUpperCase()}@${nfl[2].toUpperCase()}`);
  return id ? { league: "nfl", id } : null;
}

function numberOf(stats: Map<string, string> | undefined, label: string): number | null {
  if (!stats) return null;
  const value = Number(stats.get(label));
  return Number.isFinite(value) ? value : null;
}

function scored(name: string, plays: string[]): boolean {
  const who = norm(name);
  if (who.length < 3) return false;
  return plays.some((play) => norm(play).startsWith(who));
}

function touchdown(name: string, box: Box): "win" | "loss" | null {
  const person = box.players.get(norm(name));
  let scoredStat = false;
  let sawStat = false;
  if (person) {
    for (const stats of person.values()) {
      const touchdowns = numberOf(stats, "TD");
      if (touchdowns == null) continue;
      sawStat = true;
      if (touchdowns > 0) scoredStat = true;
    }
  }
  if (scoredStat || scored(name, box.scores)) return "win";
  if (sawStat || (box.populated && !person)) return "loss";
  return null;
}

function counting(sentence: string, market: string, box: Box): { result: "win" | "loss" | "push" | "void"; actual?: number } | null {
  const match = sentence.match(/\b(over|under)\s+(\d+(?:\.\d+)?)/i);
  if (!match) return null;
  const name = playerOf(sentence);
  const person = box.players.get(norm(name));
  if (!person) return box.populated ? { result: "void" } : null;
  const kind = market === "rushing_yards" ? "rushing" : "receiving";
  const label = market === "receptions" ? "REC" : "YDS";
  const actual = numberOf(person.get(kind), label) ?? 0;
  const line = Number(match[2]);
  if (Math.abs(actual - line) < 1e-9) return { result: "push", actual };
  const cleared = actual > line;
  const over = match[1].toLowerCase() === "over";
  return { result: cleared === over ? "win" : "loss", actual };
}

function apply(row: LedgerRow, box: Box | null): LedgerRow {
  if (!box?.final || CLOSED.has(row.result)) return row;
  const market = row.market_id;
  if (market === "anytime_td") {
    const result = touchdown(playerOf(row.sentence), box);
    if (!result) return row;
    const actual = result === "win" ? 1 : 0;
    return { ...row, result, detail: withActual(row.detail, actual), units: unitsFor(result, priceInDetail(row.detail)) };
  }
  if (!COUNTING.has(market)) return row;
  const graded = counting(row.sentence, market, box);
  if (!graded) return row;
  const detail = graded.actual == null ? row.detail : withActual(row.detail, graded.actual);
  return { ...row, result: graded.result, detail, units: unitsFor(graded.result, priceInDetail(detail)) };
}

type DeskCall = {
  outcome_id?: string | null;
  game_id?: string | null;
  market_id?: string | null;
  pick?: string | null;
  player_name?: string | null;
  result?: string | null;
  book_price?: number | null;
  actual?: number | null;
};

/** Grade the prop desk from the final box before the page draws it. */
export async function gradeDeskCalls(date: string, calls: DeskCall[]): Promise<DeskCall[]> {
  if (!calls.length) return calls;
  const card = await closeFinished(date, {
    rows: calls.map((call, index) => ({
      pick_id: call.outcome_id || `${call.game_id}:${index}`,
      game_id: call.game_id,
      market_id: call.market_id || "",
      league_id: "",
      sentence: call.pick || "",
      detail: call.book_price ? `${call.book_price > 0 ? "+" : ""}${call.book_price}` : "",
      result: call.result || "pending",
      units: null,
    })),
  });
  return calls.map((call, index) => {
    const row = card.rows?.[index];
    if (!row || row.result === call.result) return call;
    const actual = row.detail?.match(/Actual (-?\d+(?:\.\d+)?)/);
    return {
      ...call,
      result: row.result,
      actual: actual ? Number(actual[1]) : call.actual,
    };
  });
}

/** Close a saved pick once its game is final. A missing box stays open. */
export async function closeFinished(date: string, card: LedgerCard): Promise<LedgerCard> {
  const rows = card.rows ?? [];
  const open = rows.filter((row) => !CLOSED.has(row.result));
  if (!open.length) return card;
  const needed = await Promise.all(rows.map(async (row) => (
    CLOSED.has(row.result) ? null : eventFor(row, date)
  )));
  const loaded = await Promise.all(needed.map(async (event) => (
    event ? boxFor(event.league, event.id) : null
  )));
  return { ...card, rows: rows.map((row, index) => apply(row, loaded[index] ?? null)) };
}
