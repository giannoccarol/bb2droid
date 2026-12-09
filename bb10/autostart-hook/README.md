<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Autostart hook

A small shared library that makes the boot chooser start at every BB10 boot, without the user
opening an app first. It has a failsafe: after three starts of BB10 in a row that did not stay up,
it stops doing that, and BB10 comes up as on a rooted phone without the hook.

## How it fits the handoff

The boot chooser runs as root from the boot chain of the tool the phone was rooted with
(`/var/rootdata/install.sh`, which runs the start scripts of the installed add-ons). On a stock
rooted phone that chain only starts once BlackBerry World's service has been started, which
normally means opening BlackBerry World by hand after each boot. The hook removes that manual
step:

1. BB10 starts the stock headless process `sc-pluggable-nfc-driver` (part of the stock app
   `sys.smartcardnfcdriver`) on the system event `bb.action.system.STARTED`, with the app's own
   `native/lib` folder first on its library path.
2. The hook is placed in that folder under the name `libslog2.so.1`, so the process loads it
   instead of the system logging library `/proc/boot/libslog2.so.1`. The hook forwards every
   logging call to the real library.
3. Once per boot (lock file `/tmp/bb2droid-autostart-hook.lock`; `/tmp` is RAM) a detached child
   waits 15 seconds, asks the failsafe (below), and if it may, sends the invocation
   `sys.appworld.push` / `bb.action.PUSH`. That starts BlackBerry World's service, and with it the
   root boot chain and the boot chooser.

The hook runs as the stock app's unprivileged user. It gains nothing by itself and decides nothing
about Android: whether the phone stays in BB10 or hands off is the boot chooser's decision.

It appends two or three lines per boot to `/accounts/1000/shared/downloads/bb2droid-autostart-hook.log`:
that it started, what the failsafe decided, and the result of the invocation.

## Boot-loop failsafe

### What it guards against

Without the hook, the root boot chain runs only when somebody opens BlackBerry World. If the chain
breaks BB10 (an add-on, the boot chooser or the chain itself crashes, hangs or resets the phone),
not opening BlackBerry World is the cure. The hook takes that cure away: it starts the chain at
every boot, so a fault in the chain would recur at every boot, and without a computer the only
way out would be reloading the stock system.

The boot chooser has its own brakes for the Android side (the failure count with `max_fails`, the
early-return check, the off file, the skip key), and they were seen working on a phone: after two
early returns from Android it offered BB10 by default. They do not help when the fault is before
the chooser reaches its decision, or in the chooser itself. So the hook gets a failsafe that does
not depend on the chooser working.

### How it works

- **Start count.** The hook keeps the number of starts in a row in which it started the chain and
  that were not followed by a healthy start, in `/var/rootdata/bb2droid-autostart-hook.count`. It
  raises the count, flushed to disk, immediately before the invocation (`failsafe.c`).
- **Limit.** When the count is 3, the hook does nothing at that start: no invocation, no chain, no
  boot chooser. BB10 comes up as on a rooted phone without the hook. So a chain that keeps BB10
  from staying up runs three times, and the fourth start is plain BB10.
- **Healthy start.** Two things, both in the root boot chain, delete the count (they never write
  it, and do not even open it: another app could put something under its name whose reading
  blocks):
  - `start.sh` of the boot chooser add-on starts `boot-chooser.sh hook-confirm`, which waits ten
    minutes and then deletes the count. A start counts as healthy when BB10 is still running ten
    minutes after the chain reached the add-on. This runs also when the boot chooser is turned
    off (`disable`), because it is about BB10 and the chain, not about Android.
  - The boot chooser deletes the count just before it hands over to Android: BB10 got as far as a
    deliberate handover. Whether Android then comes up is the business of the chooser's own
    failure count.

  Whatever keeps those from running (the chain never reaches the add-on, the phone resets or is
  restarted within ten minutes, the add-on's folders are not root-only) leaves the count raised.
- **Skip key.** While the hook waits its 15 seconds it reads the stock button object
  `/pps/system/buttons/status` once a second. If Volume Down (`bid_minus`, the chooser's default
  skip key) is held at any of those readings, the hook does nothing at this start and leaves the
  count as it is.
- **Fixed values.** The limit (3), the wait (15 s) and the ten minutes are compiled into the hook
  and written into `boot-chooser.sh`; no setting can change them.
- **Doubt means off.** If the count file is not a plain file of the hook's own user with one link,
  holds anything but a number, or cannot be written, the hook does nothing at that start. A
  healthy start of the chain by hand (open BlackBerry World) deletes such a file.

### Getting BB10 back without a computer

- **Hold Volume Down** while BB10 comes up, from when the lock screen or home screen appears for
  about half a minute: the hook skips this start, and BB10 comes up without the chain.
- **Or restart the phone three times in a row**, each time before it has been up ten minutes
  (hold the power key for about 15 seconds if the screen does not respond). After the third such
  start the hook stops; the fourth start is plain BB10. If the fault resets the phone by itself,
  this happens without doing anything.
- Afterwards BB10 runs without the chain, as on any phone rooted with AutoRoot. Opening
  BlackBerry World starts the chain by hand. If BB10 then keeps running for ten minutes, that is
  a healthy start and the hook is active again from the next boot; so do that only once the fault
  is understood (or remove the hook, [docs/removal.md](../../docs/removal.md)).
- From a root shell: `sh /var/addons/bb2droid/data/boot-chooser.sh status` shows the count, and
  `boot-chooser.sh reset` deletes it.

### What is known and what is assumed

Seen on a phone (one phone; with an earlier build of this hook that had no failsafe): the stock
driver loads the hook at every boot; it runs as an app user, not as root; it can write its log to
the shared `downloads` folder; its detached child lives at least the 15-second wait and the
invocation; the invocation starts BlackBerry World's service and the chain, and root SSH answered
about three minutes after the restart. Also seen on a phone: the boot chooser started from the
add-on at boot, showed its dialog, and counted two early returns from Android.

Checked on a computer only (`hosttest/`, `bb10/boot-chooser/host-test.sh`, the installer's host
test): the counting, the limit, the skip key over the window, the refusal of a count file that is
a link, a folder, another user's file, a second link or not a number, the root side deleting (and
only deleting) the count, and the installer placing and removing it.

