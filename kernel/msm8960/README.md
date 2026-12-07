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
| `q20_android_defconfig` | The kernel Android runs on. The board, what Android 12L needs from the kernel, and every Classic driver of the series: USB gadget, PMIC and TrustZone watchdogs, Wi-Fi, microSD, display, keyboard, touch screen and trackpad, second core, GPU, battery and thermal, vibrator, sensors, Bluetooth UART. No built-in initramfs: the Android ramdisk comes from the boot bundle as `ATAG_INITRD2`. No test aids (below), and the kernel log is for readers with `CAP_SYSLOG` only. The boot configurations in `devices/classic/boot` are written for it, and `bb10/loader/make-boot-bundle.sh` takes it by default. It builds the Adreno 225 microcode into the kernel (see "GPU microcode"). |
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
| `CONFIG_BCMDHD_FW_PATH`, `CONFIG_BCMDHD_NVRAM_PATH` | `/mnt/vendor/q20-firmware/…`: the tmpfs Android fills at boot with the checked Wi-Fi files from the card's firmware area | `/vendor/etc/wifi/…`, where the Wi-Fi diagnostics ramdisk (`tools/wifi-diagnostics`) puts them |

### Finding the audio codec (test configuration)

`CONFIG_Q20_AUDIO_PROBE` (`arch/arm/mach-msm/board-q20-audio.c`) is the first step towards
sound: it only finds the WCD9310 codec over SLIMbus and reads its identification. It
registers no sound card (it needs `CONFIG_SND_SOC` off, which both Android configurations
keep), never writes the speaker amplifier GPIO and does not address the audio DSP (no shared
memory, RPM request or firmware). It is off unless the command line says so:

| `q20_audio=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `state` | read only: the audio clocks, TLMM 59-62, the codec rails and PM GPIO 18 and 34 as found, and the SLIMbus manager's registers while its clock runs; logged as `q20: audio:` lines |
| `probe[,noreset]` | `state`, then: the SLIMbus core clock (left alone when it runs at 24.576 MHz, otherwise switched on), the SLIMbus manager (without its BAM, without answering the DSP's satellite protocol), a 20 ms codec reset through PM GPIO 34 (not with `noreset`), and the codec core driver reads the codec's ID and version |

The register values the file relies on and which of them are assumptions are listed at its
top. `tools/audio-probe` has the read-only scripts that go with it, for BB10 and for the
Linux test shell.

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

Both Android configurations name three microcode files in
`CONFIG_EXTRA_FIRMWARE`. They are not part of this repository. Put them in
`local/gpu-firmware` at the repository root (or point `GPU_FW_DIR` at another
folder) and check them:

    kernel/msm8960/check-gpu-fw.sh

The script only compares the files with `gpu-fw.sha256`; it copies and
downloads nothing. A build of that configuration stops with an error that
names the folder when the folder is missing, when a file is missing, or when
a hash differs. `q20_defconfig` does not use the folder.

For a build check on a machine without the files, the configuration fragment
`no-gpu-firmware.config` empties `CONFIG_EXTRA_FIRMWARE`:

    CONFIG_FRAGMENT=no-gpu-firmware.config OUT_NAME=q20_android_defconfig-no-gpu-firmware \
        kernel/msm8960/build.sh q20_android_defconfig

The GPU code is compiled as usual, but such a kernel cannot start the GPU;
`check-image.py --android` reports that as a warning. It is not a kernel for a
phone.

| File | Where to get it |
|---|---|
| `a225_pm4.fw` | The linux-firmware repository, `qcom/a225_pm4.fw`. That file has the sha256 listed in `gpu-fw.sha256`. Redistributable under linux-firmware's Qualcomm licence; this repository carries the texts as `LICENSES/LICENSE.qcom` and `LICENSES/NOTICE.qcom`. |
| `a225_pfp.fw` | The linux-firmware repository, `qcom/a225_pfp.fw`. Same remarks. |
| `a225p5_pm4.fw` | **Not in linux-firmware.** It comes with vendor Adreno 2xx graphics driver packages for Android (as `etc/firmware/a225p5_pm4.fw`). Take it from a device or driver package you are entitled to use; it must match `gpu-fw.sha256`. |

A kernel image of either Android configuration has the three files built in. The
repository never contains the files or such an image. Release images of the
project will contain the microcode, a risk the maintainer has accepted. Any
image with `a225_pm4.fw` and `a225_pfp.fw` inside is accompanied by the texts
of `LICENSES/LICENSE.qcom` and `LICENSES/NOTICE.qcom`. No licence that allows
redistributing `a225p5_pm4.fw` is known, and whether a release kernel can do
without that file is still to be tested. Until that is settled, do not
publish an image of your own that contains it.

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
| `python3 tz-proto-test.py` | the data formats of the TrustZone watchdog pet driver agree with the payload and the loader (`bb10/payload`, `bb10/loader`); needs a host C compiler |
| `python3 smp-entry-test.py [out dir]` | the second core's entry code of a built Android-configuration kernel (default `out/q20_android_defconfig`), run under the Unicorn emulator (needs the `unicorn` Python package) |
| `tools/ci/kernel-series.sh` (from the repository root) | the series applies to the base commit and gives the tree recorded in `series.tree`; needs git and, the first time, the network |
| `initramfs/test/sim-init.py` | the `/init` of the test initramfs, run with the real busybox inside the build image against fake sysfs files; the command is at the top of the file |

`series.tree` holds the git tree id of the base commit with the whole series applied. When
the series changes, refresh it in the same commit:
`tools/ci/kernel-series.sh --print > kernel/msm8960/series.tree`.

`tz-proto-test.py` and `smp-entry-test.py` read kernel files that exist only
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
| `check-*.py`, `*-test.py`, `tz-proto-test.c`, `series_files.py` | the checks above |
