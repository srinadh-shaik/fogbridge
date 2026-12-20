"""Offline review of the two dev policy templates. No AWS calls or IAM simulation."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

_INFRA = Path(__file__).resolve().parents[2] / "infra"
_REQUEST = "apigateway:Request/RouteAuthorizationType"
_EXISTING = "apigateway:Resource/RouteAuthorizationType"


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _expected(phase: str) -> dict:
    """Pin each statement independently of the JSON files, including its full cross product."""
    collection = "arn:aws:apigateway:<region>::/apis"
    api = collection + ("/??????????" if phase == "initial" else "/<api-id>")
    stage = api + "/stages/$default"
    region = {"aws:RequestedRegion": "<region>"}
    tags = {"Project": "FogBridge", "Environment": "dev", "ManagedBy": "SAM"}
    resource = {f"aws:ResourceTag/{key}": value for key, value in tags.items()}
    request = {f"aws:RequestTag/{key}": value for key, value in tags.items()}

    def conditions(*keys: str, **equals: str) -> dict:
        result = {"StringEquals": region | equals}
        if phase == "initial":
            result["DateGreaterThanEquals"] = {"aws:CurrentTime": "<start>"}
            result["DateLessThan"] = {"aws:CurrentTime": "<end>"}
        if keys:
            result["ForAllValues:StringEquals"] = dict.fromkeys(keys, "AWS_IAM")
            result["Null"] = dict.fromkeys(keys, "false")
        return result

    def allow(verbs: str, targets: str | list[str], condition: dict) -> dict:
        actions = ["apigateway:" + verb for verb in verbs.split()]
        return {
            "Effect": "Allow",
            "Action": actions[0] if len(actions) == 1 else actions,
            "Resource": targets,
            "Condition": condition,
        }

    if phase == "initial":
        named = resource | {"apigateway:Resource/ApiName": "fogbridge-dev"}
        return {
            "ImportIamProtectedApi": allow("POST PUT", collection, conditions(_REQUEST)),
            "ReadTaggedApiAndDefaultStage": allow("GET", [api, stage], conditions(**resource)),
            "CreateTaggedStage": allow("POST", api + "/stages", conditions(**request)),
            "RollBackTaggedDefaultStage": allow("DELETE", stage, conditions(**resource)),
            "RollBackNamedTaggedApi": allow("DELETE", api, conditions(**named)),
        }
    return {
        "ReimportIamProtectedApi": allow("PUT", api, conditions(_REQUEST, _EXISTING)),
        "ReadOrDeleteApiAndDefaultStage": allow("GET DELETE", [api, stage], conditions()),
        "UpdateDefaultStage": allow("PATCH", stage, conditions()),
    }


def _validate(policy: object, phase: str) -> None:
    if (
        not isinstance(policy, dict)
        or policy.keys() != {"Version", "Statement"}
        or policy["Version"] != "2012-10-17"
        or not isinstance(policy["Statement"], list)
    ):
        raise ValueError("unexpected policy structure")
    expected = _expected(phase)
    for statement in policy["Statement"]:
        if not isinstance(statement, dict) or not isinstance(statement.get("Sid"), str):
            raise ValueError("invalid statement")
        sid = statement["Sid"]
        if sid not in expected or statement != {"Sid": sid, **expected.pop(sid)}:
            raise ValueError("duplicate or unapproved statement")
    if expected:
        raise ValueError("missing statement")


def _utc(value: str | None) -> datetime:
    if not value or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
    ):
        raise ValueError("expected a UTC timestamp in YYYY-MM-DDTHH:MM:SSZ format")
    return datetime.fromisoformat(value)


def render(
    phase: str,
    region: str,
    *,
    api_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> str:
    """Check the review template and render only a bounded bootstrap or an exact ID."""
    if region != "ap-south-1":
        raise ValueError("unapproved dev region")
    replacements = {"<region>": region}
    if phase == "initial":
        if api_id is not None or start is None or end is None or _utc(start) >= _utc(end):
            raise ValueError("initial requires an ordered UTC window and no API ID")
        replacements.update({"<start>": start, "<end>": end})
    elif phase == "steady":
        if (
            start is not None
            or end is not None
            or not api_id
            or not re.fullmatch("[a-z0-9]{10}", api_id)
        ):
            raise ValueError(
                "steady requires only an exact ten-character lowercase alphanumeric ID"
            )
        replacements["<api-id>"] = api_id
    else:
        raise ValueError("unknown policy phase")

    path = _INFRA / f"FogBridgeDevApiGatewayPolicy.{phase}.json"
    policy = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    _validate(policy, phase)
    # Only the pinned markers and strictly validated ASCII substitutions can reach this point.
    output = json.dumps(policy, indent=2, sort_keys=True)
    for marker, value in replacements.items():
        output = output.replace(marker, value)
    if "<" in output or ">" in output or "${" in output:
        raise ValueError("unresolved placeholder")
    return output + "\n"


def main() -> None:
    """Write one administrative review document to stdout, without creating files."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("phase", choices=("initial", "steady"))
    parser.add_argument("--region", required=True)
    parser.add_argument("--api-id", help="steady only, externally verified HttpApiId")
    parser.add_argument("--start", help="initial only, inclusive UTC YYYY-MM-DDTHH:MM:SSZ")
    parser.add_argument("--end", help="initial only, exclusive UTC YYYY-MM-DDTHH:MM:SSZ")
    args = parser.parse_args()
    try:
        sys.stdout.write(render(**vars(args)))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
