"""Structural regression tests for the dev proposals. AWS must verify actual request context."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from . import gateway_policy
from .test_sam_template import _API, _FUNCTION, _unique

_INFRA = Path(__file__).resolve().parents[2] / "infra"
_REGION = "ap-south-1"
_ID = "a1b2c3d4e5"
_OTHER = "z9y8x7w6v5"
_START = "2030-01-01T12:00:00Z"
_END = "2030-01-01T13:00:00Z"
_WINDOW = {"start": _START, "end": _END}
_REQUEST = "apigateway:Request/RouteAuthorizationType"
_EXISTING = "apigateway:Resource/RouteAuthorizationType"


def _render(phase: str) -> str:
    options = _WINDOW if phase == "initial" else {"api_id": _ID}
    return gateway_policy.render(phase, _REGION, **options)


def _items(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


@pytest.mark.parametrize("phase", ["initial", "steady"])
def test_gateway_policy_permissions(phase: str) -> None:
    """Expand every rendered pair, including implicit combinations of action and ARN lists."""
    initial = phase == "initial"
    api = "/apis/" + ("??????????" if initial else _ID)
    stage = api + "/stages/$default"
    expected = {("GET", api), ("DELETE", api), ("GET", stage), ("DELETE", stage)}
    if initial:
        expected.update({("POST", "/apis"), ("PUT", "/apis"), ("POST", api + "/stages")})
    else:
        expected.update({("PUT", api), ("PATCH", stage)})

    output = _render(phase)
    assert output == _render(phase)
    assert all(marker not in output for marker in ("<", ">", "${", "*", _OTHER))
    policy = json.loads(output, object_pairs_hook=_unique)
    pairs = set()
    prefix = f"arn:aws:apigateway:{_REGION}::"
    for statement in policy["Statement"]:
        assert statement["Effect"] == "Allow"
        conditions = statement["Condition"]
        assert conditions["StringEquals"]["aws:RequestedRegion"] == _REGION
        if initial:
            assert conditions["DateGreaterThanEquals"] == {"aws:CurrentTime": _START}
            assert conditions["DateLessThan"] == {"aws:CurrentTime": _END}
        for action in _items(statement["Action"]):
            assert action.startswith("apigateway:")
            for arn in _items(statement["Resource"]):
                assert arn.startswith(prefix)
                pair = (action.removeprefix("apigateway:"), arn.removeprefix(prefix))
                assert pair not in pairs
                pairs.add(pair)
    assert pairs == expected


def test_bootstrap_constraints_match_dev_template() -> None:
    """Pin direct tags, title and stage, without assuming inheritance or a stage-name key."""
    policy = json.loads(_render("initial"))
    title = _API["DefinitionBody"]["info"]["title"]["Fn::Sub"]
    assert _API["StageName"] == "$default"
    tags = _API["Tags"].copy()
    assert tags.pop("Environment") == {"Ref": "Environment"}
    tags["Environment"] = "dev"
    for statement in policy["Statement"]:
        sid = statement["Sid"]
        expected = {"aws:RequestedRegion": _REGION}
        if sid != "ImportIamProtectedApi":
            kind = "RequestTag" if sid == "CreateTaggedStage" else "ResourceTag"
            expected.update({f"aws:{kind}/{k}": v for k, v in tags.items()})
        if sid == "RollBackNamedTaggedApi":
            expected["apigateway:Resource/ApiName"] = title.replace("${Environment}", "dev")
        assert statement["Condition"]["StringEquals"] == expected


@pytest.mark.parametrize("phase", ["initial", "steady"])
def test_required_iam_route_guards(phase: str) -> None:
    """Require the set and existence checks together. AWS supplies the actual collections."""
    assert _API["Auth"] == {"EnableIamAuthorizer": True, "DefaultAuthorizer": "AWS_IAM"}
    assert _API["DefinitionBody"]["paths"] == {}
    events = [event["Properties"] for event in _FUNCTION["Events"].values()]
    assert all("Auth" not in event for event in events)
    assert {(event["Method"], event["Path"]) for event in events} == {
        ("GET", "/health"),
        ("POST", "/v1/assessments"),
    }
    keys = {_REQUEST} if phase == "initial" else {_REQUEST, _EXISTING}
    for statement in json.loads(_render(phase))["Statement"]:
        if "apigateway:PUT" in _items(statement["Action"]):
            condition = statement["Condition"]
            assert condition["ForAllValues:StringEquals"] == dict.fromkeys(keys, "AWS_IAM")
            assert condition["Null"] == dict.fromkeys(keys, "false")


@pytest.mark.parametrize("region", ["", "us-east-1", "ap-south-2", "*", "ap-south-1\n", "<region>"])
@pytest.mark.parametrize("phase", ["initial", "steady"])
def test_reject_other_regions(phase: str, region: str) -> None:
    """Neither grant window accepts a fallback region."""
    options = _WINDOW if phase == "initial" else {"api_id": _ID}
    with pytest.raises(ValueError, match="region"):
        gateway_policy.render(phase, region, **options)


@pytest.mark.parametrize(
    "api_id",
    [
        None,
        "",
        "*",
        "??????????",
        _ID[:-1] + "*",
        _ID[:-1],
        _ID + "a",
        _ID.upper(),
        "a1b2/3d4e5",
        "a1b2%3d4e5",
        "a1b2c3d4é5",
        _ID + "\n",
        "<api-id>",
        "${api-id}",
    ],
)
def test_reject_api_id_substitutions(api_id: str | None) -> None:
    """Reject incomplete, ambiguous and wildcard steady targets."""
    with pytest.raises(ValueError, match="exact"):
        gateway_policy.render("steady", _REGION, api_id=api_id)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"start": _START},
        {"start": _END, "end": _START},
        {"start": _END, "end": _END},
        {"start": _START[:-1], "end": _END},
        {"start": "2030-02-30T00:00:00Z", "end": _END},
        {"start": "<start>", "end": _END},
        {**_WINDOW, "api_id": _ID},
    ],
)
def test_reject_invalid_windows(options: dict) -> None:
    """Require an explicit, ordered and timezone-aware bootstrap interval."""
    with pytest.raises(ValueError):
        gateway_policy.render("initial", _REGION, **options)


@pytest.mark.parametrize(
    ("phase", "key"), [("initial", _REQUEST), ("steady", _REQUEST), ("steady", _EXISTING)]
)
@pytest.mark.parametrize("weakening", ["missing guard", "mixed values", "any match", "if exists"])
def test_reject_weakened_route_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str, key: str, weakening: str
) -> None:
    """Mutate policy requirements, without pretending to evaluate a request as IAM."""
    path = _INFRA / f"FogBridgeDevApiGatewayPolicy.{phase}.json"
    policy = json.loads(path.read_text())
    condition = next(
        s["Condition"] for s in policy["Statement"] if "apigateway:PUT" in _items(s["Action"])
    )
    if weakening == "missing guard":
        del condition["Null"][key]
    elif weakening == "mixed values":
        condition["ForAllValues:StringEquals"][key] = ["AWS_IAM", "NONE"]
    else:
        operator = (
            "ForAnyValue:StringEquals" if weakening == "any match" else "StringEqualsIfExists"
        )
        condition[operator] = {key: condition["ForAllValues:StringEquals"].pop(key)}
    monkeypatch.setattr(gateway_policy, "_INFRA", tmp_path)
    (tmp_path / path.name).write_text(json.dumps(policy))
    with pytest.raises(ValueError, match="statement"):
        _render(phase)


@pytest.mark.parametrize(
    ("phase", "old", "new"),
    [
        ("initial", "apigateway:POST", "apigateway:*"),
        ("initial", "apigateway:GET", "iam:CreateRole"),
        ("initial", "apigateway:GET", "iam:PassRole"),
        ("initial", "apigateway:GET", "execute-api:Invoke"),
        ("steady", "apigateway:PATCH", "lambda:UpdateFunctionCode"),
        ("steady", "/apis/<api-id>", "/restapis/<api-id>"),
        ("steady", "/apis/<api-id>", "/tags/*"),
        (
            "initial",
            "/apis/??????????",
            "/tags/arn%3Aaws%3Aapigateway%3A<region>%3A%3A%2Fapis%2F??????????",
        ),
        ("steady", "/apis/<api-id>", "/apis/*"),
        ("steady", "<api-id>", _OTHER),
        ("steady", "<api-id>", "??????????"),
        ("steady", "<region>", "<unresolved>"),
        ("steady", "/stages/$default", "/stages/<stage>"),
        ("steady", "apigateway:PUT", "apigateway:POST"),
        ("initial", "apigateway:DELETE", "apigateway:PATCH"),
        ("initial", "DateLessThan", "DateGreaterThan"),
        ("initial", "aws:RequestTag/Project", "aws:ResourceTag/Project"),
        ("initial", "aws:ResourceTag/Project", "aws:RequestTag/Project"),
        ("steady", '"Effect": "Allow"', '"Effect": "Deny", "Effect": "Allow"'),
    ],
)
def test_reject_template_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str, old: str, new: str
) -> None:
    """Reject broadened scope, unexpected placeholders and duplicate JSON keys before output."""
    path = _INFRA / f"FogBridgeDevApiGatewayPolicy.{phase}.json"
    original = path.read_text()
    assert old in original
    (tmp_path / path.name).write_text(original.replace(old, new, 1))
    monkeypatch.setattr(gateway_policy, "_INFRA", tmp_path)
    with pytest.raises(ValueError):
        _render(phase)


@pytest.mark.parametrize("change", ["duplicate", "new sid", "missing"])
def test_reject_statement_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Detect repeated grants even if their statement IDs differ."""
    path = _INFRA / "FogBridgeDevApiGatewayPolicy.steady.json"
    policy = json.loads(path.read_text())
    statements = policy["Statement"]
    if change == "missing":
        statements.pop()
    else:
        extra = statements[0].copy()
        if change == "new sid":
            extra["Sid"] = "Repeated"
        statements.append(extra)
    (tmp_path / path.name).write_text(json.dumps(policy))
    monkeypatch.setattr(gateway_policy, "_INFRA", tmp_path)
    with pytest.raises(ValueError, match="statement"):
        _render("steady")


def test_cli_stdout_only(tmp_path: Path) -> None:
    """Run without site packages or inherited settings, and never create a rendered file."""

    def invoke(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-IBS", gateway_policy.__file__, *args],
            env={},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=10,
        )

    for phase, extra in (
        ("initial", ["--start", _START, "--end", _END]),
        ("steady", ["--api-id", _ID]),
    ):
        result = invoke(phase, "--region", _REGION, *extra)
        assert result.returncode == 0 and result.stdout == _render(phase)
        missing = invoke(phase, *extra)
        assert missing.returncode == 2 and not missing.stdout
    mixed = invoke("steady", "--region", _REGION, "--api-id", _ID, "--start", _START)
    assert mixed.returncode == 2 and not mixed.stdout
    assert not list(tmp_path.iterdir())
