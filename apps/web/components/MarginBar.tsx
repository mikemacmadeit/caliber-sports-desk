export function MarginBar({
  margin,
  handicap,
  awayColor,
  homeColor,
  awayName,
  homeName,
}: {
  margin: number | null | undefined;
  handicap: number | null | undefined;
  awayColor: string;
  homeColor: string;
  awayName: string;
  homeName: string;
}) {
  if (margin == null || !Number.isFinite(margin)) return null;
  const number = handicap == null || !Number.isFinite(handicap) ? null : -handicap;
  const span = Math.max(7, Math.abs(margin), number == null ? 0 : Math.abs(number)) * 1.2;
  const at = (value: number) => {
    const pct = ((value + span) / (span * 2)) * 100;
    return `${Math.min(98, Math.max(2, pct))}%`;
  };
  const describe = (value: number) => value === 0 ? "Even" : `${value > 0 ? homeName : awayName} by ${Math.abs(value).toFixed(1)}`;

  return (
    <figure className="mt-4">
      <div aria-hidden="true" className="relative h-2">
        <div className="absolute inset-0 rounded-full" style={{ background: `linear-gradient(90deg, ${awayColor} 0%, rgba(255,255,255,0.08) 50%, ${homeColor} 100%)` }} />
        <span className="absolute bottom-[-3px] top-[-3px] w-px bg-white/40" style={{ left: "50%" }} />
        {number != null ? <span className="absolute bottom-[-4px] top-[-4px] w-[2px] bg-paper" style={{ left: at(number) }} /> : null}
        <span className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-ink-950 bg-gold" style={{ left: at(margin) }} />
      </div>
      <div aria-hidden="true" className="mt-2 flex items-center justify-between gap-3 text-xs text-paper/80">
        <span className="min-w-0 truncate">{endLabels(awayName, homeName)[0]}</span>
        <span className="shrink-0 text-mute">Even</span>
        <span className="min-w-0 truncate text-right">{endLabels(awayName, homeName)[1]}</span>
      </div>
      <figcaption className="mt-2 flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs leading-relaxed text-mute">
        <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full bg-gold" />Estimate: {describe(margin)}</span>
        {number != null ? <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-3 w-0.5 shrink-0 bg-paper" />Spread line: {describe(number)}</span> : null}
      </figcaption>
    </figure>
  );
}

function endLabels(awayName: string, homeName: string): [string, string] {
  const away = lastWord(awayName);
  const home = lastWord(homeName);
  if (away.toLowerCase() !== home.toLowerCase()) return [away, home];
  return [firstWord(awayName), firstWord(homeName)];
}

function lastWord(name: string) {
  const parts = name.trim().split(/\s+/);
  return parts[parts.length - 1] || name;
}

function firstWord(name: string) {
  const parts = name.trim().split(/\s+/);
  return parts[0] || name;
}
