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
> screen locked, and the same command with `--break-lock` went on. On this fork's phone, with
> `--storage emmc`: the `standard` flavour since 2026-12-11, and on 2026-12-24 `go` as corrected
> after that run, from a release zip, as an update and back to an older release. Not run on a
> device: `uninstall`, `--with-autostart` on a phone without a
> hook, `--wipe-android-data`, `--wipe-data`, the stop before the app on a locked phone, the
> window as corrected after
> that run, and the path on which the installer starts BB10's installer daemon itself. Those
> have been exercised only against a
> fake phone on a computer (`hosttest/`). Also only against the fake phone:
> `guided` and the macOS launcher (`tools/release/hosttest/package-test.sh`).

```sh
installer/bb2droid --help
installer/bb2droid go [--release FOLDER|ZIP] [--dry-run] [--storage emmc [--userdata-gib N]]
installer/bb2droid status
installer/bb2droid install --release FOLDER|ZIP [--dry-run] [--wipe-android-data | --wipe-data]
installer/bb2droid install --release FOLDER|ZIP --storage emmc [--userdata-gib N] [--dry-run]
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

Fork: `go` takes the options of `install` and passes them on. With `--storage emmc` it installs
on the internal storage, asks only for `yes` under the lines that say what the `emmc` step
writes, erases and keeps (that step asks for no phrase), and waits for no restart, since the
card is not written. A phone whose installation is on the internal storage is refused without
`--storage emmc` (`other-storage`): `go` does not move an installation to the card. It reaches
the phone through the root helper when `config` names one, as `install` does. With
`--without-app` it names no app in what it says; the installation turns the chooser's dialog at
boot on (below).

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
the internal storage as a place to install to (greyed out: in this fork the internal storage is
installed with `go --storage emmc` or the desktop installer, not from this window), and whether the chosen release says it holds Google apps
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
| `lib/go.py` | `go`: release, phone, summary, one confirmation, `install`, restart, rehearsal, arming, start, waiting for Android; what the launcher runs. On the card or, with `--storage emmc`, on the internal storage |
| `lib/guide.py` | `guided`: the installation on a microSD card with explanations (not the internal storage: `go --storage emmc`, `install --storage emmc` or the desktop installer do that) |
| `lib/guikeys.py` | `gui`, in a checkout only: what the "Signing keys ..." window gives `android/build/make-keys.py` (the passphrase on its standard input and nowhere else) and how its end is told (no `tkinter`) |
| `lib/gui.py`, `lib/guiplan.py`, `lib/guirun.py` | `gui`, upstream's window (not the desktop installer of `gui/`): the window; what its choices stand for and how the installer's lines are read (no `tkinter`); the installer as a second process (no `tkinter`) |
| `bb2droid-window.command` | Opens the window from a checkout (double-click in Finder); not part of a release zip |
| `macos/install-bb2droid.command` | The launcher at the top of a release zip (`tools/release/package.py`): the window where a Python with Tk 8.6 or later is found, else `go` in Terminal |
| `lib/transport.py` | The one way to the phone: `ssh` with your key, bound to the USB network, with its own `known_hosts`; as root, or as `devuser` through a root helper (Development Mode) |
| `lib/install.py`, `lib/uninstall.py` | The steps, in order |
| `lib/card.py` | Writing the card through the phone |
| `lib/emmc.py` | Fork: the internal storage, the parts on the computer: sizes, the map rebuilt from the phone's records and checked, the map put into the boot bundle's slot |
| `lib/b2dlog.py` | The record lines the phone-side scripts answer in, and the log |
| `lib/profile.py` | The one supported phone and firmware build, the sizes and SHA-256 of BB10's Wi-Fi, Bluetooth and GPU files, and the source, sizes and SHA-256 of the Adreno driver's files |
| `lib/gpudriver.py` | Fork: the Adreno user-space driver, which no release carries: fetched from the build's pinned source (or taken from `--gpu-driver FOLDER`), checked against the profile, kept in `cache/gpu-driver/`, compressed for the firmware area. `--without-gpu-driver` takes none |
| `phone/` | Scripts that run in the phone's root shell: `probe.sh` (read-only), `step.sh`, `card.sh`, `firmware.sh`, `emmc.sh` (fork), with `common.sh` in front of each |
| `sdcard/` | Card layout and write plan (`sdcard.py`), used by `lib/card.py` |
| `hosttest/` | The fake phone and the tests |
| `gui/` | The desktop installer: this installer in a window with the look of BlackBerry 10, for Linux, Windows and macOS ([gui/README.md](gui/README.md)) |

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
- **The app installer's job object** (`/pps/system/installer/upd/current/job.boot-chooser.bar`,
  written by `device-install.sh app`) is mode 0666 from the moment it exists: it is written with
  umask 000. The stock installer service takes a job up when the object appears, and one it cannot
  open then gets no answer; a chmod afterwards comes too late. Until 2026-12-11 the object was made
  0600 and chmodded right after. That worked on upstream's phone, but on the Classic of
  [docs/emmc-install-guide.md](../docs/emmc-install-guide.md) the app got no answer in 180 s, twice,
  with the phone unlocked, which is why `--without-app` exists. The same phone had answered a job
  made with umask 000 ([docs/research/bb10-boot.md](../docs/research/bb10-boot.md)). The fake phone
  plays it the same way: its `chmod` notes a job object that was not writable by others before,
  and the service never answers it. Not yet run on the phone.
- **Without the app** (`--without-app`, fork): the `dialog` step, after the app step, turns on the
  chooser's dialog at every start of BB10 (`phone/step.sh dialog`, which runs the chooser's own
  `set boot_dialog 1`), because without the app that dialog is the way to start Android without
  a root shell; the chooser's own default is `boot_dialog=0` (upstream commit 3b9ea84). It is
  skipped when the setting is already 1, and without `--without-app` the setting is left as it
  is.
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
- **Two ways into the root shell.** By default `ssh root@phone <command>`. With `login_user` and
  `root_helper` in the file `config` (for example `devuser` and `/base/bin/__root`), ssh logs in
  as that user with Development Mode on and starts the helper, which gives a root shell reading
  its commands from standard input: the installer sends the command as the first line, the data
  after it, and takes the command's exit status from a line it adds at the end. That way has run
  only against the fake phone (test class `RootHelper`).

## The internal storage (fork)

`--storage emmc` puts Android on the phone's internal storage instead of the card
([docs/emmc-install.md](../docs/emmc-install.md)). The release must have the three files for it
(`emmc-map`, `boot-emmc.bundle`, `vendor-emmc.img`; `lib/release.py`). Nothing of BB10 is changed:
Android's images are four files in BB10's own data partition, `/var/bb2droid/emmc/system.img`,
`vendor.img`, `userdata.img` (`--userdata-gib`, 1 to 12, default 4; it can be made bigger later,
never smaller: see "Growing the user data") and
`firmware.img` (the 3 MiB firmware area). A fifth, `marker.img` (1 MiB), carries the boot chooser's
markers ([bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md), "Markers on the internal
storage"): Android writes there that it started fine, or that the next start of BB10 stays on BB10.
The marker file also tells Android which release is installed (`emmc.sh marker have`), because its images do not say.
The steps, after `tools` (which then brings `emmc-map` and `emmc-update` and leaves the boot bundle for later),
`firmware` and `sticky`:

- **emmc**: `phone/emmc.sh` creates the files with `emmc-map prepare` (full size, in-place mode,
  no data written), writes system and vendor through the file system in runs of 64 MiB and reads
  each run back; a run that is already there is not sent again. A new userdata starts with a zero
  MiB, so Android formats it. `marker.img` gets its header: the line `bb2droid-marker 1` and the
  line `key <K>`, K being the chooser's secret marker key (`state/marker.key`), then zero bytes.
  The header is composed on the phone (`emmc.sh marker write`): the key never leaves the phone and
  is in no answer. It is written again whenever `emmc.sh marker check` finds another header there,
  and only then. The script writes only into those five regular files, never into a device node,
  and checks that every range lies inside the file.
- **wifi-bt**: BB10's Wi-Fi, Bluetooth and GPU files, composed on the phone as for the card
  (`firmware.sh compose`), into `firmware.img`.
- **emmc-map**: `emmc-map verify` reads every sector of system, vendor, firmware and marker back through
  the partition and through the whole user area and compares them with the files; userdata only
  at the start and end of each extent (`--sample`: its contents are Android's). The map comes back
  as records, is rebuilt here and accepted only when its CRC-32 and SHA-256 are the phone's. A run
  whose map is unchanged and recorded skips the read-back.
- **bundle**: the release's eMMC boot bundle with the map written into its slot
  (`lib/emmc.py fill_slot`: only the slot and two checksums change), placed together with the map
  by `device-install.sh bundle`; the chooser's setting `storage=emmc`, which makes it re-check the
  map before every start of Android.

### An update from within Android

Android can install a newer release without a computer ([docs/update-from-android.md](../docs/update-from-android.md)).
The writing is done in BB10 by `phone/update.sh`, which runs on the phone alone and calls the same phone-side scripts as
the installer (`step.sh`, `device-install.sh`, `firmware.sh`, `emmc.sh`), in the order of `lib/install.py`. Android brings
them from the new release's zip:

- `phone/update-files` names the files of a release that BB10 needs for it. `tools/release/package.py` puts them, with
  their SHA-256, into the zip's `android-update.txt`. A step added to the installer that needs another file needs a line
  here;
- `phone/radio-pins` holds the SHA-256 of BB10's Wi-Fi files, which the installer gives `firmware.sh` as arguments. A test
  compares it with the profile;
- `step.sh prepare` and `finish` take `update` as their last argument: the same work, with the boot chooser's own flow running, and
  with what an update cannot do on the phone left out.

After an update the installer finds the new release in the phone's records, as if it had placed it. `install` over an
update that is not finished puts its own release in place and removes the folder `update/`. The host tests are the
class `AndroidUpdate`; two of them go the whole way, from the release zip through `q20-update` and the boot chooser to the
new release, and back.

### Growing the user data

`install --storage emmc --userdata-gib N` on an installation whose `userdata.img` is smaller than N
GiB makes it bigger in place, and keeps Android's files:

- the `emmc` step checks the free space (the growth and 1 GiB left for BB10), records the new size
  in the manifest (`emmc-begin`), and `emmc.sh grow userdata <bytes>` runs `emmc-map grow`
  (`DCMD_FSYS_PREGROW_FILE`, as `prepare` does for a new file: no data written, in-place mode keeps
  what the file holds where it is). Nothing of userdata is zeroed and system and vendor are only
  read back;
- `emmc-map` proves the new map exactly as at installation (`emmc-map verify`, userdata with
  `--sample`), and `bundle` puts it into the eMMC boot bundle's slot. A new boot bundle means a
  rehearsal first (`armed=0`), as for any update;
- at its next start Android checks its ext4 file system and grows it to the new size before `/data`
  is mounted (`q20-boot.sh data-grow` of the Android 11 tree: `e2fsck -f -p`, then `resize2fs -f`; when
  the check wants a person, nothing is grown).

A smaller N is refused. An interrupted run continues where it stopped when it is run again with
the same N, and the run that goes on also puts the chooser back to rehearsal mode when it places the
new boot bundle. BB10 may not answer for minutes while it makes the file bigger (about 3.5 minutes
for 2 GiB on a phone on 2026-12-11), long enough for the installer's connection to end; the growth
itself still finishes on the phone, and the next run, with `--break-lock`, does the rest.
Run again without `--userdata-gib` it keeps the size the file has: if the growth had not
started, the installation stays as it was. Between the growth and the new boot bundle the chooser
refuses to start Android (the map no longer matches), so a growth is finished by running the
installer again.

**The kernel's write fence** takes one entry for each extent of the files Android writes, userdata
and marker, and BB10 stores a large file in pieces of about 124 MiB: 6 GiB of userdata made 53
extents on a phone. Its table (`Q20_EMMC_MAX_EXTENTS`) holds 64 entries in kernels before patch 0153
(patch 0081) and 256 from 0153 on. With more, the fence refuses the rest and Android does not start.
So the installer counts first: before anything is written, a new userdata or a growth is planned with
the extents there are now and pieces of 112 MiB for the rest (`emmc.fence_estimate`), and refused when
the plan is over the table; the map made on the phone is then counted exactly, and a map over it is
neither recorded nor put into a boot bundle (the run stops and says so). The table is the one the
release says its kernel has (`emmc_fence_entries` of `release.json`, written by
`tools/release/assemble.py`); a release that does not say gets 64, the smallest of the series, which
limits userdata to about 6 GiB. A host test checks that no patch of the series makes the table
smaller than that.

`uninstall` deletes the five files and `/var/bb2droid` (when the installer made it); BB10 gets the
space back. An installation from before the marker file gets it at the next `install`: the file is
made, the five files are mapped and proved again, and the boot bundle gets the new map. `status` says where Android is. `--wipe-android-data` (and `--wipe-data`) zero the start
of userdata. A file of another size than the release needs is refused: `uninstall`, then install
again. The fake phone runs it with a stand-in for `emmc-map` (`hosttest/make_fixture_release.py`,
class `Emmc` of the tests). The steps were first run by hand on a phone
([docs/emmc-install.md](../docs/emmc-install.md)), then through the installer: run on a phone on
2026-12-08 through the desktop installer
([docs/emmc-install-guide.md](../docs/emmc-install-guide.md)): every step placed, the map proved
on the phone, and two repeated runs that changed nothing. That phone's app installer did not take
the unsigned app, hence `--without-app` (the cause, the job object's mode when it appeared, is
fixed: see "The app installer's job object" above); and BB10's `/tmp` (`/dev/shmem`) holds no
folders, which the quick map check had assumed.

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
