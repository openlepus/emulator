#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the pinned Filogic QEMU executable for the Banana Pi BPI-R3."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple


REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "sources/qemu.sha256"
BUNDLE = REPO / "sources/bundle.sha256"
VENDOR = REPO / "sources/vendor"
PATCHES = (
    REPO / "patches/qemu/no-guest-firmware.patch",
    REPO / "patches/mediatek/mt7986-sd.patch",
    REPO / "patches/mediatek/mt7986-storage-mux.patch",
)
PROJECTS = (
    "qemu/qemu",
    "stavultras/router-emulator",
    "qemu/keycodemapdb",
    "qemu/berkeley-softfloat-3",
    "qemu/berkeley-testfloat-3",
)
BINARY = "qemu-system-aarch64"


class Source(NamedTuple):
    name: str
    url: str | None
    digest: str
    archive: Path


def sources(cache: Path) -> list[Source]:
    """Check the entire lock file before making any requests."""
    lines = MANIFEST.read_text(encoding="utf-8").splitlines()
    if len(lines) != len(PROJECTS):
        raise ValueError(f"Invalid source count in {MANIFEST}")
    result = []
    for project, line in zip(PROJECTS, lines, strict=True):
        prefix = f"https://codeload.github.com/{project}/tar.gz/"
        match = re.fullmatch(r"([a-f0-9]{64})  " + re.escape(prefix) + r"([a-f0-9]{40})", line)
        if not match:
            raise ValueError(f"Invalid source for {project} in {MANIFEST}")
        digest, revision = match.groups()
        name = project.split("/")[1]
        result.append(Source(name, prefix + revision, digest, cache / f"{name}-{revision}.tar.gz"))
    return result


def bundled_sources() -> list[Source]:
    """Use only the reviewed offline inputs, even if a file is missing or corrupt."""
    lines = BUNDLE.read_text(encoding="ascii").splitlines()
    result = []
    for original, line in zip(sources(VENDOR), lines, strict=True):
        path = original.archive
        if original.name in ("qemu", "router-emulator"):
            path = path.with_suffix("")  # filtered tar, compressed by the outer archive
        if not re.fullmatch(r"[a-f0-9]{64}  " + re.escape(path.name), line):
            raise ValueError(f"Invalid bundled source for {original.name}")
        result.append(Source(original.name, None, line[:64], path))
    return result


