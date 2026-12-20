export interface Segment {
  train: string
  boarding_date: string
  origin_date: string
  boarding_station: string
  observed_at: string | null
  arrival_scheduled_at?: string | null
  arrival_estimated_at?: string | null
  departure_scheduled_at?: string | null
  departure_estimated_at?: string | null
  arrival_source?: string
  departure_source?: string
  issue: string | null
}

export interface RecoveryTrain {
  train: string
  boarding_date: string
  origin_date: string
  observed_at: string | null
  departure_scheduled_at: string
  departure_estimated_at: string
  departure_source: string
  arrival_scheduled_at: string
  arrival_estimated_at: string
  arrival_source: string
  remaining_margin_minutes: number
  additional_destination_minutes: number
  verification_status: "ELIGIBLE" | "VERIFICATION_REQUIRED"
  verification_reasons: string[]
  seat_availability: "UNKNOWN"
  explanation: string
}

export interface Disruption {
  action: string
  kinds: string[]
}

export interface BackendAssessment {
  api_version: string
  request_id: string
  mode: string
  scenario: string
  observed_at: string

  journey: {
    transfer_station: string
    destination_station: string
    incoming: Segment | null
    onward: Segment | null
  }

  connection: {
    transfer_minutes: number
    scheduled_gap_minutes: number | null
    scheduled_margin_minutes: number | null
    remaining_margin_minutes: number | null
    ready_estimated_at: string | null
    timing_outcome: string | null
    timing_basis: string
    feasibility: string
    risk_level: string | null
    verification_required: boolean
    reasons: string[]
    explanation: string
  }

  disruptions: {
    incoming: Disruption
    onward: Disruption
  }

  weather: {
    available: boolean
    simulated: boolean
    station: string
    forecast_estimated_at: string | null
    observed_at: string | null
    visibility_metres: number | null
    visibility_category: string
    fog_indication: string
    advisory: string
    reason: string | null
    source: string | null
  }

  historical: {
    available: boolean
    simulated: boolean
    advisory: string
    reason: string | null
    source: string | null

    incoming: {
      accepted_observations: number
      median_delay_minutes: number | null
      threshold_minutes: number | null
      exceedances: number
      coverage: string
      incomplete: boolean
    } | null

    paired: {
      available: boolean
      matched_observations: number
      positive_margins: number
      zero_margins: number
      negative_margins: number
      coverage: string
      incomplete: boolean
    } | null
  }

  recovery: {
    status: string
    recommended: RecoveryTrain[]
    requires_verification: RecoveryTrain[]
  }

  data_quality: {
    timetable_resolved: boolean
    incoming_fresh: boolean | null
    onward_fresh: boolean | null
    bulletin_fresh: boolean | null
    bulletin_complete: boolean | null
    bulletin_observed_at: string | null
    limitations: string[]
  }

  warnings: string[]
}