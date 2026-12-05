import Link from "next/link";

export default function Page() {
  const support = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "calibersportsbet@gmail.com";
  return <article className="mx-auto max-w-3xl space-y-6">
    <h1 className="font-display text-4xl uppercase">Using Caliber</h1>
    <p className="leading-relaxed text-paper/80">Read the market, estimated chance, saved price and status together. An estimate is research, and a likely outcome does not automatically offer value at its price.</p>
    <section className="space-y-3"><h2 className="font-display text-2xl uppercase">Reading a pick</h2><dl className="space-y-4 text-sm leading-relaxed">
      <div><dt className="font-medium text-paper">Spread</dt><dd className="text-mute">A points handicap. A team at -3.5 must win by at least 4 points to cover; a team at +3.5 can win or lose by up to 3 points.</dd></div>
      <div><dt className="font-medium text-paper">Moneyline</dt><dd className="text-mute">A pick on which team wins, without a points handicap.</dd></div>
      <div><dt className="font-medium text-paper">Player props and Anytime TD</dt><dd className="text-mute">Props concern a player's individual outcome, such as yards above or below a line. Anytime TD estimates whether a player scores at least one touchdown. An alternate is a separate candidate, not an extra confirmed recommendation.</dd></div>
      <div><dt className="font-medium text-paper">Odds</dt><dd className="text-mute">The saved bookmaker price at the displayed capture time. +150 means 1 unit staked would profit 1.5 units on a win; -150 means staking 1.5 units to profit 1 unit. Prices can change.</dd></div>
      <div><dt className="font-medium text-paper">Units</dt><dd className="text-mute">A common stake size used to compare returns. A +1 unit result is a profit equal to that stake. Check each record's stated stake and price rules; scorer hit rates alone are not betting returns.</dd></div>
    </dl></section>
    <details className="plate p-5"><summary className="min-h-11 cursor-pointer content-center font-medium">What do the statuses mean?</summary><dl className="mt-3 space-y-3 text-sm leading-relaxed">
      <div><dt className="font-medium">Win / Loss</dt><dd className="text-mute">The selection succeeded or failed under the displayed market's grading rules.</dd></div>
      <div><dt className="font-medium">Push / Void</dt><dd className="text-mute">A push lands exactly on the line; a void has no graded action. Both return the stake under the record's rules.</dd></div>
      <div><dt className="font-medium">Pending</dt><dd className="text-mute">A final result or the data needed to grade it is still missing. Live scores are provisional.</dd></div>
      <div><dt className="font-medium">Research / No qualifying pick</dt><dd className="text-mute">Research estimates are not validated recommendations. No qualifying pick means the selection did not meet the publishing rules.</dd></div>
      <div><dt className="font-medium">Historical replay</dt><dd className="text-mute">A later analysis of a past game. It is kept separate from verified picks saved before kickoff.</dd></div>
    </dl></details>
    <details className="plate p-5"><summary className="min-h-11 cursor-pointer content-center font-medium">How should I read an estimated chance?</summary><p className="mt-3 text-sm leading-relaxed text-mute">A 60% estimate means similar predictions should succeed about six times in ten over many games if well calibrated. A single outcome remains uncertain. Model estimates and simulations remain research until validated.</p></details>
    <details className="plate p-5"><summary className="min-h-11 cursor-pointer content-center font-medium">How do I manage my account?</summary><p className="mt-3 text-sm leading-relaxed text-mute">Use Forgot password on the login page. Verification links expire after one hour. Manage or cancel a subscription from Account, then Billing. Account deletion removes login and contact details while retaining billing audit references.</p><Link className="mt-3 inline-flex min-h-11 items-center text-sm text-gold" href="/account">Account and billing</Link></details>
    <section className="space-y-3"><h2 className="font-display text-2xl uppercase">Need help?</h2><a className="btn-primary" href={`mailto:${support}`}>Email support</a><p className="break-all text-sm text-mute">{support}</p></section>
    <nav aria-label="Help and legal" className="flex flex-wrap gap-4 text-sm text-gold"><Link className="inline-flex min-h-11 items-center" href="/privacy">Privacy notice (draft)</Link><Link className="inline-flex min-h-11 items-center" href="/terms">Terms of use (draft)</Link></nav>
  </article>;
}
