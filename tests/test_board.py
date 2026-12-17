# SPDX-License-Identifier: GPL-2.0-or-later
import json
import socket
import stat
import struct
import subprocess
import time
import unittest
from contextlib import ExitStack

from board_lab import PORTS, RUN, device_types, media, monitor, read_word, run_vm, sandbox


def cli(*args, check=True):
    return subprocess.run([*RUN, *args], check=check, capture_output=True, text=True, timeout=5)


class BoardTests(unittest.TestCase):
    def test_list_and_inspect_without_qemu(self):
        self.assertEqual(cli("list").stdout.strip(), "bpi-r3")
        board = json.loads(cli("inspect", "bpi-r3").stdout)
        self.assertEqual(board["ports"], PORTS)
        self.assertNotEqual(cli("inspect", "unknown", check=False).returncode, 0)

    def test_reject_invalid_media_selectors_and_socket_reuse(self):
        directory = sandbox(self)
        sd = media(directory, "sd")
        nor = media(directory, "nor")
        link = directory / "link"
        link.symlink_to(sd)
        invalid = directory / "invalid"
        invalid.write_bytes(bytes(17))
        cases = [
            ["--boot", "sd"],
            ["--boot", "sd", "--sd", sd, "--emmc", sd],
            ["--boot", "sd", "--sd", sd, "--sd", sd],
            ["--boot", "sd", "--sd", nor, "--nor", nor, "--persist"],
            ["--boot", "nand", "--nand", sd, "--nor", sd],
            ["--boot", "nor", "--nand", sd],
            ["--boot", "sd", "--sd", sd, "--socket-dir", directory],
        ]
        for path in [directory, link, invalid, "/dev/null"]:
            cases.append(["--boot", "sd", "--sd", path, "--persist"])
        for args in cases:
            with self.subTest(args=args):
                result = cli("bpi-r3", *args, check=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("BPI-R3 socket directory", result.stderr)

    def test_board_devices_and_controls(self):
        directory = sandbox(self)
        args = ["--boot", "sd", "--sd", media(directory, "sd")]
        with run_vm(directory, args) as (sockets, uart, _):
            def control(*args):
                return json.loads(cli("control", sockets, *args).stdout)

            self.assertEqual(stat.S_IMODE(sockets.stat().st_mode), 0o700)
            self.assertEqual(control("status")["status"], "prelaunch")
            with monitor(sockets) as send:
                cpus = send("query-cpus-fast")
                self.assertEqual(len(cpus), 4)
                for cpu in cpus:
                    self.assertEqual(cpu["qom-type"], "cortex-a53-arm-cpu")
                self.assertEqual(send("query-memory-size-summary")["base-memory"], 2 * 2**30)
                types = device_types(send)
                for name in ["arm-gicv3", "mtk-eth", "mtk-toprgu", "sysbus-xhci",
                             "mtk-msdc", "sd-card"]:
                    self.assertIn(f"child<{name}>", types)
                self.assertEqual(types.count("child<serial-mm>"), 3)
                expected = {
                    "ports": ":".join(PORTS),
                    "gmac0": "mt7531",
                    "gmac1": "none",
                    "ddr": "ddr4",
                    "pan": False,
                    "switch-irq-gpio": 66,
                    "reset-gpio": 9,
                    "wps-gpio": 10,
                    "led1": "power: green gpio:69",
                    "led2": "status: blue gpio:86",
                }
                for name, value in expected.items():
                    actual = send("qom-get", {"path": "/machine", "property": name})
                    self.assertEqual(actual, value, name)
            for port in PORTS:
                self.assertTrue((sockets / f"{port}.sock").is_socket())
            self.assertEqual(control("leds"), "0;0")
            control("link", "wan", "down")
            control("link", "wan", "up")
            for name, pin in [("reset", 9), ("wps", 10)]:
                for state, pressed in [("down", True), ("up", False)]:
                    control("button", name, state)
                    with monitor(sockets) as send:
                        prop = {"path": "/machine/pinctrl", "property": f"{name}-button"}
                        self.assertIs(send("qom-get", prop), pressed)
                        level = (read_word(send, 0x1001F200) >> pin) & 1
                        self.assertEqual(level, int(not pressed))
            control("resume")
            uart("S")
            # The model samples LED levels on a separate timer.
            with monitor(sockets) as send:
                for _ in range(50):
                    if send("qom-get", {"path": "/machine", "property": "led-state"}) == "1;1":
                        break
                    time.sleep(0.02)
                else:
                    self.fail("Guest GPIO writes did not light both LEDs")
            control("reset")
            uart("SS")
            control("pause")
            self.assertEqual(control("status")["status"], "paused")

    def test_isolated_ports_forward_frames_and_honor_link_state(self):
        # Exercise the switch before any guest configures VLANs.
        directory = sandbox(self)
        args = ["--boot", "sd", "--sd", media(directory, "sd")]
        with run_vm(directory, args) as (sockets, uart, _), ExitStack() as stack:
            peers = []
            for name in PORTS:
                peer = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
                peer.settimeout(3)
                peer.connect(str(sockets / f"{name}.sock"))
                peers.append(peer)
            with monitor(sockets) as send:
                send("cont")
                uart("S")
                for source, peer in enumerate(peers):
                    target = (source + 1) % len(peers)
                    for up in [False, True]:
                        send("set_link", {"name": PORTS[target], "up": up})
                        frame = bytearray(60)
                        frame[:6] = b"\xff" * 6  # Broadcast destination
                        frame[6], frame[11] = 0x02, source + 1
                        frame[12:14] = b"\x88\xb5"  # Local experimental EtherType
                        frame[14] = int(up)
                        packet = struct.pack(">I", len(frame)) + frame
                        peer.sendall(packet)
                        # On reconnection the first frame must be the new one.
                        # A queued frame from the down state has a different byte.
                        for i, receiver in enumerate(peers):
                            if i == source or (not up and i == target):
                                continue
                            received = bytearray()
                            while len(received) < len(packet):
                                chunk = receiver.recv(len(packet) - len(received))
                                self.assertTrue(chunk, f"{PORTS[i]} disconnected")
                                received.extend(chunk)
                            self.assertEqual(received, packet, PORTS[i])
