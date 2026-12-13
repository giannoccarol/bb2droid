<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# From switching on to Android: where the time goes

Fork notes ([FORK.md](../FORK.md)), measured on a Classic SQC100-1 with BB10 10.3.3.3216 and the
installation on the internal storage ([emmc-install.md](emmc-install.md)), 2026-12-08.

## The steps, as measured

| Step | Time | Fixed by what |
|---|---|---|
| BB10 starts, then AutoRoot's chain starts the boot chooser | 3 min 19 s from BB10's boot time to the chooser's first line | the locked boot chain: only BB10 can start the phone, and BB10 also starts the modem |
| `settle_s` pause | 25 s (setting) | a window to turn the chooser off over SSH |
| Lock screen, preflight with the map check, dialog | 33 s, of which the map check about 10 s | the phone was locked for 6 s; `auto=0` waits for a choice |
| Loader check, preserved memory | about 25 s | |
| **Wait for the TrustZone watchdog's pet** | 0 to 480 s; 2 min 15 s plus a lost period of 8 min in the first real start | see below |
| Export, dry run, map check, screen, PMIC watchdog, switch | about 30 s | three map checks of about 10 s each; since 2026-12-09 the full map is made only in the preflight and right before the launch (the check and dry-run rechecks compare the sha256 values), about 20 s less |
| Android 11 to `sys.boot_completed` | 99 s | |

With the export at the pet (below) and `settle_s=10`, the next runs on the same phone: a rehearsal
took 2 min 9 s from `go` to its end (74 s of it the wait, the export at the first try, 3 s after the
pet); a real start took 2 min 24 s from `go` to the switch, and Android was at
`sys.boot_completed` 100 s later, with the launcher on the screen.

## The watchdog wait

BB10's daemon `bide-msm8x60` pets the TrustZone watchdog every 480 s. The loader takes the state
the next pets need from an export of `tzwdt-state`, and accepts it only when its token check says
`MATCH` (`loader-handoff.h`, "MATCH only"). That check compares the token computed from H and the
counter with the one in the buffer the daemon shares with TrustZone, and it can be made only right
after a pet: the next TrustZone command of anyone reuses the buffer (`check tzbuf: UNAVAILABLE`).
So the switch always happens within about a minute after a stock pet, and the chooser waits for the
next one: on average 4 minutes.

### Done: export at the pet

The chooser used to wait until 2 s after the pet, ask `status`, and export only then. In the first
real start the status came 3 s after the pet, found the buffer reused (`token=UNVERIFIED`), and the
chooser waited a whole period more. It now exports at the pet itself and again every second for a
few seconds (`PET_TRIES`), and goes back to the status only when none of those found `MATCH`
(`bb10/boot-chooser/boot-chooser.sh`, `tz_ready`; host test cases S68 and S68b). The manual
procedure (`tools/host-run/handoff.sh`), which exports at once after seeing the pet, has always had
`MATCH`.

### Proposed, not done: a switch at any time