def sha256(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def fetch(source: Source, stage: Path) -> None:
    archive = source.archive
    if source.url is None or archive.exists() or archive.is_symlink():
        candidate = archive
    else:
        candidate = stage / "download"
        subprocess.run(
            ["curl", "-qfsSL", "--proto", "=https", "--retry", "3", "-o", candidate, "--", source.url],
            check=True,
        )
    if sha256(candidate) != source.digest:
        raise ValueError(f"Checksum failed for {archive}")
    if candidate != archive:
        candidate.replace(archive)


def fingerprint() -> str:
    compiler = os.environ.get("CC") or "cc"
    inputs = {
        "files": [sha256(path) for path in (Path(__file__), MANIFEST, BUNDLE, *PATCHES)],
        "compiler": compiler,
        "version": subprocess.check_output([compiler, "--version"], text=True),
        "flags": [os.environ.get(key) for key in ("CFLAGS", "CPPFLAGS", "LDFLAGS")],
        "libraries": subprocess.check_output(
            ["pkg-config", "--modversion", "glib-2.0", "slirp", "zlib"], text=True
        ),
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def verify_machine(exe: Path) -> None:
    banner = subprocess.check_output([exe, "--version"], text=True)
    if banner.partition("\n")[0] != "QEMU emulator version 10.1.0":
        raise ValueError("Unexpected QEMU version")
    options = subprocess.check_output([exe, "-machine", "mt7986-router,help"], text=True)
    if "sd (MT7986 only)" not in options or "secondary-flash=" not in options:
        raise ValueError("Missing MT7986 SD or secondary storage support")


def compile_qemu(stage: Path, inputs: list[Source], jobs: int) -> Path:
    src = stage / "qemu"
    for source in inputs:
        parent = stage if source.name in ("qemu", "router-emulator") else src / "subprojects"
        dest = parent / source.name
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["tar", "-xf", source.archive, "--strip-components=1", "-C", dest], check=True
        )
        if source.name.startswith("berkeley-"):
            rules = src / "subprojects/packagefiles" / source.name
            shutil.copytree(rules, dest, dirs_exist_ok=True)

    series = sorted((stage / "router-emulator/qemu-patches").glob("*.patch"))
    if not series:
        raise ValueError("Missing ARM patches")
    # Keep git apply independent of the enclosing checkout.
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(stage))
    subprocess.run(
        ["git", "apply", "--include=hw/arm/*", "--include=target/arm/*", *series],
        cwd=src, env=env, check=True,
    )
    subprocess.run(["git", "apply", *PATCHES], cwd=src, env=env, check=True)
    devices = src / "configs/devices/aarch64-softmmu/mt7986.mak"
    devices.write_text("CONFIG_MTK_FILOGIC=y\n", encoding="ascii")

    out = stage / "out"
    out.mkdir()
    # Keep absolute checkout and temporary directory names out of __FILE__.
    env["CFLAGS"] = (os.environ.get("CFLAGS", "") + f" -ffile-prefix-map={stage}=.").strip()
    subprocess.run(
        [
            "../qemu/configure", "--target-list=aarch64-softmmu", "--disable-download",
            "--without-default-features", "--without-default-devices",
            "--with-devices-aarch64=mt7986", "--enable-tcg", "--enable-slirp",
            "--enable-fdt=system", "--disable-docs", "--disable-werror",
            "--disable-debug-info", "--disable-tools", "--disable-install-blobs",
        ],
        cwd=out, env=env, check=True,
    )
    # decodetree.py iterates sets when emitting ARM instruction fields.
    # Stabilize their order across clean builds with the same toolchain.
    subprocess.run(
        ["ninja", "-C", out, f"-j{jobs}", BINARY], check=True, env=dict(env, PYTHONHASHSEED="0")
    )
    return out / BINARY


def stamp(exe: Path, key: str) -> bytes:
    return f"{sha256(exe)}  {BINARY}\n# inputs {key}\n".encode("ascii")


def build(root: Path, jobs: int) -> None:
    cache = root / "sources"
    cache.mkdir(parents=True, exist_ok=True)
    exe = root / BINARY
    receipt = exe.with_suffix(".sha256")
    # Serialize writers. Keep temporary files on the same filesystem for atomic moves.
    with (root / ".lock").open("a") as lock, tempfile.TemporaryDirectory(dir=root, prefix="build.") as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stage = Path(tmp)
        key = fingerprint()
        inputs = bundled_sources() if VENDOR.exists() else sources(cache)
        for source in inputs:
            fetch(source, stage)
        if (exe.is_file() and not exe.is_symlink() and os.access(exe, os.X_OK)
                and receipt.is_file() and not receipt.is_symlink()
                and receipt.read_bytes() == stamp(exe, key)):
            verify_machine(exe)
            print(f"Verified cached {exe}")
            return

        candidate = compile_qemu(stage, inputs, jobs)
        verify_machine(candidate)
        if key != fingerprint():
            raise ValueError("Build inputs changed during compilation")
        new_receipt = candidate.with_suffix(".sha256")
        new_receipt.write_bytes(stamp(candidate, key))
        candidate.replace(exe)
        new_receipt.replace(receipt)
        print(f"Installed {exe}")


def job_count(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise argparse.ArgumentTypeError("--jobs or JOBS must be a positive integer")
    return int(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--jobs", type=job_count, default=os.environ.get("JOBS", "4"), metavar="N")
    parser.add_argument("board", choices=["bpi-r3"])
    args = parser.parse_args()
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        parser.error("Expected Linux x86_64")
    root = (REPO / (os.environ.get("OPENLEPUS_BUILD_DIR") or "build") / args.board).resolve()
    if re.search(r"[\s:]", str(root)):
        parser.error("Use OPENLEPUS_BUILD_DIR without spaces or colons")
    os.environ["LC_ALL"] = "C"
    build(root, args.jobs)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"build: {error}")
