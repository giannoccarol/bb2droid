<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# Kernel (MSM8960, Linux 3.4)

The Linux kernel the loader hands the CPU to. It is not a fork kept in this
repository but a recipe:

- **Base**: `LineageOS/android_kernel_sony_msm8x60`, commit
  `e52cfeafb72d86941552af50afeb21407fb96778` (branch `lineage-18.1`, Linux
  3.4.113), an MSM8960 kernel that already carries the Android back-ports
  LineageOS needs.
- **Series**: `patches/*.patch`, applied in order with `git am`. It adds the
  BlackBerry Classic board (a machine that starts from the state BB10 left the
  hardware in: no boot loader has set up clocks, rails or pins for Linux),
  its drivers, and the three configurations below. The kernel is GPL-2.0, and
  so is each patch.

The handoff enters the kernel the way a boot loader would: the payload jumps
to the zImage with a boot parameter (ATAG) list that `make-atags.py` builds
from a boot configuration (`devices/classic/boot/default.json`, or `development.json` next to it).

## Configurations

| defconfig | What it is for |
|---|---|
| `q20_defconfig` | The minimal configuration. Only what is needed to prove a handoff: the board, the watchdogs, the RAM console and breadcrumbs, and a built-in first-stage `/init` (`initramfs/q20-init.c`) that logs that user space was reached and then restarts into BB10. No USB, storage, display or radio. |
| `q20_android_defconfig` | The kernel Android runs on. The board, what Android 12L needs from the kernel, and every Classic driver of the series: USB gadget, PMIC and TrustZone watchdogs, Wi-Fi, microSD, display, keyboard, touch screen and trackpad, second core, GPU, battery and thermal, vibrator, notification LED (off unless `q20_led=` says so, see below), sensors, Bluetooth UART. No built-in initramfs: the Android ramdisk comes from the boot bundle as `ATAG_INITRD2`. No test aids (below), and the kernel log is for readers with `CAP_SYSLOG` only. The boot configurations in `devices/classic/boot` are written for it, and `bb10/loader/make-boot-bundle.sh` takes it by default. It builds the Adreno 225 microcode into the kernel (see "GPU microcode"). |
| `q20_android_test_defconfig` | For development: `q20_android_defconfig` plus the test aids below. A ramdisk passed by the loader is unpacked over the built-in one. |

The two Android configurations have the same driver options with the same values (apart from the default Wi-Fi file paths below). The test
configuration adds what helps bring hardware up and must not be in a kernel for daily use:

| Option | `q20_android_defconfig` | `q20_android_test_defconfig` |
|---|---|---|
| `CONFIG_INITRAMFS_SOURCE` | empty | the busybox initramfs of `initramfs/test/`: its `/init` reports to the kernel log and, when no Android ramdisk is given, opens a root shell on the USB serial gadget (`q20init.usb`, default `acm`). That `/init` restarts into BB10 20 seconds after it started unless the command line has `q20init.hold=<seconds>` or `q20init.halt` (never restart from there); runs longer than that, such as the audio and modem probes, need one of them. The other switches are listed at the top of `initramfs/test/init` |
| `CONFIG_DEVMEM` | off | `/dev/mem` (`busybox devmem` in that shell) |
| `CONFIG_Q20_INPUT_LOG` | off | the first key, touch and trackpad events in the kernel log (and so in the RAM console), the `debug` words of `q20_touch=` and `q20_tpad=`, and `/proc/q20_input_trace` |
| `CONFIG_Q20_TMPFS_USER_XATTR` | off | `user.*` attributes on tmpfs, for `/data` on tmpfs (`androidboot.q20.data=ram`) |
| `CONFIG_SECURITY_DMESG_RESTRICT` | on | off |
| `CONFIG_Q20_AUDIO_PROBE` (with `CONFIG_SLIMBUS`, `CONFIG_SLIMBUS_MSM_CTRL`, `CONFIG_WCD9310_CODEC`) | off | finding the WCD9310 codec over SLIMbus, see below |
| `CONFIG_Q20_AUDIO_PLAY` (with `CONFIG_SND_SOC`, `CONFIG_SND_SOC_Q20_CLASSIC`) | off | speaker playback through the audio DSP BB10 left running, see below |
| `CONFIG_Q20_CHG_SIM` | off | `chg_sim=<C x10>` in `/proc/q20_batt`: `q20_chg=limit` also decides with that battery temperature and applies the tighter of the two decisions, see "Charge control" below |
| `CONFIG_Q20_SUSPEND_TEST` | off | the bounded test suspend (`q20_suspend=test`), see below |
| `CONFIG_PM_DEBUG` | off | `/sys/power/pm_test`: a suspend that stops after one step (`freezer`, `devices`, `platform`, `processors`, `core`) and resumes 5 s later; `pr_debug` messages of the kernel's power management core |
| `CONFIG_Q20_CAMERA_PROBE` | off | what BB10 left of the cameras and the flash (`q20_camera=state`), read only, see below |
| `CONFIG_Q20_IDLE` | off | WFI in the idle loop after a check of the SPMs (`q20_idle=`), see below. Not run on a phone yet |
| `CONFIG_BCMDHD_FW_PATH`, `CONFIG_BCMDHD_NVRAM_PATH` | `/mnt/vendor/q20-firmware/…`: the tmpfs Android fills at boot with the checked Wi-Fi files from the card's firmware area | `/vendor/etc/wifi/…`, where the Wi-Fi diagnostics ramdisk (`tools/wifi-diagnostics`) puts them |

