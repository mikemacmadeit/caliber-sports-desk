import { LedgerCalendar } from "@/components/LedgerCalendar";
import { LedgerDay, type LedgerRow } from "@/components/LedgerDay";
import { LockedCall } from "@/components/LockedCall";

export type LedgerCard = {
  record_status?: string;
  note?: string;
  dates?: string[];
  rows?: LedgerRow[];
  locked?: boolean;
  disclaimer?: string;
};

export type YearMarket = {
  label: string;
  win: number;
  loss: number;
  units: number;
  priced: number;
  push?: number;
  pending?: number;
};

export type YearRecord = {
  year: string;
  days: number;
  win: number;
  loss: number;
  push: number;
  pending: number;
  units: number;
  priced: number;
  markets: YearMarket[];
};

export function LedgerRecord({
  month,
  selected,
  league,
  title,
  card,
  units,
  records = {},
  year,
}: {
  month: string;
  selected: string;
  league: string;
  title: string;
  card: LedgerCard | null;
  units: Record<string, number>;
  records?: Record<string, string>;
  year: YearRecord | null;
}) {
  const archived = card?.record_status === "archived_unverified";
  return (
    <>
      {year ? <YearTotal year={year} /> : null}
      <LedgerCalendar month={month} selected={selected} units={units} records={records} league={league} />
      {card?.locked ? (
        <LockedCall
          title="Open calls are locked"
          detail="Finished results stay on the record. Subscribers see a call before kickoff — $19.99 a month."
        />
      ) : null}
      {archived ? <p role="status" className="text-sm text-gold">Historical archive: pregame publication is unverified. These results are excluded from the verified record and returns.</p> : card?.note ? <p role="status" className="text-sm text-gold">{card.note}</p> : null}
      {card ? (
        <LedgerDay title={archived ? `${title} · Unverified archive` : title} rows={archived ? (card.rows ?? []).map(row => ({ ...row, units: null })) : card.rows ?? []} />
      ) : (
        <p role="alert">The record is temporarily unavailable. Results have not been replaced with zeros.</p>
      )}
      <p className="max-w-3xl text-xs leading-relaxed text-mute">
        {card?.disclaimer || "Research results, not proof of future returns. A missing stat stays pending."}
      </p>
    </>
  );
}

function YearTotal({ year }: { year: YearRecord }) {
  const graded = year.win + year.loss;
  const hit = graded ? year.win / graded : null;
  const open = year.pending ? `${year.pending} still open` : year.push ? (year.push === 1 ? "1 push" : `${year.push} pushes`) : "Graded";
  return (
    <section className="plate p-4 sm:p-5" aria-label={`${year.year} record`}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="font-display text-3xl uppercase leading-none tracking-wide">{year.year}</h2>
        <p className="font-mono text-xs uppercase tracking-[0.16em] text-mute">
          {year.days} {year.days === 1 ? "day" : "days"} · spreads, moneylines, touchdowns, and props
        </p>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-4">
        <YearTile label="Record" value={`${year.win}–${year.loss}`} hint={open} />
        <YearTile label="Hit rate" value={hit == null ? "—" : `${(hit * 100).toFixed(1)}%`} hint={`${graded} graded`} />
        <YearTile
          label="Units"
          value={year.priced ? signed(year.units) : "—"}
          hint={year.priced ? `${year.priced} priced picks` : "No prices graded"}
          tone={year.priced && year.units > 0 ? "win" : year.priced && year.units < 0 ? "loss" : undefined}
        />
        <YearTile label="Days" value={String(year.days)} hint="Saved on the record" />
      </div>
      <YearMarkets year={year} />
    </section>
  );
}

function YearMarkets({ year }: { year: YearRecord }) {
  const rows = [
    { label: "Everything", win: year.win, loss: year.loss, push: year.push, pending: year.pending, units: year.units, priced: year.priced },
    ...year.markets,
  ];
  return (
    <div className="mt-5 overflow-x-auto">
      <table className="w-full min-w-[36rem] text-left">
        <caption className="sr-only">Year totals by market</caption>
        <thead>
          <tr className="font-mono text-[10px] uppercase tracking-[0.16em] text-mute">
            <th className="py-2 pr-4 font-normal">Market</th>
            <th className="py-2 pr-4 font-normal">Record</th>
            <th className="py-2 pr-4 font-normal">Hit rate</th>
            <th className="py-2 pr-4 text-right font-normal">Units</th>
            <th className="py-2 text-right font-normal">Open</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((market) => {
            const graded = market.win + market.loss;
            const hit = graded ? `${((market.win / graded) * 100).toFixed(1)}%` : "—";
            const pending = market.pending;
            return (
              <tr key={market.label} className={market.label === "Everything" ? "border-t border-white/15 font-semibold" : "border-t border-white/10"}>
                <th className="py-3 pr-4 text-left font-display text-xl uppercase leading-none tracking-wide" scope="row">{market.label}</th>
                <td className="py-3 pr-4 font-mono text-sm">
                  {market.win}–{market.loss}
                  {market.push ? <span className="text-xs text-mute">{` · ${market.push === 1 ? "1 push" : `${market.push} pushes`}`}</span> : null}
                </td>
                <td className="py-3 pr-4 font-mono text-sm">{hit}</td>
                <td className={`py-3 pr-4 text-right font-mono text-sm ${market.priced && market.units > 0 ? "text-green-300" : market.priced && market.units < 0 ? "text-red-300" : ""}`}>
                  {market.priced ? signed(market.units) : "—"}
                </td>
                <td className="py-3 text-right font-mono text-sm text-mute">{pending == null ? "—" : pending}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {year.markets.some((market) => market.label === "Moneyline") ? (
        <p className="mt-2 text-xs text-mute">The combined record counts every row. A game already saved keeps that line. Units are only the picks that had a posted price.</p>
      ) : null}
    </div>
  );
}

function YearTile({ label, value, hint, tone }: { label: string; value: string; hint: string; tone?: "win" | "loss" }) {
  return (
    <div>
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-mute">{label}</p>
      <p className={`mt-2 font-display text-4xl uppercase leading-none tracking-wide ${tone === "win" ? "text-green-300" : tone === "loss" ? "text-red-300" : "text-paper"}`}>{value}</p>
      <p className="mt-2 text-xs text-mute">{hint}</p>
    </div>
  );
}

function signed(value: number) {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}
