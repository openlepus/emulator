# Sources and licenses

Original device changes, board definitions, Python tools, harness code, documentation and tests are offered under GPL-2.0-or-later unless a file specifies otherwise. See [GPL version 2](LICENSE).

## Source inventory

The [source manifest](sources/qemu.sha256) records the exact archive SHA-256 digests and revisions. Source archives are downloaded at build time. Copyright notices and specific terms in those trees continue to apply.

| Project | Revision and origin | Use and terms |
| --- | --- | --- |
| QEMU | [10.1.0 · Fabrice Bellard and QEMU contributors](https://github.com/qemu/qemu/blob/f8b2f64e2336a28bf0d50b6ef8a7d8c013e9bcf3/LICENSE) | The combined emulator is GPL version 2. Individual files retain their terms, including BSD-2-Clause for hw/sd/sd.c, MIT for the serial implementation and LGPL-2.1-or-later for xHCI. |
| router-emulator | [6308a77 · Dmitry Mostovoy, Fil Dunsky and contributors](https://github.com/stavultras/router-emulator/blob/6308a77ad567d98c723de39413eb7c84bb8ff4c5/README.md#L733-L737) | GPL-2.0-or-later. Only hw/arm and target/arm changes from the numbered patch series are applied. The original patch headers identify individual authors. |
| keycodemapdb | [f5772a6 · QEMU contributors](https://github.com/qemu/keycodemapdb/tree/f5772a62ec52591ff6870b7e8ef32482371f22c6) | Keymap data and generator. GPL-2.0-or-later or BSD-3-Clause. |
| SoftFloat | [b64af41 · Regents of the University of California](https://github.com/qemu/berkeley-softfloat-3/blob/b64af41c3276f97f0e181920400ee056b9c88037/COPYING.txt) | QEMU subproject. BSD-3-Clause. |
| TestFloat | [e7af975 · Regents of the University of California](https://github.com/qemu/berkeley-testfloat-3/blob/e7af9751d9f9fd3b47911f51a5cfd08af256a9ab/COPYING.txt) | QEMU test subproject. BSD-3-Clause. |
| OpenLepus OS | [microSD change](https://github.com/openlepus/openlepus/blob/ce0babb88adb8e6b6c8a9ad6ea3c87c9ec8c6b34/platform/boards/bpi-r3/mt7986-sd.patch) | OpenLepus contributors. The device change is carried under the Filogic files' GPL-2.0-or-later terms. |

## Local changes

The first Filogic patch adds the BPI-R3 SD boot layout, connects a QEMU SD card to MSDC0 and stops boot on a failed MMC payload read. The second changes how MT7986 selects the boot source when both buses are populated. Both modify GPL-2.0-or-later Filogic files. The board profile uses factual pin assignments from the [Linux device tree](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/mediatek/mt7986a-bananapi-bpi-r3.dts).

The [standalone build patch](patches/qemu/no-guest-firmware.patch) skips QEMU's guest firmware and graphical keymap targets. The [distribution lock](sources/bundle.sha256) identifies the following inputs in the corresponding source, prepared by OpenLepus contributors on 2026-12-18.

- QEMU retains its build sources, scripts, notices, offline Python wheels and UI assets. The archive omits `pc-bios`, test data, sample disk images, selected disk test outputs and prebuilt Linux user-mode vDSOs.
- router-emulator retains the upstream README, license and numbered QEMU patch series, including author headers. Its tools and firmware files are omitted.
- keycodemapdb, SoftFloat and TestFloat remain byte-for-byte copies of their upstream archives.

## Before distribution

Review every new input and applicable license before accepting it. Preserve upstream notices and mark changes with their dates. For a binary release, supply complete matching source, all applied patches, build and installation scripts, required notices and license texts alongside the binaries. Audit the actual linked dependencies separately. A list of download links alone is insufficient. Guest images, boot firmware and radio firmware require their own review. None is bundled here.
