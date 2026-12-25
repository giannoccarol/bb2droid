<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Instructions for AI coding tools

For contributors who use an AI coding tool in this repository. The tool reads this file; the
person using it is the author of what they submit, signs it off and stays responsible for the
result, whatever tool helped write it. [CONTRIBUTING.md](CONTRIBUTING.md) is the full set of
rules and wins where this summary is shorter.

bb2droid runs LineageOS 19.1 (Android 12L, 32-bit ARM) on the BlackBerry Classic. BB10 boots,
a loader stops QNX and hands the CPU to a Linux 3.4 kernel, and Android runs from a microSD
card. A wrong change can leave a phone that does not start.

## Repository map

| Path | Contents |
|---|---|
| `bb10/loader` | The loader: the BB10 program that performs the handoff |
| `bb10/payload` | The payload: bare-metal code that runs after QNX stops and jumps to the kernel |
| `bb10/boot-chooser`, `bb10/boot-chooser-app` | The BB10-side service that chooses BB10 or Android at boot, and its app |
| `bb10/autostart-hook`, `bb10/preserved-memory`, `bb10/tz-watchdog-state`, `bb10/physmem-read` | BB10-side helpers of the handoff |
| `bb10/emmc-map` | Fork: extent map of the image files for the installation on the internal storage (`docs/emmc-install.md`); never writes to a device |
| `bb10/emmc-update` | Fork: reads an update that Android left in its user data and writes it into `system.img` and `vendor.img` (`docs/update-from-android.md`); never opens a device |
| `bb10/common` | Shared header, symbol check, build image for the BB10 side |
| `kernel/msm8960` | Kernel recipe: pinned base commit, `patches/` series, build and check scripts |
| `android/` | LineageOS build environment, manifests, source patches, ramdisk tool; `android/hosttest` checks the flavour definition and the files that implement it, the firmware import and the Bluetooth address script |
| `devices/classic/` | Everything specific to the Classic: BB10-side profile, boot configurations, hardware tables, Android device tree |
| `devices/classic/android/flavours.json` | The definition of the `standard` and `dev` flavours, read by the Android build and the release assembly |
| `devices/_template/` | Skeleton for another device |
| `installer/` | The installer and uninstaller (`installer/bb2droid`), run on a computer; they contact the phone. `installer/sdcard` holds the card layout and write plan; `installer/gui` runs the same installer in a window (fork) |
| `artwork/boot-picture` | Boot picture and its generator |
| `tools/release` | Release assembly: checks finished build outputs and makes the folder the installer takes. Contacts no phone |
| `tools/perf` | Performance measurements on a running phone (through the USB root shell of the development configuration) and their summaries on the computer. Developer tool, unsupported |
| `tools/` (other folders) | Developer tools, unsupported |
| `docs/` | Documentation: `architecture.md` (with the glossary), `building.md`, `install.md`, `removal.md`, `status.md`, `security.md`, `porting.md` |
| `local/` | Git-ignored. Build inputs that cannot be redistributed. Never add it to a commit |

Each component has a `README.md` with its build, its tests and its inputs. Read it before
changing the component.

## Hard rules

1. **Never touch a device unless the person asks for it in this conversation.** No `ssh`, no
   `adb`, no `BB2DROID_SSH` helper, no `dd`, no `diskutil`, nothing under `/dev/`, and none of
   the scripts that do these (`tools/host-run/*`, `bb10/*/install.sh`, `bb10/loader/push*.sh`,
   `bb10/loader/loader-stage.sh`, `installer/bb2droid` with anything but `--help`: its
   commands contact the phone, `--dry-run` included). Host tests and builds are safe.
2. **Never write to the BB10 boot areas or the modem calibration data,** and never add code
   that can. Do not switch on kernel options the configuration keeps off for that reason, and
   do not loosen a refusal in the loader, the payload, `make-atags.py`, `check-image.py` or
   the card writer.
3. **Never commit** firmware, binary blobs, keys or passcodes, build outputs, or anything
   under `local/`; identifiers of a person or a phone (serial number, IMEI, PIN, MAC address,
   network name, account name, real name, email address, host name, home folder path); logs
   with key or touch events, or any raw log. This applies to commit messages and pull request
   text as well.
