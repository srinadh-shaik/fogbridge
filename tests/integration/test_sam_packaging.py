"""Offline tests of the Lambda source package using disposable project trees."""

import base64
import json
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.adapters.handlers.http_api import handler
from backend.application.simulation import SCENARIOS

from .test_http_api import LIVE, _check, _event

_ROOT = Path(__file__).resolve().parents[2]
_OUTPUT = Path("infra/build/runtime")
_MANIFEST = Path("infra/runtime-files.txt")
_SCRIPT = Path("infra/package_runtime.py")
_HANDLER = Path("backend/adapters/handlers/http_api.py")


def _project(tmp_path: Path) -> Path:
    """Copy only reviewed sources into a separate project, never write to the checkout."""
    root = tmp_path / "project"
    for path in (_MANIFEST, _SCRIPT, *_expected_files()):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_ROOT / path, root / path)
    return root


def _expected_files() -> set[Path]:
    modules = {
        "backend": "__init__",
        "backend/adapters": (
            "__init__ api_errors assessment_live assessment_rail assessment_request "
            "assessment_response execution historical_store open_meteo provider_http "
            "quota rail_alerts rail_client railradar"
        ),
        "backend/adapters/handlers": "__init__ http_api",
        "backend/application": "__init__ assessment reconciliation simulation",
        "backend/domain": (
            "__init__ alternatives assessment disruptions historical models recovery risk "
            "timetable weather"
        ),
    }
    return {
        Path(folder, name + ".py") for folder, names in modules.items() for name in names.split()
    }


def _build(root: Path, *args: str, error: str | None = None) -> str:
    result = subprocess.run(
        [sys.executable, "-IBS", root / _SCRIPT, *args],
        cwd=root.parent,
        env={},
        capture_output=True,
        text=True,
        timeout=10,
    )
    if error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0 and error in result.stderr, result
        assert "Traceback" not in result.stderr
    return result.stdout


def _snapshot(runtime: Path) -> dict:
    return {
        path.relative_to(runtime): (
            path.stat().st_mode,
            path.stat().st_mtime_ns,
            path.read_bytes() if path.is_file() else None,
        )
        for path in runtime.rglob("*")
    }


def test_exact_manifest_and_package(tmp_path: Path) -> None:
    """Only expected Python files can enter the package, with their original contents."""
    expected = _expected_files()
    assert (_ROOT / _MANIFEST).read_text().splitlines() == sorted(p.as_posix() for p in expected)
    root = _project(tmp_path)
    for extra in (
        "backend/adapters/check_rail.py",
        "backend/adapters/build_historical.py",
        "backend/adapters/handlers/demo.py",
        "backend/domain/__pycache__/models.pyc",
        "backend/notes.md",
        "fixtures/services.json",
        "research/history.parquet",
        "web/app.ts",
        "tests/test_app.py",
        ".cache/data",
        ".aws-sam/build/extra",
    ):
        (root / extra).parent.mkdir(parents=True, exist_ok=True)
        (root / extra).touch()
    assert "infra/build/runtime" in _build(root, "--help")
    assert not (root / _OUTPUT).exists()
    size = sum((root / path).stat().st_size for path in expected)
    assert f"31 files ({size} bytes)" in _build(root)
    runtime = root / _OUTPUT
    assert {p.relative_to(runtime) for p in runtime.rglob("*") if p.is_file()} == expected
    for path in expected:
        assert (runtime / path).read_bytes() == (_ROOT / path).read_bytes()


