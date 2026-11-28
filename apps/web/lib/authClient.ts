/** Bound account requests even if a browser never receives the proxy's response.
 * Never auto-retry writes: payment and recovery actions need explicit user intent.
 */
export function accountFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const timeout = AbortSignal.timeout(20000);
  return fetch(path, { ...init, cache: "no-store",
    signal: init.signal ? AbortSignal.any([init.signal, timeout]) : timeout });
}
