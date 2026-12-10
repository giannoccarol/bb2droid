<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# cal-check: is everything below user0 unchanged at the end of a Linux run?

A developer tool, published as is and unsupported. Issue
[#42](https://github.com/meowingwhitey/bb2droid/issues/42) asks that the modem's calibration
partitions be byte-identical before and after any modem work. This is check C of the telephony
plan ([docs/hardware/telephony.md](../../docs/hardware/telephony.md)).

BB10 writes `cal_work0` all the time, so a comparison between two BB10 boots says nothing. The
check is made within one Linux run instead: hashes of every area below `user0` are taken before
the modem work starts and again before the phone goes back to BB10. Those areas are, from
[docs/research/emmc.md](../../docs/research/emmc.md):

| Name | First sector | Sectors | What |
|---|---|---|---|
| `ptable` | 0 | 128 | RIM partition table (at sector 40) |
| `nvram0` | 128 | 8064 | per-phone data |
| `cal_work0` | 8192 | 73728 | modem calibration, a QNX file system |
| `unnamed` | 81920 | 114688 | per-phone record and its protected copy |
| `dmi0` | 196608 | 65536 | |
| `os0`, `os1` | 262144, 1310720 | 1048576 each | BB10 OS slots |
| `radio0` | 2359296 | 524288 | modem firmware |

Together 2883584 sectors, about 1.4 GiB, read once per pass. The kernel's write fence already
refuses every write below `user0` ([docs/emmc-install.md](../../docs/emmc-install.md)); this check
verifies that on the disk. The boot areas are separate hardware partitions, permanently
write-protected, and not part of the user area.

| File | Purpose |
|---|---|
| `cal-check.sh` | Runs on the phone as root, under a dev Android image's root shell (mksh and toybox) or the test kernel's initramfs shell (busybox) |
| `serial-cal.py` | Runs on the host: copies `cal-check.sh` to the phone over the USB serial root shell, checks it with md5sum, runs one step, passes the `CALCHECK` lines on |
| `hosttest/` | Host test: a sparse file stands in for the eMMC |

## What it does and does not do

- It reads the whole-disk node (`/dev/block/mmcblk0` under Android, `/dev/mmcblk0` in the test
  shell) with `dd if=` only, after checking that the node is this phone's eMMC: type `MMC` and
  30777344 sectors, the size of the user area, as `android/emmc-init` checks it. Any other disk
  (a microSD card, for example) is refused.
- It keeps the hashes in a file in RAM on the phone (`/tmp` when that is a RAM file system, else
  `/mnt` or `/dev`, which are tmpfs under Android), readable by root only. They go away at the next
  restart, which is why `save` and `compare` belong to one Linux run.
- It never prints a hash: a hash of per-phone data identifies the phone. It prints `same` or the
  names of the ranges that changed.
- It writes nothing else: no eMMC sector, no setting.

## Steps

```sh
sh cal-check.sh check     # device, size and type, where the state goes; reads no sector
sh cal-check.sh save      # hashes every range into the RAM state; refuses when one exists
sh cal-check.sh compare   # hashes again: "CALCHECK same (...)" or "CALCHECK changed <names>"
sh cal-check.sh forget    # removes the state
```

Over the USB serial root shell, from the repository root:

```sh
python3 -I tools/cal-check/serial-cal.py --port <port> --dir /data/local/tmp check    # Android
python3 -I tools/cal-check/serial-cal.py --port <port> save                           # test shell (/tmp)
```

`--dir` is where the script is copied; Android has no `/tmp`. The script and its state stay on
the phone until the next restart (`/data/local/tmp/cal-check.sh` stays until it is deleted).

| Output | Meaning |
|---|---|
| `CALCHECK check size and type ok ...` | the node is this phone's eMMC |
| `CALCHECK check state=<file> fs=<type>` | where the hashes will go (a RAM file system) |
| `CALCHECK saved 8 ranges, 2883584 sectors, in <n> s` | the baseline is taken |
| `CALCHECK same (8 ranges, ...)` | nothing below `user0` changed since `save` |
| `CALCHECK changed <names>` | those ranges changed since `save`: stop all modem work and report the names |
| `CALCHECK FAIL <reason>` | nothing was compared; the reason says why |

## Host test

```sh
sh tools/cal-check/hosttest/run.sh
```

It runs `cal-check.sh` under every shell of `sh`, `dash`, `ksh`, `mksh` and busybox that is
installed, against a sparse file with a fake sysfs folder, and `serial-cal.py` over a
pseudo-terminal. Android's mksh with toybox and the phone's busybox 1.22 are not the host's
shells; the first run on the phone is `check`, then a `save` and an immediate `compare` (the dry
run), which must print `same`.
