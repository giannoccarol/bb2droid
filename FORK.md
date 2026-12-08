<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# About this fork

`giannoccarol/bb2droid` is a fork of [meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid).
Everything that makes Android run on the BlackBerry Classic, the handoff from BB10, the
loader and the payload, the kernel and its drivers, the Android device tree and the
installer, is the work of the bb2droid authors upstream. This fork builds on it and does
not replace it; the credits in [README.md](README.md) are theirs and stay as they are.

## What this fork adds

| Goal | Why | State |
|---|---|---|
| **Installation on the internal storage (eMMC)**, no microSD card needed | A Classic without a card, faster storage than the card written through the phone, and a phone that keeps everything in one place | Designed: [docs/emmc-install.md](docs/emmc-install.md). Step 1, [bb10/emmc-map](bb10/emmc-map/README.md), is built and host-tested. Nothing of it has run on a phone yet |
| **A desktop installer with a BB10-style interface**, for Linux and Windows | One window that walks through the checks, the installation and the removal, for people who do not use a terminal | Built: [installer/gui/README.md](installer/gui/README.md). Runs the installer of upstream unchanged in its steps; tested against the installer's fake phone, not yet with a phone |
| **A second way into the phone**: Development Mode and a root helper | Phones rooted with a helper such as `/base/bin/__root` and no root SSH key | In the installer's transport (`login_user`, `root_helper`); tested against the fake phone only |
| **Android 11 (LineageOS 18.1)** in place of Android 12L | Lighter on 2 GB of RAM and an Adreno 225, and Android 11 does not need the eBPF support that 12L needs on a 3.4 kernel; the kernel base was made for LineageOS 18.1 in the first place | In progress: [android/lineage-18.1/README.md](android/lineage-18.1/README.md), device tree in `devices/classic/android-11/device`. The product configuration is read by Android 11; first full build running. The kernel and everything on the BB10 side stay shared with upstream |

Upstream keeps the eMMC out on purpose: it is not write-protected apart from the boot areas,
and it holds BB10 itself and the modem calibration data. The eMMC installation here keeps
BB10 and its data where they are and puts Android in files inside BB10's own user
partition; the kernel is only allowed to write the sectors of those files, and refuses the
boot areas, the calibration data and every other partition in code, before any table says
otherwise. [docs/emmc-install.md](docs/emmc-install.md) explains the design and its risks.

## How this fork works with upstream

- `main` follows `upstream/main` through merges; nothing of upstream is rewritten.
- New files follow upstream's rules ([AGENTS.md](AGENTS.md), [CONTRIBUTING.md](CONTRIBUTING.md)):
  licence headers, English, kernel changes as new patches at the end of the series.
- What upstream may want, the desktop installer and the eMMC support as an option, is offered
  back as pull requests.

## Research brought into the fork

Before this fork, the same Classic model (SQC100-1, BB10 10.3.3.3216) was studied in
[giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android):
the eMMC layout and its write protection, the RAM map, a hardware inventory, the display's
registers and clocks, BB10's boot and root access, and an own loader that stopped QNX on both
cores but never got a kernel started. Those notes are in [docs/research/](docs/research/);
where they and bb2droid's documentation disagree, bb2droid's is the newer finding.

## Credits

- **meowingwhitey and the bb2droid authors**: bb2droid, on which all of this stands.
- Everyone credited in [README.md](README.md) and [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
- This fork: giannoccarol.
