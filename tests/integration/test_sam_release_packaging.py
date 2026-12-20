"""Build local releases without AWS, SAM, Docker, staging or modifying a checkout."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from .test_sam_packaging import _HANDLER, _ROOT, _expected_files

with patch.object(sys, "path", [str(_ROOT), *sys.path]):
    from infra import package_release, release, verify_release


def _args(tmp_path: Path) -> argparse.Namespace:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=_ROOT).decode().strip()
    return argparse.Namespace(
        commit=commit,
        region="ap-south-1",
        stack="fogbridge-dev",
        prefix="fogbridge/dev/",
        bucket="example-dev-artifacts",
        development=True,
        output=tmp_path / "release",
        release=tmp_path / "release",
        manifest_sha256=None,
        render_policy_for=None,
    )


def _build(tmp_path: Path) -> argparse.Namespace:
    args = _args(tmp_path)
    package_release.package(args)
    return args


def _cli(args: argparse.Namespace, script: str, *options: str) -> subprocess.CompletedProcess:
    flags = [
        flag
        for k in ("commit", "region", "stack", "prefix", "bucket")
        for flag in ("--" + k, getattr(args, k))
    ]
    if args.development:
        flags.append("--development")
    return subprocess.run(
        [sys.executable, "-IBS", _ROOT / "infra" / script, *flags, *options],
        env={},
        cwd=args.output.parent,
        text=True,
        capture_output=True,
        timeout=15,
    )


def test_independent_builds_and_policy_cli(tmp_path: Path) -> None:
    """Reproduce all four files and bind policy output to the final bytes."""
    args = _args(tmp_path)
    outputs = [tmp_path / name for name in ("first", "second")]
    for folder in outputs:
        build = _cli(args, "package_release.py", "--output", str(folder))
        assert build.returncode == 0 and "DEVELOPMENT ONLY" in build.stdout, build.stderr
        check = _cli(args, "verify_release.py", "--release", str(folder))
        assert check.returncode == 0 and "DEVELOPMENT ONLY" in check.stdout, check.stderr
    first, second = outputs
    for name in ("lambda.zip", "template.json", "manifest.json", "SHA256SUMS"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    manifest = (first / "manifest.json").read_bytes()
    record = json.loads(manifest)
    assert record["source"]["base_commit"] == args.commit
    assert record["source"]["mode"] == "development" and record["source"]["reviewed_commit"] is None
    assert record["source"]["dirty"] == bool(release._git("status", "--porcelain"))
    assert record["runtime"]["file_count"] == 31 and record["runtime"]["bytes"] == 192522
    assert (
        record["runtime"]["aggregate_sha256"]
        == "e217a0ce028a16acb6cec3c3398c4518df097f829a14d3cc87b7c0e034ce5f45"
    )
    assert (
        record["runtime"]["allowlist_sha256"]
        == hashlib.sha256((_ROOT / "infra/runtime-files.txt").read_bytes()).hexdigest()
    )
    z = hashlib.sha256((first / "lambda.zip").read_bytes()).hexdigest()
    t = hashlib.sha256((first / "template.json").read_bytes()).hexdigest()
    m = hashlib.sha256(manifest).hexdigest()
    assert (
        first / "SHA256SUMS"
    ).read_text() == f"{z}  lambda.zip\n{t}  template.json\n{m}  manifest.json\n"
    assert z == record["zip"]["sha256"] != record["runtime"]["aggregate_sha256"]
    assert t == record["template"]["sha256"]
    original = json.loads((_ROOT / "infra/template.yaml").read_bytes())
    original["Resources"]["AssessmentFunction"]["Properties"]["CodeUri"] = (
        f"s3://example-dev-artifacts/fogbridge/dev/code/{z}.zip"
    )
    assert (first / "template.json").read_bytes() == (
        json.dumps(original, indent=2, sort_keys=True) + "\n"
    ).encode()
    account = "1" * 12
    result = _cli(
        args,
        "verify_release.py",
        "--release",
        str(first),
        "--manifest-sha256",
        m,
        "--render-policy-for",
        account,
    )
    assert result.returncode == 0, result.stderr
    grants = {s["Sid"]: s for s in json.loads(result.stdout)["Statement"]}
    assert {s["Action"] for s in grants.values()} == {
        "s3:GetObject",
        "cloudformation:CreateChangeSet",
        "cloudformation:DescribeChangeSet",
        "cloudformation:DescribeStacks",
        "iam:PassRole",
    }
    assert (
        grants["ReadPublishedArtifacts"]["Resource"]
        == [
            f"arn:aws:s3:::example-dev-artifacts/fogbridge/dev/templates/{t}.json",
            f"arn:aws:s3:::example-dev-artifacts/fogbridge/dev/code/{z}.zip",
        ]
        == [record["template"]["arn"], record["zip"]["arn"]]
    )
    prepare = grants["PrepareReviewedTemplate"]
    assert (
        prepare["Resource"] == f"arn:aws:cloudformation:ap-south-1:{account}:stack/fogbridge-dev/*"
    )
    assert (
        prepare["Condition"]["ArnEquals"]["cloudformation:RoleArn"]
        == (grants["PassCloudFormationRole"]["Resource"])
        == f"arn:aws:iam::{account}:role/FogBridge-Dev-CloudFormationExecution"
    )
    conditions = prepare["Condition"]["StringEquals"]
    assert (
        conditions["cloudformation:ChangeSetName"]
        == record["change_set_name"]
        == f"fogbridge-dev-{t}"
    )
    assert (
        conditions["cloudformation:TemplateUrl"]
        == record["template"]["url"]
        == (
            f"https://example-dev-artifacts.s3.ap-south-1.amazonaws.com/fogbridge/dev/templates/{t}.json"
        )
    )


def test_source_order_timestamps_and_metadata(tmp_path: Path) -> None:
    """Recreate the sources in reverse order with changed mtimes and mode bits."""
    args = _build(tmp_path)
    expected = sorted(path.as_posix() for path in _expected_files())
    bundle = args.output / "lambda.zip"
    manifest = json.loads((args.output / "manifest.json").read_bytes())
    with zipfile.ZipFile(bundle) as archive:
        assert archive.namelist() == expected and not archive.comment
        for info in archive.infolist():
            assert info.date_time == (2000, 1, 1, 0, 0, 0)
            assert info.create_system == 3 and info.external_attr == (stat.S_IFREG | 0o644) << 16
            assert info.compress_type == zipfile.ZIP_STORED
            assert not (info.flag_bits or info.comment or info.extra)
            data = archive.read(info)
            assert data == (_ROOT / info.filename).read_bytes()
            assert hashlib.sha256(data).hexdigest() == manifest["runtime"]["files"][info.filename]
    changed = {}
    for i, name in enumerate(reversed(expected)):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((_ROOT / name).read_bytes())
        path.chmod(0o700)
        os.utime(path, (i, i))
        changed[name] = path.read_bytes()
    assert release.archive(changed) == bundle.read_bytes()


def test_zip_import_and_simulations(tmp_path: Path) -> None:
    """Run only a freshly built, verified ZIP through the standard handler interface."""
    args = _build(tmp_path)
    verify_release.verify(args)
    probe = """
