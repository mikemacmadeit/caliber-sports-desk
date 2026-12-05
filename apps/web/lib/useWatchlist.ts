"use client";
import { useEffect, useSyncExternalStore } from "react";
import { watchlistStore } from "@/lib/watchlistStore";

export function useWatchlist() {
  const state = useSyncExternalStore(watchlistStore.subscribe, watchlistStore.getSnapshot, watchlistStore.getServerSnapshot);
  useEffect(() => {
    void watchlistStore.refresh();
    const visible = () => { if (document.visibilityState === "visible") void watchlistStore.refresh(); };
    document.addEventListener("visibilitychange", visible);
    return () => document.removeEventListener("visibilitychange", visible);
  }, []);
  return { ...state, refresh: watchlistStore.refresh, change: watchlistStore.change };
}
