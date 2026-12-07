<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Installation

> **This page is incomplete. Installation is not automated yet.**
> There is no installer and no published image. The sections below state what is already known
> and mark what is still missing with `TODO (installer)`. Until the installer exists, bb2droid
> can only be put on a phone by someone who builds it from source and works with the individual
> component scripts, which is development work and not a supported way to install.
> Do not follow this page as a procedure yet.

This guide is for a developer who is at home in a terminal and has never seen this project. It
will take you from a rooted BlackBerry Classic to a running Android, and back.

## What you will end up with

- A BlackBerry Classic that still boots BlackBerry 10 from its internal storage, unchanged.
- An app on the BB10 home screen, **Boot Chooser**, and a small root service behind it. From the
  app, or from a dialog shown after BB10 has booted, you start Android.
- Android 12L (LineageOS 19.1) on a microSD card. Restarting Android brings BB10 back.

Android on this phone is not complete. There is no sound, no telephony, no camera and no GPS, and
the battery is charged without supervision by Android. Read the
[status table](status.md) before you start.

## Risks

Read all of this first.

- **Rooting is the risky part, and it is not done by this project.** bb2droid needs a phone that
  is already rooted with AutoRoot. Rooting reflashes the phone's OS image with a patched one and
  **wipes the phone**. A failed flash can leave a phone that does not boot.
- **A rooted phone is a weaker phone.** After rooting, any BB10 app can become root. This stays
  so after bb2droid is removed.
- **The microSD card is erased** and repartitioned. BB10 cannot use the card for its own files
  while it holds Android.
- **The handoff can fail.** The AP watchdog keeps running through the handoff, and the code
  relies on it: when the payload stops or the kernel does not start, the watchdog resets the
  phone and BB10 boots again. How the phone recovers from every kind of failed handoff has not
  been characterised.
- **Android on this phone is not secure.** Test-key signed, SELinux permissive, user data
  unencrypted on a removable card. See [security.md](security.md). Do not keep data on it that
  you cannot afford to lose or expose.
- **Charging.** Android does not control the charger. Do not leave the phone charging unattended
  while Android runs.
- **No calls while Android runs, emergency calls included.**

bb2droid does not write to the phone's boot areas, OS partitions or modem calibration data.
What it places on the phone is listed in [removal.md](removal.md).

## What you need

### The phone

- A **BlackBerry Classic, model SQC100-1**, running **BB10 10.3.3.3216**. No other model and no
  other OS version is supported: part of the software is tied to this exact firmware build and
  refuses to run on anything else.
- How to check: on the phone, Settings → About shows the model and the OS version. Not verified
  for this page.
  TODO (installer): the installer will identify the connected phone and refuse an unsupported
  one.

### A rooted phone

