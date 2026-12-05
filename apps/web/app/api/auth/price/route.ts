import { NextResponse } from "next/server";
import { authFetch, detail, objectBody } from "@/lib/serverAuth";

export async function GET() {
  const res = await authFetch("/v1/billing/price");
  const data = await objectBody(res);
  if (!res.ok || !data.price) {
    return NextResponse.json({ detail: detail(data, "Current membership pricing is unavailable.") }, { status: res.ok ? 502 : res.status });
  }
  return NextResponse.json({ price: data.price }, { headers: { "Cache-Control": "no-store" } });
}
