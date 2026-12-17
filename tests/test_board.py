# SPDX-License-Identifier: GPL-2.0-or-later
import json
import signal
import socket
import stat
import struct
import subprocess
import time
import unittest
from contextlib import ExitStack, contextmanager
from unittest.mock import DEFAULT, patch

from board_lab import PORTS, RUN, device_types, media, monitor, read_word, run_vm, sandbox
from tools import run


def cli(*args, check=True):
    return subprocess.run([*RUN, *args], check=check, capture_output=True, text=True, timeout=5)


@contextmanager
def connect(sockets, name):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(3)
        peer.connect(str(sockets / f"{name}.sock"))
        yield peer


def broadcast(peer, source, marker):
    frame = bytearray(60)
    frame[:6] = b"\xff" * 6
    frame[6], frame[11] = 0x02, PORTS.index(source) + 1
    frame[12:14] = b"\x88\xb5"  # Local experimental EtherType
    frame[14] = marker
    packet = struct.pack(">I", len(frame)) + frame
    peer.sendall(packet)
    return packet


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

    def test_cancellation_during_startup_cleans_up_the_vm_and_sockets(self):
        directory = sandbox(self)
        sockets = directory / "sockets"
        args = ["--boot", "sd", "--sd", str(media(directory, "sd")), "--socket-dir", str(sockets)]
        original = signal.getsignal(signal.SIGTERM)

        def cancel(*args, **kwargs):
            # Deliver SIGTERM at an exact point in startup without timing sleeps.
            handler = signal.getsignal(signal.SIGTERM)
            self.assertIsNot(handler, original)
            handler(signal.SIGTERM, None)
            return DEFAULT

        with patch("tools.run.subprocess.Popen") as popen, patch("tools.run.print") as announce:
            announce.side_effect = cancel
            self.assertNotEqual(run.launch(args), 0)
            popen.assert_not_called()
            self.assertFalse(sockets.exists())
            self.assertIs(signal.getsignal(signal.SIGTERM), original)

            announce.side_effect = None
            popen.side_effect = cancel
            vm = popen.return_value.__enter__.return_value
            vm.wait.return_value = -signal.SIGTERM
            self.assertEqual(run.launch(args), -signal.SIGTERM)
            vm.terminate.assert_called_once_with()
            vm.wait.assert_called_once_with(timeout=3)
            self.assertFalse(sockets.exists())
            self.assertIs(signal.getsignal(signal.SIGTERM), original)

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

    def expect_frame(self, receiver, packet, name):
        received = bytearray()
        while len(received) < len(packet):
            chunk = receiver.recv(len(packet) - len(received))
            self.assertTrue(chunk, f"{name} disconnected")
            received.extend(chunk)
        self.assertEqual(received, packet, name)

    def test_lan_forwarding_survives_unplugged_wan_controls_and_reconnection(self):
        directory = sandbox(self)
        args = ["--boot", "sd", "--sd", media(directory, "sd")]
        with (
            run_vm(directory, args) as (sockets, uart, _),
            connect(sockets, "lan0") as lan0,
            connect(sockets, "lan1") as lan1,
        ):
            cli("control", sockets, "resume")
            uart("S")
            for cycle in range(2):
                # The WAN stream has no peer on first launch or after unplugging.
                for up in [False, True]:
                    cli("control", sockets, "link", "wan", "up" if up else "down")
                    packet = broadcast(lan0, "lan0", cycle * 2 + int(up))
                    self.expect_frame(lan1, packet, "lan1")
                with connect(sockets, "wan") as wan:
                    packet = broadcast(wan, "wan", cycle)
                    self.expect_frame(lan0, packet, "lan0")
                    self.expect_frame(lan1, packet, "lan1")
                    packet = broadcast(lan1, "lan1", cycle)
                    self.expect_frame(wan, packet, "wan")
                    self.expect_frame(lan0, packet, "lan0")

    def test_isolated_ports_forward_frames_and_honor_link_state(self):
        # Exercise the switch before any guest configures VLANs.
        directory = sandbox(self)
        args = ["--boot", "sd", "--sd", media(directory, "sd")]
        with run_vm(directory, args) as (sockets, uart, _), ExitStack() as stack:
            peers = {name: stack.enter_context(connect(sockets, name)) for name in PORTS}
            cli("control", sockets, "resume")
            uart("S")
            for index, source in enumerate(PORTS):
                target = PORTS[(index + 1) % len(PORTS)]
                for up in [False, True]:
                    cli("control", sockets, "link", target, "up" if up else "down")
                    packet = broadcast(peers[source], source, int(up))
                    # On reconnection the first frame must be the new one.
                    # A queued frame from the down state has a different byte.
                    for name, receiver in peers.items():
                        if name != source and (up or name != target):
                            self.expect_frame(receiver, packet, name)
