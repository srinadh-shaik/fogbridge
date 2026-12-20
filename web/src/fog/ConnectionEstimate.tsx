import { useState } from "react";

type Props = {
  station: string;
  delay: number;
  low: number | null;
  high: number | null;
  samples: number;
  fallback: boolean;
  quality?: string;
    initialGap?: number;
  initialWalk?: number;
};

export default function ConnectionEstimate({
  station,
  delay,
  low,
  high,
  samples,
  fallback,
  quality,
  initialGap = 40,
  initialWalk = 15,
}: Props) {
  const [gap, setGap] = useState(initialGap);
  const [walk, setWalk] = useState(initialWalk);
  const [onward, setOnward] = useState(0);
  const valid = [gap, walk, onward].every(Number.isFinite) && gap > 0 && walk >= 0 && onward >= 0;
  const margin = gap + onward - delay - walk;
  const usable = !fallback && samples > 0 && Number.isFinite(delay);
  const range = low !== null && high !== null && Number.isFinite(low) && Number.isFinite(high) && low <= high;
  const worst = range ? gap + onward - high! - walk : null;
  const best = range ? gap + onward - low! - walk : null;
  return <section className="box connection-estimate">
    <h3>Can I catch my next train?</h3>
    <p>Change trains at {station}. Enter the timings from your ticket or official timetable.</p>
    <fieldset>
      <label>Scheduled gap (minutes)<input type="number" min="1" max="10080" value={Number.isFinite(gap) ? gap : ""} onChange={e => setGap(e.target.valueAsNumber)} /></label>
      <label>Time to change trains (minutes)<input type="number" min="0" max="1440" value={Number.isFinite(walk) ? walk : ""} onChange={e => setWalk(e.target.valueAsNumber)} /></label>
      <label>Assumed onward delay (minutes)<input type="number" min="0" max="2880" value={Number.isFinite(onward) ? onward : ""} onChange={e => setOnward(e.target.valueAsNumber)} /></label>
    </fieldset>
    <small>Example timings are prefilled. Replace them with your own; the gap includes any overnight change of date.</small>
    <div className="connection-output" aria-live="polite">
      {!valid || gap > 10080 || walk > 1440 || onward > 2880 ? <p>Enter valid timings to continue.</p> : !usable ? <p>Not enough historical evidence to estimate this connection reliably.</p> : <>
        <h3>{margin > 0 ? `${Math.round(margin * 100) / 100} min to spare` : margin === 0 ? "No time to spare" : `${Math.round(-margin * 100) / 100} min short`}</h3>
        <p>{margin <= 0 ? "You may miss your connection." : worst !== null && worst <= 0 ? "The historical range includes a missed connection." : "The central estimate leaves time to change trains."}</p>
        {worst !== null && best !== null && <p>Historical margin range: {worst.toFixed(1)} to {best.toFixed(1)} min (not a calibrated prediction interval).</p>}
        <small>{samples} similar trips · {quality ? `${quality.toLowerCase()} evidence` : "Evidence rating unavailable"}</small>
      </>}
    </div>
    <p>Experimental estimate only. Onward timing is your assumption; cancellations, platform changes and live running status are not checked. Verify your connection and alternative trains with official railway information.</p>
  </section>;
}