### Finding the audio codec (test configuration)

`CONFIG_Q20_AUDIO_PROBE` (`arch/arm/mach-msm/board-q20-audio.c`) is the first step towards
sound: it only finds the WCD9310 codec over SLIMbus and reads its identification. By itself it
registers no sound card, never writes a speaker amplifier pin and does not address the audio
DSP (no shared memory, RPM request or firmware). It is off unless the command line says so:

| `q20_audio=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `state` | read only: the audio clocks, TLMM 59-62, the codec rails and PM GPIO 18 and 34 as found, and the SLIMbus manager's registers while its clock runs; logged as `q20: audio:` lines |
| `probe[,noreset]` | `state`, then: the SLIMbus core clock (left alone when it runs at 24.576 MHz; switched on when it is off, or set up but with its branch off as BB10 leaves it when quiet), the SLIMbus manager (without its BAM, without answering the DSP's satellite protocol), a 20 ms codec reset through PM GPIO 34 (not with `noreset`), and the codec core driver reads the codec's ID and version |

The register values the file relies on and which of them are assumptions are listed at its
top. `tools/audio-probe` has the read-only scripts that go with it, for BB10 and for the
Linux test shell.

### Speaker playback through the audio DSP (test configuration)

`CONFIG_Q20_AUDIO_PLAY` adds two `q20_audio=` values. BB10 loads the audio DSP and leaves it
running through the handoff; nothing here loads, stops or restarts it, and nothing is sent to
the modem.

| `q20_audio=` | What happens |
|---|---|
| `dsp` | `state`, then `arch/arm/mach-msm/qdsp6v2/apr_tal_q20.c` adopts the shared-memory channel `apr_audio_svc` that BB10 left open to the DSP (it writes only that channel's FIFO, the head, tail and flag fields `smd.c` writes for an open channel, and bit 15 of the APCS IPC register; `smd.c` is not set up and SMSM is not written), drops what the DSP had written for QNX, and asks the DSP's core service for its version. Nothing else |
| `play[,noreset]` | `dsp`, then `probe` with the SLIMbus manager answering the DSP's satellite protocol, then the sound card (`sound/soc/msm/q20-classic.c`): PCM device 0 (MultiMedia1) through the DSP to SLIMBUS_0_RX and the codec's `tabla_rx1`; every gain control is set to its lowest value when the card completes |

Only packets for the DSP's CORE, AFE, ASM and ADM services leave the transport; voice services
and the modem are refused, and `q6voice.c` is not built. The codec master clock (12.288 MHz)
is switched on only while a stream runs, and only when BB10 left it set up for that rate.

The speaker amplifier is not switched by the card. `/sys/kernel/q20_audio/amp` (root only)
switches it: `echo on` for `amp_ms` milliseconds (default 1000, at most 10000), after which it
goes off by itself, `echo off` at once. Its pin is not known yet, so it is a parameter:
`q20_audio_amp=tlmm:<n>[,low]` or `q20_audio_amp=pm:<n>[,low]`, from the amplifier finder of
`tools/audio-probe`. Without it the switch refuses. It also refuses until one stream has run
through the codec since boot (the digital path ran with the amplifier off) and unless the pin
is a GPIO output as BB10 left it; it writes only the pin's output value.

### Charge control (both Android configurations)

`CONFIG_Q20_BATT` (`arch/arm/mach-msm/board-q20-batt.c`) reads the battery gauge and the
charger and is in both Android configurations. Whether it writes the charger is decided by
`q20_chg=` on the command line; the boot configurations in `devices/classic/boot` do not set it,
so the charger keeps running on what BB10 left.

| `q20_chg=` | What happens |
|---|---|
| `leave` (default) | no charger register is written |
| `guard` | only stops charging (CHG_CNTRL bit 1) outside 6-53 C, above 4360 mV, with a foreign battery, a hot SoC, an unknown temperature, or at the end of charge |
| `stock` | `guard` plus the stock temperature bands written to IBAT_MAX and VDD_MAX (425 or 1075 mA, 4000 or 4350 mV), whatever BB10 left |
| `limit` (patch 0085) | the stock bands, each cut to what BB10 left in IBAT_MAX and VDD_MAX at the handoff and never above 1075 mA / 4350 mV; stops on any failed read; never clears a stop BB10 left. The decisions are in `mach/q20_chg_policy.h`, which `chg-policy-test.py` runs on the host |

Every mode other than `leave` needs `q20_batt=on,...,adc` (the battery thermistor), `stock` and
`limit` also `rt`; `make-atags.py` refuses a command line without them. Writing `chg=stop` to
`/proc/q20_batt` (patch 0086) stops charging at once and keeps it stopped until the next boot;
it is refused when `q20_chg` was `leave` at boot. The approach, the risks and the phone test are in
[docs/hardware/charging.md](../../docs/hardware/charging.md). In the test configuration
(`CONFIG_Q20_CHG_SIM`, patches 0087 and 0088) writing `chg_sim=<C x10>` there makes `limit`
decide a second time with that battery temperature and apply the tighter of the two decisions,
so the bands and the stops at 6 and 53 C can be tried without heating or cooling the cell;
`chg_sim=off` ends it. Android and the thermal shutdown keep the real reading.

### SoC temperature calibration (both Android configurations)

`q20_thermal=` (patch 0050) converts TSENS codes to degrees with one calibration byte per
sensor, from `q20_tsens_cal=b0,..,b4` or, with `q20_thermal=...,fuse`, from QFPROM. Since patch
0089 both are checked against the codes read at boot (`board-q20-tsens-cal.c`) and refused
bytes fall back to the estimate, as no calibration does. `echo fuse > /proc/q20_batt` reads the
fuses at run time and only shows what they would give;
`/sys/devices/platform/q20-batt/tsens_calibration` says which calibration is in use. The boot
configurations do not ask for the fuses yet: see
[docs/hardware/thermal.md](../../docs/hardware/thermal.md).

### Bounded test suspend (test configuration)

`CONFIG_Q20_STAY_AWAKE` (both Android configurations) holds a wakelock and refuses suspend.
`CONFIG_Q20_SUSPEND_TEST` (`arch/arm/mach-msm/board-q20-sleep-test.c`, fork) lets the kernel's
suspend and resume path run without any sleep state of the SoC:

| `q20_suspend=` | What happens |
|---|---|
| `never` (default) | suspend is refused, as before |
| `allow` | no wakelock and no refusal: a suspend runs `msm_pm_enter()` of the tree (WFI with whatever SPM program BB10 left). Never tried; do not use |
| `test[,<s>][,auto]` | `echo mem > /sys/power/state` freezes user space and suspends every driver; then CPU0 polls with interrupts off for at most `<s>` seconds (default 10, at most 300), and never closer than 60 s to the TrustZone watchdog's latest pet, pets the AP and PMIC watchdogs every 5 s and stops early on a pending wakeup interrupt. Afterwards the slept time goes into the wall clock, `CLOCK_BOOTTIME` and the TrustZone pet schedule. The wakelock stays unless `auto` is given, so Android does not suspend by itself. CPU1 must be offline (`q20_smp=off`) |

`/sys/kernel/q20_suspend/seconds` (root) changes the length, `last` shows the last result (time
slept, what ended it, the wakeup set of the GIC), and each suspend leaves one `q20: suspend test`
line in the kernel log. Nothing is saved in power: the CPU spins. `make-atags.py` refuses
`q20_suspend=test` for a kernel without the option. [`docs/hardware/suspend.md`](../../docs/hardware/suspend.md)
has the analysis and the phone test.

### Notification LED (both Android configurations)

`CONFIG_Q20_LED` (`arch/arm/mach-msm/board-q20-led.c`, fork, patches 0094 and 0095) drives the
RGB notification LED through the PM8922's RGB driver. The register addresses and bits are
taken from `leds-pm8xxx.c` and are **not yet confirmed on a phone**, so the file does nothing
unless the command line asks for it, and the boot configurations do not:

| `q20_led=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `probe` | read only: the PMIC model, `0x12D`, `0x12E` and the LPG registers (`0x130`-`0x147`, only the bank BB10 left selected) are logged as `q20: led:` lines; `/sys/devices/platform/q20-led/regs` (root) reads them again |
| `on[,cntl1\|,cntl2]` | `probe`, then LED class devices `red`, `green` and `blue` and the `lock`, `grpfreq`, `grppwm` and `blink` attributes `lights.msm8960` writes. The only PMIC writes are bits 2:0 of `0x12D` and `0x12E` (`cntl1` or `cntl2`: only that one); colours are on or off, blinking is done in software |

