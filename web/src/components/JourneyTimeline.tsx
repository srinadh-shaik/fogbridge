import { Footprints, MapPin } from "lucide-react"

import type {
  Assessment,
  Journey,
} from "../types/assessment"

import { formatTime } from "../api/assessment"

interface Props {
  journey: Journey
  assessment: Assessment
}

export default function JourneyTimeline({
  journey,
  assessment,
}: Props) {
  const stops = [
    {
      station: journey.incoming.origin,
      time: journey.incoming.departure,
      description: journey.incoming.trainName,
    },
    {
      station: journey.incoming.destination,
      time: assessment.estimatedArrival,
      description: "Estimated arrival",
    },
    {
      station: journey.onward.origin,
      time: assessment.estimatedDeparture,
      description: journey.onward.trainName,
    },
    {
      station: journey.onward.destination,
      time:
        journey.onward.arrival +
        assessment.estimatedDeparture -
        journey.onward.departure,
      description: "Estimated destination arrival",
    },
  ]

  return (
    <section className="card">
      <div className="flex items-center justify-between">
        <h2 className="section-title">
          Journey timeline
        </h2>

        <span className="text-xs text-slate-500">
          IST · Simulation
        </span>
      </div>

      <div className="mt-6">
        {stops.map((stop, index) => (
          <div key={index}>

            {index === 2 && (
              <div className="mb-6 ml-12 flex items-center gap-2 rounded-xl bg-teal-50 p-3 text-sm text-teal-800">
                <Footprints size={18} />
                Ready at {formatTime(assessment.readyTime)}
              </div>
            )}

            <div className="flex items-start gap-4 pb-7">

              <div className="w-20 shrink-0 font-semibold text-slate-800">
                {formatTime(stop.time)}
              </div>

              <MapPin
                size={20}
                className="shrink-0 text-teal-700"
              />

              <div>
                <h3 className="font-semibold text-slate-800">
                  {stop.station}
                </h3>

                <p className="mt-1 text-sm text-slate-500">
                  {stop.description}
                </p>
              </div>

            </div>
          </div>
        ))}
      </div>
    </section>
  )
}