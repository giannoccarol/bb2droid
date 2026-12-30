<!--
SPDX-License-Identifier: Apache-2.0
Copyright The bb2droid Authors
-->

# Boot chooser

The BB10-side service that hands the phone over from BB10 to Android. By default BB10 simply boots: no dialog, no
countdown, and nothing starts Android at boot. Android is started from the [boot chooser app](../boot-chooser-app/)
(Start Android) or with `boot-chooser.sh go` from a root shell. A chooser at every BB10 boot (a BB10 system dialog
with a default and a countdown) is an option, `boot_dialog=1`; see "The chooser dialog at boot" below. That BB10 boots
quietly by default has been seen on upstream's phone (2026-12-17) and is covered by the host test; not yet run on this
fork's phone. With the setting `go_confirm=system` (default `app`) a start from the app is confirmed once more on a BB10
system dialog; one start of Android that way has worked on upstream's phone (2026-12-20).

When Android is started, the service runs the handoff procedure on the phone itself: it verifies the tools and the boot bundle, runs the loader's self-tests,
reserves the preserved memory, waits for the TrustZone watchdog to be petted, exports the watchdog state, does a dry
run, pauses the PMIC watchdog and starts the loader. It also serves the [boot chooser app](../boot-chooser-app/), which
sends requests and shows progress.

Until the setting `armed=1` is made, every run is a rehearsal: all steps up to the launch, then everything is undone
and BB10 stays on.

## Files