[docs/hardware/notification-led.md](../../docs/hardware/notification-led.md) has the evidence,
the read-only probe for BB10 and the test steps on the phone.

### Camera and flash state (test configuration, not run on a phone yet)

`CONFIG_Q20_CAMERA_PROBE` (`arch/arm/mach-msm/board-q20-camera.c`, patches 0097-0098) is the first
step of issue #43 on the Linux side: it shows what BB10 left of the two cameras and the flash at
the handoff. It registers no camera, I2C bus or regulator and writes nothing.

| `q20_camera=` | What happens |
|---|---|
| `off` (default) | nothing is read |
| `state` | at boot, logged as `q20: camera:` lines, and again on every read of `/proc/q20_camera` (root only): TLMM 1, 3, 4, 5, 20, 21, 22, 25, 36, 37, 78 and 91; the GSBI4 and GSBI8 clock words and halt bits, the PLL8 vote and status; the multimedia clock controller's camera AHB and AXI gates, CAMCLK0-2, CSI0-2, the CSIPHY timers, the VFE, `MISC_CC`, the VFE footswitch, the reset words and halt vectors; the RPM request and acknowledge words of L11, L12, L16, LVS4 and LVS5; over SSBI (read requests only) the PMIC model, those rails' control bytes and the flash current sinks `FLASH_DRV0/1` |

