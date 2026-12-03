import { formatHit, formatUnits } from "@/lib/stake";

export function GradedScore({ wins, losses, units }: { wins: number; losses: number; units: number }) {
  const graded = wins + losses;
  const hit = graded ? formatHit(wins, losses) : "—";
  const unitsText = graded ? formatUnits(units) : "—";
  return (
    <div className="grid grid-cols-2 gap-3 sm:max-w-md" aria-label="Graded return">
      <div>
        <p className="text-xs text-mute">Hit rate</p>
        <p className="mt-1 font-display text-3xl">{hit}</p>
        <p className="mt-1 text-xs text-mute">{graded ? `${wins}–${losses} graded` : "Waiting on results"}</p>
      </div>
      <div>
        <p className="text-xs text-mute">Units</p>
        <p className={`mt-1 font-mono text-3xl ${units > 0 ? "text-green-300" : units < 0 ? "text-red-300" : ""}`}>{unitsText}</p>
        <p className="mt-1 text-xs text-mute">{graded ? "At each saved price" : "Waiting on results"}</p>
      </div>
    </div>
  );
}
