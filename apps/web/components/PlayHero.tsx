import { PlayFigures } from "@/components/PlayFigures";
import { TeamMark } from "@/components/TeamMark";
import { apiGet } from "@/lib/api";
import { marketLabel } from "@/lib/format";
import { cleanPlayQuery, propFact, scoreFact, spreadFact } from "@/lib/playFact";
import { spreadChance } from "@/lib/playSentence";
import { clubFromName, club, type Club } from "@/lib/teams";

export type OpenedPlay = {
  kind: string;
  status?: string;
  risk?: string | null;
  title: string;
  detail: string;
  side: Club | null;
  price: number | null;
  chance: number | null;
  fact: string | null;
};

type Query = NonNullable<ReturnType<typeof cleanPlayQuery>>;

type AtsLike = {
  game_id?: string;
  ats_pick_label?: string | null;
  ats_team?: string | null;
  ats_side?: string | null;
  ats_line?: number | null;
  ats_probability?: number | null;
  p_home_cover?: number | null;
  p_away_cover?: number | null;
  pick_probability?: number | null;
  predicted_margin?: number | null;
  book_price?: number | null;
};

type PriceLike = {
  game_id?: string;
  player_id?: string | null;
  player_name?: string | null;
  team?: string | null;
  league_id?: string | null;
  pick?: string | null;
  market_id?: string | null;
  line?: number | null;
  book_price?: number | null;
  forecast?: { p_estimate?: number | null } | null;
  projection?: number | null;
  projection_games?: number | null;
  projection_unit?: string | null;
  projection_source?: string | null;
  player_average?: number | null;
};

type ScoreLike = {
  retrospective?: boolean;
  decision?: { recommended_bet?: unknown; research_candidate?: unknown; no_bet_reason?: string | null; current_actionability?: { status: string; reasons: string[] } | null } | null;
  game_id?: string;
  player_id?: string | null;
  player_name?: string | null;
  team?: string | null;
  league_id?: string | null;
  book_price?: number | null;
  locked?: boolean;
  forecast?: { p_estimate?: number | null } | null;
  desk_analysis?: { scouting_report?: { customer?: { why?: string | null; matchup?: string | null } | null } | null } | null;
};

/** The play named in the address, found among the plays the home page lists. Null when it cannot be found. */
export async function loadOpenedPlay(
  raw: { play?: string; player?: string; market?: string; date?: string },
  league: string,
  gameId: string,
  atsRow: AtsLike | null,
): Promise<OpenedPlay | null> {
  const query = cleanPlayQuery(raw);
  if (!query) return null;
  try {
    if (query.kind === "td") return await openScorer(query, league, gameId);
    const base = `league=${encodeURIComponent(league)}&date=${encodeURIComponent(query.date)}`;
    const board = await apiGet<{ locked?: boolean; spreads?: AtsLike[]; prices?: PriceLike[] }>(`/v1/best-bets?${base}`, 15000);
    if (query.kind === "spread") return openSpread(board.spreads || [], gameId, atsRow, league);
    return openProp(board.prices || [], query, gameId, league);
  } catch {
    return null;
  }
}

function openSpread(spreads: AtsLike[], gameId: string, atsRow: AtsLike | null, league: string): OpenedPlay | null {
  const row = spreads.find((item) => item.game_id === gameId);
  if (!row?.ats_pick_label) return null;
  const board = atsRow && (atsRow.game_id === gameId || !atsRow.game_id) ? atsRow : null;
  const sideCover = row.ats_side === "home" ? board?.p_home_cover : row.ats_side === "away" ? board?.p_away_cover : null;
  return {
    kind: "Spread",
    title: row.ats_pick_label,
    detail: "",
    side: row.ats_team ? clubFromName(row.ats_team, { league }) : null,
    price: row.book_price ?? null,
    chance: spreadChance(board?.ats_probability, sideCover, row.ats_probability, row.pick_probability),
    fact: spreadFact({
      ats_team: row.ats_team ?? board?.ats_team,
      ats_side: row.ats_side ?? board?.ats_side,
      ats_line: row.ats_line ?? board?.ats_line,
      predicted_margin: row.predicted_margin ?? board?.predicted_margin,
    }),
  };
}

function openProp(prices: PriceLike[], query: Query, gameId: string, league: string): OpenedPlay | null {
  const row = prices.find((item) => item.game_id === gameId && item.player_id === query.player && item.market_id === query.market);
  if (!row?.player_name) return null;
  const pick = row.pick || "";
  const detail = pick.toLowerCase().startsWith(row.player_name.toLowerCase()) ? pick.slice(row.player_name.length).trim() : pick;
  return {
    kind: marketLabel(row.market_id || ""),
    title: row.player_name,
    detail,
    side: row.team ? club(row.team, { league: row.league_id || league }) : null,
    price: row.book_price ?? null,
    chance: row.forecast?.p_estimate ?? null,
    fact: propFact(row),
  };
}

async function openScorer(query: Query, league: string, gameId: string): Promise<OpenedPlay | null> {
  const body = await apiGet<{ rows?: ScoreLike[] }>(
    `/v1/anytime-td/replay?league=${encodeURIComponent(league)}&date=${encodeURIComponent(query.date)}&detail=card`,
    15000,
  );
  const row = (body.rows || []).find((item) => item.game_id === gameId && item.player_id === query.player && !item.locked);
  if (!row?.player_name) return null;
  return {
    kind: "Anytime TD",
    status: `${row.retrospective !== false ? "Historical replay · " : ""}${row.decision?.recommended_bet ? "Recommended bet" : row.decision?.research_candidate ? "Research pick · no qualifying bet" : "Scorer forecast"}`,
    risk: row.decision?.current_actionability?.status === "unavailable" ? `Not currently actionable. ${row.decision.current_actionability.reasons.join(" ")}` : row.decision?.no_bet_reason,
    title: row.player_name,
    detail: "anytime touchdown",
    side: row.team ? club(row.team, { league: row.league_id || league }) : null,
    price: row.book_price ?? null,
    chance: row.forecast?.p_estimate ?? null,
    fact: scoreFact(row),
  };
}

/** The first thing on the game page: the play that was tapped, its two chances, and one fact. */
export function PlayHero({ play }: { play: OpenedPlay }) {
  return (
    <section aria-label="The play you opened" className="pick-card plate border-gold/30 p-4 sm:p-5">
      <p className="kicker">The play you opened · {play.kind}</p>
      {play.status ? <p className="mt-2 text-sm text-amber-200">{play.status}</p> : null}
      <div className="mt-3 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex min-w-0 items-center gap-3">
          {play.side?.logo ? <TeamMark team={play.side} size="md" tone="plain" /> : null}
          <div className="min-w-0">
            <p className="font-display text-3xl uppercase leading-none tracking-wide sm:text-4xl">{play.title}</p>
            {play.detail ? <p className="mt-2 text-sm text-paper/75">{play.detail}</p> : null}
          </div>
        </div>
        <PlayFigures price={play.price} chance={play.chance} />
      </div>
      {play.risk ? <p className="mt-3 text-sm text-amber-200">{play.risk}</p> : null}
      {play.fact ? <p className="mt-4 max-w-xl text-base leading-relaxed text-paper/85">{play.fact}</p> : null}
    </section>
  );
}
