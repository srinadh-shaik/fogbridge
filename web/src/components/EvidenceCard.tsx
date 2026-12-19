import { Database } from "lucide-react"

import type {
  Assessment,
  Simulation,
} from "../types/assessment"

interface Props {
  assessment: Assessment
  simulation: Simulation
}

export default function EvidenceCard({
  assessment,
  simulation,
}: Props) {
  return (
    <section className="card">
      <h2 className="section-title flex items-center gap-2">
        <Database size={19} className="text-teal-700" />
        Evidence and explanation
      </h2>

      <div className="mt-6 space-y-4 text-sm">

        <div className="flex justify-between">
          <span className="text-slate-500">
            Incoming delay
          </span>

          <strong>{simulation.incomingDelay} min</strong>
        </div>

        <div className="flex justify-between">
          <span className="text-slate-500">
            Connecting delay
          </span>

          <strong>{simulation.onwardDelay} min</strong>
        </div>

        <div className="flex justify-between">
          <span className="text-slate-500">
            Required transfer time
          </span>

          <strong>{simulation.transferMinutes} min</strong>
        </div>

        <div className="flex justify-between border-t border-slate-200 pt-4">
          <span className="font-medium">
            Remaining margin
          </span>

          <strong>{assessment.remainingMargin} min</strong>
        </div>

      </div>

      <div className="mt-5 rounded-xl bg-slate-50 p-4 text-xs leading-5 text-slate-600">
        This assessment uses simulated train timings.
        Historical prediction and live railway evidence
        are currently disconnected.
      </div>
    </section>
  )
}