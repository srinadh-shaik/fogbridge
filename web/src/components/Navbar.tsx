import { TrainFront, FlaskConical } from "lucide-react"

export default function Navbar() {
  return (
    <header className="bg-navy text-white">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-5">

        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal-500/20 p-2">
            <TrainFront
              size={27}
              className="text-teal-300"
            />
          </div>

          <div>
            <h1 className="text-xl font-bold tracking-tight">
              FogBridge
            </h1>

            <p className="text-xs text-slate-300">
              Railway Intelligence
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 rounded-full border border-teal-700 bg-teal-900 px-3 py-2 text-xs font-medium text-teal-200">
          <FlaskConical size={15} />
          Simulation
        </div>

      </div>
    </header>
  )
}