4. **Keep the licence headers.** New files start with `SPDX-License-Identifier: Apache-2.0`
   and `Copyright The bb2droid Authors` (`GPL-2.0-only` for files a kernel patch creates).
   Leave the notices of adapted files unchanged.
5. **English only,** in code, comments, messages, documentation and names. Android
   localisation resources are the exception.
6. **Use the glossary terms** of `docs/architecture.md`: handoff, loader, payload, boot bundle,
   boot chooser, boot chooser app, autostart hook, parked core, preserved memory, AP watchdog,
   PMIC watchdog, TrustZone watchdog. Do not invent synonyms.
7. **Kernel changes go through the patch series.** Do not edit files in
   `kernel/msm8960/patches/` by hand; follow "Kernel changes" in `CONTRIBUTING.md` and add
   patches at the end.
8. **Do not add `Signed-off-by` for a person.** The sign-off is a legal statement by the human
   author, who adds it with `git commit -s`. Do not pass `-s` yourself and do not write the
   line into a message.
9. **No "generated with" line** in pull request descriptions, issue text or documentation. A
   `Co-Authored-By` commit trailer naming the tool is the place to show its part, and the only
   place a tool is named.
10. Keep identifiers that other components read (file names, environment variables, output
    tokens that tests parse, kernel command-line switches, Android module names, SELinux
    types) unless the task is to rename them everywhere at once.
11. A new dependency needs an entry in `THIRD-PARTY-NOTICES.md` in the same change.
12. Do not weaken, skip or delete a test or a static check to make something pass.
13. **A file the build fetches is fetched by the installer too.** When a change makes the build
    download a driver, firmware or prebuilt that a published release does not carry (the Adreno
    user-space driver, for example), the same change updates the installer: it fetches the file
    from the same pinned source, checks it against the same pinned sha256, puts it on the phone
    where Android finds it, and removes it at uninstall, with a case in the installer's host test
    against the fake phone. `docs/install.md` and the release notes say what is fetched and from
    where. A release must install without anyone building from source.

## Build

macOS with Docker Desktop is the only verified host. Inputs come from `local/`; see
`docs/building.md` and each `README.md`. From the repository root:

```sh
docker build -t bb2droid-bb10-build bb10/common      # once
bb10/payload/build.sh
bb10/loader/build.sh
bash bb10/boot-chooser/build.sh
bash bb10/boot-chooser-app/build.sh
kernel/msm8960/build.sh q20_defconfig
kernel/msm8960/build.sh q20_android_defconfig        # needs local/gpu-firmware
kernel/msm8960/build.sh q20_android_test_defconfig   # needs local/gpu-firmware
```

Without `local/gpu-firmware`, `q20_android_defconfig` builds only as a check
(`CONFIG_FRAGMENT=no-gpu-firmware.config OUT_NAME=q20_android_defconfig-no-gpu-firmware`); such a
kernel cannot start the GPU and is not for a phone.

The other `bb10/*` tools each have a `build.sh` of the same kind. The Android build takes
hours and about 200 GB; do not start it unless asked (`android/README.md`).

If an input under `local/` is missing, say so and stop. Do not download a replacement from
somewhere else and do not stub it out.

## Test

No test needs a phone. Without Docker or extra packages:

