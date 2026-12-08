<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# thermal-probe

Developer tools for the SoC temperature read-out, published as they are. Two read-only scripts:
one for stock BB10, one for a root shell on Linux after the handoff. They give the numbers the
calibration of the TSENS sensors depends on: the calibration bytes in the fuses as BB10 and as
the kernel read them, the sensor codes on both sides at the same load, and what the kernel's
battery and thermal board code made of them (`q20_thermal=`, patches 0050 and 0089,
[`kernel/msm8960`](../../kernel/msm8960/README.md)). The test plan that uses them is in
[docs/hardware/thermal.md](../../docs/hardware/thermal.md). Nothing in the handoff or in Android
depends on them.

| File | Purpose |
|---|---|
| `bb10-thermal-state.sh` | Runs on BB10 as root, fed on standard input. `fuses`: the ten TSENS calibration bytes of QFPROM; `tsens`: the TSENS registers and the PMIC over-temperature alarm, in samples, with degrees when the bytes are given; `pps`: BB10's PPS objects whose name says thermal, temperature or battery (exploratory) |
| `linux-thermal-state.sh` | Runs in the root shell of Linux (busybox or toybox). `state`: the kernel's lines, `/proc/q20_batt`, `tsens_calibration` and the thermal zones; `fuse`: the kernel reads the fuses in kernel mode and only shows them; `devmem`: TSENS and the fuses read from user mode (test kernel only) |
| `hosttest/run.sh` | Host test of both, with a fake `physmem-read`, fake `devmem` and `dmesg`, and fake `/proc` and `/sys` |
| `hosttest/fake-physmem-read.py` | Fake `physmem-read` for the host test. Never copied to a phone |

## What they will not do

- Neither writes a register, RAM, a fuse or the PMIC. The BB10 script only calls the `peek` and
  `ssbi` subcommands of `physmem-read` (built in
  [`bb10/physmem-read`](../../bb10/physmem-read/README.md), at
  `/var/rootdata/bb2droid/physmem-read` on the phone), at the addresses listed at its top; the
  Linux script calls `devmem` with an address and a width only. Its one write is the word `fuse`
  into `/proc/q20_batt`, which makes the kernel read QFPROM (patch 0089).
- `physmem-read` is executed only when its checksum equals `BB2DROID_THERMAL_PROBE_CKSUM` and
  PathTrust reports it as trusted. The script does not register it; the `trust` stage of
  [`tools/register-dump/device-regdump.sh`](../register-dump/README.md) does.
- The fuse reads are risky in one way: they are the first reads of QFPROM on this phone. On
  BB10 they run in user mode, and this SoC answers some unprivileged reads with a constant (the
  Krait ACC and SAW2 blocks do), so BB10's bytes count only when the kernel's kernel-mode read
  gives the same. A read that a protection unit refuses ends in a fault (`rc=4`), or in a reset
  into BB10.

## Running it

BB10 (`ssh` stands for whatever gives you a root shell that accepts a script on standard input):

```sh
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
S=tools/thermal-probe/bb10-thermal-state.sh
ssh <phone> 'sh -s check' < $S                                          # no hardware
ssh <phone> "BB2DROID_THERMAL_PROBE_CKSUM=$SUM sh -s fuses" < $S          # prints cal=b0,...,b4
ssh <phone> "BB2DROID_THERMAL_PROBE_CKSUM=$SUM sh -s tsens 5 2 cal=<b0,...,b4>" < $S
ssh <phone> 'sh -s pps' < $S
ssh <phone> 'sh -s lastlog' < $S                                        # after a hang
```

Linux: copy the script to the phone or paste it (it has no tab characters) and run
`sh linux-thermal-state.sh`, then `sh linux-thermal-state.sh fuse`, and on the test kernel
`sh linux-thermal-state.sh devmem`.

Output is one item per line, `THERMALPROBE <what> key=value ...`. Degrees are
30 C + (code - byte) x 0.910 C, the conversion of `msm8960_tsens.c` with the slope of
`board-8960.c`. The output names no device identifier, but save it yourself and read it before
you share it.

## Test

```sh
sh tools/thermal-probe/hosttest/run.sh
```

Needs ksh (the BB10 script is run under it), Python 3 and awk; dash is used when present. The last
line is `THERMALPROBE-HOSTTEST pass=N fail=0`. The host's shells and awk are not the phone's QNX
shell and awk or the test kernel's busybox, so a passing test says nothing about the phone.
