"""Offline regression checks for the opt-in SAM and Docker verifier."""

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend.adapters.handlers.http_api import handler
from backend.application.simulation import SCENARIOS

from .test_http_api import LIVE, _check, _event
from .test_sam_packaging import _invoke

_ROOT = Path(__file__).resolve().parents[2]
# The standalone infrastructure tools are outside the installed backend package.
with patch.object(sys, "path", [str(_ROOT), *sys.path]):
    from infra import verify_local as local


def test_cli_requires_explicit_opt_in() -> None:
    """Even with a region and port, the CLI must stop before touching SAM or Docker."""
    result = subprocess.run(
        [
            sys.executable,
            "-IBS",
            _ROOT / "infra/verify_local.py",
            "--region",
            "local",
            "--port",
            "3100",
        ],
        capture_output=True,
        text=True,
        timeout=10,
        env={},
    )
    assert result.returncode == 2 and "--docker" in result.stderr


def test_isolated_settings_and_built_template(tmp_path: Path) -> None:
    """Use only a fresh home and explicit local inputs for both SAM commands."""
    with patch.dict(
        os.environ,
        {
            "PATH": "/bin",
            "AWS_PROFILE": "ignored",
            "DOCKER_HOST": "ignored",
            "RAILRADAR_API_KEY": "ignored",
        },
        clear=True,
    ):
        env = local._environment(tmp_path, "local")
    assert not {"AWS_PROFILE", "DOCKER_HOST", "RAILRADAR_API_KEY"} & env.keys()
    assert env["HOME"] == str(tmp_path)
    assert env["AWS_CONFIG_FILE"] == env["AWS_SHARED_CREDENTIALS_FILE"] == os.devnull
    assert env["AWS_EC2_METADATA_DISABLED"] == "true" and env["SAM_CLI_TELEMETRY"] == "0"
    assert env["AWS_ENDPOINT_URL"] == env["HTTPS_PROXY"] == "http://127.0.0.1:1"
    args = local._LOCAL
    assert args[args.index("--template") + 1] == ".aws-sam/build/template.yaml"
    assert "--skip-pull-image" in args
    assert args[args.index("--container-host-interface") + 1] == "127.0.0.1"
    assert args[args.index("--container-dns") + 1] == "127.0.0.1"
    assert args[args.index("--parameter-overrides") + 1] == (
        f"Environment=dev LambdaExecutionRoleArn=arn:aws:iam::{0:012d}:role/local-simulation"
    )


def test_build_and_matrix_without_network(tmp_path: Path) -> None:
    """Exercise every v2 event under the package probe's socket and file guard."""
    cases = local._cases()
    assert len(cases) == len({case.name for case in cases}) == 25
    assert [case.name for case in cases[1:17]] == list(SCENARIOS)
    assert json.loads(cases[17].body) == LIVE
    events = [case.event() for case in cases]
    # Simulate just the SAM CLI steps, using the real deterministic packager.
    run = local._run

    def offline(work: Path, *args: str) -> str:
        if args[0] != "sam":
            return run(work, *args)
        if args[1] == "build":
            assert "--no-cached" in args
            shutil.copytree(
                work / "infra/build/runtime", work / ".aws-sam/build/AssessmentFunction"
            )
        else:
            assert args[1:3] == ("validate", "--lint")
        return ""

    with patch.object(local, "_run", offline):
        local._build(tmp_path)
    responses = _invoke(tmp_path / ".aws-sam/build/AssessmentFunction", events)
    for case, response in zip(cases, responses, strict=True):
        _check(response, case.status, case.code)
        proxy = local._proxy(json.dumps(response))
        local._check(case, proxy["statusCode"], proxy["body"])


def test_artifact_drift_is_rejected(tmp_path: Path) -> None:
    """The comparisons must catch different bytes as well as surplus files."""
    source = Path("a.py")
    (tmp_path / source).write_bytes(b"changed")
    with pytest.raises(ValueError, match="bytes"):
        local._verify_tree(tmp_path, {source: b"original"})
    (tmp_path / "extra").touch()
    with pytest.raises(ValueError, match="entries"):
        local._verify_tree(tmp_path, {source: b"changed"})


@pytest.mark.parametrize("raw", ['{"x":NaN}', '{"x":1e999}', '{"x":{"a":1,"a":2}}', "[]", "{}{}"])
def test_strict_json(raw: str) -> None:
    """Reject invalid, ambiguous and non-object responses."""
    with pytest.raises(ValueError):
        local._object(raw)


def test_lambda_failure_is_not_an_application_error(tmp_path: Path) -> None:
    """A zero exit with a runtime error document must fail the invocation."""
    case = local._Case("live", json.dumps(LIVE), 503, "LIVE_DISABLED")
    with patch.object(local, "_run", return_value='{"errorType":"Runtime.ImportModuleError"}'):
        with pytest.raises(RuntimeError, match="Invocation failed.*ImportModuleError"):
            local._invoke(tmp_path, case)
    with patch.object(local, "_run", return_value=json.dumps(handler(case.event()))) as run:
        local._invoke(tmp_path, case)
    assert run.call_args.args[1:5] == ("sam", "local", "invoke", "AssessmentFunction")


