<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Boot configuration for the BlackBerry Classic

A boot configuration is the input from which `kernel/msm8960/make-atags.py` makes the boot
parameters (the ATAG list: memory banks, kernel command line, ramdisk location) that the
payload hands to the Linux kernel after the handoff. There are two:

| File | What it is |
|---|---|
| `default.json` | The configuration the tools use unless told otherwise. No shell on the USB port |
| `development.json` | The same with `androidboot.q20.usb=acm` added: Android offers a root shell on the USB port **without any authentication**. For a phone that is only used for development |

The two files differ in that one switch and in nothing else. Both are JSON and therefore
carry no licence header; they are covered by the repository's Apache-2.0 licence.

> **Warning: `development.json`.** A phone booted with it gives a root shell to whoever
> connects a USB cable, also before `/data` is mounted and while the screen is locked. Do
> not use it on a phone that carries personal data or leaves your desk.

## Keys

| Key | Meaning |
|---|---|
| `load_addr` | Physical address at which the loader places the boot parameters (`0x90000100`) |
| `zimage` | Physical address at which the kernel image is loaded (`0x92000000`). Used for overlap checks only |
| `trace_object` | Physical address of the preserved-memory object the loader reserves. The tool derives the `q20_ramcon=` value on the command line from it |
| `cmdline` | Kernel command line, see below |

The kernel that is going to be booted is not named in the file. Give it on the command
line, so that the tool can check the boot parameters against that very kernel (end of the
unpacked kernel, address of the early-trace page compiled into the image, RAM console
defaults):

```sh
K=kernel/msm8960/out/<name>        # output folder of the kernel build
kernel/msm8960/make-atags.py build -c devices/classic/boot/default.json \
    --build-info $K/build-info.txt --kernel-config $K/kernel.config --zimage-file $K/zImage \
    [--initrd <address> --initrd-file <ramdisk>] \
    -o atags.bin --dump atags.txt
```

Without `--zimage-file` (or a size in `--zimage <address>,<size>`) the tool stops, because
it cannot check the kernel's load range. The three kernel files only feed the checks; the
bytes of the boot parameters depend on the keys above alone.

The command line contains nothing that identifies a particular phone: no serial number,
no MAC address, no IMEI. `androidboot.serialno=Q20LINEAGE` is a fixed placeholder, and
every address is a property of the model's memory map. The address of the parked core's
stub (`q20_park=`) differs from boot to boot and is appended when the boot bundle is made;
it is not in these files.

## Choosing a configuration

`bb10/loader/make-boot-bundle.sh` reads `default.json`; `BB2DROID_BUNDLE_CONFIG=<file>`
names another. The serial tools (`tools/serial`, and `watch.sh`, `serial-cmd.sh` and
`serial-push.sh` of `tools/host-run`) talk to the USB root shell, so they need a bundle made
from `development.json`.