def test_repeat_build_removes_only_obsolete_runtime_files(tmp_path: Path) -> None:
    """Rebuilds produce identical bytes, paths, permissions and timestamps."""
    root = _project(tmp_path)
    report = _build(root)
    runtime = root / _OUTPUT
    original = _snapshot(runtime)
    sibling = runtime.parent / "other-build"
    sibling.mkdir()
    (sibling / "keep").write_text("untouched")
    (runtime / "obsolete").mkdir()
    (runtime / "obsolete/stale.py").touch()
    (runtime / _HANDLER).write_bytes(b"stale")
    (root / _HANDLER).touch()
    assert _build(root) == report
    assert _snapshot(runtime) == original
    assert (sibling / "keep").read_text() == "untouched"
    assert set(runtime.parent.iterdir()) == {runtime, sibling}


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("backend/__init__.py", "Duplicate"),
        ("/backend/domain/models.py", "Invalid"),
        ("C:/backend/models.py", "Invalid"),
        ("backend/../infra/package_runtime.py", "Invalid"),
        ("backend//domain/models.py", "Invalid"),
        ("backend/./domain/models.py", "Invalid"),
        ("backend/domain/models.py ", "Invalid"),
        ("backend/DOMAIN/models.py", "Invalid"),
        ("backend\\domain\\models.py", "Invalid"),
        ("backend/.env", "Invalid"),
        ("tests/extra.py", "Invalid"),
        ("backend/domain/*.py", "Invalid"),
        ("backend/extra.py\vbackend/more.py", "Invalid"),
        ("backend/domain.py", "Ambiguous"),
        ("", "Invalid"),
    ],
)
def test_invalid_manifest(tmp_path: Path, entry: str, message: str) -> None:
    """Reject malformed paths before looking up any source."""
    root = _project(tmp_path)
    manifest = root / _MANIFEST
    entries = sorted([*manifest.read_text().splitlines(), entry])
    manifest.write_text("\n".join(entries) + "\n")
    _build(root, error=message)
    assert not (root / _OUTPUT).exists()


@pytest.mark.parametrize("missing", [_HANDLER, Path("backend/domain/__init__.py")])
def test_missing_manifest_entry(tmp_path: Path, missing: Path) -> None:
    """Require the native entry point and explicit package initializers."""
    root = _project(tmp_path)
    manifest = root / _MANIFEST
    manifest.write_text(manifest.read_text().replace(f"{missing.as_posix()}\n", ""))
    _build(root, error="Missing")


def test_unsorted_manifest(tmp_path: Path) -> None:
    """Manifest order is stable and reviewable."""
    root = _project(tmp_path)
    manifest = root / _MANIFEST
    manifest.write_text("\n".join(reversed(manifest.read_text().splitlines())))
    _build(root, error="sorted")


@pytest.mark.parametrize("directory", [False, True])
def test_missing_or_nonregular_source(tmp_path: Path, directory: bool) -> None:
    """A missing or invalid input leaves the last complete build in place."""
    root = _project(tmp_path)
    _build(root)
    original = _snapshot(root / _OUTPUT)
    source = root / "backend/domain/risk.py"
    source.unlink()
    if directory:
        source.mkdir()
    _build(root, error="regular file")
    assert _snapshot(root / _OUTPUT) == original


@pytest.mark.parametrize(
    "path",
    [
        _SCRIPT,
        _MANIFEST,
        Path("infra"),
        Path("backend"),
        Path("backend/adapters/handlers"),
        _HANDLER,
        _OUTPUT.parent,
        _OUTPUT,
        _OUTPUT / "backend/domain",
        _OUTPUT / _HANDLER,
    ],
)
def test_symlinks_are_rejected(tmp_path: Path, path: Path) -> None:
    """Never follow a link to a valid file or directory during rebuild."""
    root = _project(tmp_path)
    _build(root)
    target = tmp_path / "outside"
    (root / path).rename(target)
    (root / path).symlink_to(target)
    before = _snapshot(target) if target.is_dir() else target.read_bytes()
    _build(root, error="symlink")
    assert (root / path).is_symlink()
    assert (_snapshot(target) if target.is_dir() else target.read_bytes()) == before


def test_unsafe_output(tmp_path: Path) -> None:
    """No CLI output override, dangling link, file or unrelated tree is accepted."""
    root = _project(tmp_path)
    runtime = root / _OUTPUT
    _build(root, "--output", str(root / "backend"), error="unrecognized arguments")
    assert (root / _HANDLER).is_file()
    runtime.parent.mkdir()
    runtime.symlink_to(tmp_path / "missing")
    _build(root, error="symlink")
    assert not (tmp_path / "missing").exists()
    runtime.unlink()
    runtime.write_text("keep")
    _build(root, error="Unsafe directory")
    assert runtime.read_text() == "keep"
    runtime.unlink()
    runtime.mkdir()
    (runtime / "keep").write_text("original")
    _build(root, error="unrecognized directory")
    assert (runtime / "keep").read_text() == "original"


