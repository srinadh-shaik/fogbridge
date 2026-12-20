export const cases = {
  "winter-disruption": "Winter disruption",
  tight: "Tight transfer",
  "cancelled-onward": "Train cancelled",
  "overnight-recovery": "Overnight delay",
  comfortable: "Easy connection",
  "severe-fog": "Severe fog",
  "zero-margin": "No spare time",
  "missed-connection": "Missed connection",
  "delayed-onward": "Late onward train",
  "partial-cancellation": "Partial cancellation",
  "diverted-alternative": "Diverted alternative",
  "weather-unavailable": "Missing forecast",
  "history-unavailable": "Missing history",
  "stale-live": "Outdated timings",
  "no-alternatives": "No alternatives",
  "cancelled-incoming": "Incoming cancellation",
};
export type Scenario = keyof typeof cases;
export const names = Object.keys(cases) as Scenario[];
export const routes = [
  ["Ashapur", "Birpur Jn", "Chandipur"],
  ["Agra Cantt", "New Delhi", "Chandigarh"],
  ["Vijayawada", "Ongole", "Chennai Central"],
];
export const clean = (s?: string | null) =>
  s
    ? s
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/^./, (v) => v.toUpperCase())
    : "Unknown";
export const mins = (n: number | null) => (n == null ? "Unknown" : n + " min");
export function time(s?: string | null) {
  return s
    ? new Date(s).toLocaleString("en-GB", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Kolkata",
      })
    : "Unavailable";
}
