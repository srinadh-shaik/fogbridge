"""Offline scope checks for the two proposed versions of the dev execution policy."""

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from .test_sam_template import _API, _unique

_INFRA = Path(__file__).resolve().parents[2] / "infra"
_PREFIX = "arn:aws:apigateway:<region>::"
_AUTH_KEY = "apigateway:Request/RouteAuthorizationType"


def _policy(phase: str) -> dict:
    path = _INFRA / f"FogBridgeDevApiGatewayPolicy.{phase}.json"
    return json.loads(path.read_text(), object_pairs_hook=_unique)


def _items(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


@pytest.mark.parametrize("phase", ["initial", "steady"])
def test_gateway_policy_permissions(phase: str) -> None:
    """Check each verb against each target, including encoded tag targets and conditions."""
    initial = phase == "initial"
    api_id = "??????????" if initial else "<api-id>"
    api = f"/apis/{api_id}"
    stage = f"{api}/stages/$default"
    regional = {"StringEquals": {"aws:RequestedRegion": "<region>"}}
    protected = {
        **regional,
        "ForAllValues:StringEquals": {_AUTH_KEY: "AWS_IAM"},
        "Null": {_AUTH_KEY: "false"},
    }
    named = {
        "StringEquals": {
            **regional["StringEquals"],
            "apigateway:Resource/ApiName": "fogbridge-dev",
        }
    }
    expected = {
        ("GET", api): regional,
        ("PATCH", api): named if initial else regional,
        ("DELETE", api): named if initial else regional,
        ("POST", f"{api}/stages"): regional,
        ("GET", stage): regional,
        ("PATCH", stage): regional,
        ("DELETE", stage): regional,
    }
    if initial:
        expected["POST", "/apis"] = expected["PUT", "/apis"] = protected
    else:
        expected["PUT", api] = protected
    for target in (api, stage):
        # Encode the nested ARN but leave review placeholders and IAM wildcards intact.
        tags = "/tags/" + quote(_PREFIX + target, safe="<>?")
        for verb in ("GET", "POST", "DELETE"):
            expected[verb, tags] = regional

    policy = _policy(phase)
    assert set(policy) == {"Version", "Statement"} and policy["Version"] == "2012-10-17"
    actual = {}
    for statement in policy["Statement"]:
        assert set(statement) == {"Sid", "Effect", "Action", "Resource", "Condition"}
        assert statement["Effect"] == "Allow"
        for action in _items(statement["Action"]):
            assert action.startswith("apigateway:")
            for arn in _items(statement["Resource"]):
                assert arn.startswith(_PREFIX)
                pair = (action.removeprefix("apigateway:"), arn.removeprefix(_PREFIX))
                assert pair not in actual
                actual[pair] = statement["Condition"]
    assert actual == expected


def test_bootstrap_name_matches_import_title() -> None:
    """A different API title could strand initial rollback behind the name condition."""
    title = _API["DefinitionBody"]["info"]["title"]["Fn::Sub"]
    key = "apigateway:Resource/ApiName"
    names = [
        condition[key]
        for statement in _policy("initial")["Statement"]
        if key in (condition := statement["Condition"]["StringEquals"])
    ]
    assert names == [title.replace("${Environment}", "dev")]
