# SPDX-License-Identifier: GPL-2.0-or-later
import os
import subprocess
import unittest

from board_lab import (
    GFH_OFFSET, MARKER, ROOT, device_types, media, monitor, probe_offset, read_word, run_vm, sandbox,
)


def sector(path, kind):
    with path.open("rb") as image:
        image.seek(probe_offset(kind))
        return image.read(512)


class StorageTests(unittest.TestCase):
    def test_machine_rejects_unsupported_combinations_without_launcher(self):
        qemu = os.environ.get("QEMU_SYSTEM_AARCH64") or ROOT / "build/bpi-r3/qemu-system-aarch64"
        for flash, reason in [
            ("sd,secondary-flash=emmc", "one of nor/nand"),
            ("nor,secondary-flash=nand", "one of nor/nand"),
            ("nand,secondary-flash=invalid", "one of nor/nand"),
            ("sd,secondary-flash=nor,flash2-id=efaa21", "incompatible"),
            ("emmc,secondary-flash=nand,nand-spi=1", "incompatible"),
            ("sd,secondary-flash=nor", "requires -drive"),
        ]:
            with self.subTest(flash=flash):
                result = subprocess.run(
                    [qemu, "-M", f"mt7986-router,flash-type={flash}", "-S",
                     "-nodefaults", "-no-user-config", "-display", "none", "-nic", "none"],
                    capture_output=True, text=True, timeout=5,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(reason, result.stderr)

    def test_invalid_sd_header_cannot_fall_back_to_valid_nor(self):
        directory = sandbox(self)
        sd = media(directory, "sd")
        nor = media(directory, "nor")
        args = ["--boot", "sd", "--sd", sd, "--nor", nor]
        for header in [b"", b"EMMC_BOOT"]:
            with self.subTest(header=header):
                with sd.open("r+b") as image:
                    image.seek(34 * 512)
                    image.write(header.ljust(512, b"\0"))
                with run_vm(directory, args) as (sockets, _, diagnostic):
                    diagnostic("BROM: missing SDMMC_BOOT at LBA 34")
                    # Neither device should supply a BL2 to SRAM.
                    with monitor(sockets) as send:
                        self.assertEqual(read_word(send, 0x200000), 0)

    def test_truncated_sd_bl2_does_not_install_a_jump(self):
        directory = sandbox(self)
        sd = media(directory, "sd")
        # Keep both headers valid but let the declared BL2 extend past the card.
        with sd.open("r+b") as image:
            image.seek(GFH_OFFSET["sd"] + 0x20)
            image.write((96 * 1024).to_bytes(4, "little"))
            image.truncate(32 * 1024)
        args = ["--boot", "sd", "--sd", sd]
        with run_vm(directory, args) as (sockets, _, diagnostic), monitor(sockets) as send:
            self.assertEqual(read_word(send, 0x10), 0)  # BootROM jump target
            self.assertEqual(read_word(send, 0x200000), 0)  # BL2 load address
            diagnostic("BROM: failed to read BL2 image")

    def check_straps(self, send, boot):
        # OpenWrt U-Boot chooses /chosen/rootdisk from GPIO BOOTSTRAP[9:8].
        # A valid BL2 in SRAM alone cannot establish that Linux finds its root.
        code = {"nor": 0, "nand": 1, "emmc": 2, "sd": 3}[boot]
        self.assertEqual((read_word(send, 0x1001F6F0) >> 8) & 3, code)

    def check_pair(self, card, flash):
        directory = sandbox(self)
        mmc = media(directory, card)
        spi = media(directory, flash)
        for boot, persist, expected in [
            (card, True, 0),
            (flash, False, 0x52525252),
            (card, False, 0x31313131),
        ]:
            args = ["--boot", boot, f"--{card}", mmc, f"--{flash}", spi]
            if persist:
                args.append("--persist")
            with run_vm(directory, args) as (sockets, uart, _), monitor(sockets) as send:
                types = device_types(send)
                self.assertIn("child<sd-card>" if card == "sd" else "child<emmc>", types)
                self.assertIn("child<mtk-msdc>", types)
                self.assertIn(f"child<mtk-spi{flash}>", types)
                blocks = send("query-block")
                self.assertEqual(sorted(b["device"] for b in blocks), ["mtd0", "sd0"])
                for block in blocks:
                    self.assertEqual(block["inserted"]["drv"], "raw" if persist else "qcow2")

                # Both devices have a valid synthetic image. Check the loaded
                # sector and the selected UART marker on cold boot and reset.
                self.check_straps(send, boot)
                self.assertEqual(read_word(send, 0x200200), expected)
                send("cont")
                uart(MARKER[boot])
                send("system_reset")
                uart(MARKER[boot] * 2)
                send("stop")
                self.check_straps(send, boot)
                self.assertEqual(read_word(send, 0x200200), expected)

                # Check block persistence independently of guest flash drivers
                # and erase/program timing. Only the first launch may persist.
                for device, kind, pattern in [("sd0", card, "0x31"), ("mtd0", flash, "0x52")]:
                    fill = pattern if persist else "0xdd"
                    for op in [f"write -P {fill} {probe_offset(kind)} 512", "flush"]:
                        command = f'qemu-io {device} "{op}"'
                        result = send("human-monitor-command", {"command-line": command})
                        self.assertEqual(result, "", command)
            self.assertEqual(sector(mmc, card), b"\x31" * 512)
            self.assertEqual(sector(spi, flash), b"\x52" * 512)

    def test_sd_nor_boot_reset_and_persistence(self):
        self.check_pair("sd", "nor")

    def test_sd_nand_boot_reset_and_persistence(self):
        self.check_pair("sd", "nand")

    def test_emmc_nor_boot_reset_and_persistence(self):
        self.check_pair("emmc", "nor")

    def test_emmc_nand_boot_reset_and_persistence(self):
        self.check_pair("emmc", "nand")