@pytest.mark.parametrize("fault", ["write", "content", "extra", "publish", "rollback"])
def test_failed_build_cleanup(tmp_path: Path, fault: str) -> None:
    """Inject copy, integrity and publication failures into a temporary script copy."""
    root = _project(tmp_path)
    _build(root)
    runtime = root / _OUTPUT
    before = _snapshot(runtime)
    (root / _HANDLER).write_bytes(b"replacement")
    package = runpy.run_path(str(root / _SCRIPT))["package_runtime"]
    write = Path.write_bytes
    rename = Path.rename

    def fail_write(path: Path, data: bytes) -> int:
        if path.name == "http_api.py":
            if fault == "write":
                raise OSError("injected write failure")
            if fault == "content":
                data = b"x" * len(data)
            if fault == "extra":
                (path.parent / "unexpected.py").touch()
        return write(path, data)

    def fail_publish(path: Path, target: Path) -> Path:
        if fault == "rollback" or (fault == "publish" and path.name == "new"):
            if path != runtime:
                raise OSError("injected rename failure")
        return rename(path, target)

    with (
        patch.object(Path, "write_bytes", fail_write),
        patch.object(Path, "rename", fail_publish),
        pytest.raises((OSError, ValueError), match="injected|differs"),
    ):
        package()
    if fault == "rollback":
        assert not runtime.exists()
        (backup,) = runtime.parent.glob(".runtime-*/previous")
        assert _snapshot(backup) == before
        return
    assert _snapshot(runtime) == before
    assert list(runtime.parent.iterdir()) == [runtime]