It reads only through the static I/O map (TLMM, the two clock controllers, the RPM message RAM)
and `msm_ssbi_read()`. It does not read the CSIPHY, CSID, ISPIF or VFE blocks, the camera SMMU
or a QUP, whose clocks may be off (an unclocked block stalls the bus and the watchdog returns the
phone to BB10), and it addresses no sensor, actuator or flash chip.
[`docs/hardware/camera.md`](../../docs/hardware/camera.md) has the camera feasibility study and the
phone test.

### WFI in the idle loop (test configuration, not run on a phone yet)

Every configuration has `CONFIG_Q20_NO_WFI`: the idle loop spins, so both cores stay busy at the
clock BB10 left. On this SoC a WFI also starts whatever sequence the core's power controller
(the SPM in its SAW2 block) is programmed for, and the L2's SPM may start its own; nothing in
Linux programs them, so they are as BB10 left them. `CONFIG_Q20_IDLE`
(`arch/arm/mach-msm/board-q20-idle.c`, patch 0092) reads them before it lets the loop execute WFI:

| `q20_idle=` | What happens |
|---|---|
| `spin` (default) | nothing is read; the loop spins |
| `survey` | read only, early in the boot (before CPU1 is released and before the GPIO chip is set up): SAW2 of CPU0 (`0x02089000`), CPU1 (`0x02099000`) and the L2 (`0x02012000`), registers +0x04-+0x2C (SPM_CTL at +0x20) and the sequence memory +0x80-+0xFC; TLMM GPIO 104 (the PMIC interrupt line of the reference design) and the ten direct-connect slots; logged as `q20: idle:` lines. The loop keeps spinning |
| `wfi` | `survey`, then WFI through the stock cpuidle path of `pm-8x60.c` (`msm_arch_idle`), but only if the SPM of each possible core is off or starts at the clock-gating sequence `03 0F` and the L2's SPM is off. Otherwise it refuses with the three dumps in the log and the loop keeps spinning |

