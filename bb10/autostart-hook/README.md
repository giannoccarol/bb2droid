<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Autostart hook

A small shared library that makes the boot chooser start at every BB10 boot, without the user
opening an app first.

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
3. Once per boot (lock file `/tmp/bb2droid-autostart-hook.lock`; `/tmp` is RAM), 15 seconds after it is
   loaded, a detached child sends the invocation `sys.appworld.push` / `bb.action.PUSH`. That starts
   BlackBerry World's service, and with it the root boot chain and the boot chooser.

The hook runs as the stock app's unprivileged user. It gains nothing by itself and decides nothing:
whether the phone stays in BB10 or hands off to Android is the boot chooser's decision.

It appends one or two lines per boot to `/accounts/1000/shared/downloads/bb2droid-autostart-hook.log`.

## What it changes on the phone, and how to undo it

- It adds one file: `/apps/sys.smartcardnfcdriver.<id>/native/lib/libslog2.so.1` (`<id>` is the
  package suffix of the stock app; `ls -d /apps/sys.smartcardnfcdriver.*` shows it). The file and
  the `lib` folder must be readable by the app's user.
- No stock file is meant to be modified or overwritten (not yet re-checked on a phone against the
  stock image). What is replaced is which `libslog2.so.1` that one
  stock process loads: the hook instead of the system library, which the hook then calls. The
  `-ui` twin of the driver and every other process are left alone (the hook checks the executable
  name and does nothing elsewhere).
- To undo: delete that file (and the `native/lib` folder if installing the hook created it) and
  reboot. The stock process then loads the system library again. Deleting
  `/tmp/bb2droid-autostart-hook.lock` is not needed; it disappears at reboot.

Installing needs root on the phone. `device-hook.sh` in this folder is the phone-side script the
installer (`installer/bb2droid install --with-autostart`, `installer/bb2droid uninstall`) uses to
look for, place and remove the hook. It never replaces a hook file that is already there, records
one it did not place as not its own, and removes only a file it placed whose SHA-256 is still the
recorded one. Placing and removing a hook with it have run against the installer's fake phone
only, not on a device.

## Boot-loop failsafe

The hook starts the boot chooser unconditionally at every boot and has no failsafe of its own. If
the boot chooser is set to hand off to Android automatically and Android cannot boot, nothing in
the hook stops the phone from trying again at the next boot. Guarding against that (a way to stay
in BB10, a limit on consecutive attempts, removing the hook) is the responsibility of the installer
and of the boot chooser's own configuration, not of this library.

## Build

```
bb10/autostart-hook/build.sh [QNX_SYSROOT [OUTPUT_DIR]]
```

Inputs, all git-ignored under `local/` at the repository root (each can be overridden, see the header
of `build.sh`):

- `local/android-ndk-r23c`: Android NDK r23c (its clang is the compiler)
- `local/bb10-sysroot`: BB10 NDK target sysroot (`usr/include`, `armle-v7/lib`)
- Docker image `bb2droid-bb10-build` (GNU ld for ARM) (built once with `docker build -t bb2droid-bb10-build bb10/common`)

Output: `out/libslog2.so.1` and `out/libslog2.so.1.sha256`. The build is reproducible: the same inputs
give the same file.

## Test

There is no host test. The library only does something inside the stock process on the phone.
