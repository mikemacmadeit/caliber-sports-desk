"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { LockedCall } from "@/components/LockedCall";
import type { PropRow, TdCustomerExplanation, TdDecisionCandidate, TdDecisionRecord, TdDecisionLane } from "@/lib/api";
import { PropExplorer } from "@/components/PropExplorer";
import { TeamMark } from "@/components/TeamMark";
import { dayParts } from "@/lib/days";
import { browserGet, peekBrowserCache, rememberBrowserCache } from "@/lib/browserApi";
import { deskPickReason } from "@/lib/atdDeskTakes";
import { american, kickoffDate, kickoffParts, pct } from "@/lib/format";
import { stakeUnits } from "@/lib/stake";
import { presentTeam } from "@/lib/teams";

export type BoardPayload = { rows: PropRow[]; locked?: boolean; disclaimer?: string; refresh_status?: string; unavailable_games?: { game_id: string; reason: string }[];
  decision_record?: Partial<Record<TdDecisionLane, TdDecisionRecord>> };

function calledPath(league: string, date: string): string {
  const params = new URLSearchParams({ league, date, detail: "full" });
  return `/v1/anytime-td/replay?${params}`;
}

function boardPath(league: string, date: string): string {
  const params = new URLSearchParams({ market: "anytime_td", league, date });
  return `/v1/props?${params}`;
}

