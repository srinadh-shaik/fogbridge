export type HistoryEvidence = {
  history_runs?: number;
  p90_delay?: number | null;
  stress_margin?: number | null;
};
export type WeatherEvidence = {
  available: boolean;
  fog: string;
  visibility: number | null;
  category: string;
};
export function assessConnection(
  left: number | undefined,
  trip: HistoryEvidence,
  weather: WeatherEvidence | null | undefined,
) {
  const hasMargin = left !== undefined && Number.isFinite(left);
  const history =
    (trip.history_runs ?? 0) >= 10 &&
    typeof trip.stress_margin === "number" &&
    Number.isFinite(trip.stress_margin) &&
    typeof trip.p90_delay === "number" &&
    Number.isFinite(trip.p90_delay);
  const historicalMargin = history ? trip.stress_margin! : null;
  const fog =
    !!weather?.available &&
    ["FOG", "DEPOSITING_RIME_FOG"].includes(weather.fog);
  const visibility =
    weather?.available &&
    typeof weather.visibility === "number" &&
    Number.isFinite(weather.visibility) &&
    weather.visibility >= 0
      ? weather.visibility
      : null;
  const warning = fog || (visibility !== null && visibility < 1000);
  const unknown =
    !weather?.available || weather.fog === "UNKNOWN" || visibility === null;
  const tightHistory = historicalMargin !== null && historicalMargin <= 15;
  const tight = hasMargin && left! <= 15;
  const missed = hasMargin && left! <= 0;
  const status = !hasMargin
    ? "Estimate needed"
    : missed
      ? left === 0
        ? "No time to spare"
        : "Connection may be missed"
      : tight
        ? "Tight connection"
        : warning
          ? "Weather caution"
          : tightHistory
            ? "Historical delay caution"
            : "Time available";
  const tone = !hasMargin
    ? "neutral"
    : missed
      ? "red"
      : tight || warning || tightHistory
        ? "amber"
        : unknown || !history
          ? "neutral"
          : "green";
  return {
    status,
    tone,
    history,
    historicalMargin,
    visibility,
    fog,
    warning,
    unknown,
    tightHistory,
    tight,
    missed,
    recovery: hasMargin && (tight || warning || tightHistory),
  };
}
