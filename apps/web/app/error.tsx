"use client";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return <section className="plate max-w-xl space-y-4 p-6" role="alert">
    <h1 className="font-display text-3xl uppercase">The desk is temporarily unavailable</h1>
    <p className="text-sm leading-relaxed text-mute">We couldn’t load this page. Try again to reload the latest information.</p>
    <button type="button" onClick={reset} className="btn-primary">Try again</button>
  </section>;
}
