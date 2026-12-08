<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/bb10-boot.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# BB10 boot and where a hook can go

Phone: Classic SQC100-1, OS 10.3.3.3216. Date: 2026-12-06.
Sources: `/proc/boot` scripts, `/base/scripts/startup.sh`, the `deckard` Python package that
installs and mounts system packages, and the root package on the phone
(`tools/phase0/dump.sh boot config`).

## Boot order (verified, from the scripts)

1. The bootloader starts the signed boot image (`/proc/boot`, in os0): QNX kernel, then the
   early scripts (`start_mmc`, `start_pmic`, `start_logo`, `watchdog_script`, ...). They mount
   the eMMC, start the PMIC, backlight and watchdog services and show the splash screen.
2. `/base/scripts/startup.sh` runs the services by runlevel. Runlevel 0, in order:
   `bootinfo sdreader filesystem pathtrust logging rimbootupdate pps inprodflagcheck screen
   powerbrain mtouch bootprogress buttons bbauthengine perimeter authman rtc nfca modem
   activator hwinit wcncore battery ... bslauncher factorydebug hwinit2 mediadetection mplog
   resarb`. Runlevels 1 and 2 bring up audio, keypad, input, launcher, apps, Android runtime.
3. At the end, `startup.sh` runs `/base/scripts/boot_epilogue.sh`, which tells the launcher
   to start its delegates.

## How the root package gets in (verified)

The root helper `/base/bin/__root` comes from a **system data package**, `sys.data.getroot`
(Package-Type `system-data`, System-Data-Type `os_data`, persistence `permanent`). Its whole
content is a 32 KiB rcfs image and one line in `assets/links`:

```
mount:assets/data/fs1.rcfs:/base/bin:rcfs
```

The `activator` service (runlevel 0, right after `modem`) starts `activator.py`. For each
active system data package, `deckard/bar/unpackedbar.py` reads `assets/links` and runs
`/base/bin/mount` for every `mount:` line (inferred from the strings of the compiled module:
`data_exec_mount`, `malformed mount line`, `/base/bin/mount`). rcfs is a union file system: the files in the image
appear on top of the signed `/base/bin`. `df` on the phone shows the mount.

## The hook point (verified in the scripts)

`startup.sh`, service `carriermgr` (runlevel 1, after `activator`):

```sh
if [ -x "${BASEFS}/bin/nvutil" ]; then
    ${BASEFS}/bin/nvutil -c read -f /tmp/mep.bin NV_OSSTORE_MepData_NUM >/dev/null
    ...   # only acts further if /tmp/mep.bin was created
fi
```

`/base/bin/nvutil` does not exist on this phone (checked in the copy of `/base/bin`). A system
data package that adds `nvutil` to `/base/bin` therefore adds a file and replaces nothing,
and BB10 runs it as root at every boot. The file must return quickly (startup waits for it),
must not create `/tmp/mep.bin`, and should start the loader in the background.

Other "run if present" lines exist (`/base/usr/bin/sbversion` in service `logging`), but
they run before the activator, so a package cannot reach them.

## How a system data package gets installed (from bb10mt)

[bb10mt](https://github.com/bb10root/bb10mt) (bb10root, GPL-3.0) builds and installs these
packages offline, on the user file system opened from loader mode (`ubarutils.pas`):

- an unpacked package directory `/apps/sys.data.NAME.ID` with `META-INF/MANIFEST.MF`
  (`Package-Type: system-data`, `System-Data-Type: os_data`, `System-Data-Persistence:
  permanent`), `assets/links`, `assets/perms` and `assets/data/*.rcfs`;
- ownership 89:GID with a new GID from `/var/etc/id`, and a link in `/apps/gid2app`;
- entries in the installer's PPS objects (`/var/pps/system/installer/appdetails`,
  `registeredapps/applications`).

The activator reads the "registered apps catalog" (strings of `activator.pyc`), so the PPS
entry is what makes the package mount at boot.