def test_failed_first_build_has_no_partial_runtime(tmp_path: Path) -> None:
    """An incomplete initial copy never becomes the final package."""
    root = _project(tmp_path)
    package = runpy.run_path(str(root / _SCRIPT))["package_runtime"]
    with patch.object(Path, "write_bytes", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            package()
    assert not list((root / _OUTPUT).parent.iterdir())


# -I removes the working directory and PYTHONPATH. -S excludes site packages,
# including editable installs. -B keeps the generated package bytecode-free.
_PROBE = """
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

blocked = []
def offline(event, args):
    if event.startswith("socket.") or (event == "open" and str(args[0]).endswith(".json")):
        blocked.append(event)
        raise AssertionError(event)

sys.addaudithook(offline)
runtime = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(runtime))
from backend.adapters.handlers.http_api import handler

assert ZoneInfo("Asia/Kolkata").key == "Asia/Kolkata"
responses = [handler(event, None) for event in json.load(sys.stdin)]
origins = []
for name, module in sys.modules.items():
    if name == "backend" or name.startswith("backend."):
        source = Path(module.__file__).resolve(strict=True)
        origins.append(source.relative_to(runtime).as_posix())
assert not blocked, blocked
json.dump([sorted(origins), responses], sys.stdout, allow_nan=False)
"""


def _invoke(runtime: Path, events: list[dict], *, error: str | None = None) -> list[dict]:
    result = subprocess.run(
        [sys.executable, "-IBS", "-c", _PROBE, runtime],
        cwd=runtime.parent,
        env={},
        input=json.dumps(events, allow_nan=False),
        capture_output=True,
        text=True,
        timeout=10,
    )
    if error:
        assert result.returncode != 0 and error in result.stderr, result
        return []
    assert result.returncode == 0, result.stderr
    origins, responses = json.loads(result.stdout)
    assert origins == sorted(path.as_posix() for path in _expected_files())
    assert not list(runtime.rglob("*.pyc"))
    return responses


def test_isolated_health_and_errors(tmp_path: Path) -> None:
    """Verify proxy semantics, strict validation and disabled live execution without credentials."""
    root = _project(tmp_path)
    _build(root)
    live = _event(body=json.dumps(LIVE))
    live["headers"]["X-Live-Enabled"] = "true"
    cases = [
        (_event("GET", "/health", headers={}), 200, None),
        (live, 503, "LIVE_DISABLED"),
        (_event(body='{"mode":"live"}'), 422, "VALIDATION_ERROR"),
        (_event(body=json.dumps(LIVE | {"transfer_minutes": True})), 422, "VALIDATION_ERROR"),
        (_event(body='{"mode":"simulation","scenario":"bad"}'), 422, "UNKNOWN_SCENARIO"),
        (_event(body='{"mode":"simulation","live":true}'), 400, "UNKNOWN_FIELD"),
        (_event(body='{"mode":"live","mode":"simulation"}'), 400, "INVALID_JSON"),
        (_event(body='{"mode":NaN}'), 400, "INVALID_JSON"),
        (_event(body=" " * 8193), 413, "REQUEST_TOO_LARGE"),
        (_event(headers={"content-type": "text/plain"}), 415, "UNSUPPORTED_MEDIA_TYPE"),
        (_event(rawQueryString="x=1"), 400, "INVALID_REQUEST"),
    ]
    responses = _invoke(root / _OUTPUT, [event for event, _, _ in cases])
    for response, (event, status, code) in zip(responses, cases, strict=True):
        assert response == handler(event, None)
        body = _check(response, status, code)
        if code:
            assert body["error"]["request_id"] == "gateway_1="
        else:
            assert body == {"status": "ok", "service": "fogbridge", "api_version": "v1"}


def test_isolated_simulations(tmp_path: Path) -> None:
    """Exercise the full passenger projection twice in one network-blocked interpreter."""
    expected = {
        "comfortable": ("COMFORTABLE", 80, "NOT_NEEDED"),
        "tight": ("TIGHT", 10, "OPTIONS_FOUND"),
        "zero-margin": ("ZERO_MARGIN", 0, "OPTIONS_FOUND"),
        "missed-connection": ("PROJECTED_INFEASIBLE", -10, "OPTIONS_FOUND"),
        "delayed-onward": ("WATCH", 20, "NOT_NEEDED"),
        "severe-fog": ("COMFORTABLE", 80, "NOT_NEEDED"),
        "cancelled-onward": ("OPERATIONALLY_BLOCKED", 80, "OPTIONS_FOUND"),
        "partial-cancellation": ("VERIFICATION_REQUIRED", 80, "OPTIONS_FOUND"),
        "diverted-alternative": ("PROJECTED_INFEASIBLE", -10, "OPTIONS_FOUND"),
        "weather-unavailable": ("COMFORTABLE", 80, "NOT_NEEDED"),
        "history-unavailable": ("COMFORTABLE", 80, "NOT_NEEDED"),
        "stale-live": ("VERIFICATION_REQUIRED", 80, "VERIFY_OPTIONS"),
        "overnight-recovery": ("PROJECTED_INFEASIBLE", -740, "OPTIONS_FOUND"),
        "no-alternatives": ("PROJECTED_INFEASIBLE", -10, "NO_ELIGIBLE_ALTERNATIVES"),
        "winter-disruption": ("VERIFICATION_REQUIRED", -10, "OPTIONS_FOUND"),
        "cancelled-incoming": ("OPERATIONALLY_BLOCKED", 80, "REPLAN_FROM_ORIGIN"),
    }
    assert len(SCENARIOS) == 16 and set(SCENARIOS) == expected.keys()
    root = _project(tmp_path)
    _build(root)
    events = [
        _event(body=json.dumps({"mode": "simulation", "scenario": name}), request_id=request_id)
        for request_id in ("first", "second")
        for name in SCENARIOS
    ]
    for event in events[len(SCENARIOS) :]:
        event["body"] = base64.b64encode(event["body"].encode()).decode("ascii")
        event["isBase64Encoded"] = True
    responses = _invoke(root / _OUTPUT, events)
    assert responses == [handler(event, None) for event in events]
    for name, first, second in zip(SCENARIOS, responses[:16], responses[16:], strict=True):
        body = _check(first)
        assert body["request_id"] == "first"
        assert _check(second) == body | {"request_id": "second"}
        assert body["mode"] == "simulation" and body["scenario"] == name
        assert body["api_version"] == "v1"
        assert body["observed_at"] == "2026-01-10T08:00:00+05:30"
        assert body["weather"]["simulated"] and body["historical"]["simulated"]
        assert "Simulation only" in body["warnings"][0]
        assert "provider_usage" not in body
        assert (
            body["connection"]["feasibility"],
            body["connection"]["remaining_margin_minutes"],
            body["recovery"]["status"],
        ) == expected[name]


@pytest.mark.parametrize("dependency", ["adapters/rail_client", "domain/timetable"])
def test_absent_dependency_cannot_fall_back_to_checkout(tmp_path: Path, dependency: str) -> None:
    """Even unused live and fixture adapters must import from the artifact."""
    root = _project(tmp_path)
    _build(root)
    runtime = root / _OUTPUT
    (runtime / f"backend/{dependency}.py").unlink()
    _invoke(runtime, [_event()], error=f"No module named 'backend.{dependency.replace('/', '.')}'")


def test_offline_guard_records_even_caught_attempts(tmp_path: Path) -> None:
    """A swallowed socket exception must still fail the isolated verification."""
    root = _project(tmp_path)
    _build(root)
    runtime = root / _OUTPUT
    (runtime / "backend/__init__.py").write_text(
        "import socket\ntry:\n    socket.socket()\nexcept AssertionError:\n    pass\n"
    )
    _invoke(runtime, [_event()], error="AssertionError: ['socket.__new__']")
