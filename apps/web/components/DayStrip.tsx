"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { dayParts, dayWindow, withQuery } from "@/lib/days";

export function DayStrip({
  today,
  dates,
  selected,
  basePath,
  league = "all",
  extra = {},
  explicitDates = false,
}: {
  today: string;
  dates: string[];
  selected: string;
  basePath: string;
  league?: string;
  extra?: Record<string, string | undefined>;
  explicitDates?: boolean;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const days = dayWindow(today, dates, selected);
  const has = new Set(dates);

  useEffect(() => {
    const bar = scroller.current;
    const chip = bar?.querySelector<HTMLElement>(`[data-day="${selected}"]`);
    if (!bar || !chip) return;
    const left = chip.offsetLeft - (bar.clientWidth - chip.clientWidth) / 2;
    bar.scrollLeft = Math.max(0, left);
  }, [selected, days.join("|")]);

  return (
    <nav aria-label={`Choose date. Selected ${dayParts(selected).monthDay}`} className="min-w-0">
      <div ref={scroller} className="relative -m-1 flex gap-2 overflow-x-auto p-1">
        {days.map((iso) => {
          const { weekday, monthDay } = dayParts(iso);
          const active = iso === selected;
          const fullDate = new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric", timeZone: "UTC" });
          const href = withQuery(basePath, {
            league,
            date: iso === today && !explicitDates ? undefined : iso,
            ...extra,
          });
          return (
            <Link
              key={iso}
              href={href}
              data-day={iso}
              aria-current={active ? "date" : undefined}
              aria-label={`${fullDate}${iso === today ? ", today" : ""}${has.has(iso) ? ", games available" : ""}`}
              className={`flex min-h-14 min-w-[4.75rem] shrink-0 flex-col justify-center overflow-hidden rounded-md border px-2.5 py-1.5 ${active ? "border-gold bg-gold text-ink-950" : "border-white/10 bg-ink-950 text-paper hover:border-white/30"}`}
            >
              <span className={`block truncate text-xs ${active ? "text-ink-950/75" : "text-mute"}`}>{iso === today ? "Today" : weekday}</span>
              <span className="mt-0.5 flex items-center justify-between gap-1.5 text-sm font-semibold leading-snug">
                <span className="truncate">{monthDay}</span>
                <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${has.has(iso) ? active ? "bg-ink-950" : "bg-gold" : ""}`} />
              </span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

export function EmptyDay({
  selected,
  today,
  next,
  href,
}: {
  selected: string;
  today: string;
  next: string | null;
  href: string | null;
}) {
  const { weekday, monthDay } = dayParts(selected);
  const when = selected === today ? "today" : `${weekday}, ${monthDay}`;
  return (
    <div className="plate px-5 py-6">
      <p className="font-display text-3xl uppercase leading-none">No games {when}</p>
      {next && href ? (
        <Link href={href} className="mt-3 inline-flex min-h-11 items-center text-sm font-medium text-gold">
          Next games · {dayParts(next).weekday} {dayParts(next).monthDay} →
        </Link>
      ) : (
        <p className="mt-3 text-sm text-mute">No other scheduled games are available yet. Choose another date above.</p>
      )}
    </div>
  );
}
