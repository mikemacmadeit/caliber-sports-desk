"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { browserGet } from "@/lib/browserApi";

/** Independent request state; an old date or slower retry cannot replace a newer response. */
export function useBoardResource<T>(path: string) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ path: string; data: T | null; loading: boolean; error: boolean }>({ path, data: null, loading: true, error: false });
  const sequence = useRef(0);
  const retry = useCallback(() => setRevision(value => value + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    const current = ++sequence.current;
    setState(previous => previous.path === path ? { ...previous, loading: true } : { path, data: null, loading: true, error: false });
    browserGet<T>(path, controller.signal).then(data => {
      if (!controller.signal.aborted && current === sequence.current) setState({ path, data, loading: false, error: false });
    }).catch(() => {
      if (!controller.signal.aborted && current === sequence.current) setState(previous => ({ ...previous, path, loading: false, error: true }));
    });
    return () => { ++sequence.current; controller.abort(); };
  }, [path, revision]);
  useEffect(() => {
    const visible = () => { if (document.visibilityState === "visible") retry(); };
    const timer = setInterval(visible, 60000);
    document.addEventListener("visibilitychange", visible);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", visible); };
  }, [retry]);
  return { ...(state.path === path ? state : { data: null, loading: true, error: false }), retry };
}
