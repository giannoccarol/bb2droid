<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# emmc-update: an update left by Android, read and written under BB10

`emmc-update` is a BB10 (QNX armle-v7) command-line tool for the installation on the internal
storage ([docs/emmc-install.md](../../docs/emmc-install.md)). Android prepares an update of itself
and leaves it in its own user data; this tool finds it there and puts the new parts into
`system.img` and `vendor.img`. The whole way of an update is in
[docs/update-from-android.md](../../docs/update-from-android.md). The boot chooser and its worker
(`installer/phone/update.sh`) call the tool; nobody needs to do it by hand.

It uses [`bb10/common/toolio.h`](../common/toolio.h) for its output and
[`bb10/common/sha256.h`](../common/sha256.h), like the other BB10-side tools.

## Why it can work

Linux cannot write BB10's QNX6 and BB10 cannot read Android's ext4, so the two share no file. But
Android's `/data` is one file of BB10's, `userdata.img`, and Linux can say where in it a file of
`/data` lies (FIEMAP). So Android puts everything the update needs into one file, the **stage**, and
writes down where the bytes of the stage lie in `userdata.img`: the **plan**. The plan is in
`marker.img` from sector 64 on; its SHA-256 is in the marker of sector 2, which the boot chooser
checks with the marker key.

## Commands

```
emmc-update [-l logfile] <command>
```

| Command | What it does |
|---|---|
| `plan <bytes> <sum> <file>` | Copies the plan out of `marker.img` into a new file of the stage folder, if it has this SHA-256 |
| `show <plan>` | Reads the plan and says what it holds |
| `check <plan>` | Reads every part the plan names and compares its SHA-256. Writes nothing |
| `extract <plan> <name> <file>` | One of the plan's small files, into a new file of the stage folder |
| `apply <plan>` | The parts of the images into `system.img` and `vendor.img`, each checked in memory before it is written. Then both images are read back as a whole and compared with the plan |
| `verify <plan>` | Only that last comparison |
| `fill <bundle> <map> <file>` | A boot bundle with this phone's eMMC map in its empty slot, as a new file (what `installer/lib/emmc.py` does on a computer) |

Every line is written unbuffered. The last line is always
`EMMCUPDATE RESULT rc=<exit code> <verdict>`; `apply`, `check` and `verify` also write
`EMMCUPDATE progress <what> <MiB done> <MiB in all>`, which the boot chooser shows. With `-l` every
line also goes to the log file, which must be a regular file or not exist yet.

| Exit code | Meaning |
|---|---|
| 0 | success |
| 1 | usage error |
| 2 | a read or a write failed; errno is in the output |
| 3 | something is not what the plan says: a SHA-256 differs |
| 6 | refused: a plan that is not well formed, a file that is not what it must be |

`apply` can be repeated: a part that is in place already is not written again. So an update that was
cut short goes on where it was.

## The plan

Text, up to the end of `marker.img` (1 MiB). Numbers are decimal bytes, sums are
SHA-256 in lower case, and everything is in a fixed order:

```
BB2DROID-UPDATE 1
from 0.3.7-testkeys
to 0.3.8-testkeys standard
stage 402653184
piece 0 1207959552 134217728
piece 134217728 2281701376 268435456
image system 1258291200 <sum of the whole image afterwards>
image vendor 134217728 <sum of the whole image afterwards>
run system 0 4096 0 <sum>
run system 819200 1048576 4096 <sum>
run vendor 0 4096 1052672 <sum>
file update.sh 13337 1056768 <sum>
end 12
```

- `piece <offset in the stage> <offset in userdata.img> <bytes>`: where the stage lies. In order and
  without a gap, up to 4096.
- `image`: both images, with their size and the SHA-256 they have afterwards.
- `run <image> <offset in the image> <bytes> <offset in the stage> <sum>`: a changed part, at most
  1 MiB, up to 4096 of them, sorted and without overlap.
- `file <name> <bytes> <offset in the stage> <sum>`: a small file of the new release, at most 16 MiB,
  up to 32.
- `end`: the number of lines above it.

A plan without a `run` or a `file` is a plan too: a release can bring the images that are there already, and the plan of
the way back names no files.

A plan with anything else in it, or with a number that leads outside its file, is refused as a whole.

## What it can write to

- `system.img` and `vendor.img` in `/var/bb2droid/emmc`, by constant names. They must be regular files
  in the file system's in-place mode, so that they stay on the sectors the kernel's map names; their
  size does not change.
- New files in `/var/addons/bb2droid/stage`, created with `O_EXCL`.

`userdata.img` and `marker.img` are only ever read. No device node is opened: not the eMMC, and so
neither its boot areas nor the modem's calibration data. `build.sh` checks that on the linked image at
every build: an allow list of imported symbols, no privileged or coprocessor instruction, and the
flags of every `open()` call site.

## Build

```
bb10/emmc-update/build.sh
```

Inputs under `local/` as for the other BB10 tools ([docs/building.md](../../docs/building.md)).
Output: `bb10/emmc-update/out/emmc-update` and its SHA-256.

## Host test

```
bb10/emmc-update/hosttest/build-and-run.sh
```

A logic test only: it builds the tool natively for Linux in the `bb2droid-bb10-build` container
against [`hosttest/shim/shim.h`](hosttest/shim/shim.h) and runs [`hosttest/cases.py`](hosttest/cases.py):
every command, a stage in several pieces, an update cut short and repeated, a damaged stage, plan and
image, and every kind of refusal. The Android side's own tests
(`devices/classic/android-11/device/update/hosttest`) build this tool too and let it apply what
`q20-update` prepared. Neither says anything about QNX6 or the real eMMC.
