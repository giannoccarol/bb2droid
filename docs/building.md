<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Building from source

This page builds everything bb2droid consists of: the BB10-side programs, the kernel, a boot
bundle and the Android images. It does not put anything on a phone; no command here needs one.

The only host this has been done on is macOS with Docker Desktop. Other hosts are not verified.

All commands are run from the repository root. Every component has a README with more detail;
this page gives the order and the essentials.

## What you need

- macOS and Docker Desktop.
- Python 3. The boot chooser app's build needs the `Pillow` package; the payload and loader host
  tests and the kernel's `smp-entry-test.py` need the `unicorn` package (tested with 2.1.4).
- A C compiler on the host (Xcode command-line tools) for the host tests.
- Disk space. The BB10-side programs and the kernel need a few gigabytes of Docker storage. The
  Android build needs about 200 GB of Docker volumes (about 90 GB of sources, the rest build
  output and ccache) and 16 GB or more of memory for the Docker VM.
- Network access for the first kernel build, for the Android source sync and for the boot chooser
  host test.

### Inputs you supply: `local/`

Some inputs cannot be redistributed and are not in this repository. Put them in a folder named
`local/` at the repository root. It is git-ignored. Each default path can be overridden with an
environment variable; the header of each build script names it.

| Path | What | Where it comes from | Needed for |
|---|---|---|---|
| `local/android-ndk-r23c/` | Android NDK r23c | [NDK downloads](https://developer.android.com/ndk/downloads), unpacked | Every BB10-side program (its clang is the compiler) |
| `local/bb10-sysroot/` | BB10 target sysroot: `usr/include` (headers) and `armle-v7/lib` (`libc.so.3`, to link against) | The `qnx6` target folder of the BlackBerry 10 Native SDK. The SDK is no longer offered by its maker; use a copy you are entitled to use. The project's binaries were built against SDK 10.3.1.995 | Every BB10-side program |
| `local/bb10-sdk-include/` | The SDK's `screen/` and `bps/` headers | The same SDK | The boot chooser app |
| `local/dejavu/` | `DejaVuSans.ttf` and `DejaVuSans-Bold.ttf` of DejaVu Fonts 2.33 | [`dejavu-fonts-ttf-2.33.tar.bz2`](https://sourceforge.net/projects/dejavu/files/dejavu/2.33/dejavu-fonts-ttf-2.33.tar.bz2), folder `ttf/`. The build checks both files by SHA-256 and refuses another release | The boot chooser app |
| `local/gpu-firmware/` | Adreno 225 microcode: `a225_pm4.fw`, `a225_pfp.fw`, `a225p5_pm4.fw` | The first two are in the linux-firmware repository under `qcom/`. The third is not; it comes with vendor Adreno 2xx driver packages. `fetch-blobs.sh` (see [Android](#android)) also downloads all three, with the same hashes, to `local/gpu-driver/original/etc/firmware/`; no script copies them from there to `local/gpu-firmware/`. See [`kernel/msm8960/README.md`](../kernel/msm8960/README.md), "GPU microcode" | The kernel's test configuration only |
| `local/stock/libc.so.3` | The phone's own `libc.so.3` | `/proc/boot` of your own phone | Optional. When present, builds check that every imported symbol exists in it; when absent, that check is skipped with a notice |
| `local/stock/` (two more files) | The stock `bide-msm8x60` and `trustzone-msm8x60` | `/proc/boot` of your own phone | Optional. Only the host test of `tzwdt-state` uses them |
| `local/gpu-driver/patched/` | Adreno 225 user-space driver | Made by two scripts, see [Android](#android) | The Android image, unless you build for software rendering |
| `local/firmware/android/` | Wi-Fi and Bluetooth firmware and the Wi-Fi calibration file | Your own phone's stock BB10 file system, staged by `tools/wifi-diagnostics/stage-wifi-firmware.sh` | Optional. Without it the image builds, and Wi-Fi and Bluetooth do not work |
| `local/gapps/` | A MindTheGapps package | Downloaded by you | Optional, see [`android/gapps/README.md`](../android/gapps/README.md) |

How to obtain an extracted copy of your phone's stock file system for the firmware staging script
is not documented yet. TODO (installer): the installer will copy these files from the phone.

## Docker images

Three images, each built from a Dockerfile in this repository.

```sh
docker build -t bb2droid-bb10-build bb10/common
docker build --platform linux/amd64 -t bb2droid-android-build android/build
```

The kernel image `bb2droid-kernel-build` is built by `kernel/msm8960/build.sh` from
`kernel/msm8960/Dockerfile` when it is missing.

| Image | Base | Used for |
|---|---|---|
| `bb2droid-bb10-build` | `debian:bookworm-slim` | Linking the BB10-side programs (GNU ld for ARM) and running their host tests |
| `bb2droid-kernel-build` | `ubuntu:16.04` | The kernel (GCC 4.9) |
| `bb2droid-android-build` | `ubuntu:20.04`, `linux/amd64` | The Android build. On Apple silicon it runs under emulation and is slow |

Not verified: building the three images from their Dockerfiles in this tree. The builds below
were run with images made from the same Dockerfiles before a rename. The base image tags and the
distribution packages are not pinned by digest.

## BB10-side programs

The programs are QNX executables for ARMv7. The NDK's clang compiles them on the host against the
BB10 headers; the container only links.

The executables contain no code of the BB10 SDK. Their start-up code is the project's own
(`bb10/common/start.S` and `start-libc.c`, see [`bb10/common/README.md`](../bb10/common/README.md)),
no compiler support library is linked, and the phone's C library is loaded at run time. The
sysroot is still needed for two things: its headers, to compile, and `libc.so.3`, which the
linker reads to resolve the names the programs import. Every build writes a link map and
`bb10/common/check-no-sdk-code.py` fails the build if the map shows any input from the sysroot
other than that shared library.

```sh
bash bb10/payload/build.sh             # out/payload.bin, out/payload-tz.bin (no Docker)
bash bb10/loader/build.sh              # out/handoff-loader
bash bb10/preserved-memory/build.sh    # out/pmem-object
bash bb10/tz-watchdog-state/build.sh   # out/tzwdt-state
bash bb10/physmem-read/build.sh        # out/physmem-read
bash bb10/boot-chooser/build.sh        # out/sha256-file
bash bb10/boot-chooser-app/build.sh    # out/boot-chooser.bar
bash bb10/autostart-hook/build.sh      # out/libslog2.so.1
```

Each output lands in the component's `out/` folder, next to a `.sha256` file; intermediates go to
`out/work/`. `DEVICE=<name>` selects the device profile under `devices/<name>/bb10` (default
`classic`).

Every build ends with static checks on the linked image and fails if one does not hold: an allow
list of imported symbols, no privileged instruction outside the places meant to have them, the
expected number of physical-memory mapping call sites, and so on. The component READMEs list the
checks.

## Kernel

```sh
kernel/msm8960/build.sh q20_defconfig
kernel/msm8960/build.sh q20_android_defconfig
kernel/msm8960/build.sh q20_android_test_defconfig
```

The script fetches the pinned base commit of `LineageOS/android_kernel_sony_msm8x60` into a
Docker volume (`bb2droid-kernel-src`), applies `patches/*.patch`, builds, and copies `zImage`,
`vmlinux`, `System.map`, `kernel.config` and `build-info.txt` to `kernel/msm8960/out/<defconfig>/`.
`OUT_NAME=<name>` chooses another output folder name.

| Configuration | What it is for |
|---|---|
| `q20_defconfig` | The minimum that proves a handoff: board, watchdogs, RAM console, and a built-in `/init` that logs that user space was reached and restarts into BB10. No USB, storage, display or radio |
| `q20_android_defconfig` | The minimal board plus what Android 12L needs from a kernel, the USB gadget, the PMIC and TrustZone watchdog drivers and Wi-Fi. No built-in ramdisk. It lacks the microSD, display, input, second-core and GPU drivers, so it cannot run Android from the card |
| `q20_android_test_defconfig` | Everything above plus every other Classic driver in the series, `/dev/mem`, the Adreno microcode built in, and a built-in busybox ramdisk whose `/init` opens a root shell on the USB serial port when no Android ramdisk is passed. **This is the only configuration that boots Android today**, and the one the boot configurations in `devices/classic/boot` are written for |

A configuration for daily use, with the Classic drivers but without `/dev/mem` and the built-in
shell, does not exist yet.

The test configuration stops with an error unless `local/gpu-firmware/` holds the three microcode
files with the expected hashes. Check them first:

```sh
kernel/msm8960/check-gpu-fw.sh
```

The repository never contains a kernel image built from the test configuration, because the
image holds the GPU microcode. Project releases will include such an image; the maintainer has
accepted that risk. An image with `a225_pm4.fw` and `a225_pfp.fw` inside is accompanied by
`LICENSES/LICENSE.qcom` and `LICENSES/NOTICE.qcom`. No licence that allows redistributing
`a225p5_pm4.fw` is known, and whether a release kernel can do without that file is still to be
tested; see [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md), D2.

## Boot bundle

A boot bundle joins the payload, a kernel, the boot parameters and optionally a ramdisk. It is
built for the preserved-memory addresses of one phone boot; the usual addresses on a Classic are
the defaults in `bb10/boot-chooser/settings.example`.

```sh
BB2DROID_BUNDLE_KERNEL=kernel/msm8960/out/q20_android_test_defconfig \
BB2DROID_BUNDLE_PARK=0xbff7b000 \
BB2DROID_BUNDLE_RAMDISK=<ramdisk file> \
    sh bb10/loader/make-boot-bundle.sh 0xbfefb000
```

Without `BB2DROID_BUNDLE_KERNEL` the script takes `kernel/msm8960/out/q20_android_defconfig`.
The boot configuration is `devices/classic/boot/default.json` unless `BB2DROID_BUNDLE_CONFIG`
names another. `development.json` opens an unauthenticated root shell on USB; read
[security.md](security.md) before using it. The result is
`bb10/loader/out/work/bundle/boot.bundle`, and the second-to-last line of output starts with
`BUNDLE OK`.

Not verified on a phone: a bundle made from `default.json`. Every boot recorded so far used the
command line that is now `development.json`.

## Android

**The Android build has not been run from this tree.** The images that ran on the phone were
built from the same device tree and patches before files, variables and Docker names were
renamed. The scripts below pass syntax checks only. Expect to fix small things on the first run,
and please report them.

Not pinned, so two syncs at different times can give different sources:

- the base manifest (LineageOS-UL `android`, branch `lineage-19.1`) and every project it names
  that `android/manifests/q20.xml` does not replace;
- the `repo` tool;
- the `ubuntu:20.04` base image and its packages.

Pinned: the projects of `android/manifests/q20.xml` by commit, the `frameworks/base` merge in
`android/patches/series.txt` by commit, the GPU driver files and the optional Google package by
SHA-256.

### GPU driver

The Adreno 225 user-space driver is proprietary and its source repository states no licence. Read
[`devices/classic/android/graphics/README.md`](../devices/classic/android/graphics/README.md)
before running these. Not verified in this tree.

```sh
devices/classic/android/graphics/fetch-blobs.sh    # -> local/gpu-driver/original
devices/classic/android/graphics/patch-blobs.sh    # -> local/gpu-driver/patched
```

To build without the driver, pass `BB2DROID_WITHOUT_GPU_DRIVER=1` to `install-device-tree.sh`
below. Such an image renders in software and must be booted with `androidboot.q20.gfx=sw`.

### Sync, patch, build

```sh
# 1. Sources
android/build/run.sh '/bb2droid/android/build/sync.sh init'
android/build/run.sh '/bb2droid/android/install-device-tree.sh /lineage --manifest-only'
BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_SYNC_CONFIRM=1 /bb2droid/android/build/sync.sh sync'

# 2. Patches, device tree, the inputs from local/
android/build/run.sh '/bb2droid/android/patches/apply-patches.sh /lineage'
android/build/run.sh '/bb2droid/android/install-device-tree.sh /lineage --tree-only'

# 3. Build
BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
```

`run.sh` runs its argument inside the build container with the repository's `android/`,
`devices/` and `local/` folders mounted read-only under `/bb2droid`. With
`BB2DROID_ANDROID_DETACH=1` the command runs in the background; follow it with
`docker logs -f bb2droid-android-build`. The lunch target is `lineage_classic-userdebug`.

Free space. Both long steps refuse to start when there is too little, and each takes the smaller
of two figures: the free space of the Docker virtual disk and, on macOS, the free space of the
host disk that the virtual disk grows into.

| Step | Needs | Change it with (inside the quoted command) |
|---|---|---|
| `sync.sh sync` | 100 GiB free: about 90 for the sources and a margin | `BB2DROID_SYNC_MIN_FREE=<GiB>` |
| `build.sh` with any target but `nothing` | 120 GiB free | `BB2DROID_MIN_FREE=<GiB>` |

`sync.sh plan` prints the figures without fetching anything. The build threshold is set for a
first build, which writes the whole output volume and up to 30 GiB of compiler cache
(`CCACHE_MAXSIZE`). A build that continues an earlier one writes less; lower
`BB2DROID_MIN_FREE` for it only when you know how much it will write, because a build that runs
out of space fails part-way.

`sync` also needs `BB2DROID_SYNC_CONFIRM=1` and a build `BB2DROID_BUILD_CONFIRM=1`, as in the
commands above. With `BB2DROID_ANDROID_DETACH=1`, `run.sh` first runs these checks in the
foreground: a refusal is printed, nothing is started in the background, and the exit status is
the refusal's (2 for free space, 3 for the missing confirmation).

The images end up in the Docker volume `bb2droid-android-out` under `target/product/classic/`.

Build switches of the device tree. `run.sh` does not pass the host's environment into the
container, so a switch is set inside the quoted command, in front of `build.sh`:

```sh
BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'Q20_WITH_BLUETOOTH=true BB2DROID_BUILD_CONFIRM=1 \
     /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
```

| Switch | Default | Effect |
|---|---|---|
| `Q20_WITH_BLUETOOTH=true` | off | Adds the Bluetooth HAL and, if staged, its firmware patch file |
| `Q20_WITH_GMS=true` | off | Adds Google apps, if you staged a package ([`android/gapps/README.md`](../android/gapps/README.md)) |
| `Q20_WITH_HWTEST=true` | off | Adds the hardware test app, if you placed a build of it ([`tools/hwtest-app/README.md`](../tools/hwtest-app/README.md)). `install-device-tree.sh` removes a placed copy from the source tree unless it is run with the same switch |

### Ramdisk

The ramdisk in the boot bundle is made from the built one:

```sh
android/build/run.sh 'python3 -I /bb2droid/android/ramdisk/mk-q20-ramdisk.py \
    /lineage/out/target/product/classic/ramdisk.img -o /lineage/out/q20-ramdisk.img'
```

**By default this makes a debug ramdisk**: adb without authorisation, a debuggable system, and
core services that no longer reboot the phone when they crash. `--no-debug` repacks the ramdisk
without any of that. A phone has only ever been booted with the debug ramdisk.

The result is inside the Docker volume `bb2droid-android-out`, as `q20-ramdisk.img` at the top of
the volume. `make-boot-bundle.sh` needs it as a file on the host
(`BB2DROID_BUNDLE_RAMDISK`). No script in this repository copies it out of the volume yet.
TODO: add that step.

### Writing a card

The card is written by the installer, through the phone: `installer/bb2droid install --release
FOLDER` lays out the microSD card that is in the phone and writes `system` and `vendor` to it,
after a typed confirmation. It erases the card. Read [install.md](install.md) first. The
installer takes a release folder described by `release.json`
([`installer/lib/release.py`](../installer/lib/release.py));
[`tools/release/assemble.py`](../tools/release/README.md) makes one from the build outputs. The
installer has run on one phone, once and in part ([install.md](install.md) says which parts).

`installer/sdcard/sdcard-write.sh` only computes the layout and the write plan and can apply the
plan to an ordinary file (a card image); it writes to no card, card reader or disk. See
[`installer/sdcard/README.md`](../installer/sdcard/README.md).

## Host tests

None of these needs a phone. `<python>` is a Python 3 with the `unicorn` package.

```sh
# BB10 side
BB2DROID_EMU_PYTHON=<python> bash bb10/common/hosttest/run.sh   # start-up code, link-map check
BB2DROID_EMU_PYTHON=<python> bash bb10/payload/hosttest/run.sh
BB2DROID_EMU_PYTHON=<python> bash bb10/loader/hosttest/run.sh
bash bb10/preserved-memory/hosttest/build-and-run.sh    # last line: HOSTTEST pass=70 fail=0
bash bb10/physmem-read/hosttest/build-and-run.sh        # last line: HOSTTEST pass=69 fail=0
bash bb10/tz-watchdog-state/hosttest/build-and-run.sh   # skipped with a notice without local/stock
sh bb10/boot-chooser/host-test.sh                       # FAIL=0 on every summary line
sh bb10/boot-chooser-app/hosttest.sh                    # last line: app-test PASS=<n> FAIL=0

# Kernel side (after the kernel builds)
python3 kernel/msm8960/make-atags.py selftest
python3 kernel/msm8960/patch-crumb-addr.py selftest
python3 kernel/msm8960/tz-proto-test.py
python3 kernel/msm8960/check-image.py q20_defconfig
python3 kernel/msm8960/check-image.py --android q20_android_defconfig
python3 kernel/msm8960/check-image.py --android --test q20_android_test_defconfig
python3 kernel/msm8960/check-android-config.py q20_android_defconfig
<python> kernel/msm8960/smp-entry-test.py kernel/msm8960/out/q20_android_test_defconfig

# Bundle, card writer, tools
python3 bb10/loader/pack-bundle.py selftest
python3 -I installer/sdcard/sdcard.py selftest
bash tools/register-dump/host-test.sh
sh tools/bluetooth-hci/host-test.sh
python3 artwork/boot-picture/host-draw-test.py
```

The loader and payload tests need their builds first (`bb10/payload/build.sh`, then
`bb10/loader/build.sh`). The preserved-memory, physmem-read, tz-watchdog-state and boot chooser
tests run inside containers. `check-android-config.py` is written for `q20_android_defconfig`;
run against the test configuration, one required item fails (the SDCC data mover, which the
microSD needs) and one recommended item is not met (`/dev/mem`), both deliberate.

What the tests do not cover: QNX, TrustZone and the phone's hardware. They run the same source
or the same machine code against stand-ins. A pass says the logic is what the code says; whether
that logic is right for the phone was established on the phone.

There are no host tests for the Android device tree and none for the autostart hook.

## Reproducibility

The BB10-side programs and the kernel are built to be reproducible. The kernel build fixes the
builder identity, the build number and the time stamp; the BB10 builds use fixed time stamps.
That the same inputs on the same Docker image give byte-identical outputs was shown, by building
twice from empty output folders, for the BB10-side programs and for the kernel built from
`q20_defconfig`. It was not shown for `q20_android_defconfig` and `q20_android_test_defconfig`.

Expected hashes are not listed here because they change with every change to the source. Each
build writes a `.sha256` file next to its output, and the kernel's `build-info.txt` records the
base commit, a hash of the applied series and the `zImage` hash.

A kernel built on another host architecture or another image is not expected to match byte for
byte. The Android build is not reproducible in this sense.
