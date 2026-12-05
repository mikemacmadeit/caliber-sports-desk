import Link from "next/link";
import { redirect } from "next/navigation";
import { DayStrip, EmptyDay } from "@/components/DayStrip";
import { LeagueToggle } from "@/components/LeagueToggle";
import { PageHeader } from "@/components/PageHeader";
import { PropBoard } from "@/components/PropBoard";
import { PropDeskPanel } from "@/components/PropDeskPanel";
import { TodayPropPicks } from "@/components/TodayPropPicks";
import { apiGet } from "@/lib/api";
import { validDay, validLeague, slateToday, dayParts, type SlateDays, withQuery } from "@/lib/days";

const MARKETS = [
  { id: "receptions", label: "Receptions" },
  { id: "receiving_yards", label: "Receiving" },
  { id: "rushing_yards", label: "Rushing" },
];

export default async function PropsPage({
  searchParams,
}: {
  searchParams: Promise<{ league?: string; market?: string; date?: string; view?: string }>;
}) {
  const params = await searchParams;
  const league = validLeague(params.league);
  const dateParam = validDay(params.date);
  if (params.market === "anytime_td") redirect(withQuery("/anytime-td", { league, date: dateParam }));
  const market = MARKETS.some(item => item.id === params.market) ? params.market! : "receptions";
  const browse = params.view === "browse" || (!params.view && Boolean(params.market));
  const view = browse ? "browse" : "picks";

  let days: SlateDays | null = null;
  let daysError: string | null = null;
  try {
    days = await apiGet<SlateDays>(`/v1/days?league=${league}`, 10000);
  } catch (e) {
    daysError = e instanceof Error ? e.message : "days unavailable";
  }

  const selected = dateParam || days?.today || slateToday();
  const next = days?.dates.find((d) => d > selected) ?? null;
  const onSlate = !days || days.dates.includes(selected) || selected <= days.today;

  return (
    <div className="space-y-6">
      <PageHeader
        accent="signal"
        kicker={
          days && selected === days.today
            ? `Today · ${dayParts(selected).monthDay}`
            : dayParts(selected).monthDay
        }
        title="Player Props"
        lede="Our player selections, or the full board of receptions and yardage lines."
        action={
          <LeagueToggle
            value={league}
            basePath="/props"
            date={selected}
            today={days?.today || selected}
            extra={{ view, market: browse ? market : undefined }}
          />
        }
      />
      {days ? (
        <DayStrip
          today={days.today}
          dates={days.dates}
          selected={selected}
          basePath="/props"
          league={league}
          extra={{ view, market: browse ? market : undefined }}
        />
      ) : null}
      {daysError ? (
        <div className="plate border border-gold/30 px-6 py-4 text-sm text-mute">
          <p>The day list is taking a moment. The picks below still load.</p>
        </div>
      ) : null}
      <nav className="flex flex-wrap gap-2 border-b border-white/10 pb-3" aria-label="Player props view">
        {[["picks", "Our picks"], ["browse", "Browse all lines"]].map(([key, label]) => (
          <Link key={key} aria-current={view === key ? "page" : undefined}
            className={`filter-link rounded-md border ${view === key ? "border-gold bg-gold text-ink-950" : "border-white/15 text-mute"}`}
            href={withQuery("/props", { league, date: selected, view: key, market: key === "browse" ? market : undefined })}>{label}</Link>
        ))}
      </nav>
      {!browse ? <>
        <PropDeskPanel key={`${league}:${selected}`} league={league} date={selected} />
        <TodayPropPicks league={league} date={selected} hideWhenEmpty />
      </> : <>
      <nav className="flex flex-wrap gap-2" aria-label="Browse prop markets">
        {MARKETS.map((m) => (
          <Link
            key={m.id}
            href={withQuery("/props", {
              league,
              market: m.id,
              view: "browse",
              date: days && selected === days.today ? undefined : selected,
            })}
            aria-current={market === m.id ? "page" : undefined}
            className={`filter-link rounded-md border font-medium ${
              market === m.id ? "bg-gold text-ink-950" : "border border-white/15 text-mute hover:text-paper"
            }`}
          >
            {m.label}
          </Link>
        ))}
      </nav>
      {onSlate ? (
        <PropBoard key={`${league}:${selected}:${market}`} league={league} date={selected} market={market} />
      ) : (
        <EmptyDay
          selected={selected}
          today={days?.today || selected}
          next={next}
          href={
            next
              ? withQuery("/props", {
                  league,
                  market,
                  view: "browse",
                  date: days && next === days.today ? undefined : next,
                })
              : null
          }
        />
      )}
      </>}
    </div>
  );
}