Nothing is written to a SAW2, the TLMM or the PMIC: only the hlt counter of the idle loop
changes, from 1 to 0 and back (so `hlt` on the command line and the debugfs file `nohlt`, which
both turn WFI on without any check, are left alone). With the option built in, retention and both
power collapse modes are marked unsupported in the sleep-mode table at every boot.

`/proc/q20_idle` (root only; with `survey` or `wfi`) shows WFI entries and time per CPU
(cpuidle state 0), the AP watchdog's pet count and the registers as found at boot and now;
`echo wfi` checks again and switches WFI on, `echo spin` switches it off, `echo gpio [n]` samples a
GPIO (default 104) every 20 ms for 10 s. While WFI is on, each other CPU gets an IPI every 10 s; a
CPU that misses a round is logged and WFI goes off again.

A defconfig of the base tree (for example `blue_mint_defconfig`) builds the
unpatched base commit, which is useful for checking the toolchain.

## Build

Linux 3.4 needs GCC 4.9, and a kernel tree needs a case-sensitive file
system. Docker provides both: the image `bb2droid-kernel-build` (Ubuntu 16.04
with `gcc-4.9-arm-linux-gnueabi`, from `Dockerfile`; `BB2DROID_KERNEL_IMAGE`
names another) and a named volume (`bb2droid-kernel-src` unless
`BB2DROID_KERNEL_VOLUME` says otherwise) that holds the source and the
build directories. `build.sh` creates either when missing. The first run
needs the network (the base commit, and the busybox package for the test
configuration).

    kernel/msm8960/build.sh q20_defconfig
    kernel/msm8960/build.sh q20_android_defconfig
    kernel/msm8960/build.sh q20_android_test_defconfig

`build.sh <defconfig> [make targets]`:

1. fetches the base commit into `/src/kernel` of the volume (shallow);
2. applies `patches/*.patch` when the defconfig name starts with `q20`
   (`PATCHES=0|1` forces it), and remembers the tree state so that an
   unchanged tree is not checked out again;
3. prepares what the configurations refer to by in-container path: the
   first-stage `/init` in `/src/q20-initramfs`, the test initramfs in
   `/src/q20-initramfs-test`, the GPU microcode in `/src/q20-gpu-fw`;
4. builds in `/src/build/<OUT_NAME>` and copies `zImage`, `Image`, `vmlinux`,
   `System.map`, `kernel.config`, `build-info.txt` and `build.log` to
   `out/<OUT_NAME>/` (not committed).

Environment: `JOBS`, `LOG`, `CLEAN=1`, `PATCHES`, `CONFIG_FRAGMENT`,
`OUT_NAME`, `KERNEL_REPO`, `KERNEL_COMMIT`, `BB2DROID_KERNEL_VOLUME`,
`BB2DROID_KERNEL_IMAGE`, `GPU_FW_DIR`; the head of `build.sh` explains each.

### Reproducible output

The same base commit, series, configuration and inputs give the same
`zImage`, byte for byte:

- the builder identity in the kernel banner is fixed by the build script
  (`KBUILD_BUILD_USER=bb2droid`, `KBUILD_BUILD_HOST=build`), and so is the
  build number (`KBUILD_BUILD_VERSION=1`);
- the build time (`KBUILD_BUILD_TIMESTAMP`) is the commit time of the base
  commit, not the time of the build or of `git am`;
- files that go into a built-in initramfs or are built in as firmware get
  that same time as their modification time;
- the compiler is the distribution's GCC 4.9.3 package, the busybox of the
  test initramfs is a distribution package pinned by sha256
  (`initramfs/test/busybox.source`), and the microcode is pinned by sha256
  (`gpu-fw.sha256`).

`build-info.txt` records the base commit, a hash of the applied series, the
sha256 of the `zImage`, and the symbol addresses the loader side uses.

## Inputs

| Input | Where it comes from |
|---|---|
| Base kernel | fetched by `build.sh` from `KERNEL_REPO` at `KERNEL_COMMIT` |
| Patch series | `patches/` |
| Toolchain | the Docker image built from `Dockerfile` |
| busybox (test configuration only) | downloaded by the build, checked against `initramfs/test/busybox.source` |
| Adreno 225 microcode (both Android configurations) | supplied by you in `local/gpu-firmware`, see below |

### GPU microcode

