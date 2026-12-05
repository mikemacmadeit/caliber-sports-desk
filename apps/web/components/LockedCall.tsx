import Link from "next/link";

export function LockedCall({
  title = "Membership opens this pick before kickoff",
  detail = "Sign in with an active membership to view pregame picks. Finished results remain available.",
}: {
  title?: string;
  detail?: string;
}) {
  return (
    <section className="plate space-y-3 border border-gold/30 p-5">
      <p className="kicker">Membership required</p>
      <h2 className="font-display text-2xl uppercase leading-tight tracking-wide">{title}</h2>
      <p className="max-w-2xl text-sm leading-relaxed text-paper/80">{detail}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/account" className="btn-primary">Open account</Link>
        <Link href="/track-record" className="inline-flex min-h-11 items-center px-3 text-sm text-gold">View results</Link>
      </div>
    </section>
  );
}
