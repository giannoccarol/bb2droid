<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# microSD card layout and write plan

Android for the BlackBerry Classic lives on a microSD card; the phone's internal storage
keeps BB10. `sdcard.py` computes the layout of a card and the plan of what to write where.

The card in the phone is written by the installer (`installer/bb2droid install`), through the
phone: [`installer/lib/card.py`](../lib/card.py) streams each range of the plan to
[`installer/phone/card.sh`](../phone/card.sh). **Nothing in this folder writes to a card, a card
reader or a disk of the computer.**

| File | Purpose |
|---|---|
| `sdcard.py` | Computes the layout, makes the write plan, emits one range of it on standard output, applies a plan to an ordinary file. Python 3.8+, standard library only |
| `sdcard-write.sh` | Small wrapper for tests and for making a card image file: `plan`, `show`, `write file:<path>`, `verify file:<path>`. The only target is an ordinary file; a path under `/dev` is refused |

## Card layout

MBR partition table; all partitions aligned to 4 MiB. It must agree with
`rootdir/etc/fstab.classic` in the device tree.

| Partition | Type | Size | Contents |
|---|---|---|---|
| (none) | | MiB 1 to 3 | The firmware area: the phone's own BB10 Wi-Fi firmware, Wi-Fi calibration file, Bluetooth patch file and GPU microcode for chips of patch level 5, put there on the phone by the installer ([`installer/phone/firmware.sh`](../phone/firmware.sh), which describes the format) and read by Android at boot. Outside every partition; no run of a plan writes here, and every card of this layout has it because p1 starts at MiB 4 |
| p1 | FAT32 (0x0C) | 256 MiB | The partition BB10 sees. It has to exist: BB10 reading the card is what keeps the card powered at the moment Android takes over |
| p2 | Linux (0x83) | 3 GiB | `system` |
| p3 | Linux (0x83) | 256 MiB | `vendor` |
| p4 | Linux (0x83) | the rest | `userdata`; Android formats it on first boot when its beginning is zero |

Only the parts of the images that hold data are sent (the ext4 block bitmaps decide; see
the comment at the top of `sdcard.py`), which is typically about a third of the 3.3 GiB.

## Making a card image file

```sh
installer/sdcard/sdcard-write.sh plan --card-mib 15000 --system system.img --vendor vendor.img
installer/sdcard/sdcard-write.sh show
installer/sdcard/sdcard-write.sh write  file:/path/to/card.img    # a sparse file of the card's size
installer/sdcard/sdcard-write.sh verify file:/path/to/card.img
```

The plan is kept in `installer/sdcard/out/work/` (override with `BB2DROID_SD_WORK`).

## Tests

No test writes to a device.

```sh
python3 -I installer/sdcard/sdcard.py selftest       # MBR, FAT32, cksum, layout checks
python3 -I installer/sdcard/sdcard.py verify-sparse plan.json   # needs e2fsprogs: e2fsck -fn on the result
installer/hosttest/run.sh                             # the installer's tests write a card file through the fake phone
```
