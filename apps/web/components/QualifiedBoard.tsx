import Link from "next/link";
import { GradedScore } from "@/components/GradedScore";
import { kickoffParts, marketLabel } from "@/lib/format";
import { PlayFigures } from "@/components/PlayFigures";
import { gradedStake } from "@/lib/stake";
import { spreadSupportLabel } from "@/lib/calls";

export type QualifiedSpread = {
  game_id: string;
  league_id?: string;
  kickoff_utc?: string | null;
  game_status?: string | null;
  home_score?: number | null;
  away_score?: number | null;
  away_team?: string | null;
  home_team?: string | null;
  ats_pick_label?: string | null;
  ats_pick_result?: "correct" | "miss" | "push" | string | null;
  edge_points?: number | null;
  book_price?: number | null;
  pick_probability?: number | null;
};

export type QualifiedPrice = {
  game_id: string;
  player_name?: string | null;
  away_abbr?: string | null;
  home_abbr?: string | null;
  market_id?: string | null;
  book_price?: number | null;
  bookmaker?: string | null;
  kickoff_utc?: string | null;
  result?: string | null;
  actual?: number | null;
  game_status?: string | null;
  pick?: string | null;
  forecast?: { p_estimate?: number | null };
};

export function QualifiedBoard({
  spreads,
  prices,
  date,
}: {
  spreads: QualifiedSpread[];
  prices: QualifiedPrice[];
  date?: string;
}) {
  const cards = [
    ...spreads.map((row) => tone(row.ats_pick_result)),
    ...prices.map((row) => tone(row.result)),
  ];
  const wins = cards.filter((item) => item === "win").length;
  const losses = cards.filter((item) => item === "loss").length;
  const pushes = cards.filter((item) => item === "push").length;
  const voids = prices.filter((row) => row.result === "void").length;
  const pending = cards.length - wins - losses - pushes - voids;
  const parts = [`${wins} wins`, `${losses} losses`, `${pending} pending`];
  if (pushes) parts.push(`${pushes} pushes`);
  if (voids) parts.push(`${voids} void`);
  const stake = gradedStake([
    ...spreads.map((row) => ({ result: row.ats_pick_result, price: row.book_price })),
    ...prices.map((row) => ({ result: row.result, price: row.book_price })),
  ]);

  return (
    <div className="space-y-4">
      <p className="text-sm text-mute">{date || "Selected day"} · {parts.join(" · ")}</p>
      {spreads.length > 0 ? (
        <section className="space-y-3">
          <h2 className="font-display text-3xl uppercase leading-none tracking-wide">Published spreads</h2>
          <div className="grid gap-3 md:grid-cols-2">
            {spreads.map((row) => (
              <SpreadCard key={row.game_id} row={row} />
            ))}
          </div>
        </section>
      ) : null}
      {prices.length > 0 ? (
        <section className="space-y-3">
          <h2 className="font-display text-3xl uppercase leading-none tracking-wide">Published player props</h2>
          <div className="grid gap-3 md:grid-cols-2">
            {prices.map((row) => (
              <PriceCard key={`${row.game_id}-${row.market_id}-${row.player_name}-${row.pick}`} row={row} />
            ))}
          </div>
        </section>
      ) : null}
      <details className="rounded-xl border border-white/15 p-3"><summary className="cursor-pointer text-sm text-mute">Daily return at saved prices · one unit risked per pick</summary><div className="mt-3"><GradedScore wins={stake.wins} losses={stake.losses} units={stake.units} /></div></details>
    </div>
  );
}

