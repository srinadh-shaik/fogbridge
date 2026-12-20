import { CloudFog } from "lucide-react"

export default function WeatherCard() {
  return (
    <section className="card">
      <div className="flex items-center gap-3">

        <div className="rounded-xl bg-blue-50 p-3">
          <CloudFog
            size={25}
            className="text-blue-600"
          />
        </div>

        <div>
          <h2 className="section-title">
            Weather advisory
          </h2>

          <p className="text-xs text-slate-500">
            Illustrative winter scenario
          </p>
        </div>

      </div>

      <div className="mt-6 grid grid-cols-2 gap-4">

        <div>
          <p className="text-xs text-slate-500">
            Visibility
          </p>

          <p className="mt-1 text-2xl font-bold">
            250 m
          </p>
        </div>

        <div>
          <p className="text-xs text-slate-500">
            Humidity
          </p>

          <p className="mt-1 text-2xl font-bold">
            94%
          </p>
        </div>

      </div>

      <div className="mt-5 rounded-xl bg-amber-50 p-4 text-sm text-amber-800">
        Simulated fog conditions. Live weather integration is pending.
      </div>
    </section>
  )
}