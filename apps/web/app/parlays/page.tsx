import { DayStrip, EmptyDay } from "@/components/DayStrip";
import { LockedCall } from "@/components/LockedCall";
import { PublicRecord } from "@/components/PublicRecord";
import { LeagueToggle } from "@/components/LeagueToggle";
import { PageHeader } from "@/components/PageHeader";
import { ParlayBoard } from "@/components/ParlayBoard";
import { apiGet, type ParlayCard, type PropRow, type SlateResponse } from "@/lib/api";
import type { AtsRow } from "@/components/AtsBoard";
import type { QualifiedPrice, QualifiedSpread } from "@/components/QualifiedBoard";
import type { PropDeskCall } from "@/components/PropDesk";
import { validDay, validLeague, dayParts, slateToday, type SlateDays, withQuery } from "@/lib/days";
import { gameParlays } from "@/lib/gameParlays";
import { kickoffParts, pct } from "@/lib/format";
import { collapseSlateGames, withoutSameGameSpreads } from "@/lib/sameGame";

export const metadata = {
  title: "Parlays — Caliber",
  description: "The day's tickets, already built from the slate.",
};

export default async function ParlaysPage({
  searchParams,
}: {
  searchParams: Promise<{ league?: string; date?: string }>;
}) {
  const params = await searchParams;
  const league = validLeague(params.league);
  const dateParam = validDay(params.date);
  const selectedGuess = dateParam || slateToday();
  const [days, guessed] = await Promise.all([
    load<SlateDays>(`/v1/days?league=${league}`, 8000),
    load<ParlayCard>(`/v1/parlays/card?league=${league}&date=${selectedGuess}`, 8000),
  ]);
  const today = days.data?.today ?? slateToday();
  const selected = dateParam || today;
  const next = days.data?.dates.find((d) => d > selected) ?? null;
  const card = selected === selectedGuess ? guessed : await load<ParlayCard>(`/v1/parlays/card?league=${league}&date=${selected}`, 8000);
  const [desk, ats, called, bets, slate] = await Promise.all([
    load<{ calls?: PropDeskCall[]; locked?: boolean }>(`/v1/props/desk?league=${league}&date=${selected}`, 8000),
    load<{ rows?: AtsRow[]; locked?: boolean }>(`/v1/ats?league=${league}&sort=kickoff&date=${selected}`, 8000),
    load<{ rows?: PropRow[]; locked?: boolean }>(`/v1/anytime-td/replay?league=${league}&date=${selected}&detail=card`, 8000),
    load<{ spreads?: QualifiedSpread[]; prices?: QualifiedPrice[]; locked?: boolean }>(`/v1/best-bets?league=${league}&date=${selected}`, 8000),
    load<SlateResponse>(`/v1/slate?league=${league}&date=${selected}`, 8000),
  ]);
  const gamesOnSlate = slate.data
    ? collapseSlateGames(slate.data.games ?? []).length
    : (card.data?.games_on_slate ?? 0);
  const when = selected === today ? `Today · ${dayParts(selected).monthDay}` : `${dayParts(selected).weekday} · ${dayParts(selected).monthDay}`;
  const sameGame = gameParlays({
    spreads: ats.data?.locked ? [] : ats.data?.rows,
    props: desk.data?.locked ? [] : desk.data?.calls,
    prices: bets.data?.locked ? [] : bets.data?.prices,
    scorers: called.data?.locked ? [] : called.data?.rows,
  });
  const seen = new Set((card.data?.tickets ?? []).map((ticket) => ticket.id));
  const tickets = withoutSameGameSpreads([
    ...sameGame.filter((ticket) => !seen.has(ticket.id)),
    ...(card.data?.tickets ?? []),
  ]);
  const lead = tickets[0];

  return (
    <div className="space-y-8">
      <PageHeader
        kicker={when}
        title="Parlay card"
        lede="A ticket can pair legs from different games, or mix a side, a scorer, and a prop from one game. A chance far from the price stays off."
        action={<LeagueToggle value={league} basePath="/parlays" date={selected} today={today} />}
      />

      {days.data ? (
        <DayStrip today={today} dates={days.data.dates} selected={selected} basePath="/parlays" league={league} />
      ) : null}

      {card.error ? (
        <div className="plate border-danger/40 bg-danger/10 p-4 text-sm text-paper">The card didn’t load. {card.error}</div>
      ) : null}

      {card.data && gamesOnSlate === 0 ? (
        <EmptyDay
          selected={selected}
          today={today}
          next={next}
          href={next ? withQuery("/parlays", { league, date: next === today ? undefined : next }) : null}
        />
      ) : null}

      <PublicRecord league={league} />

      {card.data?.locked && tickets.length === 0 ? (
        <LockedCall
          title="The tickets are locked"
          detail="They open when the games kick off. Subscribers see them now — $19.99 a month."
        />
      ) : card.data && gamesOnSlate > 0 && tickets.length > 0 ? (
        <>
          {card.data.locked ? (
            <LockedCall
              title="The rest of the tickets are locked"
              detail="Finished tickets stay on the card. Subscribers see the ones that have not kicked off — $19.99 a month."
            />
          ) : null}
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Tickets" value={String(tickets.length).padStart(2, "0")} hint="Built for this slate" />
            <Stat label="In play" value={String(card.data.eligible_legs).padStart(2, "0")} hint="Legs close to the number" />
            <Stat label="Lead" value={lead ? pct(lead.joint_probability, lead.joint_probability < 0.1 ? 1 : 0) : "—"} hint={lead?.title ?? ""} />
          </div>
          <ParlayBoard tickets={tickets} />
          <p className="max-w-3xl text-xs leading-relaxed text-mute">
            Built {kickoffParts(card.data.built_at).time}. {card.data.note}
          </p>
        </>
      ) : null}

      {card.data && !card.data.locked && gamesOnSlate > 0 && tickets.length === 0 && !card.error ? (
        <div className="plate px-5 py-6">
          <p className="font-display text-3xl uppercase leading-none">Nothing cleared</p>
          <p className="mt-3 max-w-xl text-sm text-mute">
            A same-game ticket needs a priced side plus a scorer or a prop in that game. This slate does not have two of those legs.
          </p>
        </div>
      ) : null}

      <p className="max-w-3xl text-xs leading-relaxed text-mute">
        {card.data?.disclaimer || "Research calls from the same models as the rest of the desk. Not a guarantee and not a sportsbook."}
      </p>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="plate px-4 py-4">
      <div className="font-mono text-[10px] uppercase tracking-[0.22em] text-mute">{label}</div>
      <div className="mt-2 truncate font-display text-4xl uppercase leading-none tracking-wide text-paper">{value}</div>
      {hint ? <div className="mt-2 truncate font-mono text-[10px] uppercase tracking-[0.16em] text-mute">{hint}</div> : null}
    </div>
  );
}

async function load<T>(path: string, timeoutMs: number): Promise<{ data: T | null; error: string | null }> {
  try {
    return { data: await apiGet<T>(path, timeoutMs), error: null };
  } catch (e) {
    return { data: null, error: e instanceof Error ? e.message : "unavailable" };
  }
}