export function AnytimeTdBoard({
  league,
  date,
  today,
  candidateDates,
  emptyTitle,
  initialCalled,
  initialUnavailable,
  initialRefresh,
  initialDecisionRecord,
}: {
  league: string;
  date: string;
  today: string;
  candidateDates: string[];
  emptyTitle: string;
  initialCalled?: PropRow[];
  initialUnavailable?: { game_id: string; reason: string }[];
  initialRefresh?: string;
  initialDecisionRecord?: BoardPayload["decision_record"];
}) {
  const path = boardPath(league, date);
  const cached = peekBrowserCache<BoardPayload>(path);
  const cachedPicks = peekBrowserCache<BoardPayload>(calledPath(league, date));
  const seedPicks = initialCalled ?? cachedPicks?.rows ?? [];
  const [data, setData] = useState<BoardPayload | null>(cached);
  const [called, setCalled] = useState<PropRow[]>(seedPicks);
  const [unavailable, setUnavailable] = useState<NonNullable<BoardPayload["unavailable_games"]>>(
    initialUnavailable || cachedPicks?.unavailable_games || [],
  );
  const [error, setError] = useState<string | null>(null);
  const [oddsError, setOddsError] = useState<string | null>(null);
  const [resultFilter, setResultFilter] = useState("all");
  const [loading, setLoading] = useState(initialCalled === undefined && seedPicks.length === 0);
  const [refresh, setRefresh] = useState(0);
  const [scorerStatus, setScorerStatus] = useState<string | undefined>(initialRefresh);
  const seeded = useRef(initialCalled !== undefined);
  const [pricesOpen, setPricesOpen] = useState(false);
  const recordKey = `${league}:${date}`;
  const [decisionRecord, setDecisionRecord] = useState({ key: recordKey, value: initialDecisionRecord ?? cachedPicks?.decision_record });
  useEffect(() => {
    if (loading && !called.length) return;
    const refreshVisible = () => { if (document.visibilityState === "visible") setRefresh(n => n + 1); };
    const timer = setInterval(refreshVisible, 60000);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", refreshVisible); };
  }, [scorerStatus, refresh, loading, called.length]);

  useEffect(() => {
    if (seeded.current && refresh === 0) { seeded.current = false; return; }
    const ctrl = new AbortController();
    const warmPicks = peekBrowserCache<BoardPayload>(calledPath(league, date));
    const warm = peekBrowserCache<BoardPayload>(boardPath(league, date));
    if (warmPicks?.rows?.length) {
      setCalled(warmPicks.rows);
      setUnavailable(warmPicks.unavailable_games || []);
      setDecisionRecord({ key: recordKey, value: warmPicks.decision_record });
      setLoading(false);
      setError(null);
    } else if (!called.length && !(initialCalled?.length)) {
      setLoading(true);
      setError(null);
    }
    if (warm && (warm.rows?.length ?? 0) > 0) setData(warm);

    // Price research must not block the day's saved scorer cards.
    void browserGet<BoardPayload>(calledPath(league, date), ctrl.signal).then(locked => {
      if (ctrl.signal.aborted) return;
      rememberBrowserCache(calledPath(league, date), locked);
      setCalled(locked.rows || []);
      setUnavailable(locked.unavailable_games || []);
      setScorerStatus(locked.refresh_status);
      setDecisionRecord({ key: recordKey, value: locked.decision_record });
      setError(null);
    }).catch((err: unknown) => {
      if (!ctrl.signal.aborted) setError(err instanceof Error ? err.message : "Picks unavailable");
    }).finally(() => { if (!ctrl.signal.aborted) setLoading(false); });
    return () => ctrl.abort();
  }, [league, date, refresh]);

  useEffect(() => {
    if (!pricesOpen) return;
    const ctrl = new AbortController();
    void browserGet<BoardPayload>(boardPath(league, date), ctrl.signal).then(payload => {
      if (ctrl.signal.aborted) return;
      const rows = (payload.rows || []).filter(row => !row.kickoff_utc || kickoffDate(row.kickoff_utc) === date);
      setData({ ...payload, rows });
      setOddsError(null);
    }).catch((err: unknown) => {
      if (!ctrl.signal.aborted) setOddsError(err instanceof Error ? err.message : "Odds unavailable");
    });
    return () => ctrl.abort();
  }, [league, date, refresh, pricesOpen]);

  const deskPicks = useMemo(() => {
    return called.filter(row => !row.kickoff_utc || kickoffDate(row.kickoff_utc) === date)
      .sort((a, b) => String(a.kickoff_utc || "").localeCompare(String(b.kickoff_utc || "")));
  }, [called, date]);

  if (loading && !(data?.rows?.length) && !deskPicks.length) {
    return <p className="text-sm text-mute">Loading saved touchdown picks…</p>;
  }
  if (error && !(data?.rows?.length) && !deskPicks.length) {
    return (
      <div className="plate px-6 py-8">
        <p className="font-display text-4xl uppercase leading-none">Picks did not load</p>
        <p className="mt-3 max-w-xl text-sm text-mute">This is not an empty slate. <button onClick={() => setRefresh(n => n + 1)} className="underline">Retry</button></p>
      </div>
    );
  }
  if (!(data?.rows?.length) && !deskPicks.length && !unavailable.length) {
    const next = candidateDates.find((d) => d > date) ?? null;
    const nextParams = new URLSearchParams();
    if (league && league !== "all") nextParams.set("league", league);
    if (next && next !== today) nextParams.set("date", next);
    const nextHref = nextParams.size ? `/anytime-td?${nextParams}` : "/anytime-td";
    return (
      <div className="plate px-6 py-8">
        <p className="font-display text-4xl uppercase leading-none">Picks not published yet</p>
        <p className="mt-3 max-w-xl text-sm text-mute">{scorerStatus === "running" ? "Updating player research. This board will refresh automatically." : scorerStatus === "failed" ? "Research could not update. Please retry after the next refresh." : "No touchdown research is currently published for this date."}</p>
        {next ? (
          <Link href={nextHref} className="mt-4 inline-block font-display text-2xl uppercase tracking-wide text-gold">
            Open {dayParts(next).weekday} {dayParts(next).monthDay} →
          </Link>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-10">
      <section className="space-y-4">
        <p className="text-sm text-mute">Experimental scoring estimates. Research picks are not bets.</p>
        {error ? <p role="alert" className="text-heat">The replay could not refresh. Any cards shown are from the last successful load.</p> : null}
        {["stale", "stalled", "not_started"].includes(scorerStatus || "") ? <p role="status" className="text-sm text-amber-200">The scheduled update is overdue or has not completed. Check current playing status and odds.</p> : null}
        {scorerStatus === "running" ? <p role="status" className="text-sm text-mute">Saved picks are shown while the latest pregame checks update.</p> : scorerStatus === "failed" ? <p role="status" className="text-sm text-mute">The update failed. Showing the last saved picks with current availability checks.</p> : null}
        {deskPicks.length > 0 && deskPicks.every((row) => row.locked) ? (
          <LockedCall
            title="Touchdown picks are locked"
            detail="The name and the price open at kickoff. Finished results stay on the season record. Subscribers see the picks now."
          />
        ) : (
          <>
            {deskPicks.some((row) => row.locked) ? (
              <LockedCall
                title="The rest of the touchdown card is locked"
                detail="Finished games stay on the page. Subscribers see the names that have not kicked off."
              />
            ) : null}
            <DailyTdResults rows={deskPicks.filter((row) => !row.locked)} date={date} filter={resultFilter} onFilter={setResultFilter} />
          </>
        )}
        {deskPicks.length > 0 && deskPicks.every((row) => row.locked) ? null : deskPicks.length === 0 ? (
          <div className="plate px-5 py-5">
            <p className="font-display text-3xl uppercase leading-none">{scorerStatus === "running" ? "Updating touchdown picks" : "No combined pick available"}</p>
            <p className="mt-2 max-w-xl text-sm text-mute">
              {scorerStatus === "running" ? "The model is preparing this slate. Picks will appear automatically when the update finishes." : "No saved eligible player is available for this slate. See the game status below."}
            </p>
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {deskPicks.filter(row => !row.locked && cardMatchesResultFilter(row, resultFilter)).map((row) => (
              <DeskPickCard key={row.outcome_id} row={row} />
            ))}
          </div>
        )}
        <details className="rounded-xl border border-paper/15 p-4">
          <summary className="cursor-pointer text-sm font-semibold text-gold">Pregame records and hypothetical price returns</summary>
          <div className="mt-4 space-y-4">
            <RecommendationResults record={decisionRecord.key === recordKey ? decisionRecord.value?.recommended_bet : undefined} />
            <DailyDecisionResults rows={deskPicks} />
            <HypotheticalTdReturn rows={deskPicks} />
            <Link href="/track-record" className="inline-flex min-h-11 items-center text-sm text-gold">Open published results →</Link>
          </div>
        </details>
        {unavailable.length ? <details className="text-sm text-mute"><summary>{unavailable.length} games without a current pick</summary><ul className="mt-2 space-y-1">{unavailable.map(g => <li key={g.game_id}>{g.game_id}: {g.reason}</li>)}</ul></details> : null}
      </section>

      <details className="space-y-4" onToggle={event => setPricesOpen(event.currentTarget.open)}>
        <summary className="cursor-pointer font-display text-2xl text-gold">Compare all touchdown odds</summary>
        <div className="border-b border-white/10 pb-2">
          <h2 className="font-display text-4xl uppercase leading-none tracking-wide">The board</h2>
          <p className="mt-2 max-w-xl text-sm text-mute">Every priced touchdown chance for the day.</p>
        </div>
        {oddsError ? <p role="status" className="text-sm text-mute">The odds table could not refresh. Scorer picks and their results are loaded separately.</p> : null}
        {data?.locked && (data.rows || []).every((row) => row.locked) ? (
          <LockedCall
            title="The price board is locked"
            detail="Every line opens at kickoff. Subscribers see the board now."
          />
        ) : (
          pricesOpen ? <PropExplorer rows={(data?.rows || []).filter((row) => !row.locked)} mode="flat" /> : null
        )}
      </details>
    </div>
  );
}

function extraResult(row: PropRow, result: string) {
  const alternative = row.decision?.value_candidate;
  return Boolean(
    alternative &&
    alternative.player_id !== row.player_id &&
    row.decision_results?.value_candidate?.result === result,
  );
}

function mainResultFilter(row: PropRow): string {
  if (row.result === "void") return "void";
  if (["final", "post"].includes(row.game_status || "") && (row.result === "scored" || row.result === "blank")) return row.result;
  return "pending";
}

function alternateResultFilter(row: PropRow): string | null {
  const alternative = row.decision?.value_candidate;
  if (!alternative || alternative.player_id === row.player_id) return null;
  const result = row.decision_results?.value_candidate?.result;
  if (result === "void") return "void";
  if (["final", "post"].includes(row.game_status || "") && (result === "scored" || result === "blank")) return result;
  return "pending";
}

function cardMatchesResultFilter(row: PropRow, filter: string): boolean {
  if (filter === "all") return true;
  if (mainResultFilter(row) === filter) return true;
  return alternateResultFilter(row) === filter;
}

function DailyTdResults({ rows, date, filter, onFilter }: { rows: PropRow[]; date: string; filter: string; onFilter: (value: string) => void }) {
  const finals = rows.filter(r => ["final", "post"].includes(r.game_status || ""));
  const wins = finals.filter(r => r.result === "scored").length;
  const losses = finals.filter(r => r.result === "blank").length;
  const voids = rows.filter(r => r.result === "void").length;
  const pending = rows.length - wins - losses - voids;
  const awaiting = rows.filter(r => r.result === "awaiting_box").length;
  const alternatives = rows.filter(r => r.decision?.value_candidate && r.decision.value_candidate.player_id !== r.player_id);
  const alternateWins = finals.filter(r => extraResult(r, "scored")).length;
  const alternateLosses = finals.filter(r => extraResult(r, "blank")).length;
  const alternateVoids = alternatives.filter(r => extraResult(r, "void")).length;
  const alternatePending = alternatives.length - alternateWins - alternateLosses - alternateVoids;
  const scored = wins + alternateWins;
  const noTd = losses + alternateLosses;
  const open = pending + alternatePending;
  const voided = voids + alternateVoids;
  return <div className="rounded-xl border border-paper/15 p-3 text-sm" aria-label="Daily touchdown scorer results">
    <p className="text-mute">{date} · Scorer outcomes · not a betting return; includes labelled reruns</p>
    <p className="mt-1"><span className="text-green-300">{scored} scored</span> · <span className="text-red-300">{noTd} no TD</span> · {open} pending{voided ? ` · ${voided} void` : ""}</p>
    {awaiting ? <p className="mt-1 text-xs text-mute">{awaiting} final games await confirmed participation or box scores.</p> : null}
    <div className="mt-2 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Filter the day's scorer outcomes">
      {[["all", `All ${rows.length + alternatives.length}`], ["scored", `Scored ${scored}`], ["blank", `No TD ${noTd}`], ["pending", `Pending ${open}`], ["void", `Void ${voided}`]].map(([value, label]) =>
        <button key={value} type="button" aria-pressed={filter === value} onClick={() => onFilter(value)} className={`min-h-11 shrink-0 rounded border px-3 py-2 text-xs ${filter === value ? "border-gold bg-gold/10 text-gold" : "border-white/15 text-mute"}`}>{label}</button>)}
    </div>
  </div>;
}

function HypotheticalTdReturn({ rows }: { rows: PropRow[] }) {
  const units = gradedUnits(rows.filter(row => !row.locked && ["final", "post"].includes(row.game_status || "")));
  return <p className="text-xs text-mute">{units == null ? "No priced, graded selections." : `Displayed selections at saved prices: ${units.toFixed(2)} hypothetical units.`} One unit is the same stake on each selection. This exercise includes main selections, distinct alternates and labelled reruns with valid saved odds; it is not a verified betting return.</p>;
}

function gradedUnits(finals: PropRow[]): number | null {
  let total = 0;
  let priced = 0;
  const validPrice = (price: number | null | undefined): price is number => price != null && Number.isFinite(price) && Math.abs(price) >= 100;
  for (const row of finals) {
    if ((row.result === "scored" || row.result === "blank") && validPrice(row.book_price)) {
      total += stakeUnits(row.book_price, row.result === "scored");
      priced += 1;
    }
    const alternative = row.decision?.value_candidate;
    const alternate = row.decision_results?.value_candidate?.result;
    if (alternative && alternative.player_id !== row.player_id && (alternate === "scored" || alternate === "blank") && validPrice(alternative.american)) {
      total += stakeUnits(alternative.american, alternate === "scored");
      priced += 1;
    }
  }
  return priced ? Math.round(total * 10000) / 10000 : null;
}


function DeskPickCard({ row }: { row: PropRow }) {
  if (row.locked) {
    const when = kickoffParts(row.kickoff_utc);
    return (
      <article className="plate rounded-xl border p-5">
        <p className="text-xs text-mute">{row.away_abbr} at {row.home_abbr} · {when.day}, {when.time}</p>
        <div className="mt-4">
          <LockedCall title="This pick is locked" detail="The name and the price open at kickoff. Subscribers see them now." />
        </div>
      </article>
    );
  }
  const when = kickoffParts(row.kickoff_utc);
  const club = presentTeam({ abbreviation: row.team, mark: row.team_mark, league: row.league_id });
  const chance = row.forecast.p_estimate;
  const won = row.result === "scored", lost = row.result === "blank";
  const report = row.desk_analysis?.scouting_report;
  const decision = row.decision;
  const currentPolicy = hasRecommendationLanes(decision);
  const selected = decision?.selected ?? decision?.most_likely;
  const label = currentPolicy
    ? decision.recommended_bet ? "Recommended bet" : decision.research_candidate ? "Research pick" : "Scorer forecast"
    : report?.customer?.label || "Our touchdown pick";
  const risk = report?.customer?.main_risk || selected?.main_risk || report?.customer?.caution;
  const resultLabel = won ? (["final", "post"].includes(row.game_status || "") ? "Win · touchdown" : "Touchdown scored · awaiting final confirmation") : lost ? "Loss · no touchdown" : row.result === "void" ? "Void — excluded from wins and losses" : row.result === "awaiting_box" ? "Game finished - waiting for the player result" : row.game_status === "in_progress" ? "In progress" : null;
  return <article className={`pick-card relative rounded-xl border p-4 sm:p-5 ${won ? "border-green-500 bg-green-950/50" : lost ? "border-red-500 bg-red-950/50" : "plate"}`}>
    {won || lost ? <span aria-label={won ? "Win" : "Loss"} className={`absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full text-xl font-bold ${won ? "bg-green-500 text-black" : "bg-red-500 text-white"}`}>{won ? "\u2713" : "\u2715"}</span> : null}
    <p className="pr-8 text-xs text-mute">{row.league_id === "fbs" ? "College football" : "NFL"} · {row.away_abbr} at {row.home_abbr} · {when.day}, {when.time}</p>
    <div className="mt-4 flex items-center gap-3">
      <TeamMark team={club} size="sm" />
      <div className="min-w-0"><p className="text-xs font-semibold text-gold">Main selection · {label}</p>
        <Link href={`/games/${row.game_id}`} className="font-display text-3xl leading-tight hover:text-gold">{row.locked ? "Pregame pick locked" : row.player_name}</Link>
        {!row.locked ? <p className="mt-1 text-xs text-mute">{({QB:"Quarterback",RB:"Running back",FB:"Fullback",WR:"Wide receiver",TE:"Tight end"} as Record<string,string>)[row.position || ""] || row.position} · {row.team}</p> : null}
      </div>
    </div>
    {row.retrospective !== false && !row.locked ? <p className="mt-2 rounded border border-paper/20 px-2 py-1 text-xs text-paper/80">Historical replay · not an original pregame pick</p> : null}
    <div className="mt-4 grid grid-cols-2 gap-3 rounded-lg bg-black/15 p-3">
      <div><p className="text-xs text-mute">Estimated chance to score</p><p className="mt-1 font-display text-3xl text-gold">{chance == null ? "—" : pct(chance, 0)}</p></div>
      <div><p className="text-xs text-mute">Saved odds</p><p className="mt-1 font-mono text-2xl">{american(row.book_price)}</p></div>
    </div>
    {resultLabel || row.final_score ? <p className={`mt-3 text-sm font-semibold ${won ? "text-green-300" : lost ? "text-red-300" : "text-mute"}`}>{resultLabel}{row.final_score ? `${resultLabel ? " · " : ""}Final ${row.final_score}` : ""}</p> : null}
    {row.locked ? <p className="mt-4 text-sm text-mute">Sign in with a subscription to see the pick and explanation.</p> : <>
      {row.selection_readiness?.status === "provisional" ? <p className="mt-3 text-xs text-amber-200">{row.retrospective === false ? "Check playing status and role before kickoff." : "Playing status or role was not fully confirmed when this pick was made."}</p> : null}
      {currentPolicy && !decision.recommended_bet ? <p className="mt-3 text-sm text-amber-200">No qualifying bet. {decision.no_bet_reason || "The current evidence and price have not cleared every recommendation check."}</p> : null}
      {currentPolicy && !decision.recommended_bet ? decision.research_candidate ? <ResearchStatus candidate={decision.research_candidate} /> : <p className="mt-2 text-xs text-mute">Most likely scorer forecast. No researched choice passed the available evidence and price checks.</p> : null}
      {decision?.current_actionability?.status === "unavailable" ? <p role="status" className="mt-3 text-sm text-amber-200">Saved recommendation is not currently actionable. {decision.current_actionability.reasons.join(" ")}</p> : null}
      {decision?.current_actionability?.current_price != null && (decision.current_actionability.current_price !== row.book_price || decision.current_actionability.current_bookmaker !== row.bookmaker) ? <p className="mt-2 text-xs text-mute">Latest checked odds: {american(decision.current_actionability.current_price)} at {decision.current_actionability.current_bookmaker || "unknown sportsbook"}. The saved record keeps the original price.</p> : null}
      {report?.customer ? <PickHighlights copy={report.customer} /> : <p className="mt-3 text-sm text-paper/80">{deskPickReason(row)}</p>}
      {risk ? <p className="mt-3 text-xs text-amber-200">Main risk: {risk}</p> : null}
      <p className="mt-2 text-xs text-mute">Saved at {row.bookmaker || "unknown sportsbook"}{row.source_timestamp ? ` · checked ${kickoffParts(row.source_timestamp).day}, ${kickoffParts(row.source_timestamp).time}` : " · check time unavailable"}. Confirm current odds before using this pick.</p>
      <PriceNote candidate={selected} />
      {currentPolicy && decision.most_likely && decision.most_likely.player_id !== row.player_id ? <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-mute">Most likely scorer: {decision.most_likely.name}</summary>
        <p className="mt-1 text-xs text-mute">{pct(decision.most_likely.probability, 0)} chance · {american(decision.most_likely.american)} saved odds. This forecast is separate from the betting recommendation.</p>
        {decision.most_likely_comparison?.text ? <p className="mt-2 text-xs text-paper/80">{decision.most_likely_comparison.text}</p> : null}
      </details> : currentPolicy && decision.most_likely?.player_id === row.player_id && (decision.research_candidate || decision.recommended_bet) ? <p className="mt-3 text-xs text-mute">This player is also the most likely scorer in the saved forecast.</p> : null}
      {row.decision ? <PriceDecision row={row} /> : <p className="mt-4 border-t border-paper/15 pt-3 text-sm text-mute">Alternate unavailable. No second selection was saved.</p>}
      <PickAnalysis row={row} />
    </>}
  </article>;
}

function PickAnalysis({ row }: { row: PropRow }) {
  const [open, setOpen] = useState(false);
  const snapshot = analysisSnapshotKey(row);
  const [loaded, setLoaded] = useState<{ snapshot: string; row: PropRow } | null>(null);
  const detail = loaded?.snapshot === snapshot ? loaded.row : null;
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open || detail) return;
    const ctrl = new AbortController();
    setError(false);
    const params = new URLSearchParams({ league: row.league_id, date: kickoffDate(row.kickoff_utc), game_id: row.game_id, detail: "full" });
    browserGet<BoardPayload>(`/v1/anytime-td/replay?${params}`, ctrl.signal).then(payload => {
      if (ctrl.signal.aborted) return;
      const current = payload.rows.find(r => r.game_id === row.game_id && r.player_id === row.player_id && !r.locked);
      if (!current || analysisSnapshotKey(current) !== snapshot) throw new Error("Selection snapshot changed; refresh the board");
      setLoaded({ snapshot, row: current });
    }).catch(() => { if (!ctrl.signal.aborted) setError(true); });
    return () => ctrl.abort();
  }, [open, retry, snapshot]);
  const report = detail?.desk_analysis?.scouting_report;
  return <details className="mt-4 border-t border-paper/15 pt-3" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-semibold text-gold">Evidence, comparisons and sources</summary>
    {open && !detail ? error ? <p role="alert" className="mt-3 text-sm">Analysis unavailable or this selection has changed. <button className="underline" onClick={() => setRetry(n => n + 1)}>Retry</button></p> : <p role="status" className="mt-3 text-sm text-mute">Loading analysis…</p> : null}
    {open && detail ? <div className="mt-4 space-y-5">
      {report?.customer ? <CustomerDetails copy={report.customer} name={detail.player_name} /> : null}
      {detail.decision?.value_candidate?.customer ? <CustomerDetails copy={detail.decision.value_candidate.customer} name={detail.decision.value_candidate.name} /> : null}
      {detail.decision ? <PlayerComparison row={detail} /> : null}
      {report ? <ScoringCase row={detail} /> : null}
    </div> : null}
  </details>;
}

