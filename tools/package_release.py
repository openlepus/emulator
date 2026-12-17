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
    from . import build, version
else:
    import build
    import version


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
            or path.parts[0] in ("build", "dist", "BUILD-INFO") or path.is_relative_to("sources/vendor")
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
        "tools/build.py", "tools/package_release.py", "tools/version.py", "tools/run.py", "tools/qmp.py",
        *(str(path.relative_to(build.REPO)) for path in (build.MANIFEST, build.BUNDLE, *build.PATCHES)),
    }
    if missing := sorted(required - files.keys()):
        raise ValueError(f"Missing tracked release files: {', '.join(missing)}")
    return files


def regular_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    return path.read_bytes()


def include_source(project: str, name: str) -> bool:
    """Paths relative to the pinned archive root, reviewed with each lock update."""
    if project == "router-emulator":
        return name in ("LICENSE", "README.md") or bool(re.fullmatch(r"qemu-patches/[^/]+\.patch", name))
    return not (
        name.split("/", 1)[0] == "pc-bios"
        or name.startswith(("tests/data/", "tests/qemu-iotests/sample_images/"))
        or (name.startswith("linux-user/") and name.endswith(".so"))
        or (name.startswith("tests/qemu-iotests/") and name.endswith((".qcow2", ".raw")))
    )


def prepare_source(source: build.Source, common: Files) -> bytes:
    data = regular_bytes(source.archive)
    if hashlib.sha256(data).hexdigest() != source.digest:
        raise ValueError(f"Checksum failed for {source.archive.name}")
    filtered = io.BytesIO()
    with (tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive,
          tarfile.open(fileobj=filtered, mode="w", format=tarfile.GNU_FORMAT) as output):
        for member in archive:
            name = member.name.partition("/")[2]
            if member.isfile() and re.fullmatch(r"(COPYING|LICENSE|NOTICE)(\.[A-Za-z0-9_-]+)?", name):
                with archive.extractfile(member) as notice:
                    common[f"LICENSES/{source.name}/{name}"] = (0o644, notice.read())
            if source.name in ("qemu", "router-emulator") and include_source(source.name, name):
                if member.isfile():
                    with archive.extractfile(member) as stream:
                        output.addfile(member, stream)
                else:
                    output.addfile(member)
    return filtered.getvalue() if source.name in ("qemu", "router-emulator") else data


def source_files(cache: Path, common: Files) -> Files:
    """Verify the upstream and distribution locks independently before packaging."""
    files = {}
    inputs = build.bundled_sources() if build.VENDOR.exists() else build.sources(cache)
    for source, bundled in zip(inputs, build.bundled_sources(), strict=True):
        data = prepare_source(source, common)
        if hashlib.sha256(data).hexdigest() != bundled.digest:
            raise ValueError(f"Bundled checksum failed for {bundled.archive.name}")
        files[str(bundled.archive.relative_to(build.REPO))] = (0o644, data)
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
    if Path.cwd() != build.REPO:
        raise ValueError("Run from the root of the emulator checkout")
    commit = revision()
    common = project_files(commit)
    if version.release_tag(common["VERSION"][1].decode("ascii")) != tag:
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
