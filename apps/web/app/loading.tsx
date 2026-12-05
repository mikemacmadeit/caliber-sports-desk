export default function Loading() {
  return (
    <div className="space-y-6" aria-busy="true" role="status">
      <p className="text-sm text-mute">Loading the desk…</p>
      <div aria-hidden="true" className="space-y-5 motion-safe:animate-pulse">
        <div className="h-9 w-52 rounded bg-white/10" />
        <div className="flex gap-2">{[0, 1, 2, 3].map(key => <div key={key} className="h-14 w-16 rounded bg-white/5" />)}</div>
        <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map(key => <div key={key} className="plate space-y-4 p-5">
          <div className="h-4 w-32 rounded bg-white/10" />
          <div className="h-8 w-3/4 rounded bg-white/10" />
          <div className="h-5 w-1/2 rounded bg-white/5" />
          <div className="h-12 rounded bg-white/5" />
        </div>)}</div>
      </div>
    </div>
  );
}
