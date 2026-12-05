import Link from "next/link";
import { DayStrip, EmptyDay } from "@/components/DayStrip";
import { LeagueToggle } from "@/components/LeagueToggle";
import { PageHeader } from "@/components/PageHeader";
import { SlateBoard } from "@/components/SlateBoard";
import { apiGet, type SlateResponse } from "@/lib/api";
import { validDay, validLeague, dayParts, slateToday, type SlateDays, withQuery } from "@/lib/days";
import { collapseSlateGames } from "@/lib/sameGame";

export default async function SchedulePage({ searchParams }: {
  searchParams: Promise<{ league?: string; date?: string }>;
}) {
  const params = await searchParams;
  const league = validLeague(params.league);
  const selected = validDay(params.date) || slateToday();
  const [days, data] = await Promise.all([
    apiGet<SlateDays>(`/v1/days?league=${league}`, 8000).catch(() => null),
    apiGet<SlateResponse>(`/v1/slate?league=${league}&date=${selected}`, 8000).catch(() => null),
  ]);
  const today = days?.today || slateToday();
  const next = days?.dates.find(day => day > selected) ?? null;
  const games = collapseSlateGames(data?.games ?? []);
  return <div className="space-y-6">
    <PageHeader
      kicker={`${selected === today ? "Today" : dayParts(selected).weekday} · ${dayParts(selected).monthDay}`}
      title="Schedule"
      lede="Find a game, check its status, and open the matchup."
      action={<LeagueToggle value={league} basePath="/schedule" date={selected} today={today} />}
    />
    {days ? <DayStrip today={today} dates={days.dates} selected={selected} basePath="/schedule" league={league} /> : null}
    {!data ? <div className="plate p-5" role="status">
      <p>The schedule is temporarily unavailable.</p>
      <a className="filter-link mt-2 text-gold" href={withQuery("/schedule", { league, date: selected })}>Try again</a>
    </div> : games.length ? <SlateBoard key={`${league}:${selected}`} games={games} versions={data.model_versions} path={`/v1/slate?league=${league}&date=${selected}`} /> : <EmptyDay
      selected={selected} today={today} next={next}
      href={next ? withQuery("/schedule", { league, date: next }) : null}
    />}
    <nav aria-label="Explore picks for this day" className="flex flex-wrap gap-2 border-t border-white/10 pt-4">
      {[["/ats", "Spreads & Moneyline"], ["/anytime-td", "Anytime TD"], ["/props", "Player Props"], ["/parlays", "Parlays"]].map(([path, label]) => (
        <Link key={path} className="filter-link text-gold" href={withQuery(path, { league, date: selected })}>{label} →</Link>
      ))}
    </nav>
  </div>;
}
