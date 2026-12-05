import Link from "next/link";
import { RecChip, EvChip, Interval, LeagueBadge, TierChip } from "@/components/StatusChips";
import { TeamMark } from "@/components/TeamMark";
import type { PriceFreshness, PropRow } from "@/lib/api";
import { american, kickoff, marketLabel } from "@/lib/format";
import { presentTeam } from "@/lib/teams";

function gradeTone(result: string | undefined) {
  if (result === "win" || result === "scored") return "win";
  if (result === "loss" || result === "blank") return "loss";
  return null;
}

function GradeMark({ tone }: { tone: "win" | "loss" | null }) {
  if (!tone) return null;
  const won = tone === "win";
  return (
    <span aria-label={won ? "Win" : "Loss"} className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-xl font-bold ${won ? "bg-green-500 text-black" : "bg-red-500 text-white"}`}>
      {won ? "✓" : "✕"}
    </span>
  );
}

function NeedsPrice() {
  return <span className="font-mono text-xs uppercase tracking-wider text-mute">Odds unavailable</span>;
}

function situationLine(codes: string[] | undefined) {
  if (!codes?.length) return null;
  const bits: string[] = [];
  if (codes.includes("RULED_OUT")) bits.push("Out");
  if (codes.includes("CURRENT_ROLE")) bits.push("Backup, this week's touches");
  if (codes.includes("MATCHUP")) bits.push("This defense");
  if (codes.includes("WEATHER")) bits.push("Wind or rain");
  return bits.length ? bits.join(" · ") : null;
}

export function PriceFreshnessBadge({ freshness }: { freshness?: PriceFreshness }) {
  if (!freshness || freshness.status === "missing") {
    return (
      <div className="mt-1 font-mono text-xs uppercase tracking-wider text-mute">Price time unavailable</div>
    );
  }
  const age =
    freshness.age_minutes == null
      ? "—"
      : freshness.age_minutes < 60
        ? `${Math.round(freshness.age_minutes)}m ago`
        : `${(freshness.age_minutes / 60).toFixed(1)}h ago`;
  const stale = freshness.status === "stale" || !freshness.is_current_opportunity;
  return (
    <div
      className={`mt-1 font-mono text-xs uppercase tracking-wider ${
        stale ? "text-heat" : "text-mute"
      }`}
      title={freshness.source_timestamp || freshness.captured_at || undefined}
    >
      {stale ? "Recheck odds" : "Checked"} · {age}
    </div>
  );
}

export function PropTable({ rows, call }: { rows: PropRow[]; call?: "scorer" }) {
  if (!rows.length) {
    return (
      <div className="plate px-5 py-8 text-sm text-mute">
        Nothing on this filter. Widen the league or switch the market.
      </div>
    );
  }
  return (
    <>
    <div className="space-y-3 md:hidden">
      {rows.map((r) => {
        const club = presentTeam({ abbreviation: r.team, mark: r.team_mark, league: r.league_id });
        const pick = r.pick || `${marketLabel(r.market_id)} ${r.side}${r.line != null ? ` ${r.line}` : ""}`;
        const tone = gradeTone(r.result);
        return (
          <Link key={r.outcome_id} href={`/games/${r.game_id}`} className={`pick-card relative block rounded-xl border px-4 py-4 ${tone === "win" ? "border-green-500 bg-green-950/50" : tone === "loss" ? "border-red-500 bg-red-950/50" : "plate"}`}>
            <GradeMark tone={tone} />
            <div className="flex items-start justify-between gap-3">
              <div className="flex min-w-0 items-center gap-2">
                <TeamMark team={club} size="sm" />
                <div className="min-w-0">
                  <p className="font-display text-2xl uppercase leading-none tracking-wide">{r.player_name}</p>
                  <p className="mt-1 truncate text-sm text-mute">
                    {r.team} vs {r.opponent}
                  </p>
                </div>
              </div>
              <RecChip status={call ?? r.forecast.recommendation_status} />
            </div>
            <p className={`mt-3 font-display text-xl uppercase leading-none tracking-wide ${r.model_lean ? "text-gold" : "text-paper"}`}>
              {pick}
            </p>
            <div className="mt-3 flex flex-wrap items-end justify-between gap-3">
              <div><p className="mb-1 text-xs text-mute">Estimated chance</p>{r.forecast.p_estimate == null ? <p className="text-sm text-mute">Unavailable</p> : <Interval p={r.forecast.p_estimate} lo={r.forecast.confidence_interval?.[0] ?? r.forecast.p_estimate} hi={r.forecast.confidence_interval?.[1] ?? r.forecast.p_estimate} />}</div>
              <div className="text-right">
                <p className="mb-1 text-xs text-mute">Saved odds</p>
                {r.book_price == null ? (
                  <NeedsPrice />
                ) : (
                  <p className="font-mono text-base text-paper">{american(r.book_price)}</p>
                )}
              </div>
            </div>
            <p className="mt-3 text-sm text-mute">{r.forecast.research_only || r.data_tier === "research" ? "Research only · " : ""}Availability: {(r.forecast.availability_status ?? "unknown").replaceAll("_", " ")}</p>
            <PriceFreshnessBadge freshness={r.price_freshness || r.forecast.price_freshness} />
            <p className={`mt-2 text-sm font-semibold ${tone === "win" ? "text-green-300" : tone === "loss" ? "text-red-300" : "text-mute"}`}>{resultLabel(r.result)}</p>
          </Link>
        );
      })}
    </div>
    <div className="plate hidden overflow-x-auto md:block">
      <table className="w-full min-w-[980px] text-left text-sm">
        <thead className="font-mono text-xs uppercase tracking-wide text-mute">
          <tr className="border-b border-white/10 bg-black/30">
            <th className="px-4 py-3 font-medium">Player</th>
            <th className="px-4 py-3 font-medium">Pick</th>
            <th className="px-4 py-3 font-medium">Estimated chance</th>
            <th className="px-4 py-3 font-medium">Saved odds</th>
            <th className="px-4 py-3 font-medium">EV</th>
            <th className="px-4 py-3 font-medium">Haircut</th>
            <th className="px-4 py-3 font-medium">Selection status</th>
            <th className="px-4 py-3 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const hot = (r.forecast.ev_after_haircut ?? -1) >= 0.04;
            const club = presentTeam({ abbreviation: r.team, mark: r.team_mark, league: r.league_id });
            const tone = gradeTone(r.result);
            return (
              <tr
                key={r.outcome_id}
                className={`border-b border-white/5 last:border-0 ${
                  tone === "win" ? "bg-green-950/40" : tone === "loss" ? "bg-red-950/40" : hot ? "bg-gold/[0.05]" : "hover:bg-white/[0.03]"
                }`}
              >
                <td className="px-4 py-3">
                  <Link href={`/games/${r.game_id}`} className="group">
                    <div className="flex items-center gap-2">
                      <TeamMark team={club} size="sm" />
                      <LeagueBadge league={r.league_id} />
                      <TierChip tier={r.data_tier || r.forecast.data_tier} />
                      <span className="font-medium group-hover:text-gold">{r.player_name}</span>
                    </div>
                    <div className="mt-1 font-mono text-xs uppercase tracking-wider text-mute">
                      {r.team} vs {r.opponent} · {kickoff(r.kickoff_utc)}
                    </div>
                    {r.research_signal ? (
                      <div className="mt-1 max-w-xs text-xs leading-snug text-gold">
                        {r.research_signal.market_id
                          ? `${r.research_signal.market_id} opportunity`
                          : `${r.research_signal.metric ?? "signal"} ${r.research_signal.direction ?? ""}`.trim()}{" "}
                        · {r.research_signal.validation_status}. Not a model input.
                      </div>
                    ) : null}
                  </Link>
                </td>
                <td className="px-4 py-3 text-paper/90">
                  <div className="flex items-start gap-2">
                    <GradeMark tone={tone} />
                    <div
                      className={`font-display text-2xl uppercase leading-none tracking-wide ${
                        r.model_lean ? "text-gold" : "text-paper"
                      }`}
                    >
                      {r.pick || `${marketLabel(r.market_id)} ${r.side}${r.line != null ? ` ${r.line}` : ""}`}
                    </div>
                  </div>
                  <p className={`mt-2 text-sm ${tone === "win" ? "text-green-300" : tone === "loss" ? "text-red-300" : "text-mute"}`}>{resultLabel(r.result)}</p>
                  {r.projection != null ? (
                    <div className="mt-1 font-mono text-xs uppercase tracking-wider text-mute">
                      Projects {r.projection} {r.projection_unit || ""}
                      {r.projection_games ? ` · last ${r.projection_games} played` : ""}
                      {r.model_lean === true ? " · model side" : r.model_lean === false ? " · other side" : ""}
                    </div>
                  ) : (
                    <div className="mt-1 font-mono text-xs uppercase tracking-wider text-mute">
                      {marketLabel(r.market_id)}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">
                  {r.forecast.p_estimate == null ? <span className="text-mute">Unavailable</span> : <Interval p={r.forecast.p_estimate} lo={r.forecast.confidence_interval?.[0] ?? r.forecast.p_estimate} hi={r.forecast.confidence_interval?.[1] ?? r.forecast.p_estimate} />}
                </td>
                <td className="px-4 py-3 font-mono text-base text-paper">
                  {r.book_price == null ? (
                    <span className="text-xs uppercase tracking-wider text-mute">No book price</span>
                  ) : (
                    <>
                      {american(r.book_price)}
                      <div className="text-xs uppercase tracking-wider text-mute">
                        {r.bookmaker || "book"}
                      </div>
                      <PriceFreshnessBadge
                        freshness={r.price_freshness || r.forecast.price_freshness}
                      />
                    </>
                  )}
                </td>
                <td className="px-4 py-3">
                  {r.book_price == null ? <NeedsPrice /> : <EvChip ev={r.forecast.ev} />}
                </td>
                <td className="px-4 py-3">
                  {r.book_price == null ? <NeedsPrice /> : <EvChip ev={r.forecast.ev_after_haircut} />}
                </td>
                <td className="px-4 py-3">
                  <RecChip status={call ?? r.forecast.recommendation_status} />
                  {(r.forecast.research_only || r.data_tier === "research") && (
                    <div className="mt-1 font-mono text-xs uppercase tracking-wider text-gold">
                      Research only
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">
                  <div
                    className="whitespace-nowrap font-mono text-xs uppercase tracking-wider"
                    title={(r.forecast.reason_codes ?? []).join(" · ")}
                  >
                    {(r.forecast.availability_status ?? "unknown").replaceAll("_", " ")}
                  </div>
                  <div className="mt-1 font-mono text-xs uppercase tracking-wider text-mute">
                    {r.forecast.model_version}
                  </div>
                  {situationLine(r.forecast.reason_codes) ? (
                    <div className="mt-1 max-w-[16rem] font-mono text-xs uppercase tracking-wider text-paper/70">
                      {situationLine(r.forecast.reason_codes)}
                    </div>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
    </>
  );
}

function resultLabel(result?: string) {
  if (result === "win" || result === "scored") return "Win";
  if (result === "loss" || result === "blank") return "Loss";
  if (result === "push") return "Push";
  if (result === "void") return "Void";
  if (result === "awaiting_box") return "Pending · awaiting confirmed result";
  return "Pending";
}
