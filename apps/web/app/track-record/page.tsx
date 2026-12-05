import Link from "next/link";
import { LedgerRecord, type LedgerCard, type YearRecord } from "@/components/LedgerRecord";
import { PageHeader } from "@/components/PageHeader";
import { apiGet } from "@/lib/api";
import { validDay, validLeague, validMonth, dayParts, slateToday } from "@/lib/days";
import { completeYear } from "@/lib/fullYear";
import { completeDayCard, marksForMonth } from "@/lib/ledgerMarks";


export default async function TrackRecordPage({
  searchParams,
}: {
  searchParams: Promise<{ league?: string; date?: string; month?: string }>;
}) {
  const params = await searchParams;
  const league = validLeague(params.league);
  // Open on today's slate day. The calendar is how past days are reached.
  const selected = validDay(params.date) || slateToday();
  const month = validMonth(params.month) || selected.slice(0, 7);
  const when = dayParts(selected);
  // Keep the API's grades, archive provenance and aggregates together. A board
  // or bundled archive cannot fill a missing official result or total.
  const [loaded, calendar, year] = await Promise.all([
    apiGet<LedgerCard>(`/v1/published/day?date=${selected}&league=${league}`, 20000).catch(() => null),
    apiGet<{ units: Record<string, number>; records?: Record<string, string> }>(`/v1/published/calendar?month=${month}&league=${league}`, 20000).catch(() => null),
    apiGet<YearRecord>(`/v1/published/year?year=${selected.slice(0, 4)}&league=${league}`, 20000).catch(() => null),
  ]);
  // Always finish the open day from the live board. The month and year overlays
  // fan out over many days, so those stay under a shared budget and fall back
  // to the official API numbers inside the serverless time limit.
  const dayCard = await completeDayCard(loaded, selected, league);
  const fallbackMarks = {
    units: (calendar?.units ?? {}) as Record<string, number>,
    records: {} as Record<string, string>,
    card: dayCard,
  };
  const dates = dayCard?.dates ?? loaded?.dates ?? [];
  const [marked, yearRecord] = await Promise.all([
    calendar
      ? budget(marksForMonth(month, league, calendar.units ?? {}, dayCard, selected), fallbackMarks, OVERLAY_BUDGET_MS)
      : Promise.resolve(fallbackMarks),
    budget(completeYear(year, dates, league, slateToday()), year, OVERLAY_BUDGET_MS),
  ]);
  // Prefer the selected-day board fill when the month budget falls back empty.
  const card = marked.card?.rows?.length ? marked.card : dayCard;

  return (
    <div className="space-y-8">
      <PageHeader
        kicker="Original picks · original prices"
        title="The permanent record"
        lede="Pick a day to see saved pregame recommendations at their original prices. Research selections and unverified archives stay separate from betting returns."
      />
      <nav className="flex flex-wrap gap-3" aria-label="League">
        {["all", "nfl", "fbs"].map((item) => (
          <Link key={item} href={leagueHref(item, selected, month)} className={item === league ? "text-gold" : "text-mute"}>
            {item.toUpperCase()}
          </Link>
        ))}
      </nav>
      {!card || !year || !calendar ? <p role="status" className="text-sm text-mute">Some records are temporarily unavailable. Refresh to try again.</p> : null}
      <LedgerRecord month={month} selected={selected} league={league} title={`${when.weekday} · ${when.monthDay}`} card={card} units={marked.units} records={{ ...(calendar?.records ?? {}), ...marked.records }} year={yearRecord} />
    </div>
  );
}

const OVERLAY_BUDGET_MS = 6000;

// Resolve with the fallback if the work is not done within the budget.
function budget<T>(work: Promise<T>, fallback: T, ms: number): Promise<T> {
  return new Promise<T>((resolve) => {
    const timer = setTimeout(() => resolve(fallback), ms);
    work.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      () => {
        clearTimeout(timer);
        resolve(fallback);
      },
    );
  });
}

function leagueHref(league: string, date: string, month: string) {
  const params = new URLSearchParams({ date, month });
  if (league !== "all") params.set("league", league);
  return `/track-record?${params}`;
}
