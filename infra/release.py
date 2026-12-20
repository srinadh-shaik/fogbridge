"""Shared reviewed inputs, canonical encodings and offline release evidence."""

import argparse
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

from infra import package_runtime
from tests.integration import deployment_policy

ROOT = Path(__file__).resolve().parents[1]
HANDLER = "backend.adapters.handlers.http_api.handler"
# Review these pins alongside the SAM and isolated simulation tests before changing scope.
_ALLOWLIST = "745681b1c8fafcf5be7a7d437030ed4c3762a6dab4c8f7bb684245034a4776c0"
_RUNTIME = "e217a0ce028a16acb6cec3c3398c4518df097f829a14d3cc87b7c0e034ce5f45"
_TEMPLATE = "9fe4322773da90b3aa0e213acf9d40c39033da22741e355e8754e93571b23730"
_TOOLS = (
    "infra/package_runtime.py",
    "infra/package_release.py",
    "infra/verify_release.py",
    "infra/release.py",
    "tests/integration/__init__.py",
    "tests/integration/deployment_policy.py",
    "infra/FogBridgeDevDeploymentPreparationPolicy.json",
)
NAMES = ("lambda.zip", "template.json", "manifest.json", "SHA256SUMS")


def digest(data: bytes) -> str:
    """Hash the supplied bytes without newline or encoding conversion."""
    return hashlib.sha256(data).hexdigest()


def encode(doc: dict) -> bytes:
    """Use a single type-sensitive JSON representation throughout the release."""
    return (json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def decode(raw: bytes) -> dict:
    """Reject ambiguous JSON before looking up any field."""

    def unique(pairs: list[tuple[str, object]]) -> dict:
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON key")
        return obj

    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    encode(doc)  # Also reject non-finite numbers, including overflowing exponents.
    return doc


def _git(*args: str, data: bytes = b"") -> bytes:
    result = subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.fsmonitor=false", *args],
        cwd=ROOT,
        env={"PATH": os.environ.get("PATH", os.defpath), "GIT_ALLOW_PROTOCOL": ""},
        input=data,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise ValueError(f"local Git {args[0]} failed, check the checkout and local objects")
    return result.stdout


def _check_blobs(commit: str, files: dict[str, bytes]) -> None:
    # Verify raw bytes independently of status, clean filters and index flags.
    requests = "".join(f"{commit}:{name}\n" for name in files)
    stream = io.BytesIO(_git("cat-file", "--batch", data=requests.encode("ascii")))
    for name, content in files.items():
        header = stream.readline().split()
        if (
            len(header) != 3
            or header[1] != b"blob"
            or int(header[2]) != len(content)
            or stream.read(len(content) + 1) != content + b"\n"
        ):
            raise ValueError(f"{name} missing or differs from the selected Git commit")


def _aggregate(files: dict[str, bytes]) -> str:
    lines = "".join(f"{digest(files[p])}  infra/build/runtime/{p}\n" for p in sorted(files))
    return digest(lines.encode("ascii"))


def inputs(args: argparse.Namespace) -> tuple[dict, dict[str, bytes], dict]:
    """Read only the runtime packager's approved sources and record their provenance."""
    if sys.version_info[:2] != (3, 12):
        raise ValueError("use Python 3.12")
    if (
        not re.fullmatch("[0-9a-f]{40}", args.commit)
        or _git("rev-parse", "HEAD").strip() != args.commit.encode()
    ):
        raise ValueError("supply the full independently selected HEAD commit")
    if Path(os.fsdecode(_git("rev-parse", "--show-toplevel").rstrip(b"\n"))) != ROOT:
        raise ValueError("unexpected Git root")
    dirty = bool(
        _git("status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none")
    )
    if dirty and not args.development:
        raise ValueError("final release requires a clean checkout including untracked files")
    for directory in ("infra", "tests", "tests/integration"):
        package_runtime._check_directory(ROOT / directory)
    paths = package_runtime._manifest()
    for parent in sorted({p for path in paths for p in path.parents[:-1]}):
        package_runtime._check_directory(ROOT / parent)
    allowlist = package_runtime._regular_file(ROOT / "infra/runtime-files.txt")
    if digest(allowlist) != _ALLOWLIST:
        raise ValueError("runtime allowlist differs from reviewed scope")
    files = {p.as_posix(): package_runtime._regular_file(ROOT / p) for p in paths}
    if _aggregate(files) != _RUNTIME:
        raise ValueError("runtime differs from reviewed simulation bytes")
    raw = package_runtime._regular_file(ROOT / "infra/template.yaml")
    template = decode(raw)
    check_template(template, "build/runtime/")
    tools = {name: package_runtime._regular_file(ROOT / name) for name in _TOOLS}
    tracked = files | {"infra/template.yaml": raw, "infra/runtime-files.txt": allowlist}
    _check_blobs(args.commit, tracked if args.development else tracked | tools)
    source = {
        "base_commit": args.commit,
        "reviewed_commit": None if args.development else args.commit,
        "dirty": dirty,
        "mode": "development" if args.development else "reviewed",
        "tooling_sha256": {name: digest(content) for name, content in tools.items()},
    }
    return source, files, template


def check_template(doc: dict, uri: str) -> None:
    """Check IAM, route and Lambda boundaries, then pin every other semantic field."""
    try:
        resources = doc["Resources"]
        function = resources["AssessmentFunction"]["Properties"]
        api = resources["FogBridgeHttpApi"]["Properties"]
        auth = api["Auth"]
        if (
            auth["EnableIamAuthorizer"] is not True
            or auth["DefaultAuthorizer"] != "AWS_IAM"
            or api["DefinitionBody"]["paths"] != {}
        ):
            raise ValueError("expected unconditional AWS_IAM and no inline routes")
        events = function["Events"]
        if set(events) != {"Health", "Assessment"}:
            raise ValueError("unexpected Lambda events")
        for name, method, path in (
            ("Health", "GET", "/health"),
            ("Assessment", "POST", "/v1/assessments"),
        ):
            props = events[name]["Properties"]
            if "Auth" in props or (props["Method"], props["Path"]) != (method, path):
                raise ValueError(f"unexpected route or authorization override on {name}")
        if function["CodeUri"] != uri:
            raise ValueError("unexpected Lambda CodeUri")
        if (
            function["Handler"] != HANDLER
            or function["Runtime"] != "python3.12"
            or function["Architectures"] != ["x86_64"]
            or function["Role"] != {"Ref": "LambdaExecutionRoleArn"}
            or {"Environment", "Layers", "Policies", "FunctionUrlConfig"} & function.keys()
        ):
            raise ValueError("unexpected simulation Lambda configuration")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"invalid SAM structure or missing field: {exc}") from exc
    # Bind even nested intrinsics, tags, transforms, CORS and outputs independently
    # of whichever source document the verifier was given.
    function["CodeUri"] = "build/runtime/"
    try:
        if digest(encode(doc)) != _TEMPLATE:
            raise ValueError("SAM structure differs from the reviewed simulation template")
    finally:
        function["CodeUri"] = uri


