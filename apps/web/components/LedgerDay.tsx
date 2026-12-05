"use client";

import { useMemo, useState } from "react";

export type LedgerRow = {
  pick_id: string;
  game_id?: string | null;
  market_id: string;
  league_id: string;
  sentence: string;
  detail?: string | null;
  result: string;
  kickoff_utc?: string | null;
  units?: number | null;
};

const GROUPS: [string, string][] = [
  ["moneyline", "Moneyline"],
  ["point_spread", "Spreads"],
  ["anytime_td", "Anytime TD"],
  ["receptions", "Receptions"],
  ["rushing_yards", "Rushing yards"],
  ["receiving_yards", "Receiving yards"],
];

const FILTERS = [
  ["all", "All"],
  ["win", "Wins"],
  ["loss", "Losses"],
  ["push", "Pushes"],
  ["void", "Voids"],
  ["pending", "Pending"],
] as const;

type Filter = (typeof FILTERS)[number][0];

export function LedgerDay({
  title,
  rows,
}: {
  title: string;
  rows: LedgerRow[];
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const [market, setMarket] = useState("all");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const totals = useMemo(() => score(rows), [rows]);
  const groups = useMemo(() => [
    ...GROUPS,
    ...Array.from(new Set(rows.map(row => row.market_id)))
      .filter(id => !GROUPS.some(([known]) => known === id))
      .map(id => [id, id.replace(/_/g, " ")] as [string, string]),
  ], [rows]);
  const markets = useMemo(
    () => groups.map(([id, label]) => ({ id, label, ...score(rows.filter((row) => row.market_id === id)) })).filter((item) => item.count > 0),
    [rows, groups],
  );
  const visible = rows.filter((row) => (market === "all" || row.market_id === market) && matchesResult(row.result, filter));

  if (!rows.length) {
    return (
      <section className="space-y-3" aria-label={`${title} results`}>
        <h2 className="font-display text-4xl uppercase leading-none tracking-wide">{title}</h2>
        <p className="text-sm text-mute">The desk did not name a pick for this day.</p>
      </section>
    );
  }

  return (
    <section className="space-y-6" aria-label={`${title} results`}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="font-display text-4xl uppercase leading-none tracking-wide">{title}</h2>
        <p className="font-mono text-xs uppercase tracking-[0.16em] text-mute">{rows.length} picks</p>
      </div>

      <div className="grid grid-cols-3 gap-2 sm:gap-3">
        <Tile label="Record" value={`${totals.win}–${totals.loss}`} hint={totals.pending ? `${totals.pending} still open` : totals.push ? pushLabel(totals.push) : "Graded"} />
        <Tile label="Hit rate" value={totals.hit == null ? "—" : percent(totals.hit)} hint={`${totals.graded} graded`} />
        <Tile label="Net units" value={totals.priced ? signed(totals.units) : "—"} hint={totals.priced ? `${totals.priced} priced picks` : "No prices graded"} tone={totals.units > 0 ? "win" : totals.units < 0 ? "loss" : undefined} />
      </div>

      <details className="plate p-4">
        <summary className="min-h-11 cursor-pointer content-center text-sm text-gold">Market totals and how returns are counted</summary>
        <p className="mb-3 text-xs leading-relaxed text-mute">One unit is one standard stake. Returns require a recorded price; missing prices do not count as zero returns. Hit rate uses wins and losses only. Pushes and voids are separate.</p>
        <div className="overflow-x-auto" role="region" aria-label="Market totals; scroll horizontally for all columns" tabIndex={0}>
        <table className="w-full min-w-[32rem] text-left">
          <caption className="sr-only">Totals by market</caption>
          <thead>
            <tr className="text-xs text-mute">
              <th className="px-4 py-3 font-normal">Market</th>
              <th className="px-4 py-3 font-normal">Record</th>
              <th className="px-4 py-3 font-normal">Hit rate</th>
              <th className="px-4 py-3 text-right font-normal">Units</th>
            </tr>
          </thead>
          <tbody>
            <TotalRow label="Whole day" tally={totals} strong />
            {markets.map((item) => (
              <TotalRow key={item.id} label={item.label} tally={item} />
            ))}
          </tbody>
        </table>
        </div>
      </details>

      <div className="flex flex-wrap gap-2" aria-label="Show">
        {FILTERS.map(([value, label]) => {
          const count = rows.filter(row => matchesResult(row.result, value)).length;
          return (
            <button key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)} className={chip(filter === value)}>
              {label} {count}
            </button>
          );
        })}
        <span className="mx-1 hidden w-px bg-white/10 sm:block" />
        <button type="button" aria-pressed={market === "all"} onClick={() => setMarket("all")} className={chip(market === "all")}>
          Every market
        </button>
        {markets.map((item) => (
          <button key={item.id} type="button" aria-pressed={market === item.id} onClick={() => setMarket(item.id)} className={chip(market === item.id)}>
            {item.label}
          </button>
        ))}
      </div>

      {groups.map(([id, label]) => {
        const group = visible.filter((row) => row.market_id === id);
        if (!group.length) return null;
        const full = score(rows.filter((row) => row.market_id === id));
        const expanded = open[id] !== false;
        return (
          <div key={id} className="plate">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <h3 className="font-display text-2xl uppercase leading-none tracking-wide">{label}</h3>
                <p className="mt-1 font-mono text-xs uppercase tracking-[0.14em] text-mute">
                  {full.win}–{full.loss}
                  {full.hit == null ? "" : ` · ${percent(full.hit)}`}
                  {full.priced ? ` · ${signed(full.units)} units` : ""}
                </p>
              </div>
              <button
                type="button"
                aria-expanded={expanded}
                onClick={() => setOpen((current) => ({ ...current, [id]: !expanded }))}
                className={chip(expanded)}
              >
                {expanded ? "Hide picks" : `Show ${group.length} picks`}
              </button>
            </div>
            {expanded ? (
              <ul className="grid border-t border-white/10 sm:grid-cols-2">
                {group.map((row) => (
                  <ResultLine key={row.pick_id} row={row} />
                ))}
              </ul>
            ) : null}
          </div>
        );
      })}
      {visible.length === 0 ? <p className="text-sm text-mute">Nothing in this filter.</p> : null}
      {rows.length && !rows.some((row) => row.market_id === "receptions" || row.market_id === "rushing_yards" || row.market_id === "receiving_yards") ? (
        <p className="text-sm text-mute">No receptions or yardage picks were saved for this day.</p>
      ) : null}
    </section>
  );
}

