import {
  CircleCheck,
  TriangleAlert,
  CircleX,
  TrainFront,
} from "lucide-react"

import type { Assessment } from "../types/assessment"

interface Props {
  assessment: Assessment
  station: string
  transferMinutes: number
}

const riskStyles = {
  LOW: {
    label: "Comfortable connection",
    background: "bg-emerald-50",
    color: "text-emerald-800",
    icon: CircleCheck,
  },

  MEDIUM: {
    label: "Limited transfer time",
    background: "bg-yellow-50",
    color: "text-yellow-800",
    icon: TriangleAlert,
  },

  HIGH: {
    label: "Tight connection",
    background: "bg-orange-50",
    color: "text-orange-800",
    icon: TriangleAlert,
  },

  CRITICAL: {
    label: "Connection at risk",
    background: "bg-red-50",
    color: "text-red-800",
    icon: CircleX,
  },
}

export default function RiskCard({
  assessment,
  station,
  transferMinutes,
}: Props) {
  const style = riskStyles[assessment.riskLevel]
  const Icon = style.icon
  const margin = assessment.remainingMargin

  return (
    <section
      aria-live="polite"
      className={`relative overflow-hidden rounded-2xl border border-black/5 p-7 ${style.background}`}
    >
      <TrainFront
        size={180}
        className="pointer-events-none absolute -bottom-6 -right-4 opacity-[0.07]"
      />

      <div className="relative">
        <div
          className={`flex items-center gap-2 text-sm font-semibold ${style.color}`}
        >
          <Icon size={20} />
          {style.label}
        </div>

        <h2 className="mt-5 text-4xl font-bold tracking-tight text-slate-900">
          {margin > 0
            ? `${margin} min to spare`
            : margin === 0
              ? "No time to spare"
              : `${Math.abs(margin)} min short`}
        </h2>

        <p className="mt-3 text-sm text-slate-600">
          After a {transferMinutes}-minute transfer at {station}
        </p>

        <div className="mt-6">
          <span
            className={`rounded-full bg-white/80 px-4 py-2 text-xs font-bold ${style.color}`}
          >
            {assessment.riskLevel} RISK
          </span>
        </div>
      </div>
    </section>
  )
}