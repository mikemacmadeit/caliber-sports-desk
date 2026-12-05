export function PageHeader({
  kicker,
  title,
  lede,
  action,
  accent = "lime",
}: {
  kicker?: string;
  title: string;
  lede?: string;
  action?: React.ReactNode;
  accent?: "lime" | "signal" | "flare";
}) {
  const kickerTone = accent === "flare" ? "kicker-flare" : accent === "signal" ? "kicker-signal" : "";
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-white/[0.08] pb-5">
      <div className="min-w-0 max-w-3xl">
        {kicker ? <p className={`kicker ${kickerTone}`}>{kicker}</p> : null}
        <h1 className={`display text-4xl leading-none text-paper sm:text-5xl ${kicker ? "mt-2" : ""}`}>{title}</h1>
        {lede ? <p className="mt-3 max-w-2xl text-sm leading-relaxed text-paper/75 sm:text-base">{lede}</p> : null}
      </div>
      {action ? <div className="flex min-w-0 flex-wrap items-center gap-3">{action}</div> : null}
    </header>
  );
}