| File | On the phone | Purpose |
|---|---|---|
| `boot-chooser.sh` | `/var/addons/bb2droid/data/boot-chooser.sh` | The chooser. `boot` (flow at boot), `serve` (request loop for the app), `hook-confirm` (the autostart hook's failsafe), `devmode` (Development Mode alone, after an installation that was cut short), and commands used by hand (`status`, `probe`, `dialog-test`, `wait-test`, `toast-test`, `wake-test`, `set`, `disable`, `enable`, `serve-restart`, `cancel`, `reset`, `ok`, `log`, `go`, `restart`) |
| `sha256-file.c`, `build.sh` | `data/sha256-file` | SHA-256 tool (QNX has no `sha256sum`); used to verify tools, bundle and card marker tokens |
| `start.sh` | `/var/addons/bb2droid/init/start.sh` | Run as root at every boot by AutoRoot's `btool`. Checks folder permissions, starts `hook-confirm` detached, then, unless the off file is there, `serve` and `boot` (with the off file of an installation that was cut short, `devmode`); exits |
| `settings.example` | `/var/addons/bb2droid/state/settings` | Settings. Copied only at the first installation (`armed=0`, `boot_dialog=0`); a settings file that is already on the phone is left as it is by an update |
| `device-install.sh` | (standard input) | Phone side of the installation: `install`, `app`, `app-remove`, `check` |
| `device-remove.sh` | (standard input) | Removal; with the argument `all` the state is deleted too |
| `install.sh` | host | Local checks, upload to `stage/`, then `device-install.sh install` |
| `host-test.sh`, `hosttest/` | host (Docker) | Tests that need no phone |

## How it fits the handoff

1. `btool` runs `start.sh` at the end of the BB10 boot chain. Unless the add-on folders are `0700` root, nothing
   happens. `start.sh` first starts `hook-confirm`: if BB10 is still running ten minutes later, this start was a
   healthy one for the [autostart hook](../autostart-hook/)'s failsafe, and its start count is deleted. That runs
   also when the chooser is turned off: it is about BB10 and the boot chain, not about Android.
2. `boot` waits `settle_s`, judges the previous attempt (the `attempt` record and the card marker `B2DOK.TXT`, or
   with `storage=emmc` the started-fine marker of `marker.img`: the failure count is reset or kept), and reads and
   deletes the card marker `B2DNEXT.TXT` (or reads the next-boot marker of `marker.img`, see
   [Markers on the internal storage](#markers-on-the-internal-storage)). When Android was turned off, BB10 turns the
   phone off here, with either value of `boot_dialog` ([Power off in Android](#power-off-in-android)). Otherwise, with
   `boot_dialog=0` (the default), it ends there and BB10 stays: no dialog, no wait for the unlock, no preflight, no tool is run, and neither `auto=1`,
   `default=android` nor a next-boot marker that says `android` starts Android. `serve` keeps running for the app.
   The steps below start when the app sends its `go` request or `go` is run by hand (those check the lock, the
   battery, the tools, the bundle and the card or the map themselves).
3. Only with `boot_dialog=1`: `boot` waits while the phone is locked (not with `locked_ok=1`, see
   [Settings for test phones](#settings-for-test-phones); if the lock state is unknown it never proceeds
   automatically), then the preflight: sha256 of the tools and the bundle against `data/sums`, trust registration,
   the SD card's disk signature (with `storage=emmc`: the map of the image files, see below), battery level. Then
   the chooser. Staying on BB10 ends the flow.
4. Android: the failure count is raised and synced first; then `handoff-loader info` and self-tests, the two preserved-memory
   reservations, `handoff-loader --check handoff`, (fork, `verified_h=1`) an export at once: `MATCH` while the buffer still holds the
   last pet, or `VERIFIED-H` with the H saved from an earlier `MATCH` export (`state/tzwdt.h`, `tzwdt-state --verified-h`), taken when
   at least `min_left_export_vh` seconds remain and then launched with `--min-left-s launch_min_left_vh` and, for `VERIFIED-H`,
   `--accept-verified-h`; when that export is not possible, or the dry run or the loader refuses it, the flow goes on as before:
   the wait for the TrustZone watchdog pet, `tzwdt-state export` (at the pet itself and again
   right after a failed try, six tries in all: the token check needs the buffer that TrustZone commands share before the next
   TrustZone command reuses it; a cancel is taken between tries; [docs/boot-time.md](../../docs/boot-time.md)),
   `handoff-loader --dry handoff`, waking the screen, `watchdog -d 4`, the USB request below, reading the card, and (only when `armed=1`) `handoff-loader handoff`
   with the boot bundle. The bundle and `handoff-loader` are compared against their sha256 again before the check, the dry run
   and the launch (with `storage=emmc` also `emmc-map` and the installed map, and the map is made and compared again). Just before the launch the autostart hook's start count is deleted: BB10 got as far as a deliberate
   handover, so its start was a healthy one; whether Android then comes up is what the failure count is for.
   Without a cable BB10 keeps the USB controller off (clocks and supplies), and the kernel takes it over as it finds it, so a computer
   never saw an Android that was started that way. So after `watchdog -d 4` the chooser asks BB10's
   power manager for the controller, with the request BB10's own USB driver writes when a cable comes in (`/dev/npa`,
   `usb:persistent /devcfg/usb/1 5 45`). With a cable in it is on already and the request changes nothing. The log has the answer
   (`USB: asked for ...`). A request that fails or does not come back within 3 s does not stop the launch. When the launch does not
   happen after all, the controller goes off again (`... 1 4 0`), unless a cable came in meanwhile. The kernel needs its patch 0237 as well.
   On a phone on 2026-12-30, with the cable out, the chooser's request left the port on for the kernel, and a computer that was plugged in
   later saw the phone ([docs/hardware/usb.md](../../docs/hardware/usb.md)); the request that switches it off again ran only from a root shell.
5. Any failure or cancellation undoes the watchdog and state changes and leaves BB10 running. With `boot_dialog=1`,
   after repeated attempts without a success marker, automatic start stops and the chooser only asks.
6. A launch that comes back with `HANDOFF-ABORTED-CPU1-NOT-PARKED` is repeated, up to `launch_retries` times (default 2,
   `0` turns it off). With that result the loader backed out before it switched anything: its thread on CPU1 did not park
   in the time CPU0 waits for it (seen on a phone twice, 2026-12-19 and 2026-12-20, both with the loader and the chooser
   from before the repeat existed). The repeat uses the same watchdog period, the same
   export and the dry run that passed with it, and runs everything after the dry run again: the card marker (the same
   nonce, because it is the same attempt), waking the screen, `watchdog -d 4`, reading the card, the sha256 comparison
   of the bundle and `handoff-loader`, and in the loader its last look at the TrustZone counter and the time left. It
   is not made when the time left in the period, by the loader's own figure less the seconds since, is below
   `launch_min_left` plus the few seconds those steps take; the flow then stops as it does for any other loader
   failure. The failure count is raised once when the Android path begins and is not raised again. After each such
   launch one thread list of the phone (`pidin`) is saved to `state/pidin-not-parked.txt` (overwritten, root-only): it
   shows what else wanted the processor cores. *On one phone (2026-12-20) this chooser, with `launch_retries` at its
   default, ran rehearsals and three handoffs, with two releases; none of them backed out, so the repeat itself has
   run in host tests only.* After the second back-out seen on a phone, with the earlier chooser, BB10 showed the notice
   "A handoff self-test failed" and the `go` process, started over SSH, stayed: a new request was answered "already
   running" until BB10 was restarted. A stopped run shows its notice and keeps `state/run.pid` for up to 300 s or until
   OK is pressed, and that code is the same in this chooser; why the process stayed longer was not found, so it is not
   known whether this chooser can still be left in that state. A restart of BB10
   ended it.
   `loader_prio` (default `0`: off) passes `--prio` to the loader for the dry run and the launch
   ([`bb10/loader/README.md`](../loader/README.md)). *Not run on a phone.*

## The chooser dialog at boot (`boot_dialog=1`)

Off by default. To turn it on: the app -> Settings -> "Chooser at boot", or from a BB10 root shell

    sh /var/addons/bb2droid/data/boot-chooser.sh set boot_dialog 1

and `set boot_dialog 0` to turn it off again. The change counts from the next BB10 boot.

With the dialog on, each BB10 boot shows "Stay on BB10" and "Start Android". These settings apply only then:

| Setting | Meaning |
|---|---|
| `auto` | `0` (default): the dialog asks and BB10 stays after `ask_timeout`. `1`: after `countdown` seconds the `default` is taken |
| `default` | `android` or `bbos`: what the countdown ends in |
| `countdown` | Seconds of the countdown |
| `skip_key` | Held while BB10 comes up or during the dialog: stay on BB10 |
| `max_fails`, `quick_fail_s` | When automatic start stops and the dialog only asks |
| `unlock_wait_s`, `ask_timeout` | How long a locked phone is waited for, and how long the asking dialog stays |
| `boot_app` | Make the choice on the app's screen instead of the dialog |

With `boot_dialog=0` none of them does anything at boot. Two things still apply to a start from the app or `go`:
`skip_key` held for 2 s cancels the wait before the switch, and `min_battery` refuses a start from the app. The failure
count is still kept (a start raises it, Android's success marker resets it at the next BB10 boot) and the app shows it.

A phone that was installed while the dialog was the default has `boot_dialog=1` in its settings file, and an update
does not change that file: it keeps the dialog until `set boot_dialog 0` is run or the app's switch is turned off.

`/var/rootdata` is world-writable on a stock phone. The watchdog state is exported only if nobody else could swap the
run folder `/var/rootdata/bb2droid` (parent not writable by others, or sticky bit set); otherwise the flow stops and `status` reports it.

## What is installed where

All add-on folders are `0700` root. Nothing trusted is kept under `/var/rootdata`.

| Path | Content |
|---|---|
| `/var/addons/bb2droid/data/` | `boot-chooser.sh`, `sha256-file`, `handoff-loader`, `pmem-object`, `tzwdt-state`, `physmem-read`, `emmc-map` and `emmc-update` (only with `storage=emmc`), `sums` (expected sha256, written only by the installer), `trusted`, `trusted.full` |
| `/var/addons/bb2droid/init/` | `start.sh` |
| `/var/addons/bb2droid/state/` | `settings`, `boot.bundle`, `marker.key`, `app`, `fails`, `attempt`, `attempt.prev`, `last`, `history`, `boot.log`, `steps.log`, `handoff.log`, `tzwdt.txt`, `out.*`, `disable`, `cancel`, `run.pid`, `serve.pid`, `flow.cur`, `app.fg`, `choose.on`, `choice`; with `storage=emmc` also `emmc.map`, `emmc.check`, `emmc.map.now`, `marker.seen`, `update.go` |
| `/var/addons/bb2droid/update/` | An [update left by Android](#an-update-left-by-android), from the moment it is taken until the new release has started fine: `state`, `plan`, the worker, copies of the tools, and `old/` with the files of the release before |
| `/var/addons/bb2droid/stage/` | Upload area of the installer; deleted when the installation ends |
| `/pps/services/bb2droid/` | `request` (root:<app gid> `0620`) and `status` (root:<app gid> `0640`), created without persistence by `serve` at every boot |
| `/var/rootdata/bb2droid/chooser-tzwdt.txt` | Output of `tzwdt-state export` (the only folder `tzwdt-state` accepts); copied to `state/tzwdt.txt` and deleted at once |
| `/var/rootdata/bb2droid-install/bc.<pid>.bar` | The app package while the BB10 installer reads it; deleted afterwards. The path is kept short (at most 47 characters): the stock installer gave no result for a 61-character path |
| `/pps/system/installer/upd/current/job.boot-chooser.bar` | The install or uninstall job for the stock installer service (`device-install.sh app`, `app-remove`, `device-remove.sh`). Written in one go and mode 0666 from the moment it exists (umask 000): the service takes a job up when it appears, and on a Classic a job that was 0600 at first and chmodded right after got no answer. Deleted once answered |
| `/var/rootdata/bb2droid-autostart-hook.count` | The [autostart hook](../autostart-hook/)'s start count. Written by the hook; only deleted here (`hook-confirm`, the launch, `reset`), never written or trusted |
| SD card, partition 1 | Marker files `B2DTRY.TXT` (written), `B2DOK.TXT`, `B2DNEXT.TXT` (read and deleted). Only with `storage=sd` |
| `/var/bb2droid/emmc/` | With `storage=emmc`: `system.img`, `vendor.img`, `userdata.img`, `firmware.img` and `marker.img`, placed by the installer. Only mapped here (`emmc-map map`) and `marker.img` only read; an update left by Android writes `system.img`, `vendor.img` and one line of `marker.img` |

The executables listed in `data/trusted` are registered with `pathtrust` by `btool` at every boot. The boot areas, OS
slots, `qcnv` and the eMMC are never written, and no stock file is modified.

## Internal storage (`storage=emmc`)

The installer writes `storage=emmc` into `state/settings` when Android's images are files in BB10's data partition
instead of partitions of a microSD card ([docs/emmc-install.md](../../docs/emmc-install.md)). `storage=sd`, or no
`storage=` line, is the card. Any other value stops the flow in the preflight, before anything is changed.

The kernel reaches the image files through an extent map baked into the boot bundle's ramdisk. `state/emmc.map` (0600
root) holds the same map; `data/sums` has `emmc.map=<sha256>:<size>` and `emmc-map=<sha256>:<size>` for the
[map tool](../emmc-map/). QNX6 should never move the files, but that is not relied on. The full check is:

1. `emmc-map` and `state/emmc.map` against their sha256 in `data/sums` (as for the other tools), `emmc-map` trusted;
2. the files the installed map lists exist in `/var/bb2droid/emmc/`: the four image files, and `marker.img` when the
   installation has the marker file (a map that lists anything else is refused);
3. `emmc-map --offset 2883584 map system.img vendor.img userdata.img firmware.img [marker.img]` (full paths, in this order) exits 0,
   its last line is `EMMCMAP RESULT rc=0 ...`, and the lines strictly between its only `MAP BEGIN` and `MAP END` are byte
   for byte `state/emmc.map` (their sha256 and size against `emmc.map=` in `data/sums`). `map` reads only file-system
   metadata and never writes to a device; the image contents are not read again.

It runs in the preflight (boot, `go`, the app's Start Android) and in the recheck right before the launch, after the
PMIC watchdog pause and right before `handoff-loader handoff` (with `armed=0`, at the rehearsal's end instead). At boot
(fork) steps 1 and 2 are checked at the chooser's first line and the map of step 3 is then made in the background, so
that the dialog does not wait for it (7 to 18 s on a phone, [docs/boot-time.md](../../docs/boot-time.md)): the
preflight takes its verdict when it is done by then, otherwise the flow takes it after a choice of Android and before
any step towards it, with the same 30 s limit counted from the start. The
rechecks before the check and the dry run compare only the sha256 values of `emmc-map` and `state/emmc.map`: neither
step writes to the eMMC, and each full map took about 10 s. A failure stops the flow
and the app and `status` show the reason:

| Reason (log, `last`, `status`) | Cause and what to do (dialog, app) |
|---|---|
| `internal storage changed: the map from emmc-map differs from state/emmc.map from line <n> on; ...` | The map of Android's files on the internal storage changed. Run the installer again from the computer. |
| `internal storage: ...` (a file missing, a sha256 that differs, not trusted, emmc-map failed or printed no map) | Android's files on the internal storage failed their check. Run the installer again from the computer. |
| `storage setting is not sd or emmc (storage=<value>)` | The storage setting is not valid. Run the installer again from the computer. |

After a mismatch the new map is kept in `state/emmc.map.now` and the tool's output in `state/out.emmc-map`. Each full
check writes its verdict (`ok`, `changed`, `failed`) with the installed map's sums value to `state/emmc.check`.

There is no card in this mode: no card markers are read or written and the card is not read before the launch. With the
marker file, Android's markers come from `marker.img` instead
([Markers on the internal storage](#markers-on-the-internal-storage)). Without it (an installation made before it existed)
nothing marks a success: the failure count goes back to 0 only with Reset in the app or `boot-chooser.sh ok`, and the next
`install` of the installer adds the file.

`status` prints `storage:` and `map:` (the full check, unless a flow is running) instead of the card. The app's info line
gets `card=none` (the current app shows it as "not found") and `;storage=emmc;map=<state>` at the end, which the app
ignores. `map` is `missing` (a file of the installation is not there), `changed`, `ok` or `failed` (the last full check's
verdict, if it was made for the map installed now) or `unchecked`; serve runs nothing for it. `missing` and `changed`
make the app not ready, with the cause above. With `storage=sd` the info line is as before.

## Card markers

Only with `storage=sd`.

`K` is the content of `state/marker.key` (64 hex digits). A token is `sha256("<K>:<purpose>:<nonce>")`; the nonce is
new for every attempt and is written to the card as `B2DTRY.TXT` (`b2dtry v1 n=<nonce>`) just before the launch.

- `B2DOK.TXT`: `b2dok v1 n=<nonce> t=<sha256(K:ok:nonce)>`, written by Android after a successful boot. It resets the
  failure count.
- `B2DNEXT.TXT`: `bbos`, or `android n=<nonce> t=<sha256(K:next-android:nonce)>`. It chooses the system for the next
  BB10 boot; the `android` form is accepted once.

The card's first partition is writable by BB10 apps, which is why a marker without a valid token is ignored (except
`bbos`, which can only keep the phone on BB10).

Android's side of `B2DOK.TXT` is in upstream's 12L device tree (`devices/classic/android/device/`, `q20-boot.sh boot-ok`
and the two actions of `init.classic.rc` that run it once Android has booted). It mounts the first partition for that
moment only, reads the nonce from `B2DTRY.TXT`, writes `B2DOK.TXT` and nothing else, and does nothing at all unless
Android has the key: one line of 64 hex digits in `/data/vendor/q20-marker/marker.key`, owner root, mode `0600`
(the folder exists after the first boot). The file is in `/data`, so no image holds it.

How the key gets there ([#3](https://github.com/meowingwhitey/bb2droid/issues/3)): the installer makes
`state/marker.key` on the phone, and its `wifi-bt` step has the phone copy the key into the last slot of the card's
firmware area (MiB 1 to 3 of the card, outside every partition; `installer/phone/firmware.sh` has the format). The
key does not pass through the computer and is in no record line or log. At every boot, once `/data` is the card's
partition, `q20-boot.sh marker-key-import` reads the slot and writes Android's file when it is missing or holds
something else, so the key is also back after a reset of Android's data. It reports `vendor.q20.marker_key`
(`placed`, `kept`, or the reason nothing was taken) and one `q20-marker-key:` line in the kernel log. An installation
made before the slot existed gets it when `bb2droid install` is run again: only the firmware area is written. A
development installation made with this folder's `install.sh` has no firmware area and no slot; there the key still
has to be put into Android's file by hand, without passing through a command line or a log that is kept. Without the
key in Android the failure count is not reset and automatic start stops after `max_fails` starts. The copy on the card
can be read by whoever reads the card in another device ([docs/security.md](../../docs/security.md)). Android does not
write `B2DNEXT.TXT`. **The copy of the key into the area and into Android has been seen on upstream's phone** (after an
update of an existing installation the first start reported `vendor.q20.marker_key=placed` and
`vendor.q20.boot_ok=written`, under enforcing); before that the marker was written on upstream's phone once with the
key put there by hand (2026-12-18). None of this has run on this fork's phone.
The fork's Android 11 tree does not write `B2DOK.TXT`: on the card the failure count is reset only with Reset in the
app or `boot-chooser.sh ok`. With `storage=emmc` it writes the markers of `marker.img` (next section).

## Markers on the internal storage

Only with `storage=emmc`, when the installed map lists `marker.img` (installations from 2026-12-11 on).

`/var/bb2droid/emmc/marker.img` is 1 MiB, made and mapped by the installer like the image files and listed in the map, so
it is in the boot bundle's ramdisk too. [q20-emmc-init](../../android/emmc-init/) lets its extents through the kernel's
write fence, like those of userdata, and maps it as the writable device-mapper device `marker`. Each line below starts a
512-byte sector, with zero bytes after it:

| Sector | Line | Written by |
|---|---|---|
| 0 | `bb2droid-marker 1`, then `key <K>` (K = `state/marker.key`) | the installer, on the phone (`installer/phone/emmc.sh marker write`) |
| 1 | `b2dok v1 n=<nonce> t=<sha256(K:ok:nonce)>` | Android, once `sys.boot_completed=1` has held for 60 s without a restart of system_server, and before "Restart to BB10" when that start has none yet |
| 2 | `b2dnext v1 bbos n=<nonce> t=<sha256(K:next-bbos:nonce)>` | Android's "Restart to BB10" in the power menu, before the restart |
| 2 | `b2dnext v1 off up=<s> n=<nonce> t=<sha256(K:next-off:<s>:nonce)>` | Android when it shuts down (power menu, empty battery, high temperature), `<s>` seconds after Linux started |
| 2 | `b2dnext v1 update up=<s> plan=<sha256> len=<bytes> n=<nonce> t=<sha256(K:next-update:<s>:<plan>:<len>:nonce)>` | Android's updater, right before the restart |
| 3 | `b2dhave v1 release=<id> flavour=<flavour> update=<0 or 1> last=<none, ok or undone>` | BB10 (`installer/phone/emmc.sh marker have`), at the end of an installation and of an update: Android's images do not say which release they are. Only information, so without a token |
| 64 and on | the plan of the update that sector 2 names ([`bb10/emmc-update`](../emmc-update/README.md)) | Android's updater |

Android makes a new nonce for every marker (`q20-boot.sh marker` of the Android 11 device tree). At the next start of
BB10 the boot flow reads both:

- the started-fine marker counts as success when the previous attempt reached the launch: the failure count goes to 0, so
  automatic start (`auto=1`) keeps going after `max_fails` starts;
- the next-boot marker keeps that start on BB10: no chooser, a toast, `last` says `bbos: chosen in Android (Restart to BB10
  in Android, marker on the internal storage)`. A plain restart in Android leaves no such marker, so with `auto=1` Android
  comes back after the countdown;
- a power-off request in the same sector has BB10 turn the phone off ([Power off in Android](#power-off-in-android));
- an update request there has BB10 put a newer Android in place ([An update left by Android](#an-update-left-by-android)).

The chooser itself never writes `marker.img`. Each marker is used once: its nonce goes to `state/marker.seen` (`ok=`, `next=`), and
a marker whose nonce is recorded there is an old one ("already used" in the log). A marker without a valid token is ignored
and its nonce recorded. Writing nothing keeps the file's place on the eMMC and its contents as the installer left them, and
nothing has to reach the eMMC before a handoff. Only root on BB10 can write the file (`/var/bb2droid` is `0700` root), and on
Android only root through the device, so the token mainly keeps a marker made without the key from counting.

`status` prints the marker key's state and one line: the header against `state/marker.key`, and each marker as `none`,
`new` (not used yet), `old` or `bad (<reason>)`. `go` judges the previous attempt the same way but leaves the next-boot
marker for the boot flow. Host tests S80 to S87.

## Power off in Android

Only with `storage=emmc` and the marker file. Linux cannot switch the Classic off: the kernel's power off is a reset, and
BB10 starts. So Android leaves a power-off request when it shuts down (init's `shutdown` trigger; a restart leaves none),
and the boot flow of the start that follows has BB10 turn the phone off. That is about four minutes after the reset, when
AutoRoot's chain has started the chooser. `boot_dialog`, `auto` and the lock screen make no difference.

1. A dialog says "Android was turned off. The phone turns off in 10 s." and offers "Keep it on" and "Turn off now". The
   first button, the back key, `skip_key`, `cancel` and the off file keep BB10 running. When the dialog cannot be shown the
   phone is turned off all the same once the time is over. A dialog that goes away because the phone got locked does not
   count as an answer.
2. With a cable plugged in (`ChargerInfo` in `/pps/services/BattMgr/status`) the phone would start again right after it is
   off, and go on to Android with `auto=1`. So the dialog says that it turns off when the cable is unplugged, offers only
   "Keep it on", and waits for as long as it takes. The countdown starts when the cable has been out for 3 s, and plugging it
   in again stops it. The back key closes this dialog without keeping the phone on; the countdown still comes.
3. `last` and `history` get `off: Android was turned off, BB10 turns the phone off`, and one `shutdown` command with
   `shutdownType` 1 goes to the service that [`restart`](#restarting-bb10) uses.
4. When BB10 still runs 120 s later the flow says so and ends on BB10.

A phone that is off starts when a cable is plugged in (seen with a USB cable), and with `auto=1` ends in Android. So it
cannot be charged while off.

A request counts once, with a valid token, and only when

- its nonce reads back from `state/marker.seen`: a file system that takes no writes must not leave a phone that turns itself
  off at every start;
- this start of BB10 follows a launch of Android (the `attempt` record);
- Android was turned off at most 15 minutes ago. BB10 can go off before the chooser reads the request (an empty battery),
  and the phone would then turn itself off when it is next switched on. The age is by BB10's clock alone: now, less the time
  of the launch, less Android's uptime from the request. Without a usable time the request counts.

With the [autostart hook](../autostart-hook/README.md#boot-loop-failsafe) there is a third guard: such a start does not
delete the hook's start count, so after three of them in a row the hook would no longer start the chain.

Android clears a request it finds at its own start. The chooser of 0.3.6 and earlier takes the line for one of a wrong
format and goes on as usual. Host tests S85 to S87d, and `Marker` in `android/hosttest` for Android's side.

On the phone on 2026-12-24, with a USB cable plugged in, the whole round in two halves that overlap (a request made by hand
up to the phone that is off; Android's own power-off up to the wait for the cable):

| Tried | Seen |
|---|---|
| Android's power-off (`svc power shutdown`, what the power menu does) | init's `shutdown` trigger ran the script, and the request was in `marker.img` with a valid token; none for a restart; cleared by the check at Android's start |
| The start of BB10 that followed | "power-off request: Android was turned off 217 s ago", the attempt before as `android-ok`, then the wait for the cable. From Android's reset to the chooser about 3 min 50 s |
| The cable unplugged | BB10 went down 11 s later (3 s and the countdown), and the phone stayed off for the 13 minutes it was left alone |
| The cable plugged in again | the phone started by itself, took the request for a used one, and Android was up 4 min 30 s after the cable |
| `cancel` during the wait | "The phone stays on, with BB10." |
| `shutdownType` 1 with the cable plugged in | BB10 down in about 20 s, the bootloader 4 s later, BB10 running again 40 s after that: the reason for the wait |

*Not yet seen on a phone:* a start of BB10 without a cable (the countdown at once), the buttons of the dialogs, a wall
charger. `ChargerInfo` was read as `PLUGGED` (full battery) and `NONE`; `CHARGING` and `BAD` are from `bps/battery.h`.

## An update left by Android

Only with `storage=emmc` and an installation that has `data/emmc-update`. Android prepares a newer release in its own user
data, leaves the plan in `marker.img` with a request in sector 2, and restarts. The whole way is in
[docs/update-from-android.md](../../docs/update-from-android.md); this is the chooser's part. It comes after the power-off
request and before the dialog, whatever `boot_dialog` and `auto` say.

1. A request counts once, with a valid token. `emmc-update`, checked and trusted like the other tools, copies the plan
   into `update/` if it has the SHA-256 of the request, and takes the worker (`common.sh`, `update.sh`) out of the new
   release. Copies of the installed tools and of the map go there too: the installed ones are replaced during the work.
2. With less than 20 % battery and no charger the flow waits for one.
3. The worker runs for an hour at most, with a dialog that shows its steps. "Hide" and the back key only close the dialog.
   When it went away because the phone got locked it is shown again after the unlock.
4. Then the flow hands over to the boot chooser that was just installed (`exec`), and that one goes on with the same
   start, to Android. When the phone was unlocked as the work began, a lock screen that came up meanwhile does not stop
   it (as with `locked_ok=1`); a phone that was locked from the start waits for the unlock.

`update/state` says how far it is. In the states `write`, `place`, `undo-write` and `undo-place` neither release is whole:
no way leads to Android then, not the boot flow, not `go`, not the app, and the next start of BB10 goes on with the work.
An update that fails after something was changed is taken back at once; one that fails before is dropped, with a notice,
and Android starts as it was. `trial` lasts until Android's started-fine marker. When BB10 comes back from the first start
without it, the flow starts Android once more by itself, also with `boot_dialog=0` and also when that start failed early;
the countdown is there to stop it. After two starts without the marker the flow asks whether to put the release before
back; it waits for an unlock first (`unlock_wait_s`), and does it without an answer after 60 s.

A chooser without this (0.3.6 and earlier) takes the request for a marker of a wrong format and goes on as usual, and
Android offers no update there: sector 3 is missing. Host tests S88 to S94, and `AndroidUpdate` in `installer/hosttest`
for the worker.

## Verifying unattended start on a phone

Automatic start needs the chooser dialog at boot (`boot_dialog=1`, above) and `auto=1`. Both are off after installation,
and automatic start has not been proven end to end
([#4](https://github.com/meowingwhitey/bb2droid/issues/4)). The host test plays the sequence below against the fake
phone tree (scenarios S53 and S53b); this is the same sequence on a phone. `C` stands for
`sh /var/addons/bb2droid/data/boot-chooser.sh` in a BB10 root shell.

Before: a real start from the app has succeeded with this installation (`armed=1`), Android holds the marker key
("Card markers" above), and the phone has no device password: while BB10 reports itself locked the chooser waits for
the unlock, which is a touch. If a phone without a password is reported locked after boot as well, the log says
`locked (...): waiting`, and that is a result for the issue.

1. `C set boot_dialog 1`, `C set default android`, `C set auto 1`, `C reset`, then `C status`: `fails=0`, the card and the marker key are
   reported present.
2. Restart the phone and touch nothing. BB10 boots, the chooser counts down and Android starts. In Android, once the
   launcher is up, `getprop vendor.q20.marker_key` says `placed` or `kept` and `getprop vendor.q20.boot_ok` says
   `written` (any other value names the reason; the values are listed in `q20-boot.sh`), and the kernel log has one
   `q20-marker-key:` and one `q20-boot-ok:` line.
3. Restart Android (this returns to BB10) and touch nothing; Android starts again. Do this until Android has started
   three times in a row.
4. Restart Android once more and hold Volume Down while BB10 comes up, until the toast says the start was skipped.
   The phone stays on BB10.
5. `C log 400`. Each of the three later boots has `previous attempt: android-ok (card marker, token verified)` and
   `fails=0`, the three starts have `choice: android (how=timeout`, and the last boot has `the skip key is held down`.
   `unconfirmed`, `quick-fail` or `card B2DOK.TXT rejected: <reason>` in place of `android-ok` means Android's marker
   did not arrive or was not accepted.

Attach the log to the issue. The chooser copies no serial number into it (of the reset information only the cause
codes), but read it before attaching and replace anything that identifies the phone, as `CONTRIBUTING.md` describes.
To stop a phone that starts Android at every boot: Volume Down during the countdown, then `C set boot_dialog 0` (or
`C set auto 0` to keep the dialog and only be asked).

The defaults in `settings.example` are `boot_dialog=0` and `auto=0`.

## Turning off and removal

- Off: `boot-chooser.sh disable` creates `state/disable`, reduces `data/trusted` to `boot-chooser.sh` alone and stops `serve`.
  From the next boot on neither `boot` nor `serve` runs; only `hook-confirm` does.
  `boot-chooser.sh enable` reverses it; tools that were not registered in the current boot work again after a reboot.
- Ending `serve` (fork). A shell of BB10 that ends by SIGTERM passes the signal on to its whole process group, and `start.sh`
  starts `hook-confirm`, `serve` and `boot` in one group. *Seen on a phone (2026-12-24): the app channel was restarted while
  an update of Android was being put in place, and the boot flow and the worker ended in the same second.* So `serve` has a
  trap for the signal and ends alone (tried on the phone: with the trap the neighbours stayed, without it they were gone),
  and `device-install.sh` does not restart it when the update flow runs the script: Android starts next, and the next start
  of BB10 brings the new one. The shells of a computer do not pass the signal on. S40b therefore looks at the exit status, and
  `AndroidUpdate.test_the_app_channel_keeps_running` in `installer/hosttest` plays what BB10 does.
- `device-remove.sh` (fed to a root shell on the phone) cancels a running flow, stops `serve`, uninstalls the app
  through the BB10 installer, deletes `/pps/services/bb2droid`, turns the PMIC watchdog back on if it was left off, and
  deletes `data/`, `init/` and `stage/`. `state/` (settings, logs, bundle, key) is kept unless the argument `all` is
  given, which deletes all of `/var/addons/bb2droid`.
- Trust registrations live in kernel memory and disappear at the next reboot.

## `go` over SSH

`go` started from a root shell (by hand or from a computer) ends with a toast instead of a notice that waits for OK. The
result is in `boot.log` and `state/last`. The process and its flow lock end within seconds of the result, so a computer can
start the next run at once, for example `set armed 1` and an armed `go` right after a rehearsal passed. The boot flow and the
app keep their notices as before. Host tests S76 and S76b.

`boot-chooser.sh cancel` also ends the wait of any flow's final notice, and takes the cancel file with it. With no flow running
it leaves no file. A file from before is deleted when the next flow starts, so it never stops that flow (S78 to S78c).

## Restarting BB10

```sh
sh /var/addons/bb2droid/data/boot-chooser.sh restart
```

This asks BB10 for a clean restart, the same one the power menu's Restart does. It writes one `shutdown` command (`reason`,
`shutdownType` 0 = reboot) to coreServices2's shutdown service, `/pps/services/power/shutdown/control`. That service runs
`/base/scripts/shutdown.sh`. The value 1 powers the phone off ([Power off in Android](#power-off-in-android) sends it), and 2
is a warm restart (both read from coreServices2).
While an Android flow runs the command is refused, since the PMIC watchdog may be paused. Cancel the flow first. After
the restart, AutoRoot's root chain comes back 2 min 20 s to 2 min 40 s after BB10's boot time, and then the boot flow
starts. With `devmode_on=1` Development Mode is then on again, but `blackberry-connect` must be run again on the computer.
Host test S77. Read from the phone's binaries; not yet run on a phone.

## Settings for test phones

These settings are off by default. They lower the phone's protections so that a computer can restart the phone and get back in
without anyone touching it. Turn them on only on a test phone that holds no personal data. You change them from a root shell
(`sh /var/addons/bb2droid/data/boot-chooser.sh set <key> 1`), never from the app. Each one stands alone.

- `locked_ok=1`: the boot flow does not wait for the unlock. Its automatic start goes on behind the lock screen, and a lock
  that comes during the countdown does not stop it. An unknown lock state still never starts Android by itself. `go` over
  SSH never looked at the lock and is unchanged. The app's Start Android is still refused while the phone is locked.

  Why the lock stops the flow by default: upstream's history (imported in one commit) and its issues give no reason of their
  own, so the reasons below come from the code and its comments. First, a phone in someone else's hands must not be
  switchable to Android from its lock screen. A `dev` image has no Android lock screen after installation and a root shell on
  the USB serial port ([docs/security.md](../../docs/security.md)). Second, a countdown on a locked phone may have nobody
  watching it, and the person who walked away cannot see the dialog or hold the key that stops it. Upstream also notes
  ([#10](https://github.com/meowingwhitey/bb2droid/issues/10)) that on a phone with a passcode the root chain starts only
  after the first unlock. In that case this setting changes nothing at boot.

  The handover needs a lit screen: the panel register `0x00801614` must read `0x3`. With the panel off, Android's picture
  stays dark ([docs/status.md](../../docs/status.md)). The wake that comes before the switch also lights the panel on the lock
  screen, but that is not yet checked on a phone. The lock screen may turn the screen off sooner than BB10's screen timeout,
  and the recheck after the wake takes several seconds (with `storage=emmc`, a new map). So with `locked_ok=1` the panel is
  read once more right before the switch, and the screen is woken up to three times. If the panel stays off, the switch is
  stopped and BB10 stays on. Host tests S74 to S74f.
- `devmode_on=1`: Development Mode comes back on at every boot, right after the boot flow's first lines. BB10 switches it
  off at each restart, and before this someone had to switch it on again in Settings. The switch belongs to coreServices2's
  devmode service (`/base/lib/dll/csdevmode.so`). It serves the PPS object `/pps/system/development/control`, which is
  owned by root (`0660` plus ACLs). Its `enable` command takes no parameters, and the state shows in
  `/pps/system/development/devmode` (`dev_mode_enabled`). Settings asks for the device password before it sends that
  command, but the service itself does not, so the boot flow sends `msg::enable` as root without the password. Then
  `qconnDoor` opens SSH on the USB network as it does after the Settings switch, and the service's own 10-day timer runs.
  `blackberry-connect` on the computer still needs the device password to send its SSH key. A command that does not take
  effect within 5 s is only logged. The boot flow runs only when the chooser is on, so after `disable` Development Mode
  stays off at the next boot. An installation that was cut short leaves the off file as well (`state=installing` in the
  manifest), and the installer has to come in once more: then `start.sh` runs `boot-chooser.sh devmode`, which does this
  one step and nothing else. Host tests S75 to S75f, and `hosttest/start-test.sh`. Mechanism read from the phone's
  binaries on a Classic with 10.3.3.3216. It runs on one phone at every start; after an installation that was cut short it
  was missing there on 2026-12-24, and the correction is host-tested only.

## Build

```sh
bb10/boot-chooser/build.sh        # out/sha256-file, out/sha256-file.sha256
```

Inputs, from the git-ignored `local/` folder at the repository root: the BB10 NDK target sysroot
(`local/bb10-sysroot`, override `BB2DROID_BB10_SYSROOT`), the Android NDK r23c (`local/android-ndk-r23c`, override
`BB2DROID_NDK_BIN` with the toolchain's `bin` folder) and the Docker image `bb2droid-bb10-build` (built once with `docker build -t bb2droid-bb10-build bb10/common`) (override
`BB2DROID_BB10_IMAGE`). The build is reproducible: the same inputs give the same file.

`install.sh` takes `handoff-loader`, `pmem-object`, `tzwdt-state` and `physmem-read` (and `emmc-map` and `emmc-update` when
they are built) from the `out/` folders of
[`loader`](../loader/), [`preserved-memory`](../preserved-memory/), [`tz-watchdog-state`](../tz-watchdog-state/) and
[`physmem-read`](../physmem-read/). It needs `BB2DROID_SSH` (a helper that runs a command in the phone's root shell) and
`BB2DROID_MARKER_KEY` (path of the secret marker key file). Every uploaded file is compared by `cksum` after the
transfer, and the phone side compares each one with the sha256 that the host computed before it places the file.
A newly installed tool build has not run on that phone before: keep `armed=0` until a rehearsal with it has passed.

## Test

```sh
sh bb10/boot-chooser/host-test.sh
```

No phone is involved. It needs a C compiler, Docker and network access (the `alpine` container installs
`loksh`, `mksh` and `procps`). It runs:

- `hosttest/sum-test.sh`: `sha256-file.c` built for the host, compared with `shasum -a 256`;
- `hosttest/install-test.sh`: `device-install.sh` with the phone's paths inside the container, once per shell (its stand-in
  for the stock installer service answers a job object only when it was 0666 from the moment it existed);
- `hosttest/start-test.sh`: `start.sh` with the phone's paths inside the container and a stand-in `boot-chooser.sh`,
  once per shell: what it starts with the chooser on, turned off, with folders that are not root-only;
- `hosttest/run.sh`: a syntax check of the scripts, then `boot-chooser.sh` in a fake phone tree (dialogs, PPS objects, tools, card and clock are stand-ins),
  once per shell. S60 to S67 and S69 cover `storage=emmc` with an `emmc-map` stand-in that prints a canned map: a rehearsal and a
  launch, a changed map in the preflight and right before the launch, the tool failing, a missing image file, sums that
  differ, `storage=sd` written out, an unknown value, `status` and the app's info line; S69 a boot map that is not done
  when the dialog comes (unchanged, changed, BB10 chosen, longer than 30 s, `boot_dialog=0`). S74 to S74f cover `locked_ok`,
  S75 to S75e `devmode_on`, S76 and S76b the end of `go` over SSH, S77 `restart`, S78 to S78c `cancel` and the final notice,
  S80 to S84 the markers on the internal storage (five files mapped, the started-fine marker, used once, forged ones refused,
  the next-boot marker, a missing `marker.img`, `status` and the app's info line), S85 to S85f the power-off request (turned off,
  kept on, requests that do not count), S86 to S87d the same with a cable plugged in and with a dialog that goes away.
  S88 to S94 cover an update left by Android, with a stand-in for the worker: put in place and confirmed, never started fine,
  cut short, failed before and after something was changed, not taken, the lock screen, the dialog's buttons, a low battery.
  S95 to S95d cover the USB request before the launch: without a cable, taken back after a rehearsal, with a cable, no answer, no device. The success marker of scenario S52 is written by
  Android's own helper of the 12L tree (`q20-boot.sh boot-ok`, run under `mksh` on the fake card).

Success is `FAIL=0` on every summary line and exit code 0. `SHELLS=ksh ONLY="S40 S42" SHOW=1` narrows the run and
prints the captured output.
