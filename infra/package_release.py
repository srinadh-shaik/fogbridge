"""Build a new local FogBridge dev release. No cloud access or publication."""

import argparse
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infra import release


def package(args: argparse.Namespace) -> str:
    """Write a fresh private directory, completing it only with the checksum file."""
    output = args.output
    release.location(output)
    source, files, template = release.inputs(args)
    bundle = release.archive(files)
    uri = release.code_uri(args, bundle)
    template["Resources"]["AssessmentFunction"]["Properties"]["CodeUri"] = uri
    packaged = release.encode(template)
    release.check_template(release.decode(packaged), uri)
    doc, _ = release.evidence(args, source, files, bundle, packaged)
    manifest = release.encode(doc)
    sums = release.checksums(bundle, packaged, manifest)

    # mkdir is exclusive even for a pre-existing empty directory. On interruption
    # keep evidence for inspection. A partial directory cannot pass verification.
    output.mkdir(mode=0o700)
    for name, data in zip(release.NAMES, (bundle, packaged, manifest, sums), strict=True):
        path = output / name
        with path.open("xb") as stream:
            stream.write(data)
        if path.read_bytes() != data:
            raise ValueError(f"write verification failed for {name}")
    return release.digest(manifest)


def main() -> None:
    """Build from a reviewed commit or an explicitly marked development tree."""
    cli = release.parser(__doc__)
    cli.add_argument("--output", required=True, type=Path, action="once")
    args = cli.parse_args()
    try:
        digest = package(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        cli.error(str(exc))
    mode = "DEVELOPMENT ONLY" if args.development else "reviewed source"
    sys.stdout.write(f"Built ({mode}) manifest SHA-256 {digest}\n")


if __name__ == "__main__":
    main()
