import Link from "next/link";

export function LockedCall({
  title = "This call opens at kickoff",
  detail = "Finished results stay on the page. Subscribers see the call before the game — $19.99 a month.",
}: {
  title?: string;
  detail?: string;
}) {
  return (
    <div className="plate border border-gold/40 px-5 py-7 sm:px-7">
      <p className="kicker">Before kickoff · $19.99 a month</p>
      <p className="mt-3 max-w-2xl font-display text-4xl uppercase leading-none tracking-wide sm:text-5xl">{title}</p>
      <p className="mt-4 max-w-xl text-sm leading-relaxed text-paper/80">{detail}</p>
      <ul className="mt-5 grid gap-2 sm:grid-cols-3">
        <Perk label="The side" hint="Moneyline and spread, before the game" />
        <Perk label="The card" hint="Props, touchdowns, and the day's tickets" />
        <Perk label="The record" hint="Wins and losses stay free, including the misses" />
      </ul>
      <div className="mt-6 flex flex-wrap gap-3">
        <Link
          href="/signup"
          className="inline-flex min-h-11 items-center bg-gold px-4 font-display text-xl uppercase tracking-wide text-ink-950"
        >
          See the call
        </Link>
        <Link href="/login" className="inline-flex min-h-11 items-center px-4 font-display text-xl uppercase tracking-wide text-paper">
          Log in
        </Link>
        <Link href="/track-record" className="inline-flex min-h-11 items-center px-4 font-display text-xl uppercase tracking-wide text-gold">
          Read the record
        </Link>
      </div>
    </div>
  );
}

function Perk({ label, hint }: { label: string; hint: string }) {
  return (
    <li className="border border-white/10 bg-black/20 px-3 py-3">
      <p className="font-display text-2xl uppercase leading-none tracking-wide text-gold">{label}</p>
      <p className="mt-2 text-xs leading-relaxed text-paper/70">{hint}</p>
    </li>
  );
}
