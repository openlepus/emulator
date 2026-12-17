#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Launch and control an isolated BPI-R3 virtual board on Linux."""

import argparse
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

if __package__:
    from .qmp import monitor
else:
    from qmp import monitor

ROOT = Path(__file__).resolve().parents[1]
BOARD = json.loads((ROOT / "boards/bpi-r3/board.json").read_text())
HELP = """tools/run.py list | inspect bpi-r3
tools/run.py bpi-r3 --boot sd|emmc|nor|nand [--sd FILE | --emmc FILE]
    [--nor FILE | --nand FILE] [--socket-dir NEW_DIR] [--paused] [--persist]
tools/run.py control DIR status|pause|resume|reset|quit|leds
tools/run.py control DIR button reset|wps down|up
tools/run.py control DIR link wan|lan0|lan1|lan2|lan3 up|down

Use raw test images only. Writes go to temporary overlays by default.
--persist writes directly to all supplied images. QMP and network ports use
private Unix sockets inside a new directory. UART0 uses this terminal."""


def command(args):
    simple = {
        "status": "query-status", "pause": "stop", "resume": "cont",
        "reset": "system_reset", "quit": "quit",
    }
    match args:
        case [action] if action in simple:
            return simple[action], {}
        case ["leds"]:
            return "qom-get", {"path": "/machine", "property": "led-state"}
        case ["link", name, ("up" | "down") as value] if name in BOARD["ports"]:
            # Change the switch port only. Forcing a listening stream backend
            # up lets QEMU try to send frames before a peer has connected.
            port = BOARD["ports"].index(name)
            return "set_link", {"name": f"mtk-eth.{port}", "up": value == "up"}
        case ["button", ("reset" | "wps") as name, ("up" | "down") as value]:
            return "qom-set", {
                "path": "/machine/pinctrl", "property": name + "-button", "value": value == "down",
            }
    raise ValueError(HELP)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def selection(argv):
    parser = Parser(add_help=False, allow_abbrev=False, argument_default=argparse.SUPPRESS)
    for name in ("boot", "socket-dir", *BOARD["media"]):
        parser.add_argument("--" + name, action="append")
    for name in ("paused", "persist"):
        parser.add_argument("--" + name, action="append_const", const=True)
    values = vars(parser.parse_args(argv))
    if any(len(items) > 1 for items in values.values()):
        raise ValueError("Duplicate option")
    options = {name: items[0] for name, items in values.items()}
    media = {kind: options[kind] for kind in BOARD["media"] if kind in options}
    boot = options.get("boot")
    if boot not in media:
        raise ValueError("Supply --boot and the matching image")
    if len({BOARD["media"][kind]["bus"] for kind in media}) != len(media):
        raise ValueError("Select at most one of SD/eMMC and one of NOR/NAND")
    machine = {**BOARD["options"], "ports": ":".join(BOARD["ports"]), "flash-type": boot}
    for kind in media:
        spec = BOARD["media"][kind]
        if kind != boot:
            machine["secondary-flash"] = kind
        if "flashId" in spec:
            machine["flash-id"] = spec["flashId"]
        if "bootMiB" in spec:
            machine["emmc-boot"] = spec["bootMiB"]
    return options, media, machine


def attach(stack, kind, path, persist, identities):
    # O_PATH pins the object without opening a device, FIFO or symlink for I/O.
    # Reopen only this checked inode and pass the descriptor directly to QEMU.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    stack.callback(os.close, pinned)
    info = os.fstat(pinned)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular image file for " + kind)
    identity = (info.st_dev, info.st_ino)
    if identity in identities:
        raise ValueError("Each medium needs a separate image")
    identities.add(identity)
    spec = BOARD["media"][kind]
    size = info.st_size
    if (size < 512 or size <= 2 * spec.get("bootMiB", 0) * 2**20
            or ("rawMiB" in spec and size != spec["rawMiB"] * 2**20)
            or (spec["bus"] == "sd" and size & (size - 1))):
        raise ValueError("Invalid raw image size for " + kind)
    fd = os.open(f"/proc/self/fd/{pinned}", os.O_RDWR if persist else os.O_RDONLY)
    stack.callback(os.close, fd)
    snapshot = "off" if persist else "on"
    drive = f"if={spec['bus']},format=raw,file=/proc/self/fd/{fd},snapshot={snapshot}"
    return fd, drive


def foreground(args, socket_dir, fds):
    cancelled = False
    waiting = False

    def interrupt(signum, frame):
        # Popen may have started QEMU without returning its handle yet.
        # Defer cancellation until the child and directory can be cleaned up.
        nonlocal cancelled
        if not cancelled:
            cancelled = True
            if waiting:
                raise KeyboardInterrupt

    with ExitStack() as stack:
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            previous = signal.signal(sig, interrupt)
            stack.callback(signal.signal, sig, previous)

        if socket_dir:
            directory = Path(socket_dir).absolute()
            directory.mkdir(mode=0o700)
        else:
            directory = Path(tempfile.mkdtemp(prefix="r3-")).absolute()
        stack.callback(directory.rmdir)
        for name in ["qmp", *BOARD["ports"]]:
            path = directory / (name + ".sock")
            if len(os.fsencode(path)) > 107:
                raise ValueError("Use a shorter --socket-dir path for Linux Unix sockets")
            stack.callback(path.unlink, missing_ok=True)
        print("BPI-R3 socket directory", directory, file=sys.stderr)
        if cancelled:
            return 1

        env = {**os.environ, "TMPDIR": str(directory)}
        vm = stack.enter_context(subprocess.Popen(args, cwd=directory, env=env, pass_fds=fds))
        try:
            waiting = True
            if not cancelled:
                return vm.wait()
        except KeyboardInterrupt:
            pass
        finally:
            waiting = False
        vm.terminate()
        try:
            return vm.wait(timeout=3)
        except subprocess.TimeoutExpired:
            vm.kill()
            return 1


def launch(argv):
    options, media, machine = selection(argv)
    qemu = os.getenv("QEMU_SYSTEM_AARCH64") or ROOT / "build/bpi-r3/qemu-system-aarch64"
    args = [
        Path(qemu).absolute(), "-machine",
        BOARD["machine"] + "," + ",".join(f"{key}={val}" for key, val in machine.items()),
        "-m", str(BOARD["memoryMiB"]), "-smp", str(BOARD["cpus"]),
        "-nodefaults", "-no-user-config", "-display", "none", "-serial", "stdio",
        "-monitor", "none", "-nic", "none", "-qmp", "unix:qmp.sock,server=on,wait=off",
    ]
    if options.get("paused"):
        args.append("-S")
    for name in BOARD["ports"]:
        args.extend(["-netdev", f"stream,id={name},server=on,addr.type=unix,addr.path={name}.sock"])

    with ExitStack() as stack:
        identities = set()
        fds = []
        for kind, path in media.items():
            fd, drive = attach(stack, kind, path, options.get("persist"), identities)
            args.extend(["-drive", drive])
            fds.append(fd)

        return foreground(args, options.get("socket_dir"), fds)


def main(argv):
    match argv:
        case [] | ["--help"]:
            print(HELP)
        case ["list"]:
            print(BOARD["id"])
        case ["inspect", board] if board == BOARD["id"]:
            print(json.dumps(BOARD, indent=2))
        case ["control", directory, *args]:
            request = command(args)
            with monitor(directory) as send:
                print(json.dumps(send(*request)))
        case [board, *args] if board == BOARD["id"]:
            return launch(args)
        case _:
            raise ValueError(HELP)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
