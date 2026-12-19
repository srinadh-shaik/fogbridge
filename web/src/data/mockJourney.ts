import type { Journey } from "../types/assessment"

export const journeys: Journey[] = [
  {
    id: "journey-1",

    incoming: {
      trainNumber: "10001",
      trainName: "Agra Express",
      origin: "Agra Cantt",
      destination: "New Delhi",
      departure: 480,
      arrival: 650,
    },

    onward: {
      trainNumber: "10002",
      trainName: "Himalayan Link",
      origin: "New Delhi",
      destination: "Chandigarh",
      departure: 705,
      arrival: 910,
    },

    alternatives: [
      {
        trainNumber: "10003",
        trainName: "Intercity Express",
        origin: "New Delhi",
        destination: "Chandigarh",
        departure: 750,
        arrival: 975,
      },
      {
        trainNumber: "10004",
        trainName: "Northern Express",
        origin: "New Delhi",
        destination: "Chandigarh",
        departure: 805,
        arrival: 1010,
      },
    ],
  },

  {
    id: "journey-2",

    incoming: {
      trainNumber: "20001",
      trainName: "Krishna Express",
      origin: "Vijayawada",
      destination: "Ongole",
      departure: 840,
      arrival: 965,
    },

    onward: {
      trainNumber: "20002",
      trainName: "Coastal Link",
      origin: "Ongole",
      destination: "Chennai Central",
      departure: 1005,
      arrival: 1240,
    },

    alternatives: [
      {
        trainNumber: "20003",
        trainName: "Southern Express",
        origin: "Ongole",
        destination: "Chennai Central",
        departure: 1060,
        arrival: 1290,
      },
      {
        trainNumber: "20004",
        trainName: "Coromandel Link",
        origin: "Ongole",
        destination: "Chennai Central",
        departure: 1130,
        arrival: 1360,
      },
    ],
  },
]