function PickHighlights({ copy }: { copy: TdCustomerExplanation }) {
  // These are the saved decision's evidence and qualifications. Positional totals
  // must not replace its opportunity-adjusted matchup or remove sample warnings.
  return <ul aria-label="Key reasons" className="mt-3 list-disc space-y-1.5 pl-4 text-sm leading-relaxed text-paper/85">
    {[copy.why, copy.matchup].filter(Boolean).map((fact, i) => <li key={i}>{fact}</li>)}
  </ul>;
}

function analysisSnapshotKey(row: PropRow): string {
  const decision = row.decision;
  const candidate = (value?: TdDecisionCandidate | null) => value && [value.player_id, value.probability,
    value.american, value.bookmaker, value.source_at, value.bet_qualified, value.qualification_blockers,
    value.research_basis, value.research_provisional, value.evidence_tier, value.football_case,
    value.stress_low, value.stress_high, value.conservative_expected_return];
  return JSON.stringify([row.league_id, row.game_id, row.player_id, row.forecast,
    row.book_price, row.bookmaker, row.source_timestamp, decision?.version, decision?.selection_kind,
    decision?.no_bet_reason, decision?.most_likely_comparison, candidate(decision?.selected), candidate(decision?.recommended_bet),
    candidate(decision?.research_candidate), candidate(decision?.most_likely), candidate(decision?.value_candidate),
    row.desk_analysis?.scouting_report?.customer]);
}

