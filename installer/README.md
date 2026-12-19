<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Installer

`installer/bb2droid` puts bb2droid on a rooted BlackBerry Classic from a release folder or a
release zip and removes it again. How to use it: [docs/install.md](../docs/install.md) and
[docs/removal.md](../docs/removal.md).

> **It has run on one phone, and only in part.** Run there: `status`,
> `install --dry-run`, `install` as an update of a card that already had the layout (`dev`
> flavour), and a second `install` that changed nothing. On 2026-12-19, with a `dev` release
> assembled with `hardened.json`: a first installation through the window (`gui`, which runs
> `go`), with the card written from the release and the phone's own firmware files (the
> `wifi-bt` step), the Boot Chooser app installed and Android started; then, twice, `install`
> with a newer release over that installation, which wrote only the 61 MiB that had changed
> and kept the Android user data. While the card was written the USB link dropped when BB10's
> screen locked, and the same command with `--break-lock` went on. Not run on a device:
> `uninstall`, `--with-autostart` on a phone without a
> hook, `--wipe-android-data`, `--wipe-data`, the `standard`
> flavour, the stop before the app on a locked phone, the window and `go` as corrected after
> that run, and the path on which the installer starts BB10's installer daemon itself. Those
> have been exercised only against a
> fake phone on a computer (`hosttest/`). Also only against the fake phone: a release zip,
> `guided` and the macOS launcher (`tools/release/hosttest/package-test.sh`).

```sh
installer/bb2droid --help
installer/bb2droid go [--release FOLDER|ZIP] [--dry-run]
installer/bb2droid status
installer/bb2droid install --release FOLDER|ZIP [--dry-run] [--wipe-android-data | --wipe-data]
installer/bb2droid guided --release FOLDER|ZIP
installer/bb2droid gui
installer/bb2droid uninstall [--dry-run]
installer/bb2droid logs
```