```sh
python3 kernel/msm8960/make-atags.py selftest
python3 kernel/msm8960/patch-crumb-addr.py selftest
python3 kernel/msm8960/tz-proto-test.py
python3 kernel/msm8960/chg-policy-test.py           # also needs a C compiler
python3 bb10/payload/make-payload.py --selftest
python3 bb10/loader/pack-bundle.py selftest
python3 -I installer/sdcard/sdcard.py selftest
python3 -I tools/register-dump/regdump-compare.py --selftest
sh tools/register-dump/host-test.sh                 # also needs ksh
sh tools/audio-probe/hosttest/run.sh                # also needs ksh
sh tools/modem-probe/hosttest/run.sh                # also needs ksh and dash; about two minutes
sh tools/modem-sim/hosttest/run.sh                  # the ARM build too when local/android-ndk-r23c is there
sh tools/ims-probe/hosttest/run.sh                  # the IMS probe against a simulated modem and P-CSCF
sh tools/camera-probe/hosttest/run.sh               # also needs ksh; the camera finder and the frame tools
python3 -I tools/serial/hosttest/test_watch.py      # the serial watcher; a repository path without blanks
sh devices/classic/android-11/device/camera/v4l2/hosttest/run.sh   # the camera HAL3; Linux and a C compiler
sh devices/classic/android/device/modem/ril/hosttest/run.sh        # the QMI RIL against the simulated modem
sh tools/cal-check/hosttest/run.sh                  # reads a sparse file of about 15 GB
python3 -I devices/classic/android-11/device/telephony/hosttest/test_telephony.py
sh tools/charge-probe/hosttest/run.sh               # ksh used when present
sh tools/gnss-probe/hosttest/run.sh                 # the GNSS reports; about one minute
python3 artwork/boot-picture/host-draw-test.py
bb10/autostart-hook/hosttest/run.sh                 # also needs a C compiler
android/hosttest/run.sh                             # also the firmware import and the Bluetooth address script
devices/classic/android/device/sensors/hosttest/run.sh   # Linux and a C compiler; elsewhere Docker
python3 -I tools/perf/hosttest/test_perf.py         # runs the phone scripts under sh, ksh, dash if found
sh tools/selinux/hosttest/run.sh                    # the SELinux denial list on made-up logs
installer/hosttest/run.sh                           # also needs ksh, a C++ compiler and zlib; takes minutes
installer/gui/hosttest/run.sh                       # the desktop installer's server; same needs
tools/release/hosttest/package-test.sh              # release zip and launcher; also needs ksh and a C compiler
```

With a built payload (`bb10/payload/build.sh`):

```sh
bb10/loader/hosttest/bundle-test.sh
tools/release/hosttest/run.sh
```

With a built payload and loader and a Python that has the `unicorn` package:

```sh
BB2DROID_EMU_PYTHON=<python> bb10/payload/hosttest/run.sh
BB2DROID_EMU_PYTHON=<python> bb10/loader/hosttest/run.sh
```

With Python that has Pillow, and the DejaVu fonts in `local/dejavu`:

```sh
sh bb10/boot-chooser-app/hosttest.sh
```

With Docker:

```sh
sh bb10/boot-chooser/host-test.sh
bb10/physmem-read/hosttest/build-and-run.sh
bb10/emmc-map/hosttest/build-and-run.sh
bb10/emmc-update/hosttest/build-and-run.sh
bb10/preserved-memory/hosttest/build-and-run.sh
bb10/tz-watchdog-state/hosttest/build-and-run.sh
sh tools/bluetooth-hci/host-test.sh
sh tools/modem-probe/hosttest/run.sh --busybox      # after a test-configuration kernel build
```

With a kernel build:

```sh
python3 kernel/msm8960/check-image.py [--android [--test]] [out name]
python3 kernel/msm8960/check-android-config.py [--test] [out name]
python3 kernel/msm8960/smp-entry-test.py [out dir]
python3 kernel/msm8960/asid-switch-test.py [out dir]
```

## Definition of done

- The host tests of every component the change touches pass, and so do the tests of
  components that read what it changed (the loader tests after a payload change, `tz-proto-test.py`
  after a change to the TrustZone watchdog data formats on either side).
- Components that build still build, with their static checks passing.
- After a kernel change, the whole series applies to the pinned base and the three
  configurations build.
- Text that a test or another component parses was changed on both sides.
- The component's `README.md` and the pages under `docs/` still describe what the code does.
- `CHANGELOG.md` has a line under `Unreleased` when a user would notice the change.
- New files carry the licence header; nothing from rule 3 is in the diff.
- `tools/ci/run.sh meta` and `tools/ci/run.sh host-tests` pass; they are what CI runs on every
  pull request ("Continuous integration" in `CONTRIBUTING.md`).
- Report which tests you ran and which you could not run and why. A passing host test says
  nothing about the phone: state plainly that the change was not tested on a device, so the
  person can fill in the pull request form truthfully.
