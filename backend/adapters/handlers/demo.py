"""Offline synthetic winter scenario. Direct invocation only, outside the public v1 API."""

import json
from datetime import datetime, timedelta

from backend.domain.alternatives import find_alternatives
from backend.domain.models import ConnectionRisk, Journey, JourneyStatus, Leg, LegStatus, RiskLevel
from backend.domain.risk import score_connection_risk, transfer_margin


def handler(event: dict, context: object = None) -> dict:
    """Run a fixed simulated transfer, accepting delays in minutes."""
    clock = datetime.fromisoformat("2026-12-19T06:00:00+05:30")

    def minutes(name: str, default: int) -> int:
        value = event.get(name, default)
        if type(value) is not int or not 0 <= value <= 1440:
            raise ValueError(f"Invalid {name}")
        return value

    walk = minutes("transfer_minutes", 15)

    def leg(
        uid: str, src: str, dst: str, dep: int, arr: int, delay: int = 0, inbound: bool = False
    ) -> Leg:
        d = clock + timedelta(minutes=dep)
        a = clock + timedelta(minutes=arr)
        late = timedelta(minutes=delay)
        return Leg(
            "leg_" + uid,
            uid,
            d.date().isoformat(),
            src,
            dst,
            d,
            a,
            d if inbound else d + late,
            a + late,
            None,
            None,
            LegStatus.DELAYED if delay else LegStatus.ON_TIME,
        )

    first = leg("W80001", "AAA", "BBB", -780, 180, minutes("incoming_delay", 90), True)
    second = leg("W80002", "BBB", "CCC", 275, 380, minutes("onward_delay", 0))
    options = [leg("W80003", "BBB", "CCC", 670, 766), leg("W80004", "BBB", "CCC", 960, 1160)]
    trip = Journey(
        "jrn_sim",
        None,
        "AAA",
        "CCC",
        [first, second],
        JourneyStatus.DELAYED
        if any(x.status == LegStatus.DELAYED for x in [first, second])
        else JourneyStatus.ON_TIME,
        ConnectionRisk(RiskLevel.LOW, 0, clock),
        clock,
        clock,
    )
    risk = score_connection_risk(trip, clock, transfer_minutes=walk)
    alternatives = (
        find_alternatives(trip, evaluated_at=clock, candidates=options, transfer_minutes=walk)
        if risk.level in (RiskLevel.HIGH, RiskLevel.CRITICAL)
        else []
    )
    return {
        "mode": "synthetic",
        "station": "BBB",
        "level": risk.level.value,
        "margin_minutes": transfer_margin(first, second, walk),
        "transfer_minutes": walk,
        "arrival_estimated_at": first.arrival_estimated_at.isoformat(),
        "departure_estimated_at": second.departure_estimated_at.isoformat(),
        "alternatives": [
            {
                "train_uid": a.legs[0].train_uid,
                "departure_estimated_at": a.legs[0].departure_estimated_at.isoformat(),
                "arrival_estimated_at": a.legs[0].arrival_estimated_at.isoformat(),
                "extra_minutes": a.total_delay_minutes,
            }
            for a in alternatives
        ],
    }


if __name__ == "__main__":
    import sys

    json.dump(handler(json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}), sys.stdout, indent=2)
    sys.stdout.write("\n")
