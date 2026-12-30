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
| Ramdisk | debug ramdisk (`android/ramdisk/mk-q20-ramdisk.py --debug`); `--ramdisk-mode plain` gives the plain one | plain: the build's, repacked |
| Build record (`--build-record`) | checked when given | required |
| Refused | nothing beyond the common checks | a command line with the USB root shell, or logcat or touch positions in the kernel log (`forbidden_command_line`); a command line without `q20_wdt=takeover`, `q20_wdt_max=0`, `q20_tz=pet` and `q20_tft=pet`, each exactly once and with no other word of that name (`required_command_line`: the kernel pets its three watchdogs itself and for ever; `q20_wdt_max` is a maximum uptime, so a number or no word resets a healthy phone); a debug ramdisk; images that are not raw ext4 (their bytes are searched for the flavour property and the platform signer); images that do not say they are `standard` or say `ro.build.tags=test-keys`; images signed with a public AOSP test certificate; a build record that names the AOSP test keys, an app signed with a key of the AOSP test folder (these four the other way round with `--test-keys`, below), or another device tree than this repository's; a file of the Adreno user-space driver in a vendor image (the build record must say `Q20_GPU_DRIVER_IN_IMAGE=false` and carry the SHA-256 of every file of `vendor.img`, none of which may be a value of the device tree's `gpu-driver/q20-gpu-driver.txt`: the installer fetches the driver instead); BlackBerry Wi-Fi or Bluetooth files or the GPU microcode `a225p5_pm4.fw` in the images (`Q20_FIRMWARE_IN_IMAGE` other than `false`, or one of the five paths in the record's file lists: the installer copies them from the phone to the card instead); a kernel that fails `kernel_config` (`/dev/mem`, built-in ramdisk, input event log, tmpfs user attributes, unrestricted `dmesg`, the audio codec probe, GPU microcode other than exactly `a225_pm4.fw a225_pfp.fw`: `a225p5_pm4.fw` has no licence that lets anyone pass it on, and the phone takes its own copy from the card) or was built with a configuration fragment |

A `dev` release for a phone in daily use: `--ramdisk-mode plain --boot-config devices/classic/boot/hardened.json`
with a kernel built with the fragment `kernel/msm8960/hardened.config`. It keeps the `dev` images and every
hardware word of `development.json`, and has no USB root shell, no debug ramdisk (adb asks for each computer's
key; a core service that keeps crashing during boot restarts the phone, as on a stock build) and SELinux enforcing
from boot. `release-info.txt` then says `usb_root_shell=0`, `ramdisk_debug=0`, `kernel_devmem=0`,
`kernel_builtin_ramdisk=0` (the fragment takes the test initramfs out of the kernel; one phone has booted a kernel built
that way, 2026-12-19) and `kernel_fragment=hardened.config`. `release.json` says the same under `boot`
(`usb_root_shell`, `ramdisk_debug`, `selinux`, read back from the finished bundle), and the installer goes by that: it
asks for the phrase `open to anyone with a cable` only for a release with a USB root shell or a debug ramdisk, and
`go` waits for a USB serial port only for one with the shell. It is still a `dev` release (userdebug images, test hardware drivers) and not
for publication. [`docs/security.md`](../../docs/security.md), "The hardened configuration", says what it closes
and what it leaves open, and what a phone booted from such a release showed (2026-12-18).

Common checks: every input is there and equals the `.sha256` record of its build; the BB10 programs are ARM
programs; `settings.example` has `armed=0`; the kernel was built from the pinned base commit and from the patch
series as it is in this repository; the bundle, read back, holds that kernel, the release's ramdisk and the
preserved-memory addresses of `settings.example`; the images' flavour property, when present, names the flavour;
`system.img` and `vendor.img` are of one build (see below);
a build record given names the images with the hashes they have, the platform certificate they carry and the
flavour's fixed switches; images with the Bluetooth HAL (`ro.vendor.q20.bluetooth=1`, or the HAL service in the
record's file lists) come with `q20_bt=on` on the command line, since without it the kernel registers no
Bluetooth UART and the stack would restart at every switch-on.

One build. `assemble.py` reads `ro.system.build.fingerprint` from the bytes of `system.img` and
`ro.vendor.build.fingerprint` from those of `vendor.img` and refuses the release when they differ. Android compares
the two at every start and shows "There's an internal problem with your device" when they differ (seen on one phone
after every boot, with a vendor image built a day after the system image: the build puts its date into the
fingerprint). The refusal names both values and the way out: build both images in one run, or build one again with
`BUILD_DATETIME` set to the build date of the other, which the message gives when the image has it
([`docs/building.md`](../../docs/building.md), "One image again"). The values come from the images and not from the
build record, because a record names only the images its own run made. A fingerprint that is not found (an image
that is not raw ext4, as a `dev` release may have) gives a NOTE and no refusal. Both values are in
`release-info.txt` (`system_build_fingerprint`, `vendor_build_fingerprint`).

Recorded in `release-info.txt` without refusing: files that must not be published (BlackBerry Wi-Fi and Bluetooth
firmware and the GPU microcode `a225p5_pm4.fw` in a `dev` build made with `Q20_FIRMWARE_IN_IMAGE=true`, Google apps), apps signed with a key kept in their
own source folder instead of the key folder, the build type and tags, whether the images have the Bluetooth HAL, whether
they hold the hardware test app (every image of either flavour should; a release carries no separate copy of it).

`--test-keys` assembles a `standard` release that is signed with the public AOSP test keys and says so
([`docs/security.md`](../../docs/security.md), item 1 of the minimum bar: the maintainer's decision for the
project's public releases, and what such a signature is worth). Without the flag those keys stay refused. With it
the release must be what it says: the platform certificate is the AOSP test one, the images say
`ro.build.tags=test-keys`, the build record says they were signed with the build's default keys (built with
`BB2DROID_TEST_KEYS=1`, [`android/README.md`](../../android/README.md)), and the
name of the output folder contains `test-keys`: the zip gets its name from it, and System update on the phone looks for that word. The version
itself no longer has it (up to 0.3.13 it had to end in `-testkeys`).
`release-info.txt` says `signing=aosp-test-keys` (`signing=own-keys` for every other `standard` release) and the
run prints a NOTE. Every other check of `standard` stays; the flag is refused for `dev`.

```sh
python3 tools/release/assemble.py --flavour standard --test-keys --version 0.3.14 \
    --out <folder>/bb2droid-classic-0.3.14-standard-test-keys ...
```

A release made with `development.json`, with a debug ramdisk, with images that hold BlackBerry firmware, the GPU
microcode `a225p5_pm4.fw` or Google apps, or with a kernel that holds `a225p5_pm4.fw` (only a kernel built with a
configuration fragment can) is for your own phone. Do not publish it; the run prints a NOTE.

## Android 11 and the internal storage (fork)

`--device-tree android-11` assembles a release of the fork's LineageOS 18.1 build
([`android/lineage-18.1/README.md`](../../android/lineage-18.1/README.md)): the ramdisks' fstab and the device tree
state in the build records are then checked against `devices/classic/android-11/device` instead of the 12L tree
`devices/classic/android/device` (`--device-tree android`, the default). Nothing else changes; without the option a
release is what it was, and `release-info.txt` gets a `device_tree=` line only for the Android 11 tree.

`--emmc-ramdisk` and `--emmc-vendor` (both or neither) add the files of the installation on the internal storage
([docs/emmc-install.md](../../docs/emmc-install.md)), the optional roles of
[`installer/lib/release.py`](../../installer/lib/release.py), all of which `installer/bb2droid install --storage emmc`
(and `go --storage emmc`) needs, except `emmc-update`:

| Role | Made from |
|---|---|
| `emmc-map` | `bb10/emmc-map/out/emmc-map` (`--input emmc-map=PATH`), checked against its `.sha256` and as an ARM program like the other BB10 programs |
| `emmc-update` | `bb10/emmc-update/out/emmc-update`, the same way. For [updates from within Android](../../docs/update-from-android.md); a release without it can only be installed from a computer |
| `boot-emmc.bundle` | `bb10/loader/make-boot-bundle.sh` with the kernel, the preserved-memory and parked core addresses and the run id of `boot.bundle`, the eMMC boot configuration (`devices/classic/boot/development-emmc.json` for `dev`, `default-emmc.json` for `standard`, or `--emmc-boot-config`) and the eMMC ramdisk: `--emmc-ramdisk` passed through `android/ramdisk/mk-q20-ramdisk.py --emmc-init android/emmc-init/out/q20-emmc-init --emmc-map-slot`, with `--debug` for `dev` as the other ramdisk (`--input emmc-init=PATH` names another first step; it must equal its `.sha256`) |
| `vendor-emmc.img` | `--emmc-vendor`; xz-compressed with `--xz` like the other images |

`system.img` serves both storages. The eMMC images come from a second build of the same tree with
`Q20_STORAGE=emmc`, which needs to make only `vendorimage ramdisk`; its `bb2droid-build.json` is `--emmc-build-record`,
required for `standard` and checked for `dev` when given.

```sh
tools/release/assemble.py --flavour dev --version 0.1.0-dev1 --out <new folder> --device-tree android-11 \
    --kernel kernel/msm8960/out/q20_android_defconfig \
    --ramdisk <sd>/ramdisk.img --system <sd>/system.img --vendor <sd>/vendor.img --build-record <sd>/bb2droid-build.json \
    --emmc-ramdisk <emmc>/ramdisk.img --emmc-vendor <emmc>/vendor.img --emmc-build-record <emmc>/bb2droid-build.json
```

Refused besides the checks above, for both flavours:

- a device tree without `rootdir/etc/fstab.classic.emmc` (the 12L tree has none, so an eMMC release needs
  `--device-tree android-11`); an eMMC ramdisk whose `/fstab.classic` is not that file;
- an eMMC bundle that, read back like `boot.bundle` and under the same flavour rules (command line, debug ramdisk,
  `q20_bt=on` with the Bluetooth HAL), does not carry the eMMC ramdisk made here: a gzip archive with the given
  first step as `/init`, the build's init as `/init.android` and the eMMC fstab, followed by an uncompressed archive
  that holds only the empty map slot `/emmc.map`; a bundle in which `installer/lib/emmc.py` `fill_slot()` finds no
  single empty map slot inside the ramdisk segment; a command line whose last `q20_emmc=` word is not `rw` or whose
  last `q20_sd=` word, if it has one, is not `off`;
- a `system.img` or `vendor-emmc.img` that is not raw ext4 or not a whole number of MiB (the installer writes them as
  files on the internal storage, and the first step of the ramdisk checks the ext4 superblock); a `vendor-emmc.img`
  without the bytes of `fstab.classic.emmc` (the build copies it to `/vendor/etc/fstab.classic`), or a `vendor.img`
  with them; a `vendor-emmc.img` whose flavour property names another flavour;
- an eMMC build record that fails the checks of a build record, with `vendor-emmc.img` as its `vendor.img` and the
  eMMC ramdisk as its `ramdisk.img`; that names a `system.img` other than the release's; that does not say
  `Q20_STORAGE=emmc`;
- a folder in which `installer/lib/release.py` does not find all three files (`has_emmc()`).

`release-info.txt` gets `emmc_*` lines (boot configuration, command line, first step, ramdisk, `vendor-emmc.img`,
Bluetooth switch, eMMC build record); a release without the eMMC options has none. Intermediates of the eMMC bundle
are in the `emmc/` folder of the work folder. Host-tested with made-up inputs; no release made this way has been
installed on a phone yet.

## Output

The same inputs give the same bytes. Nothing comes from the clock; `SOURCE_DATE_EPOCH`, when set, is recorded and
becomes the modification time of the files. Next to the assets the folder holds `release-info.txt` (hashes of what
went in, the kernel's build record, the command line; no path of the computer) and, when the kernel has GPU
microcode built in, `LICENSE.qcom` and `NOTICE.qcom`. Intermediates are in `tools/release/out/work/`.

A release with the files of the internal storage also says, in `release.json`, how many allow entries the write
fence of its kernel takes (`emmc_fence_entries`; `release-info.txt` has the same line). The number is read from the
patch series the kernel was built from, which the kernel check has tied to the image: the last value a patch gives
`Q20_EMMC_MAX_EXTENTS` (64 since patch 0081). The installer refuses a user data that would lie in more pieces than
that; for a release that does not say it assumes the smallest table of the series
([`installer/lib/release.py`](../../installer/lib/release.py)).

## Release zip

`package.py` packs a finished release folder, the installer and a launcher for macOS into one zip, the file to
publish. It builds nothing and contacts no phone. Python 3.8 or later, standard library only.

```sh
tools/release/package.py --release <release folder> --zip bb2droid-0.1.0-standard.zip
```

Everything is under one folder, `bb2droid-<release>-<flavour>/`:

| Path in the zip | What |
|---|---|
| `Install bb2droid.command` | The launcher, [`installer/macos/install-bb2droid.command`](../../installer/macos/install-bb2droid.command). Double-clicked in Finder it opens in Terminal, checks for `python3` and, where a Python with Tk 8.6 or later is found, opens the installer's window (`installer/bb2droid gui --release release`); otherwise it runs `installer/bb2droid go --release release` ([docs/install.md](../../docs/install.md#from-a-release-zip-macos)) |
| `README.txt` | Made by `package.py`: what this is, how to install from the zip, what is in it, under which licences. For a release that is not for publication its first lines say so |
| `release/` | The release folder as it is: `release.json`, the files it names, `release-info.txt`, and `LICENSE.qcom` and `NOTICE.qcom` when the kernel has GPU microcode built in |
| `installer/bb2droid`, `installer/lib/*.py`, `installer/phone/*.sh`, `installer/sdcard/sdcard.py`, `bb10/boot-chooser/device-install.sh`, `bb10/boot-chooser/device-remove.sh`, `bb10/autostart-hook/device-hook.sh` | The installer and the phone-side scripts it sends, at their places in this repository: what it loads or sends at run time and nothing else (a host test compares the list with the modules) |
| `LICENSE`, `NOTICE`, `THIRD-PARTY-NOTICES.md`, the texts in `LICENSES/`, `bb10/boot-chooser-app/FONT-LICENSE.txt` | Licence and notice texts: the project's code, the kernel in the boot bundle (GPL-2.0-only), the images, the app's font |
| `SHA256SUMS` | The SHA-256 of every other file, for `shasum -a 256 -c SHA256SUMS` |

Next to the zip it writes `<zip>.sha256` (`<sha256>  <name of the zip>`), for `shasum -a 256 -c`.

Refused, with exit status 3 and nothing left behind: a folder whose `release.json` does not verify, that holds
anything but what `assemble.py` writes, or that holds a link; a `release-info.txt` that is missing or names another
release or flavour; a kernel with GPU microcode built in without both `.qcom` texts; an output that exists. A release
that is not for publication is refused unless `--allow-dev` is given: the `dev` flavour, a `release-info.txt` that
does not say `usb_root_shell=0`, `ramdisk_debug=0`, `platform_cert_is_aosp_test=0`, `kernel_devmem=0` and
`not_for_publication=none`, or a kernel with `a225p5_pm4.fw`. A zip made with `--allow-dev` is for your own phone;
its `README.txt` begins with NOT FOR PUBLICATION. Never publish it.

The same inputs give the same bytes: entries in the order of their names, one time for all of them (that of
`source_date_epoch` in `release-info.txt` when it is set, otherwise 1980-01-01 00:00), mode 755 for
`installer/bb2droid` and the launcher and 644 for the rest, no extra fields, no folder entries. Images packed with xz
and the app package are stored, everything else is deflated, so the bytes also depend on the zlib of the Python that
runs it. The finished zip is read back with the installer's own reader
([`installer/lib/package.py`](../../installer/lib/package.py)), every file compared with `SHA256SUMS`.

GitHub takes no release asset of 2 GiB or more. Deflated, the raw images of the current build stay well below that (a
`dev` release with a 3 GiB `system.img` gave a zip of 552 MB); `package.py` prints a NOTE when a zip reaches 2 GiB, and
then the release has to be assembled with `--xz`.

`installer/bb2droid go --release <zip>`, `install --release <zip>` and `guided --release <zip>` take the zip itself. What the installer
checks before it unpacks anything and before it contacts the phone, and where it unpacks the release folder, is
described at the top of `installer/lib/package.py`.

## Where the files lie (fork)

`blockmap.py RELEASE FOLDER` reads the two images of a finished release (its zip, or the release folder) and writes
`system.base_fs` and `vendor.base_fs`: which blocks each file has. The next Android build takes them with
`Q20_KEEP_LAYOUT`, so that an update from within Android brings what changed and not what only moved
([docs/building.md](../../docs/building.md#keep-the-files-where-they-are)).

## Test

```sh
tools/release/hosttest/run.sh
tools/release/hosttest/package-test.sh
python3 -I tools/release/hosttest/test_blockmap.py
```

Tiny made-up inputs, no phone, no container, no network. `run.sh` tests `assemble.py`. It runs the real
`bb10/loader/make-boot-bundle.sh`, so the payload template must exist (`bb10/payload/build.sh`). Both flavours are
assembled with and without the files of the internal storage, from stand-ins for `emmc-map` and `q20-emmc-init` and
1 MiB images; the eMMC bundle is filled with a map through `installer/lib/emmc.py` as the installer does it.

`package-test.sh` tests `package.py`, the installer's reading of a zip and the launcher, against the installer's fake
phone ([`installer/README.md`](../../installer/README.md), "Tests"); it needs a C compiler and a ksh. It checks: the
same zip from the same inputs; the layout and the list of installer files; the refusals when packing, `dev` without
`--allow-dev` among them; that a zip with a path that leaves its folder, a link, a folder entry, a file too many or
too few, a changed file, or a size or hash that differs from `release.json` is refused before the phone is
contacted; and the launcher run from an unzipped zip: without `python3`, a dry run with the installer's own profile
that changes nothing, the whole way from the double-click to the start of Android (with the waits of `go` replaced
by ones that do not wait), a phone that is locked when the launcher starts and is waited for, a changed installer
file.