`go` is the whole way in one run, and what the launcher of a release zip runs
(`macos/install-bb2droid.command`, packed as `Install bb2droid.command`): from a phone that is
plugged in, running BB10 and unlocked, to Android booting. It finds the release, waits for the
phone, makes a dry run of `install`, shows one screen with what will be written, erased and
kept, and takes on that screen the phrases `install` asks for; then it runs `install`, waits
for the restart of BB10 that a written card needs, has the chooser rehearse a start, arms it
only when the rehearsal passed, starts Android and waits for the serial port of its root shell
(a release that has one: `boot` in `release.json`; without it, the `dev` flavour). It keeps nothing about a run on the computer: run again after a stop, it reads
the phone and goes on. [docs/install.md](../docs/install.md#quick-start-one-command) has the
details, `lib/go.py` the order.

`guided` is the installation alone, with explanations: it asks once for the path of your SSH key and writes it into
`config`, shows `status` and a dry run, lists the phrases you will have to type, asks before it
starts, runs `install`, and when the app step finds the phone locked it asks you to unlock it
and runs `install` again. It ends with what to do next. A zip given to `--release` is checked
and its release folder unpacked into `cache/releases/` of the configuration folder before the
phone is contacted (`lib/package.py`).

`gui` is a window in place of the terminal. It holds no installation logic: `lib/guiplan.py`
turns what was chosen into the words of `go` or `install`, `lib/guirun.py` runs that command as
a second process and reads what it says, and `lib/gui.py` shows it and passes on what the person
types when the installer asks. The phrases that confirm what is erased are asked for by the
installer and judged by it, as in a terminal. The window shows two things it cannot change:
the internal storage as a place to install to (greyed out: `phone/card.sh` names one device, the
card, and nothing else writes a disk), and whether the chosen release says it holds Google apps
(`release-info.txt`; the installer adds none). Given a folder that holds several releases, it
offers them line by line under what each says about Google apps, and the chosen one is the
`--release` of the command. It needs Python's `tkinter` with Tk 8.6 or later.
`bb2droid-window.command` opens it by a double-click in Finder from a checkout; the launcher of
a release zip opens it when it was double-clicked and a Python with such a `tkinter` is found,
and otherwise runs `go` in Terminal.

On a card that already has the bb2droid layout, `install` is an update: it replaces system and
vendor and keeps the partition table, the BB10 partition and the Android user data.
`--wipe-android-data` also zeroes the start of the user-data partition, which Android then
formats at its next start; the BB10 partition and the table stay. `--wipe-data` writes the whole
card anew and loses everything on it.

It needs Python 3.8 or later (standard library only) and `ssh`. It does not need Docker, and it
builds nothing.

## Layout

| Path | What |
|---|---|
| `bb2droid` | The entry point |
| `lib/cli.py` | Command line, exit status |
| `lib/release.py` | `release.json` and the check of every release file against it |
| `lib/package.py` | A release zip: its layout, its checks, unpacking its release folder |
| `lib/go.py` | `go`: release, phone, summary, one confirmation, `install`, restart, rehearsal, arming, start, waiting for Android; what the launcher runs |
| `lib/guide.py` | `guided`: the installation with explanations |
| `lib/guikeys.py` | `gui`, in a checkout only: what the "Signing keys ..." window gives `android/build/make-keys.py` (the passphrase on its standard input and nowhere else) and how its end is told (no `tkinter`) |
| `lib/gui.py`, `lib/guiplan.py`, `lib/guirun.py` | `gui`: the window; what its choices stand for and how the installer's lines are read (no `tkinter`); the installer as a second process (no `tkinter`) |
| `bb2droid-window.command` | Opens the window from a checkout (double-click in Finder); not part of a release zip |
| `macos/install-bb2droid.command` | The launcher at the top of a release zip (`tools/release/package.py`): the window where a Python with Tk 8.6 or later is found, else `go` in Terminal |
| `lib/transport.py` | The one way to the phone: `ssh` with your key, bound to the USB network, with its own `known_hosts` |
| `lib/install.py`, `lib/uninstall.py` | The steps, in order |
| `lib/card.py` | Writing the card through the phone |
| `lib/b2dlog.py` | The record lines the phone-side scripts answer in, and the log |
| `lib/profile.py` | The one supported phone and firmware build, and the sizes and SHA-256 of BB10's Wi-Fi, Bluetooth and GPU files |
| `phone/` | Scripts that run in the phone's root shell: `probe.sh` (read-only), `step.sh`, `card.sh`, `firmware.sh`, with `common.sh` in front of each |
| `sdcard/` | Card layout and write plan (`sdcard.py`), used by `lib/card.py` |
| `hosttest/` | The fake phone and the tests |

The phone-side scripts for the boot chooser and the autostart hook are with those components:
`bb10/boot-chooser/device-install.sh`, `device-remove.sh` and `bb10/autostart-hook/device-hook.sh`.

## How it works

- **Every step** checks whether the phone already is as the step would leave it, acts if not,
  verifies, and records. That is what makes a second run change nothing and lets an interrupted
  run continue.
- **The manifest** `/var/addons/bb2droid/manifest` on the phone records what was placed (path,
  SHA-256, mode), what existed before, and what was found but not placed (a hook from elsewhere).
  Removal reads it and refuses a manifest with any line or path the installer does not write.
- **The phone-side scripts** are sent on standard input to `sh -s`, so no file needs to be
  trusted on the phone for them. They answer in lines `B2D <step> key=value ...`.
- **The log** is built only from such lines whose step, keys and values match the fixed lists in
  `lib/b2dlog.py`. Anything else the phone prints is counted and dropped. No identifier can
  reach the log, because no key accepts a value of that shape.
- **The card** is written through the phone only. The device name is a constant in
  `phone/card.sh`; no disk of the computer is ever named. Ranges are sent in rising order, each
  as one stream, read back on the phone with `sha256-file -m` (which seeks; `dd skip=` is not
  used because on BB10 it reads from the start of the card), and the partition table goes last.
  On the one phone it was measured on, this took about a second per MiB.
- **BB10's Wi-Fi, Bluetooth and GPU files** (`wifi-bt` step) never pass through the computer:
  `phone/firmware.sh` copies them into the stage folder on the phone, checks each copy against
  `lib/profile.py` and makes the image of the card's firmware area (MiB 1 to 3, outside every
  partition; the format is at the top of the script) from those that match. `card.sh area`
  writes that image and reads it back. The computer gets states and hashes only. The Wi-Fi
  calibration file is the one BB10 links to from `/var/wlan/`. The GPU file is the Adreno 225
  microcode for chips of patch level 5 (`/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw`),
  which the kernel uses only when `board_q20_gpu.chipid` names patch level 5; without it a
  normal boot is the same. Android checks every file again against its own list before it uses
  it.
- **A locked phone**: the stock app installer answers no install job while the phone is locked,
  so the `app` step first reads `isDeviceLocked` of `/pps/services/navigator/state`. When it is
  locked the run stops (exit status 3) before the app, with everything done so far kept; the
  next run continues there.
- **The chooser's app service** is started by the `finish` step, detached, the way `start.sh`
  starts it at every start of BB10; the installer then reads the chooser's own `status` and
  reports whether the service runs and whether the chooser accepts its run folder.
- **Typed phrases and `go`**: `card.py` asks for a phrase before the card is written, and no
  option skips that. `go` shows the lines the card step would show on its summary screen and
  reads the phrase there; its `Typed` then answers the card step's question with it, and only a
  question that asks for exactly that phrase. Any other question reaches the person. The same
  holds for the phrase of a release that leaves the phone open on USB (`open_on_usb()` of
  `lib/release.py`: a root shell on the USB port or the debug ramdisk, as `boot` in
  `release.json` says; for a release without `boot`, the `dev` flavour).
