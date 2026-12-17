# SPDX-License-Identifier: GPL-2.0-or-later
"""Check release contents in a disposable repository without publishing anything."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TAG = "v" + (ROOT / "VERSION").read_text().strip()
PREFIX = f"openlepus-emulator-{TAG}"
BINARY = "qemu-system-aarch64"
TRACKED = [
    ".gitignore", "LICENSE", "README.md", "THIRD_PARTY_NOTICES.md", "VERSION",
    "boards/bpi-r3/board.json", "sources/qemu.sha256", "sources/bundle.sha256",
    "patches/qemu/no-guest-firmware.patch",
    "patches/mediatek/mt7986-sd.patch", "patches/mediatek/mt7986-storage-mux.patch",
    "tools/build.py", "tools/package_release.py", "tools/run.py", "tools/qmp.py",
    "tools/version.py", "tests/test_release.py",
]
NOTICES = {
    "qemu": ["COPYING", "COPYING.LIB", "LICENSE"],
    "router-emulator": ["LICENSE"],
    "keycodemapdb": ["LICENSE.BSD", "LICENSE.GPL2"],
    "berkeley-softfloat-3": ["COPYING.txt"],
    "berkeley-testfloat-3": ["COPYING.txt"],
}


def digest(stream):
    sha = hashlib.sha256()
    while chunk := stream.read(1024 * 1024):
        sha.update(chunk)
    return sha.hexdigest()


def sha256(path):
    with path.open("rb") as stream:
        return digest(stream)


@unittest.skipUnless(shutil.which("git"), "Release packaging needs Git")
class ReleaseTests(unittest.TestCase):
    def setUp(self):
        # Also works from an unpacked source archive with no checkout or remote.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        OPENLEPUS_BUILD_DIR=str(self.repo / "build"))
        for name in TRACKED:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, path)
        self.git("init", "-q")
        self.git("add", "--", *TRACKED)
        self.git("-c", "user.name=Tests", "-c", "user.email=tests@example.invalid",
                 "commit", "-qm", "Fixture")
        self.commit = self.git("rev-parse", "HEAD")
        self.output = self.repo / "dist"

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, env=self.env, text=True, timeout=10,
        ).strip()

    def package(self, *args, error=None):
        result = subprocess.run(
            [sys.executable, "tools/package_release.py", *args],
            cwd=self.repo, env=self.env, text=True, capture_output=True, timeout=90,
        )
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertFalse(self.output.exists() and any(self.output.iterdir()))

    def test_reject_invalid_tags_and_local_edits(self):
        for tag in ["0.3.0", "v0.03.0", "../v0.3.0"]:
            with self.subTest(tag=tag):
                self.package(tag, error="Invalid release tag")
        for other in {"v0.3.0", "v0.3.1", "v0.3.0-rc1"} - {TAG}:
            with self.subTest(mismatch=other):
                self.package(other, error="VERSION")
        (self.repo / "README.md").write_text("Uncommitted change\n")
        self.package(TAG, error="Tracked changes")
        self.git("add", "README.md")
        self.package(TAG, error="Tracked changes")

    def test_reject_private_media_even_if_tracked(self):
        (self.repo / "card.img").write_bytes(b"Private fixture")
        self.git("add", "-f", "card.img")
        self.git("-c", "user.name=Tests", "-c", "user.email=tests@example.invalid",
                 "commit", "-qm", "Unexpected media")
        self.package(TAG, error="Unexpected release entry")

    def copy_build(self):
        source = ROOT / (os.environ.get("OPENLEPUS_BUILD_DIR") or "build") / "bpi-r3"
        offline = (ROOT / "sources/vendor").is_dir()
        inputs = ROOT / "sources/vendor" if offline else source / "sources"
        if not (source / BINARY).is_file() or not inputs.is_dir():
            self.skipTest("Run tools/build.py bpi-r3 to check release contents")
        self.build = self.repo / "build/bpi-r3"
        (self.build / "sources").mkdir(parents=True)
        cache = self.repo / "sources/vendor" if offline else self.build / "sources"
        cache.mkdir(exist_ok=True)
        self.inputs = {}
        self.common = {name: sha256(self.repo / name) for name in TRACKED}
        originals = (self.repo / "sources/qemu.sha256").read_text().splitlines()
        bundled = (self.repo / "sources/bundle.sha256").read_text().splitlines()
        for upstream, bundle in zip(originals, bundled, strict=True):
            pin, url = upstream.split()
            checksum, filename = bundle.split()
            _, name, _, revision = url.rsplit("/", 3)
            stem = f"{name}-{revision}"
            if name in ("qemu", "router-emulator"):
                self.assertEqual(filename, f"{stem}.tar")
            else:
                self.assertEqual(filename, f"{stem}.tar.gz")
                self.assertEqual(checksum, pin)
            self.inputs[f"sources/vendor/{filename}"] = checksum
            path = cache / (filename if offline else f"{stem}.tar.gz")
            shutil.copyfile(inputs / path.name, path)
            self.assertEqual(sha256(path), checksum if offline else pin)
            with tarfile.open(path) as archive:
                for notice in NOTICES[name]:
                    with archive.extractfile(f"{stem}/{notice}") as stream:
                        self.common[f"LICENSES/{name}/{notice}"] = digest(stream)
        for name in [BINARY, BINARY + ".sha256"]:
            shutil.copy2(source / name, self.build / name)

    def check_source(self, filename, stream):
        # Inspect the distributed inputs themselves, independently of the packager's filter.
        stem = filename.removesuffix(".gz").removesuffix(".tar")
        project = stem.rsplit("-", 1)[0]
        seen = set()
        with tarfile.open(fileobj=stream, mode="r|*") as archive:
            for member in archive:
                root, _, name = member.name.partition("/")
                self.assertEqual(root, stem)
                self.assertNotIn("..", Path(name).parts)
                self.assertNotIn(name, seen)
                seen.add(name)
                if member.issym():
                    target = os.path.normpath(Path(member.name).parent / member.linkname)
                    self.assertTrue(target.startswith(stem + "/"), member.name)
                    continue
                if member.isdir():
                    continue
                self.assertTrue(member.isfile(), member.name)
                self.assertFalse(name.startswith(("pc-bios/", "tests/data/",
                                                  "tests/qemu-iotests/sample_images/")), name)
                self.assertNotRegex(name, r"\.(bin|fip|img|raw|qcow2|rom|so|fd)(\.bz2)?$")
                if project == "router-emulator" and name not in ("README.md", "LICENSE"):
                    self.assertRegex(name, r"^qemu-patches/[^/]+\.patch$")
                # Only the offline Python tools and UI icons need binary files.
                if project == "qemu" and (
                    (name.startswith("python/wheels/") and name.endswith(".whl"))
                    or (name.startswith("ui/icons/") and name.endswith((".png", ".bmp")))
                ):
                    continue
                with archive.extractfile(member) as inner:
                    data = inner.read()
                self.assertFalse(b"\0" in data or b"GIT binary patch" in data, name)
        self.assertTrue(set(NOTICES[project]) <= seen)
        if project == "qemu":
            self.assertTrue({"configure", "meson.build", "hw/sd/sd.c"} <= seen)
        elif project == "router-emulator":
            self.assertTrue(any(name.endswith(".patch") for name in seen))

    def check_archive(self, path, expected):
        # Exact membership rejects extra files, duplicate names and unsafe paths.
        with tarfile.open(path, "r|gz") as archive:
            for item in archive:
                self.assertTrue(item.isfile(), item.name)
                self.assertEqual((item.uname, item.gname), ("", ""))
                self.assertTrue(item.name.startswith(PREFIX + "/"), item.name)
                name = item.name.removeprefix(PREFIX + "/")
                self.assertIn(name, expected)
                if name == f"build/bpi-r3/{BINARY}":
                    self.assertTrue(item.mode & 0o111)
                with archive.extractfile(item) as stream:
                    if name in self.inputs:
                        with tempfile.TemporaryFile() as nested:
                            shutil.copyfileobj(stream, nested)
                            nested.seek(0)
                            self.assertEqual(digest(nested), expected.pop(name), name)
                            nested.seek(0)
                            self.check_source(Path(name).name, nested)
                    else:
                        self.assertEqual(digest(stream), expected.pop(name), name)
        self.assertFalse(expected)

    def test_matching_source_binary_and_checksums(self):
        self.copy_build()
        # Neither untracked checkout files nor extra build inputs belong in the artifacts.
        for name in ["notes.txt", ".local/card.img", "build/bpi-r3/sources/extra.tar.gz"]:
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"Private fixture")
        self.package(TAG)
        linux = self.output / f"{PREFIX}-linux-x86_64.tar.gz"
        source = self.output / f"{PREFIX}-source.tar.gz"
        checksums = self.output / "SHA256SUMS"
        self.assertCountEqual(self.output.iterdir(), [linux, source, checksums])
        self.assertCountEqual(checksums.read_text().splitlines(),
                              [f"{sha256(p)}  {p.name}" for p in [linux, source]])

        info = (f"tag={TAG}\ncommit={self.commit}\nplatform=linux-x86_64\n"
                f"binary_sha256={sha256(self.build / BINARY)}\n")
        self.common["BUILD-INFO"] = hashlib.sha256(info.encode()).hexdigest()
        self.check_archive(linux, self.common | {
            f"build/bpi-r3/{name}": sha256(self.build / name)
            for name in [BINARY, BINARY + ".sha256"]
        })
        self.check_archive(source, self.common | self.inputs)

        # The byte-for-byte copy passed verification above. A changed binary
        # must fail with the same receipt, before it is executed or packaged.
        with (self.build / BINARY).open("ab") as stream:
            stream.write(b"modified")
        self.output = self.repo / "candidate"
        self.package(TAG, "--output", self.output, error="Build receipt mismatch")

    def test_reject_tampered_input_before_unpacking(self):
        cache = self.repo / "build/bpi-r3/sources"
        cache.mkdir(parents=True)
        first = (self.repo / "sources/qemu.sha256").read_text().splitlines()[0]
        revision = first.rsplit("/", 1)[1]
        (cache / f"qemu-{revision}.tar.gz").write_bytes(b"corrupt")
        self.package(TAG, error="Checksum failed")

    def test_reject_tampered_offline_input(self):
        (self.repo / "build/bpi-r3").mkdir(parents=True)
        vendor = self.repo / "sources/vendor"
        vendor.mkdir()
        _, filename = (self.repo / "sources/bundle.sha256").read_text().splitlines()[0].split()
        (vendor / filename).write_bytes(b"corrupt")
        self.package(TAG, error=f"Checksum failed for {filename}")

    def test_upstream_pin_cannot_replace_the_bundle_pin(self):
        # The upstream input verifies, but its filtered contents have not been approved.
        manifest = self.repo / "sources/qemu.sha256"
        contents = manifest.read_text()
        pin, url = contents.splitlines()[0].split()
        stem = "qemu-" + url.rsplit("/", 1)[1]
        archive = self.repo / "build/bpi-r3/sources" / f"{stem}.tar.gz"
        archive.parent.mkdir(parents=True)
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(self.repo / "LICENSE", arcname=f"{stem}/LICENSE")
        manifest.write_text(contents.replace(pin, sha256(archive)))
        self.git("-c", "user.name=Tests", "-c", "user.email=tests@example.invalid",
                 "commit", "-qam", "Changed upstream input")
        self.package(TAG, error=f"Bundled checksum failed for {stem}.tar")


if __name__ == "__main__":
    unittest.main()
