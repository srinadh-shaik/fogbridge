"""Offline structural checks for the JSON-compatible SAM template and Python artifact."""

import json
import os
import re
from pathlib import Path

import pytest

from backend.adapters.handlers.http_api import handler
from backend.application.simulation import SCENARIOS

from .test_http_api import LIVE, _check, _event
from .test_sam_packaging import _build, _invoke, _project


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    assert len(result) == len(pairs), "Duplicate template key"
    return result


_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATE = json.loads((_ROOT / "infra/template.yaml").read_text(), object_pairs_hook=_unique)
_PARAMETERS = _TEMPLATE["Parameters"]
_RESOURCES = _TEMPLATE["Resources"]
_API = _RESOURCES["FogBridgeHttpApi"]["Properties"]
_FUNCTION = _RESOURCES["AssessmentFunction"]["Properties"]
_LOGS = _RESOURCES["AssessmentLogGroup"]["Properties"]


def test_simulation_only_stack() -> None:
    """Limit the stack to the simulation entry point, HTTP API and managed log group."""
    assert _TEMPLATE["AWSTemplateFormatVersion"] == "2010-09-09"
    assert _TEMPLATE["Transform"] == "AWS::Serverless-2016-10-31"
    assert "Globals" not in _TEMPLATE
    assert {key: value["Type"] for key, value in _RESOURCES.items()} == {
        "FogBridgeHttpApi": "AWS::Serverless::HttpApi",
        "AssessmentFunction": "AWS::Serverless::Function",
        "AssessmentLogGroup": "AWS::Logs::LogGroup",
    }
    assert set(_PARAMETERS) == {
        "Environment",
        "DemoOrigin",
        "LambdaExecutionRoleArn",
        "EnableReservedConcurrency",
    }
    # Exclude environment secrets, extra policies, layers, URLs and live configuration.
    assert set(_FUNCTION) == {
        "FunctionName",
        "Role",
        "Runtime",
        "Handler",
        "CodeUri",
        "PackageType",
        "Architectures",
        "MemorySize",
        "Timeout",
        "ReservedConcurrentExecutions",
        "Events",
        "Tags",
    }
    assert _FUNCTION["Runtime"] == "python3.12"
    assert _FUNCTION["Architectures"] == ["x86_64"]
    assert _FUNCTION["PackageType"] == "Zip"
    assert _FUNCTION["MemorySize"] == 256
    assert _FUNCTION["Timeout"] == 10
    assert _FUNCTION["Handler"] == f"{handler.__module__}.{handler.__name__}"
    assert _FUNCTION["CodeUri"] == "build/runtime/"


def test_external_role_only() -> None:
    """Require a role ARN with no provisioned identity, literal account or fallback role."""
    role = _PARAMETERS["LambdaExecutionRoleArn"]
    assert role["Type"] == "String" and "Default" not in role
    assert _FUNCTION["Role"] == {"Ref": "LambdaExecutionRoleArn"}
    pattern = re.compile(role["AllowedPattern"])
    prefix = "arn:aws:iam::" + "0" * 12
    assert pattern.fullmatch(prefix + ":role/fogbridge/dev-runtime")
    for invalid in (
        "",
        "runtime",
        "arn:aws:iam::0:role/test",
        prefix + ":user/test",
        prefix + ":role/*",
        prefix + ":role/",
        prefix + ":role/" + "x" * 65,
    ):
        assert not pattern.fullmatch(invalid)


