import { american } from "@/lib/format";

export function percent(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${Math.round(value * 100)}%`;
}

/** The book's chance and Caliber's chance, side by side. Two equal boxes on a phone. */
export function PlayFigures({ price, chance }: { price?: number | null; chance?: number | null }) {
  return (
    <div className="grid w-full grid-cols-2 gap-2 sm:flex sm:w-auto">
      <Chance label="Saved odds" value={american(price)} />
      <Chance label="Estimated chance" value={percent(chance)} highlight />
    </div>
  );
}

function Chance({ label, value, highlight = false }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className={`px-3 py-2 rounded-lg sm:min-w-[8rem] ${highlight ? "bg-gold/15" : "bg-black/30"}`}>
      <p className="font-mono text-xs uppercase tracking-wide text-mute">{label}</p>
      <p className={`mt-1 font-display text-3xl leading-none ${highlight ? "text-gold" : "text-paper"}`}>{value}</p>
    </div>
  );
}