function hasRecommendationLanes(decision: PropRow["decision"]): decision is NonNullable<PropRow["decision"]> {
  return !!decision && ("recommended_bet" in decision || "research_candidate" in decision);
}

function ResearchStatus({ candidate }: { candidate: TdDecisionCandidate }) {
  if (candidate.bet_qualified) return null;
  return <p className="mt-2 text-xs text-mute">
    {candidate.research_basis === "point_estimate"
      ? "Football and price research using the saved point estimate. A conservative college probability range and validated betting edge are not established."
      : "Football and price research. This selection is not an approved betting recommendation."}
    {candidate.research_provisional ? " Playing status or current role still needs confirmation." : ""}
    {candidate.primary_research_blockers?.length ? ` Outside the primary research policy: ${candidate.primary_research_blockers.join(" ")}` : ""}
  </p>;
}

function PriceNote({ candidate }: { candidate?: TdDecisionCandidate | null }) {
  if (candidate?.research_basis === "point_estimate") return <p className="mt-2 text-xs text-amber-200">{candidate.price_status === "no_fresh_price" ? "Current verified odds are missing. " : ""}No conservative target price is available; the point-estimate price comparison is unvalidated.</p>;
  if (!candidate || candidate.price_supported) return null;
  const stale = candidate.price_status === "no_fresh_price";
  return <p className="mt-2 text-xs text-amber-200">
    {stale ? "Check current odds. " : ""}
    {candidate.minimum_american != null ? `Target odds: ${american(candidate.minimum_american)} or better.` : stale ? "" : candidate.stress_low === null ? "No conservative scoring range is available for a value check." : "Saved odds do not pass our value check."}
  </p>;
}

