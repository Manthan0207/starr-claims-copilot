import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Load data and refresh it on a timer while the tab is visible. */
export function useData<T>(path: string, refreshMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const result = await api<T>(path);
      if (request === latest.current) {
        setData(result);
        setError("");
      }
    } catch (caught) {
      if (request === latest.current) setError((caught as ApiError).message);
    }
  }, [path]);

  useEffect(() => {
    void load();
    return () => {
      latest.current++;
    };
  }, [load]);

  useEffect(() => {
    if (!refreshMs) return;
    const timer = setInterval(() => {
      if (!document.hidden) void load();
    }, refreshMs);
    return () => clearInterval(timer);
  }, [load, refreshMs]);

  return { data, error, reload: load };
}