import json, sys
def block(event, args):
    if event.startswith("socket."):
        raise AssertionError(event)
sys.addaudithook(block)
sys.path.insert(0, sys.argv[1])
from backend.adapters.handlers.http_api import handler
assert handler.__module__ + "." + handler.__name__ == "backend.adapters.handlers.http_api.handler"
json.dump([handler(event, None) for event in json.load(sys.stdin)], sys.stdout)
"""
    from infra.verify_local import _cases

    cases = _cases()[:18]
    result = subprocess.run(
        [sys.executable, "-IBS", "-c", probe, args.output / "lambda.zip"],
        cwd=tmp_path,
        env={},
        input=json.dumps([case.event() for case in cases]),
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    responses = json.loads(result.stdout)
    assert [r["statusCode"] for r in responses] == [200] * 17 + [503]
    assert [json.loads(r["body"])["scenario"] for r in responses[1:-1]] == [
        c.name for c in cases[1:-1]
    ]
    assert json.loads(responses[-1]["body"])["error"]["code"] == "LIVE_DISABLED"


def test_reviewed_revision_gate(tmp_path: Path) -> None:
    """Simulate Git's clean and dirty responses without creating a commit or index."""
    args = _args(tmp_path)
    args.development = False
    git = release._git
    dirty = True

    def local_git(*cmd: str, data: bytes = b"") -> bytes:
        if cmd[0] == "status":
            return b"?? infra/release.py\n" if dirty else b""
        if cmd[0] == "cat-file" and not args.development:
            assert b":infra/release.py\n" in data and b":infra/verify_release.py\n" in data
            blobs = [
                (_ROOT / row.split(":", 1)[1]).read_bytes() for row in data.decode().splitlines()
            ]
            return b"".join(f"id blob {len(blob)}\n".encode() + blob + b"\n" for blob in blobs)
        return git(*cmd, data=data)

    with patch.object(release, "_git", local_git):
        with pytest.raises(ValueError, match="clean checkout"):
            package_release.package(args)
        dirty = False
        args.manifest_sha256 = package_release.package(args)
        verify_release.verify(args)
        source = json.loads((args.output / "manifest.json").read_bytes())["source"]
        assert source["reviewed_commit"] == args.commit and source["dirty"] is False
        args.development = True
        with pytest.raises(ValueError, match="source"):
            verify_release.verify(args)
    with pytest.raises(ValueError, match="Git commit"):
        release._check_blobs(args.commit, {"infra/template.yaml": b"modified"})


