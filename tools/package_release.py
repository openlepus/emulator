#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Assemble local BPI-R3 release archives from a verified build and clean HEAD."""

import argparse
import fcntl
import gzip
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile

if __package__:
    from . import build
else:
    import build


PLATFORM = "linux-x86_64"
BOARD = "build/bpi-r3"
# File modes come from Git or the explicit release layout, never the host umask.
Files = dict[str, tuple[int, bytes]]


def revision() -> str:
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"]):
        raise ValueError("Tracked changes must be committed before packaging")
    return subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], text=True).strip()


def project_files(commit: str) -> Files:
    """Read Git objects directly, excluding untracked files and checkout metadata."""
    entries = subprocess.check_output(["git", "ls-tree", "-rz", commit])
    files = {}
    for entry in entries.rstrip(b"\0").split(b"\0"):
        fields, name = entry.decode().split("\t", 1)
        mode, kind, blob = fields.split()
        path = PurePosixPath(name)
        if (
            kind != "blob" or mode not in ("100644", "100755")
            or path.is_absolute() or {"..", ".git", ".local", ".ssh"} & set(path.parts)
            or path.parts[0] in ("build", "dist", "BUILD-INFO")
            or path.name.startswith(".env")
            or path.suffix in (".img", ".qcow2", ".raw", ".log", ".pem", ".key")
        ):
            raise ValueError(f"Unexpected release entry: {name}")
        data = subprocess.check_output(["git", "cat-file", "blob", blob])
        if b"\0" in data:
            raise ValueError(f"Unexpected binary in project sources: {name}")
        files[name] = (int(mode, 8) & 0o777, data)
    required = {
        "VERSION", "LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "boards/bpi-r3/board.json",
        "tools/build.py", "tools/package_release.py", "tools/run.py", "tools/qmp.py",
        *(str(path.relative_to(build.REPO)) for path in (build.MANIFEST, *build.PATCHES)),
    }
    if missing := sorted(required - files.keys()):
        raise ValueError(f"Missing tracked release files: {', '.join(missing)}")
    return files


def regular_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    return path.read_bytes()


def source_files(cache: Path, common: Files) -> Files:
    """Preserve the exact upstream archives and copy their notices into both bundles."""
    files = {}
    checksums = []
    for source in build.sources(cache):
        data = regular_bytes(source.archive)
        if hashlib.sha256(data).hexdigest() != source.digest:
            raise ValueError(f"Checksum failed for {source.archive.name}")
        files[f"{BOARD}/sources/{source.archive.name}"] = (0o644, data)
        checksums.append(f"{source.digest}  {source.archive.name}\n")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                path = PurePosixPath(member.name)
                if len(path.parts) == 2 and member.isfile() and re.fullmatch(
                    r"(COPYING|LICENSE|NOTICE)(\.[A-Za-z0-9_-]+)?", path.name
                ):
                    name = f"LICENSES/{source.name}/{path.name}"
                    with archive.extractfile(member) as notice:
                        common[name] = (0o644, notice.read())
    files[f"{BOARD}/sources/SHA256SUMS"] = (0o644, "".join(checksums).encode())
    return files


def binary_files(root: Path) -> Files:
    exe = root / build.BINARY
    receipt = regular_bytes(exe.with_suffix(".sha256"))
    if receipt != build.stamp(exe, build.fingerprint()):
        raise ValueError("Build receipt mismatch. Rebuild with the release toolchain.")
    data = regular_bytes(exe)
    if not data.startswith(b"\x7fELF\x02\x01") or data[18:20] != b"\x3e\x00":
        raise ValueError("Expected a 64-bit x86 Linux ELF executable")
    if any(os.fsencode(path) in data for path in (build.REPO, root, "/home/", "/Users/")):
        raise ValueError("Executable contains private build paths")
    build.verify_machine(exe)
    return {
        f"{BOARD}/{exe.name}": (0o755, data),
        f"{BOARD}/{exe.name}.sha256": (0o644, receipt),
    }


def write_archive(target: Path, prefix: str, files: Files) -> None:
    # Omit the gzip filename, timestamps, owner names and filesystem-specific metadata.
    with target.open("xb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as archive:
            for name, (mode, data) in sorted(files.items()):
                entry = tarfile.TarInfo(f"{prefix}/{name}")
                entry.mode = mode
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))


def package(tag: str, output: Path) -> None:
    if not re.fullmatch(r"v(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", tag):
        raise ValueError("Invalid release tag. Expected vMAJOR.MINOR.PATCH")
    if Path.cwd() != build.REPO:
        raise ValueError("Run from the root of the emulator checkout")
    commit = revision()
    common = project_files(commit)
    if common["VERSION"][1].decode("ascii").strip() != tag:
        raise ValueError("Invalid release tag. Expected the version recorded in VERSION")
    root = (build.REPO / (os.environ.get("OPENLEPUS_BUILD_DIR") or "build") / "bpi-r3").resolve()
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        sources = source_files(root / "sources", common)
        runtime = binary_files(root)
    digest = hashlib.sha256(runtime[f"{BOARD}/{build.BINARY}"][1]).hexdigest()
    info = f"tag={tag}\ncommit={commit}\nplatform={PLATFORM}\nbinary_sha256={digest}\n"
    common["BUILD-INFO"] = (0o644, info.encode("ascii"))

    prefix = f"openlepus-emulator-{tag}"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        artifacts = []
        for suffix, extra in ((PLATFORM, runtime), ("source", sources)):
            archive = Path(tmp) / f"{prefix}-{suffix}.tar.gz"
            write_archive(archive, prefix, common | extra)
            artifacts.append(archive)
        sums = Path(tmp) / "SHA256SUMS"
        sums.write_text("".join(f"{build.sha256(a)}  {a.name}\n" for a in artifacts), encoding="ascii")
        if revision() != commit:
            raise ValueError("HEAD changed during packaging")
        for artifact in [*artifacts, sums]:
            target = output / artifact.name
            artifact.replace(target)
            print(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("tag")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        parser.error("Expected Linux x86_64")
    os.environ["LC_ALL"] = "C"
    package(args.tag, args.output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        sys.exit(f"package: {error}")
