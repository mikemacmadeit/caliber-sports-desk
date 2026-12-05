import Link from "next/link";
import { TeamMark } from "@/components/TeamMark";
import type { Club } from "@/lib/teams";

/** Away, "at", home. On a phone each club stacks its logo over its name so both stay large. */
export function MatchupLockup({
  away,
  home,
  time,
  href,
  size = "md",
}: {
  away: Club;
  home: Club;
  time?: string;
  href?: string;
  size?: "sm" | "md";
}) {
  const body = (
    <>
      <ClubFace club={away} size={size} />
      <div className="shrink-0 px-1 text-center sm:px-2">
        <p className="font-mono text-[10px] uppercase tracking-[0.22em] text-gold">at</p>
        {time ? <p className="mt-1 max-w-[5.5rem] font-mono text-[11px] uppercase leading-snug tracking-[0.1em] text-paper/80 sm:max-w-[7.5rem] sm:tracking-[0.12em]">{time}</p> : null}
      </div>
      <ClubFace club={home} align="end" size={size} />
    </>
  );
  const className = "grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-1 px-3 py-4 sm:flex sm:justify-between sm:gap-2 sm:px-4";
  const style = { background: `linear-gradient(90deg, ${tint(away.primary)} 0%, transparent 42%, transparent 58%, ${tint(home.primary)} 100%)` };
  if (href) return <Link href={href} className={`${className} hover:bg-white/[0.03]`} style={style}>{body}</Link>;
  return <div className={className} style={style}>{body}</div>;
}

function ClubFace({ club, align = "start", size = "md" }: { club: Club; align?: "start" | "end"; size?: "sm" | "md" }) {
  const name = (
    <span className={`min-w-0 text-center sm:text-left ${align === "end" ? "sm:text-right" : ""}`}>
      <span className={`block font-display uppercase leading-none tracking-wide ${size === "sm" ? "text-2xl" : "text-3xl"}`}>{club.abbr}</span>
      <span className="mt-1 block truncate text-[10px] uppercase tracking-[0.16em] text-paper/70">{club.nick}</span>
    </span>
  );
  const mark = <TeamMark team={club} size={size === "sm" ? "sm" : "fluid"} tone="plain" />;
  return (
    <span className={`flex min-w-0 flex-col items-center gap-1.5 sm:flex-1 sm:flex-row sm:gap-3 ${align === "end" ? "sm:justify-end" : ""}`}>
      {align === "end" ? <><span className="sm:order-1">{mark}</span>{name}</> : <>{mark}{name}</>}
    </span>
  );
}

function tint(color: string) {
  return /^#[0-9a-f]{6}$/i.test(color.trim()) ? `${color.trim()}40` : "transparent";
}
