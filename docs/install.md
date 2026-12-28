<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Installation

> **Part of this page has run on a phone: one phone, once.**
> The installer described here, `installer/bb2droid`, passes its tests against a fake phone on a
> computer ([`installer/README.md`](../installer/README.md) says what the fake can and cannot
> show). On one BlackBerry Classic these have run, each once, with the `dev` flavour: `status`,
> `install --dry-run`, `install` as an update of a card that already had the bb2droid layout, a
> second `install` that changed nothing, a rehearsal, a real start with the handoff, and an
> Android boot to the setup wizard with the user data on the card.
> Also on that phone, once: `uninstall` ([removal.md](removal.md)), then an `install` that placed
> the tools and stopped at the app because the phone was locked (the lock check now stops it
> before the app step instead).
> On that phone on 2026-12-19, with a `dev` release assembled with `hardened.json`: a first
> installation through the [installer's window](#from-a-window), which runs
> `installer/bb2droid go`, the one command of the [quick start](#quick-start-one-command). The
> card was written from the release and the phone's own firmware files, the Boot Chooser app
> was installed, and Android started and booted to the launcher. Then, twice, `install` with a
> newer release over that installation: only the 61 MiB that had changed were written, and the
> Android user data were kept. While the card was written, the USB link dropped when BB10's
> screen locked; the same command with `--break-lock` went on.
> On 2026-12-20 that phone ran the present loader and boot chooser: rehearsals and three starts
> of Android through the boot chooser, with two releases; and one start from the app with the
> system confirmation dialog (`go_confirm=system`). Twice, with the earlier loader (2026-12-19
> and 2026-12-20), a start backed out before it switched anything and BB10 went on
> ([When something fails](#when-something-fails)).
> On this fork's phone, with `--storage emmc`: the `standard` flavour since 2026-12-11, and on
> 2026-12-24 `go` as corrected after the run of 2026-12-19, as an update and back to an older
> release.
> **Not yet run on a device:** `--with-autostart` on a
> phone without a hook, `--wipe-android-data`, `--wipe-data`, stopping
> before the app on a locked phone, the window as corrected after that run, and the
> path on which the installer starts BB10's installer daemon itself.
> Each step below says which of the two it is. The output blocks come from the fake phone.
> Upstream has not published a release: the files the installer takes have to come from your
> own build ([building.md](building.md)). This fork has
> [releases](https://github.com/giannoccarol/bb2droid/releases), for the internal storage.

This guide is for a developer who is at home in a terminal and has never seen this project. It
takes you from a rooted BlackBerry Classic to a running Android, and back.

## What you will end up with

- A BlackBerry Classic that still boots BlackBerry 10 from its internal storage, unchanged.
- An app on the BB10 home screen, **Boot Chooser**, and a small root service behind it. BB10
  boots as it always did; you start Android from the app. A dialog that offers Android after
  every BB10 boot is an option, off by default.
- Android 12L (LineageOS 19.1) on a microSD card. Restarting Android brings BB10 back.

Android on this phone is not complete. There is no GPS, and nobody should rely on it for emergency calls. Read the
[status table](status.md) before you start, or the one in the [README](../README.md#status) for a release of this fork.

## Risks

Read all of this first.

- **Rooting is the risky part, and it is not done by this project.** bb2droid needs a phone that
  is already rooted with AutoRoot. Rooting reflashes the phone's OS image with a patched one and
  **wipes the phone**. A failed flash can leave a phone that does not boot.
- **A rooted phone is a weaker phone.** After rooting, any BB10 app can become root. This stays
  so after bb2droid is removed.
- **The microSD card is erased** and repartitioned. BB10 cannot use the card for its own files
  while it holds Android. The installer asks you to type a phrase before it erases anything.
- **The handoff can fail.** The AP watchdog keeps running through the handoff, and the code
  relies on it: when the payload stops or the kernel does not start, the watchdog resets the
  phone and BB10 boots again. How the phone recovers from every kind of failed handoff has not
  been characterised.
- **Android on this phone is not secure.** Test-key signed, SELinux permissive, user data
  unencrypted on a removable card unless you [encrypt it yourself](#encrypting-your-data-optional).
  See [security.md](security.md). Do not keep data on it that
  you cannot afford to lose or expose.
- **Charging.** Android does not control the charger. Do not leave the phone charging unattended
  while Android runs.
- **Do not rely on the phone for emergency calls while Android runs.** They have never been tried.

bb2droid does not write to the phone's boot areas, OS partitions or modem calibration data.
What it places on the phone is listed in [removal.md](removal.md).

## What you need

### The phone

- A **BlackBerry Classic** running **BB10 10.3.3.3216**. No other OS version is supported: part of
  the software is tied to this exact firmware build and refuses to run on anything else. The model
  this is developed on is the SQC100-1; an SQC100-4 has been reported to work, and the README's
  "Supported devices" says what is known of the others.
- How to check by hand: on the phone, Settings → About shows the model and the OS version. Not
  verified for this page.
- The installer checks it too, and refuses any other phone before it changes anything: it
  compares two stock programs of the firmware (`/proc/boot/bide-msm8x60`,
  `/proc/boot/trustzone-msm8x60`) with the sizes, and later the SHA-256, of build 10.3.3.3216. It
  does not read the model name, the PIN or any serial number.

### A rooted phone

The phone must be rooted with **AutoRoot** (<https://bb10.root.sx>). Its authors publish the
autoloader that roots the phone in their Telegram channel, <https://t.me/bb10root>; follow their
instructions. bb2droid does not include AutoRoot or anything made with it, and neither the
autoloader nor the channel is this project's.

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

- **A computer** with Python 3.8 or later and OpenSSH (`ssh`). Nothing else: the installer uses
  the Python standard library only and needs no Docker. It was written and tested on macOS;
  Linux should work and is not tested. The same installer also runs in a window, on Linux,
  Windows and macOS: [installer/gui/README.md](../installer/gui/README.md).
- **A release folder**: the files to install and a `release.json` that lists each with its size
  and SHA-256. See [Step 1](#step-1-get-a-release-folder). A release zip holds one, with the
  installer: see [From a release zip](#from-a-release-zip-macos).
- **A microSD card.** The layout takes 256 MiB for BB10, the size of the `system` and `vendor`
  images (3 GiB and 256 MiB in the current build) and at least 1 GiB for user data; the
  installer refuses a card that is too small. Writing through the phone is slow, about 1 MiB
  per second on the one phone and card it was measured with; whether a faster card changes that
  has not been measured.
  The card stays in the phone the whole time: it is written through the phone, never in a card
  reader.
- **A USB cable** that carries data.
- **A network connection on the computer, the first time**, for the `standard` flavour: the
  installer fetches the GPU driver, which no release contains
  ([The GPU driver](#the-gpu-driver) says from where, and how to install without one).
- **Your SSH key for the phone's root account**, the one you put on the phone when you rooted
  it. The installer never reads the key file; it passes its path to `ssh`. It never asks for the
  device passcode.

## Back up first

- Rooting wipes the phone. Back up what you need from BB10 before you root.
- **Everything on the microSD card will be erased.** Copy it elsewhere first. The installer
  backs nothing up.
- After installation BB10 will see a small, empty partition on the card. If BB10 offers to
  format the card, decline.

## Quick start: one command

*Run on a device once, started from the [window](#from-a-window), as a first installation
(2026-12-19). As corrected after that run it ran on this fork's phone on 2026-12-24, with
`--storage emmc`, as an update. That phone was locked and has `locked_ok=1`, so the wait for an
unlocked phone was left out there. On the card it has run against the fake phone only. Each thing it
does is one of the [steps](#steps) below, and those say for themselves whether they have run on
a device. Fork: `go` is upstream's (meowingwhitey, upstream commits 18bbe14, d79a666, b0094bb,
880664d and da87feb); here it also takes the fork's options, `--storage emmc` among them.*

`installer/bb2droid go` takes a prepared phone from "plugged in, BB10 running, unlocked" to
Android booting: it installs or updates, rehearses a start, arms the boot chooser and starts
Android. On a Mac, the launcher of a release zip runs the same thing after a double-click
([below](#from-a-release-zip-macos)).

### What you do by hand

First, once, before the command can do anything:

1. Root the phone with AutoRoot and put your SSH key on it ([A rooted phone](#a-rooted-phone)).
2. Put the microSD card into the phone. Copy everything you need off it first
   ([Back up first](#back-up-first)). Not needed with `--storage emmc`, which puts Android on
   the phone's internal storage ([emmc-install.md](emmc-install.md)).
3. Charge the battery to 30 % or more.

Then, at every run:

4. Start the phone, **unlock it**, and connect it with a USB cable that carries data. After a
   start of BB10 the phone answers only once it has been unlocked; without an autostart hook, open
   BlackBerry World once as well. If you start the command first, it says this and waits.
5. On macOS, allow the accessory to connect, and allow your terminal program to find devices on
   the local network, when macOS asks.
6. Keep the phone unlocked, with its screen on, until the command has finished: BB10's app
   installer does nothing while the phone is locked, and the screen must be on at the handoff.
7. **Restart the phone when the command asks for it** (after it wrote the card), decline if BB10
   offers to format the card, and unlock the phone again. The command cannot restart BB10 for
   you and cannot unlock the phone; it waits and goes on by itself. With `--storage emmc` the
   card is not written and there is no restart.

### The command

```sh
installer/bb2droid go --dry-run     # everything up to the summary screen; changes nothing
installer/bb2droid go
installer/bb2droid go --storage emmc [--userdata-gib N]    # fork: on the internal storage
```

Without `--release` it takes the release in the current folder, in its folder `release`, in the
folder `release` beside the installer (an unzipped release zip), or the newest release folder in
the current folder, and says which. Nothing is downloaded. The flavour is the release's only one,
or `standard`; `--flavour` names another. The key is asked for once and remembered
([Step 2](#step-2-tell-the-installer-where-your-key-is)), or given with `--ssh-key`. The options
of `install` work here too, the fork's included: `--storage sd|emmc` (`sd`, the card, by
default, as for `install`; [emmc-install.md](emmc-install.md)), `--userdata-gib`,
`--without-app`, and `--gpu-driver FOLDER` or `--without-gpu-driver`
([The GPU driver](#the-gpu-driver)). The phone is reached as the installer reaches it, also through the Development Mode way in (`login_user` and
`root_helper` in the file `config`).

What it does, in this order:

| Stage | What happens |
|---|---|
| release | Every file of the release is compared with `release.json` |
| phone | Waits until the phone answers and is unlocked, and says what to do meanwhile |
| plan | A dry run of `install`, read-only. Whether this is a first installation or an update is read from the phone and the card. A phone whose installation is on the internal storage is refused without `--storage emmc`: `go` does not move an installation between the card and the internal storage |
| summary | **One screen**: the release, the card and its size (or, with `--storage emmc`, the image files on the internal storage), what is ERASED, REPLACED and KEPT, the GPU driver when it is to be fetched, what happens after the installation, and what the release opens on the USB port: for a release with a root shell there or a debug ramdisk, that the phone is then open to anyone with a cable; for a `dev` release without both (the hardened one), that it has neither, and its SELinux mode. `--dry-run` ends here |
| confirm | On that screen, the only confirmation. See below |
| install | `install` ([Step 5](#step-5-install)) |
| restart | When the card was written: you restart and unlock the phone ([Step 6](#step-6-restart-bb10)); the command waits until BB10 has mounted the card's BB10 partition again. Never with `--storage emmc` |
| rehearsal | While the chooser is in rehearsal mode (`armed=0`): a rehearsal ([Step 7](#step-7-rehearse-then-arm)), up to about 8 minutes |
| arm | Only after a rehearsal that passed: `armed=1` |
| start | The chooser's `go`: the handoff, up to about 8 minutes later. BB10 stops |
| android | A release with a root shell on the USB port (the `dev` flavour as it is built by default): waits for the USB serial port of that shell (up to about 7 minutes after the handoff was seen on a phone) and says how long it took. A release without that shell (the `standard` flavour, and a hardened `dev` release) shows nothing on USB: the command only watches for ten minutes that BB10 does not come back, and you look at the screen |

**What you type.** Every phrase that `install` asks for is still typed by you, once, on the
summary screen, under the same lines the installer shows for it:

- `update card <size> MiB` for an update: `system` and `vendor` are replaced, the BB10 partition
  of the card and the Android user data are kept. For an update of the `standard` flavour this
  is the only thing you type.
- `erase card <size> MiB` when the whole card is erased, or `erase android data <size> MiB` with
  `--wipe-android-data`. Erasing always has its own phrase.
- `open to anyone with a cable`, in addition, for a release that starts Android with a root shell
  on the USB port or with the debug ramdisk. `release.json` says whether it does (`boot`,
  written by `tools/release/assemble.py` from the finished boot bundle); for a release from
  before it said so, this is the `dev` flavour. A `dev` release without both (the hardened
  one) is not asked for it: the summary says what it is instead.
- `yes` when no phrase is due (nothing is erased or replaced). With `--storage emmc` the
  installation asks for no phrase, so `yes` is all you type; the summary screen says above it
  what is written into BB10's data partition and whether Android's user data there is kept, new,
  made bigger or (with `--wipe-android-data`) ERASED.

The card step then finds its phrase already typed and does not ask a second time. That holds only
for a question that asks for exactly the phrase you typed: if the card turns out to need another
one, the card step asks, as it does in `install`. On a phone that has none of the installer's
tools yet, the card cannot be read before the installation has begun; the summary says so, and
the card step stops and asks for its phrase when it gets there. There is no option that answers
for you.

**Without the app** (`--without-app`, fork): the installation turns on the boot chooser's own
dialog at every start of BB10 (`boot_dialog=1`), the way to start Android without the app and
without a root shell. `go` itself starts the chooser over SSH and needs neither; after the restart
it asks for, choose BB10 in that dialog (or let its countdown end) and it goes on.

**When it stops**, it says at which stage, whether the phone is still in BB10 (it is, at every
stage before the handoff) or how to get back to it, and the command to run again. Nothing about a
run is kept on the computer except its log: run again, the command reads the phone and goes on
from what it finds. A finished installation is skipped, a card that BB10 has read again needs no
restart, an armed chooser needs no rehearsal. If the command waits for a restart that has
happened (BB10 did not mount the card's partition), `--skip-check restart` goes on without it.

The log of a run is `~/.config/bb2droid/logs/go-<date>-<time>.log`, of the same fixed form as
every log of the installer ([Logs](#logs)): no address, serial number or name can be written to
it.

The desktop installer ([`installer/gui/README.md`](../installer/gui/README.md)) runs `install`,
not `go`: after it, the restart, the rehearsal, arming and the start are done as in
[Step 6](#step-6-restart-bb10) and [Step 7](#step-7-rehearse-then-arm), or with `go`, which then
finds the installation in place and goes on from there.

## From a window

*From upstream; not the fork's desktop installer above. Run on a device once, upstream's phone: a
first installation through the window, which ended with Android at the launcher (2026-12-19).
The window as corrected after that run has not been used with a phone; it has run against the
fake phone only. The window was opened on one Mac (Python 3.10
from python.org with Tk 8.6, and Python 3.13 with Tk 9.0) and, in the installer's tests, used
there for a look at a fake phone, an update and a stop at the question.*

```sh
installer/bb2droid gui
```

or, in a checkout of the repository on a Mac, a double-click on `installer/bb2droid-window.command`
in Finder (it looks for a Python that can open the window, as the launcher of a release zip
does, and says what to install when there is none). Either opens a window with the options of `go` and `install` as things to choose, a button **Check
(changes nothing)** and a button **Install**. It is a second way to give the same commands, not
a second installer: Install runs `installer/bb2droid go` (or `install`) with what you chose, and
the window shows what that command says. [What you do by hand](#what-you-do-by-hand) is the
same. The fork's options of `go` (`--storage`, `--userdata-gib`, `--without-app`, `--gpu-driver`,
`--without-gpu-driver`) are not in the window: it runs the command with their defaults.

| In the window | What it stands for |
|---|---|
| Release: a folder or a zip | `--release`. A folder that is no release itself and holds several, as folders or zips directly in it (say `with-gapps/` and `without-gapps/`), is taken as a choice between them: see Google apps below. With one release in it, it stands for that release |
| Install to: the microSD card in the phone | Nothing to choose. "The phone's internal storage" is shown greyed out, with upstream's reason (in upstream Android runs from the card only). This fork installs on the internal storage with `installer/bb2droid go --storage emmc` or the desktop installer ([emmc-install-guide.md](emmc-install-guide.md)), not with this window |
| Flavour | `--flavour`; a flavour the release does not have is greyed out |
| Google apps | With one release: nothing to choose. The box shows what the release says about itself (`not_for_publication=` in its `release-info.txt`); see [Google apps](#google-apps-optional). With a folder of several releases: one line for each, with its name in the folder, "with Google apps", "without Google apps" or "does not say whether it holds Google apps", its release id and its flavours. The line you choose is the `--release` of the command; a release without the chosen flavour is greyed out, the only one that has it is chosen for you, and with more than one nothing starts until you chose. Up to eight are offered. The window adds nothing to a release and fetches nothing |
| The card: update, also erase the Android user data, or erase the whole card | nothing, `--wipe-android-data` or `--wipe-data` |
| Rehearse a start, arm the boot chooser and start Android | ticked: `go`; not ticked: `install` |
| Place the autostart hook when the phone has none | `--with-autostart` |
| SSH key | `--ssh-key`; with "Remember this path", also written as `ssh_key=` into `~/.config/bb2droid/config`. The file is never opened |
| More options ... (a small window of its own) | `--skip-check battery`, `--skip-check space`, `--skip-check restart`, `--break-lock`, `--show-phone-output` |
| Check (changes nothing) | the same command with `--dry-run` |

**Signing keys ...** is there only when the window runs from a checkout of the repository (it
looks for `android/build/make-keys.py`; a release zip has none) and has nothing to do with
installing: it makes the keys a `standard` build is signed with
([`android/README.md`](../android/README.md), "Signing keys"). *Tried with a stand-in for the
script in the window's tests; no real disk image has been made with it.* A small window asks
for the passphrase of the key image twice (both fields masked), shows the image
(`~/.bb2droid-private/bb2droid-keys.dmg`) and has a box "Leave the key volume attached
afterwards". **Make** runs the script with the passphrase on its standard input and shows what
it says, at the end the platform certificate's SHA-256. With no image there, the image and
the six key pairs are made; with an image there, it is opened and only missing pairs are made;
no key is ever replaced. Unless the box is ticked, the volume is detached again at the end (a
volume that was attached before stays attached). The passphrase is not a word of the command,
is not written to the log of the installer window or to any file, and the fields are emptied
when the script starts. macOS only.

**What you type** is what you type in a terminal. When the installer asks for a phrase
(`update card <size> MiB`, `erase card <size> MiB`, `erase android data <size> MiB`,
`open to anyone with a cable`), a second window opens with the lines the installer showed,
among them what is ERASED, REPLACED and KEPT, and a line to type into. The installer judges
what you typed, not the window: anything but the phrase stops the run with nothing written, and
so does **Stop here**. No choice in the window answers for you. Only where the installer asks
for `yes`, which it does when nothing is erased or replaced, the second window has the buttons
**Yes** and **No** instead of a line to type into.

While the installer runs, the window shows the stage, the last step that ended, how far the
card is, and every line the installer says. When a run stops, the line that says why (`REFUSED:`
or `FAILED:`) is shown under the progress bar, with the path of the log. **Stop** interrupts the
installer as Ctrl-C does in a terminal: what it did so far is kept, and the next run goes on
from there.

The window needs Python's `tkinter` module with Tk 8.6 or later, and says so when it is missing.
On a Mac, Python from python.org has it, and Homebrew's has it with `python-tk`. The `python3`
of the command line developer tools comes with Tk 8.5, whose windows hung on the Mac this was
tried on (macOS 27), so the window refuses to open with it.

The launcher of a release zip, `Install bb2droid.command`, opens this window when it was
double-clicked and finds such a Python: it tries `python3`, then Python from python.org
(`/Library/Frameworks/Python.framework`), then Homebrew's. When it finds none, or the window
cannot be opened, it says so in one line and goes on in Terminal as described
[below](#from-a-release-zip-macos). `BB2DROID_LAUNCHER=terminal` keeps it in Terminal. Started
with arguments, or not from a terminal, it never opens the window. *The launcher's choice has
run in its host test with stand-ins for the Pythons; a real double-click in Finder has not been
tried.*

## From a release zip (macOS)

*Fork: the zip and the guided installation are upstream's (meowingwhitey, upstream commit
cd6b5d5), and the launcher runs upstream's `go` (upstream commit b0094bb). Double-clicked, the
launcher installs on the microSD card; for the internal storage run `installer/bb2droid go
--storage emmc` in the unzipped folder, or use the desktop installer
([emmc-install-guide.md](emmc-install-guide.md)). `guided` installs on the card only. The zip of
a release signed with the public AOSP test keys is named
`bb2droid-<release>-standard-test-keys.zip` and unpacks to a folder of that name
([security.md](security.md), item 1 of the minimum bar).*

*Not yet run from a published release: there is none yet. The zip, its checks and the launcher
have run only against the fake phone on a computer.*

A release is to be published as one zip, `bb2droid-<release>-standard.zip`, with a `.sha256`
file next to it. The zip holds the release folder, the installer and a launcher for macOS
([`tools/release/README.md`](../tools/release/README.md), "Release zip", says what is in it). On
a Mac, after [what you do by hand](#what-you-do-by-hand):

1. **Check the download.** In Terminal, in the folder that holds both files:
   `shasum -a 256 -c bb2droid-<release>-standard.zip.sha256`. It must print `OK`.
2. **Unzip it**: double-click the zip. Finder makes a folder `bb2droid-<release>-standard`.
3. **Double-click `Install bb2droid.command`** in that folder. Terminal opens. Where a Python with
   Tk 8.6 or later is found, the installer's window opens with the release of that folder
   ([From a window](#from-a-window)): choose there and press Install. Otherwise Terminal runs
   `installer/bb2droid go` with the release of that folder
   ([Quick start](#quick-start-one-command)), and the points below are about that. If macOS does not open it because it cannot check it
   (the launcher is not signed): System Settings → Privacy & Security → **Open Anyway**; or type
   `sh` and a blank in Terminal, drag the file into the window and press Return. *Not verified for
   this page:* what macOS shows for the launcher of a downloaded zip.
4. **Python.** The launcher needs `python3` (3.8 or later) and says so when it is missing. On a
   Mac without the command line developer tools, macOS then offers to install them; they include
   `python3`. Install them and double-click the launcher again.
5. **Your key**, asked once: the path of the SSH key for the phone's root account (type it, or
   drag the key file into the window). It is remembered as `ssh_key=` in
   `~/.config/bb2droid/config`; the key file is never opened.
6. **The summary screen, and what it asks you to type.** Nothing is changed before that.
7. **Everything else runs by itself**, except the restart of the phone it asks for when the card
   was written. It ends with "Android is up" or "Android was started", or says where it stopped.

The same from Terminal, in the unzipped folder: `installer/bb2droid go`. The earlier guided
installation, which stops after the installation and leaves the restart, the rehearsal, arming
and the start to you, is still there: `installer/bb2droid guided --release release`; and without
questions and explanations `installer/bb2droid install --release release`.
`shasum -a 256 -c SHA256SUMS` in that folder checks every file of it.

`go`, `install` and `guided` also take the zip itself: `--release bb2droid-<release>-standard.zip`.
The zip is checked before anything is unpacked and before the phone is contacted: one folder,
plain names, no links, every file listed in `SHA256SUMS` with its SHA-256, and every file of
`release.json` with its size and SHA-256. Its release folder is then unpacked into
`~/.config/bb2droid/cache/releases/`. That needs as much free space as the release folder holds
(about 3.5 GB for a release with raw images); unpacking a new release removes the one unpacked
before. Images packed with xz are unpacked into `~/.config/bb2droid/cache/` as well, as from any
release folder. Delete those folders after the installation if you need the space.

## Steps

The same by hand, one command at a time; `go` above runs these. All commands are run from the
repository root on the computer. Under each heading is whether
the step has run on a device; "run on a device" always means one phone, once. The output blocks
are from the installer's host tests, where a folder stands in for the phone.

### Step 1: Get a release folder

*This step does not touch the phone. A `dev` folder made this way is what was installed on a
device; this fork's releases for the internal storage are `standard` folders and run on its phone.*

Upstream has no published release; this fork's are zips on its
[releases page](https://github.com/giannoccarol/bb2droid/releases). A release folder is a plain folder with `release.json` and the
files it names; the format is described at the top of
[`installer/lib/release.py`](../installer/lib/release.py), and
[`tools/release/assemble.py`](../tools/release/README.md) makes one from build outputs. The
files are the outputs of the builds in [building.md](building.md): the five BB10 tools,
`boot-chooser.sh`, `start.sh`, `settings.example`, the boot bundle, the Boot Chooser app
package, `system.img` and `vendor.img` (optionally xz-compressed), and optionally the autostart
hook.

A release zip made by [`tools/release/package.py`](../tools/release/README.md#release-zip) holds such
a folder as `release/`, and `--release` takes the zip itself as well
([above](#from-a-release-zip-macos)).

The installer checks every file against `release.json` and refuses the whole folder when one
differs. That check protects against a damaged or mixed-up folder. It does not tell you who made
the files: nothing is signed.

### Step 2: Tell the installer where your key is

*Run on a device: the installer reached the phone with a key given this way.*

```sh
mkdir -p ~/.config/bb2droid && chmod 700 ~/.config/bb2droid
echo 'ssh_key=/path/to/your/private/key' > ~/.config/bb2droid/config
chmod 600 ~/.config/bb2droid/config
```

Or give `--ssh-key /path/to/your/private/key` with every command. Do not put the key inside the
repository.

The installer connects to `root@169.254.0.1`, the phone's address on its USB network, and to
nothing else. It keeps its own list of known host keys in `~/.config/bb2droid/known_hosts`: the
phone's host key is recorded at the first connection and has to be the same from then on. If you
reflash or re-root the phone, delete that file. The phone's SSH server is from 2015; the
installer asks `ssh` for the old algorithms it completes (an `ssh-rsa` key, and a key exchange,
cipher and MAC of that time), so your `ssh` must still have them.

### Step 3: Connect the phone and look at it

*Run on a device.*

Put the microSD card into the phone. Start the phone, unlock it and connect it by USB. After a
restart of the phone, root SSH answers only once the root boot chain has started: without an
autostart hook that means after BlackBerry World has been opened once.

```sh
installer/bb2droid status
```

This only reads. Output from the fake phone, before an installation:

```text
root shell:        yes
AutoRoot:          found
firmware files:    sizes of BB10 10.3.3.3216
card:              present
battery:           80 %
free space:        500000 KiB
installation:      none
autostart hook:    none
/var/rootdata:     sticky bit unset
Wi-Fi/BT files:    not copied
phone lock:        unlocked
on the phone:      nothing of bb2droid
other add-ons:     0
```

`phone lock` is whether the phone's own lock screen is up. The stock app installer installs
nothing while the phone is locked, so `install` needs it unlocked when it gets to the app.

### Step 4: Dry run

*Run on a device, on a phone that already had an installation.*

```sh
installer/bb2droid install --release /path/to/release --dry-run
```

Checks the release folder, looks at the phone and reports for each step whether it would be
done. It changes nothing on the phone or the card. On a phone without the tools it cannot yet
measure the card, so it cannot say whether the card is large enough.

### Step 5: Install

*Run on a device as an update: the card already had the bb2droid layout, so system and vendor
were replaced (1143 MiB written and read back in about 19 minutes) and the phrase was the
`update card` one. A second run then changed nothing. A first installation, which erases the
whole card, ran on a device through the installer's window (2026-12-19). After it, `install`
with a newer release ran twice: each wrote only the 61 MiB that had changed and kept the Android
user data. Not yet run on a device: placing the autostart hook.*

```sh
installer/bb2droid install --release /path/to/release
```

What it does, in this order. Each step first checks whether the phone already is as the step
would leave it and then skips it, so the command can be run again at any time: on an installed
phone it changes nothing, and after an interruption it continues.

| Step | What happens |
|---|---|
| release | Every file of the release is compared with `release.json`. A mismatch ends the run before the phone is contacted |
| probe | Read-only. Refuses: no root shell; no AutoRoot; another phone or firmware; no card; battery under 30 %; less than 32 MiB free; an installation made by hand before the project was renamed (`/var/addons/q20boot`); a `/var/addons/bb2droid` that was not placed by this installer; a start of Android in progress |
| tools | Places the BB10 tools, the boot chooser and the boot bundle under `/var/addons/bb2droid`, with the chooser turned off, and creates the secret key for the card markers on the phone |
| firmware | Compares the SHA-256 of the two stock programs with build 10.3.3.3216 |
| sticky | Sets the sticky bit on `/var/rootdata` if it is not set |
| card | Partitions the card and writes `system` and `vendor`, after you typed the phrase it shows. A card that already has the layout is updated instead: see [Updating](#options-and-special-cases) |
| wifi-bt | Copies BB10's own Wi-Fi firmware, Wi-Fi calibration file, Bluetooth patch file and GPU microcode into the card's firmware area, on the phone: see [Wi-Fi and Bluetooth files](#wi-fi-and-bluetooth-files). The secret key for the card markers is copied there too, for Android: see [The marker key](#the-marker-key) |
| app | Installs the Boot Chooser app through the stock installer. If the phone is locked at that moment, the run stops here and says so; unlock the phone and run the command again |
| hook | Records whether an autostart hook is on the phone; places one only with `--with-autostart` |
| finish | Turns the chooser on, in rehearsal mode, starts the service the app talks to, and asks the chooser whether that service runs and whether it accepts its run folder |

Everything placed is recorded in a manifest on the phone, `/var/addons/bb2droid/manifest`.
Removal follows that manifest.

Before the first write to the card the installer stops and shows what will be erased. From the
fake phone, with a 1536 MiB card:

```text
The microSD card in the phone: 1536 MiB, no partition table.
ERASED: THE WHOLE CARD. Every partition and every file on it is lost, including photos and other files BB10 stored there and the user data of an earlier Android installation.
Copy anything you need off the card before you continue.
To continue, type exactly:  erase card 1536 MiB
>
```

Anything other than the phrase ends the run with the card untouched. No option skips the
question.

The card is written through the phone, and that is slow: expect about 1 MiB per second,
writing and reading back together (measured once: 1143 MiB in about 19 minutes, an update
that replaced both images). A first installation writes a few MiB more than that; it has not
been timed. Each range is read back on the phone and compared by SHA-256, and the partition
table is written last. Keep the phone connected, awake and unlocked: the app step needs the
phone unlocked (see `phone lock` above), and comes after the card.

The run ends with a summary and the path of its log. Exit status: 0 done, 3 refused, 4 a step
failed.

### Step 6: Restart BB10

*Not yet run on a device after a first installation: the run on a device was an update, which
does not write the partition table.*

BB10 has to read the new partition table. Restart the phone. If BB10 offers to format the card,
decline. After the restart, unlock the phone (and open BlackBerry World once if you have no
autostart hook). After an update the installer asks for a restart as well, because it writes
the card with the card's BB10 partition unmounted; the same holds when it only wrote the
card's firmware area.

### Step 7: Rehearse, then arm

*Run on a device: a rehearsal, and a real start (which needs the chooser armed) that ended in
Android's setup wizard; a real start from the app's Start Android button, on an armed phone (upstream's, 2026-12-17);
the chooser's start when BB10 starts, without a dialog (the default) and with its choice
dialog. Not yet run on a device: a rehearsal started from the app's button.*

A new installation is in rehearsal mode (`armed=0`). Open **Boot Chooser** on the BB10 home
screen and start Android: the boot chooser goes through every step except the handoff itself
and undoes its changes. If the app reports that the rehearsal passed, arm the chooser from a
root shell on the phone:

```sh
sh /var/addons/bb2droid/data/boot-chooser.sh set armed 1
```

The next start from the app is real.

**After a restart, BB10 simply boots.** There is no dialog and no countdown, and nothing starts
Android by itself: you start it from the app (or, with a computer, `installer/bb2droid go`, or
`sh /var/addons/bb2droid/data/boot-chooser.sh go` in a root shell). *Seen on upstream's phone
(2026-12-17, card installation): BB10 booted without the dialog, and Start Android in the app
then started Android. Not yet run on this fork's phone.*
Fork: an installation made with `--without-app` turns the dialog on instead (above).

If you want to be offered Android after every BB10 boot, turn on "Chooser at boot" in the app's
settings, or from a root shell:

```sh
sh /var/addons/bb2droid/data/boot-chooser.sh set boot_dialog 1    # 0 turns it off again
```

BB10 then shows a dialog after each boot, "Stay on BB10" or "Start Android"; holding Volume Down
while it comes up keeps BB10. With the dialog on, leave automatic start (the countdown that ends
in Android) off, which is its default.

**A phone installed with an earlier version** has `boot_dialog=1` in its settings file, because
the dialog was the default then, and an update leaves that file as it is. It keeps showing the
dialog until you run `set boot_dialog 0` as above or turn "Chooser at boot" off in the app.

The installer starts the service the app talks to at the end of the installation and says so in
its last lines. If it says the service did not start, restart the phone: the service starts at
every start of BB10.

What to expect of a start: it is not instant. For about the first 25 seconds after the boot
chooser has started at a BB10 boot (the setting `settle_s`), its boot flow still runs, and a
start asked in that time is refused as already running; ask again a little later. After a start
begins, the chooser waits for the stock software to service the TrustZone watchdog the next
time, and until then the screen does not change. That wait was up to about 8 minutes (one
watchdog period of 480 seconds); a start from the app waited about 5 minutes once. It is not a
hang.

## Options and special cases

**Not yet run on a device**, except where an item says otherwise.

- **Updating.** *Run on a device.* Run `install` with a newer release folder. On a card that
  already has the bb2droid layout only `system` and `vendor` are replaced; the partition table,
  the BB10 partition and the Android user data are kept, and the phrase to type is
  `update card <size> MiB`. The chooser goes back to rehearsal mode. When the card holds user
  data, the installer prints a note with the question: user data from a build with a different
  set of system apps may keep Android from starting. That was seen on a device: over user data
  left by a build that had Google apps, Android's system server restarted in a loop.
- **Updating from Android itself** (fork, internal storage, from 0.3.7 on). *Run on a device.* Settings, System, Advanced,
  System update. No computer is needed; [update-from-android.md](update-from-android.md) says what it needs and what it
  cannot do.
- **Erasing only the Android user data: `--wipe-android-data`.** For the case above, and for
  images signed with another certificate than the ones on the card (the installer refuses to
  update over those, because Android cannot use the existing user data then). On a card that
  already has the layout it replaces `system` and `vendor` as an update does and overwrites the
  first MiB of the user-data partition with zeros. Android formats a user-data partition that
  starts with zeros at its next start (seen on a device with a partition zeroed by hand: the
  formatting took 8 seconds and the boot completed). **Lost:** the apps installed in Android,
  their data, accounts and settings. **Kept:** the partition table and the card's BB10
  partition with the files BB10 stored there. The phrase to type is
  `erase android data <size of the user-data partition> MiB`.
- **Erasing the whole card again: `--wipe-data`.** On a card that already has the layout it
  writes the whole card anew, as a first installation does. **Lost:** everything on the card,
  the BB10 partition and its files included. The phrase is `erase card <size> MiB`. The two
  options exclude each other.
- **The autostart hook** is not placed by default. Without it, the boot chooser starts only
  after BlackBerry World has been opened once after each restart of the phone. With
  `--with-autostart` the installer places the hook, but only on a phone that has none: a hook
  file that is already there is recorded as not ours and never replaced or removed. The hook has
  a failsafe against a boot loop: after three starts of BB10 in a row that did not keep running
  for ten minutes it stops starting the boot chooser, and holding Volume Down while BB10 comes up
  skips it once ([`bb10/autostart-hook/README.md`](../bb10/autostart-hook/README.md)). *The
  failsafe has run only in host tests, not yet on a device;* that is why the hook is still not
  placed by default.
- **The dev flavour** (`--flavour dev`). *Run on a device; the `standard` flavour has not.* It
  installs the development boot bundle and images: as built by default, Android
  then starts with a root shell on the USB port, a debug ramdisk and input logging. The phone is
  open to anyone with a cable, and the installer asks you to type exactly that. A hardened
  `dev` release ([`tools/release/README.md`](../tools/release/README.md)) has no root shell on
  the USB port and no debug ramdisk; its `release.json` says so, the installer then asks for
  no such phrase, and `go` does not wait for a serial port.
- **After an interruption** (cable pulled, phone restarted) run the same command again. *Seen
  on a device: while the card was written, the USB link dropped when BB10's screen locked, and
  the same command with `--break-lock` went on.* If the
  installer says its lock is still held and no other run is active, add `--break-lock`. To give
  up instead, `installer/bb2droid uninstall` removes what was placed.
- **BB10 stops answering.** *Seen once, on 2026-12-24, at "Reading the system image ...", before any
  part of an image was written; the cause is not known.* The installer then waits without a word. That line
  normally stays for about a minute: after five, end the installer with Ctrl+C and hold the phone's
  power key for about 15 seconds, until it restarts. Switch Development Mode on by hand, unlock the
  phone, and run the same command with `--break-lock`. *On that phone the same step then took 46
  seconds and the run went through.* On a test phone with `devmode_on=1` the boot chooser of a
  release after 0.3.7 switches Development Mode on by itself then; the one of 0.3.7 does not,
  because the installer suspends it while it works.
- **Battery or free space cannot be read.** `--skip-check battery` or `--skip-check space`
  continues without that check.
- **A locked phone.** *Not yet run on a device; what it guards against was seen on one:* the
  stock app installer gave no answer for three minutes to an install while the phone was
  locked, twice, and installed the same file within seconds once it was unlocked. Right before
  the app step the installer reads whether the phone is locked. If it is, the run stops with a
  message, keeps everything done so far, and the next `install` continues with the app. If the
  phone locks itself during the app step, the run fails with the same advice. Removing the app
  (`uninstall`) works on a locked phone.
- `--show-phone-output` prints what the phone-side scripts answer. That output is never written
  to the log.

## Wi-Fi and Bluetooth files

*The installer's copy to the card ran on a device in a first installation (2026-12-19).* The
paths and hashes of the files were read on a phone running BB10 10.3.3.3216.

Android needs three files that come with BB10: the Wi-Fi firmware of the BCM4334 chip, the Wi-Fi
calibration (NVRAM) file of the phone's hardware variant, and the Bluetooth patch file. They are
BlackBerry's and Broadcom's and may not be passed on, so no bb2droid image or release holds them.
A fourth file is copied the same way: the GPU microcode described [below](#the-gpu-microcode).
The installer's `wifi-bt` step takes them from your own phone:

- A script on the phone reads them where BB10 keeps them (`/lib/firmware/bcm/`,
  `/lib/firmware/bluetooth/`, `/usr/lib/graphics/msm8960/`), copies them into the installer's
  private folder on the phone and compares each copy with the size and SHA-256 of the file of
  BB10 10.3.3.3216
  ([`installer/lib/profile.py`](../installer/lib/profile.py)). The calibration file is the one
  BB10 itself uses: the one its links in `/var/wlan/` point to. Nothing that identifies the phone
  is read to choose it.
- The files that match are written into the card's **firmware area**: MiB 1 to 3 of the card,
  between the partition table and the BB10 partition, outside every partition, where BB10's apps
  cannot reach them. The area is read back and compared. Only states and hashes come back to the
  computer; the files never pass through it.
- Android reads the area at every boot, checks each file against its own list of SHA-256 values,
  and uses only files that match.

A file that is missing on the phone or is not the known one is left out, and the installer says
so. Android then runs without Wi-Fi when a Wi-Fi file is left out, and Bluetooth runs on the
chip's own firmware without the patch (how well that works is not known). If the installer says
your phone's calibration file is not one it knows (it knows those of the five Classic variants):
please report it ([Filing an issue](#filing-an-issue)). For the GPU microcode, see below.

An update leaves the area alone when the files are unchanged. `uninstall` overwrites the area
with zeros ([removal.md](removal.md)).

### The GPU driver

*Fork. Not yet run on a phone: checked against the fake phone only.*

Android draws with the phone's GPU through ten library files of Qualcomm's Adreno 225 driver.
They are proprietary, and the place they come from states no licence that allows passing them
on, so **no release of this project contains them**. For the `standard` flavour the installer
fetches them on your computer instead, before it changes anything on the phone:

- **From where:** <https://github.com/AdrianDC/proprietary_vendor_sony>, folder
  `blue-common/proprietary`, at the commits `d982f4e25dee89e48dd6f3f1705a970b2c084107` (eight
  files) and `9f5a81ba2ec1a3f95e5869678ee7ea0fedbc794a` (`eglsubAndroid.so`, `libstlport.so`),
  through `raw.githubusercontent.com`. This is the source the build uses
  (`devices/classic/android/graphics/fetch-blobs.sh`).
- **Which files:** `libEGL_adreno.so`, `libGLESv2_adreno.so`, `libGLESv1_CM_adreno.so`,
  `eglsubAndroid.so`, `libq3dtools_adreno.so`, `libGLESv2S3D_adreno.so`, `libgsl.so`,
  `libadreno_utils.so`, `libsc-a2xx.so`, `libstlport.so`; 3.9 MB in all.
- **Checked:** each file is taken only when its size and SHA-256 are the values in
  `installer/lib/profile.py`, which are the build's. A file that differs is not kept.
- **Kept on the computer:** in `cache/gpu-driver/` of the configuration folder
  (`~/.config/bb2droid`), so a later run needs no network.
- **On the phone:** the installer compresses each file and uploads it; BB10 writes them into the
  firmware area, after its own Wi-Fi and Bluetooth files (on the internal storage: into the file
  `firmware.img`). At every boot Android unpacks them into memory, checks each against the list
  in its vendor image, and uses the GPU only when all ten are there. Nothing of them is written
  to Android's partitions.
- **Removed:** [`uninstall`](#removal) clears the firmware area, and the driver with it. To
  remove the copy on the computer, delete `cache/gpu-driver/`.

If a file cannot be fetched (no network, or the source has changed), the installer stops before
the phone is changed and says so. Then either run it again when the computer is online; or fetch
the files elsewhere and give their folder with `--gpu-driver FOLDER` (the files by name, or laid
out as in the source; they are checked the same way); or install with `--without-gpu-driver`.
Without the driver Android starts and renders in software, which is slow; a later run without
that option adds the driver and changes nothing else. A dry run fetches nothing.

For the `dev` flavour, whose images usually carry the driver themselves, nothing is fetched
unless `--gpu-driver FOLDER` is given.

### The marker key

The firmware area has one more slot, which is not a BB10 file: the secret key for the card
markers, which the `tools` step creates on the phone. Android needs it to tell the boot chooser
that a start succeeded; without it the chooser counts every start as unconfirmed and stops
starting Android by itself after two of them. The same script copies the key on the phone from
the boot chooser's folder into the area. The key does not pass through the computer, and it is
in no message and no log. At every start Android reads the slot and puts the key into its own
data when it is not there yet, so nothing has to be done by hand, also after Android's data was
reset or wiped. *Seen on upstream's phone: after an update of an existing installation Android took
the key from the slot at its first start and wrote the success marker.*

*Fork: only the 12L tree reads the slot. The fork's Android 11 images do not: on the card they
write no success marker (the failure count is reset only with Reset in the app or
`boot-chooser.sh ok`), and on the internal storage they write the markers of `marker.img`
([`bb10/boot-chooser/README.md`](../bb10/boot-chooser/README.md), "Markers on the internal
storage").*

If the phone was installed before the installer did this, run `bb2droid install` again with the
same release or a newer one: the step `wifi-bt` writes the area again with the key, and the
partitions of the card, the Android user data among them, are not touched. The Android image on
the card must be one that reads the slot (a release from after this change).

To see the result in Android: `getprop vendor.q20.marker_key` says `placed` (the key was written
at this start) or `kept` (it was already there), and after the launcher is up
`getprop vendor.q20.boot_ok` says `written` when the phone was started by an armed boot chooser.
The copy on the card can be read by whoever reads the card in another device; what the key is
good for is in [security.md](security.md#what-the-boot-chooser-adds).

### The GPU microcode

The fourth file is `/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw`, the microcode of the
Adreno 225 GPU for MSM8960 chips of patch level 5. Android's kernel asks for it as
`a225p5_pm4.fw`, and only when the chip id it gives the GPU driver says patch level 5. By
default the Classic's kernel gives the id 2.2.0.6 (an MSM8960 v3), which uses two other
microcode files that are built into the kernel. No licence allows anyone to pass
`a225p5_pm4.fw` on, so no kernel image or release holds it, and the phone's own BB10 copy (the
same bytes) is its only source. It is copied for the case that someone changes the kernel
switch `board_q20_gpu.chipid` to give patch level 5 (`0x02020005`, or `0`, which makes the
driver read the chip's own value), a test aid; see
[`kernel/msm8960/README.md`](../kernel/msm8960/README.md). Like the other three files, it is
copied and checked on the phone and does not pass through the computer.

If it is missing or not the known file, the installer says that it was not copied. That has no
effect on a normal boot: the GPU works as before unless `board_q20_gpu.chipid` is changed in
that way.

## Logs

Every run writes a log to `~/.config/bb2droid/logs/`. A log holds only lines of a fixed form
(step names and values from a fixed list); nothing the phone prints is copied into it, so it
holds no PIN, serial number, address or network name.

```sh
installer/bb2droid logs             # show the last log
installer/bb2droid logs --collect   # also copy the boot chooser's logs from the phone into a file
```

`--collect` filters what it copies, but a filter cannot know everything: read the file before
you attach it to an issue.

## First boot

What is known from the phone this was developed on. It comes from builds that preceded the
current file and path names, except where an item says it was seen with an installation made by
the installer:

- After BB10 has booted and you have unlocked the phone, the root boot chain starts the boot
  chooser. This takes about three minutes from power-on, longer if the phone stays locked.
- For about 25 seconds after it has started (`settle_s`), the boot chooser answers a start
  request with "already running".
- Starting Android takes a further wait: the boot chooser waits for the stock software to
  service the TrustZone watchdog, which happens every eight minutes, so that Linux has a full
  period to take over. Until then the screen does not change (seen with an installation made
  by the installer: up to about 8 minutes; about 5 minutes once after Start Android in the
  app). The app shows the steps and the time left.
- The first Android boot formats the user data when its partition is blank (after a first
  installation, `--wipe-android-data` or `--wipe-data`) and ends in the setup wizard. It took
  about three minutes: apps are optimised. Later boots took about one minute to the launcher.
  Seen once with a partition that had been zeroed by hand: the formatting itself took 8 seconds.
- The screen must be on at the moment of the handoff. The boot chooser wakes it.

### Returning to BB10

Restart Android from its power menu. The phone resets and boots BB10.

Powering off from Android also ends in BB10: the kernel can only reset the phone. Installed on the
internal storage, releases from 0.3.7 on have BB10 turn the phone off then, about four minutes later;
with a cable plugged in, when the cable is unplugged. On the microSD card the phone stays on.

If Android hangs: hold the power key for about 15 seconds. The phone resets and boots BB10.

### Keeping the phone on BB10

- From a root shell on the phone:
  `sh /var/addons/bb2droid/data/boot-chooser.sh disable`. This turns the boot chooser off until
  `enable` is given.
- With the default settings there is nothing to do: BB10 boots and stays until you start
  Android from the app.
- With the chooser dialog at boot turned on (`boot_dialog=1`): holding Volume Down while the
  dialog is up keeps BB10, and so does its "Stay on BB10" button.
- With the autostart hook: holding Volume Down for about half a minute from when the lock screen
  or home screen appears keeps the boot chooser from starting at all, this once. *Not yet run on
  a device.*

## Encrypting your data (optional)

*Seen on upstream's phone, once (2026-12-19), on a nearly empty `/data`. Fork: 12L tree only
(upstream's); the Android 11 images of this fork do not have it, their `data-grow` step fills the
partition the footer would need ([status.md](status.md)).* Android's user data is plain
ext4 on the card unless you encrypt it. [data-encryption.md](data-encryption.md) says what the
encryption protects (a card that was taken out, or a phone that is off, as far as your password
is strong), what has not been tried, and what an installation made before the option existed
needs first. In short:

1. Copy off anything you cannot lose. There is no way back to an unencrypted `/data` that keeps
   the data, and a failure during the encryption has not been tried.
2. Set a screen-lock password (Settings → Security → Screen lock). It becomes the password
   asked for at every start.
3. Connect the charger and let the battery charge well; Settings does not offer the encryption
   otherwise. Then Settings → Security → Encrypt phone.
4. Android stops and the phone restarts after a few seconds. **BB10 comes up; that is expected**,
   because every restart of this phone ends in BB10. Unlock BB10 and start Android again.
5. That start encrypts the data in place (about 2.5 minutes on a nearly empty 26 GiB partition;
   leave the phone alone meanwhile) and then asks for the password.

From then on every start is: unlock BB10, start Android, type the password at the prompt during
the boot. Count your attempts there: in AOSP the prompt stops after every 10 wrong passwords
until the phone is restarted, and starts a factory reset, which erases the user data, after 30
(not tried on this phone).

Seen once and not explained: the lock screen after a boot did not accept the password typed on
the physical keyboard and accepted it from the on-screen keyboard; later the physical keyboard
worked. If your password is refused, try the on-screen keyboard before you count it as wrong.

Seen three times on that phone (once on 2026-12-19, twice on 2026-12-20) and not explained: the
prompt took the password and then showed "Decryption unsuccessful", with a button that resets
the phone. **Do not press that button.** Nothing was wrong with the data: each time, after a
restart, the same password opened it. A change to Android that may end this is in the tree;
whether it does is not known. Restart the phone,
which brings up BB10, start Android again and type the password again.
[data-encryption.md](data-encryption.md) has what is known about that start.

## Mobile network

Put the SIM card in before BB10 starts. BB10 may ask for its PIN; when it was not typed there, Android asks
for it on its lock screen. Three wrong PINs lock the card, as on any phone, and then the PUK is needed.

Android takes the operator's APN from its own list. If yours is not there, add it under Settings > Network
and internet > Mobile network > Access point names.

- **Calls** go over 3G or 2G: there is no VoLTE. The symbol at the top changes from LTE for the time of the
  call. Where an operator has turned off both, the phone cannot call.
- **LTE does not come up?** The modem registers with the APN that BB10 stored in it: on BB10, set your
  operator's LTE APN under Settings > Network Connections > Mobile Network > APN, then start Android again.
- **Airplane mode does not switch the modem off.** It ends mobile data, and Android shows no network, but the
  modem stays connected to it. Where radios must be off, turn the phone off.
- **Mobile data gone although LTE is shown?** Restart Android.
- **Do not rely on the phone for emergency calls.**

Images built with `Q20_WITH_TELEPHONY=false` leave the modem alone ([android/README.md](../android/README.md),
"Flavours"). [telephony.md](hardware/telephony.md) has the rest.

## Google apps (optional)

bb2droid images contain no Google apps, and the installer does not add any. Its window shows
whether the release you chose says it holds them, and offers nothing to change that. If you
built two releases yourself, one with them and one without, put both folders (or zips) into
one folder and give the window that folder: it then offers the two by what each says about
itself ([From a window](#from-a-window)). That is a choice between two releases you have, not
a way to add Google apps to one.

Google apps can only be added at build time, from a package you supply:
[`android/gapps/README.md`](../android/gapps/README.md). Signing in to a Google account on an
uncertified device may require registering the device with Google.

## Removal

```sh
installer/bb2droid uninstall
```

See [removal.md](removal.md). In short: removal deletes what the installer placed on the phone
and can clear the card. The phone ends as it began: rooted BB10. Unrooting means reflashing
stock firmware, which bb2droid does not do.

## When something fails

- **The installer refuses.** It says why, and it has changed nothing, or nothing more. Fix the
  cause and run it again.
- **The installer stops before the app because the phone is locked.** Unlock the phone, keep it
  unlocked, and run the same command again; it continues with the app.
- **The installer fails in a step.** Run it again; it continues. When one of the boot chooser's
  own phone scripts failed, the message ends with the reason that script gave.
  `--show-phone-output` (in the window: More options) shows everything the phone said.
- **The phone hangs or shows nothing.** Hold the power key for about 15 seconds.
- **The phone tries to start Android at every boot and fails.** That can only happen with the
  chooser dialog at boot and automatic start both turned on (`boot_dialog=1`, `auto=1`); neither
  is the default. After two attempts without a success marker the boot chooser stops starting
  Android by itself and only asks. Holding Volume Down during the countdown keeps BB10. From a
  root shell, `boot-chooser.sh set boot_dialog 0` ends it, and `boot-chooser.sh disable` turns
  the boot chooser off altogether.
- **BB10 still shows the "Start Android?" dialog after every boot.** The phone was installed
  when that was the default. `sh /var/addons/bb2droid/data/boot-chooser.sh set boot_dialog 0`
  in a root shell, or "Chooser at boot" off in the app's settings.
- **BB10 does not stay up after each start, or is unusable (with the autostart hook).** Restart
  the phone (hold the power key for about 15 seconds) before it has been up ten minutes. After the
  third such start in a row the hook stops starting the boot chain, and BB10 comes up as on a
  rooted phone without the hook; or hold Volume Down while BB10 comes up to skip it once. Opening
  BlackBerry World then starts the chain by hand, and if BB10 keeps running ten minutes after that,
  the hook is active again from the next boot. *Not yet run on a device.*
- **A start comes back with "The second processor core was not ready in time" or "A handoff
  self-test failed".** The loader backed out before it switched anything; BB10 goes on. *Seen on
  a device twice, with an earlier loader and boot chooser.* The present boot chooser tries such a
  start again by itself, up to twice (*not yet run on a device*). After the second of those two,
  every new start was answered "already running" until BB10 was restarted; if you see that,
  restart BB10. Whether the present boot chooser can still be left in that state is not known.
- **BB10 says the memory card is full after Android has run.** *Seen on a device.* The card's
  first partition, the only one BB10 sees, is reported as 100 % used although it holds no files,
  and a file can still be written to it: the space is not really used. The likely cause (from
  reading, not confirmed on a device) is that the handoff stops BB10 with the partition mounted,
  so the free count stored on it is not valid at the next BB10 boot. There is no fix yet.
- **The computer does not see the phone although the cable is in.** *Seen on a device twice
  (2026-12-20):* once BB10's USB network right after a restart of BB10, once adb under Android.
  Pulling the cable and plugging it in again brought the link back. The cause has not been
  looked into.
- **The Boot Chooser app reports a failed step.** It shows the cause and what to do. The boot
  chooser's logs are under `/var/addons/bb2droid/state/` (`boot.log`, `steps.log`,
  `handoff.log`); `installer/bb2droid logs --collect` copies them.
- **Android started but something is wrong.** After the phone is back in BB10, the kernel log of
  the last run can be read from preserved memory. There is no single command for that yet.

### Filing an issue

Use the issue forms of the repository. State the model, the OS version, the bb2droid version,
what you did and what happened, and attach the installer's log.

Before attaching any other log, remove serial numbers, the PIN, IMEI and MAC addresses and Wi-Fi
network names. With the current boot configurations the kernel log records the first key presses
and touches after boot, which can include a passcode: do not publish such a log unread.

Security problems are not reported in public issues; see [SECURITY.md](../SECURITY.md).

Building from source is described in [building.md](building.md), not here.