function CustomerDetails({ copy, name }: { copy: TdCustomerExplanation; name: string }) {
  return <section className="space-y-3 text-sm leading-relaxed">
    <h3 className="font-semibold text-paper">{name}</h3>
    <p className="text-paper/80">{copy.why}</p><p className="text-paper/80">{copy.matchup}</p>
    {copy.structured_evidence?.facts.length ? <ul aria-label="Saved source facts" className="list-disc space-y-2 pl-4 text-paper/80">{copy.structured_evidence.facts.map((fact, i) => <li key={i}>{fact.text}{fact.source || fact.window ? <span className="block text-xs text-mute">{[fact.source, fact.window].filter(Boolean).join(" · ")}{fact.estimated ? " · Estimated" : ""}</span> : null}</li>)}</ul> : copy.evidence?.length ? <ul className="list-disc space-y-2 pl-4 text-paper/80">{copy.evidence.map((fact, i) => <li key={i}>{fact}</li>)}</ul> : null}
    <p className="text-paper/75"><span className="font-semibold text-amber-200">The risk: </span>{copy.main_risk || copy.caution}</p>
    <p className="text-paper/80">{copy.price}</p>
    {copy.comparison ? <div><h4 className="font-semibold text-paper">{copy.comparison.heading}</h4><p className="mt-1 text-paper/80">{copy.comparison.text}</p></div> : null}
    <p className="text-xs text-mute">{copy.research_note}</p>
  </section>;
}

