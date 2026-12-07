<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Wi-Fi diagnostics

Developer tools for bringing up the BCM4334 Wi-Fi chip under the bare Linux kernel, before
Android is involved. They build a small ramdisk with static `iw` and `wpa_supplicant`, the
stock firmware from your own phone and two scripts that scan and join a network and judge
each step. Nothing here is needed to run the product, and the tools are unsupported.

They are useful when the Wi-Fi driver does not come up after a handoff (power pin, SDIO bus,
host-wake interrupt, firmware load) and when porting to another BB10 phone with a Broadcom
SDIO chip.

## How it fits

The Wi-Fi driver is in both Android kernel configurations. These tools need the test
configuration (`q20_android_test_defconfig`, see `kernel/msm8960`), because only it has a
built-in initramfs with busybox and a shell on the USB serial port. The kernel unpacks a
second ramdisk from the boot bundle on top of it. That second ramdisk is what
`mk-wifi-initrd.py` builds; it adds:

| Path in the ramdisk | Source |
|---|---|
| `/vendor/etc/wifi/bcmdhd_sta.bin` | stock Wi-Fi firmware, staged by `stage-wifi-firmware.sh` |
| `/vendor/etc/wifi/nvram_net.txt` | stock NVRAM calibration text, staged by the same script |
| `/bin/iw` | `build-iw.sh` |
| `/bin/wpa_supplicant` | `build-wpa.sh` |
| `/bin/wscan` | `initrd/wscan`: one scan, judged step by step (event wait, network count, interrupt counters) |
| `/bin/wjoin`, `/bin/wifi-udhcpc` | `initrd/wjoin`: join a WPA/WPA2-PSK or open network, DHCP, ping the router; `wjoin -d` leaves |
| `/bin/mdev`, `/bin/wifi-auto` | only with `--auto`: run `wscan` once at boot when the command line has `q20wifi.auto` |

`wscan` and `wjoin` never print a network name or a full address. `wjoin` reads the network
name and passphrase from standard input and keeps them in RAM only.

## Inputs

- Docker and the `bb2droid-kernel-build` image (created by `kernel/msm8960/build.sh`).
- Network access for the builds. Sources are pinned by URL and sha256:

  | File | Component | Version | Licence |
  |---|---|---|---|
  | `iw.source` | iw | 4.9 | ISC |
  | `iw.source` | libnl | 3.2.25 | LGPL-2.1 |
  | `wpa.source` | wpa_supplicant | 2.10 | BSD-3-Clause |

- The root file system of the stock BB10 image of **your own phone**, extracted to a folder
  (it must contain `lib/firmware/bcm/` and `lib/firmware/bluetooth/`).

## Build

```sh
sh tools/wifi-diagnostics/build-iw.sh
sh tools/wifi-diagnostics/build-wpa.sh
sh tools/wifi-diagnostics/stage-wifi-firmware.sh /path/to/extracted-stock-rootfs
python3 -I tools/wifi-diagnostics/mk-wifi-initrd.py            # add --auto for the boot-time scan
```

The binaries and the ramdisk go to `tools/wifi-diagnostics/out/`, the firmware to
`local/firmware/`. Both folders are git-ignored.

To use the ramdisk, name `out/wifi-initrd.cpio.gz` as `initrd_file` (with an `initrd` load
address) in the boot-parameter file given to `kernel/msm8960/make-atags.py`, add
`q20_wifi=on` (or `q20_wifi=debug`) to the command line, and build the boot bundle from that.

## Firmware files

`stage-wifi-firmware.sh` only copies files from the folder you give it; it downloads nothing.
The firmware, the Bluetooth patch file and the NVRAM text belong to BlackBerry and Broadcom.
The project does not ship them and cannot give permission to redistribute them: keep
`local/firmware/` and any ramdisk built from it on your own machine.

The script stops if the Wi-Fi firmware or the Bluetooth patch file differs from the one in
BB10 10.3.3.3216. The NVRAM text is calibration data for the board; its checksum is compared
too, but a difference only prints a notice and the file is staged as it is. The Wi-Fi address
is not taken from the NVRAM: it is passed on the kernel command line
(`androidboot.wifimacaddr=`) at boot. Do not write it into any file of the repository.

`local/firmware/android/` holds the same bytes under the names the Android vendor image uses
(`vendor/etc/wifi/bcmdhd_sta.bin`, `bcmdhd_apsta.bin`, `nvram_net.txt`,
`vendor/firmware/BCM4334B0.hcd`).

### Alternative firmware

If the stock firmware (6.20.177.32) misbehaves with the kernel's bcmdhd driver, the
`brcm/brcmfmac4334-sdio.bin` file (6.10.0.0) of the linux-firmware repository can be tried for
comparison. Download it yourself to `local/firmware/alt/linux-firmware/brcmfmac4334-sdio.bin`
and build the ramdisk with `--fw alt`; the script checks its sha256. The NVRAM stays the stock
file with either firmware.

## Kernel command-line switches

Wi-Fi is off unless asked for. These need no rebuild:

| Switch | Meaning |
|---|---|
| `q20_wifi=off`, or no switch | The SDIO controller, `bcmdhd_wlan` and the GPIO chip are not registered or read |
| `q20_wifi=on` | Registered. The pin, clock and controller state found at the handoff is logged and kept in `/proc/q20_wifi`; the chip's power pin is pulsed low for 100 ms before bcmdhd takes over |
| `q20_wifi=debug` | `on`, plus a record of SDIO requests (for a chip that does not answer) |
| `q20_wlan_irq=rising` or `=level` | Changes the trigger of the host-wake interrupt. The default is the falling edge, as BB10 uses; `level` is high level |
| `bcmdhd.dhd_poll=1 bcmdhd.dhd_intr=0` | Poll instead of using the interrupt, when the host-wake line is in doubt |
| `bcmdhd.firmware_path=… bcmdhd.nvram_path=…` | Other file paths (after boot: `/sys/module/bcmdhd/parameters/`) |
| `bcmdhd.dhd_msg_level=0x…` | Driver log level (errors only by default) |
| `q20init.wifiscan` | The built-in initramfs runs its own `wifiscan` once at boot. Do not combine with `q20wifi.auto` |

## Test

There is no host test. The scripts are checked on the phone: boot the diagnostic kernel with
the ramdisk, open the USB serial shell, run `wscan`, then `wjoin`. Each prints `PASS` or `FAIL`
lines with the step that failed, and the same lines go to the kernel log.
