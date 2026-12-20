"""Adversarial checks against real local release files, without extracting archives."""

import io
import json
import stat
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from .test_sam_release_packaging import _build, _cli, release, verify_release


def _replace(folder: Path, doc: dict) -> None:
    """Make the attacker's checksum file consistent with all three artifact bytes."""
    raw = release.encode(doc)
    (folder / "manifest.json").write_bytes(raw)
    (folder / "SHA256SUMS").write_bytes(
        release.checksums(
            (folder / "lambda.zip").read_bytes(),
            (folder / "template.json").read_bytes(),
            raw,
        )
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("missing", "missing"),
        ("missing-handler", "missing"),
        ("extra", "extra"),
        ("absolute", "unsafe"),
        ("traversal", "unsafe"),
        ("duplicate", "duplicate"),
        ("link", "metadata"),
        ("mode", "metadata"),
        ("timestamp", "metadata"),
        ("compressed", "metadata"),
        ("oversize", "uncompressed"),
        ("changed", "contents"),
    ],
)
def test_archive_mutation(tmp_path: Path, change: str, message: str) -> None:
    """Repack with valid CRCs, updating object identities and all untrusted hashes."""
    args = _build(tmp_path)
    path = args.release / "lambda.zip"
    with zipfile.ZipFile(path) as original:
        entries = [(entry, original.read(entry)) for entry in original.infolist()]
    info, data = entries[0]
    if change == "missing":
        entries.pop()
    elif change == "missing-handler":
        entries = [pair for pair in entries if not pair[0].filename.endswith("/http_api.py")]
    elif change in {"extra", "absolute", "traversal"}:
        name = {"extra": "backend/.env", "absolute": "/etc/file", "traversal": "../escape"}[change]
        entries.append((zipfile.ZipInfo(name), b"outside"))
    elif change == "link":
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
    elif change == "mode":
        info.external_attr = (stat.S_IFREG | 0o666) << 16
    elif change == "timestamp":
        info.date_time = (2026, 1, 1, 0, 0, 0)
    elif change == "compressed":
        info.compress_type = zipfile.ZIP_DEFLATED
    elif change == "oversize":
        entries[0] = info, b"x" * 250_000
    elif change == "changed":
        entries[0] = info, b"x" * len(data)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for member, content in entries:
            archive.writestr(member, content)
        if change == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate"):
                archive.writestr(info, data)
    raw = stream.getvalue()
    path.write_bytes(raw)
    doc = json.loads((args.release / "manifest.json").read_bytes())
    packaged = json.loads((args.release / "template.json").read_bytes())
    packaged["Resources"]["AssessmentFunction"]["Properties"]["CodeUri"] = release.code_uri(
        args, raw
    )
    template = release.encode(packaged)
    (args.release / "template.json").write_bytes(template)
    forged, _ = release.evidence(
        args, doc["source"], {i.filename: d for i, d in entries}, raw, template
    )
    _replace(args.release, forged)
    with pytest.raises(ValueError, match=message):
        verify_release.verify(args)
    assert not (tmp_path / "escape").exists()


def test_corruption_and_hidden_bytes(tmp_path: Path) -> None:
    """Check CRCs, local-only fields and trailing records independently of the directory."""
    args = _build(tmp_path)
    path = args.release / "lambda.zip"
    data = path.read_bytes()
    corrupted = bytearray(data)
    corrupted[30 + len("backend/__init__.py")] ^= 1
    path.write_bytes(corrupted)
    result = _cli(
        args, "verify_release.py", "--release", str(args.release), "--render-policy-for", "0" * 12
    )
    assert result.returncode != 0 and "CRC" in result.stderr
    assert not result.stdout and "Traceback" not in result.stderr
    for changed in (data + b"hidden", data[:10] + b"\x01" + data[11:]):
        path.write_bytes(changed)
        with pytest.raises(ValueError, match="canonical archive"):
            verify_release.verify(args)
    path.write_bytes(b"x" * (512 * 1024 + 1))
    with pytest.raises(ValueError, match="exceeds"):
        verify_release.verify(args)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("CodeUri", "s3://example-dev-artifacts/fogbridge/dev/code/latest.zip"),
        ("Handler", "backend.adapters.handlers.demo.handler"),
        ("MemorySize", 512),
        ("Layers", ["unexpected"]),
        ("FunctionUrlConfig", {"AuthType": "NONE"}),
        ("Events.Health.Properties.Auth", {"Authorizer": "NONE"}),
        (
            "Events.Additional",
            {"Type": "HttpApi", "Properties": {"Path": "/public", "Method": "GET"}},
        ),
        ("Events.Timer", {"Type": "Schedule"}),
        ("Resources.AssessmentRole", {"Type": "AWS::IAM::Role"}),
        ("Resources.Child", {"Type": "AWS::CloudFormation::Stack"}),
        ("Resources.Other", {"Type": "Custom::Other"}),
        ("Resources.FogBridgeHttpApi.Properties.Auth", {}),
        ("Resources.FogBridgeHttpApi.Properties.DefinitionBody.paths", {"/": {"get": {}}}),
        ("Parameters.LiveEnabled", {"Type": "String"}),
        ("Transform", ["AWS::Serverless-2016-10-31", "Other"]),
    ],
)
def test_forged_template_and_manifest(tmp_path: Path, field: str, value: object) -> None:
    """A self-consistent release cannot change the approved SAM resource semantics."""
    args = _build(tmp_path)
    path = args.release / "template.json"
    template = json.loads(path.read_bytes())
    node = (
        template
        if field.startswith(("Parameters.", "Resources.", "Transform"))
        else (template["Resources"]["AssessmentFunction"]["Properties"])
    )
    *parents, key = field.split(".")
    for parent in parents:
        node = node[parent]
    node[key] = value
    raw = release.encode(template)
    path.write_bytes(raw)
    source, files, _ = release.inputs(args)
    forged, _ = release.evidence(
        args, source, files, (args.release / "lambda.zip").read_bytes(), raw
    )
    _replace(args.release, forged)
    with pytest.raises(ValueError, match="SAM|Lambda|CodeUri|route|AWS_IAM"):
        verify_release.verify(args)