def test_reject_changed_source_inputs(tmp_path: Path) -> None:
    """Dev mode permits uncommitted tooling only, never a different payload."""
    args = _args(tmp_path)
    read = release.package_runtime._regular_file
    manifest = _ROOT / "infra/runtime-files.txt"
    extra = sorted([*manifest.read_text().splitlines(), "backend/predictor.py"])
    for target, replacement, error in (
        (_ROOT / _HANDLER, b"changed", "simulation bytes"),
        (manifest, ("\n".join(extra) + "\n").encode(), "allowlist"),
        (_ROOT / "infra/template.yaml", b'{"Resources":{"a":1,"a":2}}', "duplicate"),
    ):
        with patch.object(
            release.package_runtime,
            "_regular_file",
            lambda p, target=target, replacement=replacement: (
                replacement if p == target else read(p)
            ),
        ):
            with pytest.raises(ValueError, match=error):
                package_release.package(args)
    assert not args.output.exists()


def test_reject_unapproved_inputs(tmp_path: Path) -> None:
    """Apply the renderer's own scope checks before creating any output."""
    for key, value in (
        ("stack", "fogbridge-demo"),
        ("region", "us-east-1"),
        ("prefix", "fogbridge/dev/../"),
        ("bucket", "bad.bucket"),
        ("bucket", "abc--x-s3"),
        ("commit", "0" * 40),
    ):
        args = _args(tmp_path)
        setattr(args, key, value)
        with pytest.raises(ValueError):
            package_release.package(args)
        assert not args.output.exists()


def test_output_protection_and_interruption(tmp_path: Path) -> None:
    """Never overwrite any existing file or directory, or validate a partial build."""
    args = _build(tmp_path)
    previous = {p.name: p.read_bytes() for p in args.output.iterdir()}
    link = tmp_path / "alias"
    link.symlink_to(tmp_path)
    for path in (_ROOT / "build", Path("relative"), link / "unsafe", tmp_path / ".." / "unsafe"):
        with pytest.raises(ValueError, match="absolute release path"):
            release.location(path)
    empty = tmp_path / "empty"
    empty.mkdir()
    for existing in (args.release, args.release / "manifest.json", empty):
        args.output = existing
        with pytest.raises(FileExistsError):
            package_release.package(args)
    assert previous == {p.name: p.read_bytes() for p in args.release.iterdir()}
    args.output = args.release = tmp_path / "interrupted"
    original = Path.open

    def fail(path: Path, *options, **kwargs):
        if path.name == "template.json":
            raise OSError("disk full")
        return original(path, *options, **kwargs)

    with patch.object(Path, "open", fail), pytest.raises(OSError, match="disk full"):
        package_release.package(args)
    assert not (args.output / "SHA256SUMS").exists()
    with pytest.raises(ValueError, match="incomplete"):
        verify_release.verify(args)
