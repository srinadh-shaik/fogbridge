import { useState } from "react"

import {
  Network,
  SlidersHorizontal,
} from "lucide-react"

import Navbar from "./components/Navbar"
import Dashboard from "./pages/DashBoard"
import BackendDashboard from "./pages/BackendDashboard"

type Mode = "backend" | "local"

export default function App() {
  const [mode, setMode] = useState<Mode>("backend")

  return (
    <>
      <Navbar />

      <div className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap gap-2 px-5 py-4">
          <button
            onClick={() => setMode("backend")}
            aria-pressed={mode === "backend"}
            className={`flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-medium transition ${
              mode === "backend"
                ? "bg-teal-700 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Network size={18} />
            Backend scenarios
          </button>

          <button
            onClick={() => setMode("local")}
            aria-pressed={mode === "local"}
            className={`flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-medium transition ${
              mode === "local"
                ? "bg-teal-700 text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <SlidersHorizontal size={18} />
            What-if simulator
          </button>
        </div>
      </div>

      {mode === "backend" ? (
        <BackendDashboard />
      ) : (
        <Dashboard />
      )}
    </>
  )
}