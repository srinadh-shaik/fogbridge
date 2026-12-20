import { useState, useEffect } from "react";
import type { Props } from "./JourneyFinder";
export type Mode = "archive" | "current" | "forecast" | "demo";
export type Report = {
  pending?: boolean;
  mode: Mode;
  station: string;
  time: string;
  retrieved?: string;
  available: boolean;
  message?: string;
  visibility: number | null;
  temperature: number | null;
  humidity: number | null;
  category: string;
  fog: string;
};
export type Input = {
  station: string;
  name: string;
  at: string;
  read: Props["read"];
};
export function useWeather(
  { station, at, read, mode }: Omit<Input, "name"> & { mode: Mode },
  enabled = true,
) {
  const [data, setData] = useState<Report | null>();
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let timer: number | undefined;
    async function load(attempt = 0) {
      try {
        const r = (await read({
          weather: mode,
          station,
          at,
          background: "1",
        })) as Report;
        if (!active) return;
        if (r?.station !== station || r.mode !== mode) throw Error();
        if (r.pending && attempt < 16) {
          timer = window.setTimeout(() => void load(attempt + 1), 750);
          return;
        }
        setData(r);
      } catch {
        if (active) setData(null);
      }
      if (active && mode === "current")
        timer = window.setTimeout(() => void load(), 300000);
    }
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [station, at, read, mode, enabled]);
  return data;
}
export const caution = (r: Report) =>
  r.fog === "FOG" ||
  r.fog === "DEPOSITING_RIME_FOG" ||
  (r.visibility !== null && r.visibility < 1000);