function SpreadCard({ row }: { row: QualifiedSpread }) {
  const mark = tone(row.ats_pick_result);
  const final = row.game_status === "final" && row.home_score != null && row.away_score != null;
  return (
    <Link href={`/games/${row.game_id}`} className={boxClass(mark)}>
      <GradeBadge mark={mark} />
      <p className={`font-mono text-xs uppercase tracking-wide text-mute ${mark ? "pr-9" : ""}`}>
        Spread{row.league_id ? ` · ${row.league_id}` : ""}
        {row.edge_points != null ? ` · ${spreadSupportLabel(row.edge_points)}` : ""}
      </p>
      <p className="mt-2 font-display text-3xl uppercase leading-none tracking-wide">{row.ats_pick_label}</p>
      <div className="mt-3"><PlayFigures price={row.book_price} chance={row.pick_probability} /></div>
      <p className="mt-2 text-sm text-paper/70">
        {row.away_team} at {row.home_team}
        {final ? ` · Final ${row.away_score}–${row.home_score}` : ""}
      </p>
      <p className={resultClass(mark)}>{resultLabel(mark, row.game_status)}</p>
    </Link>
  );
}

function PriceCard({ row }: { row: QualifiedPrice }) {
  const mark = tone(row.result);
  const when = row.kickoff_utc ? kickoffParts(row.kickoff_utc) : null;
  const chance = row.forecast?.p_estimate;
  return (
    <Link href={`/games/${row.game_id}`} className={boxClass(mark)}>
      <GradeBadge mark={mark} />
      <p className={`font-mono text-xs uppercase tracking-wide text-mute ${mark ? "pr-9" : ""}`}>
        {marketLabel(row.market_id || "")}
        {row.away_abbr && row.home_abbr ? ` · ${row.away_abbr} at ${row.home_abbr}` : ""}
        {when ? ` · ${when.time}` : ""}
      </p>
      <p className="mt-2 font-display text-3xl uppercase leading-none tracking-wide">{row.player_name}</p>
      <p className="mt-2 text-sm text-paper/80">{row.pick}</p>
      <div className="mt-3"><PlayFigures price={row.book_price} chance={chance} /></div>
      <p className="mt-2 text-xs text-mute">Saved at {row.bookmaker || "unknown sportsbook"}</p>
      <p className={resultClass(mark)}>
        {resultLabel(mark, row.game_status, row.result)}
        {row.result === "void" ? "" : actualText(row)}
      </p>
    </Link>
  );
}

function tone(result?: string | null): "win" | "loss" | "push" | null {
  if (result === "win" || result === "correct" || result === "scored") return "win";
  if (result === "loss" || result === "miss" || result === "blank") return "loss";
  if (result === "push") return "push";
  return null;
}

function actualText(row: QualifiedPrice) {
  if (row.actual == null) return "";
  const value = Number.isInteger(row.actual) ? String(row.actual) : String(row.actual);
  const unit =
    row.market_id === "receptions" ? "receptions" : row.market_id === "rushing_yards" ? "rushing yards" : "receiving yards";
  return ` · ${value} ${unit}`;
}

function resultLabel(mark: "win" | "loss" | "push" | null, status?: string | null, result?: string | null) {
  if (result === "void") return "Void · did not play";
  if (mark === "win") return "Win";
  if (mark === "loss") return "Loss";
  if (mark === "push") return "Push";
  if (status === "final") return "Final — waiting on the stat";
  if (status === "in_progress") return "In progress";
  return "Pending";
}

function boxClass(mark: "win" | "loss" | "push" | null) {
  const color = mark === "win" ? "border-green-500 bg-green-950/50" : mark === "loss" ? "border-red-500 bg-red-950/50" : "plate";
  return `pick-card relative block rounded-xl border px-4 py-4 ${color}`;
}

function resultClass(mark: "win" | "loss" | "push" | null) {
  const color = mark === "win" ? "text-green-300" : mark === "loss" ? "text-red-300" : "text-mute";
  return `mt-2 text-sm font-semibold ${color}`;
}

function GradeBadge({ mark }: { mark: "win" | "loss" | "push" | null }) {
  if (mark !== "win" && mark !== "loss") return null;
  const won = mark === "win";
  return (
    <span aria-label={won ? "Win" : "Loss"} className={`absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full text-xl font-bold ${won ? "bg-green-500 text-black" : "bg-red-500 text-white"}`}>
      {won ? "✓" : "✕"}
    </span>
  );
}
