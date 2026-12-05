"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { MatchupLockup } from "@/components/MatchupLockup";
import { percent } from "@/components/PlayFigures";
import { TeamMark } from "@/components/TeamMark";
import { browserGet } from "@/lib/browserApi";
import { useWatchlist } from "@/lib/useWatchlist";
import { useBoardResource } from "@/lib/useBoardResource";
import { findBookmark } from "@/lib/bookmarkIdentity";
import type { DeskGame, DeskMark, SavedSelection } from "@/lib/desk";
import { odds } from "@/lib/desk";
import { kickoffParts, marketLabel } from "@/lib/format";
import { club, clubFromName, presentTeam, type Club } from "@/lib/teams";
import { playHref, propFact, scoreFact, spreadFact } from "@/lib/playFact";
import {
  matchGrade,
  money,
  profitDollars,
  slipId,
  spreadChance,
  type PlayGrade,
} from "@/lib/playSentence";

type SpreadPlay = {
  game_id: string;
  kickoff_utc?: string | null;
  away_team?: string | null;
  home_team?: string | null;
  away_abbr?: string | null;
  home_abbr?: string | null;
  away_mark?: DeskMark | null;
  home_mark?: DeskMark | null;
  ats_team?: string | null;
  ats_side?: string | null;
  ats_line?: number | null;
  ats_pick_label?: string | null;
  book_price?: number | null;
  ats_probability?: number | null;
  pick_probability?: number | null;
  predicted_margin?: number | null;
  ats_pick_result?: string | null;
};

type PricePlay = {
  selection_id?: string;
  legacy_selection_ids?: string[];
  game_id: string;
  player_id?: string | null;
  player_name?: string | null;
  team?: string | null;
  pick?: string | null;
  market_id?: string | null;
  line?: number | null;
  book_price?: number | null;
  bookmaker?: string | null;
  kickoff_utc?: string | null;
  league_id?: string | null;
  away_abbr?: string | null;
  home_abbr?: string | null;
  away_mark?: DeskMark | null;
  home_mark?: DeskMark | null;
  team_mark?: DeskMark | null;
  projection?: number | null;
  projection_games?: number | null;
  projection_unit?: string | null;
  projection_source?: string | null;
  player_average?: number | null;
  forecast?: { p_estimate?: number | null };
  result?: string | null;
};

type Card = { locked?: boolean; spreads?: SpreadPlay[]; prices?: PricePlay[] };

type AtsRow = {
  game_id?: string;
  ats_probability?: number | null;
  ats_side?: string | null;
  p_home_cover?: number | null;
  p_away_cover?: number | null;
  ats_cover_margin?: number | null;
  ats_team?: string | null;
  ats_line?: number | null;
  predicted_margin?: number | null;
  ats_pick_label?: string | null;
  ats_pick_result?: string | null;
};

type ScorePlay = {
  selection_id?: string;
  legacy_selection_ids?: string[];
  retrospective?: boolean;
  decision?: { recommended_bet?: unknown; research_candidate?: unknown; no_bet_reason?: string | null; current_actionability?: { status: string; reasons: string[] } | null } | null;
  selection_readiness?: { status?: string } | null;
  game_id?: string;
  player_id?: string | null;
  player_name?: string | null;
  desk_analysis?: { scouting_report?: { customer?: { why?: string | null; matchup?: string | null } | null } | null } | null;
  team?: string | null;
  league_id?: string | null;
  book_price?: number | null;
  bookmaker?: string | null;
  kickoff_utc?: string | null;
  away_abbr?: string | null;
  home_abbr?: string | null;
  away_mark?: DeskMark | null;
  home_mark?: DeskMark | null;
  team_mark?: DeskMark | null;
  result?: string | null;
  locked?: boolean;
  forecast?: { p_estimate?: number | null };
};

const STAKE_KEY = "caliber.slip.stake";
const KIND_KEY = "caliber.home.playkind";

