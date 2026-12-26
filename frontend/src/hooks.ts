import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Set the browser tab title. */
export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} | Starr Claims Copilot`;
  }, [title]);
}

/** Return the value once it has stopped changing, so typing does not send a request per letter. */
export function useSettled<T>(value: T, delayMs = 250): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return settled;
}

/** Load data and refresh it on a timer while the tab is visible. The interval can depend on the data. */
export function useData<T>(path: string, refresh?: number | ((data: T | null) => number)) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [shownPath, setShownPath] = useState("");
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
        setShownPath(path);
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

  return { data, error, reload: load, isChanging: data !== null && shownPath !== path && !error };
}
