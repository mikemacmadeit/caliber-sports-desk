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
  const [access, setAccess] = useState<"guest" | "account" | "member">("guest");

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

  useEffect(() => {
    let cancel = false;
    fetch("/api/auth/me", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancel) return;
        if (data?.user?.subscribed || data?.user?.admin) setAccess("member");
        else if (data?.user) setAccess("account");
        else setAccess("guest");
      })
      .catch(() => {
        if (!cancel) setAccess("guest");
      });
    return () => {
      cancel = true;
    };
  }, []);

  // A changed filter must not render the previous league while its request loads.
  if (loadedKey !== `${year}:${league}`) return <section className="plate p-5" aria-label="Public record"><p role="status">Opening the public record…</p></section>;
  const graded = record ? record.win + record.loss : 0;
  const hit = graded ? (record!.win / graded) * 100 : null;
  const ledger = league === "all" ? "/track-record" : `/track-record?league=${league}`;

  return (
    <section className="plate px-5 py-5 sm:px-6" aria-label="Public record">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="kicker">The record stays on the page</p>
          <h2 className="mt-2 font-display text-3xl uppercase leading-none tracking-wide sm:text-4xl">
            {record?.year || year} · what the calls did
          </h2>
        </div>
        <Link href={ledger} className="inline-flex min-h-11 items-center font-display text-xl uppercase tracking-wide text-gold">
          Full ledger →
        </Link>
      </div>

      {!record && !failed ? <p className="mt-4 text-sm text-mute">Opening the public record…</p> : null}
      {failed && !record ? (
        <p className="mt-4 text-sm text-mute">The year total is taking a moment. The full ledger is still open.</p>
      ) : null}
      {failed && record ? <p role="status" className="mt-4 text-sm text-mute">Record refresh failed. Showing the last loaded totals.</p> : null}
      {record && record.days === 0 ? (
        <p className="mt-4 max-w-xl text-sm text-paper/80">
          No graded calls in {record.year} yet. Finished games land here, including the ones that lost.
        </p>
      ) : null}
      {record && record.days > 0 ? (
        <>
          <div className="mt-4 grid gap-3 sm:grid-cols-4">
            <Stat label="Record" value={`${record.win}–${record.loss}`} hint={record.pending ? `${record.pending} still open` : "Graded"} />
            <Stat label="Hit rate" value={hit == null ? "—" : `${hit.toFixed(1)}%`} hint={`${graded} graded`} />
            <Stat
              label="Units"
              value={record.priced ? signed(record.units) : "—"}
              hint={record.priced ? `${record.priced} priced picks` : "No prices graded"}
              tone={record.priced && record.units > 0 ? "text-green-300" : record.priced && record.units < 0 ? "text-red-300" : "text-paper"}
            />
            <Stat label="Days" value={String(record.days)} hint="Saved on the record" />
          </div>
          {record.markets.length ? (
            <p className="mt-4 font-mono text-xs uppercase tracking-[0.12em] text-mute">
              {record.markets.map((market) => `${market.label} ${market.win}–${market.loss}${market.priced ? ` ${signed(market.units)}` : ""}`).join(" · ")}
            </p>
          ) : null}
        </>
      ) : null}

      {access === "member" ? null : (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-4">
          <p className="max-w-xl text-sm leading-relaxed text-paper/80">
            This part is free. The next call — the side, the prop, the ticket — opens before kickoff with a subscription.
          </p>
          <Link
            href={access === "account" ? "/account" : "/signup"}
            className="inline-flex min-h-11 items-center bg-gold px-4 font-display text-xl uppercase tracking-wide text-ink-950"
          >
            See the call
          </Link>
        </div>
      )}
    </section>
  );
}

function Stat({ label, value, hint, tone = "text-paper" }: { label: string; value: string; hint: string; tone?: string }) {
  return (
    <div>
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-mute">{label}</p>
      <p className={`mt-2 font-display text-4xl uppercase leading-none tracking-wide ${tone}`}>{value}</p>
      <p className="mt-2 text-xs text-mute">{hint}</p>
    </div>
  );
}

function signed(value: number) {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}
