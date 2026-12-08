<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Host-side handoff scripts

Developer tools, published as they are and not supported. They drive a handoff from a computer
over SSH and read the serial console, which is how the port was brought up before the on-phone
boot chooser existed. Nothing here is needed to run Android on the phone: the everyday path is
the boot chooser (`bb10/boot-chooser`, `bb10/boot-chooser-app`). Use these when you change the
loader, the payload or the kernel and want to see each step, or when you port to another BB10
phone.

The scripts were written on macOS (`/dev/cu.usbmodem*`, `md5 -q`, Docker Desktop). All of them
source `common.sh`, change to the repository root, and take relative paths from there.

## What you must supply

- **Root SSH to BB10.** Set `BB2DROID_SSH` to a program of your own that runs its first
  argument as a root shell command on the phone and forwards standard input
  (`"$BB2DROID_SSH" 'sh -s' < script`). There is no default and the repository ships no keys.
  The loader's upload scripts in `bb10/loader` call the same helper `BB2DROID_SSH` and the boot
  chooser's installers `BB2DROID_SSH`; the scripts here accept any of the three names and pass
  the helper on under all of them.
- The BB10-side tools already on the phone in `/var/rootdata/bb2droid` (`handoff-loader`, `pmem-object`,
  `tzwdt-state`, `physmem-read`), built from `bb10/`.
- A kernel build (`kernel/msm8960/out/…`), boot parameters (`devices/classic/boot/development.json`:
  the serial scripts here use the USB root shell that only this configuration opens, so the phone is
  an open development device while it runs) and, for Android, a ramdisk (`android/ramdisk`).
- The USB cable. The serial watcher is `tools/serial/usb-long-watch.py`.

## Scripts

| Script | What it does |
|---|---|
| `common.sh` | Paths, `nap`, `need_ssh`, `wait_ssh`, `filter_log` |
| `handoff.sh` | BB10 → Linux/Android: fresh trusted copies of the tools, loader self-tests, preserved-memory reservations, boot bundle, upload, wait until the TrustZone watchdog has just been serviced, dry run, panel check, PMIC watchdog off, handoff. Pass the kernel in `KOUT` |
| `watch.sh` | Serial watcher and keepalive for the Android root shell; waits for the port, so it also catches handoffs started from the boot chooser app |
| `serial-cmd.sh` | Run a script or one command on the Android root shell and print its output (sent as base64 in 900-character lines; longer lines broke the phone's shell) |
| `serial-push.sh` | Copy a file to the phone over the serial shell (about 1 KB/s, md5 checked) |
| `ramconsole.sh` | After Linux has stopped and BB10 is back, read and decode the Linux RAM console from preserved memory |
| `filter-log.sh` | Apply the log filter to a file or to standard input |
| `devmode-root.py` | (fork) A `BB2DROID_SSH` program for a phone reached through Development Mode and rooted with a root helper such as `/base/bin/__root`: `ssh devuser@phone /base/bin/__root`, the command on the first line of standard input, its exit status read back from a marker line. Used on 2026-12-08 for a whole `handoff.sh` run (the q20_android_test_defconfig kernel, `development.json`) and `ramconsole.sh` on a Classic from a Linux computer |

## Captured logs are filtered

The serial console and the RAM console show key, touch and trackpad events, so a capture can
contain a typed password, and it shows MAC and IP addresses, Wi-Fi names and account names.
`filter_log` in `common.sh` masks the addresses and drops those lines. Every script that writes
a log outside the state folder passes it through the filter:

- `watch.sh` and `handoff.sh` let the watcher write a raw capture into the state folder and
  produce the log you named, filtered, when the watcher ends; the raw file is then removed.
- `ramconsole.sh` filters before writing and removes its raw read.
- `serial-cmd.sh` filters its output.

The state folder (`tools/host-run/out/state`, or `BB2DROID_HOST_DIR`) holds the live `watch.out` and
any raw capture of a watcher that is still running or was killed hard. It is unfiltered: do not
copy from it, and delete it when you are done. Run `filter-log.sh` on anything you captured by
other means before you share it. The filter is a pattern list, not a guarantee; read a log
before you publish it.

## Loader checksum

The phone-side `prep` step makes a runnable copy of the uploaded loader only if its `cksum`
matches the value it is given, so a damaged or stale upload is refused. `handoff.sh` computes
that value from `bb10/loader/out/handoff-loader`; set `BB2DROID_LOADER_CKSUM=<value>:<size>` to name a different
build.

## Safety

`handoff.sh` stops BB10 without a clean shutdown. None of the scripts writes to the microSD card
or to the phone's internal storage outside `/var/rootdata/bb2droid`. The card is written by the
installer only (`installer/bb2droid install`, see [`installer/README.md`](../../installer/README.md)).
