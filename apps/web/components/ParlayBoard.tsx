import Link from "next/link";
import { GradedScore } from "@/components/GradedScore";
import { TeamMark } from "@/components/TeamMark";
import type { ParlayLeg, ParlayTicket } from "@/lib/api";
import { american, kickoffParts, marketLabel, pct } from "@/lib/format";
import { gradedStake } from "@/lib/stake";
import { club } from "@/lib/teams";

export function ParlayBoard({ tickets, date }: { tickets: ParlayTicket[]; date?: string }) {
  return (
    <div className="space-y-4">
      <p className="text-sm text-mute">{date || "Selected day"} · {tally(tickets)}. Experimental research; estimated combined odds may span sportsbooks and are not a verified ticket quote.</p>
      {tickets.map((ticket, index) => {
        const tone = ticketTone(ticket.kind);
        const ticketMark = markOf(ticket.result);
        return (
          <article key={ticket.id} className={`pick-card plate px-4 py-4 sm:px-5 sm:py-5 ${ticketShell(ticketMark, tone.shell)}`}>
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div className="min-w-0">
                <p className="font-mono text-xs uppercase tracking-wide text-mute">
                  Research ticket {index + 1} · {ticket.legs.length} legs
                </p>
                <h2 className={`mt-2 font-display uppercase leading-[0.92] tracking-wide ${tone.title}`}>{ticket.title}</h2>
                <p className={resultClass(ticketMark)}>{resultLabel(ticketMark)}</p>
              </div>
              <div className="flex items-center gap-3">
                <GradeBadge mark={ticketMark} />
                <div><p className="text-xs text-mute">Estimated combined odds</p><p className={`mt-1 font-display leading-none ${tone.chance}`}>{american(ticket.price_american)}</p><p className="mt-2 text-xs text-mute">Estimated chance {ticket.joint_probability == null ? "—" : pct(ticket.joint_probability, 0)}</p></div>
              </div>
            </div>

            <ul className="mt-5 divide-y divide-white/10 border-y border-white/10">
              {ticket.legs.map((leg, legIndex) => {
                const mark = markOf(leg.result);
                return (
                  <li key={`${ticket.id}-${leg.outcome_id}-${legIndex}`}>
                    <Link href={`/games/${leg.game_id}`} className={`grid grid-cols-[1fr_auto] items-center gap-3 py-3 ${rowTint(mark)}`}>
                      <span className="flex min-w-0 items-center gap-3">
                        <TeamMark team={club(leg.team || leg.player_name, { league: leg.league_id })} size="sm" />
                        <span className="min-w-0">
                        <span className="block font-display text-2xl uppercase leading-none tracking-wide text-paper">
                          {leg.player_name}
                        </span>
                        <span className="mt-1 block font-mono text-xs uppercase tracking-wide text-mute">
                          {leg.team} · {legPick(leg)} · {leg.away_abbr} @ {leg.home_abbr} · {kickoffParts(leg.kickoff_utc).time}
                          {finalScore(leg)}
                        </span>
                        <span className={resultClass(mark)}>
                          {resultLabel(mark, leg.game_status)}
                          {actualText(leg)}
                        </span>
                        </span>
                      </span>
                      <span className="flex items-center gap-3">
                        <GradeBadge mark={mark} />
                        <span className="text-right font-mono text-xs uppercase tracking-wider text-mute">
                          {leg.book_price == null ? "—" : leg.book_price > 0 ? `+${leg.book_price}` : String(leg.book_price)}
                        </span>
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>

            {ticket.summary ? <details className="mt-4 text-sm"><summary className="cursor-pointer text-gold">Ticket reasoning and risks</summary><p className="mt-2 max-w-2xl leading-relaxed text-paper/80">{ticket.summary}</p></details> : null}
          </article>
        );
      })}
      {tickets.length ? <details className="rounded-xl border border-white/15 p-3"><summary className="cursor-pointer text-sm text-mute">Hypothetical returns at estimated combined odds</summary><div className="mt-3"><GradedScore {...gradedStake(tickets.map((ticket) => ({ result: ticket.result, price: ticket.price_american })))} /><p className="mt-2 text-xs text-mute">One unit means an equal stake on each research ticket. These estimates are separate from verified published singles.</p></div></details> : <div className="plate p-5 text-sm"><p>No research parlay is available for this date.</p><Link href="/ats" className="inline-flex min-h-11 items-center text-gold">Browse single-game picks →</Link></div>}
    </div>
  );
}

function ticketTone(kind: string) {
  if (kind === "lottery" || kind === "anytime_long") {
    return {
      title: "text-3xl text-flare",
      chance: "text-2xl text-flare",
      shell: "border-flare/40 bg-flare/[0.05]",
    };
  }
  if (kind === "long_shot") {
    return {
      title: "text-3xl text-flare",
      chance: "text-2xl text-flare",
      shell: "border-flare/25",
    };
  }
  if (kind === "best_chance" || kind === "spread" || kind === "game") {
    return {
      title: "text-3xl text-paper",
      chance: "text-2xl text-gold sm:text-3xl",
      shell: "border-gold/40",
    };
  }
  return {
    title: "text-3xl text-paper",
    chance: "text-2xl text-paper",
    shell: "",
  };
}

function legPick(leg: ParlayLeg) {
  if (leg.market_id === "anytime_td") return "Anytime TD";
  if (leg.market_id === "moneyline") return "Moneyline";
  if (leg.market_id === "point_spread") {
    if (leg.line == null) return "Spread";
    const line = leg.line > 0 ? `+${leg.line}` : String(leg.line);
    return `Spread ${line}`;
  }
  const side = leg.side === "under" ? "Under" : "Over";
  const line = leg.line == null ? "" : ` ${leg.line}`;
  return `${marketLabel(leg.market_id)} ${side}${line}`;
}

type Mark = "win" | "loss" | "push" | "void" | null;

function tally(tickets: ParlayTicket[]) {
  const marks = tickets.map((ticket) => markOf(ticket.result));
  const wins = marks.filter((mark) => mark === "win").length;
  const losses = marks.filter((mark) => mark === "loss").length;
  const pushes = marks.filter((mark) => mark === "push").length;
  const voids = marks.filter((mark) => mark === "void").length;
  const pending = marks.length - wins - losses - pushes - voids;
  const parts = [`${wins} wins`, `${losses} losses`, `${pending} pending`];
  if (pushes) parts.push(`${pushes} pushes`);
  if (voids) parts.push(`${voids} void`);
  return parts.join(" · ");
}

function markOf(result?: string | null): Mark {
  if (result === "win" || result === "correct" || result === "scored") return "win";
  if (result === "loss" || result === "miss" || result === "blank") return "loss";
  if (result === "push") return "push";
  if (result === "void") return "void";
  return null;
}

function resultLabel(mark: Mark, status?: string | null) {
  if (mark === "win") return "Win";
  if (mark === "loss") return "Loss";
  if (mark === "push") return "Push";
  if (mark === "void") return "Void";
  if (status === "final" || status === "post") return "Final — waiting on the stat";
  if (status === "in_progress") return "In progress";
  return "Pending";
}

function resultClass(mark: Mark) {
  const color = mark === "win" ? "text-green-300" : mark === "loss" ? "text-red-300" : "text-mute";
  return `mt-1 text-sm font-semibold ${color}`;
}

function ticketShell(mark: Mark, fallback: string) {
  if (mark === "win") return "border-green-500 bg-green-950/50";
  if (mark === "loss") return "border-red-500 bg-red-950/50";
  return fallback;
}

function rowTint(mark: Mark) {
  if (mark === "win") return "bg-green-950/30";
  if (mark === "loss") return "bg-red-950/30";
  return "";
}

function finalScore(leg: ParlayLeg) {
  if (leg.game_status !== "final" && leg.game_status !== "post") return "";
  if (leg.away_score == null || leg.home_score == null) return "";
  return ` · Final ${leg.away_score}–${leg.home_score}`;
}

function actualText(leg: ParlayLeg) {
  if (leg.actual == null || leg.market_id === "point_spread" || leg.market_id === "anytime_td") return "";
  const value = Number.isInteger(leg.actual) ? String(leg.actual) : String(leg.actual);
  const unit =
    leg.market_id === "receptions" ? "receptions" : leg.market_id === "rushing_yards" ? "rushing yards" : "receiving yards";
  return ` · ${value} ${unit}`;
}

function GradeBadge({ mark }: { mark: Mark }) {
  if (mark !== "win" && mark !== "loss") return null;
  const won = mark === "win";
  return (
    <span aria-label={won ? "Win" : "Loss"} className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xl font-bold ${won ? "bg-green-500 text-black" : "bg-red-500 text-white"}`}>
      {won ? "✓" : "✕"}
    </span>
  );
}