Seen on the fork's Classic with this build of the hook (2026-12-09, two boots,
[docs/boot-time.md](../../docs/boot-time.md)): the stock app's user created the count file in
`/var/rootdata`, whose sticky bit was still set after the restarts; it could read
`/pps/system/buttons/status` (no "the skip key could not be read"); `hook-confirm` lived its ten
minutes and deleted the count, and the next boot counted "start 1 of 3" again. The window fell
1 min 13 s to 1 min 28 s after BB10's boot time. On that phone the hook brought the chain no earlier:
BlackBerry World's service starts there by itself, and AutoRoot's chain began 52 and 69 s after the
invocation.

Assumed, not yet seen on a phone:

- that the count reaches the flash before a reset that comes minutes later (it is written with
  `fsync`, renamed, and the folder flushed; QNX6 file system);
- when the 15-second window falls compared with what the screen shows.

### What it cannot do

- It cannot protect against the hook's own forwarding code: the stock process loads the library
  at every boot whatever the count says. That code is small, has no state, and has run on a phone;
  if it ever broke the process, the cure is deleting the file from a root shell.
- With the sticky bit cleared, another app could delete the count and keep the failsafe from
  stopping a fault; with a file or folder of its own under the count's name it can only switch the
  hook off (the hook then does nothing). Both need an app that runs at boot for that purpose.
- A hook kept after removing the boot chooser (`uninstall --keep-hook`) has nothing left that
  confirms a healthy start: it stops after three starts.

## What it changes on the phone, and how to undo it

- It adds one file: `/apps/sys.smartcardnfcdriver.<id>/native/lib/libslog2.so.1` (`<id>` is the
  package suffix of the stock app; `ls -d /apps/sys.smartcardnfcdriver.*` shows it). The file and
  the `lib` folder must be readable by the app's user.
- At runtime it writes its log (above), its lock in `/tmp`, and the start count
  `/var/rootdata/bb2droid-autostart-hook.count` (with `bb2droid-autostart-hook.count.new` for a
  moment while writing it).
- No stock file is meant to be modified or overwritten (not yet re-checked on a phone against the
  stock image). What is replaced is which `libslog2.so.1` that one
  stock process loads: the hook instead of the system library, which the hook then calls. The
  `-ui` twin of the driver and every other process are left alone (the hook checks the executable
  name and does nothing elsewhere).
- To undo: delete that file (and the `native/lib` folder if installing the hook created it), the
  log and the start count, and reboot. The stock process then loads the system library again.
  Deleting `/tmp/bb2droid-autostart-hook.lock` is not needed; it disappears at reboot.

Installing needs root on the phone. `device-hook.sh` in this folder is the phone-side script the
installer (`installer/bb2droid install --with-autostart`, `installer/bb2droid uninstall`) uses to
look for, place and remove the hook. It never replaces a hook file that is already there, records
one it did not place as not its own, and removes only a file it placed whose SHA-256 is still the
recorded one, together with its log and start count. A start count found when it places the hook
is deleted (it would start the new hook switched off); next to a hook that is not its own it
touches nothing. Placing a hook with it has run on a device (the fork's Classic, 2026-12-09);
removing one only against the installer's fake phone.

## Build

```
bb10/autostart-hook/build.sh [QNX_SYSROOT [OUTPUT_DIR]]
```

Inputs, all git-ignored under `local/` at the repository root (each can be overridden, see the header
of `build.sh`):

- `local/android-ndk-r23c`: Android NDK r23c (its clang is the compiler)
- `local/bb10-sysroot`: BB10 NDK target sysroot (`usr/include`, `armle-v7/lib`)
- Docker image `bb2droid-bb10-build` (GNU ld for ARM) (built once with `docker build -t bb2droid-bb10-build bb10/common`)

Output: `out/libslog2.so.1` and `out/libslog2.so.1.sha256`, from `boot-hook.c` (the forwarding
calls and the invocation) and `failsafe.c` (the failsafe, whose symbols are not exported). The
build is reproducible: the same inputs give the same file.

## Test

```
bb10/autostart-hook/hosttest/run.sh
```

Builds `failsafe.c` with `hosttest/failsafe-test.c` for the computer and runs every case: three
starts and then off, a deleted count starts again, the skip key at the first, a middle and the
last reading, a key that cannot be read, a count file that is a link, a folder, another user's
file, a second link or not a number, leftovers of an interrupted write, a folder that cannot be
written, and the button object. Nothing waits: the one-second wait is a counter. Needs a C
compiler only. Success is the last line `failsafe-test PASS=<n> FAIL=0`. The installer's host
test runs it too, and uses the same program to make the start count on its fake phone.

The rest of the hook (forwarding, the invocation) only does something inside the stock process
on the phone and has no host test. The root side of the failsafe is tested in
`bb10/boot-chooser/host-test.sh` (`hook-confirm`, the launch, `reset`, `status`, and `start.sh`).
