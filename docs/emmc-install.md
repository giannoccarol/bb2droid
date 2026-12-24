<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Installation on the internal storage (eMMC)

A fork-only feature (see [FORK.md](../FORK.md)): Android runs from the Classic's internal
eMMC instead of a microSD card. Android 11 has started this way on a phone, to the launcher, and
the installer has placed everything on a phone ([walkthrough with screenshots](emmc-install-guide.md));
a start through the boot chooser of that installation is still to try (see "Order of work"). This page is the design, the order in which it is built and tested, and the
risks.

## Constraints

From the eMMC map in [research/emmc.md](research/emmc.md) (Classic SQC100-1, BB10
10.3.3.3216):

| Region | LBA | Size | May Linux write it? |
|---|---|---|---|
| Boot areas boot0, boot1 | separate hardware partitions | 4 MiB each | No. Permanently write-protected by the chip anyway |
| RIM partition table | 0-127 | 64 KiB | No |
| nvram0 | 128 | 3.9 MiB | No: per-phone data |
| cal_work0 | 8192 | 36 MiB | No: modem calibration, unique to the phone |
| Unnamed region | 81920 | 56 MiB | No: holds two copies of a per-phone record |
| dmi0, os0, os1, radio0 | 196608 | 1.3 GiB | No: BB10 itself and the modem firmware |
| user0 | 2883584 | 13.6 GiB | Only the sectors of bb2droid's own files inside it |
| RPMB | separate hardware partition | 512 KiB | No |

So BB10 stays on the phone untouched, and Android lives in **files** inside user0, BB10's own
data partition. The handoff and everything up to the kernel are bb2droid's as they are.

## Design

### Image files in user0

The installer creates, under `/var/bb2droid/emmc/` on the phone (user0, crypto domain 0):

| File | Size | Contents |
|---|---|---|
| `system.img` | as built (3 GiB today) | the `system` image |
| `vendor.img` | as built (256 MiB today) | the `vendor` image |
| `userdata.img` | chosen at install, at least 1 GiB, at most what user0 can spare with 1 GiB left for BB10 and what the kernel's write fence takes; can be made bigger later | zero at the start; Android formats it on the first boot |
| `firmware.img` | 3 MiB | BB10's own Wi-Fi, Bluetooth and GPU files, composed on the phone |
| `marker.img` | 1 MiB | the boot chooser's markers: the installer's header (with the marker key), then what Android writes |

Each file is grown to its full size first (`DCMD_FSYS_PREGROW_FILE`), then written once, then
never written by BB10 again. Its extended mode must say neither compressed nor encrypted.
Android writes `userdata.img` and `marker.img`, through the kernel, and nothing else.

### The extent map

A BB10-side tool, `bb10/emmc-map` (C, built like the other BB10 tools), asks the file system
where each file lies: `DCMD_FSYS_MAP_OFFSET` with `FS_BMAP_DEVICE` gives, for a file offset, the
byte offset on the device and how many bytes are contiguous from there. Walking each file gives
a list of extents; adding user0's start gives absolute eMMC sectors.

The tool then **proves** the map before anything uses it: it reads every extent back through
the raw eMMC node and compares the bytes with the file read through the file system. This
checks the mapping and that the sectors are plain, not encrypted, in one pass. A file whose
extents do not read back identical is refused.

The tool also reads every extent at its absolute sector through `/dev/emmc/uda0`, the whole user
area, because the partition's start comes from RIM's own partition table and is proved, not
assumed.

The map is a small text file: a version line, a `device` line (the node, user0's first sector
and its size), a `file` line per image, one `extent <name> <file sector> <eMMC sector> <sectors>`
line per extent, and a CRC-32 line. The format is described in
[bb10/emmc-map/README.md](../bb10/emmc-map/README.md).

### Every launch re-checks the map

QNX6 could in principle move a file (it is a copy-on-write file system). The files are never
written by BB10 after the installation, so their blocks should stay where they are, but the
boot chooser does not rely on that: before every launch it runs `bb10/emmc-map map` again (the
full read-back runs at installation and whenever the map changed), and refuses to start Android
if the map differs from the one in the boot bundle's ramdisk, or rebuilds that small part of the ramdisk if the installation asked
for automatic rebuilding.

