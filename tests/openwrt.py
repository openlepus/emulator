# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in console checks on an original, local OpenWrt BPI-R3 SD image."""
import gzip
import hashlib
import os
from pathlib import Path
import selectors
import subprocess
import time
import unittest

from board_lab import RUN, monitor, sandbox

SHA256 = "47dd1a7d09a61accfdddfded1a7a2968b4fe008a77bdd08ee07fecafec6282cf"


def console(vm, recovery):
    """Read UART without exposing the console log or mistaking echo for output."""
    deadline = time.monotonic() + 300
    data = bytearray()
    with selectors.DefaultSelector() as poll:
        poll.register(vm.stdout, selectors.EVENT_READ)

        def wait_for(marker, activate=False):
            next_enter = 0
            while marker not in data:
                now = time.monotonic()
                if now >= deadline or b"Kernel panic" in data:
                    raise AssertionError(f"Boot failed waiting for {marker!r}")
                if activate and now >= next_enter:
                    vm.stdin.write(b"\r")
                    vm.stdin.flush()
                    next_enter = now + 3
                if poll.select(timeout=0.25):
                    chunk = os.read(vm.stdout.fileno(), 16384)
                    if not chunk:
                        raise AssertionError(f"UART closed waiting for {marker!r}")
                    data.extend(chunk)
                    if len(data) > 256 * 1024:
                        raise AssertionError("Unexpected volume of serial output")

        wait_for(b"Hit any key")
        if recovery:
            vm.stdin.write(b"4")
            vm.stdin.flush()
        wait_for(b"Please press Enter")
        if not recovery:
            wait_for(b"rootdisk-sd")
            wait_for(b"mmcblk0p7: mapped 1 uImage.FIT filesystem sub-image as /dev/fit0")
        wait_for(b"root@OpenWrt:", activate=True)
        # The shell is ready before netifd has created both bridges.
        wait_for(b"br-wan: port")
        vm.stdin.write(
            b'echo BEGIN-"R3"; cat /etc/openwrt_release; uname -r; cat /proc/1/comm; '
            b'cat /proc/device-tree/model; echo; '
            b'for i in /sys/class/net/*; do basename "$i"; done; '
            b'cat /proc/mounts; echo DONE-"R3"\r'
        )
        vm.stdin.flush()
        wait_for(b"DONE-R3")
    report = data.replace(b"\r", b"").partition(b"BEGIN-R3\n")[2].partition(b"DONE-R3")[0]
    return report.decode(errors="replace").replace("\0", "").splitlines()


class OpenWrt(unittest.TestCase):
    def check_boot(self, recovery):
        self.assertIn("OPENWRT_SD_GZ", os.environ, "Set OPENWRT_SD_GZ to the local SD .img.gz")
        archive = Path(os.environ["OPENWRT_SD_GZ"])
        self.assertTrue(archive.is_file() and not archive.is_symlink())
        self.assertEqual(archive.stat().st_size, 24378420)
        compressed = archive.read_bytes()
        self.assertEqual(hashlib.sha256(compressed).hexdigest(), SHA256)
        directory = sandbox(self)
        card = directory / "sd.img"
        with card.open("xb") as out:
            out.write(gzip.decompress(compressed))
            out.truncate(4 * 2**30)
        sockets = directory / "board"
        args = [*RUN, "bpi-r3", "--boot", "sd", "--sd", card, "--socket-dir", sockets]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as vm:
            try:
                lines = console(vm, recovery)
                with monitor(sockets) as send:
                    send("quit")
                self.assertEqual(vm.wait(timeout=10), 0)
            finally:
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        vm.kill()
        expected = {"DISTRIB_RELEASE='25.12.6'", "6.12.112", "procd", "Bananapi BPI-R3",
                    "br-lan", "br-wan", "wan", "lan1", "lan2", "lan3", "lan4"}
        self.assertEqual(expected.difference(lines), set())
        mounts = ["tmpfs / tmpfs "] if recovery else [
            "/dev/root /rom squashfs ", "/dev/fitrw /overlay f2fs ", "overlayfs:/overlay / overlay "
        ]
        for mount in mounts:
            self.assertTrue(any(line.startswith(mount) for line in lines), mount)

    def test_normal(self):
        self.check_boot(recovery=False)

    def test_recovery(self):
        self.check_boot(recovery=True)


if __name__ == "__main__":
    unittest.main()