- **Starting Android from the computer** (`go`): three steps of `phone/step.sh`.
  `chooser-state` reads whether the chooser is armed, whether a flow runs, and the first word
  of the result it recorded last (never its text). `chooser-go` starts the chooser's own `go`
  detached, as the chooser's header says to start it over SSH; with `armed=0` that is a
  rehearsal. `arm` sets `armed=1`, and `go` calls it only after a rehearsal whose recorded
  result is `rehearsal-ok` and is newer than the one before. The handoff is seen as the phone
  no longer answering; Android as a new USB serial port on the computer, whose name is listed
  and which is never opened. A release without the root shell on USB shows no port: `go` then
  only watches that BB10 does not come back.
- **Authentication** is your SSH key, passed to `ssh -i`. The installer never opens the key
  file and never asks for the device passcode.

## Tests

```sh
installer/hosttest/run.sh              # all of them
installer/hosttest/run.sh -k Resume    # one group (unittest arguments)
```

Needs `python3`, a C compiler and a ksh. No container, no phone, no network.

The window has tests of its own, against the same fake phone:

```sh
installer/hosttest/run-gui.sh          # also takes unittest arguments
```

They cover what the choices stand for, the installer run as the window runs it (its questions
answered through the pipe, a stop, a failure), and the window itself: a look at the phone, an
update and a stop at the question, by typing into the window's own question and pressing its
buttons. The tests of the window itself are skipped where `python3` has no `tkinter` with Tk 8.6
or later or no window can be opened (`B2D_PYTHON` names another Python). What they cannot show:
how the window looks, and anything of a real phone.

A release zip, `guided` and the macOS launcher are tested with the same fake phone by
[`tools/release/hosttest/package-test.sh`](../tools/release/hosttest/package-test.sh)
([`tools/release/README.md`](../tools/release/README.md), "Test").

The fake phone is a folder plus a real ksh. `hosttest/fake-phone/ssh` takes the place of `ssh`
through `BB2DROID_SSH`, puts every phone path under the folder, and runs the unchanged
phone-side scripts. The card is a sparse file. `sha256-file` is the real program, built for the
computer. A release folder with stand-in files is made by `hosttest/make_fixture_release.py`.

The fake is kept to what was seen on a phone (`hosttest/fakephone.py` lists it, and the
`Fidelity` tests hold it there):

- a phone-side script finds only the commands BB10 has. There is no `rmdir`, `printf`, `head`,
  `tr`, `uniq`, `paste`, `id`, `strings`, `xargs`, `find`, `od`, `tee`, `diff` or `seq`; `grep`
  has no `-o` and no `-A`, no `\|` and no empty pattern; `date +%s` prints `%s`; `cksum` of
  standard input prints three fields;
- the battery level is in the `BatteryInfo` value of `/pps/services/BattMgr/status`;
- the stock app that holds the autostart hook has dots in its folder name;
- `/var/rootdata/bb2droid` does not exist before an installation;
- the stock app installer gives no result for a package path longer than 48 characters, and
  none for an install while the phone is locked (`isDeviceLocked` other than `notLocked`); it
  does answer an uninstall then;
- BB10 keeps links in `/var/wlan/` to the Wi-Fi files it loads; the Wi-Fi and Bluetooth files
  under `/lib/firmware/` are stand-ins with the real names, and the stock image's calibration
  file of another hardware variant is there too;
- the GPU microcode under `/usr/lib/graphics/msm8960/` is a stand-in with the real name, next to
  four other microcode files of the same GPU, which are not taken (the stand-ins all have the
  same size, so only the name tells them apart).

A test also reads every script that runs in the phone's shell (the installer's, the boot
chooser's, the developer tools') and fails on a command or an option from that list.

What the fake shows: the order of steps, what is written where, idempotence, continuing after a
failure at each step, refusals, what removal leaves, what reaches the log.

What it cannot show, and what therefore is known only as far as a run on a device has gone:

- whether BB10's `ksh`, `awk`, `ls`, `df`, `dd`, `mount` and `umount` behave as the scripts
  assume (the fake uses the computer's). The paths taken by `status`, `install --dry-run` and an
  updating `install` have run on a phone; those of `uninstall`, of a first installation and of
  placing the hook have not;
- how the card's device node behaves beyond what that update did (`sha256-file -m`, `-z` and
  `dd seek=` worked there);
- the stock app installer, PPS, trust registration and ownership on a real file system (the fake
  imitates them);
- the real boot chooser (`boot-chooser.sh`), which the fake replaces with a stand-in for
  `enable`, `disable`, `set`, `serve`, `status` and `go`; its own host test is
  `bb10/boot-chooser/host-test.sh`. The stand-in's `go` ends at once with a result, so the fake
  shows nothing of what `go` meets on a phone while a rehearsal or a start runs for minutes:
  the chooser's record `state/last` as the real one writes it, the moment BB10 stops
  answering, whether BB10 mounts the card's partition again after a restart, and the serial
  port of a real Android;
- the SSH connection itself (a test checks the options given to `ssh`, not a connection);
- how BB10's `ls -ln` shows the links in `/var/wlan/` (the script takes the last field after
  `->` as the target), whether they are there right after a restart, and `dd` from `/dev/zero`
  with the block sizes `firmware.sh` uses.
