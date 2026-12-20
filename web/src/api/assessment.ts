import type {
  Assessment,
  Journey,
  RiskLevel,
  Simulation,
} from "../types/assessment"

export function formatTime(minutes: number): string {
  const dayOffset = Math.floor(minutes / 1440)

  const normalized = ((minutes % 1440) + 1440) % 1440

  const hours = Math.floor(normalized / 60)
  const mins = normalized % 60

  const time =
    String(hours).padStart(2, "0") +
    ":" +
    String(mins).padStart(2, "0")

  return dayOffset > 0 ? `${time} +${dayOffset}` : time
}

export function calculateAssessment(
  journey: Journey,
  simulation: Simulation,
): Assessment {
  const estimatedArrival =
    journey.incoming.arrival + simulation.incomingDelay

  const estimatedDeparture =
    journey.onward.departure + simulation.onwardDelay

  const readyTime =
    estimatedArrival + simulation.transferMinutes

  const remainingMargin =
    estimatedDeparture - readyTime

  let riskLevel: RiskLevel

  if (remainingMargin <= 0) {
    riskLevel = "CRITICAL"
  } else if (remainingMargin <= 15) {
    riskLevel = "HIGH"
  } else if (remainingMargin <= 30) {
    riskLevel = "MEDIUM"
  } else {
    riskLevel = "LOW"
  }

  return {
    estimatedArrival,
    estimatedDeparture,
    readyTime,
    remainingMargin,
    riskLevel,
  }
}