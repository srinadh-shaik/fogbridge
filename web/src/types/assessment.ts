export type RiskLevel =
  | "LOW"
  | "MEDIUM"
  | "HIGH"
  | "CRITICAL"

export interface Train {
  trainNumber: string
  trainName: string
  origin: string
  destination: string
  departure: number
  arrival: number
}

export interface Journey {
  id: string
  incoming: Train
  onward: Train
  alternatives: Train[]
}

export interface Simulation {
  incomingDelay: number
  onwardDelay: number
  transferMinutes: number
}

export interface Assessment {
  estimatedArrival: number
  estimatedDeparture: number
  readyTime: number
  remainingMargin: number
  riskLevel: RiskLevel
}