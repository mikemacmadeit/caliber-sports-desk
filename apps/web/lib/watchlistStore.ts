import type { SavedSelection } from "@/lib/desk";
import { findBookmark, type BookmarkKey } from "@/lib/bookmarkIdentity";

type Mode = "loading" | "guest" | "account" | "error";
export type WatchlistState = { saved: SavedSelection[]; mode: Mode; busy: boolean; error: boolean };
const empty: WatchlistState = { saved: [], mode: "loading", busy: false, error: false };

/** One account snapshot per browser page. Server rendering never loads account data. */
export function createWatchlistStore(request: typeof fetch = (...args) => fetch(...args)) {
  let state = empty;
  let version = 0;
  let read: Promise<void> | null = null;
  let controller: AbortController | null = null;
  const listeners = new Set<() => void>();
  function publish(next: WatchlistState) { state = next; listeners.forEach(listener => listener()); }
  function invalidate() { ++version; controller?.abort(); controller = null; read = null; }
  const refresh = (): Promise<void> => {
    if (state.busy) return Promise.resolve();
    if (read) return read;
    const current = ++version;
    controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]);
    // Preserve the last successful snapshot while refreshing or offline.
    if (state.mode === "loading") publish({ ...state, error: false });
    read = (async () => {
      try {
        const response = await request("/api/backend/v1/watchlist", { cache: "no-store", signal });
        if (current !== version) return;
        if (response.status === 401) { publish({ ...empty, mode: "guest" }); return; }
        if (!response.ok) throw new Error("Watchlist unavailable");
        const value = await response.json();
        if (!Array.isArray(value.saved)) throw new Error("Invalid watchlist response");
        if (current === version) publish({ saved: value.saved, mode: "account", busy: false, error: false });
      } catch {
        if (current === version) publish({ ...state, mode: "error", error: true });
      } finally {
        if (current === version) { read = null; controller = null; }
      }
    })();
    return read;
  };
  async function change(selection: SavedSelection & BookmarkKey, remove: boolean): Promise<void> {
    if (state.busy) return;
    if (state.mode !== "account") throw new Error("Watchlist unavailable");
    const existing = findBookmark(state.saved, selection);
    // Keeping an existing bookmark must not replace its original book or price.
    if (!remove && existing) return;
    const target = remove ? existing || selection : selection;
    invalidate();
    const current = version;
    publish({ ...state, busy: true, error: false });
    try {
      const response = await request("/api/backend/v1/watchlist", { method: "POST", cache: "no-store",
        signal: AbortSignal.timeout(15000), headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: remove ? "remove" : "save", id: target.id, selection: remove ? undefined : target }) });
      if (current !== version) return;
      if (response.status === 401) { invalidate(); publish({ ...empty, mode: "guest" }); throw new Error("Sign in to save"); }
      if (!response.ok) throw new Error("Watchlist unavailable");
      const value = await response.json();
      if (!Array.isArray(value.saved)) throw new Error("Invalid watchlist response");
      if (current === version) publish({ saved: value.saved, mode: "account", busy: false, error: false });
    } catch (error) {
      if (current === version) publish({ ...state, busy: false, error: true });
      throw error;
    }
  }
  return { getSnapshot: () => state, getServerSnapshot: () => empty,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
        if (!listeners.size) {
          // A later account visit must begin empty, never flash the previous account.
          invalidate();
          state = empty;
        }
      };
    },
    refresh, change };
}
export const watchlistStore = createWatchlistStore();
