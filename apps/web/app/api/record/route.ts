import { validLeague, slateToday } from "@/lib/days";
import { fullYear } from "@/lib/fullYear";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const league = validLeague(url.searchParams.get("league"));
  const year = url.searchParams.get("year") || slateToday().slice(0, 4);
  if (!/^\d{4}$/.test(year)) return Response.json({ error: "That year is not on the record." }, { status: 400 });
  const record = await fullYear(league, year);
  if (!record) return Response.json({ error: "The year total is temporarily unavailable." }, { status: 503 });
  return Response.json(record, { headers: { "Cache-Control": "private, no-store", "Vary": "Cookie" } });
}