def test_only_http_gateway_id_may_differ() -> None:
    """Detect a changed decision or ID from another invocation."""
    case = local._cases()[1]
    raw = handler(_event())["body"]
    assert local._check(case, 200, raw, http=True)["request_id"] == "gateway_1="
    with pytest.raises(ValueError, match="differs"):
        local._check(case, 200, raw)
    body = json.loads(raw)
    body["connection"]["verification_required"] = 0
    with pytest.raises(ValueError, match="differs"):
        local._check(case, 200, json.dumps(body), http=True)


def test_shutdown_escalates_only_for_own_group() -> None:
    """On an unresponsive SAM, interrupt before escalating with bounded waits."""
    process = Mock(pid=123, poll=Mock(return_value=None))
    process.wait.side_effect = [subprocess.TimeoutExpired("sam", 10), 0]
    with patch("os.killpg") as kill:
        local._stop(process)
    assert [call.args for call in kill.call_args_list] == [
        (123, signal.SIGINT),
        (123, signal.SIGTERM),
    ]


def test_cleanup_checks_bind_source_before_removal(tmp_path: Path) -> None:
    """Never remove a container on a filter match alone."""
    with patch.object(local, "_run", side_effect=["candidate", "/other"]) as run:
        with pytest.raises(RuntimeError, match="Refusing cleanup"):
            local._cleanup(tmp_path)
    assert run.call_count == 2
    mount = str(tmp_path / ".aws-sam/build/AssessmentFunction")
    assert f"volume={mount}" in run.call_args_list[0].args
    with patch.object(local, "_run", side_effect=["owned", mount, "", ""]) as run:
        local._cleanup(tmp_path)
    assert run.call_args_list[2].args == (tmp_path, "docker", "rm", "-f", "owned")


def test_warm_http_order_cors_and_repeated_responses() -> None:
    """Exercise the HTTP client checks with both matching and nonmatching origins."""
    cases = local._cases()
    requests = []
    preflights = []

    def respond(
        port: int, method: str, path: str, headers: dict, body: str | None = None
    ) -> tuple[int, dict, str]:
        assert port == 3100
        if method == "OPTIONS":
            preflights.append((headers["Access-Control-Request-Method"], path, headers["Origin"]))
            assert set(headers["Access-Control-Request-Headers"].split(", ")) == {
                "authorization",
                "content-type",
                "x-amz-date",
                "x-amz-security-token",
                "x-amz-content-sha256",
            }
            if headers["Origin"] != "http://localhost:5173":
                return 200, {}, ""
            return (
                200,
                {
                    "access-control-allow-origin": headers["Origin"],
                    "access-control-allow-methods": "GET,OPTIONS,POST",
                    "access-control-allow-headers": (
                        "X-Amz-Date, Authorization,Content-Type,X-Amz-Security-Token,"
                        "x-amz-content-sha256"
                    ),
                    "access-control-max-age": "300",
                },
                "",
            )
        requests.append(body)
        response = handler(_event(method, path, headers=headers, body=body))
        outgoing = {k.lower(): v for k, v in response["headers"].items()}
        outgoing["access-control-allow-origin"] = headers["origin"]
        return response["statusCode"], outgoing, response["body"]

    with patch.object(local, "_http", respond):
        local._exercise_api(3100, cases)
    assert preflights == [
        (method, path, origin)
        for method, path in (("GET", "/health"), ("POST", "/v1/assessments"))
        for origin in ("http://localhost:5173", "https://other.invalid")
    ]
    assert requests == [case.body for case in [*cases, *reversed(cases)]]
    with patch.object(local, "_http", return_value=(200, {"access-control-allow-origin": "*"}, "")):
        with pytest.raises(ValueError, match="CORS"):
            local._exercise_api(3100, cases)


@pytest.mark.parametrize("change", ["missing-token", "wildcard", "cookies"])
def test_preflight_rejects_incompatible_permissions(change: str) -> None:
    """Reject incomplete SigV4 support, broad headers and browser credentials."""
    headers = {
        "access-control-allow-origin": local._ORIGIN,
        "access-control-allow-methods": "GET,POST",
        "access-control-allow-headers": ",".join(local._CORS_HEADERS),
        "access-control-max-age": "300",
    }
    if change == "missing-token":
        headers["access-control-allow-headers"] = ",".join(
            local._CORS_HEADERS - {"x-amz-security-token"}
        )
    elif change == "wildcard":
        headers["access-control-allow-headers"] += ",*"
    else:
        headers["access-control-allow-credentials"] = "true"
    with patch.object(local, "_http", return_value=(204, headers, "")):
        with pytest.raises(ValueError, match="CORS|preflight"):
            local._preflight(3100)


def test_failed_runtime_still_cleans_up(tmp_path: Path) -> None:
    """An early invocation error must propagate without starting the HTTP server."""
    with (
        patch.object(local, "_check_port"),
        patch.object(local, "_run", return_value="local"),
        patch.object(local, "_build"),
        patch.object(local, "_invoke", side_effect=RuntimeError("invocation failed")),
        patch.object(local, "_server") as server,
        patch.object(local, "_cleanup") as cleanup,
        pytest.raises(RuntimeError, match="invocation failed"),
    ):
        local._verify(tmp_path, 3100, False)
    server.assert_not_called()
    cleanup.assert_called_once_with(tmp_path)
