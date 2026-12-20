import { Route } from "lucide-react"
import type { Journey } from "../types/assessment"

interface Props {
  journeys: Journey[]
  selectedId: string
  onChange: (id: string) => void
}

export default function JourneyForm({
  journeys,
  selectedId,
  onChange,
}: Props) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">

      <Route size={20} className="text-teal-700" />

      <select
        aria-label="Select journey"
        value={selectedId}
        onChange={(event) => onChange(event.target.value)}
        className="min-w-0 flex-1 cursor-pointer bg-transparent text-sm font-medium text-slate-700"
      >
        {journeys.map((journey) => (
          <option key={journey.id} value={journey.id}>
            {journey.incoming.origin} →{" "}
            {journey.onward.destination}
          </option>
        ))}
      </select>

    </div>
  )
}