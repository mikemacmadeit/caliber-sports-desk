import Link from "next/link";
import { HomeBoard } from "@/components/HomeBoard";
import { TodayResearch } from "@/components/TodayResearch";
import { LeagueToggle } from "@/components/LeagueToggle";
import { DayStrip } from "@/components/DayStrip";
import { apiGet } from "@/lib/api";
import type { DeskData } from "@/lib/desk";
import { validDay, validLeague, slateToday, type SlateDays } from "@/lib/days";

export default async function TodayPage({ searchParams }: { searchParams: Promise<{ league?: string; date?: string }> }) {
  const params = await searchParams;
  const league = validLeague(params.league);
  const date = validDay(params.date) || slateToday();
  const friendlyDate = new Date(`${date}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });
  const query = new URLSearchParams({ league, date });
  const [initial, days] = await Promise.all([
    apiGet<DeskData>(`/v1/desk?${query}`, 10000).catch(() => null),
    apiGet<SlateDays>(`/v1/days?league=${league}`, 10000).catch(() => null),
  ]);
  return <div className="space-y-6">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="font-display text-4xl uppercase leading-none sm:text-5xl">{date === slateToday() ? "Today" : "Daily picks"}</h1>
        <p className="mt-2 text-sm text-mute">{friendlyDate}</p>
      </div>
      <Link href={`/track-record?${query}`} className="btn-secondary">View results <span aria-hidden="true">↗</span></Link>
    </header>
    <div className="flex flex-wrap items-center gap-3 border-y border-white/10 py-3">
      <div className="w-full min-w-0 sm:w-auto sm:flex-1">
        <DayStrip today={days?.today || slateToday()} dates={days?.dates || [date]} selected={date} basePath="/" league={league} />
      </div>
      <LeagueToggle value={league} basePath="/" date={date} today={slateToday()} />
    </div>
    <HomeBoard key={`${league}:${date}`} league={league} date={date} games={initial?.games || []} />
    <TodayResearch key={`research:${league}:${date}`} league={league} date={date} />
  </div>;
}
