<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Walkthrough: installing on the internal storage with the desktop installer

Fork only ([FORK.md](../FORK.md)). This page follows one real installation on the internal storage
(eMMC), made with the desktop installer ([installer/gui](../installer/gui/README.md)) on a
BlackBerry Classic SQC100-1 with BB10 10.3.3.3216, on 2026-12-08. The pictures are screenshots of
that run. How the internal storage works is in [emmc-install.md](emmc-install.md).

> **State.** On that phone the installer placed everything for the internal storage: the image
> files in BB10's data partition, the Wi-Fi, Bluetooth and GPU files, the verified map and the boot
> bundle that carries it, and the boot chooser. A second and a third run changed nothing. The same
> images had started Android 11 from the internal storage to the launcher earlier that day, through
> the developer tools. A rehearsal of the boot chooser (`armed=0`) then passed on the phone, and
> the first real start through the boot chooser (`armed=1`) handed over to the normal kernel
> (`q20_android_defconfig`), which set up all four files (`dm-0` to `dm-3`) and reached
> `sys.boot_completed` 99 seconds after the handoff. The release used was a test release (dev
> flavour) put together by hand; its first vendor image predated the change that reads the Wi-Fi
> files from `dm-3`. After an update of system and vendor (the installer rewrote what had changed),
> the next start found all four of BB10's files in `dm-3` (`vendor.q20.firmware.*=ok`), Wi-Fi came
> up and scanned, and Android started straight to the launcher.

## Before you start

- **A phone rooted with AutoRoot** ([install.md](install.md), "A rooted phone"). The installer
  looks for `/var/rootdata/install.sh`, `/proc/boot/pathtrust` and `/var/addons`. On this phone
  AutoRoot's boot chain was there, but the folder `/var/addons` was not, so `status` said
  `AutoRoot: NOT FOUND`. AutoRoot's start program reads that folder at every start of BB10 and
  skips it when it is missing. Creating it empty as root was enough:
  `mkdir /var/addons; chmod 755 /var/addons`. Do not flash the phone again for this.
- **A way into the root shell**: root's SSH key, or Development Mode with a root helper
  (`login_user` and `root_helper` in the installer's settings). This phone used Development Mode
  and `/base/bin/__root`.
- **Free space in BB10's data partition** for the images, Android's user data and 1 GiB that
  stays free for BB10. `status` shows it.
- **A release with the files for the internal storage**: its `release.json` names `emmc-map`,
  `boot-emmc.bundle` and `vendor-emmc.img` ([installer/README.md](../installer/README.md), "The
  internal storage").
- Keep the phone **connected and unlocked** until the installer has finished.

## 1. The phone page

Start the window with `installer/gui/bb2droid-desktop.pyw`. The first page checks this computer
(OpenSSH, the phone's USB network) and the way into the phone. **Check** asks the phone what is on
it and changes nothing.

![The phone page](images/emmc-guide/1-phone.png)

## 2. Release, storage and options

On **Install**, choose the release folder. Each flavour of the folder is listed; a release folder
usually holds one flavour, and the other one is then shown as refused. "internal storage too"
means the release has the files for the internal storage.

Under **Android goes to** choose **Internal storage (eMMC)**. Nothing of BB10 changes: Android's
images become four files in BB10's own data partition, in `/var/bb2droid/emmc`.

This phone's app installer gave no answer for the unsigned Boot Chooser app (no result in 180
seconds, with the phone unlocked), so **Leave the Boot Chooser app out** was switched on. The boot
chooser then asks with its own dialog at every start of BB10, and can be started from a root shell.

![Release, storage and options](images/emmc-guide/2-install.png)

## 3. Space for Android's user data

**Keep the size it has** uses the user data that is already there, or 4 GiB for a new
installation. The size is taken from BB10's free space and is fixed once made. This phone already
had 6 GiB of user data from an earlier test, which was kept.

![Space for Android's user data](images/emmc-guide/3-userdata.png)

## 4. Confirm

The installer says what it is going to do before it touches the phone.

![The confirmation](images/emmc-guide/4-confirm.png)

## 5. The dev flavour asks for a typed phrase

The dev flavour gives Android a root shell on the USB port, without a password. The installer
asks you to type a phrase that says so. The standard flavour does not ask.

![The typed confirmation of the dev flavour](images/emmc-guide/5-dev-phrase.png)

## 6. The steps

The window shows every step as the installer runs it:

| Step | What it does |
|---|---|
| tools | the boot chooser, its tools and `emmc-map`, in `/var/addons/bb2droid` (the chooser stays off until the end) |
| firmware | checks that the phone has the supported BB10 build |
| sticky | the sticky bit on `/var/rootdata` |
| emmc | creates the image files at full size and writes system and vendor in runs of 64 MiB, each read back; a run that is already there is not sent again |
| wifi-bt | copies BB10's own Wi-Fi, Bluetooth and GPU files into `firmware.img`, on the phone |
| emmc-map | reads every sector of system, vendor and firmware back through the eMMC and compares it with the files, then records the map |
| bundle | the boot bundle with this phone's map, and the map itself |
| app, hook, finish | the Boot Chooser app (left out here), the autostart hook (only on request), the chooser turned on in rehearsal mode |

![The steps while they run](images/emmc-guide/6-running.png)

On this phone the first run took six and a half minutes up to the boot bundle. The image files
from an earlier test were there already, so `emmc` only read them back (21 runs) and wrote nothing
but the new `firmware.img`; `emmc-map` took four minutes to read everything back.

## 7. Done

This picture is of a repeated run: every step was already in place, and nothing was written. The
first run showed `done` for each step that acted.

![The end of a repeated run](images/emmc-guide/7-done.png)

## 8. Check the phone

**Check** on the phone page shows where Android is now.

![The phone after the installation](images/emmc-guide/8-status.png)

## What this run found

- `/var/addons` was missing although AutoRoot was installed (see "Before you start").
- The phone's app installer did not take the unsigned Boot Chooser app. The installer got the
  option `--without-app` ("Leave the Boot Chooser app out") because of this.
- On BB10, `/tmp` is a link to `/dev/shmem`, which holds files but no folders. The quick map check
  wanted a folder there and failed, so the installer fell back to the full check; it now uses two
  files, and the host tests' fake phone refuses folders under `/tmp` too.

## Next: starting Android

A new installation is in rehearsal mode (`armed=0`): the first start does everything except the
handoff and undoes it. At the next start of BB10 the chooser asks with its dialog; from a root
shell on the phone:

```sh
sh /var/addons/bb2droid/data/boot-chooser.sh go          # a start (a rehearsal while armed=0)
sh /var/addons/bb2droid/data/boot-chooser.sh set armed 1 # after a rehearsal that passed
```

A rehearsal on this phone, started with `go` over SSH, took four and a half minutes, most of it
the wait for the TrustZone watchdog. The chooser ran `emmc-map` and found the installed map before
the start, before the dry run and right before the point of the switch (about 10 seconds each),
woke the screen itself, paused and restored the PMIC watchdog, and ended with
`rehearsal-ok`.

## The same from the command line

```sh
installer/bb2droid status
installer/bb2droid install --release FOLDER --flavour dev --storage emmc --without-app --dry-run
installer/bb2droid install --release FOLDER --flavour dev --storage emmc --without-app
installer/bb2droid uninstall          # deletes the image files; BB10 gets the space back
```
