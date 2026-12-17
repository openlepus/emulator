# SPDX-License-Identifier: GPL-2.0-or-later
"""Disposable BPI-R3 media and a paused VM for the board and storage tests."""

import os
import signal
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.qmp import monitor

RUN = [sys.executable, str(ROOT / "tools" / "run.py")]
PORTS = ["wan", "lan0", "lan1", "lan2", "lan3"]
MARKER = {"sd": "S", "emmc": "E", "nor": "R", "nand": "N"}
MAGIC = {"sd": b"SDMMC_BOOT", "emmc": b"EMMC_BOOT", "nor": b"SF_BOOT", "nand": b"SPINAND!"}
SIZE_MIB = {"sd": 2048, "emmc": 8192, "nor": 32, "nand": 132}
# SD reserves the first 34 sectors. Raw NAND uses 2048 data + 64 spare bytes per page.
GFH_OFFSET = {"sd": 34 * 512 + 1024, "emmc": 1024, "nor": 1024, "nand": 2112}


def sandbox(test):
    directory = tempfile.TemporaryDirectory(prefix="r3-test-")
    test.addCleanup(directory.cleanup)
    return Path(directory.name)


def probe_offset(kind):
    return GFH_OFFSET[kind] + 512


def media(directory, kind):
    """Write a synthetic MediaTek header and a tiny AArch64 program."""
    header = bytearray(1024)
    header[:len(MAGIC[kind])] = MAGIC[kind]
    struct.pack_into("<5s7xI", header, 512, b"BRLYT", 1024)
    gfh = bytearray(1024)
    struct.pack_into("<I", gfh, 0, 0x014D4D4D)
    gfh[8:17] = b"FILE_INFO"
    struct.pack_into("<II", gfh, 0x1C, 0x00200000, len(gfh))
    struct.pack_into("<I", gfh, 0x30, 0x40)
    program = (
        0xD2A20020,  # mov x0, #0x10010000
        0xF29E0000,  # movk x0, #0xf000      (GPIO base)
        0x52800401,  # mov w1, #32           (GPIO69)
        0x72A00801,  # movk w1, #64, lsl #16 (GPIO86)
        0xB9012401,  # str w1, [x0, #0x124]  (set DOUT)
        0xB9002401,  # str w1, [x0, #0x024]  (set DIR)
        0xD2A22000,  # mov x0, #0x11000000
        0xF2840000,  # movk x0, #0x2000      (UART0)
        0x52800001 | (ord(MARKER[kind]) << 5),  # mov w1, #marker
        0x39000001,  # strb w1, [x0]
        0xD503207F,  # wfi
        0x17FFFFFF,  # b .-4
    )
    struct.pack_into(f"<{len(program)}I", gfh, 0x40, *program)
    path = directory / f"{kind}.img"
    with path.open("xb") as image:
        image.truncate(SIZE_MIB[kind] * 2**20)
        image.seek(34 * 512 if kind == "sd" else 0)
        image.write(header)
        image.seek(GFH_OFFSET[kind])
        image.write(gfh)
    return path


def read_word(send, address):
    reply = send("human-monitor-command", {"command-line": f"xp /1wx {address:#x}"})
    return int(reply.split()[-1], 16)


def device_types(send):
    return [item["type"] for item in send("qom-list", {"path": "/machine/unattached"})]


@contextmanager
def run_vm(directory, args):
    """Yield the socket directory and functions waiting for UART and stderr text."""
    sockets = directory / "sockets"
    command = [*RUN, "bpi-r3", "--paused", "--socket-dir", sockets, *args]
    with tempfile.TemporaryFile() as uart, tempfile.TemporaryFile() as diagnostic:
        vm = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=uart,
                              stderr=diagnostic, start_new_session=True)

        def output(stream):
            # Read without moving the child's write position or blocking a pipe.
            return os.pread(stream.fileno(), 8192, 0).decode(errors="replace")

        def until(check, expected):
            deadline = time.monotonic() + 10
            while not check():
                if vm.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(
                        f"VM exited or timed out waiting for {expected!r}. "
                        f"UART={output(uart)!r} stderr={output(diagnostic)!r}"
                    )
                time.sleep(0.02)

        def wait_uart(text):
            until(lambda: text in output(uart), text)

        def wait_diagnostic(text):
            until(lambda: text in output(diagnostic), text)

        try:
            paths = [sockets / f"{name}.sock" for name in ["qmp", *PORTS]]
            until(lambda: all(path.is_socket() for path in paths), "board sockets")
            yield sockets, wait_uart, wait_diagnostic
            with monitor(sockets) as send:
                send("quit")
            if vm.wait(timeout=10) != 0 or sockets.exists():
                raise AssertionError(f"VM cleanup failed. {output(diagnostic)}")
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(vm.pid, signal.SIGKILL)
                    vm.wait(timeout=5)
