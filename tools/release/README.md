<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Release assembly

`assemble.py` makes the folder that [`installer/bb2droid`](../../installer/README.md) installs from: one file per
role, and the `release.json` that [`installer/lib/release.py`](../../installer/lib/release.py) describes. It builds
no program and no image; it takes finished build outputs, checks them, makes the ramdisk and the boot bundle for the
release, and reads the finished folder back with the installer's own module. It runs on the computer and contacts no
phone. Python 3.8 or later, standard library only.

```sh
android/build/export.sh <images>          # system.img, vendor.img, ramdisk.img, bb2droid-build.json
tools/release/assemble.py --flavour standard --version 0.1.0 --out <new folder> \
    --kernel kernel/msm8960/out/q20_android_defconfig \
    --ramdisk <images>/ramdisk.img --system <images>/system.img --vendor <images>/vendor.img \
    --build-record <images>/bb2droid-build.json
```

The BB10 programs, the boot chooser scripts and the app package come from the `out/` folders of this repository
unless `--input ROLE=PATH` names another file. The head of `assemble.py` lists every option and every check.

## Flavours

One folder holds one flavour. What each flavour is comes from
[`devices/classic/android/flavours.json`](../../devices/classic/android/flavours.json), the definition the Android
build uses as well ([`android/README.md`](../../android/README.md), "Flavours").

| | `dev` | `standard` |
|---|---|---|
| Boot configuration (default) | `devices/classic/boot/development.json`: root shell on the USB port | `devices/classic/boot/default.json` |
| Ramdisk | debug ramdisk (`android/ramdisk/mk-q20-ramdisk.py --debug`) | plain: the build's, repacked |
| Build record (`--build-record`) | checked when given | required |
| Refused | nothing beyond the common checks | a command line with the USB root shell, logcat or touch positions in the kernel log, or no watchdog deadline (`forbidden_command_line`); a debug ramdisk; images that are not raw ext4 (their bytes are searched for the flavour property and the platform signer); images that do not say they are `standard` or say `ro.build.tags=test-keys`; images signed with a public AOSP test certificate; a build record that names the AOSP test keys, an app signed with a key of the AOSP test folder, or another device tree than this repository's; BlackBerry Wi-Fi or Bluetooth files or the GPU microcode `a225p5_pm4.fw` in the images (`Q20_FIRMWARE_IN_IMAGE` other than `false`, or one of the five paths in the record's file lists: the installer copies them from the phone to the card instead); a kernel that fails `kernel_config` (`/dev/mem`, built-in ramdisk, input event log, tmpfs user attributes, unrestricted `dmesg`, the audio codec probe, GPU microcode other than exactly `a225_pm4.fw a225_pfp.fw`: `a225p5_pm4.fw` has no licence that lets anyone pass it on, and the phone takes its own copy from the card) or was built with a configuration fragment |

Common checks: every input is there and equals the `.sha256` record of its build; the BB10 programs are ARM
programs; `settings.example` has `armed=0`; the kernel was built from the pinned base commit and from the patch
series as it is in this repository; the bundle, read back, holds that kernel, the release's ramdisk and the
preserved-memory addresses of `settings.example`; the images' flavour property, when present, names the flavour;
a build record given names the images with the hashes they have, the platform certificate they carry and the
flavour's fixed switches; images with the Bluetooth HAL (`ro.vendor.q20.bluetooth=1`, or the HAL service in the
record's file lists) come with `q20_bt=on` on the command line, since without it the kernel registers no
Bluetooth UART and the stack would restart at every switch-on.

Recorded in `release-info.txt` without refusing: files that must not be published (BlackBerry Wi-Fi and Bluetooth
firmware and the GPU microcode `a225p5_pm4.fw` in a `dev` build made with `Q20_FIRMWARE_IN_IMAGE=true`, Google apps), apps signed with a key kept in their
own source folder instead of the key folder, the build type and tags, whether the images have the Bluetooth HAL, whether
they hold the hardware test app (every image of either flavour should; a release carries no separate copy of it).

A release made with `development.json`, with a debug ramdisk, with images that hold BlackBerry firmware, the GPU
microcode `a225p5_pm4.fw` or Google apps, or with a kernel that holds `a225p5_pm4.fw` (only a kernel built with a
configuration fragment can) is for your own phone. Do not publish it; the run prints a NOTE.

## Output

The same inputs give the same bytes. Nothing comes from the clock; `SOURCE_DATE_EPOCH`, when set, is recorded and
becomes the modification time of the files. Next to the assets the folder holds `release-info.txt` (hashes of what
went in, the kernel's build record, the command line; no path of the computer) and, when the kernel has GPU
microcode built in, `LICENSE.qcom` and `NOTICE.qcom`. Intermediates are in `tools/release/out/work/`.

## Test

```sh
tools/release/hosttest/run.sh
```

Tiny made-up inputs, no phone, no container, no network. It runs the real `bb10/loader/make-boot-bundle.sh`, so the
payload template must exist (`bb10/payload/build.sh`).
