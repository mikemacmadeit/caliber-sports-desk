import { evPct, pct } from "@/lib/format";

export function RecChip({ status }: { status: string | null | undefined }) {
  if (status === "demo_play") return <span className="status-chip border border-gold/50 text-gold">Demo</span>;
  if (status === "scorer") return <span className="status-chip bg-flare text-ink-950">Scorer</span>;
  const play = status === "play";
  return <span className={`status-chip ${play ? "bg-gold text-ink-950" : "bg-ink-700 text-paper/80"}`}>{play ? "Play" : "No bet"}</span>;
}

export function TierChip({ tier }: { tier?: string | null }) {
  const labels: Record<string, string> = {
    validated: "Validated",
    experimental: "Experimental",
    historical: "Historical",
    upcoming: "Upcoming",
    research: "Research",
    season: "Season",
  };
  const label = labels[tier || ""] || "Demo";
  return <span className={`status-chip border ${tier === "validated" ? "border-gold/60 text-gold" : "border-white/15 text-mute"}`}>{label}</span>;
}

export function EvChip({ ev }: { ev: number | null | undefined }) {
  if (ev == null) return <span aria-label="Expected value unavailable" className="font-mono text-sm text-mute">—</span>;
  const pos = ev >= 0.04;
  return <span className={`font-mono text-sm font-medium ${pos ? "text-gold" : ev < 0 ? "text-heat" : "text-mute"}`}>{evPct(ev)}</span>;
}

export function Interval({ p, lo, hi }: { p: number; lo: number; hi: number }) {
  const showBand = Math.abs(hi - lo) > 1e-6;
  return (
    <span className="font-mono text-sm">
      <span className="text-paper">{pct(p)}</span>
      {showBand ? <> <span className="text-mute">[{pct(lo)}–{pct(hi)}]</span></> : null}
    </span>
  );
}

export function LeagueBadge({ league }: { league: string }) {
  const nfl = league === "nfl";
  return <span title={league === "fbs" ? "College football (FBS)" : undefined} className={`status-chip border ${nfl ? "border-gold/40 text-gold" : "border-signal text-signal"}`}>{league === "fbs" ? "College" : league.toUpperCase()}</span>;
}

export function Freshness({ minutes }: { minutes: number | null | undefined }) {
  if (minutes == null) return null;
  return <span className="text-xs text-mute">Updated {Math.round(minutes)}m ago</span>;
}
