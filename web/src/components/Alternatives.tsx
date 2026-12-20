import { ArrowRight, Clock3 } from "lucide-react"

import type { Train } from "../types/assessment"
import { formatTime } from "../api/assessment"

interface Props {
  alternatives: Train[]
  readyTime: number
}

export default function Alternatives({
  alternatives,
  readyTime,
}: Props) {
  const eligible = alternatives
    .filter((train) => train.departure > readyTime)
    .sort((a, b) => a.arrival - b.arrival)

  return (
    <section className="card">
      <h2 className="section-title flex items-center gap-2">
        <Clock3 size={19} className="text-teal-700" />
        Alternative trains
      </h2>

      <p className="mt-2 text-sm text-slate-500">
        Sorted by earliest destination arrival
      </p>

      <div className="mt-5 divide-y divide-slate-100">

        {eligible.length === 0 && (
          <p className="py-4 text-sm text-orange-700">
            No suitable alternative is available in this simulation.
          </p>
        )}

        {eligible.map((train) => (
          <div key={train.trainNumber} className="py-4">

            <div className="flex items-center justify-between gap-3">

              <div className="flex items-center gap-2 font-semibold">
                {formatTime(train.departure)}

                <ArrowRight
                  size={16}
                  className="text-slate-400"
                />

                {formatTime(train.arrival)}
              </div>

              <span className="rounded-lg bg-teal-50 px-2 py-1 text-xs font-medium text-teal-800">
                +{train.departure - readyTime} min
              </span>

            </div>

            <p className="mt-2 text-sm text-slate-500">
              {train.trainNumber} · {train.trainName}
            </p>

          </div>
        ))}
      </div>

      <p className="mt-4 text-xs leading-5 text-slate-500">
        Transfer margins are simulated. Seat availability and
        operational status require verification.
      </p>

    </section>
  )
}