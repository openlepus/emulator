# Standard BPI-R3 coverage

The model targets the [standard board](https://docs.banana-pi.org/en/BPI-R3/BananaPi_BPI-R3) and [Linux wiring](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/mediatek/mt7986a-bananapi-bpi-r3.dts). This table distinguishes executable checks from things only a physical board can establish. A register that returns a plausible value may still hide a real driver failure.

| Area | Evidence available in this repository | Limit |
| --- | --- | --- |
| CPU, memory, interrupt controller | QMP identifies four A53s, 2 GiB and GICv3. The profile disables the upstream PAN extension. | DDR training and clock registers are simplified. No cycle or performance accuracy claim. |
| Boot ROM and media | UART markers identify the selected BL2 on boot and reset. Block writes test overlay isolation and persistence. | The ROM interprets headers. It cannot verify the behavior of proprietary ROM code. No flash wear, torn writes or physical power-loss qualification. |
| UART, LEDs, buttons | UART0, LED state, GPIO inputs and monitor control are observable. | Pin polarity and labels need a board revision check. |
| MT7531 | Five isolated Ethernet backends, QMP link control and DSA paths in the device model. | Confirm physical cable order and switch reset. Switch IRQ is GPIO66. Linux describes GPIO5 for reset but [the schematic discussion](https://lists.infradead.org/pipermail/linux-mediatek/2024-July/081949.html) points to GPIO32. |
| USB | The xHCI controller is visible. | No guarantee of downstream USB devices, host pass-through or physical port wiring. |
| Wi-Fi, SFP and PCIe | WMAC initialization is partial. | No RF traffic, SFP cage hotplug, or MT7986 PCIe root port. Use independent wireless service tests and real hardware. |
| Temperature and power | Thermal status is synthetic. | Fan curves, cold starts, PMIC behavior and offload performance require hardware. |

## Validation tiers

1. The public suite uses generated markers on isolated images. It checks both directions of SD + NOR, SD + NAND, eMMC + NOR and eMMC + NAND. No guest firmware is downloaded.
2. The [OpenLepus guest tests](https://github.com/openlepus/openlepus/pull/157) use a private virtual SD card. Check U-Boot, Linux, PID 1, local HTTPS with WAN disconnected, DHCP renewal, DNS, NAT and restart. Record the executable revision and any skipped or failed tests.
3. For firmware testing on dual media, ensure that the selected bootloader and kernel have the appropriate drivers, partition tables and [matching device tree overlays](https://github.com/torvalds/linux/blob/v6.19/arch/arm64/boot/dts/mediatek/Makefile#L15-L44). Verify writes by reopening expendable files. Never use lab images on a physical board.
4. Compare on a real unit under [the board pilot](https://github.com/openlepus/openlepus/issues/13). No hardware comparisons have been completed in this repository.

## OpenWrt reference boot

Download `openwrt-25.12.6-mediatek-filogic-bananapi_bpi-r3-sdcard.img.gz` from the [OpenWrt release directory](https://downloads.openwrt.org/releases/25.12.6/targets/mediatek/filogic/). Verify its signed checksums and keep it locally. The [optional serial test](../tests/openwrt.py) also checks the archive digest before expanding a temporary sparse 4 GiB card. No firmware is included or fetched by CI.

```sh
OPENWRT_SD_GZ=.local/openwrt-25.12.6-mediatek-filogic-bananapi_bpi-r3-sdcard.img.gz python3 tests/openwrt.py -v
```

The normal boot must select `rootdisk-sd`, map the FIT on `mmcblk0p7` to `/dev/fit0` and mount squashfs plus the writable overlay. Menu option 4 boots recovery with a tmpfs root. Each run probes the release, Linux version, PID 1, model and five wired interfaces plus both bridges from the serial shell. Guest port names do not establish physical jack order or prove packet forwarding.

The [OpenWrt bootloader](https://github.com/openwrt/openwrt/blob/main/package/boot/uboot-mediatek/patches/311-mt7986-select-rootdisk.patch) reads GPIO register `0x1001f6f0` bits 9–8 independently of the BootROM. A wrong value can leave a valid SD kernel waiting for `/dev/fit0`. The synthetic suite checks this register before and after reset for both boot directions.

## Dual-media lab checks

OpenWrt U-Boot 2025.10 exercised reads and writes with all eight paired boot selections. A Linux 6.18.67 initramfs probe with SPI and MMC drivers checked both devices against the backing files. For SPI-first runs, the bootloader ran from SPI and loaded the kernel, device tree and initramfs from MMC. These runs do not establish that Linux can mount a root filesystem from SPI. Preserve the distinction between an erase-block test and an installed filesystem. U-Boot and Linux can use different UBI offsets, and volume recovery can overwrite raw markers.

## Cases to reproduce on hardware

- [LynxI SerDes polarity](https://github.com/torvalds/linux/commit/422b5233b607476ac7176bfa2a101b9a103d7653) can affect the physical link even when the model reports link up.
- Compare elapsed time with the [12,986,200 Hz timer correction](https://github.com/torvalds/linux/commit/1cf18e4b9815beaf0439c5b57b65b45151c82ad7). The model configures 13 MHz.
- [The 64 KiB ramoops region](https://github.com/torvalds/linux/commit/5b748eb481caf88e7f0b3c763dbc6247a59f6e21) needs a guest with pstore enabled and memory that survives the complete warm-reset sequence.
