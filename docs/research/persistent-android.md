<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Android as the phone's system: what "permanent" can mean, and what is missing

Research of 2026-12-18 for this fork's internal-storage installation. It collects what is known
from the code, the documents and earlier runs on the test phone, says what is still missing for a
phone that behaves as an Android phone, and lists the experiments that would settle the open
points. Nothing here has been built or run yet unless it says so. Updated on 2026-12-24 with the
power-off (missing piece 1).

## What cannot change: BB10 starts first

The Classic's boot loader starts only the signed boot image of BB10 (`/proc/boot` in `os0`,
[bb10-boot.md](bb10-boot.md), "Boot order"). No way is known to start Linux without BB10, and this
project writes nothing to the boot areas, the OS partitions or the modem calibration. So BB10
stays the first stage of every power-on: QNX boots, AutoRoot's chain gives root, and the boot
chooser hands the phone over ([architecture.md](../architecture.md)).

"Permanent" therefore means, here:

1. every power-on and every restart ends in Android without anyone touching the phone;
2. turning the phone off from Android turns it off;
3. BB10 stays reachable on purpose ("Restart to BB10") and as a fallback when Android fails;
4. the wait from power-on to Android is as short as BB10 allows.

## What already exists

| Piece | State | Where |
|---|---|---|
| Automatic start: `boot_dialog=1`, `auto=1`, `default=android`, `countdown` | Restart of BB10 to Android's launcher without a touch in about 6 min 30 s, three times, 2026-12-11, with `locked_ok=1` | README, "Automatic start at power-on"; `bb10/boot-chooser/settings.example` |
| Started-fine marker on the internal storage (60 s after Android's boot) | Resets the failure count at the next BB10 start; on the phone since 2026-12-11 | `q20-boot.sh marker`, [emmc-install.md](../emmc-install.md) |
| "Restart to BB10" in the power menu | A marker used once keeps the next start on BB10; on the phone, both kernels and flavours | `frameworks_base` patch, `q20-boot.sh marker next-bbos` |
| Failsafes | `max_fails=2` starts without the marker stop automatic start; `quick_fail_s`; `min_battery=15`; the skip key (Volume Down) at the dialog; the autostart hook's boot-loop count | `boot-chooser.sh`, `bb10/autostart-hook` |
| A restart from Android | A watchdog reset: BB10 boots, and with automatic start Android comes back | `board-q20.c`, `q20_restart` |

The test phone runs exactly this today (`chooser-before.txt` of the 0.3.0 candidate work,
2026-12-18): `boot_dialog=1 auto=1 default=android countdown=10 armed=1 locked_ok=1
devmode_on=1`. A new installation has none of it: `boot_dialog=0` and `auto=0` are the defaults.

## What is missing

### 1. Power-off turns into a restart

`q20_power_off()` in `board-q20.c` is a watchdog bite, like a restart ("There is no PMIC driver on
this board, so 'power off' is also a reset"). With automatic start on, "Power off" in Android ends
in Android again after about six minutes; the phone can only be turned off from BB10, inside the
countdown. Android's own shutdown on low battery or high temperature takes the same path
(automatic start then stops at `min_battery`, so BB10 is left to turn itself off). Upstream's
issue [#9](https://github.com/meowingwhitey/bb2droid/issues/9) asks for a defined behaviour.

Two ways, which can be combined:

- **A. Ask BB10 to turn off.** At shutdown Android leaves a "power off" request next to the
  "Restart to BB10" marker (`on shutdown` in `init.classic.rc`, reading `sys.powerctl`; or the
  kernel writes a word into preserved memory before the bite, which also covers shutdowns that do
  not pass through init). At the next BB10 start the chooser takes the request, starts nothing
  and sends BB10's own shutdown: it already restarts BB10 through
  `/pps/services/power/shutdown/control` (`msg::shutdown`, `shutdownType 0` = reboot, 1 = power
  off). Cost: the phone spends about four minutes in BB10 before it is off. No new hardware access.
  **Written on 2026-12-24** with `on shutdown` and the marker
  ([bb10/boot-chooser/README.md](../../bb10/boot-chooser/README.md), "Power off in Android"). On the
  phone that day the command turned it off without a cable; with a USB cable the phone started
  again by itself, so the chooser waits for the cable to be unplugged. The whole round ran on the
  phone the same day.
- **B. Turn the PMIC off from Linux.** The stock MSM8960 sequence (`__msm_power_off` and
  `__pm8921_reset_pwr_off` in the kernel tree) is two masked writes in the PMIC, `PON_CTRL_1`
  (0x01C: PS_HOLD low means shutdown, not reset) and `SLEEP_CTRL` (0x10A: SMPL off), then PS_HOLD
  low. The fork's kernel already has an SSBI path to the PMIC (`board-q20-tft.c`, which writes
  only 0x2B1, the PMIC watchdog). This writes registers no fork code has written, so the first
  step is read-only: log 0x01C, 0x01E, 0x01F and 0x10A as BB10 left them. If BB10 already has
  PS_HOLD set to shutdown, the power-off is PS_HOLD low and nothing else. With a USB cable plugged
  in the phone starts again after BB10's own power-off, and the same is to be expected here.

A is safe and enough for a first permanent mode; B makes power-off instant and is worth the
read-only probe.

### 2. The BB10 lock screen

Automatic start waits up to `unlock_wait_s=900` for BB10 to be unlocked. `locked_ok=1`, which
skips the wait, is a test-phone setting because whoever holds a locked phone could then start
Android while nobody watches the countdown. For a phone whose user lives in Android that wait is
a step at every power-on. Options:

- keep it: unlock BB10 once at power-on, then Android starts by itself;
- no BB10 device password: whether BB10 then reports itself unlocked after boot is not known
  (`bb10/boot-chooser/README.md`, "Verifying unattended start"); one boot of the test phone with
  `locked_ok=0` and no password settles it;
- allow `locked_ok=1` outside test phones only when Android has a lock screen of its own (a PIN or
  password set in Android), checked by Android and reported to the chooser with the started-fine
  marker. A locked BB10 would then only lead to a locked Android.

### 3. One switch, kept across updates

Today the permanent mode is four commands in a BB10 root shell. Wanted: "Android at power-on" in
the Boot Chooser app's settings and an installer option, offered only after a real start has
succeeded with this installation (`armed=1`, a started-fine marker taken). An update with the
installer puts the chooser back to rehearsal mode (`armed=0`); with automatic start on, the next
BB10 start then runs a rehearsal by itself and stays on BB10 (the reason `auto=0` is written right
after an installation). The installer's `go` already chains update, rehearsal, arming and start;
the permanent mode should come back on at the end of a `go` that ended in Android.

### 4. The wait: AutoRoot's chain is the floor

Measured on the test phone ([boot-time.md](../boot-time.md)), from BB10's boot time:

| Step | Time |
|---|---|
| `bslauncher` starts BlackBerry World's service (autostart group 0x80) | 2 min 16 s |
| AutoRoot's `/var/rootdata/install.sh` runs as that service's user, root is back | 2 min 21 s to 2 min 52 s |
| The chooser's first line | about 3 min |
| Dialog, countdown (10 s), checks, switch | about 45 s |
| Android to `sys.boot_completed` | about 100 s |

Root exists only after `install.sh`, and `install.sh` runs only as BlackBerry World's user,
because the installer's job queue accepts that group alone ([bb10-boot.md](bb10-boot.md), "How
root works on this ROM"). A hook in a service of the first autostart group runs 64 s after boot,
but as that service's user, without root ("Our hook (working, 2026-12-06)"). The fork's autostart
hook's invocation of BlackBerry World at 1 min 28 s did not bring `install.sh` earlier.

Leads, to be looked at on the phone, read-only first:

- where `bslauncher` keeps its autostart groups, and whether moving BlackBerry World's service
  from group 0x80 to 0x11 (about +56 s) is a file root can change. That could bring root, and
  the chooser, about 80 s earlier;
- what `install.sh` waits for after it starts (the Android runtime steps of the ROM's script, the
  20 s of `btool` before the chooser's first line);
- the countdown: 3 s instead of 10 s in permanent mode.

What BB10 shows meanwhile is cosmetic: the early hook (64 s, no root) could put the Boot Chooser
app on screen with "Starting Android".

### 5. A restart without BB10

Every restart from Android costs the whole BB10 start (about 6 min 30 s). A restart that goes
from Linux straight into Linux (kexec) would take about the 100 s of Android's own boot. What it
needs, from the way the handoff works:

- CPU1 sent back to a park stub in preserved memory before the jump, as the loader does (the
  kernel cannot take CPU1 offline: "Parked core and SMP" in [architecture.md](../architecture.md));
- the three watchdogs kept alive across the jump: the AP and PMIC watchdogs bite within about a
  minute, TrustZone's within ten; the kernel computes the TrustZone tokens itself, so it can pass
  its state on in the ATAG list the way the loader does;
- a kernel image and ramdisk to jump to (the boot bundle on the internal storage), and
  `CONFIG_KEXEC` with an ARM path that does not depend on a boot loader;
- the hardware in the state Linux leaves it rather than BB10: display, GPU, eMMC and Wi-Fi drivers
  that take over "as BB10 left them" must also take over as Linux left them.

That is a project of its own, with every failure ending in a watchdog reset into BB10 (so it can
be tried without risk to BB10). Not needed for a first permanent mode.

## Suggested order

1. Power-off through BB10 (missing piece 1, way A), with a host test in the chooser's test set.
   Written and run on the phone on 2026-12-24.
2. The switch "Android at power-on" in the app and the installer (piece 3), and the lock-screen
   rule (piece 2) once the boot without a BB10 password has been seen.
3. Read-only probes on the phone: the PMIC registers (1B), `bslauncher`'s groups and `install.sh`'s
   waits (4).
4. Then, if the probes say so: power-off from Linux, an earlier BlackBerry World service, a
   shorter countdown.
5. kexec restart as a separate study.

## Experiments, read-only first

| Question | How | Risk |
|---|---|---|
| Done on 2026-12-24. `shutdownType` 1 (power off, read from `coreServices2`): does the phone go off, and what does it do with a charger plugged in? | one call on the test phone without a cable: it goes off, and plugging the cable in starts it. One with a USB cable: it starts again by itself after a few seconds. Not tried: a wall charger | the phone turns off; it is a test phone |
| Done on 2026-12-24. The whole round: Android's power-off, BB10, the dialog, off when the cable is unplugged | an image with the new `init.classic.rc` and the new chooser on the test phone: off 11 s after the cable was unplugged, on again with the cable. Not tried: no cable from the start | the phone turns off; it is a test phone |
| PMIC power-off registers as BB10 left them | a read-only sysfs file in `board-q20-tft.c` (test kernel) that reads 0x01C, 0x01E, 0x01F, 0x10A | none (reads) |
| Does BB10 report itself locked after boot without a password? | one boot with `locked_ok=0` and no BB10 password; the chooser logs `isDeviceLocked` | none |
| Where `bslauncher` keeps its autostart groups | `find` and `grep` in `/var` and `/base/etc` as root, the system log of one boot | none (reads) |
| What `install.sh` waits for | `cat /var/rootdata/install.sh`; times in `/tmp/root_install.log` | none (reads) |
