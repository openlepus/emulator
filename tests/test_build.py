# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real build entry point with disposable sources and offline tools."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = "qemu-system-aarch64"


def script(path, body):
    path.write_text(f"#!{sys.executable}\nimport os, sys, shutil\nfrom pathlib import Path\n" + body)
    path.chmod(0o755)


class Build(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        (self.repo / "tools").mkdir()
        shutil.copy2(ROOT / "tools/build.py", self.repo / "tools/build.py")
        for name in ("sources", "patches"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=shutil.ignore_patterns("vendor"))
        self.lock = self.repo / "sources/qemu.sha256"
        self.pins = self.lock.read_text()
        self.output = self.repo / "output/bpi-r3"
        revision = self.pins.splitlines()[0].split("/")[-1]
        self.cached = self.output / "sources" / f"qemu-{revision}.tar.gz"
        self.archive = self.repo / "download"
        self.bin = self.repo / "bin"
        self.bin.mkdir()
        script(self.bin / "cc", "print('test-cc')")
        script(self.bin / "pkg-config", "print('1.0')")
        script(self.bin / "curl", """
root = Path(os.environ['ROOT'])
with (root / 'fetches').open('a') as f:
    print(sys.argv[-1], file=f)
shutil.copyfile(root / 'download', sys.argv[sys.argv.index('-o') + 1])
""")

    def invoke(self, *args, ok=True, **env):
        result = subprocess.run(
            [sys.executable, "tools/build.py", *args], cwd=self.repo, timeout=15,
            capture_output=True, text=True,
            env={"PATH": f"{self.bin}:/usr/bin:/bin", "ROOT": str(self.repo),
                 "OPENLEPUS_BUILD_DIR": str(self.output.parent), **env},
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result

    def test_cli_validation_before_download(self):
        self.invoke("--help")
        for args in [(), ("unknown",), ("--jobs",), ("--jobs", "0", "bpi-r3"),
                     ("--jobs", "4x", "bpi-r3")]:
            self.invoke(*args, ok=False)
        self.invoke("bpi-r3", JOBS="-1", ok=False)
        self.invoke("bpi-r3", OPENLEPUS_BUILD_DIR="invalid path", ok=False)
        self.assertFalse((self.repo / "fetches").exists())

    def test_all_pins_checked_before_requests(self):
        lines = self.pins.splitlines()
        for invalid in [
            lines[1:], [lines[1], lines[0], *lines[2:]],
            [*lines[:-1], lines[-1].replace("https:", "http:")],
            ["bad " + lines[0][64:], *lines[1:]],
            [lines[0].rsplit("/", 1)[0] + "/main", *lines[1:]],
        ]:
            self.lock.write_text("\n".join(invalid) + "\n")
            self.assertIn("Invalid source", self.invoke("bpi-r3", ok=False).stderr)
        self.assertFalse((self.repo / "fetches").exists())

    def test_bundled_sources_never_fall_back_to_downloads(self):
        vendor = self.repo / "sources/vendor"
        vendor.mkdir()
        first = (self.repo / "sources/bundle.sha256").read_text().splitlines()[0].split()[1]
        self.assertIn(first, self.invoke("bpi-r3", ok=False).stderr)
        (vendor / first).write_bytes(b"corrupt")
        self.assertIn("Checksum failed", self.invoke("bpi-r3", ok=False).stderr)
        self.assertFalse((self.repo / "fetches").exists())

    def test_failed_download_is_not_cached(self):
        self.archive.write_bytes(b"corrupt")
        self.assertIn("Checksum failed", self.invoke("bpi-r3", ok=False).stderr)
        self.assertFalse(self.cached.exists())

    def test_cache_checks_inputs_and_executable_before_running_it(self):
        # A single fixture supplies the directory layout of all five archives.
        tree = self.repo / "fixture"
        for name in ("configs/devices/aarch64-softmmu", "qemu-patches",
                     "subprojects/packagefiles/berkeley-softfloat-3",
                     "subprojects/packagefiles/berkeley-testfloat-3"):
            (tree / name).mkdir(parents=True)
        (tree / "qemu-patches/test.patch").write_text("fixture")
        script(self.bin / "git", "pass")
        script(self.bin / "ninja", """
assert os.environ["PYTHONHASHSEED"] == "0"
with (Path(os.environ['ROOT']) / 'jobs').open('a') as f:
    print(next(arg for arg in sys.argv if arg.startswith('-j')), file=f)
""")
        script(tree / "configure", f"shutil.copy2('../qemu/machine', '{BINARY}')")
        script(tree / "machine", """
if sys.argv[1:] == ['--version']:
    print('QEMU emulator version 10.1.0')
elif sys.argv[1:] == ['-machine', 'mt7986-router,help']:
    print('sd (MT7986 only) secondary-flash=')
else:
    sys.exit(1)
""")
        with tarfile.open(self.archive, "w:gz") as tar:
            tar.add(tree, arcname="fixture")
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.lock.write_text(re.sub(r"(?m)^[0-9a-f]{64}", digest, self.pins))
        self.invoke("--jobs", "2", "bpi-r3", PYTHONHASHSEED="99")
        self.assertIn("Verified cached", self.invoke("bpi-r3").stdout)
        binary = self.output / BINARY
        script(binary, "Path(os.environ['ROOT'], 'untrusted-ran').touch()")
        self.invoke("bpi-r3", JOBS="3")
        self.assertFalse((self.repo / "untrusted-ran").exists())
        self.assertEqual(binary.read_bytes(), (tree / "machine").read_bytes())
        self.invoke("bpi-r3", JOBS="4", CFLAGS="-O1")
        self.assertEqual((self.repo / "jobs").read_text().splitlines(), ["-j2", "-j3", "-j4"])
        self.cached.write_bytes(b"corrupt")
        self.assertIn("Checksum failed", self.invoke("bpi-r3", ok=False, CFLAGS="-O1").stderr)
        self.assertEqual(len((self.repo / "fetches").read_text().splitlines()), 5)


if __name__ == "__main__":
    unittest.main()