function DailyDecisionResults({ rows }: { rows: PropRow[] }) {
  const captured = rows.filter(r => !r.locked && r.retrospective === false && r.decision);
  if (!captured.length) return null;
  return <section aria-label="Separate pregame strategy records" className="grid gap-3 sm:grid-cols-2">
    {([['most_likely', 'Most-likely scorer outcomes'], ['research_candidate', 'Researched choice outcomes'], ['value_candidate', 'Research-alternative outcomes']] as const).map(([lane, label]) => {
      const results = captured.map(r => r.decision_results?.[lane]).filter(Boolean);
      if (!results.length) return null;
      const wins = results.filter(r => r?.result === 'scored').length;
      const losses = results.filter(r => r?.result === 'blank').length;
      const voids = results.filter(r => r?.result === 'void').length;
      const legacyQualified = captured.filter(r => !hasRecommendationLanes(r.decision) && r.decision_results?.value_candidate?.bet_qualified).length;
      return <div key={lane} className="rounded border border-paper/15 p-3 text-sm">
        <p className="font-semibold">{label}</p>
        <p className="mt-1">{wins} wins · {losses} losses · {results.length - wins - losses - voids} pending{voids ? ` · ${voids} void` : ""}</p>
        <p className="mt-1 text-xs text-mute">Picks saved before kickoff. Past-game reruns are excluded.</p>
        {lane !== 'most_likely' ? <p className="mt-1 text-xs text-mute">Research selections are not bets. {lane === 'value_candidate' && legacyQualified ? `${legacyQualified} older alternatives had qualifying saved prices under their original policy. ` : ""}Scorer results and betting returns are tracked separately.</p> : null}
      </div>;
    })}
  </section>;
}

