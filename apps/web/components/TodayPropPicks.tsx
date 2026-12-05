"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { GradedScore } from "@/components/GradedScore";
import { LockedCall } from "@/components/LockedCall";
import type { PropPick, PropPickCard } from "@/lib/api";
import { kickoffParts, marketLabel, pct } from "@/lib/format";
import { withoutTrivialLines } from "@/lib/sameGame";
import { gradedStake } from "@/lib/stake";

function hasBoard(card: PropPickCard | null) {
  if (!card) return false;
  return (Array.isArray(card.day) && card.day.length > 0) || (Array.isArray(card.picks) && card.picks.length > 0);
}

export function TodayPropPicks({ league, date, gameId, market, initialCard = null, hideWhenEmpty = false }: {
  league: string; date: string; gameId?: string; market?: string; pending?: boolean; initialCard?: PropPickCard | null; hideWhenEmpty?: boolean;
}) {
  const [card, setCard] = useState(initialCard);
  const [error, setError] = useState(false);
  const [now, setNow] = useState(Date.now());
  const cardRef = useRef(initialCard);
  useEffect(() => { cardRef.current = card; }, [card]);
  useEffect(() => {
    let disposed = false;
    let controller: AbortController | null = null;
    setCard(initialCard);
    cardRef.current = initialCard;
    async function refresh() {
      controller?.abort();
      controller = new AbortController();
      const timer = setTimeout(() => controller?.abort(), 25000);
      try {
        const params = new URLSearchParams({ league, date });
        const response = await fetch(`/api/backend/v1/props/picks?${params}`, { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error("unavailable");
        const next: PropPickCard = await response.json();
        if (!disposed) { setCard(next); cardRef.current = next; setError(false); setNow(Date.now()); }
      } catch {
        if (!disposed && !hasBoard(cardRef.current)) setError(true);
      }
      finally { clearTimeout(timer); }
    }
    setError(false);
    if (!initialCard || initialCard.degraded) void refresh();
    const poll = setInterval(() => void refresh(), 60000);
    const clock = setInterval(() => setNow(Date.now()), 1000);
    return () => { disposed = true; controller?.abort(); clearInterval(poll); clearInterval(clock); };
  }, [league, date, initialCard]);
  if (error && !hasBoard(card)) {
    return <p role="status" className="text-sm text-mute">Published prices are not available right now.</p>;
  }
  if (!card) return <p className="text-sm text-mute">Checking published opportunities…</p>;
  const posted = Array.isArray(card.day);
  const source = posted ? card.day! : card.picks;
  const picks = withoutTrivialLines(source).filter(p => (!gameId || p.game_id === gameId) && (!market || p.market_id === market) &&
    !p.locked && (posted || (p.qualification?.eligible && p.qualification.valid_until && Date.parse(p.qualification.valid_until) > now)));
  if (!picks.length && (card.locked || source.some((pick) => pick.locked))) {
    return (
      <LockedCall
        title="Published calls are locked"
        detail="They open when the games kick off. Subscribers see them now."
      />
    );
  }
  if (!picks.length) {
    if (hideWhenEmpty) return null;
    return <p className="plate px-5 py-6 text-sm text-mute">No qualifying opportunity right now. A pick needs a verified price, sufficient data, and enough estimated value.</p>;
  }
  const upcomingLocked = card.locked || source.some((pick) => pick.locked);
  return <div className="space-y-3">
    {upcomingLocked ? (
      <LockedCall
        title="Upcoming calls are locked"
        detail="Graded calls stay on this page. Subscribers see the ones that have not kicked off."
      />
    ) : null}
    <h2 className="font-display text-3xl uppercase leading-none">Published prop selections</h2>
    <p className="text-sm text-mute">{date} · {tally(picks)}</p>
    <div className="grid gap-3 md:grid-cols-2">{picks.map(p => <PropResultCard key={p.pick_id || `${p.game_id}-${p.market_id}-${p.player_name}`} pick={p} />)}</div>
    <details className="rounded-xl border border-white/15 p-3"><summary className="cursor-pointer text-sm text-mute">Daily return at saved prices · one unit risked per pick</summary><div className="mt-3"><GradedScore {...gradedStake(picks.map((pick) => ({ result: pick.result, price: pick.book_price, units: pick.units })))} /></div></details>
  </div>;
}

function tally(picks: PropPick[]) {
  const wins = picks.filter(p => p.result === "win").length;
  const losses = picks.filter(p => p.result === "loss").length;
  const pushes = picks.filter(p => p.result === "push").length;
  const voids = picks.filter(p => p.result === "void").length;
  const pending = picks.length - wins - losses - pushes - voids;
  const parts = [`${wins} wins`, `${losses} losses`, `${pending} pending`];
  if (pushes) parts.push(`${pushes} pushes`);
  if (voids) parts.push(`${voids} voids`);
  return parts.join(" · ");
}

function PropResultCard({ pick }: { pick: PropPick }) {
  const won = pick.result === "win";
  const lost = pick.result === "loss";
  const label = won ? "Win" : lost ? "Loss" : pick.result === "push" ? "Push" : pick.result === "void" ? "Void" : "Pending";
  const actual = pick.actual == null ? "" : ` · Actual ${formatActual(pick.actual)}`;
  return (
    <Link href={`/games/${pick.game_id}`} className={`pick-card relative block rounded-xl border px-4 py-4 ${won ? "border-green-500 bg-green-950/50" : lost ? "border-red-500 bg-red-950/50" : "plate"}`}>
      {won || lost ? <span aria-label={won ? "Win" : "Loss"} className={`absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full text-xl font-bold ${won ? "bg-green-500 text-black" : "bg-red-500 text-white"}`}>{won ? "✓" : "✕"}</span> : null}
      <p className={`font-mono text-xs uppercase tracking-wide text-mute ${won || lost ? "pr-9" : ""}`}>
        {marketLabel(pick.market_id)}{pick.kickoff_utc ? ` · ${kickoffParts(pick.kickoff_utc).day}, ${kickoffParts(pick.kickoff_utc).time}` : ""}
        {pick.away_abbr && pick.home_abbr ? ` · ${pick.away_abbr} at ${pick.home_abbr}` : ""}
      </p>
      <p className="mt-2 text-sm text-gold">{pick.research_only ? "Research only" : "Published selection"}</p>
      <p className="mt-2 text-paper">{pick.sentence}</p>
      <p className="mt-3 text-sm text-paper">Saved odds {odds(pick.book_price)} · Estimated chance {pct(pick.p, 0)}</p>
      <p className="mt-1 text-xs text-mute">{pick.bookmaker || "Sportsbook unavailable"}{pick.stale ? " · Recheck current odds" : ""}</p>
      <p className={`mt-2 text-sm font-semibold ${won ? "text-green-300" : lost ? "text-red-300" : "text-mute"}`}>{label}{actual}</p>
    </Link>
  );
}

function odds(n: number) {
  return n > 0 ? `+${n}` : String(n);
}

function formatActual(value: number) {
  return Number.isInteger(value) ? String(value) : String(value);
}
