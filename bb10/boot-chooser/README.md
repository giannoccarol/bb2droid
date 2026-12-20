<!--
SPDX-License-Identifier: Apache-2.0
Copyright The bb2droid Authors
-->

# Boot chooser

The BB10-side service that hands the phone over from BB10 to Android. By default BB10 simply boots: no dialog, no
countdown, and nothing starts Android at boot. Android is started from the [boot chooser app](../boot-chooser-app/)
(Start Android) or with `boot-chooser.sh go` from a root shell. A chooser at every BB10 boot (a BB10 system dialog
with a default and a countdown) is an option, `boot_dialog=1`; see "The chooser dialog at boot" below. That BB10 boots
quietly by default has been seen on a phone (2026-12-17) and is covered by the host test. With the setting
`go_confirm=system` (default `app`) a start from the app is confirmed once more on a BB10 system dialog; one start of
Android that way has worked on a phone (2026-12-20).

When Android is started, the service runs the handoff procedure on the phone itself: it verifies the tools and the boot bundle, runs the loader's self-tests,
reserves the preserved memory, waits for the TrustZone watchdog to be petted, exports the watchdog state, does a dry
run, pauses the PMIC watchdog and starts the loader. It also serves the [boot chooser app](../boot-chooser-app/), which
sends requests and shows progress.

Until the setting `armed=1` is made, every run is a rehearsal: all steps up to the launch, then everything is undone
and BB10 stays on.

## Files

| File | On the phone | Purpose |
|---|---|---|
| `boot-chooser.sh` | `/var/addons/bb2droid/data/boot-chooser.sh` | The chooser. `boot` (flow at boot), `serve` (request loop for the app), `hook-confirm` (the autostart hook's failsafe), and commands used by hand (`status`, `probe`, `dialog-test`, `wait-test`, `toast-test`, `wake-test`, `set`, `disable`, `enable`, `serve-restart`, `cancel`, `reset`, `ok`, `log`, `go`) |
| `sha256-file.c`, `build.sh` | `data/sha256-file` | SHA-256 tool (QNX has no `sha256sum`); used to verify tools, bundle and card marker tokens |
| `start.sh` | `/var/addons/bb2droid/init/start.sh` | Run as root at every boot by AutoRoot's `btool`. Checks folder permissions, starts `hook-confirm` detached, then, unless the off file is there, `serve` and `boot`; exits |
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
2. `boot` waits `settle_s`, judges the previous attempt (the `attempt` record and the card marker `B2DOK.TXT`: the
   failure count is reset or kept), and reads and deletes the card marker `B2DNEXT.TXT`. With `boot_dialog=0` (the
   default) it ends there and BB10 stays: no dialog, no wait for the unlock, no preflight, no tool is run, and neither
   `auto=1`, `default=android` nor a `B2DNEXT.TXT` that says `android` starts Android. `serve` keeps running for the
   app. The steps below start when the app sends its `go` request or `go` is run by hand (those check the lock, the
   battery, the tools, the bundle and the card themselves).
3. Only with `boot_dialog=1`: `boot` waits while the phone is locked (if the lock state is unknown it never proceeds
   automatically), then the preflight: sha256 of the tools and the bundle against `data/sums`, trust registration, the
   SD card's disk signature, battery level. Then the chooser. Staying on BB10 ends the flow.
4. Android: the failure count is raised and synced first; then `handoff-loader info` and self-tests, the two preserved-memory
   reservations, `handoff-loader --check handoff`, the wait for the TrustZone watchdog pet, `tzwdt-state export` (at the pet itself and again
   right after a failed try, six tries in all: the token check needs the buffer that TrustZone commands share before the next
   TrustZone command reuses it; a cancel is taken between tries),
   `handoff-loader --dry handoff`, waking the screen, `watchdog -d 4`, reading the card, and (only when `armed=1`) `handoff-loader handoff`
   with the boot bundle. The bundle and `handoff-loader` are compared against their sha256 again before the check, the dry run
   and the launch. Just before the launch the autostart hook's start count is deleted: BB10 got as far as a deliberate
   handover, so its start was a healthy one; whether Android then comes up is what the failure count is for.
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
| `/var/addons/bb2droid/data/` | `boot-chooser.sh`, `sha256-file`, `handoff-loader`, `pmem-object`, `tzwdt-state`, `physmem-read`, `sums` (expected sha256, written only by the installer), `trusted`, `trusted.full` |
| `/var/addons/bb2droid/init/` | `start.sh` |
| `/var/addons/bb2droid/state/` | `settings`, `boot.bundle`, `marker.key`, `app`, `fails`, `attempt`, `attempt.prev`, `last`, `history`, `boot.log`, `steps.log`, `handoff.log`, `tzwdt.txt`, `out.*`, `disable`, `cancel`, `run.pid`, `serve.pid`, `flow.cur`, `app.fg`, `choose.on`, `choice` |
| `/var/addons/bb2droid/stage/` | Upload area of the installer; deleted when the installation ends |
| `/pps/services/bb2droid/` | `request` (root:<app gid> `0620`) and `status` (root:<app gid> `0640`), created without persistence by `serve` at every boot |
| `/var/rootdata/bb2droid/chooser-tzwdt.txt` | Output of `tzwdt-state export` (the only folder `tzwdt-state` accepts); copied to `state/tzwdt.txt` and deleted at once |
| `/var/rootdata/bb2droid-install/bc.<pid>.bar` | The app package while the BB10 installer reads it; deleted afterwards. The path is kept short (at most 47 characters): the stock installer gave no result for a 61-character path |
| `/var/rootdata/bb2droid-autostart-hook.count` | The [autostart hook](../autostart-hook/)'s start count. Written by the hook; only deleted here (`hook-confirm`, the launch, `reset`), never written or trusted |
| SD card, partition 1 | Marker files `B2DTRY.TXT` (written), `B2DOK.TXT`, `B2DNEXT.TXT` (read and deleted) |

The executables listed in `data/trusted` are registered with `pathtrust` by `btool` at every boot. The boot areas, OS
slots, `qcnv` and the eMMC are never written, and no stock file is modified.

## Card markers

`K` is the content of `state/marker.key` (64 hex digits). A token is `sha256("<K>:<purpose>:<nonce>")`; the nonce is
new for every attempt and is written to the card as `B2DTRY.TXT` (`b2dtry v1 n=<nonce>`) just before the launch.

- `B2DOK.TXT`: `b2dok v1 n=<nonce> t=<sha256(K:ok:nonce)>`, written by Android after a successful boot. It resets the
  failure count.
- `B2DNEXT.TXT`: `bbos`, or `android n=<nonce> t=<sha256(K:next-android:nonce)>`. It chooses the system for the next
  BB10 boot; the `android` form is accepted once.

The card's first partition is writable by BB10 apps, which is why a marker without a valid token is ignored (except
`bbos`, which can only keep the phone on BB10).

