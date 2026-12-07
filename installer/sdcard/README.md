<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# microSD card writer

Android for the BlackBerry Classic lives on a microSD card; the phone's internal storage
keeps BB10. These scripts lay out a card and write the built `system` and `vendor` images
to it.

> **WARNING: `sdcard-write.sh write` erases its target.** It replaces the partition table
> and overwrites the card. With the target `mac:diskN` it writes to the raw disk
> `/dev/rdiskN` with `sudo dd`; if you name the wrong disk, that disk is destroyed. Run
> `diskutil list` immediately before every use and read the disk name from it. Back up
> anything on the card first.

| File | Runs on | Purpose |
|---|---|---|
| `sdcard.py` | build container (or any Python 3.8+) | Computes the layout, makes the write plan, emits one range of it on standard output. Never writes to a card |
| `sdcard-write.sh` | Mac | Drives the write: asks `sdcard.py` for each range and pipes it to the target, reads it back and compares checksums |
| `sdcard-put.sh` | the phone, under BB10 | Receives one range and writes it to the card in the phone (target `qnx` only) |

## Card layout

MBR partition table; all partitions aligned to 4 MiB. It must agree with
`rootdir/etc/fstab.classic` in the device tree.

| Partition | Type | Size | Contents |
|---|---|---|---|
| p1 | FAT32 (0x0C) | 256 MiB | The partition BB10 sees. It has to exist: BB10 reading the card is what keeps the card powered at the moment Android takes over |
| p2 | Linux (0x83) | 3 GiB | `system` |
| p3 | Linux (0x83) | 256 MiB | `vendor` |
| p4 | Linux (0x83) | the rest | `userdata`; Android formats it on first boot when its beginning is zero |

Only the parts of the images that hold data are sent (the ext4 block bitmaps decide; see
the comment at the top of `sdcard.py`), which is typically about a third of the 3.3 GiB.

## Inputs

- The Docker image `bb2droid-android-build` and the volume `bb2droid-android-out` with a finished
  build (`android/README.md`). The images are read from the volume; they are not copied to
  the host.
- For the target `qnx`: `BB2DROID_SSH`, the path of a command that runs its one argument in a
  root shell on the phone and passes standard input through. There is no default.

## Use

From the repository root:

```sh
diskutil list                                             # find the card, e.g. disk4
installer/sdcard/sdcard-write.sh size  mac:disk4          # prints card_bytes=...
installer/sdcard/sdcard-write.sh plan  --card-bytes <that number>
installer/sdcard/sdcard-write.sh show                     # layout, ranges, amount to send
installer/sdcard/sdcard-write.sh write mac:disk4          # asks you to type the disk name
installer/sdcard/sdcard-write.sh verify mac:disk4         # optional: read everything back
```

By default `write` skips two ranges, because writing them destroys data that a card in
use holds:

- `BB2DROID_SD_WIPE_DATA=1` also zeroes the beginning of p4, which **erases all Android user
  data**;
- `BB2DROID_SD_WIPE_FAT=1` also writes an empty FAT32 file system to p1, which **erases what
  BB10 keeps on the card**.

**A card that is written for the first time needs both**, otherwise p1 has no file system
and p4 is not recognised as empty. For a later update of `system` and `vendor` on a card
in use, set neither.

After an interruption, continue with `write <target> --from <id>`. `--only <id,...>`
writes selected ranges. The plan and the logs are kept in `installer/sdcard/out/work/`
(override with `BB2DROID_SD_WORK`). All variables are listed at the top of `sdcard-write.sh`.

## Safety checks

For `mac:diskN`, before anything is written:

1. The target must have the form `diskN`; a partition (`disk4s1`) or a path is refused.
2. `diskutil info` must report the disk as **external** and as a **whole disk**.
3. Its size must be readable and **at most 64 GiB**.
4. Its size in bytes must **equal the card size in the plan**.
5. You must **type the disk name** again (skipped only with `BB2DROID_SD_YES=1`).
6. `diskutil unmountDisk` must succeed.

While writing: `sdcard.py emit` recomputes the sha256 of each range and fails if the image
changed since the plan was made; each range is read back from the card and its POSIX
cksum and length are compared with the plan; the first mismatch stops the run. The card
is ejected at the end.

These checks cannot tell two external disks of the same size apart. The typed confirmation
is the last line of defence, which is why `BB2DROID_SD_YES=1` should not be used with a
`mac:` target.

For `qnx`, `sdcard-put.sh` on the phone accepts exactly one device, `/dev/emmc/sd0` (the
card), and refuses every other name, so the internal storage cannot be addressed. It
refuses to write while a partition of the card is mounted, checks that the card size
equals the plan by reading, refuses a range that extends past the card, and reads each
range back. The uploaded script is compared by cksum with the local one before use.

## Tests

No test writes to a device.

```sh
python3 -I installer/sdcard/sdcard.py selftest       # MBR, FAT32, cksum, layout checks
bash -n installer/sdcard/sdcard-write.sh && sh -n installer/sdcard/sdcard-put.sh
installer/sdcard/sdcard-write.sh verify-sparse        # needs the build volume; e2fsck in the container
```

`sdcard-write.sh write file:<path>` writes a card image to an ordinary file, and
`BB2DROID_SD_TEST=1 sh sdcard-put.sh ...` accepts an ordinary file outside `/dev` in place of
the card; both exercise the write and read-back paths without a device.
