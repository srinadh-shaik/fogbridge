"""Opt-in verification of the simulation Lambda and warm HTTP API with SAM and Docker."""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory

_ROOT = Path(__file__).resolve().parents[1]
_HOST = "127.0.0.1"
_ORIGIN = "http://localhost:5173"
_PATH = "/v1/assessments"
_CORS_HEADERS = {
    "authorization",
    "content-type",
    "x-amz-content-sha256",
    "x-amz-date",
    "x-amz-security-token",
}
_FUNCTION = "AssessmentFunction"
_BUILD = Path(".aws-sam/build")
_ROLE = "arn:aws:iam::" + "0" * 12 + ":role/local-simulation"
_PARAMS = ["--parameter-overrides", f"Environment=dev LambdaExecutionRoleArn={_ROLE}"]
_LOCAL = [
    "--template",
    str(_BUILD / "template.yaml"),
    *_PARAMS,
    "--skip-pull-image",
    "--container-host-interface",
    _HOST,
    "--container-dns",
    _HOST,
]


def _report(message: str) -> None:
    sys.stdout.write(message + "\n")
    sys.stdout.flush()


def _environment(work: Path, region: str) -> dict[str, str]:
    # No inherited profiles, Docker contexts, provider settings, pip indexes or proxies.
    blocked = f"http://{_HOST}:1"
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(work),
        "TMPDIR": str(work),
        "DOCKER_CONFIG": str(work / ".docker"),
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
        "BOTO_CONFIG": os.devnull,
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_DEFAULT_REGION": region,
        "AWS_ENDPOINT_URL": blocked,
        "HTTP_PROXY": blocked,
        "HTTPS_PROXY": blocked,
        "NO_PROXY": "localhost,127.0.0.1",
        "SAM_CLI_TELEMETRY": "0",
        "PIP_NO_INDEX": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_CONFIG_FILE": os.devnull,
    }