export function HomeBoard({ league, date, games }: { league: string; date: string; games: DeskGame[] }) {
  const { saved, mode, busy, error: watchlistError, change, refresh: refreshSaved } = useWatchlist();
  const [stake, setStake] = useState("10");
  const scope = `league=${encodeURIComponent(league)}&date=${encodeURIComponent(date)}`;
  const bets = useBoardResource<Card>(`/v1/best-bets?${scope}`);
  const ats = useBoardResource<{ rows?: AtsRow[] }>(`/v1/ats?${scope}`);
  const touchdowns = useBoardResource<{ rows?: ScorePlay[] }>(`/v1/anytime-td/replay?${scope}&detail=card`);
  const card = bets.data;
  const atsRows = ats.data?.rows || [];
  const scores = (touchdowns.data?.rows || []).filter(row => row.player_name && !row.locked);
  const covers: Record<string, number> = {};
  for (const row of atsRows) {
    const chance = spreadChance(row.ats_probability, row.ats_side === "home" ? row.p_home_cover : row.ats_side === "away" ? row.p_away_cover : null);
    if (row.game_id && chance != null) covers[row.game_id] = chance;
  }
  const [grades, setGrades] = useState<Record<string, PlayGrade>>({});
  const [note, setNote] = useState("");
  const [kind, setKind] = useState<"spreads" | "props" | "touchdowns" | null>(null);
  const [gradesError, setGradesError] = useState(false);
  const [gradeRevision, setGradeRevision] = useState(0);
  const [savedOpen, setSavedOpen] = useState(false);

  useEffect(() => {
    const showSaved = () => { if (window.location.hash === "#saved-selections") setSavedOpen(true); };
    const savedLink = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest("a") : null;
      if (link && new URL(link.href).hash === "#saved-selections") setSavedOpen(true);
    };
    showSaved();
    window.addEventListener("hashchange", showSaved);
    document.addEventListener("click", savedLink);
    return () => { window.removeEventListener("hashchange", showSaved); document.removeEventListener("click", savedLink); };
  }, []);

  useEffect(() => {
    try {
      const stored = localStorage.getItem(STAKE_KEY);
      if (stored && Number(stored) > 0) setStake(stored);
    } catch { /* the stake field still works for this visit */ }
  }, []);

  useEffect(() => {
    try {
      const stored = localStorage.getItem(KIND_KEY);
      if (stored === "spreads" || stored === "props" || stored === "touchdowns") setKind(stored);
    } catch { /* the spreads list stays the default */ }
  }, []);

  useEffect(() => {
    const dates = [...new Set(saved.map((item) => chicagoDay(item.kickoff)).filter((day) => day && day !== date))];
    if (!dates.length) { setGrades({}); setGradesError(false); return; }
    const ctrl = new AbortController();
    setGradesError(false);
    const load = async () => {
      const cards: Array<{ day: string; card: ReturnType<typeof gradeCard> }> = [];
      // Cover every saved date, with bounded concurrency rather than dropping later dates.
      for (let start = 0; start < dates.length && !ctrl.signal.aborted; start += 4) {
        const batch = await Promise.all(dates.slice(start, start + 4).map(async day => {
          const unavailable = () => { if (!ctrl.signal.aborted) setGradesError(true); return null; };
          const [bets, ats, scored] = await Promise.all([
            browserGet<Card>(`/v1/best-bets?league=all&date=${day}`, ctrl.signal).catch(unavailable),
            browserGet<{ rows?: AtsRow[] }>(`/v1/ats?league=all&date=${day}`, ctrl.signal).catch(unavailable),
            browserGet<{ rows?: ScorePlay[] }>(`/v1/anytime-td/replay?league=all&date=${day}&detail=card`, ctrl.signal).catch(unavailable),
          ]);
          return { day, card: gradeCard(bets, ats?.rows || [], scored?.rows || []) };
        }));
        cards.push(...batch);
      }
      return cards;
    };
    void load()
      .then((cards) => {
        if (ctrl.signal.aborted) return;
        const next: Record<string, PlayGrade> = {};
        for (const item of saved) {
          const day = chicagoDay(item.kickoff);
          const source = cards[dates.indexOf(day)];
          if (!source || source.day !== day) continue;
          const grade = matchGrade(item, source.card);
          if (grade) next[item.id] = grade;
        }
        setGrades(next);
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [saved, date, gradeRevision]);

  const savePlay = useCallback(async (play: SavedSelection, remove: boolean) => {
    if (mode !== "account") {
      if (mode !== "guest") setNote("The slip is unavailable. Reload to try again.");
      return;
    }
    setNote("");
    try {
      await change(play, remove);
    } catch {
      setNote("That play could not be saved. Try again.");
    }
  }, [mode, change]);

  function changeStake(value: string) {
    setStake(value);
    const amount = Number(value);
    if (amount > 0 && amount <= 100000) {
      try { localStorage.setItem(STAKE_KEY, value); } catch { /* shown for this visit */ }
    }
  }

  const amount = Number(stake);
  const stakeOk = amount > 0 && amount <= 100000;
  const spreads = card?.spreads || [];
  const prices = card?.prices || [];
  const todayGrades = gradesFor(saved, gradeCard(card, atsRows, scores), date);
  const shownGrades = { ...grades, ...todayGrades };

  const spreadPlays = spreads.map((row) => {
      const id = slipId(`${row.game_id}|spread|${row.ats_pick_label}`);
      const slate = gameOnSlate(games, row.game_id);
      const leagueId = slate?.league || league;
      const clubs = pair(row.away_abbr, row.home_abbr, row.away_team, row.home_team, row.away_mark || slate?.away_mark, row.home_mark || slate?.home_mark, leagueId);
      const board = atsRows.find((item) => item.game_id === row.game_id && item.ats_pick_label === row.ats_pick_label)
        || atsRows.find((item) => item.game_id === row.game_id);
      return {
        key: `spread-${row.game_id}-${row.ats_pick_label}`,
        gameId: row.game_id,
        href: playHref(row.game_id, { kind: "spread", date }),
        when: row.kickoff_utc,
        matchup: matchup(row.away_abbr, row.home_abbr, row.away_team, row.home_team),
        away: clubs.away,
        home: clubs.home,
        side: spreadSide(row.ats_pick_label, row.ats_team, clubs.away, clubs.home, leagueId),
        kind: "Spread",
        title: row.ats_pick_label || "Spread",
        detail: "",
        price: row.book_price,
        chance: spreadChance(covers[row.game_id], row.ats_probability, row.pick_probability),
        reason: spreadFact({
          ats_team: row.ats_team ?? board?.ats_team,
          ats_side: row.ats_side ?? board?.ats_side,
          ats_line: row.ats_line ?? board?.ats_line,
          predicted_margin: row.predicted_margin ?? board?.predicted_margin,
        }),
        saved: saved.some((item) => item.id === id),
        disabled: busy || !row.kickoff_utc || !row.ats_pick_label,
        onToggle: () => {
          if (!row.kickoff_utc || !row.ats_pick_label) return;
          const existing = saved.find((item) => item.id === id);
          void savePlay(existing || {
            id,
            player: row.ats_pick_label,
            pick: row.ats_pick_label,
            kickoff: row.kickoff_utc,
            book: null,
            price: row.book_price ?? null,
            game_id: row.game_id,
            saved_at: new Date().toISOString(),
          }, Boolean(existing));
        },
      };
    });
  const pricePlays = prices.map((row) => {
      const legacyId = slipId(`${row.game_id}|${row.market_id}|${row.player_name}|${row.pick}`);
      const id = row.selection_id || legacyId;
      const existing = findBookmark(saved, { id, legacy_selection_ids: row.legacy_selection_ids ?? [legacyId] });
      const split = splitPlay(row.player_name, row.pick);
      const slate = gameOnSlate(games, row.game_id);
      const leagueId = row.league_id || slate?.league || league;
      const clubs = pair(
        row.away_abbr || slate?.away_abbr,
        row.home_abbr || slate?.home_abbr,
        null,
        null,
        row.away_mark || slate?.away_mark,
        row.home_mark || slate?.home_mark,
        leagueId,
      );
      return {
        key: id,
        gameId: row.game_id,
        href: playHref(row.game_id, { kind: "prop", date, player: row.player_id, market: row.market_id }),
        when: row.kickoff_utc,
        matchup: matchup(row.away_abbr || slate?.away_abbr, row.home_abbr || slate?.home_abbr),
        away: clubs.away,
        home: clubs.home,
        side: sideClub(row.team, clubs.away, clubs.home, row.team_mark, leagueId),
        kind: marketLabel(row.market_id || ""),
        title: split.title,
        detail: split.detail,
        price: row.book_price,
        chance: row.forecast?.p_estimate,
        reason: propFact(row),
        saved: Boolean(existing),
        disabled: busy || !row.kickoff_utc || !row.player_name || !row.pick,
        onToggle: () => {
          if (!row.kickoff_utc || !row.player_name || !row.pick) return;
          void savePlay(existing || {
            id,
            player: row.player_name,
            pick: row.pick,
            kickoff: row.kickoff_utc,
            book: row.bookmaker ?? null,
            price: row.book_price ?? null,
            game_id: row.game_id,
            saved_at: new Date().toISOString(),
          }, Boolean(existing));
        },
      };
    });
  const scorePlays = scores.map((row) => {
    const player = row.player_name || "Scorer";
    const pick = `${player} anytime touchdown`;
    const legacyId = slipId(`${row.game_id}|anytime_td|${player}`);
    const id = row.selection_id || legacyId;
    const slate = gameOnSlate(games, row.game_id);
    const leagueId = row.league_id || slate?.league || league;
    const clubs = pair(
      row.away_abbr || slate?.away_abbr,
      row.home_abbr || slate?.home_abbr,
      null,
      null,
      row.away_mark || slate?.away_mark,
      row.home_mark || slate?.home_mark,
      leagueId,
    );
    const existing = findBookmark(saved, { id, legacy_selection_ids: row.legacy_selection_ids ?? [legacyId] });
    return {
      key: id,
      gameId: row.game_id || id,
      href: row.game_id ? playHref(row.game_id, { kind: "td", date, player: row.player_id }) : "/",
      when: row.kickoff_utc,
      matchup: matchup(row.away_abbr || slate?.away_abbr, row.home_abbr || slate?.home_abbr),
      away: clubs.away,
      home: clubs.home,
      side: sideClub(row.team, clubs.away, clubs.home, row.team_mark, leagueId),
      kind: "Anytime TD",
      status: `${row.retrospective !== false ? "Historical replay · " : ""}${row.decision?.recommended_bet ? "Recommended bet" : row.decision?.research_candidate ? "Research pick · no qualifying bet" : "Scorer forecast"}`,
      risk: row.decision?.current_actionability?.status === "unavailable" ? `Not currently actionable. ${row.decision.current_actionability.reasons.join(" ")}` : row.decision?.no_bet_reason || (row.selection_readiness?.status === "provisional" ? "Playing status or role needs confirmation." : null),
      title: player,
      detail: "anytime touchdown",
      price: row.book_price,
      chance: row.forecast?.p_estimate,
      reason: scoreFact(row),
      saved: Boolean(existing),
      disabled: busy || !row.kickoff_utc || !row.player_name,
      onToggle: () => {
        if (!row.kickoff_utc || !row.player_name || !row.game_id) return;
        void savePlay(existing || {
          id,
          player,
          pick,
          kickoff: row.kickoff_utc,
          book: row.bookmaker ?? null,
          price: row.book_price ?? null,
          game_id: row.game_id,
          saved_at: new Date().toISOString(),
        }, Boolean(existing));
      },
    };
  });
  const view = kind ?? (spreadPlays.length ? "spreads" : pricePlays.length ? "props" : "touchdowns");
  const selectedResource = view === "touchdowns" ? touchdowns : bets;
  const shown = selectedResource.error ? [] : view === "spreads" ? spreadPlays : view === "props" ? pricePlays : scorePlays;
  const scoresReady = !touchdowns.loading && !touchdowns.error;
  const ready = !selectedResource.loading && !selectedResource.error;
  const gamesOnCard = groupPlays(shown);
  const gradeFor = (item: SavedSelection) => shownGrades[item.id] || (chicagoDay(item.kickoff) === date ? matchGrade(item, gradeCard(card, atsRows, scores)) : null);
  const summary = stakeOk ? slipTotals(saved, shownGrades, amount, gradeFor) : null;

  function chooseKind(next: "spreads" | "props" | "touchdowns") {
    setKind(next);
    try { localStorage.setItem(KIND_KEY, next); } catch { /* this visit still switches */ }
  }

  return (
    <div className="space-y-6">
      <section aria-label={`Picks for ${date}`} className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-display text-3xl uppercase leading-none">Selected picks</h2>
          <a href="#saved-selections" onClick={() => setSavedOpen(true)} className="inline-flex min-h-11 items-center px-2 text-sm text-mute hover:text-paper">Saved{mode === "account" ? ` (${saved.length})` : ""} <span aria-hidden="true" className="ml-2">↓</span></a>
        </div>
            <div className="grid w-full grid-cols-3 rounded-lg border border-white/10 bg-black/20 p-1" role="group" aria-label="Play type">
              {([["spreads", "Spreads", "Spreads"], ["props", "Props", "Props"], ["touchdowns", "TDs", "Touchdowns"]] as const).map(([value, shortLabel, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-label={label}
                  aria-pressed={view === value}
                  onClick={() => chooseKind(value)}
                  className={`flex min-h-11 min-w-0 items-center justify-center gap-1 rounded-md px-1.5 text-center text-xs font-medium leading-tight sm:gap-2 sm:px-2.5 sm:text-sm ${view === value ? "bg-gold text-ink-950" : "text-mute hover:text-paper"}`}
                >
                  <span className="sm:hidden">{shortLabel}</span>
                  <span className="hidden sm:inline">{label}</span>
                  <span className={`hidden text-xs md:inline ${view === value ? "text-ink-950/65" : "text-mute"}`}>{value === "spreads" ? card ? spreadPlays.length : "—" : value === "props" ? card ? pricePlays.length : "—" : scoresReady ? scorePlays.length : "—"}</span>
                </button>
              ))}
            </div>
        {selectedResource.error ? <div role="alert" className="text-sm text-amber-200"><p>{view === "touchdowns" ? "Touchdown picks" : "Selected picks"} could not load. Availability is unknown until an update succeeds.</p><button className="min-h-11 text-gold" disabled={selectedResource.loading} onClick={selectedResource.retry}>{selectedResource.loading ? "Retrying…" : "Retry picks"}</button></div> : null}
        {view === "spreads" && ats.error ? <div role="alert" className="text-sm text-amber-200">Spread details could not refresh. <button className="min-h-11 text-gold" disabled={ats.loading} onClick={ats.retry}>Retry spread details</button></div> : null}
        {note ? <p className="text-sm text-amber-200">{note}</p> : null}
        {watchlistError ? <p role="alert" className="text-sm text-amber-200">Saved selections could not sync. Your last loaded bookmarks are still shown. <button className="min-h-11 text-gold" onClick={() => void refreshSaved()}>Retry saved selections</button></p> : null}
        {selectedResource.loading && !selectedResource.data && !selectedResource.error ? <p className="text-sm text-mute">Loading {view === "touchdowns" ? "touchdown" : "selected"} picks…</p> : null}
        {shown.length > 0 ? (
          <div className="grid items-start gap-4 xl:grid-cols-2">
            {gamesOnCard.map((game) => (
              <article key={game.key} className="pick-card plate overflow-hidden">
                <header className="border-b border-white/10">
                  <MatchupLockup away={game.away} home={game.home} time={game.time} size="sm" />
                </header>
                <div className="divide-y divide-white/10">
                  {game.plays.map((play) => (
                    <PlayRow key={play.key} play={play} saveMode={mode} />
                  ))}
                </div>
              </article>
            ))}
          </div>
        ) : null}
        {ready && !card?.locked && shown.length === 0 ? (
          <p className="text-sm text-paper/80">
            {view === "spreads"
              ? "No spread is on the card for this day."
              : view === "props"
                ? "No prop is on the card for this day."
                : "No anytime touchdown is on the card for this day."}
          </p>
        ) : null}
        {ready && card?.locked && shown.length === 0 ? <p className="text-sm text-paper/80">The plays for these games open with a subscription. <Link href="/signup" className="text-gold">See the call</Link></p> : null}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2 text-sm">
          <p className="text-mute">{games.length > 0 ? `${games.length} ${games.length === 1 ? "game" : "games"} on this slate` : "Looking for a specific game?"}</p>
          <Link href={`/schedule?league=${encodeURIComponent(league)}&date=${encodeURIComponent(date)}`} className="inline-flex min-h-11 items-center text-gold">Full schedule <span aria-hidden="true" className="ml-2">→</span></Link>
        </div>
      </section>

      <section id="saved-selections" aria-label="Saved selections" tabIndex={-1} className="plate overflow-hidden">
        <button type="button" aria-expanded={savedOpen} aria-controls="saved-picks-panel" onClick={() => setSavedOpen(!savedOpen)} className="flex min-h-16 w-full items-center justify-between gap-3 px-4 py-3 text-left sm:px-5">
          <span><span className="block text-sm font-medium">Saved selections{mode === "account" ? ` (${saved.length})` : ""}</span><span className="mt-1 block text-xs text-mute">{mode === "guest" ? "Sign in to keep your picks in one place." : mode === "error" ? "Saved picks are unavailable. Reload to retry." : "Your bookmarks and their results."}</span></span>
          <span aria-hidden="true" className="text-xl text-mute">{savedOpen ? "−" : "+"}</span>
        </button>
        <p className="sr-only" role="status">{note}</p>
        <div id="saved-picks-panel" hidden={!savedOpen} className="border-t border-white/10 px-4 pb-4 sm:px-5">
        {saved.length > 0 ? <label className="mt-4 block max-w-xs text-xs uppercase tracking-wide text-mute">
          Simulated stake per selection
          <span className="mt-2 flex items-center gap-2 rounded-sm border border-white/10 bg-black/30 px-3">
            <span className="font-display text-2xl text-gold">$</span>
            <input
              inputMode="decimal"
              aria-label="Simulated stake per selection"
              value={stake}
              onChange={(event) => changeStake(event.target.value.replace(/[^0-9.]/g, "").slice(0, 8))}
              className="w-full bg-transparent py-3 font-display text-3xl text-paper outline-none"
            />
          </span>
        </label> : null}
        {mode === "guest" ? <p className="mt-3 text-sm text-mute"><Link href="/login" className="text-gold">Sign in</Link> to keep a slip on your account.</p> : null}
        {mode === "loading" ? <p className="mt-4 text-sm text-mute">Opening your slip…</p> : null}
        {mode === "account" && saved.length === 0 ? (
          <p className="mt-4 max-w-xl text-sm text-paper/80">Save a selection to follow its result here.</p>
        ) : null}
        {saved.length > 0 ? (
          <ul className="mt-4 divide-y divide-white/10">
            {saved.map((item) => {
              const grade = gradeFor(item);
              const profit = grade && stakeOk ? profitDollars(amount, item.price, grade) : null;
              const when = kickoffParts(item.kickoff);
              return (
                <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <p className="text-sm text-paper">{item.player === item.pick ? item.pick : `${item.player} · ${item.pick}`}</p>
                    <p className="mt-1 text-xs text-mute">{when.day} · {when.time}{item.price != null ? ` · ${odds(item.price)}` : ""}</p>
                  </div>
                  <div className="flex items-center gap-4">
                    <p className={gradeClass(grade)}>{gradeLabel(grade)}{profit != null ? ` · ${money(profit)}` : ""}</p>
                    <button className="min-h-11 px-2 text-sm text-mute" disabled={busy || mode !== "account"} onClick={() => void savePlay(item, true)}>Remove</button>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
        {gradesError ? <p role="alert" className="mt-3 text-sm text-amber-200">Some saved results could not load. <button className="min-h-11 text-gold" onClick={() => setGradeRevision(value => value + 1)}>Retry saved results</button></p> : null}
        {saved.length > 0 && summary ? <p className="mt-4 font-display text-2xl uppercase tracking-wide text-paper">{summary.counted} graded · {money(summary.total)} simulated profit</p> : null}
        {saved.length > 0 ? <p className="mt-4 text-xs text-mute">Saved selections are bookmarks. Simulated returns are hypothetical; saving does not place a bet.</p> : null}
        </div>
      </section>
    </div>
  );
}

type ShownPlay = {
  key: string;
  gameId: string;
  href: string;
  when?: string | null;
  matchup: string;
  away: Club;
  home: Club;
  side: Club | null;
  kind: string;
  status?: string;
  risk?: string | null;
  title: string;
  detail: string;
  price?: number | null;
  chance?: number | null;
  reason?: string | null;
  saved: boolean;
  disabled: boolean;
  onToggle: () => void;
};

function PlayRow({ play, saveMode }: { play: ShownPlay; saveMode: "loading" | "guest" | "account" | "error" }) {
  return (
    <div className="px-4 py-4">
      <p className="text-xs text-mute">{play.kind}</p>
      {play.status ? <p className="mt-1 text-xs text-amber-200">{play.status}</p> : null}
      <div className="mt-2">
        <div className="flex min-w-0 items-center gap-3">
          {play.side?.logo ? <TeamMark team={play.side} size="sm" tone="plain" /> : null}
          <div className="min-w-0">
            <h3 className="font-display text-3xl uppercase leading-tight tracking-wide">{play.title}</h3>
            {play.detail ? <p className="mt-2 text-sm text-paper/75">{play.detail}</p> : null}
          </div>
        </div>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4 border-y border-white/10 py-3">
        <div><dt className="text-xs text-mute">Saved odds</dt><dd className="mt-1 font-mono text-lg">{odds(play.price ?? null)}</dd></div>
        <div><dt className="text-xs text-mute">Estimated chance</dt><dd className="mt-1 font-mono text-lg text-gold">{percent(play.chance)}</dd></div>
      </dl>
      {play.reason ? <p className="mt-3 max-w-xl text-sm leading-relaxed text-paper/80">{play.reason}</p> : null}
      {play.risk ? <p className="mt-3 text-sm text-amber-200">{play.risk}</p> : null}
      <div className="mt-4 flex flex-wrap gap-2">
        {saveMode === "guest" ? <Link href="/login" className="btn-secondary min-w-0 flex-1 basis-[10rem] sm:flex-none">Sign in to save</Link> : <button aria-pressed={play.saved} disabled={play.disabled || saveMode !== "account"} onClick={play.onToggle} className={`btn-secondary min-w-0 flex-1 basis-[10rem] sm:flex-none ${play.saved ? "border-gold text-gold" : ""}`}>
          {play.saved ? "Saved" : "Save selection"}
        </button>}
        <Link href={play.href} className="inline-flex min-h-11 shrink-0 items-center px-3 text-sm font-medium text-paper/80">Details <span aria-hidden="true" className="ml-2">→</span></Link>
      </div>
    </div>
  );
}

function groupPlays(plays: ShownPlay[]) {
  const groups: Array<{ key: string; matchup: string; time: string; away: Club; home: Club; plays: ShownPlay[] }> = [];
  for (const play of plays) {
    const kick = play.when ? kickoffParts(play.when) : null;
    const time = kick?.time || "";
    const last = groups[groups.length - 1];
    if (last && last.key === `${play.gameId}|${time}`) last.plays.push(play);
    else groups.push({ key: `${play.gameId}|${time}`, matchup: play.matchup, time, away: play.away, home: play.home, plays: [play] });
  }
  return groups;
}

function splitPlay(player?: string | null, pick?: string | null) {
  const title = player || pick || "Play";
  let detail = pick || "";
  if (player && detail.toLowerCase().startsWith(player.toLowerCase())) detail = detail.slice(player.length).trim();
  if (detail.toLowerCase() === title.toLowerCase()) detail = "";
  return { title, detail };
}

function gradeCard(card: Card | null, ats: AtsRow[], scored: ScorePlay[]) {
  const spreads = (card?.spreads || []).map((row) => ({ ...row }));
  for (const row of ats) {
    if (!row.game_id || !row.ats_pick_label) continue;
    const existing = spreads.find((item) => item.game_id === row.game_id && item.ats_pick_label === row.ats_pick_label);
    if (existing) {
      if (!existing.ats_pick_result && row.ats_pick_result) existing.ats_pick_result = row.ats_pick_result;
    } else {
      spreads.push({ game_id: row.game_id, ats_pick_label: row.ats_pick_label, ats_pick_result: row.ats_pick_result });
    }
  }
  return {
    spreads,
    prices: card?.prices || [],
    touchdowns: scored.filter((row) => row.player_name).map((row) => ({ game_id: row.game_id, selection_id: row.selection_id, player_name: row.player_name, result: row.result })),
  };
}

function slipTotals(
  saved: SavedSelection[],
  grades: Record<string, PlayGrade>,
  stake: number,
  gradeFor: (item: SavedSelection) => PlayGrade | null,
) {
  let total = 0;
  let counted = 0;
  for (const item of saved) {
    const grade = gradeFor(item) || grades[item.id];
    if (!grade) continue;
    const profit = profitDollars(stake, item.price, grade);
    if (profit == null) continue;
    total += profit;
    counted += 1;
  }
  if (!counted) return null;
  return { counted, total: Math.round(total * 100) / 100 };
}

function gradesFor(saved: SavedSelection[], card: ReturnType<typeof gradeCard> | null, date: string): Record<string, PlayGrade> {
  const next: Record<string, PlayGrade> = {};
  if (!card) return next;
  for (const item of saved) {
    if (chicagoDay(item.kickoff) !== date) continue;
    const grade = matchGrade(item, card);
    if (grade) next[item.id] = grade;
  }
  return next;
}

function chicagoDay(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Chicago", year: "numeric", month: "2-digit", day: "2-digit" }).format(parsed);
}

function pair(
  awayAbbr?: string | null,
  homeAbbr?: string | null,
  awayName?: string | null,
  homeName?: string | null,
  awayMark?: DeskMark | null,
  homeMark?: DeskMark | null,
  league?: string | null,
) {
  return {
    away: resolveClub(awayAbbr, awayName, awayMark, league),
    home: resolveClub(homeAbbr, homeName, homeMark, league),
  };
}

function gameOnSlate(games: DeskGame[], gameId?: string | null) {
  if (!gameId) return null;
  return games.find((game) => game.id === gameId) || null;
}

function gamePair(game: DeskGame) {
  const [awayName, homeName] = (game.matchup || "").split(/\s+at\s+/i);
  return pair(game.away_abbr, game.home_abbr, awayName, homeName, game.away_mark, game.home_mark, game.league);
}

function resolveClub(abbr?: string | null, name?: string | null, mark?: DeskMark | null, league?: string | null): Club {
  if (abbr) return presentTeam({ abbreviation: abbr, name: name || undefined, mark, league });
  if (name) return clubFromName(name, { league });
  return club("", { league });
}

function sideClub(
  team?: string | null,
  away?: Club,
  home?: Club,
  mark?: DeskMark | null,
  league?: string | null,
): Club | null {
  if (!team) return null;
  const key = team.toUpperCase();
  if (away && away.abbr.toUpperCase() === key) return away;
  if (home && home.abbr.toUpperCase() === key) return home;
  return presentTeam({ abbreviation: team, mark, league });
}

function spreadSide(label?: string | null, team?: string | null, away?: Club, home?: Club, league?: string | null): Club | null {
  const matched = sideClub(team, away, home, null, league);
  if (matched && (matched.logo || matched.abbr !== "—")) return matched;
  const text = (label || "").toLowerCase();
  if (away && (text.includes(away.nick.toLowerCase()) || text.includes(away.city.toLowerCase()))) return away;
  if (home && (text.includes(home.nick.toLowerCase()) || text.includes(home.city.toLowerCase()))) return home;
  const named = clubFromName((label || "").replace(/[+-]?\d+(\.\d+)?/g, " "), { league });
  return named.logo ? named : null;
}

function matchup(away?: string | null, home?: string | null, awayName?: string | null, homeName?: string | null): string {
  const left = away || awayName;
  const right = home || homeName;
  if (left && right) return `${left} at ${right}`;
  return "Game";
}

function gradeLabel(grade: PlayGrade | null): string {
  if (grade === "win") return "Won";
  if (grade === "loss") return "Lost";
  if (grade === "push") return "Push";
  if (grade === "void") return "Didn't play";
  return "Waiting";
}

function gradeClass(grade: PlayGrade | null): string {
  if (grade === "win") return "text-sm text-green-300";
  if (grade === "loss") return "text-sm text-red-300";
  return "text-sm text-mute";
}
