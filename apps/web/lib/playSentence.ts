/** One plain sentence for a play: the pick, the book's chance, and Caliber's chance. */

export function spreadChance(...values: Array<number | null | undefined>): number | null {
  for (const value of values) {
    if (typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1) return value;
  }
  return null;
}

export function bookChance(price: number | null | undefined): number | null {
  if (price == null || !Number.isFinite(price) || Math.abs(price) < 100) return null;
  return price > 0 ? 100 / (price + 100) : Math.abs(price) / (Math.abs(price) + 100);
}

export function chanceSentence(price: number | null | undefined, chance: number | null | undefined): string | null {
  const book = bookChance(price);
  const ours = typeof chance === "number" && Number.isFinite(chance) ? chance : null;
  const parts: string[] = [];
  if (book != null) parts.push(`The book has this around ${Math.round(book * 100)}%.`);
  if (ours != null) parts.push(`Caliber has it at ${Math.round(ours * 100)}%.`);
  return parts.length ? parts.join(" ") : null;
}

export function slipShouldLead(grades: Array<PlayGrade | null | undefined>): boolean {
  return grades.some((grade) => grade === "win" || grade === "loss" || grade === "push");
}

export function playSentence(play: string, price: number | null | undefined, chance: number | null | undefined): string {
  const name = play.trim().replace(/\.+$/, "");
  const chances = chanceSentence(price, chance);
  return chances ? `${name}. ${chances}` : `${name}.`;
}

export type PlayGrade = "win" | "loss" | "push" | "void" | "pending";

export function settleMark(result: string | null | undefined): PlayGrade | null {
  if (result === "win" || result === "correct" || result === "scored") return "win";
  if (result === "loss" || result === "miss" || result === "blank") return "loss";
  if (result === "push") return "push";
  if (result === "void") return "void";
  return null;
}

type GradeCard = {
  spreads?: Array<{ game_id?: string; ats_pick_label?: string | null; ats_pick_result?: string | null }>;
  prices?: Array<{ game_id?: string; selection_id?: string; legacy_selection_ids?: string[]; player_name?: string | null; pick?: string | null; result?: string | null }>;
  touchdowns?: Array<{ game_id?: string; selection_id?: string; legacy_selection_ids?: string[]; player_name?: string | null; result?: string | null }>;
};

export function matchGrade(play: { id?: string; game_id: string; player: string; pick: string }, card: GradeCard): PlayGrade | null {
  const plainPick = play.pick.trim().toLowerCase();
  const playerPrefix = `${play.player.trim().toLowerCase()} `;
  const market = plainPick.startsWith(playerPrefix) ? plainPick.slice(playerPrefix.length) : plainPick;
  if (/^anytime (?:touchdown|td)$/.test(market)) {
    const candidates = card.touchdowns?.filter(row => row.game_id === play.game_id) || [];
    const exact = play.id ? candidates.find(row => row.selection_id === play.id) : undefined;
    if (exact) return settleMark(exact.result) ?? "pending";
    if (play.id && candidates.length) {
      const aliases = candidates.filter(row => row.legacy_selection_ids?.includes(play.id!));
      return aliases.length === 1 ? settleMark(aliases[0].result) ?? "pending" : null;
    }
    const named = candidates.filter(row => row.player_name === play.player);
    // Legacy bookmarks lack player IDs. An ambiguous name must remain ungraded.
    if (named.length === 1) return settleMark(named[0].result) ?? "pending";
    if (named.length > 1) return null;
  }
  const price = card.prices?.filter(row => row.game_id === play.game_id && row.player_name === play.player && row.pick === play.pick
    && (!play.id || row.selection_id === play.id || row.legacy_selection_ids?.includes(play.id))) || [];
  if (price.length === 1) return settleMark(price[0].result) ?? "pending";
  const spread = card.spreads?.filter(row => row.game_id === play.game_id && row.ats_pick_label === play.pick
    && (!play.id || play.id === slipId(`${row.game_id}|spread|${row.ats_pick_label}`))) || [];
  if (spread.length === 1) return settleMark(spread[0].ats_pick_result) ?? "pending";
  return null;
}

/** Hypothetical profit requires an actual, valid saved American price. */
export function profitDollars(stake: number, price: number | null | undefined, grade: PlayGrade): number | null {
  if (grade === "pending" || grade === "void") return null;
  if (!(stake > 0) || !Number.isFinite(stake)) return null;
  if (price == null || !Number.isFinite(price) || !Number.isInteger(price) || Math.abs(price) < 100) return null;
  if (grade === "push") return 0;
  if (grade === "loss") return -roundMoney(stake);
  const multiple = price > 0 ? price / 100 : 100 / Math.abs(price);
  return roundMoney(stake * multiple);
}

export function money(value: number): string {
  const formatted = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `-${formatted}`;
  return formatted;
}

export function slipId(key: string): string {
  let first = 0x811c9dc5;
  let second = 0x811c9dc5;
  for (let i = 0; i < key.length; i += 1) {
    first ^= key.charCodeAt(i);
    first = Math.imul(first, 0x01000193);
    second ^= key.charCodeAt(key.length - 1 - i);
    second = Math.imul(second, 0x01000193);
  }
  const hex = (value: number) => (value >>> 0).toString(16).padStart(8, "0");
  return (hex(first) + hex(second) + hex(first ^ second)).slice(0, 24);
}

function roundMoney(value: number): number {
  return Math.round(value * 100) / 100;
}