def archive(files: dict[str, bytes]) -> bytes:
    """Encode sorted source files without inheriting timestamps, umask or compression."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as bundle:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_STORED
            bundle.writestr(info, files[name])
    return output.getvalue()


def code_uri(args: argparse.Namespace, bundle: bytes) -> str:
    """Bind the SAM input to the exact stored ZIP."""
    return f"s3://{args.bucket}/{args.prefix}code/{digest(bundle)}.zip"


def evidence(
    args: argparse.Namespace,
    source: dict,
    files: dict[str, bytes],
    bundle: bytes,
    template: bytes,
    account: str = "0" * 12,
) -> tuple[dict, str]:
    """Derive release identities and cross-check the existing preparation proposal."""
    z, t = digest(bundle), digest(template)
    policy = deployment_policy.render(
        account=account,
        bucket=args.bucket,
        region=args.region,
        prefix=args.prefix,
        stack=args.stack,
        template_sha256=t,
        zip_sha256=z,
    )
    grants = {s["Sid"]: s for s in decode(policy.encode())["Statement"]}
    code_key = f"{args.prefix}code/{z}.zip"
    template_key = f"{args.prefix}templates/{t}.json"
    url = f"https://{args.bucket}.s3.{args.region}.amazonaws.com/{template_key}"
    name = f"{args.stack}-{t}"
    template_arn, code_arn = grants["ReadPublishedArtifacts"]["Resource"]
    conditions = grants["PrepareReviewedTemplate"]["Condition"]["StringEquals"]
    if (
        not template_arn.endswith(f":{args.bucket}/{template_key}")
        or not code_arn.endswith(f":{args.bucket}/{code_key}")
        or conditions["cloudformation:TemplateUrl"] != url
        or conditions["cloudformation:ChangeSetName"] != name
    ):
        raise ValueError("deployment policy does not bind the expected release")
    return {
        "schema_version": 1,
        "source": source,
        "environment": "dev",
        "region": args.region,
        "stack": args.stack,
        "bucket": args.bucket,
        "prefix": args.prefix,
        "runtime": {
            "allowlist_sha256": _ALLOWLIST,
            "file_count": len(files),
            "bytes": sum(map(len, files.values())),
            "files": {p: digest(data) for p, data in files.items()},
            "aggregate_sha256": _aggregate(files),
        },
        "zip": {"sha256": z, "bytes": len(bundle), "key": code_key, "arn": code_arn},
        "template": {
            "sha256": t,
            "bytes": len(template),
            "key": template_key,
            "arn": template_arn,
            "url": url,
        },
        "change_set_name": name,
        "lambda": {
            "handler": HANDLER,
            "runtime": "python3.12",
            "architecture": "x86_64",
            "name": f"{args.stack}-assessment",
        },
        "simulation_only": True,
        "authorization": "AWS_IAM",
    }, policy


def checksums(bundle: bytes, template: bytes, manifest: bytes) -> bytes:
    """Keep the manifest digest outside the manifest."""
    pairs = zip(NAMES[:3], (bundle, template, manifest), strict=True)
    return "".join(f"{digest(data)}  {name}\n" for name, data in pairs).encode("ascii")


def location(path: Path) -> None:
    """Require an explicit external location under an existing non-symlink parent."""
    if (
        not path.is_absolute()
        or {"..", ".git", ".aws"}.intersection(path.parts)
        or path == ROOT
        or ROOT in path.parents
        or any(p.is_symlink() for p in (*reversed(path.parents), path))
        or path.resolve() != path
        or not path.parent.is_dir()
        or any((p / ".git").is_file() or (p / ".git/HEAD").is_file() for p in path.parents)
    ):
        raise ValueError(
            "use an absolute release path outside Git checkouts without symlinks, .aws or .."
        )


class _Once(argparse.Action):
    """Avoid ambiguous overrides of trusted values and destinations."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f"supply {option_string} only once")
        setattr(namespace, self.dest, values)


def parser(description: str) -> argparse.ArgumentParser:
    """Require explicit scope and source selection for both commands."""
    cli = argparse.ArgumentParser(description=description, allow_abbrev=False)
    cli.register("action", "once", _Once)
    for name in ("commit", "region", "stack", "prefix", "bucket"):
        cli.add_argument("--" + name, required=True, action="once")
    cli.add_argument("--development", action="store_true", help="unreviewed tooling, never publish")
    return cli
