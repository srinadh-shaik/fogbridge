"""Verify actual local release bytes against independently selected FogBridge sources."""

import argparse
import io
import re
import stat
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infra import release


def _read(path: Path, limit: int) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"expected a single regular file without links: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds {limit} bytes")
    return data


def _inspect(bundle: bytes, sources: dict[str, bytes]) -> dict[str, bytes]:
    # Reject before decompression. The exact reviewed sizes also bound cumulative reads.
    inspected = {}
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        entries = archive.infolist()
        names = [entry.orig_filename for entry in entries]
        if len(names) != len(set(names)):
            raise ValueError("duplicate ZIP entry")
        if names != sorted(sources):
            raise ValueError("unsafe, missing, extra or unordered ZIP paths")
        if archive.comment or sum(e.file_size for e in entries) > sum(map(len, sources.values())):
            raise ValueError("unexpected ZIP comment or excessive total uncompressed size")
        for entry in entries:
            name = entry.orig_filename
            expected = sources[name]
            if (
                entry.filename != name
                or entry.file_size != len(expected)
                or entry.compress_size != len(expected)
                or entry.compress_type != zipfile.ZIP_STORED
                or entry.flag_bits
                or entry.extra
                or entry.comment
                or entry.date_time != (2000, 1, 1, 0, 0, 0)
                or entry.create_system != 3
                or entry.external_attr != (stat.S_IFREG | 0o644) << 16
            ):
                raise ValueError(f"unsafe ZIP metadata or size for {name}")
            with archive.open(entry) as member:
                data = member.read(len(expected) + 1)
            if data != expected:
                raise ValueError(f"ZIP contents differ from reviewed source: {name}")
            inspected[name] = data
    # Catch local-only header changes, hidden records, padding and trailing bytes.
    if bundle != release.archive(sources):
        raise ValueError("ZIP bytes differ from canonical archive")
    return inspected


def verify(args: argparse.Namespace) -> tuple[str, str]:
    """Read bounded files, validate the payload, and reconstruct all manifest fields."""
    folder = args.release
    release.location(folder)
    if {p.name for p in folder.iterdir()} != set(release.NAMES):
        raise ValueError("incomplete release or extra files, expected " + ", ".join(release.NAMES))
    manifest = _read(folder / "manifest.json", 64 * 1024)
    actual = release.digest(manifest)
    trusted = args.manifest_sha256
    if trusted is not None:
        if not re.fullmatch("[0-9a-f]{64}", trusted):
            raise ValueError("expected lowercase manifest SHA-256 hex")
        if actual != trusted:
            raise ValueError("trusted manifest SHA-256 mismatch")
    doc = release.decode(manifest)
    if type(doc.get("schema_version")) is not int or doc["schema_version"] != 1:
        raise ValueError("unsupported manifest schema_version")
    source, sources, original = release.inputs(args)
    bundle = _read(folder / "lambda.zip", 512 * 1024)
    files = _inspect(bundle, sources)
    packaged = _read(folder / "template.json", 64 * 1024)
    template = release.decode(packaged)
    release.check_template(template, release.code_uri(args, bundle))
    if release.encode(template) != packaged:
        raise ValueError("noncanonical template.json encoding")
    template["Resources"]["AssessmentFunction"]["Properties"]["CodeUri"] = "build/runtime/"
    if release.encode(template) != release.encode(original):
        raise ValueError("packaged template changed fields other than CodeUri")

    expected, policy = release.evidence(
        args,
        source,
        files,
        bundle,
        packaged,
        account=args.render_policy_for if args.render_policy_for is not None else "0" * 12,
    )
    if manifest != release.encode(expected):
        different = [
            key
            for key in expected.keys() | doc.keys()
            if key not in doc
            or key not in expected
            or release.encode({key: doc[key]}) != release.encode({key: expected[key]})
        ]
        raise ValueError("manifest mismatch: " + (", ".join(sorted(different)) or "encoding"))
    if _read(folder / "SHA256SUMS", 1024) != release.checksums(bundle, packaged, manifest):
        raise ValueError("SHA256SUMS mismatch")
    return actual, policy


def main() -> None:
    """Report verification or emit just the validated preparation policy on stdout."""
    cli = release.parser(__doc__)
    cli.add_argument("--release", required=True, type=Path, action="once")
    cli.add_argument(
        "--manifest-sha256",
        action="once",
        help="additional digest from an independent trusted record",
    )
    cli.add_argument(
        "--render-policy-for", action="once", metavar="ACCOUNT", help="emit preparation JSON only"
    )
    args = cli.parse_args()
    try:
        digest, policy = verify(args)
    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
        struct.error,
        EOFError,
    ) as exc:
        cli.error(str(exc))
    if args.render_policy_for is not None:
        sys.stdout.write(policy)
    else:
        mode = "DEVELOPMENT ONLY" if args.development else "reviewed source"
        sys.stdout.write(f"Verified ({mode}) manifest SHA-256 {digest}\n")


if __name__ == "__main__":
    main()