rcfs images: `rimh` header, superblock, inode table, names, data (layout in
`tools/rcfs/rcfs.py`). `sys.data.getroot`'s image has its header hashes at zero and no
verifier file, and `rcfs_verify` in fs-rcfs.so is a 6-byte stub: the rooted OS does not
check them (verified on the image, inferred for the driver). Two details the driver
enforces, found while testing: each inode carries a 16-bit hash of its name (ELF hash
folded to 16 bits, compared before the name on lookup), and the superblock ends with the
compression buffer size (0x4000), without which mount fails with "unsupported compression
buffer size".

## Risks

- If the activator stops on a bad entry, it may also skip `sys.data.getroot`: no more root,
  and devuser alone cannot remove the entry. Recovery would then need loader mode (bb10mt)
  or a reflash and a new root.
- If `nvutil` hangs, boot stops in runlevel 1. The test script must only write one line.

## Test plan and results

1. **Done.** `tools/rcfs/rcfs.py` reads `sys.data.getroot`'s image (all name hashes match)
   and builds images from a spec. The test image (`tools/hook/test.spec`) holds one file,
   `nvutil`, that appends a line to `/accounts/devuser/hooktest.log` and exits.
2. **Done, 2026-12-06.** On the phone, by hand, as root:
   - `mount -T rcfs ...` fails ("Invalid argument"); the installer's form works:
     `/base/bin/mount -r -t rcfs IMAGE DIR`, `/base/bin/umount -f DIR`.
   - Our image mounts at `/base/hooktest` and lists correctly (`-rwxr-xr-x root nto 357
     nvutil`). Running it as root: **"Operation not permitted"** (pathtrust).
   - A copy of `sys.data.getroot`'s own image, mounted by hand the same way, is refused
     too, while root runs `/base/bin/__root` from the activator's mount of that image.
     So pathtrust trusts the activator's mount, not the file: a package mounted by the
     activator at boot should be allowed to run (**inferred** from that precedent).
   Everything was unmounted afterwards.
3. **Started, 2026-12-06, stopped with root lost.**
   - The installer accepts unsigned BARs here: `/var/etc/system/config/sud.cfg` says
     `[installer] module = unsigned` (written when the phone was rooted). A job file in
     `/pps/system/installer/upd/current/` with `action::install` and
     `package_location::BAR` installs it; the file must be writable by the installer
     (`umask 000`), or the job fails with "Permission denied". devuser cannot create jobs.
   - `tools/hook/sysdata_bar.py` built `sys.data.hooktest` (mount on `/base/bin`); the
     installer reported `result::success` and mounted it at once.
   - **It replaced `sys.data.getroot`'s mount on `/base/bin` instead of adding to it**:
     `nvutil` appeared, `__root` and `g_nto` disappeared, root was gone. Lesson: a package
     must not mount where another package mounts.
   - After a reboot the package was still registered, but its `/apps` folder was gone and
     nothing was mounted: `nvutil` did not run. **This ROM does not re-activate system data
     packages at boot**, which is why it reinstalls the root package every time. On that
     boot the setuid-root helpers (`__root`, `u_root`) were refused with "Operation not
     permitted" while `g_nto` and `__apps` worked, probably because the half-registered
     package disturbed the ROM's root sequence.
   - Rollback through the installer, using `g_nto` (the `nto` group may write jobs):
     `update_app_metadata` with `{"permanent":""}`, then `uninstall`, both `success`.
     **Uninstalling also unmounts `/base/bin`**, root package included. After one more
     reboot the ROM's sequence ran clean and root worked again (2026-12-06 15:30).

Conclusion: a system data package is not a boot hook on this ROM, and `/base/bin` belongs
to the root package. Remaining candidates: the ROM's own boot chain (what starts
`install.sh` as BlackBerry World's user at every boot), or another trusted early hook.

## How root works on this ROM (found during step 3)

Root is not kept mounted across boots. At every boot `/var/rootdata/install.sh` runs with
BlackBerry World's user (`sys.appworld`, uid 100131000, group 10013, which the installer's
job queue ACL allows; Term49's group is not allowed, so running the script from Term49
fails with "Permission denied").