def _stop(process: subprocess.Popen) -> None:
    # Give SAM a chance to remove its containers before escalating.
    if process.poll() is None:
        for sig, seconds in ((signal.SIGINT, 10), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
            try:
                os.killpg(process.pid, sig)
                process.wait(seconds)
                return
            except ProcessLookupError:
                return
            except subprocess.TimeoutExpired:
                continue
        raise RuntimeError("SAM process group did not stop")


def _run(work: Path, *args: str, timeout: int = 60, event: dict | None = None) -> str:
    with subprocess.Popen(
        args,
        cwd=work,
        text=True,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            out, err = process.communicate(json.dumps(event) if event else None, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{' '.join(args[:3])} timed out after {timeout}s") from exc
        finally:
            _stop(process)
    if process.returncode:
        raise RuntimeError(
            f"{' '.join(args[:3])} exited {process.returncode}\n{(out + err)[-2000:]}"
        )
    if event and not out.strip():
        raise RuntimeError(f"Lambda returned no response\n{err[-1200:]}")
    return out.strip()


def _verify_tree(directory: Path, sources: dict[Path, bytes]) -> None:
    from infra.package_runtime import _tree

    expected = {directory / path for path in sources}
    expected.update(directory / p for path in sources for p in path.parents[:-1])
    actual = _tree(directory)
    if actual != expected:
        raise ValueError(f"Unexpected or missing artifact entries: {actual ^ expected}")
    for path, content in sources.items():
        if (directory / path).read_bytes() != content:
            raise ValueError(f"Different runtime bytes: {path}")


def _build(work: Path) -> None:
    from infra.package_runtime import _check_directory, _manifest, _regular_file

    # Keep existing builds and samconfig files out of this run.
    files = _manifest()
    if len(files) != 31:
        raise ValueError("Expected 31 runtime files")
    for parent in {p for path in files for p in path.parents[:-1]}:
        _check_directory(_ROOT / parent)
    sources = {path: _regular_file(_ROOT / path) for path in files}
    (work / "infra").mkdir()
    for name in ("package_runtime.py", "runtime-files.txt", "template.yaml"):
        (work / "infra" / name).write_bytes(_regular_file(_ROOT / "infra" / name))
    for path, content in sources.items():
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_bytes(content)
    _report(_run(work, sys.executable, "-IBS", "infra/package_runtime.py"))
    _verify_tree(work / "infra/build/runtime", sources)
    _report(_run(work, "sam", "validate", "--lint", "-t", "infra/template.yaml"))
    _run(work, "sam", "build", "--no-cached", "-t", "infra/template.yaml", *_PARAMS)
    _verify_tree(work / _BUILD / _FUNCTION, sources)
    _report("Clean SAM build matches all 31 packaged files byte for byte")


@dataclass(frozen=True)
class _Case:
    name: str
    body: str | None = None
    status: int = 200
    code: str | None = None
    media: str = "application/json"

    def event(self) -> dict:
        """Build a synthetic HTTP API v2 event for the same request sent over HTTP."""
        method, path = ("GET", "/health") if self.body is None else ("POST", _PATH)
        route = f"{method} {path}"
        headers = {"origin": _ORIGIN}
        if self.body is not None:
            headers["content-type"] = self.media
        event = {
            "version": "2.0",
            "routeKey": route,
            "rawPath": path,
            "rawQueryString": "",
            "headers": headers,
            "isBase64Encoded": False,
            "requestContext": {
                "requestId": f"local-{self.name}",
                "routeKey": route,
                "http": {"method": method, "path": path, "protocol": "HTTP/1.1"},
            },
        }
        if self.body is not None:
            event["body"] = self.body
        return event


def _cases() -> list[_Case]:
    from backend.application.simulation import SCENARIOS

    if len(SCENARIOS) != 16 or len(set(SCENARIOS)) != 16:
        raise ValueError("Expected 16 simulation scenarios")
    live = {
        "mode": "live",
        "incoming_train": "00101",
        "incoming_boarding_station": "aaaa",
        "incoming_boarding_date": "2026-01-09",
        "transfer_station": "bbbb",
        "onward_train": "00202",
        "onward_boarding_date": "2026-01-10",
        "destination_station": "cccc",
    }
    return [
        _Case("health"),
        *(_Case(name, json.dumps({"mode": "simulation", "scenario": name})) for name in SCENARIOS),
        _Case("live", json.dumps(live), 503, "LIVE_DISABLED"),
        _Case("malformed", "{", 400, "INVALID_JSON"),
        _Case("duplicate", '{"mode":"live","mode":"simulation"}', 400, "INVALID_JSON"),
        _Case("override", '{"mode":"simulation","transfer_minutes":1}', 400, "UNKNOWN_FIELD"),
        _Case("oversize", " " * 8193, 413, "REQUEST_TOO_LARGE"),
        _Case("media", "{}", 415, "UNSUPPORTED_MEDIA_TYPE", "text/plain"),
        _Case("unknown", '{"mode":"simulation","scenario":"bad"}', 422, "UNKNOWN_SCENARIO"),
        _Case("invalid", '{"mode":"live"}', 422, "VALIDATION_ERROR"),
    ]


def _object(raw: str) -> dict:
    def unique(pairs: list[tuple[str, object]]) -> dict:
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return data

    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    json.dumps(data, allow_nan=False, ensure_ascii=False).encode()
    return data


def _proxy(raw: str) -> dict:
    response = _object(raw)
    if (
        set(response) != {"statusCode", "headers", "body", "isBase64Encoded"}
        or type(response["statusCode"]) is not int
        or not isinstance(response["body"], str)
        or response["isBase64Encoded"] is not False
        or response["headers"] != {"Content-Type": "application/json", "Cache-Control": "no-store"}
    ):
        raise ValueError(f"Invalid Lambda proxy response ({response.get('errorType', 'envelope')})")
    return response


def _check(case: _Case, status: int, raw: str, *, http: bool = False) -> dict:
    from backend.adapters.handlers.http_api import handler

    if status != case.status:
        raise ValueError(f"{case.name}: HTTP {status}, expected {case.status}")
    data = _object(raw)
    event = case.event()
    outcome = case.code or "OK"
    if case.body is None:
        if data != {"status": "ok", "service": "fogbridge", "api_version": "v1"}:
            raise ValueError("Unexpected health document")
    else:
        payload = data.get("error") if case.code else data
        if not isinstance(payload, dict) or (case.code and payload.get("code") != case.code):
            raise ValueError(f"{case.name}: expected {case.code}")
        request_id = payload.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError(f"{case.name}: missing request ID")
        if http:
            # SAM may reuse its synthetic gateway ID across warm requests.
            event["requestContext"]["requestId"] = request_id
        if case.code is None:
            if data.get("mode") != "simulation" or data.get("scenario") != case.name:
                raise ValueError(f"{case.name}: incorrect simulation identity")
    # Compare the entire public projection, preserving JSON types (including zero vs false).
    expected = _object(handler(event, None)["body"])
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"{case.name}: response differs from the offline handler")
    if case.body and not case.code:
        decision = data["connection"]
        outcome = (
            f"{decision['feasibility']} {decision['remaining_margin_minutes']} min "
            f"{data['recovery']['status']}"
        )
    _report(f"{'HTTP' if http else 'Lambda'} {case.name} {status} {outcome}")
    return data


def _invoke(work: Path, case: _Case) -> None:
    try:
        raw = _run(
            work,
            "sam",
            "local",
            "invoke",
            _FUNCTION,
            *_LOCAL,
            "--event",
            "-",
            timeout=420 if case.name == "health" else 60,
            event=case.event(),
        )
        response = _proxy(raw)
    except (ValueError, RuntimeError) as exc:
        raise RuntimeError(f"Invocation failed for {case.name}: {exc}") from exc
    _check(case, response["statusCode"], response["body"])


def _http(
    port: int, method: str, path: str, headers: dict, body: str | None = None
) -> tuple[int, dict, str]:
    with closing(HTTPConnection(_HOST, port, timeout=25)) as connection:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        # getheader joins duplicate fields, so duplicate singleton headers fail checks.
        headers = {key.lower(): response.getheader(key) for key in response.headers}
        return response.status, headers, response.read().decode()


def _preflight(port: int) -> None:
    for method, path in (("GET", "/health"), ("POST", _PATH)):
        for origin in (_ORIGIN, "https://other.invalid"):
            status, headers, _ = _http(
                port,
                "OPTIONS",
                path,
                {
                    "Origin": origin,
                    "Access-Control-Request-Method": method,
                    "Access-Control-Request-Headers": ", ".join(sorted(_CORS_HEADERS)),
                },
            )
            allowed = headers.get("access-control-allow-origin")
            _report(f"OPTIONS {path} {origin} HTTP {status}, allowed origin {allowed}")
            if (
                allowed not in (None, _ORIGIN)
                or headers.get("access-control-allow-credentials", "").lower() == "true"
            ):
                raise ValueError("Unexpected CORS permission")
            if origin != _ORIGIN:
                continue
            methods = headers.get("access-control-allow-methods", "").replace(" ", "").split(",")
            names = headers.get("access-control-allow-headers", "").split(",")
            if (
                status not in (200, 204)
                or allowed != origin
                or set(methods) - {"OPTIONS"} != {"GET", "POST"}
                or {name.strip().lower() for name in names} != _CORS_HEADERS
                or headers.get("access-control-max-age") != "300"
            ):
                raise ValueError("Unexpected dev preflight response")


def _exercise_api(port: int, cases: list[_Case]) -> None:
    _preflight(port)
    ids = set()
    seen = {}
    for case in [*cases, *reversed(cases)]:
        event = case.event()
        status, headers, raw = _http(
            port,
            event["requestContext"]["http"]["method"],
            event["rawPath"],
            event["headers"],
            case.body,
        )
        if (
            headers.get("content-type") != "application/json"
            or headers.get("cache-control") != "no-store"
            or headers.get("access-control-allow-origin") != _ORIGIN
        ):
            raise ValueError(f"{case.name}: HTTP {status}, incorrect response headers")
        data = _check(case, status, raw, http=True)
        if case.body is not None:
            ids.add(data.get("error", data).pop("request_id"))
        if seen.setdefault(case.name, data) != data:
            raise ValueError(f"{case.name}: repeated response changed")
    _report(f"Repeatability passed, {len(ids)} distinct SAM gateway request ID(s)")


def _check_port(port: int) -> None:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((_HOST, port))


@contextmanager
def _server(work: Path, port: int):
    _check_port(port)
    log = work / "api.log"
    command = [
        "sam",
        "local",
        "start-api",
        *_LOCAL,
        "--host",
        _HOST,
        "--port",
        str(port),
        "--warm-containers",
        "EAGER",
        "--no-watch",
    ]
    with (
        log.open("w") as output,
        subprocess.Popen(
            command, cwd=work, start_new_session=True, stdout=output, stderr=subprocess.STDOUT
        ) as process,
    ):
        try:
            deadline = time.monotonic() + 60
            while process.poll() is None and time.monotonic() < deadline:
                if f"Running on http://{_HOST}:{port}" in log.read_text():
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError(f"start-api failed or timed out\n{log.read_text()[-1500:]}")
            _report(f"Warm API ready at http://{_HOST}:{port}")
            yield
            if process.poll() is not None:
                raise RuntimeError(f"start-api exited unexpectedly\n{log.read_text()[-1500:]}")
        finally:
            _stop(process)


def _containers(work: Path) -> list[str]:
    # Scope even the fallback after interrupted SAM runs to this unique bind source.
    return _run(
        work,
        "docker",
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        f"volume={work / _BUILD / _FUNCTION}",
        timeout=15,
    ).splitlines()


def _cleanup(work: Path) -> None:
    for container in _containers(work):
        source = _run(
            work,
            "docker",
            "inspect",
            "--format",
            '{{range .Mounts}}{{if eq .Destination "/var/task"}}{{.Source}}{{end}}{{end}}',
            container,
            timeout=15,
        )
        if source != str(work / _BUILD / _FUNCTION):
            raise RuntimeError("Refusing cleanup of an unrecognized container")
        _run(work, "docker", "rm", "-f", container, timeout=15)
    if _containers(work):
        raise RuntimeError("SAM container still present after cleanup")


def _verify(work: Path, port: int, serve: bool) -> None:
    _check_port(port)
    _report(_run(work, "sam", "--version"))
    _report("Docker Engine " + _run(work, "docker", "version", "--format", "{{.Server.Version}}"))
    _build(work)
    cases = _cases()
    try:
        for case in cases[:1] if serve else cases:
            _invoke(work, case)
        with _server(work, port):
            containers = _containers(work)
            if len(containers) != 1:
                raise RuntimeError("Expected one warm container mounting the SAM build")
            _report(
                _run(
                    work,
                    "docker",
                    "inspect",
                    "--format",
                    "{{.Config.Image}} {{.Image}}",
                    containers[0],
                )
            )
            if serve:
                _report("Manual session only. Ctrl+C to stop, automatic shutdown in 5 minutes.")
                time.sleep(300)
            else:
                _exercise_api(port, cases)
                if _containers(work) != containers:
                    raise RuntimeError("Warm Lambda container changed during HTTP checks")
    finally:
        _cleanup(work)
    if not serve:
        _report("PASS: direct Lambda and repeated warm HTTP API checks, 16 scenarios each")


def main() -> None:
    """Run local verification only with explicit Docker opt-in and a local region argument."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--docker", required=True, action="store_true", help="allow local SAM containers"
    )
    parser.add_argument("--region", required=True, help="local SAM region for template resolution")
    parser.add_argument("--port", type=int, default=3100, help="loopback HTTP port")
    parser.add_argument(
        "--serve", action="store_true", help="manual session instead of verification"
    )
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Select a port from 1024 to 65535")
    if sys.version_info[:2] != (3, 12):
        parser.error("Use Python 3.12")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with TemporaryDirectory(prefix="fogbridge-sam-", dir="/tmp") as tmp:
            work = Path(tmp)
            env = _environment(work, args.region)
            os.environ.clear()
            os.environ.update(env)
            _verify(work, args.port, args.serve)
    except KeyboardInterrupt:
        sys.exit("Local session stopped")
    except (OSError, HTTPException, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Local verification failed: {exc}")


if __name__ == "__main__":
    sys.path.insert(0, str(_ROOT))
    main()
