# OpenLepus Emulator

**AI development disclosure**

AI agents developed all of the original work in this repository, including the emulator extensions, build tools, tests and documentation. QEMU, router-emulator and other upstream components remain the work of their respective authors. See the [source and license inventory](THIRD_PARTY_NOTICES.md).

Build and test a virtual Banana Pi BPI-R3 on Linux x86-64. The board combines QEMU 10.1.0, the ARM device models from [router-emulator](https://github.com/stavultras/router-emulator) and OpenLepus patches for microSD boot and simultaneous SPI and MMC storage. The [OpenLepus OS](https://github.com/openlepus/openlepus) checkout is optional.

## Release artifacts

Releases follow [Semantic Versioning](docs/releases.md#semantic-versioning). Each [published version](https://github.com/openlepus/emulator/releases) pairs the Linux x86-64 runtime with matching source and SHA-256 checksums. See [installation and verification](docs/releases.md). OpenLepus OS may adopt a version only after publication. Development builds and CI artifacts are for emulator validation.

## Build and test

Use the [development guide](docs/development.md) for host packages. Build and control scripts use the Python standard library. Run these commands from the repository root. The tests generate disposable images and require no router firmware.

```sh
python3 tools/build.py --jobs 5 bpi-r3
python3 tools/run.py list
python3 tools/run.py inspect bpi-r3
python3 -m unittest discover -s tests -v
```

The executable defaults to `build/bpi-r3/qemu-system-aarch64`. The [board profile](boards/bpi-r3/board.json) describes a four-core MT7986, 2 GiB DDR4, MT7531 with five copper ports, UART, buttons and LEDs.

For an independent guest check, [boot the official OpenWrt SD image](docs/hardware-coverage.md#openwrt-reference-boot) in normal and recovery modes. This optional test uses a local archive and checks the running system over UART.

## Boot a private image

Supply your own raw BPI-R3 test images. For example, use an SD image with the preloader header at sector 34 and optionally a 32 MiB SPI-NOR test file.

```sh
python3 tools/run.py bpi-r3 --boot sd --sd ./sd.img
python3 tools/run.py bpi-r3 --boot sd --sd ./sd.img --nor ./nor.img
```

UART0 uses the terminal. Each port and the monitor use separate local Unix sockets. Writes go to temporary overlays unless you explicitly choose `--persist`. Use only expendable regular files. Never use a physical disk, personal data or a production device identity. See [board controls](boards/bpi-r3/README.md).

## Scope

The [coverage guide](docs/hardware-coverage.md) separates device creation, boot-source selection, guest behavior and hardware evidence. Radio, SFP and physical flash failure behavior remain outside the baseline. See the [development plan](docs/plan.md), [issues](https://github.com/openlepus/emulator/issues) and [contribution guide](CONTRIBUTING.md).

## License

Original model changes, build scripts and harness code use [GPL-2.0-or-later](LICENSE). The combined QEMU executable is covered by GPL version 2. See [third-party notices](THIRD_PARTY_NOTICES.md) for file-specific terms. System images and firmware are separate and are not included.