**What starts it (verified 2026-12-06):** the root setup made
`/apps/sys.appworld.gYABgNSvaLtte_snIx7wjRsOcyM/native/lib` world-writable and put a
7 KB `libslog2.so.1` there. `AppWorldService` loads libraries from its own `native/lib`
first, so it gets this proxy: the proxy `dlopen`s the real `/proc/boot/libslog2.so.1`,
then forks twice and runs `/bin/sh /var/rootdata/install.sh` (strings of the proxy).
This is the ROM's boot hook: a library planted in the `native/lib` of a service that
`bslauncher` starts at boot.

Timing on the boot of 15:27:34 (system log): `bslauncher` starts its autostart groups in
steps, mask 0x11 at +56 s (fuse proxies, `sys.firstlaunch` service, wireless manager,
search, rum, cellular voice), 0x22 at +1 min 42 s (settings, BBM, voice control,
geomonitor), 0x80 at +2 min 16 s (BlackBerry World downloader and service, sysmon, smart
triggers). `install.sh` ran right after the 0x80 step. The same trick on a service of the
first group would fire about one minute after power-on.

The script copies `/var/android/recovery`
(an unpacked `sys.data.getroot`) to `/var/android/getroot` and installs it with
`action::install_apk`, waits for `/base/bin/g_nto`, does some Android-runtime steps, and
installs and removes `sys.data.roottrigger` (an empty rcfs mounted on
`/var/root_trigger`). Log in `/tmp/root_install.log`. A reboot therefore restores root
after a mistake like the one above. Development Mode switches itself off at every reboot.

## Unknown

- Whether the activator has finished mounting when `carriermgr` runs (it starts
  `activator.py` in the background).
- `sys.data.getroot` is registered in `/var/pps/system@0.0.775/installer@88.88.755/`
  (`registeredapps/applications`: `NAME.ID::ID,VERSION,,,GID,source::apk`, and
  `appdetails/applications`: a JSON copy of the manifest). Whether the activator needs
  anything else is unknown.
- Whether a package we register ourselves gets activated, and then trusted, like
  `sys.data.getroot` (step 3).

## Our hook (working, 2026-12-06)

Same principle as the ROM's, one autostart group earlier and independent from it:

- Target: `Proxi`, the BlackBerry Blend service of `sys.fuse`, autostarted in group 0x11.
  Of the first group's app services it is the one whose `LD_LIBRARY_PATH` starts with
  `app/native/lib` (checked on the running processes: services whose entry point sets no
  `LD_LIBRARY_PATH`, like the first-launch service, get the system path and would not
  load a proxy).
- `Proxi` is linked with `BIND_NOW`, so the proxy must export every function of the real
  library, not only the ones `Proxi` calls. `tools/hook/proxygen.py` generates one: 14 ARM
  trampolines that jump to the real `libslog2.so.1` functions (registers and stack
  untouched, so any signature works), filled by a constructor that `dlopen`s
  `/proc/boot/libslog2.so.1`. Built with `tools/hook/build-slog2-proxy.sh`.
- Tested first as devuser from Python (`ctypes`): 14/14 functions resolved, a call through
  the proxy returns what the real library returns.
- Installed as `/apps/sys.fuse.gYABgOQWagv3fU6DN3PbYTsScIM/native/lib/libslog2.so.1`
  (owner `apps:10040`, mode 555; a new file, nothing replaced).
- After a reboot: `/tmp/hookproxy.log` got `exe .../sys.fuse.../app/native/Proxi
  uid 100401000 resolved 14/14`, **64 s after the kernel boot time** (the ROM's
  `install.sh` ran at about 2 min 20 s). Blend's services kept running, and `Proxi`'s own
  log lines reached the system log through the proxy. Root unaffected.

The hook runs as Blend's user, not root; root (`/base/bin/__root`) only exists after the
ROM's `install.sh`. For the loader this means either waiting for root from the hook, or
finding what the loader needs that an app user can do.

Removal: `rm /apps/sys.fuse.gYABgOQWagv3fU6DN3PbYTsScIM/native/lib/libslog2.so.1` as root,
then reboot.