The GPU's driver (kgsl) loads two microcode files into the Adreno 225 at the
first open of `/dev/kgsl-3d0`, with `request_firmware()`, under the names the
chip id selects. The Classic is an MSM8960 v3: its GPU reads patch level 5,
and the board code gives kgsl chip id 2.2.0.6 instead
(`board_q20_gpu.chipid`), for which kgsl asks for `a225_pm4.fw` and
`a225_pfp.fw`.

Both Android configurations build these two files into the kernel
(`CONFIG_EXTRA_FIRMWARE`). They are not part of this repository. Put them in
`local/gpu-firmware` at the repository root (or point `GPU_FW_DIR` at another
folder) and check them:

    kernel/msm8960/check-gpu-fw.sh

The script only compares the files with `gpu-fw.sha256`; it copies and
downloads nothing. A build of that configuration stops with an error that
names the folder when the folder is missing, when a file is missing, or when
a hash differs. `q20_defconfig` does not use the folder.

| File | Where to get it |
|---|---|
| `a225_pm4.fw` | The linux-firmware repository, `qcom/a225_pm4.fw`. That file has the sha256 listed in `gpu-fw.sha256`. Redistributable under linux-firmware's Qualcomm licence; this repository carries the texts as `LICENSES/LICENSE.qcom` and `LICENSES/NOTICE.qcom`. |
| `a225_pfp.fw` | The linux-firmware repository, `qcom/a225_pfp.fw`. Same remarks. |

A third file, `a225p5_pm4.fw`, is the PM4 microcode for chips of patch level 5
(MSM8960 v2). No licence that allows passing it on is known, so no kernel of
this series builds it in, and `check-image.py` and `check-android-config.py`
fail a kernel that has it. Nothing distributes it: when the chip id says patch
level 5 (`board_q20_gpu.chipid=0x02020005` on the command line, a test aid;
`0` makes kgsl read the chip's own value, which is patch level 5 on the
Classic), kgsl asks the file system for it. Under Android, ueventd serves it
from `/mnt/vendor/q20-firmware` (`firmware_directories` in the device tree's
`ueventd.classic.rc`), where `q20-boot.sh firmware-import` puts the phone's own
BB10 copy (`/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw`, the same
bytes) after the installer has copied it into the card's firmware area and
Android has checked it against `/vendor/etc/q20-firmware.txt`.

A microcode file that cannot be had fails that open of `/dev/kgsl-3d0` with
the loader's error, not the kernel (patch 0070; upstream kgsl calls `BUG()`,
a panic under Android). The kernel log then shows
`Reading pm4 microcode failed <name>` and `no GPU microcode: the open fails`;
a successful read shows one `microcode: pm4 ... pfp ...` line with the names,
sizes and versions.

For a build check on a machine without the files, the configuration fragment
`no-gpu-firmware.config` empties `CONFIG_EXTRA_FIRMWARE`:

    CONFIG_FRAGMENT=no-gpu-firmware.config OUT_NAME=q20_android_defconfig-no-gpu-firmware \
        kernel/msm8960/build.sh q20_android_defconfig

The GPU code is compiled as usual, but such a kernel cannot start the GPU;
`check-image.py --android` reports that as a warning. It is not a kernel for a
phone.

A kernel image of either Android configuration has `a225_pm4.fw` and
`a225_pfp.fw` built in. The repository never contains the files or such an
image. Release kernels contain these two files, and any image with them inside
is accompanied by the texts of `LICENSES/LICENSE.qcom` and
`LICENSES/NOTICE.qcom` (`tools/release/assemble.py` puts both into the release
folder).

## Boot parameters

`make-atags.py` builds and checks the ATAG list (memory banks, command line,
ramdisk position) for a given kernel build:

    python3 kernel/msm8960/make-atags.py build -c <boot configuration.json> \
        --build-info out/<name>/build-info.txt --kernel-config out/<name>/kernel.config \
        --zimage-file out/<name>/zImage -o atags.bin --dump atags.txt
    python3 kernel/msm8960/make-atags.py parse atags.bin

It refuses lists the kernel or the handoff could not live with, such as
banks that overlap memory that must survive (preserved memory, the RAM
console, the park page of the parked core) or a ramdisk on top of the kernel.
With `--kernel-config` it also refuses a command-line switch whose code the
kernel does not have, and names the option: `q20_sd=rw` needs `CONFIG_Q20_SD`,
the `debug` word of `q20_touch=` needs `CONFIG_Q20_INPUT_LOG`. The table of
switches and options is `SWITCH_OPTIONS` in the script; a `q20_*` switch it
does not know gives a warning. A kernel without a built-in initramfs
(`q20_android_defconfig`) is refused without a ramdisk, since it would find no
`/init`.
`patch-crumb-addr.py` moves the breadcrumb page address inside a built
`zImage` without a rebuild, for when the preserved-memory object is not at
its usual address. The bundle script in `bb10/loader` runs both.