The phone must be rooted with **AutoRoot** (<https://bb10.root.sx>). Follow its own instructions.
bb2droid does not include AutoRoot or anything made with it.

Notes from rooting the one phone this project was developed on. They are taken from the records
made at the time. **As performed once, not re-verified**: an already rooted phone cannot be
rooted again to check them.

What was used: AutoRoot v4 and its flashing tool `bb10mt` (the Apple silicon macOS build), with
the official BlackBerry autoloader for 10.3.3.3216 as input. The tool needed `libusb` and `lzo`
from Homebrew and found them through `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`.

Where it differed from the usual procedure:

1. **Neither loader table had a working entry for the SQC100-1.** The loader table in the
   AutoRoot v4 archive (`bb10mt.ini`) had no entry for this phone's hardware ID. The latest table
   in the AutoRoot author's repository assigns it the loader `LDR_68`, the same loader as for a
   Q10 (SQN100-3). That loader was sent completely (100%) but did not start, and the phone booted
   as usual. The tool's device list has a second Classic hardware ID, and the table assigns that
   one the loader `LDR_00`. `LDR_00` is the loader that ran on this phone.
2. **That loader had to be taken from the official autoloader.** In the archive's `loaders.dat`,
   `LDR_00` could not be read: its CRC32 did not match. `bb10mt autoloader loaders` extracted the
   loaders from the official autoloader. The file it produced for the other Classic hardware ID
   was placed in a `loaders/` folder inside the folder the tool was run from, renamed to carry
   this phone's hardware ID: `loader_<hardware ID>-00.bin`, the ID written as eight hexadecimal
   digits in upper case. The tool uses a file there in preference to its table. The flash log
   confirms it: its `loader:` line names that file.
3. **SSH keys.** The archive carries an `authorized_keys2` file holding the AutoRoot author's
   key, and SSH host keys dated 2015. Both were replaced with newly generated keys before the
   patched image was built. The patched image was then checked: it held the new key and no copy
   of the archive's key.
4. **Passcode.** The boot ROM asked for the device passcode before the loader was sent. The
   prompt showed ten attempts.
5. **Order of connecting.** The tool was started first, with the phone switched off and the cable
   unplugged. Then the cable was plugged into the switched-off phone. `bb10mt info` was run
   before `bb10mt flash`.
6. **Mac USB port.** After an earlier read-only check, one USB port of the Mac kept treating the
   disconnected phone as connected (`LIBUSB_ERROR_IO`), and no new connection was made on that
   port. On another port it worked at once.
7. **Tool output.** `bb10mt` holds back its output when it writes to a pipe. Run under
   `script -q -t 0`, which gives it a pseudo-terminal, it printed as it went.

What was flashed, and how it showed that it had worked:

- Two files made by `bb10mt batch` from the autoloader and AutoRoot's `patch.txt`: the patched OS
  image (`.0.unsigned`) and the stock radio image (`.1.signed`). For each, the tool printed
  `Send signature` and `Done`, then `Rebooting phone...`. Flashing took about four minutes.
- `bb10mt nuke` and anything that writes the boot areas or the modem calibration data were not
  used. Every bricked phone found when this was looked into had been bricked that way.
- The phone started to the home screen without the setup wizard. About four minutes after the
  flash ended, AutoRoot's install log on the phone reported `SUCCESS`, and root SSH over USB
  answered with the new key.
- After a later restart with no USB cable attached, root SSH did not come up until BlackBerry
  World had been opened once.

What it did to the phone:

- The phone was wiped. Contacts, messages, accounts and installed apps were lost; there had been
  no way to back them up. A copy of the shared storage had been taken.
- The device passcode was gone.
- The phone's clock was back in 2018.

The same `bb10mt batch` run also produced the signed stock OS image (`.0.signed`). Flashing it
with the stock radio image in the same way is the way back to stock. That has not been done on
this phone.

TODO: the records do not give the arguments passed to `bb10mt autoloader loaders`. Find them in
the tool's own help and add them here once checked.

### Everything else

- **A Mac** with Docker Desktop. No other host has been used.
- **A microSD card.** The layout takes about 3.5 GiB for the system and needs at least 1 GiB for
  user data; the card writer refuses cards larger than 64 GiB when writing through a card reader.
  TODO (installer): state a tested minimum size and whether card speed matters.
- **A USB cable** that carries data.
- **Root SSH access to the phone over USB**, as set up by AutoRoot.
  TODO (installer): how the installer finds and uses it.

## Back up first

- Rooting wipes the phone. Back up what you need from BB10 before you root.
- **Everything on the microSD card will be erased.** Copy it elsewhere first.
- After installation BB10 will see a small, empty partition on the card. If BB10 offers to
  format the card, decline.
- TODO (installer): whether the installer backs anything up, and what.

## Steps

TODO (installer). The installer does not exist yet. When it does, this section will hold one
command per step with the output to expect, each verified on a phone.

What is already in the repository and what the installer will have to do with it:

| Piece | State today |
|---|---|
| Prepare the microSD card: partition it, write `system` and `vendor` | A card writer exists (`installer/sdcard`). It reads images from a build volume, not from a release |
| Copy Wi-Fi and Bluetooth firmware from the phone | Not written. Today the files are built into the image from a copy you stage yourself |
| Place the boot chooser, its tools and the boot bundle on the phone | An install script exists (`bb10/boot-chooser/install.sh`). It has not been run since on-phone paths and file names changed |
| Install the Boot Chooser app | An install script exists (`bb10/boot-chooser-app/install.sh`). Same remark |
| Place the autostart hook | No installer. Placed by hand so far |
| Create the secret key for the card markers | Created by the boot chooser's install script |
| Protect `/var/rootdata` against replacement of the run folder | Done by hand so far (`chmod +t /var/rootdata` as root). The boot chooser refuses to hand off without it |
| Rehearse before the first real start | The boot chooser supports it (`armed=0` after installation). Nothing guides the user through it yet |

## First boot

What is known from the phone this was developed on, with builds that preceded the current file
and path names:

- After BB10 has booted and you have unlocked the phone, the root boot chain starts the boot
  chooser. This takes about three minutes from power-on, longer if the phone stays locked.
- Starting Android from the app takes a further wait: the boot chooser waits for the stock
  software to service the TrustZone watchdog, which happens every eight minutes, so that Linux
  has a full period to take over. The app shows the steps and the time left.
- The first Android boot took about three minutes: the data partition is formatted and apps are
  optimised. Later boots took about one minute to the launcher.
- The screen must be on at the moment of the handoff. The boot chooser wakes it.

TODO (installer): the first-start procedure, starting with a rehearsal; when to switch `armed`
on; when it is safe to enable automatic start.

### Returning to BB10

Restart Android from its power menu. The phone resets and boots BB10.

Not verified: powering off from Android, and what the phone does afterwards.

If Android hangs: hold the power key for about 15 seconds. The phone resets and boots BB10.

### Keeping the phone on BB10

- In the Boot Chooser app, Settings. TODO (installer): exact wording.
- From a root shell on the phone:
  `sh /var/addons/bb2droid/data/boot-chooser.sh disable`. This turns the boot chooser off until
  `enable` is given.
- During the chooser's countdown, holding Volume Down keeps BB10.

## Google apps (optional)

bb2droid images contain no Google apps. TODO (installer): the installer will offer to download
MindTheGapps from its official source and add it to the card.

Today Google apps can only be added at build time, from a package you supply:
[`android/gapps/README.md`](../android/gapps/README.md). Signing in to a Google account on an
uncertified device may require registering the device with Google.

## Removal

See [removal.md](removal.md). In short: removal deletes what bb2droid placed on the phone and
can return the card to ordinary storage. The phone ends as it began: rooted BB10. Unrooting
means reflashing stock firmware, which bb2droid does not do.

## When something fails

- **The phone hangs or shows nothing.** Hold the power key for about 15 seconds.
- **The phone tries to start Android at every boot and fails.** After two attempts without a
  success marker the boot chooser stops starting Android by itself and only asks. Holding Volume
  Down during the countdown keeps BB10. From a root shell, `boot-chooser.sh disable` turns it
  off.
- **The Boot Chooser app reports a failed step.** It shows the cause and what to do. The boot
  chooser's logs are under `/var/addons/bb2droid/state/` (`boot.log`, `steps.log`,
  `handoff.log`).
- **Android started but something is wrong.** After the phone is back in BB10, the kernel log of
  the last run can be read from preserved memory. TODO (installer): one command that collects it.

### Filing an issue

Use the issue forms of the repository. State the model, the OS version, the bb2droid version,
what you did and what happened, and attach the logs.

Before attaching a log, remove serial numbers, the PIN, IMEI and MAC addresses and Wi-Fi network
names. With the current boot configurations the kernel log records the first key presses and
touches after boot, which can include a passcode: do not publish such a log unread.

Security problems are not reported in public issues; see [SECURITY.md](../SECURITY.md).

Building from source is described in [building.md](building.md), not here.
