"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { LockedCall } from "@/components/LockedCall";
import { ParlayBoard } from "@/components/ParlayBoard";
import type { ParlayCard } from "@/lib/api";
import { browserGet } from "@/lib/browserApi";
import { withoutSameGameSpreads } from "@/lib/sameGame";

function openCard(card: ParlayCard): ParlayCard {
  return { ...card, tickets: withoutSameGameSpreads(card.tickets) };
}

export function TodayTickets({
  league,
  date,
  initialCard = null,
}: {
  league: string;
  date: string;
  initialCard?: ParlayCard | null;
}) {
  const [card, setCard] = useState<ParlayCard | null>(initialCard ? openCard(initialCard) : null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (initialCard && retry === 0) {
      setCard(openCard(initialCard));
      setError(null);
      return;
    }
    const ctrl = new AbortController();
    setCard(null);
    setError(null);
    browserGet<ParlayCard>(`/v1/parlays/card?league=${encodeURIComponent(league)}&date=${encodeURIComponent(date)}`, ctrl.signal)
      .then((data) => { if (!ctrl.signal.aborted) setCard(openCard(data)); })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        setError(err instanceof Error ? err.message : "unavailable");
      });
    return () => {
      ctrl.abort();
    };
  }, [league, date, initialCard, retry]);

  if (error) {
    return (
      <p role="status" className="text-sm text-mute">
        The saved tickets could not load. <button className="underline" onClick={() => setRetry(n => n + 1)}>Retry</button>
      </p>
    );
  }
  if (!card) {
    return <p className="text-sm text-mute">Loading the saved tickets for this day.</p>;
  }
  if (card.locked && card.tickets.length === 0) {
    return (
      <LockedCall
        title="The tickets are locked"
        detail="Finished tickets stay on the card. These have not kicked off yet. Subscribers see them now."
      />
    );
  }
  if (card.tickets.length === 0) {
    return (
      <div className="plate p-5 text-sm"><p>No research parlay is available for this date.</p><p className="mt-2 text-mute">The available selections did not meet the ticket requirements.</p><Link href="/ats" className="inline-flex min-h-11 items-center text-gold">Browse single-game picks →</Link></div>
    );
  }
  return (
    <div className="space-y-4">
      {card.locked ? (
        <LockedCall
          title="The rest of the tickets are locked"
          detail="Finished tickets stay up. Subscribers see the ones that have not kicked off."
        />
      ) : null}
      <ParlayBoard tickets={card.tickets} date={date} />
    </div>
  );
}
