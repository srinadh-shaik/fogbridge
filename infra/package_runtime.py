"""Build the simulation Lambda source tree using only the standard library."""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path
from tempfile import mkdtemp

_INFRA = Path(__file__).absolute().parent
_HANDLER = Path("backend/adapters/handlers/http_api.py")
_MODULE = re.compile(r"backend/(?:[a-z_][a-z0-9_]*/)*[a-z_][a-z0-9_]*\.py")
_MTIME = 946684800  # 2000-01-01 UTC, also representable in ZIP archives.


def _regular_file(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file without symlinks: {path}")
    return path.read_bytes()


def _manifest() -> list[Path]:
    text = _regular_file(_INFRA / "runtime-files.txt").decode("ascii")
    lines = text.replace("\r\n", "\n").removesuffix("\n").split("\n")
    # Validate the spelling before Path can collapse separators or dot components.
    entries: set[Path] = set()
    for number, line in enumerate(lines, 1):
        if not _MODULE.fullmatch(line):
            raise ValueError(f"Invalid runtime path on line {number}: {line!r}")
        path = Path(line)
        if path in entries:
            raise ValueError(f"Duplicate runtime path: {path}")
        entries.add(path)
    if lines != sorted(lines):
        raise ValueError("Runtime paths must be sorted")
    if _HANDLER not in entries:
        raise ValueError(f"Missing handler in manifest: {_HANDLER}")
    for path in entries:
        for parent in path.parents[:-1]:
            if parent / "__init__.py" not in entries:
                raise ValueError(f"Missing package initializer for {parent}")
            if parent.with_suffix(".py") in entries:
                raise ValueError(f"Ambiguous module and package: {parent}")
    return [Path(line) for line in lines]


def _check_directory(path: Path) -> None:
    if path.is_symlink() or not path.is_dir() or path.is_mount():
        raise ValueError(f"Unsafe directory (symlink, mount or non-directory): {path}")


def _tree(directory: Path) -> set[Path]:
    """Inspect a generated tree without following links or crossing mount points."""
    _check_directory(directory)
    entries = set()
    for item in directory.iterdir():
        if item.is_symlink():
            raise ValueError(f"Unexpected symlink in runtime: {item}")
        entries.add(item)
        if item.is_dir():
            entries.update(_tree(item))
        elif not item.is_file():
            raise ValueError(f"Unexpected runtime entry: {item}")
    return entries


def _stage(directory: Path, sources: dict[Path, bytes]) -> None:
    directory.mkdir()
    for relative, content in sources.items():
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(0o644)
        os.utime(target, (_MTIME, _MTIME))

    parents = {parent for path in sources for parent in path.parents[:-1]}
    if _tree(directory) != {directory / path for path in sources.keys() | parents}:
        raise ValueError("Staged runtime differs from the manifest")
    for relative, content in sources.items():
        if _regular_file(directory / relative) != content:
            raise ValueError(f"Staged content differs from source: {relative}")
    # Set directory timestamps last, after creating all children.
    for parent in parents | {Path(".")}:
        target = directory / parent
        target.chmod(0o755)
        os.utime(target, (_MTIME, _MTIME))


def package_runtime() -> tuple[int, int]:
    """Replace infra/build/runtime with a verified tree and return file and byte counts."""
    if any(path.is_symlink() for path in (*reversed(_INFRA.parents), _INFRA, Path(__file__))):
        raise ValueError("Refusing to package through a symlinked script or repository path")
    root = _INFRA.parent
    paths = _manifest()
    for parent in sorted({parent for path in paths for parent in path.parents[:-1]}):
        _check_directory(root / parent)
    sources = {path: _regular_file(root / path) for path in paths}

    # Only this fixed, generated subtree may be replaced. Never clean the build root.
    build = _INFRA / "build"
    build.mkdir(exist_ok=True)
    _check_directory(build)
    output = build / "runtime"
    if output.is_symlink():
        raise ValueError(f"Unsafe output symlink: {output}")
    replace = output.exists()
    if replace:
        existing = _tree(output)
        if existing and not (output / _HANDLER).is_file():
            raise ValueError(f"Refusing to replace an unrecognized directory: {output}")

    # Both renames stay on one filesystem. Keep the backup if rollback itself fails.
    work = Path(mkdtemp(dir=build, prefix=".runtime-"))
    stage = work / "new"
    previous = work / "previous"
    published = False
    try:
        _stage(stage, sources)
        if replace:
            output.rename(previous)
        stage.rename(output)
        published = True
    finally:
        if not published and previous.exists():
            previous.rename(output)
        shutil.rmtree(work)

    return len(sources), sum(map(len, sources.values()))


def main() -> None:
    """Run the offline packager from any working directory."""
    parser = argparse.ArgumentParser(
        description="Build infra/build/runtime/ from infra/runtime-files.txt without AWS access.",
        epilog="Rebuilding replaces the previous generated runtime and removes obsolete files.",
    )
    parser.parse_args()
    try:
        count, size = package_runtime()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    sys.stdout.write(f"Packaged {count} files ({size} bytes) in infra/build/runtime/\n")


if __name__ == "__main__":
    main()
