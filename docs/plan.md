# OpenLepus Emulator development plan

The first target is a standard Banana Pi BPI-R3 on Linux x86-64. The consumer is [OpenLepus OS](https://github.com/openlepus/openlepus). Keep firmware, system images, lab identities and application assertions with the consumer. Bring in hardware models from pinned upstream sources and maintain small changes for gaps that matter to tests.

## Milestones

The estimates assume one engineer familiar with QEMU and Linux, reuse of the existing SD implementation, and access to suitable firmware. The ranges exclude the board port of Web Rescue and provisioning physical hardware. The initial scope is M0 through M2. Version numbers are targets, not published releases.

| Milestone | Target | Engineer days | Exit evidence |
| --- | --- | ---: | --- |
| [M0 · Reproducible builds](https://github.com/openlepus/emulator/milestone/1) | 0.1.0 | 2–4 | Build from verified upstream sources with a documented license inventory and repeatable CI. |
| [M1 · Virtual BPI-R3](https://github.com/openlepus/emulator/milestone/2) | 0.2.0 | 3–5 | Boot a disposable microSD image and exercise wired networking and board controls on Linux x86-64. |
| [M2 · Boot media selection](https://github.com/openlepus/emulator/milestone/3) | 0.3.0 | 3–6 | Select a boot source independently of two populated buses and verify the storage combinations. |
| [M3 · Installation and recovery](https://github.com/openlepus/emulator/milestone/4) | 0.4.0 | 3–6 | Control interrupted writes, power and links on disposable media for recovery tests. |
| [M4 · Hardware validation](https://github.com/openlepus/emulator/milestone/5) | 0.5.0 | 3–5 | Compare the same checks on an isolated board and in emulation. Record differences and limits. |
| [M5 · Release readiness](https://github.com/openlepus/emulator/milestone/6) | 1.0.0 | 2–4 | Stabilize the interface and prepare reproducible source and binary packaging for maintainer review. |

## Review order

M0 and M1 deliver the virtual board and checks. Keep the current OpenLepus implementation until the [M2 release](releases.md) is published. Then complete the downstream cutover in #8. Review the isolated boot and LAN results against [the original experiment](https://github.com/openlepus/openlepus/pull/157). M2 adds the storage combinations before modeling failure during installation. M4 can start as soon as a recoverable physical board is available. M5 requires a separate release decision.

### M0 · Reproducible builds

- [EMU-01 · Set up the repository and licensing policy](https://github.com/openlepus/emulator/issues/1). Keep board code, third-party notices and community guidance in the emulator repository.
- [EMU-02 · Pin and verify the upstream sources](https://github.com/openlepus/emulator/issues/2). Track exactly which sources enter the emulator build.
- [EMU-03 · Build Filogic QEMU independently](https://github.com/openlepus/emulator/issues/3). Build a minimal AArch64 system emulator on a clean Linux x86-64 host.
- [EMU-04 · Port MT7986 microSD boot support](https://github.com/openlepus/emulator/issues/4). Carry the SD boot extension from openlepus/openlepus#157 with traceable source and licensing.

### M1 · Virtual BPI-R3

- [EMU-05 · Define the standard Banana Pi BPI-R3 profile](https://github.com/openlepus/emulator/issues/5). Make the baseline board topology explicit and reproducible.
- [EMU-06 · Provide isolated launch and board controls](https://github.com/openlepus/emulator/issues/6). Offer a discoverable board interface for developers and tests.
- [EMU-07 · Run repeatable model checks in CI](https://github.com/openlepus/emulator/issues/7). Exercise device creation, control and storage independently of private firmware.
- [EMU-08 · Use a published emulator release in OpenLepus](https://github.com/openlepus/emulator/issues/8). Wait for a stable release, pin the published runtime and verify parity with openlepus/openlepus#157.

### M2 · Boot media selection

- [EMU-09 · Separate BPI-R3 boot selection from attached media](https://github.com/openlepus/emulator/issues/9). Connect one MMC device and one SPI device concurrently on MT7986.
- [EMU-10 · Exercise storage combinations and persistence](https://github.com/openlepus/emulator/issues/10). Verify the R3 storage selections with independent images for both buses.
- [EMU-14 · Deliver versioned release artifacts](https://github.com/openlepus/emulator/issues/15). Verify the Linux runtime, corresponding source and checksums. Publish after merge and maintainer approval, before the OpenLepus migration.

### M3 · Installation and recovery

- [EMU-11 · Exercise recovery after interrupted installation](https://github.com/openlepus/emulator/issues/11). Provide reproducible failure controls to the recovery suite in openlepus/openlepus#14.

### M4 · Hardware validation

- [EMU-12 · Compare the model with an isolated reference board](https://github.com/openlepus/emulator/issues/12). Reuse assertions across QMP and serial-controlled targets after openlepus/openlepus#13.

### M5 · Release readiness

- [EMU-13 · Prepare a reproducible Linux release for review](https://github.com/openlepus/emulator/issues/13). Define the compatibility boundary and assemble a reviewable release candidate.

## Verification boundaries

- Test isolated device behavior first, then guest firmware, then the physical board. Keep evidence for each separate. A boot marker establishes selection of a boot medium only.
- The storage matrix pairs SD or eMMC with NOR or NAND. Test both directions. Never assume a running SD guest can access eMMC simultaneously.
- Only use disposable virtual media. On hardware, the first milestone is a reversible TF boot without writes to factory media. Follow the [hardware pilot](https://github.com/openlepus/openlepus/issues/13).
- SFP management, full radio emulation, thermal control, hardware I²C, PCIe, SATA and additional host platforms are deferred. Review each when a consumer test needs it. Use Linux mac80211_hwsim for wireless service tests and physical radios for qualification.
