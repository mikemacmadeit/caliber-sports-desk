/** Use the HTTP authority: Next normalizes loopback hosts in nextUrl. */
export function allowedOrigin(request: { headers: Headers; nextUrl: { protocol: string; origin: string } }): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  const host = request.headers.get("host");
  try {
    const expected = host ? new URL(`${request.nextUrl.protocol}//${host}`).origin : request.nextUrl.origin;
    return origin === expected;
  } catch { return false; }
}