What `default.json` does on the USB port: the action in `init.classic.usb.rc` that sets up
the serial gadget and starts the shell is tied to `androidboot.q20.usb=acm` and does not
run; the shell service stays disabled and its watcher is not started. The port is then
handled by the ordinary Android USB rules (adb or MTP as the system's USB setting says).

What `default.json` does not do:

- It does not make the phone a locked-down device. The other switches of the table below
  are the same in both files: SELinux is permissive, `/data` is unencrypted, input events
  are logged.
- `androidboot.verifiedbootstate=orange` stays, and with it init accepts the properties of
  a debug ramdisk. The ramdisk `android/ramdisk/mk-q20-ramdisk.py` makes by default is a
  debug ramdisk that turns on adb without authorisation; make it with `--no-debug` to
  avoid that.
- It has no effect when no Android ramdisk is in the bundle and the kernel is the test
  configuration (`q20_android_test_defconfig`): the `/init` built into that kernel opens a
  shell on the USB serial port by itself unless the command line has `q20init.usb=off`.

`default.json` has not been run on a phone yet; every recorded boot used the command line
that is now `development.json`.

## Kernel command-line switches

Switches named `q20_*`, `board_q20_*` and `kgsl.*` are read by the kernel
(`kernel/msm8960/patches`); `androidboot.X=Y` becomes the Android property `ro.boot.X` and
is acted on by init (`devices/classic/android/device/rootdir/etc/init.classic*.rc`). Every
`q20_*` feature is off when its switch is absent, unless noted.

### Switches that weaken security, safety or privacy

| Switch | What it does | What it weakens |
|---|---|---|
| `androidboot.q20.usb=acm` (only in `development.json`) | The USB port becomes a serial port (CDC ACM) instead of adb/MTP, and init runs a shell on it as root, restarted whenever it exits | **Root shell without any authentication** for whoever connects a USB cable, also before `/data` is mounted and while the screen is locked |
| `androidboot.selinux=permissive` | SELinux logs denials and blocks nothing (honoured on userdebug builds) | Mandatory access control is off |
| `androidboot.verifiedbootstate=orange` | Reports the device as unlocked. Nothing verifies the images on this phone. Init then also accepts the debug properties of a debug ramdisk (`android/ramdisk/mk-q20-ramdisk.py`) | No verified boot; enables the debug ramdisk's weakenings |
| `androidboot.q20.data=sd` | `/data` is partition 4 of the microSD card (formatted on first use when its first 4 KiB are zero). `ram` would use a tmpfs | User data is **not encrypted**, on a removable card |
| `q20_sd=rw` | Registers the microSD slot and allows writes. Accepted: `off`, `on` (read-only), `debug`, `rw`, `rw-debug` | The whole card is writable from Linux, including the first partition that BB10 uses |
| `q20_wdt_max=0` | The kernel pets the AP watchdog without a time limit. With a number N the pets stop after N seconds and the watchdog returns the phone to BB10 | A hung Android whose kernel timers still run is never reset; only a kernel that stops entirely is |
| `q20_kbd=full` | Keyboard, power key and side keys. Accepted: `off`, `ro`, `on`, `full` | The first key events after boot are printed to the kernel log (which lands in the preserved RAM console); may include a passcode |
| `q20_touch=on,debug` | Touch screen. `debug` prints the coordinates of the first contacts | Touch coordinates (possibly lock-screen input) in the kernel log |
| `q20_tpad=on,debug` | Optical trackpad. `debug` prints the first motion reports | Minor: relative movement in the kernel log |
| `androidboot.q20.logkmsg=1` | A root service copies selected logcat lines (boot progress, runtime errors, fatal messages) into the kernel log | App crash traces end up in the kernel log and the RAM console; one more long-running root process |
| `ignore_loglevel` | Standard kernel switch: every kernel message reaches the consoles | Nothing by itself; makes the lines above more complete |

For a phone in daily use, start from `default.json` and at least: drop `,debug` from
`q20_touch` and `q20_tpad`, drop `androidboot.q20.logkmsg`, and set `q20_wdt_max` to a
finite value together with `androidboot.q20.wdtguard=1`. SELinux enforcing, encryption of
`/data` and verified boot are not available in this port yet.

### Handoff, watchdogs and logging

| Switch | What it does |
|---|---|
| `q20_smp=boot` | Releases the parked core (the second CPU core) from its stub during kernel start-up. Accepted: `off`, `manual`, `boot`. Needs `q20_park=`, which is appended when the boot bundle is made |
| `q20_tz=pet` | The kernel keeps petting the TrustZone watchdog that BB10 used to feed; TrustZone resets the phone about ten minutes after the last pet and this watchdog cannot be turned off. Default `pet`; `off` leaves it alone |
| `q20_wdt=takeover` | The kernel reprograms the AP watchdog and pets it from a timer. `deadman` would never pet it, so the phone returns to BB10 when it expires |
| `q20_tft=pet` | Pets the PMIC watchdog, which would otherwise reset the phone under a minute after the handoff. Accepted: `leave`, `pet`, `off`, `none` |
| `q20_ramcon=0x40000@0xBFF3B000` | Size and physical address of the persistent kernel log (RAM console) in preserved memory. It survives a reset and can be read from BB10. `make-atags.py` rewrites this value from `trace_object` |
| `androidboot.q20.wdtguard=0` | `1` starts a service that reboots cleanly shortly before the `q20_wdt_max` deadline. Without a deadline it has nothing to do |

### Storage and connectivity

| Switch | What it does |
|---|---|
| `q20_sd_dma=on` | microSD transfers use the controller's DMA path, falling back to programmed I/O on failure |
| `q20_wifi=on` | Powers and registers the Wi-Fi chip (SDIO). Accepted: `off`, `on`, `debug` |
| `q20_bt=on` | Registers the Bluetooth UART and its rfkill switch |

### Display and graphics

| Switch | What it does |
|---|---|
| `q20_fb=takeover` | Takes over the panel as BB10 left it (no panel reset), draws the boot picture and creates the framebuffer device. Accepted: `off`, `takeover`, `reinit`, `snap`, `manual` |
| `fbcon=map:9` | Standard kernel switch: maps the text console to a framebuffer that does not exist, so that it never draws over the screen |
| `q20_gpu=kgsl` | Brings up the Adreno 225 and registers the kgsl and ION devices. Accepted: `off`, `probe`, `kgsl`, `manual` |
| `q20_gpu_mhz=192` | GPU core clock of 192 MHz instead of 128 MHz, only when the core voltage reads high enough |
| `kgsl.mmutype=gpummu` | The GPU uses its own MMU instead of the IOMMU |
| `kgsl.perprocess=1` | One GPU page table per process instead of one shared by all (stronger isolation) |
| `board_q20_display.flip=4` | Reserves four scan-out buffers so that the composer can page-flip instead of copying |
| `q20_clkmeas=on` | Adds a root-only `/proc` file for measuring clocks |
| `q20_mmfab=76800` | Requests 76.8 MHz for the multimedia bus clock at boot |
| `q20_bl=on` | Display backlight control |
| `androidboot.q20.gfx=adreno` | Renderer: `sw` (software, the default), `sw-ion`, or `adreno` (GPU; needs the driver described in `devices/classic/android/graphics`). Use `sw` with an image built without that driver |
| `androidboot.q20.fps=60` | Refresh rate the graphics HAL reports (10 to 60) |
| `androidboot.q20.headless=0` | `1` would boot without the display services |
| `androidboot.q20.bootanim=1` | Shows the boot animation |

### Input, sensors, power

| Switch | What it does |
|---|---|
| `q20_kbl=auto` | Keyboard backlight: on with a key press or screen-on, off a few seconds later. Accepted: `off`, `auto`, `hal` |
| `q20_vib=on` | Vibrator |
| `q20_sensors=on` | Accelerometer, gyroscope, magnetometer, light and proximity sensors, holster switch. Accepted: `off`, `probe`, `on` |
| `q20_batt=on,rt` | Battery gauge and charger status (read-only), with a shutdown request when the cell stays below its low-voltage limit; `rt` adds the charger's live status |
| `q20_thermal=on` | Shutdown and emergency restart on over-temperature of the SoC or the battery |
| `q20_rail_pmic=on` | Reads one PMIC regulator setting, used for the 192 MHz GPU clock check |
| `androidboot.q20.pwrkey=sleep` | The power key turns the screen off and locks; without it the key only wakes the screen |
| `androidboot.q20.stayon=0` | Normal screen time-out. The default `1` keeps the screen on while powered |

### Android identity and set-up

| Switch | What it does |
|---|---|
| `androidboot.hardware=classic` | Selects `init.classic.rc`, `fstab.classic` and the HAL variants |
| `androidboot.serialno=Q20LINEAGE` | A fixed placeholder serial number (also the USB serial string), the same on every phone |
| `androidboot.q20.suw=run` | Lets the set-up wizard run. The default `skip` marks the device as provisioned |

The descriptions were written from the code that parses each switch. `ignore_loglevel`,
`fbcon=` and the default of `kgsl.mmutype` are standard kernel behaviour and were not
re-read.