## Checks

None of these needs the phone.

| Command | What it verifies |
|---|---|
| `python3 make-atags.py selftest` | the built-in RAM map against `devices/classic/hardware/memory-map.csv`, encode/decode round trips, and that bad lists are refused |
| `python3 patch-crumb-addr.py selftest` | finding and rewriting the address block on synthetic images, and every refusal |
| `python3 check-android-config.py [--test] [out name]` | a built `kernel.config`/`System.map` has what Android 12L and the Classic's hardware require, the parts that must stay off (eMMC host, PMIC core and charger, download-mode cookie, …) are off, and the test aids are off. Written for `q20_android_defconfig` (the default); `--test` (default `q20_android_test_defconfig`) lists the test aids instead of failing on them |
| `python3 check-image.py [--android [--test]] [out name]` | static safety check of a built kernel before it goes on a phone: forbidden symbols and addresses are unreferenced, the breadcrumb and RAM-console addresses stay inside their window, the breadcrumb machine code writes nowhere else (emulated), and every sensitive call reachable from the board code is on a reviewed list. No option for `q20_defconfig`, `--android` for `q20_android_defconfig`, `--android --test` for `q20_android_test_defconfig` |
| `python3 tsens-cal-test.py` | the TSENS calibration arithmetic and check of patch 0089 (`board-q20-tsens-cal.c`, compiled with the host's cc), the SoC thresholds it must keep reachable, and that the QFPROM read only reads; needs a host C compiler |
| `python3 tz-proto-test.py` | the data formats of the TrustZone watchdog pet driver agree with the payload and the loader (`bb10/payload`, `bb10/loader`); needs a host C compiler |
| `python3 chg-policy-test.py` | the decisions of `q20_chg=limit` (`mach/q20_chg_policy.h`, taken from the series): its limits against `devices/classic/hardware/charge-limits.tsv`, the register encodings, the write gate, the bands with their hysteresis, the stops on failed reads, and 300000 made-up polls in which charging is never allowed above what BB10 left or outside 6-53 C; also that `board-q20-batt.c` routes the writes through the gate. Needs a host C compiler |
| `python3 smp-entry-test.py [out dir]` | the second core's entry code of a built Android-configuration kernel (default `out/q20_android_defconfig`), run under the Unicorn emulator (needs the `unicorn` Python package) |
| `tools/ci/kernel-series.sh` (from the repository root) | the series applies to the base commit and gives the tree recorded in `series.tree`; needs git and, the first time, the network |
| `initramfs/test/sim-init.py` | the `/init` of the test initramfs, run with the real busybox inside the build image against fake sysfs files; the command is at the top of the file |

`series.tree` holds the git tree id of the base commit with the whole series applied. When
the series changes, refresh it in the same commit:
`tools/ci/kernel-series.sh --print > kernel/msm8960/series.tree`.

`tz-proto-test.py`, `chg-policy-test.py`, `tsens-cal-test.py` and `smp-entry-test.py` read kernel files that exist only
in the series; `series_files.py` rebuilds them from `patches/` into
`out/work/`.

## Files

| File | |
|---|---|
| `build.sh`, `container-build.sh`, `Dockerfile` | the build (host side, in-container side, image) |
| `patches/` | the series |
| `series.tree` | git tree id the series gives on the base commit |
| `initramfs/q20-init.c`, `initramfs/initramfs.list.in` | first-stage `/init` of `q20_defconfig` (no libc) and its file list |
| `initramfs/test/` | `/init` of the test configuration, its file list, the busybox pin, the simulation |
| `gpu-fw.sha256`, `check-gpu-fw.sh` | microcode hashes and the verifier |
| `make-atags.py`, `patch-crumb-addr.py` | boot parameter list; breadcrumb address in a built image |
| `no-gpu-firmware.config` | configuration fragment for a build check without the GPU microcode |
| `check-*.py`, `*-test.py`, `tz-proto-test.c`, `chg-policy-test.c`, `series_files.py` | the checks above |