### Passing the map to Linux

The map goes into the ramdisk as one more file, `/emmc.map`, appended as a second cpio archive
(the kernel unpacks concatenated archives). The kernel command line only says
`bb2droid.storage=emmc`.

### The kernel: SDCC1 with a write fence

A new patch series step registers SDCC1 (the eMMC controller, 8-bit, used by BB10 at 52 MHz)
the way the microSD patch registers SDCC3: on the supply rails BB10 left on (the eMMC is BB10's
system disk, so they are on at every handoff), with the board providing only clocks and the
pad register, and nothing written to the PMIC. It is off unless `bb2droid.storage=emmc`.

The write fence lives in the MMC block driver and decides on every request, data writes,
erases, discards and secure erases alike:

1. **Hard-coded refusals**, before anything else and with no way to switch them off at run
   time: every sector below user0's first sector (partition table, nvram0, cal_work0, the
   unnamed region, dmi0, os0, os1, radio0), the boot areas and RPMB (their block devices are not
   registered at all), and raw commands from user space (`MMC_IOC_CMD` returns `-EPERM`).
2. **Default deny**: until the allow table is loaded, every write is refused.
3. **Allow table**: loaded once from user space through a sysfs file by the ramdisk's first
   step, then sealed; a second load is refused. It holds only the extents of the files Android
   writes, `userdata.img` and `marker.img`, and each must lie inside user0.

A refused request fails with `-EPERM` and is logged once per range.

### The ramdisk: dm-linear devices

A first step in the ramdisk, before Android's first-stage init, reads `/emmc.map`, checks its
checksum and that every extent lies inside user0, loads the allow table into the kernel and
seals it, and creates the `dm-linear` devices from the extents (`CONFIG_BLK_DEV_DM` is
already on): system, vendor and userdata, the firmware area, and the marker file
(writable, named `marker`). `system` and `vendor` are checked for the ext4 magic before they are used.
Android's fstab for the eMMC flavour then names the device-mapper devices instead of the
card's partitions.

### Installer