function TotalRow({ label, tally, strong = false }: { label: string; tally: Tally; strong?: boolean }) {
  return (
    <tr className={`border-t border-white/10 ${strong ? "bg-white/[0.03]" : ""}`}>
      <th className="px-4 py-3 text-left font-normal">
        <span className={strong ? "font-display text-xl uppercase tracking-wide" : ""}>{label}</span>
        <span className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-white/10">
          <span className="bg-green-500" style={{ width: share(tally.win, tally.count) }} />
          <span className="bg-red-500" style={{ width: share(tally.loss, tally.count) }} />
        </span>
      </th>
      <td className="px-4 py-3 font-mono text-sm">
        <span className="text-green-300">{tally.win}</span>
        <span className="text-mute">–</span>
        <span className="text-red-300">{tally.loss}</span>
        {tally.pending ? <span className="text-mute"> · {tally.pending} open</span> : null}
      </td>
      <td className="px-4 py-3 font-mono text-sm">{tally.hit == null ? "—" : percent(tally.hit)}</td>
      <td className={`px-4 py-3 text-right font-mono text-sm ${toneClass(tally.priced ? tally.units : 0)}`}>
        {tally.priced ? signed(tally.units) : "—"}
      </td>
    </tr>
  );
}

function ResultLine({ row }: { row: LedgerRow }) {
  const won = row.result === "win";
  const lost = row.result === "loss";
  const missed = row.result === "void";
  const label = won ? "Win" : lost ? "Loss" : row.result === "push" ? "Push" : missed ? "Void" : "Pending";
  const bits = splitDetail(row.detail);
  return (
    <li className={`grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-x-3 border-t border-white/10 px-4 py-3 first:border-t-0 sm:odd:border-r sm:[&:nth-child(2)]:border-t-0 ${won ? "bg-green-500/5" : lost ? "bg-red-500/5" : ""}`}>
      <span aria-label={label} className={`flex h-5 w-5 items-center justify-center rounded-full text-xs font-bold ${won ? "bg-green-500 text-black" : lost ? "bg-red-500 text-white" : "bg-white/10 text-mute"}`}>
        {won ? "✓" : lost ? "✕" : "–"}
      </span>
      <div className="min-w-0">
        <p className="break-words text-sm leading-relaxed text-paper">{row.sentence}</p>
        <p className="mt-1 text-xs text-mute">{label}{bits.outcome ? ` · ${bits.outcome}` : ""}</p>
        {row.detail ? <details className="mt-1 text-xs text-mute">
          <summary className="inline-flex min-h-11 cursor-pointer items-center text-gold">Result details</summary>
          <p className="pb-2 leading-relaxed">{row.detail}</p>
        </details> : null}
      </div>
      <span className={`text-right font-mono text-xs ${toneClass(row.units)}`}>{row.units == null ? "" : `${signed(row.units)}u`}</span>
    </li>
  );
}