function RecommendationResults({ record }: { record?: TdDecisionRecord }) {
  if (!record) return null;
  const units = record.hypothetical_unit_profit;
  const signedUnits = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}u`;
  return <section aria-label="Qualified pregame recommendation record" className="rounded border border-paper/20 p-4">
    <h3 className="font-semibold">Qualified pregame recommendations · hypothetical returns</h3>
    <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
      <div><p className="text-xs text-mute">Hypothetical net units</p><p className="mt-1 font-mono">{units == null ? "—" : signedUnits(units)}</p></div>
      <div><p className="text-xs text-mute">Return on stake</p><p className="mt-1 font-mono">{record.roi == null ? "—" : `${(record.roi * 100).toFixed(1)}%`}</p></div>
      <div><p className="text-xs text-mute">Settled stake</p><p className="mt-1 font-mono">{record.total_staked == null ? "—" : `${record.total_staked.toFixed(0)}u`}</p></div>
      <div><p className="text-xs text-mute">Maximum drawdown</p><p className="mt-1 font-mono">{record.max_drawdown == null ? "—" : `${record.max_drawdown.toFixed(2)}u`}</p></div>
    </div>
    <p className="mt-3 text-xs text-mute">{record.wins} wins · {record.losses} losses · {record.pending} pending. Hypothetical calculation with one unit (an equal stake) risked at each qualified pregame recommendation's saved price. This is not a verified betting return. Research picks, scorer forecasts, and past-game reruns are excluded.</p>
  </section>;
}

function PriceDecision({ row }: { row: PropRow }) {
  const d = row.decision;
  if (!d || row.locked) return null;
  const value = d.value_candidate;
  const settled = row.decision_results?.value_candidate?.result;
  return <section aria-label="Alternate selection" className="mt-4 border-t border-paper/15 pt-4 text-sm">
      {value && value.player_id !== row.player_id ? <div className={`relative rounded-lg p-3 ${settled === 'scored' ? 'border border-green-500 bg-green-950/40' : settled === 'blank' ? 'border border-red-500 bg-red-950/40' : 'bg-black/15'}`}>
        {settled === 'scored' || settled === 'blank' ? <span aria-label={settled === 'scored' ? 'Win' : 'Loss'} className={`absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full text-xl font-bold ${settled === 'scored' ? 'bg-green-500 text-black' : 'bg-red-500 text-white'}`}>{settled === 'scored' ? '\u2713' : '\u2715'}</span> : null}
        <p className="text-xs font-semibold uppercase tracking-wide text-gold">{hasRecommendationLanes(d) ? "Alternate · research only" : "Alternate pick"}</p>
        <div className="mt-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 pr-8"><p className="font-display text-2xl">{value.name}</p><p className="text-xs text-mute">{pct(value.probability, 0)} estimated chance · <span className="font-mono text-paper">{american(value.american)}</span> saved odds</p></div>
        <DecisionResult result={settled} />
        {value.customer ? <PickHighlights copy={value.customer} /> : <p className="mt-2 text-xs text-mute">Detailed reasoning was not saved with this pick.</p>}
        {hasRecommendationLanes(d) ? <ResearchStatus candidate={value} /> : null}
        {value.customer?.caution?.includes("before kickoff") || value.cautions?.some(c => /injury designation|playing status/i.test(c)) ? <p className="mt-2 text-xs text-amber-200">Check playing status before kickoff.</p> : null}
        <PriceNote candidate={value} />
      </div> : <p className="text-sm text-mute"><span className="font-semibold">Alternate unavailable. </span>{d.alternative_status === "withheld_availability" || d.alternative_status === "availability_update_pending" ? "Alternate is being updated after a playing-status change." : d.alternative_status === "no_supported_alternative" ? (d.alternative_note || "No second researched choice passed the available evidence and price checks.") : "A second eligible scorer is not available yet."}</p>}
  </section>;
}

function PlayerComparison({ row }: { row: PropRow }) {
  const d = row.decision;
  if (!d || row.locked || !d.alternatives.length) return null;
  return <details className="text-sm"><summary className="cursor-pointer font-semibold text-gold">Compare other players</summary>
      <div className="overflow-x-auto"><table className="w-full text-left text-xs"><caption className="sr-only">Scoring chances and saved odds for other players</caption>
        <thead className="text-mute"><tr><th scope="col" className="py-2">Player</th><th scope="col">Chance to score</th><th scope="col">Saved odds</th><th scope="col">Football case</th></tr></thead>
        <tbody>{d.alternatives.map(p => <tr key={p.player_id} className="border-t border-paper/10"><th scope="row" className="py-2 pr-2 font-normal">{p.name}</th><td>{pct(p.probability, 0)}</td><td>{american(p.american)}</td><td>{p.football_case?.reasons?.find(fact => ['scoring_area', 'historical_scoring_area', 'current_role'].includes(fact.kind))?.text || (p.football_case?.supported === false ? "A scoring-area role is not established in the saved evidence" : (p.research_rank?.advantages ?? []).map(a => ({opponent_scoring_area_weakness:'Opponent scoring-area weakness',opponent_channel_benchmark:'Overall channel matchup benchmark',quarterback_redzone_role:'QB red-zone connection',growing_role:'Growing role',concentrated_scoring_role:'Scoring-area role',game_script_role:'Game-script role'}[a] || a)).join('; ') || 'No distinct advantage established')}</td></tr>)}</tbody>
      </table></div>
      <p className="text-xs text-mute">Scorer outcomes are informational. Betting returns count only approved pregame recommendations at their saved prices.</p>
      </details>;
}

function DecisionResult({ result }: { result?: string }) {
  if (result === "void") return <p className="mt-1 text-xs text-mute">Void — excluded from the record</p>;
  if (result === "awaiting_box") return <p className="mt-1 text-xs text-mute">Waiting for confirmed participation</p>;
  if (result !== "scored" && result !== "blank") return null;
  return <p className={`mt-1 text-xs font-semibold ${result === "scored" ? "text-green-300" : "text-red-300"}`}>{result === "scored" ? "✓ Win · touchdown" : "✕ Loss · no touchdown"}</p>;
}

function ScoringCase({ row }: { row: PropRow }) {
  const report = row.desk_analysis?.scouting_report;
  if (row.locked || !report) return null;
  return (
    <details className="mt-4 border-t border-paper/15 pt-3">
      <summary className="cursor-pointer text-sm font-semibold text-gold">See the detailed stats and sources</summary>
      <div className="mt-3 space-y-4 text-sm">
        {report.case ? <section className="space-y-3">
          <p className="font-semibold text-paper">{report.case.thesis}</p>
          <h3 className="font-semibold text-paper">The case for this player</h3>
          <ul className="list-disc space-y-2 pl-4 text-paper/80">{report.case.support.map((fact, i) => <li key={i}>{fact}</li>)}</ul>
          <h3 className="font-semibold text-amber-200">Model checks and limitations</h3>
          <ul className="list-disc space-y-2 pl-4 text-paper/75">{report.case.counter.map((fact, i) => <li key={i}>{fact}</li>)}</ul>
          <p className="rounded border border-paper/20 p-3">{report.case.verdict}</p>
          {report.case.paths.length ? <div className="overflow-x-auto"><table className="w-full text-left text-xs">
            <caption className="py-2 text-left font-semibold">Projected scoring opportunities — estimates, not guaranteed touches</caption>
            <thead><tr className="text-mute"><th scope="col">Path</th><th scope="col">Opportunities</th><th scope="col">Team share</th><th scope="col">Opponent conversion vs league</th></tr></thead>
            <tbody>{report.case.paths.map(path => <tr key={path.path} className="border-t border-paper/10">
              <th scope="row" className="py-2 pr-2 font-normal">{path.label}</th>
              <td>{path.projected_opportunities.toFixed(1)}</td><td>{pct(path.share, 0)}</td>
              <td>{path.opponent_rate_ratio.toFixed(2)}×<span className="block text-mute">{path.opponent_position_sample.toFixed(0)} prior opportunities</span></td>
            </tr>)}</tbody></table></div> : null}
        </section> : null}
        <p className="text-xs text-mute">{report.frozen_inputs_only ? "Explanation of saved inputs" : "Analysis captured with this prediction"}{report.information_cutoff ? ` · Information cutoff ${report.information_cutoff}` : " · Cutoff not recorded"}</p>
        {([
          ["Current role & scoring-area work", report.role],
          ["Offense against defense", report.matchup],
          ["Team scoring & game script", report.game_script],
          ["Availability & personnel checks", report.checks],
        ] as [string, string[]][]).map(([title, facts]) => facts.length ? <section key={title}>
          <h3 className="font-semibold text-paper">{title}</h3>
          <ul className="mt-2 list-disc space-y-2 pl-4 text-paper/75">{facts.map((fact, i) => <li key={i}>{fact}</li>)}</ul>
        </section> : null)}
        <section>
          <h3 className="font-semibold text-paper">Why this player over the alternatives?</h3>
          <p className="mt-1 text-xs text-mute">{report.comparison}</p>
          {report.alternatives.length ? <div className="mt-2 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <caption className="sr-only">Other eligible scorers from the same prediction</caption>
              <thead className="text-mute"><tr><th scope="col" className="py-2">Player</th><th scope="col">Chance</th><th scope="col">Odds</th><th scope="col">Team points</th></tr></thead>
              <tbody>{report.alternatives.map(p => <tr key={p.player_id} className="border-t border-paper/10">
                <th scope="row" className="py-2 pr-2 font-normal">{p.name} · {p.team}<span className="mt-1 block text-xs text-mute">{p.role}</span>{p.policy_excluded ? <span className="mt-1 block text-xs text-amber-300">Excluded by team-total preference</span> : null}</th>
                <td>{pct(p.probability, 0)}</td><td>{american(p.price.american)}</td><td>{p.team_implied_points?.toFixed(1) ?? "Unknown"}</td>
              </tr>)}</tbody>
            </table>
          </div> : null}
        </section>
        <section>
          <h3 className="font-semibold text-paper">Scoring chance versus price</h3>
          <p className="mt-1 text-paper/75">Model fair odds: {american(report.price.fair_american)}. {report.price.break_even == null ? "No recorded player price for a value comparison." : `Recorded ${american(report.price.american)} needs ${pct(report.price.break_even, 0)} to break even; estimated model edge ${((report.price.estimated_edge ?? 0) * 100).toFixed(1)} percentage points.`}</p>
          <p className="mt-1 text-xs text-mute">{report.price.note}</p>
        </section>
        <section>
          <h3 className="font-semibold text-paper">What we still cannot verify</h3>
          <ul className="mt-2 list-disc space-y-1 pl-4 text-mute">{report.gaps.map((gap, i) => <li key={i}>{gap}</li>)}</ul>
        </section>
        <p className="text-xs text-mute">{report.model_note}</p>
        {report.sources.length ? <p className="text-xs text-mute">Sources: {report.sources.map((source, i) => <span key={i}>{i ? " · " : ""}{source.url ? <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.label}</a> : source.label}</span>)}</p> : null}
      </div>
    </details>
  );
}
