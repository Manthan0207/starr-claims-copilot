import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Load data and refresh it on a timer while the tab is visible. The interval can depend on the data. */
export function useData<T>(path: string, refresh?: number | ((data: T | null) => number)) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const sent = useRef(0);
  const shown = useRef(0);
  const waiting = useRef(0);
  const refreshMs = typeof refresh === "function" ? refresh(data) : refresh;

  const load = useCallback(async () => {
    const request = ++sent.current;
    waiting.current++;
    try {
      const result = await api<T>(path);
      // A slow answer still counts, unless a newer one is already on the screen.
      if (request > shown.current) {
        shown.current = request;
        setData(result);
        setError("");
      }
    } catch (caught) {
      if (request > shown.current) setError((caught as ApiError).message);
    } finally {
      waiting.current--;
    }
  }, [path]);

  useEffect(() => {
    void load();
    return () => {
      shown.current = sent.current;
    };
  }, [load]);

  useEffect(() => {
    if (!refreshMs) return;
    const timer = setInterval(() => {
      if (!document.hidden && waiting.current === 0) void load();
    }, refreshMs);
    return () => clearInterval(timer);
  }, [load, refreshMs]);

  return { data, error, reload: load };
}
