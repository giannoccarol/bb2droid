<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Bringing the fork's work upstream: layout and pull requests

Fork notes ([FORK.md](../FORK.md)), 2026-12-10. On 2026-12-09 the upstream author answered the fork's
proposal in [discussion #64](https://github.com/meowingwhitey/bb2droid/discussions/64). They
want one project, are merging the fork's pull requests one by one, and think the folder structure
needs changes so that one repository carries Android 11 and 12L, on the eMMC and on the microSD
card. This page is the fork's proposal for that layout and for the order of the pull requests. It
stays in the fork until upstream agrees on the shape.

## Where the two repositories stand

Compared at upstream `cf1e027` and fork `7c9af6b`. The fork's last common commit with upstream is
`04535117f`; since then the fork has 153 commits of its own and has ported upstream's later work
by hand, not merged it.

| Area | Upstream | Fork |
|---|---|---|
| Android device tree | `devices/classic/android/` (LineageOS 19.1, 12L) | the same, unchanged, plus `devices/classic/android-11/` (LineageOS 18.1) |
| Android build | `android/` (manifests, patches, ramdisk, gapps, build) | the same, plus `android/lineage-18.1/` (local manifest, `run.sh`, `series.txt`, prebuilt apps) and `android/emmc-init/` |
| BB10 side | loader, payload, boot chooser, tzwdt-state, preserved memory | the same, plus `bb10/emmc-map/`, the chooser's internal-storage mode and the start without waiting for the TrustZone pet |
| Boot configurations | `devices/classic/boot/*.json` | the same, plus `default-emmc.json` and `development-emmc.json` |
| Installer | `installer/` with `sdcard/` and the macOS package (`installer/macos/`) | `installer/` with `sdcard/`, `--storage emmc` (`installer/lib/emmc.py`), the Development Mode transport with a root helper, and a desktop window (`installer/gui/`); no macOS package |
| Kernel series | 115 patches | 139 patches; upstream's patches carry other numbers here (see below) |

## Proposed layout

The aim is the least churn for upstream. Nothing upstream has moves.

- **Android 12L** stays where it is: `devices/classic/android/` and `android/`.
- **Android 11** goes next to it: `devices/classic/android-11/` for the device tree and
  `android/lineage-18.1/` for its build (local manifest, build script, its own LineageOS patch
  list, prebuilt apps). The two trees duplicate some pieces, for example gralloc, the torch HAL and
  parts of the init scripts. Moving them into a shared `devices/classic/android-common/` can wait
  until both trees are in one repository and both build in CI.
- **Storage** is a choice made at installation and in the boot configuration, not a second tree:
  - `bb10/emmc-map/` maps the image files in BB10's own file system;
  - `android/emmc-init/` turns that map into block devices in the first-stage ramdisk. It does
    not depend on the Android version, so 12L can use it too;
  - the boot configurations `*-emmc.json` sit next to the microSD ones;
  - the boot chooser's storage mode and the installer's `--storage sdcard|emmc` complete it. The
    microSD path keeps working as it does now and stays the default.
- **One kernel series** for both Android versions and both storage targets, with upstream's
  numbering as the reference. Every fork patch is appended after upstream's last patch when its
  pull request is sent, and is off unless a boot word turns it on. The fork then rebases its own
  series on upstream's, so that both repositories number the same patch the same way.

## Pull requests, in order

Each pull request is small enough to review on its own, keeps CI green and changes nothing for a
microSD installation of 12L.

1. **Kernel: the eMMC behind a write fence** (fork 0081-0084). SDCC1 for Linux, with every write
   outside a sealed allow table refused in code, every switch to RPMB refused, and the boot areas
   and the modem calibration refused before any table is read. Off unless `q20_emmc=` is on the
   command line. The image checks gain the fence's items.
2. **`bb10/emmc-map`** with its host tests: the extents of a file in BB10's file system, checked
   twice.
3. **`android/emmc-init`** and its ramdisk hook: the map becomes dm-linear devices before the
   mounts.
4. **Boot chooser and boot configurations:** the internal-storage mode, the full map check before
   the start and again right before the switch, the map in the background next to the dialog,
   and the two `*-emmc.json` configurations.
5. **Installer:** `--storage emmc`, the Development Mode transport with a root helper such as
   `/base/bin/__root`, and removal of an internal-storage installation.
6. **Android 11:** `devices/classic/android-11/`, then `android/lineage-18.1/`. These may be two
   pull requests, since the device tree alone is about 150 files.
7. **Kernel patches that 12L can use as well:**
   - FunctionFS and MTP (fork 0092-0093, partly [#68](https://github.com/meowingwhitey/bb2droid/pull/68));
   - the notification LED (0094-0095);
   - the ROW I/O scheduler (0116);
   - the TSENS calibration check (0089);
   - the bounded test suspend (0090-0091);
   - no `reset_modem` device (0096);
   - the keyboard light on a touch ([#70](https://github.com/meowingwhitey/bb2droid/pull/70));
   - the capture copy ([#69](https://github.com/meowingwhitey/bb2droid/pull/69)).
8. **Boot chooser: a start without waiting for the TrustZone pet** (an early `VERIFIED-H` export,
   see [boot-time.md](boot-time.md)). It builds on
   [#72](https://github.com/meowingwhitey/bb2droid/pull/72).
9. **The desktop installer window** (`installer/gui/`), next to upstream's macOS package.

The open pull requests [#68](https://github.com/meowingwhitey/bb2droid/pull/68)-[#70](https://github.com/meowingwhitey/bb2droid/pull/70)
and [#72](https://github.com/meowingwhitey/bb2droid/pull/72)-[#74](https://github.com/meowingwhitey/bb2droid/pull/74)
stay as they are; the list above only adds to them.

## What has to be settled with upstream on the way

- **Charging.** The fork has `q20_chg=limit` (0085-0088, with a host test of the policy).
  Upstream added starting and stopping charging the way BB10 does (`q20_charge=on`, its
  0107/0110) on the same charger code. There should be one policy, and only one writer of the
  charger at a time. The fork's preference is upstream's behaviour, with whatever of the fork's
  checks upstream wants to keep.
  - To report upstream, with the fork's numbers (a phone, 2026-12-10, `q20_charge=on`, battery at
    100 % on USB): the supervisor of 0107/0110 never fails but starts a charge about every 40 s on
    a full battery, 10 starts and 10 ends of charge in 405 s. Its start threshold, VDD_MAX - 60 mV
    = 4290 mV, is above the voltage the full cell rests at (the gauge said 4278 mV open circuit),
    so two polls after each software end of charge it holds again. The fork's patch 0152 makes the
    threshold count once per source and lets VBATDET_LOW, BB10's own trigger, restart a rested
    charge no sooner than 30 minutes later, with a host test. On the phone on 2026-12-11 that gave
    1 start in 1919 s on a full battery. The 30 minutes are the fork's own choice: BB10's battmgr
    logs and the strings of its charge programs name no recharge timer.
- **Camera.** The fork had a second camera path: the `msm_camera` stack with a donor phone's HAL1
  (0126-0139, `Q20_CAMERA_HAL=donor`). Upstream has its own open V4L2 capture driver and HAL3
  (`q20_cam=v4l2`), with no proprietary files. On 2026-12-10 the fork chose upstream's: it stops
  its own path, takes upstream's driver and HAL into the Android 11 tree, and sends what it finds
  on its phone back upstream. Its `msm_camera` patches are not sent upstream.
- **Installer front ends.** The fork's desktop window and upstream's macOS package should share
  the same `installer/lib`.
- **Patch numbers.** The fork renumbered upstream's patches when it inserted its own (for example
  upstream's 0096-0104 are the fork's 0117-0125). Rebasing the fork's series on upstream's fixes
  that once.

## After the merge

The fork follows upstream's `main` by merging it, keeps only what upstream does not want, and
sends new work as pull requests first.
