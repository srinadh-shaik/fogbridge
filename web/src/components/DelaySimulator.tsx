import { RotateCcw, SlidersHorizontal } from "lucide-react"

import type { Simulation } from "../types/assessment"

interface Props {
  simulation: Simulation
  onChange: (value: Simulation) => void
  onReset: () => void
}

export default function DelaySimulator({
  simulation,
  onChange,
  onReset,
}: Props) {
  const controls = [
    {
      label: "Incoming train delay",
      key: "incomingDelay",
      min: 0,
      max: 180,
    },
    {
      label: "Connecting train delay",
      key: "onwardDelay",
      min: 0,
      max: 120,
    },
    {
      label: "Transfer walking time",
      key: "transferMinutes",
      min: 5,
      max: 60,
    },
  ] as const

  return (
    <section className="card">
      <div className="flex items-center justify-between">

        <h2 className="section-title flex items-center gap-2">
          <SlidersHorizontal
            size={19}
            className="text-teal-700"
          />
          Simulation
        </h2>

        <button
          onClick={onReset}
          className="flex items-center gap-1 text-sm text-teal-700 hover:underline"
        >
          <RotateCcw size={15} />
          Reset
        </button>

      </div>

      <div className="mt-7 space-y-7">
        {controls.map((control) => (
          <label key={control.key} className="block">

            <div className="mb-3 flex justify-between gap-3">
              <span className="text-sm text-slate-600">
                {control.label}
              </span>

              <span className="text-sm font-semibold text-teal-700">
                {simulation[control.key]} min
              </span>
            </div>

            <input
              type="range"
              min={control.min}
              max={control.max}
              step={5}
              value={simulation[control.key]}
              onChange={(event) =>
                onChange({
                  ...simulation,
                  [control.key]: Number(event.target.value),
                })
              }
              className="w-full cursor-pointer"
            />

          </label>
        ))}
      </div>
    </section>
  )
}