`installer/bb2droid install --storage emmc` ([installer/README.md](../installer/README.md), "The
internal storage") and the desktop installer's choice "Internal storage (eMMC)": the installer
checks the free space of user0, creates the five files through the phone (`installer/phone/emmc.sh`
with `emmc-map prepare`), writes system and vendor in runs that are read back, writes the marker
file's header on the phone, puts BB10's Wi-Fi, Bluetooth and GPU files into `firmware.img`, proves
the map with `emmc-map verify`, writes the map
into the slot of the release's eMMC boot bundle and places both; the chooser gets `storage=emmc`
and re-checks the map before every start of Android (`bb10/boot-chooser`). Removal deletes the files;
BB10 gets its space back. `tools/release/assemble.py` puts the three files the installer needs for
this (`emmc-map`, `boot-emmc.bundle`, `vendor-emmc.img`) into a release
([tools/release/README.md](../tools/release/README.md), "Android 11 and the internal storage").

## Order of work

| Step | Needs a phone | State |
|---|---|---|
| 1. `bb10/emmc-map`: extents and read-back proof, read-only on the eMMC | yes, for its first run | run on a phone with a 32 MiB test file: map verified through user0 and uda0, unchanged after a restart; files in `/var` are stored unencrypted ([bb10/emmc-map/README.md](../bb10/emmc-map/README.md)) |
| 2. Kernel: SDCC1 registered behind the fence, reading user0 | yes | done in the test configuration (patches 0081, 0082, `q20_emmc=on|rw`): the whole user area reads as mmcblk0, a test file's sectors read back equal to the file |
| 3. Kernel: write fence | yes (on the phone) | done, run on a phone: writes refused before the table is sealed and outside it, RPMB unreachable, 16 MiB written inside a sealed entry and read back from BB10 through its file system; the map unchanged |
| 4. Ramdisk first step: map, allow table, dm-linear devices | no (host test), yes | done, run on a phone ([android/emmc-init](../android/emmc-init/README.md)): the map of the three images accepted, the userdata extents sealed into the table, dm-0, dm-1 and dm-2 created |
| 5. Android flavour `emmc`: fstab on the device-mapper devices | build only | done for Android 11 (`Q20_STORAGE=emmc`), run on a phone: `/system` and `/vendor` mounted read-only, `/data` formatted by Android and mounted; the launcher reached (`sys.boot_completed=1`) with the Adreno driver |
| 6. Installer and boot chooser: create files, copy images, map, re-check at each launch | yes | run on a phone (2026-12-08): the installer placed everything ([walkthrough](emmc-install-guide.md)), a rehearsal of the chooser passed with the map re-checked three times, and a real start through the chooser reached Android 11 with the normal kernel; with the firmware file as dm-3, Wi-Fi works ([boot-time.md](boot-time.md) has the times). Host-tested: `install --storage emmc` (class `Emmc` of the installer tests), the chooser's `storage=emmc` (cases S60-S67 of its host test), the desktop installer's choice. Kernel eMMC support is in `q20_android_defconfig` (patch 0084) |

Steps 1 and 2 only read the eMMC. The first write happens in step 3, and only to the files
of step 1.

### What the first runs on a phone showed (2026-12-08)

- `DCMD_BLK_PARTENTRY` reports user0's first sector as 0; `emmc-map --offset 2883584` is proved
  by the read-back through uda0.
- Files in `/var` are stored unencrypted: Linux reads them as plain sectors.
- msm_sdcc gives every host `MMC_CAP2_INIT_BKOPS`, which would have made the MMC core set
  BKOPS_EN, a persistent card field; the fence takes it out before the card is looked at, and
  the card reported BKOPS_EN unset and left it so.
- The MMC block driver creates `mmcblk0rpmb` and the test init reads it; every switch to RPMB
  was refused by the fence (`CMD6 0x03b30b01`), so the reads failed and nothing reached RPMB.
- A write refused by the fence leaves the page cache with an error that the next `fsync` on the
  device reports; user space has to keep its writes inside the table from the start, as the
  ramdisk step does.
- BB10 stores a 3 GiB image in pieces of about 124 MiB: the three images make 69 extents (53
  for a 6.5 GiB userdata). Partitions on the kernel command line (patch 0083) cannot hold that
  many, so the ramdisk builds the devices with dm-linear instead.
- BB10's own `dd` with `skip=` reads from the start of the device, so it cannot check an extent
  quickly; `emmc-map verify --sample` reads the start and end of each extent instead.
- The kernel takes the panel over as BB10 left it. When BB10's screen timeout has switched the
  screen off during the wait for the watchdog, there is no `/dev/graphics/fb0` and Android's
  composer and SurfaceFlinger restart in a loop. `tools/host-run/handoff.sh` now waits for a key
  press and stops before anything is started if the screen stays off.

Open points of step 6:

- The Boot Chooser app shows "SD card: not found" in this mode; the chooser's info line says
  `storage=emmc` and the map state, which the app does not show yet.
- The installer had to leave the Boot Chooser app out on the first phone (`--without-app`): the
  stock installer service gave no answer. The cause found since, the job object's mode when it
  appeared, is fixed in `device-install.sh` ([installer/README.md](../installer/README.md), "The
  app installer's job object"); the app has not yet been installed on that phone with the fix.

### Android first: the markers (2026-12-11)

With the boot chooser's automatic start (`auto=1`, default Android) the phone behaves as "Android
first": BB10 starts, the chooser counts down and hands over. Two things make that last:

- **Started fine.** Android tells the chooser that a start went well, so the failure count goes
  back to 0 and automatic start does not stop after `max_fails` starts. Before, nothing on the
  internal storage marked a success.
- **Restart to BB10.** The power menu's restart submenu has "Restart to BB10": it leaves a marker
  that keeps the next start of BB10 on BB10, then restarts. A plain restart leaves none, so with
  `auto=1` Android comes back.
- **Power off** (from 0.3.7 on). The kernel's power off is a reset into BB10. When Android shuts down it
  leaves a power-off request in the sector of that marker, and at the start that follows BB10 turns
  the phone off, after a dialog with a countdown; with a cable plugged in, when the cable is
  unplugged (on a phone on 2026-12-24;
  [bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md), "Power off in Android").

- **Update** (from 0.3.7 on). Android prepares a newer release in its own user data and leaves a request, and at
  the start that follows BB10 puts it into `system.img` and `vendor.img`, without a computer
  ([update-from-android.md](update-from-android.md)).

The markers live in `marker.img`, the fifth file: a header with the chooser's secret marker key,
written by the installer on the phone, then one sector per marker, written by Android through the
dm device `marker` (`q20-boot.sh marker` of the Android 11 tree, SystemUI patch
`android/patches/frameworks_base-q20-restart-to-bb10.patch`). The kernel's write fence allows the
file's extents alongside userdata's; its rules are unchanged. The chooser reads the markers at the
next start of BB10 and uses each once by recording its nonce; it never writes the file, so the
file's place on the eMMC and the map stay as the installer left them. Formats and checks:
[bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md), "Markers on the internal storage".
Host-tested (chooser S80 to S85, the installer's `Emmc` class, android/hosttest `Marker`,
q20-emmc-init's map reader and fence lines); not yet run on a phone.

### Growing the user data (2026-12-11)

`userdata.img` can be made bigger after the installation, keeping Android's files: run the
installer again with a larger `--userdata-gib` ([installer/README.md](../installer/README.md),
"Growing the user data"). On BB10, `emmc-map grow` enlarges the file the way `prepare` made it
(`DCMD_FSYS_PREGROW_FILE`, in-place mode, no data written); the new map is proved with
`emmc-map verify` and written into the boot bundle's slot as at installation. At Android's next
start, `q20-boot.sh data-grow` runs before `/data` is mounted: `e2fsck -f -p`, then `resize2fs -f`
to the end of dm-2, and nothing when the sizes already match. The `-f` is needed on the phone, which
has no clock before the mount: `e2fsck` does not record a check made at a time before 2010, so
`resize2fs` would ask for a check right after one. A check that wants a person grows
nothing; after a failed `resize2fs` the file system is checked again and mounted at its old size.
It is never made smaller.

The limit is the kernel's write fence: one allow entry per extent of userdata and of the marker
file (`Q20_EMMC_MAX_EXTENTS`). Patch 0081 made the table 64 entries; BB10 stores the file in
pieces of about 124 MiB (53 extents for 6 GiB on the phone), so about 6 GiB fit. Patch 0153
(2026-12-11) makes it 256, enough for the 12 GiB the installer offers, and changes nothing else in
the fence. The installer plans the pieces before it writes anything and counts the proved map before
it records it, against the table the release says its kernel has (`emmc_fence_entries` in
`release.json`), or 64 when the release does not say. q20-emmc-init reads up to 256 extents in all,
emmc-map up to 4096 per file, and the 16 KiB map slot holds about 300 extent lines.

Host-tested: `emmc-map grow` (its cases in `bb10/emmc-map/hosttest`), the installer's growth,
refusals and resume (class `Emmc`), a grown map in q20-emmc-init's reader, and `data-grow` against a
real ext4 image grown with the computer's e2fsprogs (android/hosttest `DataGrow`). Not yet run on a
phone.
- The installer needs AutoRoot (`/var/addons` and its `btool`), as for the card: on a phone rooted
  only through Development Mode the chooser does not start at boot.
- The release assembler makes the eMMC files (`tools/release/assemble.py --device-tree android-11
  --emmc-ramdisk --emmc-vendor`: the eMMC ramdisk with the map slot, the eMMC bundle,
  `vendor-emmc.img`; [tools/release/README.md](../tools/release/README.md)). That is host-tested; no
  release made this way has been installed on a phone yet.

## Risks

- **A wrong extent overwrites BB10 data.** That is why the map is proved by reading it back,
  re-checked at every launch, and why the kernel accepts writes only inside user0 and only to
  sectors of a table loaded once. The worst case left is BB10's own user data, recoverable by
  BB10's own reset; the boot areas, BB10's OS and the calibration data are out of reach of
  this code.
- **BB10 moving or reusing a file's blocks** after the map was made: covered by the check at
  every launch. Deleting the files from BB10 by hand while their map is installed would make the
  next launch refuse.
- **An eMMC command interrupted by the handoff:** the same exposure upstream already has, a
  QNX file system that sees a power-loss-like stop; QNX6 is built for that.
- **Space:** user0 is BB10's data partition; the installer leaves at least 1 GiB free.