function splitDetail(detail?: string | null) {
  const parts = (detail || "").split(" · ").map((part) => part.trim()).filter(Boolean);
  const outcome = parts.find((part) => part.startsWith("Final ") || part.startsWith("Actual ")) ?? "";
  return { outcome: outcome.replace(/^Final |^Actual /, "") };
}

function Tile({ label, value, hint, tone }: { label: string; value: string; hint: string; tone?: "win" | "loss" }) {
  return (
    <div className="plate px-4 py-4">
      <p className="text-xs text-mute">{label}</p>
      <p className={`mt-2 font-display text-3xl uppercase leading-none tracking-wide ${tone === "win" ? "text-green-300" : tone === "loss" ? "text-red-300" : "text-paper"}`}>{value}</p>
      <p className="mt-2 text-xs text-mute">{hint}</p>
    </div>
  );
}

type Tally = { count: number; win: number; loss: number; push: number; pending: number; graded: number; hit: number | null; units: number; priced: number };

function score(rows: LedgerRow[]): Tally {
  const win = rows.filter((row) => row.result === "win").length;
  const loss = rows.filter((row) => row.result === "loss").length;
  const push = rows.filter((row) => row.result === "push").length;
  const pending = rows.filter((row) => row.result !== "win" && row.result !== "loss" && row.result !== "push" && row.result !== "void").length;
  const pricedRows = rows.filter((row) => row.units != null && row.result !== "pending");
  const units = pricedRows.reduce((sum, row) => sum + Number(row.units), 0);
  const graded = win + loss;
  return { count: rows.length, win, loss, push, pending, graded, hit: graded ? win / graded : null, units, priced: pricedRows.length };
}

function chip(active: boolean) {
  return `min-h-11 rounded-md border px-3 py-2 text-sm ${active ? "border-gold bg-gold text-ink-950" : "border-white/15 text-paper"}`;
}

function matchesResult(result: string, filter: Filter) {
  return filter === "all" || (filter === "pending" ? !["win", "loss", "push", "void"].includes(result) : result === filter);
}

function pushLabel(count: number) {
  return count === 1 ? "1 push" : `${count} pushes`;
}

function percent(value: number) {
  return `${(value * 100).toFixed(1)}%`;
}

function signed(value: number) {
  const text = `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
  return text;
}

function toneClass(value: number | null | undefined) {
  if (value == null || value === 0) return "text-mute";
  return value > 0 ? "text-green-300" : "text-red-300";
}

function share(part: number, total: number) {
  if (!total) return "0%";
  return `${(part / total) * 100}%`;
}
