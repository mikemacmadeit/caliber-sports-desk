export function stakeUnits(price: number | null | undefined, won: boolean): number {
  if (!won) return -1;
  if (price == null || !Number.isFinite(price) || Math.abs(price) < 100) return 1;
  return price > 0 ? price / 100 : 100 / Math.abs(price);
}

export function formatUnits(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}`;
}

export function formatHit(wins: number, losses: number): string {
  const graded = wins + losses;
  return graded ? `${((wins / graded) * 100).toFixed(1)}%` : "—";
}

export function gradedStake(items: Array<{ result?: string | null; price?: number | null; units?: number | null }>): { wins: number; losses: number; units: number } {
  let wins = 0;
  let losses = 0;
  let units = 0;
  for (const item of items) {
    const won = item.result === "win" || item.result === "correct" || item.result === "scored";
    const lost = item.result === "loss" || item.result === "miss" || item.result === "blank";
    if (!won && !lost) continue;
    if (won) wins += 1;
    else losses += 1;
    const price = item.price;
    const hasPrice = price != null && Number.isFinite(price) && Math.abs(price) >= 100;
    if (item.units != null && Number.isFinite(item.units)) units += item.units;
    else if (won && !hasPrice) units += 0;
    else units += stakeUnits(price, won);
  }
  return { wins, losses, units: Math.round(units * 10000) / 10000 };
}
