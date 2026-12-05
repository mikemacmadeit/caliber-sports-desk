"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

type MarketRecord = { label: string; win: number; loss: number; units: number; priced: number };

type YearRecord = {
  year: string;
  days: number;
  win: number;
  loss: number;
  push: number;
  pending: number;
  units: number;
  priced: number;
  markets: MarketRecord[];
};

const cache = new Map<string, { value: YearRecord; expires: number }>();
const inflight = new Map<string, Promise<YearRecord>>();

function cachedYear(key: string): YearRecord | null {
  const hit = cache.get(key);
  if (!hit || hit.expires <= Date.now()) { cache.delete(key); return null; }
  return hit.value;
}

function loadYear(league: string, year: number) {
  const key = `${year}:${league}`;
  const hit = cachedYear(key);
  if (hit) return Promise.resolve(hit);
  const pending = inflight.get(key);
  if (pending) return pending;
  const request = fetch(`/api/record?year=${year}&league=${encodeURIComponent(league)}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(60000),
  })
    .then(async (res) => {
      if (!res.ok) throw new Error("The year total is temporarily unavailable.");
      return res.json() as Promise<YearRecord>;
    })
    .then((value) => {
      cache.set(key, { value, expires: Date.now() + 30000 });
      inflight.delete(key);
      return value;
    })
    .catch((error: unknown) => {
      inflight.delete(key);
      throw error;
    });
  inflight.set(key, request);
  return request;
}

export function PublicRecord({ league = "all" }: { league?: string }) {
  const year = Number(new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone: "America/Chicago" }).format(new Date()));
  const [record, setRecord] = useState<YearRecord | null>(() => cachedYear(`${year}:${league}`));
  const [loadedKey, setLoadedKey] = useState(`${year}:${league}`);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancel = false;
    setFailed(false);
    const key = `${year}:${league}`;
    setRecord(cachedYear(key));
    setLoadedKey(key);
    const refresh = () => loadYear(league, year)
      .then((value) => {
        if (!cancel) { setRecord(value); setFailed(false); }
      })
      .catch(() => {
        if (!cancel) setFailed(true);
      });
    void refresh();
    const timer = setInterval(() => { if (document.visibilityState === "visible") void refresh(); }, 30000);
    return () => {
      cancel = true;
      clearInterval(timer);
    };
  }, [league, year]);

  // A changed filter must not render the previous league while its request loads.
  if (loadedKey !== `${year}:${league}`) return <section className="plate p-5" aria-label="Public record"><p role="status">Opening the public record…</p></section>;
  const graded = record ? record.win + record.loss : 0;
  const hit = graded ? (record!.win / graded) * 100 : null;
  const ledger = league === "all" ? "/track-record" : `/track-record?league=${league}`;

  return (
    <section className="plate p-4 sm:p-5" aria-label="Public record">
      <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2">
        <h2 className="font-display text-2xl uppercase tracking-wide">{record?.year || year} saved-pick results</h2>
        <Link href={ledger} className="filter-link text-gold">View all results →</Link>
      </div>
      {!record && !failed ? <p role="status" className="mt-2 text-sm text-mute">Opening the public record…</p> : null}
      {failed ? <p role="status" className="mt-2 text-sm text-mute">{record ? "Refresh failed. Showing the last loaded totals." : "The year total is temporarily unavailable. Try the Results page."}</p> : null}
      {record && !graded ? <p className="mt-2 text-sm text-mute">No wins or losses graded in {record.year} yet.{record.pending ? ` ${record.pending} picks pending.` : ""}</p> : null}
      {record && graded > 0 ? <>
        <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-3">
          <Stat label="Win–loss" value={`${record.win}–${record.loss}`} hint={`${record.pending} pending`} />
          <Stat label="Hit rate" value={hit == null ? "—" : `${hit.toFixed(1)}%`} hint={`${graded} graded`} />
          <Stat label="Net units" value={record.priced ? signed(record.units) : "—"} hint={record.priced ? `${record.priced} priced picks` : "No prices graded"}
            tone={record.priced && record.units > 0 ? "text-green-300" : record.priced && record.units < 0 ? "text-red-300" : "text-paper"} />
        </dl>
        <p className="mt-3 text-xs leading-relaxed text-mute">One unit is one standard stake. Open Results to check the source and status of each selection.</p>
      </> : null}
    </section>
  );
}

function Stat({ label, value, hint, tone = "text-paper" }: { label: string; value: string; hint: string; tone?: string }) {
  return <div>
    <dt className="text-xs text-mute">{label}</dt>
    <dd className={`mt-1 font-display text-3xl leading-none ${tone}`}>{value}</dd>
    <dd className="mt-1 text-xs text-mute">{hint}</dd>
  </div>;
}

function signed(value: number) {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}