def test_no_credential_inputs_or_embedded_keys() -> None:
    """Reject credential settings even when added outside the function properties."""
    assert all(parameter["Type"] == "String" for parameter in _PARAMETERS.values())
    forbidden = {
        "authorization",
        "apikey",
        "awsaccesskeyid",
        "awssecretaccesskey",
        "awssessiontoken",
        "railradarapikey",
        "password",
        "credentials",
    }

    def inspect(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                assert key.lower().replace("_", "") not in forbidden
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
        elif isinstance(value, str):
            assert "{{resolve:" not in value
            assert not re.search(r"(?:AKIA|ASIA)[A-Z0-9]{16}", value)

    inspect(_TEMPLATE)


def test_iam_is_unconditional_for_all_routes() -> None:
    """Both environments inherit IAM, with no event or inline security overrides."""
    auth = _API["Auth"]
    assert set(auth) == {"EnableIamAuthorizer", "DefaultAuthorizer"}
    assert auth["EnableIamAuthorizer"] is True
    assert auth["DefaultAuthorizer"] == "AWS_IAM"
    assert set(_API["DefinitionBody"]) == {"openapi", "info", "paths"}
    for event in _FUNCTION["Events"].values():
        assert "Auth" not in event["Properties"]


def test_http_api_integrations() -> None:
    """Only the two native v2 events may contribute integrations to the inline definition."""
    assert _API["StageName"] == "$default"
    assert _API["DefinitionBody"]["openapi"].startswith("3.")
    assert _API["DefinitionBody"]["paths"] == {}
    assert "DefinitionUri" not in _API
    events = _FUNCTION["Events"]
    assert len(events) == 2
    routes = set()
    for event in events.values():
        assert event["Type"] == "HttpApi"
        props = event["Properties"]
        assert props["ApiId"] == {"Ref": "FogBridgeHttpApi"}
        assert props["PayloadFormatVersion"] == "2.0"
        assert props["TimeoutInMillis"] == 12000 > 1000 * _FUNCTION["Timeout"]
        routes.add((props["Method"], props["Path"]))
    assert routes == {("GET", "/health"), ("POST", "/v1/assessments")}


def test_reservation_is_opt_in() -> None:
    """Omit the property until an operator confirms the account quota."""
    option = _PARAMETERS["EnableReservedConcurrency"]
    assert option["Default"] == "false" and set(option["AllowedValues"]) == {"true", "false"}
    assert _TEMPLATE["Conditions"]["ReserveConcurrency"] == {
        "Fn::Equals": [{"Ref": "EnableReservedConcurrency"}, "true"]
    }
    assert _FUNCTION["ReservedConcurrentExecutions"] == {
        "Fn::If": ["ReserveConcurrency", 2, {"Ref": "AWS::NoValue"}]
    }


def test_origin_requires_explicit_https_for_demo() -> None:
    """Validate the origin grammar and reject the empty dev default in demo stacks."""
    origin = _PARAMETERS["DemoOrigin"]
    pattern = re.compile(origin["AllowedPattern"])
    assert origin["Default"] == "" and pattern.fullmatch("")
    assert pattern.fullmatch("https://demo-ui.example.org")
    for invalid in (
        "*",
        "https://*",
        "https://*.example.org",
        "http://localhost:5173",
        "http://example.org",
        "https://example.org/",
        "https://example.org/path",
        "https://example.org?query",
        "https://example.org#x",
        "https://user@example.org",
        "https://a.org,https://b.org",
    ):
        assert not pattern.fullmatch(invalid)
    demo = {"Fn::Equals": [{"Ref": "Environment"}, "demo"]}
    assert _TEMPLATE["Conditions"]["IsDemo"] == demo
    rule = _TEMPLATE["Rules"]["RequireDemoOrigin"]
    assert rule["RuleCondition"] == demo
    assert rule["Assertions"][0]["Assert"] == {
        "Fn::Not": [{"Fn::Equals": [{"Ref": "DemoOrigin"}, ""]}]
    }


@pytest.mark.parametrize(
    ("environment", "origin", "rate", "burst", "days"),
    [("dev", "http://localhost:5173", 1, 2, 3), ("demo", {"Ref": "DemoOrigin"}, 2, 5, 7)],
)
def test_environment_settings(
    environment: str, origin: str | dict, rate: int, burst: int, days: int
) -> None:
    """Check both branches of the gateway settings and log retention condition."""
    parameter = _PARAMETERS["Environment"]
    assert parameter["Default"] == "dev" and set(parameter["AllowedValues"]) == {"dev", "demo"}

    def selected(expression: dict) -> object:
        condition, yes, no = expression["Fn::If"]
        assert condition == "IsDemo"
        return yes if environment == "demo" else no

    cors = _API["CorsConfiguration"]
    assert [selected(item) for item in cors["AllowOrigins"]] == [origin]
    assert set(cors["AllowMethods"]) == {"GET", "POST"}
    assert {name.lower() for name in cors["AllowHeaders"]} == {
        "content-type",
        "authorization",
        "x-amz-date",
        "x-amz-security-token",
        "x-amz-content-sha256",
    }
    assert cors["AllowCredentials"] is False and cors["MaxAge"] == 300
    assert "RouteSettings" not in _API
    settings = _API["DefaultRouteSettings"]
    assert selected(settings["ThrottlingRateLimit"]) == rate
    assert selected(settings["ThrottlingBurstLimit"]) == burst
    assert selected(_LOGS["RetentionInDays"]) == days


def test_logging_lifecycle_and_tags() -> None:
    """The log group precedes the named function without a reverse dependency."""
    name = "fogbridge-${Environment}-assessment"
    assert _FUNCTION["FunctionName"] == {"Fn::Sub": name}
    assert _LOGS["LogGroupName"] == {"Fn::Sub": "/aws/lambda/" + name}
    assert _RESOURCES["AssessmentFunction"]["DependsOn"] == "AssessmentLogGroup"
    group = _RESOURCES["AssessmentLogGroup"]
    assert "DependsOn" not in group
    assert group["DeletionPolicy"] == group["UpdateReplacePolicy"] == "Delete"
    tags = {"Project": "FogBridge", "Environment": {"Ref": "Environment"}, "ManagedBy": "SAM"}
    assert _API["Tags"] == _FUNCTION["Tags"] == tags
    assert {tag["Key"]: tag["Value"] for tag in _LOGS["Tags"]} == tags


def test_default_stage_outputs() -> None:
    """Use resource references and region-aware root URLs without a stage prefix."""
    base = "https://${FogBridgeHttpApi}.execute-api.${AWS::Region}.${AWS::URLSuffix}"
    assert {k: v["Value"] for k, v in _TEMPLATE["Outputs"].items()} == {
        "ApiBaseUrl": {"Fn::Sub": base},
        "HealthUrl": {"Fn::Sub": base + "/health"},
        "AssessmentUrl": {"Fn::Sub": base + "/v1/assessments"},
        "HttpApiId": {"Ref": "FogBridgeHttpApi"},
        "FunctionName": {"Ref": "AssessmentFunction"},
        "LogGroupName": {"Ref": "AssessmentLogGroup"},
    }


def test_packaged_handler_ignores_iam_metadata(tmp_path: Path) -> None:
    """Gateway identity must neither leak into responses nor enable provider execution."""
    root = _project(tmp_path)
    _build(root)
    events = [_event("GET", "/health"), _event(), _event(body=json.dumps(LIVE))]
    expected = [handler(event, None) for event in events]
    for event in events:
        event["requestContext"]["authorizer"] = {"iam": {"userId": "pax_anon_test"}}
        event["headers"]["authorization"] = "tok_anon_signature"
        event["headers"]["x-amz-security-token"] = "tok_anon_session"
    responses = _invoke(root / "infra" / _FUNCTION["CodeUri"], events)
    assert responses == expected
    _check(responses[-1], 503, "LIVE_DISABLED")


def test_runtime_artifact(tmp_path: Path) -> None:
    """Check a fresh CodeUri tree, optionally verifying an existing SAM build as well."""
    root = _project(tmp_path)
    _build(root)
    runtimes = [root / "infra" / _FUNCTION["CodeUri"]]
    if os.environ.get("FOGBRIDGE_VERIFY_SAM_BUILD") == "1":
        runtimes.append(_ROOT / ".aws-sam/build/AssessmentFunction")
    manifest = set((_ROOT / "infra/runtime-files.txt").read_text().splitlines())
    directories = {p for path in manifest for p in Path(path).parents[:-1]}
    events = [_event("GET", "/health")]
    events.extend(
        _event(body=json.dumps({"mode": "simulation", "scenario": scenario}))
        for scenario in SCENARIOS
    )
    events.append(_event(body=json.dumps(LIVE)))
    for runtime in runtimes:
        assert not runtime.is_symlink()
        entries = list(runtime.rglob("*"))
        assert all(not p.is_symlink() and (p.is_dir() or p.is_file()) for p in entries)
        assert {p.relative_to(runtime) for p in entries if p.is_dir()} == directories
        assert {p.relative_to(runtime).as_posix() for p in entries if p.is_file()} == manifest
        for path in manifest:
            assert (runtime / path).read_bytes() == (_ROOT / path).read_bytes()
        responses = _invoke(runtime, events)
        assert responses == [handler(event, None) for event in events]
        assert _check(responses[0])["status"] == "ok"
        assert [_check(r)["scenario"] for r in responses[1:-1]] == list(SCENARIOS)
        _check(responses[-1], 503, "LIVE_DISABLED")
