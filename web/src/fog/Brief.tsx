import { Check, Copy, ShieldCheck, TriangleAlert, Ban } from "lucide-react";
import { useState } from "react";
import type { BackendAssessment } from "../types/backend";
import { time, clean } from "./model";

const verdicts: Record<string, string> = {
  OPERATIONALLY_BLOCKED: "This connection is blocked",
  VERIFICATION_REQUIRED: "Verification required",
  INSUFFICIENT_DATA: "We need more information",
  ZERO_MARGIN: "No time to spare",
  PROJECTED_INFEASIBLE: "You may miss this train",
  TIGHT: "It’s a tight change",
  COMFORTABLE: "You have time to change",
  WATCH: "Keep an eye on the time",
};
const actions: Record<string, string> = {
  REPLAN_FROM_ORIGIN: "Start again from Ashapur. Your first train is affected.",
  NO_ELIGIBLE_ALTERNATIVES:
    "No suitable later train was found. Ask railway staff about other routes.",
  OPTIONS_FOUND:
    "Review the later trains below. Check seats before changing your plans.",
  VERIFY_OPTIONS:
    "Confirm the listed trains with the railway before relying on them.",
  NOT_NEEDED: "Check the departure board for platform changes.",
};
export default function Brief({
  data,
  title,
}: {
  data: BackendAssessment;
  title: string;
}) {
  const [copied, setCopied] = useState("");
  const c = data.connection,
    r = data.recovery;
  const blocked = c.feasibility === "OPERATIONALLY_BLOCKED";
  const limited =
    blocked ||
    c.verification_required ||
    ["VERIFICATION_REQUIRED", "INSUFFICIENT_DATA"].includes(c.feasibility);
  const m = c.remaining_margin_minutes;
  const tone =
    blocked ||
    c.risk_level === "critical" ||
    c.feasibility === "PROJECTED_INFEASIBLE"
      ? "stop"
      : limited || c.risk_level !== "low" || m == null || m <= 0
        ? "caution"
        : "clear";
  const Icon = blocked ? Ban : tone === "clear" ? ShieldCheck : TriangleAlert;
  const verdict = verdicts[c.feasibility] ?? clean(c.feasibility);
  const riskLabel = blocked ? "Operational risk" : "Timing risk";
  const severity = riskLabel + ": " + clean(c.risk_level);
  const metric = limited
    ? "Timing alone can’t confirm this change."
    : m == null
      ? "Time unavailable"
      : m === 0
        ? "No spare time"
        : Math.abs(m) + " min " + (m < 0 ? "short" : "to spare");
  const action = actions[r.status] ?? clean(r.status);
  const summary = [
    "FogBridge · Fictional simulation · " + title,
    "Ashapur → Birpur Jn → Chandipur",
    time(data.observed_at) + " IST",
    verdict,
    severity,
    metric,
    c.explanation,
    action,
    "No live tracking or seat confirmation.",
  ].join("\n");
  async function copy() {
    try {
      await navigator.clipboard.writeText(summary);
      setCopied("Copied");
    } catch {
      setCopied("Select text below");
    }
  }
  return (
    <section className={"box status brief " + tone} aria-live="polite">
      <div className="briefTop">
        <strong>
          <Icon size={20} />
          Connection decision
        </strong>
        <button onClick={copy}>
          {copied === "Copied" ? <Check size={15} /> : <Copy size={15} />}
          {copied || "Copy summary"}
        </button>
      </div>
      {copied === "Select text below" && (
        <textarea
          aria-label="Simulation summary"
          readOnly
          value={summary}
          onFocus={(e) => e.target.select()}
        />
      )}
      <h2>{verdict}</h2>
      <p>
        <strong>{severity}</strong>
      </p>
      <b className="briefMetric">{metric}</b>
      <p>{c.explanation}</p>
      <div className="briefNext">
        <b>What to do next</b>
        <p>{action}</p>
        <div className="briefLinks">
          {r.recommended.length + r.requires_verification.length > 0 && (
            <a href="#later">See later trains ↓</a>
          )}
          <a href="#updates">Service updates ↓</a>
        </div>
      </div>
    </section>
  );
}
