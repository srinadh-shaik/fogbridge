import { useState } from "react"

import Navbar from "../components/Navbar"
import JourneyForm from "../components/JourneyForm"
import RiskCard from "../components/RiskCard"
import JourneyTimeline from "../components/JourneyTimeline"
import DelaySimulator from "../components/DelaySimulator"
import Alternatives from "../components/Alternatives"
import WeatherCard from "../components/WeatherCard"
import EvidenceCard from "../components/EvidenceCard"

import { journeys } from "../data/mockJourney"
import { calculateAssessment } from "../api/assessment"

import type { Simulation } from "../types/assessment"

const initialSimulation: Simulation = {
  incomingDelay: 30,
  onwardDelay: 0,
  transferMinutes: 15,
}

export default function Dashboard() {
  const [selectedId, setSelectedId] = useState("journey-1")

  const [simulation, setSimulation] =
    useState<Simulation>(initialSimulation)

  const journey =
    journeys.find((item) => item.id === selectedId) ??
    journeys[0]!

  const assessment = calculateAssessment(
    journey,
    simulation,
  )

  function changeJourney(id: string) {
    setSelectedId(id)
    setSimulation(initialSimulation)
  }

  return (
    <>
      <Navbar />

      <main className="mx-auto max-w-7xl px-5 py-8">

        <div className="mb-8 flex flex-col justify-between gap-5 md:flex-row md:items-center">

          <div>
            <h1 className="text-3xl font-bold tracking-tight text-slate-900">
              Connection planner
            </h1>

            <p className="mt-2 text-sm text-slate-500">
              Assess your transfer and explore recovery options.
            </p>
          </div>

          <JourneyForm
            journeys={journeys}
            selectedId={selectedId}
            onChange={changeJourney}
          />

        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">

          <div className="space-y-6 lg:col-span-3">

            <RiskCard
              assessment={assessment}
              station={journey.incoming.destination}
              transferMinutes={simulation.transferMinutes}
            />

            <JourneyTimeline
              journey={journey}
              assessment={assessment}
            />

            <EvidenceCard
              assessment={assessment}
              simulation={simulation}
            />

          </div>

          <div className="space-y-6 lg:col-span-2">

            <DelaySimulator
              simulation={simulation}
              onChange={setSimulation}
              onReset={() => setSimulation(initialSimulation)}
            />

            <Alternatives
              alternatives={journey.alternatives}
              readyTime={assessment.readyTime}
            />

            <WeatherCard />

          </div>

        </div>

        <footer className="mt-10 border-t border-slate-200 py-6 text-center text-xs text-slate-500">
          FogBridge · Railway Connection Intelligence ·
          Simulation Environment
        </footer>

      </main>
    </>
  )
}