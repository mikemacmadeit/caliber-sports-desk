import Link from "next/link";
import { withQuery } from "@/lib/days";

export function LeagueToggle({
  value,
  basePath,
  date,
  today,
  extra = {},
}: {
  value: string;
  basePath: string;
  date?: string;
  today?: string;
  extra?: Record<string, string | undefined>;
}) {
  const opts = [
    { id: "all", label: "All" },
    { id: "nfl", label: "NFL" },
    { id: "fbs", label: "College" },
  ];
  return (
    <nav aria-label="League" className="flex w-full max-w-full rounded-lg border border-white/10 bg-ink-950 p-1 sm:inline-flex sm:w-auto">
      {opts.map((o) => {
        const href = withQuery(basePath, {
          league: o.id,
          date: date && date !== today ? date : undefined,
          ...extra,
        });
        const active = value === o.id || (o.id === "all" && !value);
        return (
          <Link
            key={o.id}
            href={href}
            aria-current={active ? "true" : undefined}
            aria-label={o.id === "fbs" ? "College football (FBS)" : o.id === "all" ? "All leagues" : "NFL"}
            className={`inline-flex min-h-11 min-w-0 flex-1 items-center justify-center rounded-md px-2 text-center text-sm font-medium leading-tight sm:flex-none sm:px-4 ${active ? "bg-gold text-ink-950" : "text-mute hover:text-paper"}`}
          >
            {o.label}
          </Link>
        );
      })}
    </nav>
  );
}
