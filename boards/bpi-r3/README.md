# Banana Pi BPI-R3

The [profile](board.json) targets the standard MT7986A board on a Linux
x86-64 host. It combines the upstream `mt7986-router` machine with the
[SD boot](../../patches/mediatek/mt7986-sd.patch) and
[dual-bus](../../patches/mediatek/mt7986-storage-mux.patch) extensions.
Run commands from the repository root after [building the emulator](../../README.md).
The default binary is `build/bpi-r3/qemu-system-aarch64`. Set
`QEMU_SYSTEM_AARCH64` to a different build's executable path to compare revisions.

## Launch and control

Use private, disposable raw images. The example paths stand for images you
provide. No firmware, system image, host bridge or external network is required
for the synthetic tests.

```sh
python3 tools/run.py list
python3 tools/run.py inspect bpi-r3
python3 tools/run.py bpi-r3 --boot sd --sd .local/sd.img --socket-dir .local/router
```

UART0 uses the foreground terminal. The launcher creates the socket directory with mode 0700, or chooses
a temporary directory and prints its name if you omit `--socket-dir`. Its parent
must exist. Keep the full socket paths under 108 bytes. Add `--paused` to wait
for `resume` before executing guest instructions.

Use a second terminal for board controls. `reset` requests an immediate system
reset. A button press changes a GPIO input until you release it. The guest
decides how to handle the press.

```sh
python3 tools/run.py control .local/router status
python3 tools/run.py control .local/router pause
python3 tools/run.py control .local/router resume
python3 tools/run.py control .local/router button wps down
python3 tools/run.py control .local/router button wps up
python3 tools/run.py control .local/router link wan down
python3 tools/run.py control .local/router link wan up
python3 tools/run.py control .local/router leds
python3 tools/run.py control .local/router reset
python3 tools/run.py control .local/router quit
```

The control client uses `qmp.sock`. Each port listens on its own QEMU stream
socket named after the port, for example `lan0.sock`. Use a separate peer per
socket. Frames carry a four-byte big-endian length prefix. Keep the directory
private. QMP can control the guest and access host resources.

## Boot selection and writes

Select the boot medium with `--boot` and supply its image. You may also attach
one image on the other bus. The supported pairs are SD + NOR, SD + NAND,
eMMC + NOR and eMMC + NAND. Either medium may boot. Change the selection
only while the machine is off.

| Option | Bus | Image format |
| --- | --- | --- |
| `--sd` | MSDC0 | Power-of-two byte length. SD boot header at sector 34. |
| `--emmc` | MSDC0 | Power-of-two total byte length including 4 MiB boot0, 4 MiB boot1 and the user area. |
| `--nor` | SPI0 CS0 | 32 MiB raw NOR, JEDEC ID `ef4019`. |
| `--nand` | SPI0 CS0 | 128 MiB NAND plus spare data, 132 MiB raw total. Each page uses 2048 + 64 bytes. ID `efaa21`. |

These are model geometries. Verify physical parts independently. The launcher
requires distinct regular files and rejects device nodes and final symlinks.
The default uses temporary overlays for both drives. Rebooting in the same
QEMU process keeps changes. Exiting QEMU discards them.

**`--persist` writes directly to every supplied image.** Use it only with
expendable copies. Allow the guest to finish writes and shut down before
quitting QEMU. The following separate launches share the same NAND image.

```sh
python3 tools/run.py bpi-r3 --boot sd --sd .local/sd.img --nand .local/nand.img --persist
python3 tools/run.py bpi-r3 --boot nand --emmc .local/emmc.img --nand .local/nand.img --persist
```

## Wiring and verification

The [Linux board description](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/mediatek/mt7986a-bananapi-bpi-r3.dts)
is the reference for the expected wiring. The tests check the virtual devices.
They establish no physical pin assignments or throughput figures.

| Component | Profile and limits |
| --- | --- |
| CPU, RAM and serial | Four Cortex-A53 cores, PAN extension disabled, 2 GiB DDR4, GICv3 and three UARTs. Only UART0 attaches to a terminal. |
| Ethernet | GMAC0 connects to MT7531. Ports 0–4 correspond to WAN and LAN0–3. GMAC1 is disabled. Neither SFP cage is modeled. |
| Inputs | Reset GPIO9 and WPS GPIO10 are active low. Switch IRQ is GPIO66. The switch reset pin requires [board revision checks](https://lists.infradead.org/pipermail/linux-mediatek/2024-July/081949.html). |
| Indicators | LED1 is green power on GPIO69 and LED2 is blue status on GPIO86, both active high. The LED query returns these signals in order. |
| Other devices | The profile enables the xHCI controller. USB endpoint support depends on build options. No wireless data path, thermal accuracy or PCIe storage is claimed. |

```sh
python3 -m unittest discover -s tests -v
```

The [board checks](../../tests/test_board.py) inspect QMP objects, read
button levels from the GPIO input register and observe both LEDs after the
guest sets their output levels. They exchange frames on all five ports with
the switch in its reset configuration. A guest OS may subsequently isolate
those ports with VLANs.
The [storage checks](../../tests/test_storage.py) use [synthetic AArch64
payloads](../../tests/board_lab.py), one UART marker per medium. They verify
selection at boot and reset, write probes at the block layer, restart with a
different boot choice and inspect the data that BootROM loads into SRAM.
Real firmware enumeration, guest flash drivers and power-loss behavior require
separate checks.