The kernel computes the tokens itself from H and pets at once when it starts, then every 240 s
(`board-q20-tzwdt.c` of the kernel series; TrustZone's deadline is longer than 540 s). The 420 s that the loader wants
left until the next stock pet (`--min-left-s`, `launch_min_left`) are therefore a generous margin;
the kernel's first pet comes a few seconds after the switch. What binds the switch to the pet is the
`MATCH` check. H is a hash over the daemon's read-only memory and does not change while BB10 runs.
A design that keeps the check and removes the wait:

1. verify H once per boot of BB10, at the first pet the chooser sees (`MATCH`), and keep it in a
   root-only file;
2. at any later moment export with the counter read from the daemon, and accept the export when H
   is the verified one, instead of requiring the buffer;
3. lower `launch_min_left` to a value measured on a phone (the time from the switch to the
   kernel's first accepted pet, plus a margin).

That changes the loader's contract and the margins upstream chose, so it needs upstream's view and
tests on a phone, where a failure means a TrustZone reset back to BB10. It would save the 0 to 8
minutes of the wait, 4 on average.

### Measured: H is the same in every boot of BB10

Read on 2026-12-09 from the boot chooser's own logs on the phone (`state/boot.log`, `state/handoff.log`)
and one `tzwdt-state --full status`; every export in the logs had `tzbuf_check=MATCH`, that is H and the
counter checked against the token the daemon really sent:

| BB10 boot (GMT) | Counter at the export | H (first 8 bytes) |
|---|---|---|
| 2026-12-08 19:20 | 0x0cf98345, 0x0cf98347 | 4e9b5cbfbe38beb2 |
| 2026-12-08, evening (three boots) | 0x1c594b1e, 0x1c594b1f; 0x359bd055; 0x7f507ef2 | 4e9b5cbfbe38beb2, or `h=present` in the loader's line |
| 2026-12-09 08:29 | 0x635ae6c2 | 4e9b5cbfbe38beb2 |
| 2026-12-09 11:50 | 0xafed2d7e, 0xafed2d7f | 4e9b5cbfbe38beb2 |
| 2026-12-09 12:04 | 0x295b12ed (status between pets, buffer `UNAVAILABLE`) | 4e9b5cbfbe38beb2, `stable=1` |

H did not change; the counter starts elsewhere at every boot, and the daemon's pid was 1703977 every
time. The first stock pet comes 6 to 9 s after BB10's boot time (from the logs' `left_s` and the boot
times), then every 480 s, while the chooser starts 3 min 19 s after the boot: a start chosen at once
waited for the pet at about 8 minutes, almost 5 minutes.

Two reads 20 minutes after the 12:04 boot, 62 s apart and 4 to 5 minutes after a stock pet, found the
buffer still holding that pet's answer (`0xc 0xc 0x1`, command 0x0003f840, the token of the counter):
`MATCH`. The other command, 0x0003f802, was there 7.5 minutes after the boot, before its first pet.

### Done: a start without waiting for the pet (seen on the phone)

- `tzwdt-state --verified-h <file>` exports between pets: `MATCH` while the buffer holds the last pet,
  `VERIFIED-H` after another TrustZone command when H equals the one saved from an earlier `MATCH`.
- `handoff-loader --accept-verified-h` takes a `VERIFIED-H` export; every other check stays, among them
  the counter read again right before the launch and the buffer holding a stock pet's answer
  (`tz_buffer_peek`).
- The boot chooser (`verified_h=1`, the default) exports at once and launches with
  `--min-left-s 90` (`launch_min_left_vh`, above the loader's 60 s floor) when at least 150 s remain
  (`min_left_export_vh`); it saves H after every `MATCH` export. When the export is not possible, or
  the dry run or the loader refuses it, it waits for the pet as before.

In the window before the first pet of a boot the buffer passes `tz_buffer_peek` too: read 5 min 43 s
after a BB10 boot at 12:29:59 GMT on 2026-12-09 (130.7 s before the first pet, at boot + 7 min 54 s), it
held command 0x0003f802 with the same three words a pet leaves, `w0=0xc w1=0xc w2=0x1`, and the check
was `UNAVAILABLE`. So an export there is `VERIFIED-H` and the loader's checks pass. What the phone still
has to show is a real start of that kind: TrustZone accepting the kernel's first pet with the counter
read between pets. A failed start would be a TrustZone reset back to BB10.

Seen on the phone on 2026-12-09, release-all3 (the tools of 4635beb, 081b5a6, 2674697), BB10 booted at
13:24:33 GMT, the times from the chooser's `state/boot.log` (phone clock, GMT):

| Step | Time | After BB10's boot |
|---|---|---|
| Chooser's first line | 13:27:32 | 2 min 59 s |
| The user's choice, Android | 13:27:59 | 3 min 26 s |
| `export (early)`: `VERIFIED-H`, 272 s to the next pet (H equal to the saved one) | 13:28:07 | 3 min 34 s |
| `LAUNCH ... --min-left-s 90 --accept-verified-h` | 13:28:21 | 3 min 48 s |
| Android's serial port up | about 13:28:26 | 3 min 53 s |

The loader's checks all passed (`tzbuf_check=VERIFIED-H`, buffer `0xc 0xc 0x1`, counter the same 17 s
after the export, 255 s to the next stock pet), and Android came up and stayed up: TrustZone took the
kernel's pets with the counter read between two stock pets. From the choice to the switch it took 22 s;
before, the same start would have waited for the pet at about boot + 8 minutes.

A second start of this kind, the same day from the dialog after a restart (release-camera2, BB10
booted at 16:39:25 GMT, chooser `settle_s=3` and the autostart hook in place):

| Step | Time | After BB10's boot |
|---|---|---|
| Chooser's first line | 16:42:24 | 2 min 59 s |
| Dialog | 16:43:31 | 4 min 6 s |
| The user's choice, Android | 16:43:48 | 4 min 23 s |
| `export (early)`: `VERIFIED-H`, 213 s to the next pet | 16:43:57 | 4 min 32 s |
| `LAUNCH` (after the dry run and the second map check) | 16:44:12 | 4 min 47 s |
| Android's serial shell answers | 16:44:19 | 4 min 54 s |

From the choice to the switch 24 s, to Android's shell 31 s. That Android boot then stopped at 26 s
on a fault of the camera kernel under test (patches 0132-0139: a NULL pointer read in the media
driver after the camera server's probe had failed); the start itself worked. The minute between the
chooser's first line and the dialog is the preflight, mostly the full map of the image files, which
b5ea098 moves next to the dialog (not yet in this release).

## The time before the dialog: `settle_s=3` and the autostart hook

Measured on 2026-12-09 on the same phone, from the chooser's `state/boot.log`, the autostart hook's log
(`/accounts/1000/shared/downloads/bb2droid-autostart-hook.log`) and AutoRoot's `/tmp/root_install.log`;
phone clock, GMT.

**Before**, ten BB10 boots of 2026-12-08 and 2026-12-09 with `settle_s=10` and no hook: the chooser's
first line came 2 min 50 s to 4 min 13 s after BB10's boot time, and the dialog 22 to 39 s after that
line: the pause 10 s, the settings and the verdict on the last attempt 1 to 6 s, the preflight 11 to 23 s.
From BB10's boot time to the dialog that was 3 min 16 s to 4 min 52 s, and 5 min 33 s in a boot that
waited 2 min 8 s for the unlock.

**The preflight**, measured by hand in a BB10 root shell with the file system's cache warm:

| Check | Time |
|---|---|
| SHA-256 of the four tools, the boot bundle (5.6 MB), `emmc-map` and the installed map | 0.5 s in all |
| `emmc-map map` of the four image files | 7.4 s: `userdata.img` (6 GiB, 53 extents) 6.3 s, `system.img` 1.1 s |

At boot the preflight takes 11 to 23 s, almost all of it the map (cache still cold, the phone still busy
with its own start). The SHA-256 checks are not worth cutting. So the chooser now (fork, after d4e217c)
starts the preflight's map at its first line, in the background, once the map tool, the installed map and
the image files have passed their checks, and takes the map's verdict before any step towards Android:
in the preflight when the map is done by then, otherwise right after a choice of Android, with a toast
while it waits and the same limit counted from the start. A map that changed or failed still stops
the flow before the Android path, with the same notice; the full map right before the launch is
unchanged (`bb10/boot-chooser/boot-chooser.sh`, `emmc_bg_start`; host test S69). The dialog should come
10 to 18 s earlier; not yet measured on the phone.

On 2026-12-13 the automatic start six minutes after a start of BB10 refused Android: the map took longer
than the 30 s it had then, was killed (exit 137) and counted as a failed check, while the files were fine
(a map a minute later took 10 s). Since then a map has 60 s (`EMMC_MAP_S`), and a map that was killed is
made once more before the internal storage counts as failed, in the background map's verdict and in every
full check (host tests S69d, S69f, S69g).

**After**: `settle_s=3` (`boot-chooser.sh set settle_s 3`; the default of new installations since
d027823), and the autostart hook ([bb10/autostart-hook](../bb10/autostart-hook/README.md)) placed with the
installer's own phone-side steps (`stage`, `device-hook.sh hook-place`, `unstage`; manifest record
`hook ... state=placed`). Two BB10 boots, the times after BB10's boot time:

| Step | Boot at 14:07:48 | Boot at 14:26:57 |
|---|---|---|
| The hook loaded in `sc-pluggable-nfc-driver` (`bb.action.system.STARTED`) | 1 min 13 s | 1 min 14 s |
| The hook's invocation `sys.appworld.push` (`send=0`, "start 1 of 3") | 1 min 28 s | 1 min 29 s |
| AutoRoot's `/var/rootdata/install.sh` starts | 2 min 37 s | 2 min 21 s |
| `install.sh` ends (`SUCCESS`) | 2 min 52 s | 2 min 35 s |
| The chooser's first line | 3 min 12 s | 2 min 55 s |
| The dialog | 3 min 34 s | 3 min 23 s, of which 6 s waiting for the unlock |

- `settle_s=3`: from the chooser's first line to the dialog 22 s and 21 s (without the unlock wait),
  instead of 22 to 39 s; the pause itself is 7 s shorter.
- The hook brings nothing on this phone. AutoRoot's chain began 52 and 69 s after the invocation, at the
  time root came back without the hook (about 2 min 20 s), and the chooser's first line is in the range
  of before. BlackBerry World's service starts by itself on this phone; the hook is for a phone where it
  does not, which otherwise has to open BlackBerry World by hand after every restart. The 20 s from the
  end of `install.sh` to the chooser's first line are AutoRoot's `btool`, started from Android's player.
- The failsafe's root side worked: `hook-confirm` deleted the first boot's start count 600 s after the
  chain reached the add-on ("autostart hook: start count deleted"), and the second boot counted
  "start 1 of 3" again. The hook's user could create the count in `/var/rootdata`, whose sticky bit was
  still set after the restarts, and could read the button object (no "the skip key could not be read").
- A trap of the Development Mode way in: a call of `/base/bin/__root` before AutoRoot's chain has
  restored it answers "Operation not permitted", and kept answering so in the six minutes tried after
  the chain had finished (first boot above, a first call 15 s too early; the next boot was fine). `devuser` can read `/tmp/root_install.log`; wait for its `SUCCESS`
  line first.

## Settings that shorten a start

- `settle_s`: 3, the default of new installations since 2026-12-09 (25 upstream). 10 kept a window to
  turn the chooser off over SSH; the off file is also looked at during the lock-screen wait.
- `auto=1` with a short `countdown` starts the default without a tap. On the internal storage
  Android does not yet tell the chooser that a start succeeded (there is no card for the marker), so
  the failure count is not reset by itself and the automatic start stops after `max_fails` starts;
  see the open points in [emmc-install.md](emmc-install.md).
