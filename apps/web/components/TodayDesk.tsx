"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { browserPost } from "@/lib/browserApi";
import { LockedCall } from "@/components/LockedCall";
import { TeamMark } from "@/components/TeamMark";
import { type DeskCard, type DeskData, type DeskGame, type SavedSelection, odds, pct, isCurrent, isOpen, priceCheck } from "@/lib/desk";
import { presentTeam, type Club } from "@/lib/teams";

const STORAGE = "caliber.desk.v1";
const MARKETS = [["", "All props"], ["anytime_td", "Anytime TD"], ["receptions", "Receptions"], ["receiving_yards", "Receiving yards"], ["rushing_yards", "Rushing yards"]];
function time(value: string | null) {
  return value ? new Date(value).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" }) : "Not verified";
}

export function TodayDesk({ initial, league, date }: { initial: DeskData | null; league: string; date: string }) {
  const [data, setData] = useState(initial);
  const [book, setBook] = useState("");
  const [market, setMarket] = useState("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState("all");
  const [page, setPage] = useState(0);
  const [saved, setSaved] = useState<SavedSelection[]>([]);
  const [ready, setReady] = useState(false);
  const [saveMode, setSaveMode] = useState<"loading" | "guest" | "account" | "error">("loading");
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [saveError, setSaveError] = useState(false);
  const [storageError, setStorageError] = useState(false);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [now, setNow] = useState(0);
  const [revision, setRevision] = useState(0);
  const [check, setCheck] = useState<DeskCard | null>(null);
  const [enteredPrice, setEnteredPrice] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const requestId = useRef(0);
  const lastQuery = useRef("");

  useEffect(() => {
    setNow(Date.now());
    try {
      const value = JSON.parse(localStorage.getItem(STORAGE) || "{}");
      if (typeof value.book === "string") setBook(value.book.slice(0, 100));

    } catch { setStorageError(true); }
    setReady(true);
    const clock = setInterval(() => { if (document.visibilityState === "visible") setNow(Date.now()); }, 15000);
    return () => clearInterval(clock);
  }, []);
  useEffect(() => {
    if (!ready) return;
    try { localStorage.setItem(STORAGE, JSON.stringify({ book })); } catch { setStorageError(true); }
  }, [book, ready]);
  useEffect(() => {
    let controller: AbortController | null = null;
    const load = () => {
      controller?.abort();
      const ctrl = new AbortController(); controller = ctrl;
      setSaveMode("loading"); setSaved([]);
      fetch("/api/backend/v1/watchlist", { cache: "no-store", signal: AbortSignal.any([ctrl.signal, AbortSignal.timeout(10000)]) }).then(async response => {
        if (ctrl.signal.aborted) return;
        if (response.status === 401) { setSaveMode("guest"); return; }
        if (!response.ok) throw new Error("Watchlist unavailable");
        const value = await response.json();
        if (!ctrl.signal.aborted) { setSaved(value.saved || []); setSaveMode("account"); }
      }).catch(() => { if (!ctrl.signal.aborted) setSaveMode("error"); });
    };
    load();
    const visible = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", visible);
    return () => { controller?.abort(); document.removeEventListener("visibilitychange", visible); };
  }, []);
  useEffect(() => { const timer = setTimeout(() => { setQuery(search); setPage(0); }, 250); return () => clearTimeout(timer); }, [search]);
  const savedIds = saved.map(s => s.id).join(",");
  const refresh = useCallback(() => setRevision(r => r + 1), []);
  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    const id = ++requestId.current;
    const params = new URLSearchParams({ league, date, offset: String(page * 30), limit: "30" });
    if (book) params.set("book", book);
    if (market) params.set("market", market);
    if (query) params.set("search", query);
    if (tab === "saved") params.set("saved", savedIds);
    if (!lastQuery.current && initial && !book && !market && !query && tab === "all" && page === 0 && revision === 0) { lastQuery.current = params.toString(); setLoading(false); return; }
    setLoading(true);
    // A new book or search must not keep the previous prices on screen.
    // The first load keeps the desk the server already rendered.
    if (lastQuery.current && lastQuery.current !== params.toString()) setData(null);
    lastQuery.current = params.toString();
    const timer = setTimeout(() => controller.abort(), 15000);
    fetch(`/api/backend/v1/desk?${params}`, { cache: "no-store", signal: controller.signal })
      .then(async response => { if (!response.ok) throw new Error("unavailable"); return response.json() as Promise<DeskData>; })
      .then(value => { if (id === requestId.current) { setData(value); setError(false); setNow(Date.now()); setAnnouncement(`Updated. ${value.total} research selections.`); } })
      .catch(() => { if (id === requestId.current && !controller.signal.aborted) setError(true); else if (id === requestId.current) setError(true); })
      .finally(() => { clearTimeout(timer); if (id === requestId.current) setLoading(false); });
    return () => { ++requestId.current; controller.abort(); clearTimeout(timer); };
  }, [league, date, book, market, query, tab, page, ready, revision, savedIds]);
  useEffect(() => {
    const poll = setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 60000);
    const visible = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", visible);
    return () => { clearInterval(poll); document.removeEventListener("visibilitychange", visible); };
  }, [refresh]);
  useEffect(() => {
    if (data?.refresh_status !== "running" || loading) return;
    const timer = setTimeout(refresh, 1500);
    return () => clearTimeout(timer);
  }, [data, loading, refresh]);
  useEffect(() => { setPage(0); setCheck(null); }, [league, date]);

  async function changeSaved(selection: SavedSelection, remove: boolean) {
    if (savingRef.current) return;
    if (saveMode !== "account") {
      setAnnouncement(saveMode === "guest" ? "Sign in to save research across devices." : "Your watchlist is unavailable. Reload to retry.");
      return;
    }
    savingRef.current = true;
    setSaving(true); setSaveError(false);
    try {
      const value = await browserPost<{saved: SavedSelection[]}>("/v1/watchlist", {action: remove ? "remove" : "save", id: selection.id, selection});
      setSaved(value.saved);
      setAnnouncement(remove ? `${selection.player} removed from saved research.` : `${selection.player} saved to your account.`);
    } catch { setSaveError(true); }
    finally { savingRef.current = false; setSaving(false); }
  }
  function toggleSave(row: DeskCard) {
    void changeSaved({ id: row.id, player: row.player, pick: row.pick, kickoff: row.kickoff,
      book: row.book, price: row.price, game_id: row.game_id, team: row.team, saved_at: new Date().toISOString() }, saved.some(s => s.id === row.id));
  }
  function changeFilter(fn: () => void) { fn(); setPage(0); setCheck(null); }
  const rows = (data?.rows || []).filter(r => !now || isOpen(r, now));
  const currentCheck = check && data?.rows.find(r => r.id === check.id && r.book === check.book);
  const checked = currentCheck && now ? priceCheck(currentCheck, enteredPrice, now) : null;
  const shownBooks = data?.books || initial?.books || [];
  const missingMarket = !!market && data?.market_counts?.[market] === 0;
  const marketName = MARKETS.find(([id]) => id === market)?.[1] || "This market";
  const sameGame = Object.values(saved.reduce<Record<string, number>>((acc, r) => { acc[r.game_id] = (acc[r.game_id] || 0) + 1; return acc; }, {})).some(n => n > 1);

  return <div className="space-y-6">
    <div className="sr-only" role="status" aria-live="polite">{announcement}</div>
    <section className="desk-intro grid gap-5 border border-white/10 p-5 md:grid-cols-[1fr_auto] md:p-7">
      <div><p className="kicker">Your game-day research</p><h2 className="mt-3 font-display text-3xl uppercase md:text-4xl">The matchup. The price. The reasons.</h2><p className="mt-2 max-w-xl text-sm text-mute">Compare the available evidence, follow the players you care about, and see when a price stops making sense.</p></div>
      <div className="flex items-center gap-7 border-t border-white/10 pt-4 md:border-l md:border-t-0 md:pl-7 md:pt-0">
        <Metric label="Upcoming games" value={data?.games.length} />
        {data?.locked ? null : (
          <>
            <Metric label="Research selections" value={data?.total} />
            <Metric label="Meet checks" value={data?.qualified} />
          </>
        )}
      </div>
    </section>
    <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-mute">
      <p>{loading ? "Checking your board…" : error ? "Updates unavailable" : data?.status === "warming" ? "Some markets are still being prepared" : data?.status === "delayed" ? "Board updates are delayed" : "Research board"} · {data?.updated_at ? `Built ${time(data.updated_at)}` : "Awaiting a completed update"}</p>
      <button onClick={refresh} disabled={loading} className="min-h-10 px-3 text-gold disabled:opacity-40">{loading ? "Refreshing…" : "Refresh prices ↻"}</button>
    </div>
    {data?.locked ? null : <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1.4fr]">
      <label className="text-xs text-mute">Sportsbook<select aria-label="Sportsbook" value={book} onChange={e => changeFilter(() => setBook(e.target.value))} className="field-input mt-2"><option value="">Best observed price</option>{book && !shownBooks.includes(book) && <option value={book}>{book}</option>}{shownBooks.map(b => <option key={b}>{b}</option>)}</select></label>
      <label className="text-xs text-mute">Market<select aria-label="Market" value={market} onChange={e => changeFilter(() => setMarket(e.target.value))} className="field-input mt-2">{MARKETS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <label className="text-xs text-mute">Player or team<input type="search" aria-label="Player or team" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search this slate…" maxLength={100} className="field-input mt-2" /></label>
    </div>}
    {data?.locked ? (
      <div className="flex justify-end border-b border-white/10">
        <Link href="/track-record" className="inline-flex min-h-12 items-center text-sm text-gold">Open the public record →</Link>
      </div>
    ) : <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10">
      <div className="flex gap-5">{[["all", "Research board"], ["saved", `Saved (${saved.length})`]].map(([value, label]) => <button key={value} aria-pressed={tab === value} onClick={() => changeFilter(() => setTab(value))} className={`min-h-12 border-b-2 text-sm ${tab === value ? "border-gold text-gold" : "border-transparent text-mute"}`}>{label}</button>)}</div>
      <Link href="/track-record" className="py-3 text-sm text-gold">View published results →</Link>
    </div>}
    {saveError || saveMode === "error" ? <p role="alert" className="text-sm text-heat">Your watchlist could not sync. Your previous saved selections have been kept. Reload to retry.</p> : null}
    {saveMode === "guest" ? <p className="text-sm text-mute"><Link href="/login" className="text-gold">Sign in</Link> to save research across devices.</p> : null}
    {storageError && <p role="alert" className="text-sm text-amber-300">This browser could not store your preferences. Your account watchlist is stored separately.</p>}
    {!data?.locked && tab === "saved" && <div className="space-y-3"><p className="text-xs text-mute">Saved to your account. Live matches use the selected date and filters. Updates appear here while the page is open.</p>
      {sameGame && <p className="border-l-2 border-amber-300 pl-3 text-sm text-amber-200">You saved multiple selections from the same game. Their outcomes can be related; individual probabilities do not establish a parlay’s chance of winning.</p>}
      {saved.length > 0 && <details className="text-sm"><summary className="cursor-pointer text-mute">All saved research · including other dates</summary><ul className="mt-3 divide-y divide-white/10">{saved.map(s => {
        const club = s.team ? presentTeam({ abbreviation: s.team, mark: s.team_mark }) : null;
        return <li key={s.id} className="flex items-center justify-between gap-3 py-3"><div className="flex min-w-0 items-center gap-3">{club ? <TeamMark team={club} size="sm" /> : null}<div className="min-w-0"><p className="truncate">{s.player} · {s.pick}</p>{club ? <p className="mt-1"><ClubChip club={club} /></p> : null}<p className="mt-1 text-xs text-mute">{time(s.kickoff)} · Saved at {s.book} {odds(s.price)} · Historical bookmark</p></div></div><button aria-label={`Remove saved ${s.player}`} className="min-h-11 px-3 text-mute" disabled={saving || saveMode !== "account"} onClick={() => void changeSaved(s, true)}>Remove</button></li>;
      })}</ul></details>}
    </div>}
    {data?.locked ? (
      <LockedCall
        title="Today's research is the subscription"
        detail="The matchups below stay open, and the season record stays on this page. The player, the price, and the estimate open at kickoff — or now, if you subscribe."
      />
    ) : null}
    {error && !loading && !data?.locked && <div role="alert" className="plate p-6"><p>We couldn’t verify this board. Current opportunities are paused.</p><button className="mt-3 text-gold" onClick={refresh}>Try again →</button></div>}
    {loading && !data && <div aria-label="Loading research" className="grid gap-4 md:grid-cols-2">{[0, 1].map(n => <div key={n} className="plate h-64 animate-pulse p-6"><div className="h-5 w-2/3 bg-white/5" /><div className="mt-5 h-20 bg-white/5" /></div>)}</div>}
    {!data?.locked && !loading && !error && data && rows.length === 0 && <div className="plate space-y-3 p-7">
      <h3 className="font-display text-3xl uppercase">{tab === "saved" ? "No saved matches on this board" : !data.games.length ? "No upcoming games on this date" : missingMarket ? `${marketName} research is unavailable` : "No matching research available"}</h3>
      <p className="max-w-xl text-sm text-mute">{tab === "saved" ? "Save a selection from the research board, or change the date and filters to find your bookmarks." : !data.games.length ? "Choose another date above to explore the next slate." : data.refresh_status === "running" ? "Updating player research from the available data. This board will update automatically." : data.refresh_status === "failed" ? "Research could not update. Try refreshing again; your filters are not the cause." : missingMarket ? `The feed returned no ${marketName} player research for this date. Sportsbook and player filters are not hiding it. Try another date or check back after an update.` : book || market || query ? "No published research matches this date and filter combination." : "The schedule is available below, but no player research is currently published for this date."}</p>
      {(book || market || query) && !missingMarket && <button className="text-sm text-gold" onClick={() => { setBook(""); setMarket(""); setSearch(""); setQuery(""); setPage(0); }}>Clear filters →</button>}
    </div>}
    {!data?.locked && !loading && !error && data && data.qualified === 0 && rows.length > 0 && <details className="border-l-2 border-amber-300 bg-amber-300/5 px-4 py-3"><summary className="cursor-pointer text-sm text-amber-200">Research is available. No selection currently clears every check.</summary><ul className="mt-3 space-y-2 text-sm text-mute">{data.blockers.map(b => <li key={b.reason}>{b.reason} <span className="text-paper">({b.count})</span></li>)}</ul></details>}
    {!data?.locked && !error && <div className="grid items-start gap-4 xl:grid-cols-2">{rows.map(row => {
      const fresh = now > 0 && isCurrent(row, now);
      const eligible = fresh && row.qualification.eligible;
      const savedHere = saved.some(s => s.id === row.id);
      const clubs = clubsFor(row);
      return <article key={row.id} className={`desk-card plate overflow-hidden ${eligible ? "border-gold/30" : ""}`}>
        <span aria-hidden className="absolute inset-y-0 left-0 w-1" style={{ background: clubs.player.primary }} />
        <span aria-hidden className="pointer-events-none absolute inset-0" style={{ background: `linear-gradient(100deg, ${wash(clubs.player.primary)} 0%, transparent 48%)` }} />
        <div className="relative flex items-center justify-between gap-2 border-b border-white/10 px-5 py-3">
          <p className="flex min-w-0 flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-wider text-mute">
            <ClubChip club={clubs.away} />
            <span>at</span>
            <ClubChip club={clubs.home} />
            <span className="truncate">{row.league.toUpperCase()}</span>
          </p>
          <span className={`shrink-0 text-[11px] ${eligible ? "text-gold" : "text-mute"}`}>{eligible ? "Meets research checks" : fresh ? "Research only" : "Price check needed"}</span>
        </div>
        <div className="relative p-5"><p className="text-xs text-mute">{time(row.kickoff)}</p><div className="mt-3 flex items-start justify-between gap-4"><div className="flex min-w-0 items-start gap-3"><TeamMark team={clubs.player} size="md" /><div className="min-w-0"><Link href={`/games/${encodeURIComponent(row.game_id)}`} className="font-display text-3xl uppercase leading-none hover:text-gold">{row.player}</Link><p className="mt-2 text-sm text-paper/90">{row.pick}</p></div></div><div className="text-right"><p className={`font-mono text-2xl ${fresh ? "text-gold" : "text-mute"}`}>{odds(row.price)}</p><p className="mt-1 max-w-28 text-xs text-mute">{row.book || "No book"}</p></div></div>
        <div className="mt-5 grid grid-cols-3 divide-x divide-white/10 border-y border-white/10 py-4"><SmallStat label="Model estimate" value={pct(row.probability)} /><SmallStat label="Price break-even" value={pct(row.break_even)} /><SmallStat label="Minimum price" value={eligible ? odds(row.qualification.minimum_american_odds) : "—"} /></div>
        <p className="mt-2 text-[11px] text-mute">Experimental estimates · minimum price applies only while all checks pass.</p>
        {row.changes.length > 0 && <div className="mt-4 border-l-2 border-signal bg-signal/5 px-3 py-2"><p className="text-xs font-medium text-signal">What changed</p>{row.changes.map(c => <p key={`${c.kind}-${c.at}`} className="mt-1 text-xs text-paper/80">{c.kind === "probability" ? `Model estimate ${pct(Number(c.before))} → ${pct(Number(c.after))}` : c.kind === "price" ? `${c.bookmaker} ${odds(Number(c.before))} → ${odds(Number(c.after))}` : `Availability ${c.before} → ${c.after}`} <span className="text-mute">· {time(c.at)}</span></p>)}</div>}
        <div className="mt-5"><h3 className="text-xs font-semibold uppercase tracking-widest text-paper/80">Behind the estimate</h3>{row.evidence.length ? <dl className="mt-3 grid grid-cols-2 gap-3">{row.evidence.map(f => <div key={f.label}><dt className="text-xs text-mute">{f.label}</dt><dd className="mt-1 text-sm">{f.value}</dd><dd className="mt-1 text-[10px] text-mute">{f.source}</dd></div>)}</dl> : <p className="mt-2 text-sm text-mute">Detailed usage evidence is unavailable.</p>}</div>
        <details className="mt-5 border-t border-white/10 pt-4"><summary className="cursor-pointer text-sm text-mute">Risks, sources & sportsbook prices</summary><p className="mt-3 text-xs text-paper/80">Availability: {row.availability.replaceAll("_", " ")}</p><ul className="mt-3 list-disc space-y-2 pl-4 text-xs text-mute">{row.risks.map(r => <li key={r}>{r}</li>)}</ul>{row.offers.length > 0 && <div className="mt-4 space-y-2">{row.offers.map(o => <div key={o.book} className="flex justify-between gap-3 text-xs"><span>{o.book} <span className="text-mute">· {time(o.verified_at)}</span></span><span className={o.current && fresh && !!o.valid_until && Date.parse(o.valid_until) > now ? "text-gold" : "text-mute"}>{odds(o.price)}{!o.current || !fresh || !o.valid_until || Date.parse(o.valid_until) <= now ? " · recheck" : ""}</span></div>)}</div>}<p className="mt-4 break-words text-[10px] text-mute">Model: {row.model}<br />Prediction: {time(row.prediction_at)}<br />Data cutoff: {time(row.data_cutoff)}<br />Price observed: {time(row.qualification.verified_at)}</p></details>
        <div className="mt-5 flex flex-wrap gap-3"><button aria-pressed={savedHere} aria-label={`${savedHere ? "Unsave" : "Save"} ${row.player} ${row.pick}`} disabled={saving || saveMode !== "account"} onClick={() => toggleSave(row)} className={`min-h-11 border px-4 text-sm ${savedHere ? "border-gold text-gold" : "border-white/15 text-paper"}`}>{savedHere ? "✓ Saved" : "+ Save research"}</button><button disabled={!fresh} onClick={() => { setCheck(row); setEnteredPrice(String(row.price || "")); }} className="min-h-11 px-3 text-sm text-gold disabled:text-mute disabled:opacity-40">Check my price →</button></div>
        {check?.id === row.id && <div className="mt-4 border border-white/15 bg-ink-950 p-4"><div className="flex justify-between gap-3"><label htmlFor={`price-${row.id}`} className="text-sm">Your odds for this exact selection</label><button aria-label="Close price check" onClick={() => setCheck(null)} className="px-2 text-mute">✕</button></div><input id={`price-${row.id}`} inputMode="text" maxLength={8} value={enteredPrice} onChange={e => setEnteredPrice(e.target.value)} className="field-input mt-3" /><p role="status" className={`mt-3 text-sm ${checked?.value ? "text-gold" : "text-amber-200"}`}>{checked?.label || "Waiting for current verification."}</p></div>}
        </div></article>;
    })}</div>}
    {!data?.locked && !loading && data && data.total > 30 && <nav aria-label="Research pages" className="flex items-center justify-between"><button disabled={page === 0} onClick={() => setPage(p => p - 1)} className="min-h-11 px-3 text-gold disabled:opacity-30">← Previous</button><p className="text-xs text-mute">{page * 30 + 1}–{Math.min((page + 1) * 30, data.total)} of {data.total}</p><button disabled={(page + 1) * 30 >= data.total} onClick={() => setPage(p => p + 1)} className="min-h-11 px-3 text-gold disabled:opacity-30">Next →</button></nav>}
    {data && data.games.length > 0 && <section className="border-t border-white/10 pt-6"><h2 className="font-display text-3xl uppercase">Upcoming on this slate</h2><div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{data.games.map(g => {
      const { away, home } = gameClubs(g);
      return <Link key={g.id} href={`/games/${encodeURIComponent(g.id)}`} className="relative flex items-center gap-3 overflow-hidden border border-white/10 p-3 text-sm hover:border-gold/40">
        <span aria-hidden className="absolute inset-y-0 left-0 w-1" style={{ background: away.primary }} />
        <span aria-hidden className="absolute inset-y-0 right-0 w-1" style={{ background: home.primary }} />
        <TeamMark team={away} size="sm" />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2"><ClubChip club={away} logo={false} /><span className="font-mono text-[10px] uppercase tracking-wider text-gold">at</span><ClubChip club={home} logo={false} /></span>
          <span className="mt-1 block text-xs text-mute">{g.league.toUpperCase()} · {time(g.kickoff)}</span>
        </span>
        <TeamMark team={home} size="sm" />
      </Link>;
    })}</div></section>}
    <p className="max-w-3xl text-xs leading-relaxed text-mute">Research estimates can be wrong. A completed data check is not proof of predictive accuracy. Prices are observed quotes and may change at the sportsbook. Saving research does not place or record a wager.</p>
  </div>;
}
function Metric({ label, value }: { label: string; value?: number }) { return <div><p className="font-display text-3xl text-paper md:text-4xl">{value ?? "—"}</p><p className="mt-1 max-w-20 text-[10px] uppercase tracking-wider text-mute">{label}</p></div>; }
function SmallStat({ label, value }: { label: string; value: string }) { return <div className="px-2 first:pl-0"><p className="text-[10px] text-mute">{label}</p><p className="mt-1 font-mono text-lg">{value}</p></div>; }
function onColor(color: string) {
  const match = /^#([0-9a-f]{6})$/i.exec(color.trim());
  if (!match) return "#F4F6FB";
  const n = Number.parseInt(match[1], 16);
  const r = (n >> 16) & 255;
  const g = (n >> 8) & 255;
  const b = n & 255;
  return (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.64 ? "#0C1018" : "#F4F6FB";
}
function wash(color: string) {
  return /^#[0-9a-f]{6}$/i.test(color.trim()) ? `${color.trim()}29` : "transparent";
}
function clubsFor(row: DeskCard) {
  const [awayText, homeText] = (row.matchup || "").split(/\s+at\s+/i);
  return {
    player: presentTeam({ abbreviation: row.team, mark: row.team_mark }),
    away: presentTeam({ abbreviation: row.away_abbr || awayText, mark: row.away_mark }),
    home: presentTeam({ abbreviation: row.home_abbr || homeText, mark: row.home_mark }),
  };
}
function gameClubs(game: DeskGame) {
  const [awayText, homeText] = (game.matchup || "").split(/\s+at\s+/i);
  return {
    away: presentTeam({ abbreviation: game.away_abbr || awayText, mark: game.away_mark }),
    home: presentTeam({ abbreviation: game.home_abbr || homeText, mark: game.home_mark }),
  };
}
function ClubChip({ club, logo = true }: { club: Club; logo?: boolean }) {
  return <span className={`inline-flex items-center gap-1 ${logo ? "py-0.5 pl-0.5 pr-1.5" : "px-1.5 py-1"}`} style={{ background: club.primary }}>{logo ? <TeamMark team={club} size="xs" /> : null}<span className="font-mono text-[10px] uppercase leading-none tracking-wider" style={{ color: onColor(club.primary) }}>{club.abbr}</span></span>;
}