def test_manifest_and_external_trust(tmp_path: Path) -> None:
    """Check types, provenance, per-file hashes, keys and declarations even after resealing."""
    args = _build(tmp_path)
    path = args.release / "manifest.json"
    raw = path.read_bytes()
    for key, value in (
        ("schema_version", True),
        ("simulation_only", 1),
        ("authorization", "NONE"),
        ("zip.key", "fogbridge/dev/code/latest.zip"),
        ("zip.sha256", "../bad"),
        ("template.url", "https://other.invalid"),
        ("template.sha256", "b" * 64),
        ("change_set_name", "fogbridge-dev-other"),
        ("source.mode", "reviewed"),
        ("runtime.files", {}),
        ("unexpected", "extra"),
    ):
        doc = json.loads(raw)
        parent, _, field = key.rpartition(".")
        (doc[parent] if parent else doc)[field] = value
        _replace(args.release, doc)
        with pytest.raises(ValueError, match="manifest"):
            verify_release.verify(args)
    args.manifest_sha256 = release.digest(raw)
    with pytest.raises(ValueError, match="trusted manifest"):
        verify_release.verify(args)
    args.manifest_sha256 = "A" * 64
    with pytest.raises(ValueError, match="lowercase"):
        verify_release.verify(args)


def test_ambiguous_or_partial_evidence(tmp_path: Path) -> None:
    """Never follow a release link, accept duplicate keys or ignore an extra file."""
    args = _build(tmp_path)
    for name in ("template.json", "manifest.json"):
        path = args.release / name
        raw = path.read_bytes()
        path.write_bytes(b'{"nested":{"x":1,"x":2},' + raw[1:])
        with pytest.raises(ValueError, match="duplicate JSON"):
            verify_release.verify(args)
        path.write_bytes(raw)
    sums = args.release / "SHA256SUMS"
    extra = args.release / "extra"
    extra.touch()
    with pytest.raises(ValueError, match="extra"):
        verify_release.verify(args)
    extra.rename(tmp_path / "outside")
    sums.rename(tmp_path / "original")
    sums.symlink_to(tmp_path / "original")
    with pytest.raises(ValueError, match="links"):
        verify_release.verify(args)
    sums.rename(tmp_path / "link")
    sums.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA256SUMS"):
        verify_release.verify(args)


def test_policy_drift_blocks_verification(tmp_path: Path) -> None:
    """A changed grant must fail before any policy output can be used."""
    args = _build(tmp_path)
    renderer = release.deployment_policy
    path = tmp_path / "unapproved.json"
    path.write_text(renderer._POLICY.read_text().replace("s3:GetObject", "s3:PutObject"))
    with (
        patch.object(renderer, "_POLICY", path),
        pytest.raises(ValueError, match="unapproved grant"),
    ):
        verify_release.verify(args)


def test_independent_selection_and_conflicting_cli_values(tmp_path: Path) -> None:
    """Reject a valid release for a different approved bucket and repeated trust inputs."""
    args = _build(tmp_path)
    expected = release.digest((args.release / "manifest.json").read_bytes())
    result = _cli(
        args,
        "verify_release.py",
        "--release",
        str(args.release),
        "--manifest-sha256",
        "0" * 64,
        "--manifest-sha256",
        expected,
    )
    assert result.returncode == 2 and "only once" in result.stderr and not result.stdout
    args.bucket = "other-dev-artifacts"
    with pytest.raises(ValueError, match="CodeUri"):
        verify_release.verify(args)