Android's side of `B2DOK.TXT` is in the Android device tree (`devices/classic/android/device/`, `q20-boot.sh boot-ok`
and the two actions of `init.classic.rc` that run it once Android has booted). It mounts the first partition for that
moment only, reads the nonce from `B2DTRY.TXT`, writes `B2DOK.TXT` and nothing else, and does nothing at all unless
Android has the key: one line of 64 hex digits in `/data/vendor/q20-marker/marker.key`, owner root, mode `0600`.
The file is in `/data`, so no image holds it.

How the key gets there ([#3](https://github.com/meowingwhitey/bb2droid/issues/3)): the installer makes
`state/marker.key` on the phone, and its `wifi-bt` step has the phone copy the key into the last slot of the card's
firmware area (MiB 1 to 3 of the card, outside every partition; `installer/phone/firmware.sh` has the format). The
key does not pass through the computer and is in no record line or log. At every boot, once `/data` is the card's
partition, `q20-boot.sh marker-key-import` reads the slot and writes Android's file when it is missing or holds
something else, so the key is also back after a reset of Android's data. It reports `vendor.q20.marker_key`
(`placed`, `kept`, or the reason nothing was taken) and one `q20-marker-key:` line in the kernel log. An installation
made before the slot existed gets it when `bb2droid install` is run again: only the firmware area is written. A
development installation made with this folder's `install.sh` has no firmware area and no slot; there the key still
has to be put into Android's file by hand. Without the key in Android the failure count is not reset and automatic
start stops after `max_fails` starts. The copy on the card can be read by whoever reads the card in another device
([docs/security.md](../../docs/security.md)). Android does not write `B2DNEXT.TXT`. **The copy of the key into the
area and into Android has been seen on one phone** (after an update of an existing installation the first start
reported `vendor.q20.marker_key=placed` and `vendor.q20.boot_ok=written`, under enforcing); before that the marker
was written on a phone once with the key put there by hand (2026-12-18).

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
- `device-remove.sh` (fed to a root shell on the phone) cancels a running flow, stops `serve`, uninstalls the app
  through the BB10 installer, deletes `/pps/services/bb2droid`, turns the PMIC watchdog back on if it was left off, and
  deletes `data/`, `init/` and `stage/`. `state/` (settings, logs, bundle, key) is kept unless the argument `all` is
  given, which deletes all of `/var/addons/bb2droid`.
- Trust registrations live in kernel memory and disappear at the next reboot.

## Build

```sh
bb10/boot-chooser/build.sh        # out/sha256-file, out/sha256-file.sha256
```

Inputs, from the git-ignored `local/` folder at the repository root: the BB10 NDK target sysroot
(`local/bb10-sysroot`, override `BB2DROID_BB10_SYSROOT`), the Android NDK r23c (`local/android-ndk-r23c`, override
`BB2DROID_NDK_BIN` with the toolchain's `bin` folder) and the Docker image `bb2droid-bb10-build` (built once with `docker build -t bb2droid-bb10-build bb10/common`) (override
`BB2DROID_BB10_IMAGE`). The build is reproducible: the same inputs give the same file.

`install.sh` takes `handoff-loader`, `pmem-object`, `tzwdt-state` and `physmem-read` from the `out/` folders of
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
- `hosttest/install-test.sh`: `device-install.sh` with the phone's paths inside the container, once per shell;
- `hosttest/start-test.sh`: `start.sh` with the phone's paths inside the container and a stand-in `boot-chooser.sh`,
  once per shell: what it starts with the chooser on, turned off, with folders that are not root-only;
- `hosttest/run.sh`: a syntax check of the scripts, then `boot-chooser.sh` in a fake phone tree (dialogs, PPS objects, tools, card and clock are stand-ins),
  once per shell. The success marker of scenario S52 is written by Android's own helper (`q20-boot.sh boot-ok`, run
  under `mksh` on the fake card).

Success is `FAIL=0` on every summary line and exit code 0. `SHELLS=ksh ONLY="S40 S42" SHOW=1` narrows the run and
prints the captured output.
