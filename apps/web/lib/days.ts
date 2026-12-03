export type SlateDays = {
  today: string;
  timezone: string;
  dates: string[];
};

/** Query strings are untrusted, including repeated keys returned as arrays. */
export function validDay(value: unknown): string | undefined {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;
  const date = new Date(`${value}T12:00:00Z`);
  return Number.isFinite(date.getTime()) && date.getUTCFullYear() > 0 && date.getUTCFullYear() < 9999 && date.toISOString().slice(0, 10) === value ? value : undefined;
}

export function validMonth(value: unknown): string | undefined {
  return typeof value === "string" && validDay(`${value}-01`) ? value : undefined;
}

export function validLeague(value: unknown): "all" | "nfl" | "fbs" {
  return value === "nfl" || value === "fbs" ? value : "all";
}

export function slateToday(now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Chicago",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

export function addDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + 1);
  return dt.toISOString().slice(0, 10);
}

export function dayParts(iso: string): { weekday: string; monthDay: string; day: string } {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d, 18));
  const zone = "America/Chicago";
  return {
    weekday: dt.toLocaleDateString("en-US", { weekday: "short", timeZone: zone }).replace(/[\u202f\u00a0]/g, " "),
    monthDay: dt.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: zone }).replace(/[\u202f\u00a0]/g, " "),
    day: dt.toLocaleDateString("en-US", { day: "numeric", timeZone: zone }).replace(/[\u202f\u00a0]/g, " "),
  };
}

function shiftDay(iso: string, delta: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + delta);
  return dt.toISOString().slice(0, 10);
}

const LOOKBACK_DAYS = 21;
const MAX_CHIPS = 45;

/** Today stays in the strip. Earlier days sit to the left so the bar can scroll back. */
export function dayWindow(today: string, dates: string[], selected: string): string[] {
  const upcoming = dates.filter((d) => d >= today).sort();
  const last = upcoming.length ? upcoming[upcoming.length - 1] : today;
  let forwardStart = today;
  if (selected > today) {
    const horizon = shiftDay(selected, -15);
    if (horizon > forwardStart) forwardStart = horizon;
  }
  let end = last > shiftDay(forwardStart, 15) ? shiftDay(forwardStart, 15) : last;
  if (selected > end) end = selected;
  if (end < today) end = today;
  let start = shiftDay(today, -LOOKBACK_DAYS);
  if (selected < start) start = selected;
  const out = fillDays(start, end);
  if (out.includes(selected) || !selected) return out.length ? out : [today];
  return fillDays(shiftDay(selected, -(MAX_CHIPS - 1)), selected);
}

function fillDays(start: string, end: string): string[] {
  const out: string[] = [];
  let cursor = start;
  while (cursor <= end && out.length < MAX_CHIPS) {
    out.push(cursor);
    cursor = addDay(cursor);
  }
  return out;
}

export function withQuery(path: string, query: Record<string, string | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value) params.set(key, value);
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}
