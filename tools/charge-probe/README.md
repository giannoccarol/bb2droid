<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# charge-probe

Developer tools for the charge control of the kernel (`q20_chg=`, see the "Charge control"
section of [kernel/msm8960/README.md](../../kernel/msm8960/README.md)), published as they are. Two
read-only scripts: one shows the PM8922 charger registers while stock BB10 is in charge, the
other watches charging under Linux during the supervised phone test and says when to pull the
cable. Nothing in the handoff or in Android depends on them.

| File | Purpose |
|---|---|
| `bb10-charger-state.sh` | Runs on BB10 as root, fed on standard input. Reads the 25 charger registers the kernel reads after the handoff (and `0x20A`, the comparator override) through `physmem-read ssbi`, decodes them and says which of them changed between samples |
| `linux-charge-watch.sh` | Runs in the root shell of the phone under Linux (Android's root shell of the development configuration, or the test kernel's busybox shell). Every few seconds one line from `/proc/q20_batt` and `/sys/class/power_supply`, and an `ALERT` line when something is outside what the test allows |
| `hosttest/run.sh` | Host test of both, with the fake `physmem-read` of `tools/audio-probe/hosttest` and a fake `/proc` and `/sys` tree |

## What they will not do

- Neither writes a register, the PMIC, a file or a `/proc` or `/sys` node. The BB10 script only
  calls the `ssbi` subcommand of `physmem-read` (built in
  [`bb10/physmem-read`](../../bb10/physmem-read/README.md), at
  `/var/rootdata/bb2droid/physmem-read` on the phone), which reads one byte at a time through the
  stock PMIC server; the Linux script only calls `cat` and `sleep`.
- The charger's interrupt status blocks (USB valid, fast charge, end of charge, battery hot or
  cold) are not read on BB10: that takes a block select write. Under Linux the kernel reads them
  with `q20_batt=...,rt`, and `/proc/q20_batt` shows them.
- `0x20A` (COMPARATOR_OVERRIDE) is banked: a read shows the bank its last writer selected. The
  script decodes that bank only; whether BB10 overrides the hot and cold comparators both cannot
  be told read-only.
- `physmem-read` is executed only when its checksum equals `BB2DROID_CHARGE_PROBE_CKSUM` and
  PathTrust reports it as trusted. The script does not register it; the `trust` stage of
  [`tools/register-dump/device-regdump.sh`](../register-dump/README.md) does.
- The Linux script does not stop charging. When it prints `ALERT`, the person at the desk pulls
  the cable or writes `chg=stop` to `/proc/q20_batt`.

## Running it

BB10 (`ssh` stands for whatever gives you a root shell that accepts a script on standard input):

```sh
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
S=tools/charge-probe/bb10-charger-state.sh
ssh <phone> 'sh -s check' < $S                                          # no hardware
ssh <phone> "BB2DROID_CHARGE_PROBE_CKSUM=$SUM sh -s sample 3 10" < $S    # three samples, 10 s apart
ssh <phone> 'sh -s lastlog' < $S                                        # after a hang
```

Run `sample` once with the cable out, once with it in while BB10 shows charging, and once
right before a handoff. Output lines are `CHGPROBE sample=<i>/<n> raw|charger|limits|temperature
key=value ...` and `CHGPROBE summary`, ending in `CHGPROBE VERDICT sample ok`. The `raw` line has
the format of the `charger-found:` line of `/proc/q20_batt`, so the two can be compared by eye.

Linux, in the USB root shell (send it with `tools/host-run/serial-cmd.sh`, or paste it: it has no
tab characters):

```sh
sh linux-charge-watch.sh 360 10          # one hour, every 10 s
```

Output lines are `CHGWATCH sample=<i> ... temp_c=... cell_mv=... cell_ma=... charge_dis=...
ibat_max_ma=... vdd_max_mv=... band=... ceiling_ma=... ceiling_mv=... sim_dc=...`, `CHGWATCH ALERT ...`, and at
the end `CHGWATCH VERDICT samples=<n> alerts=<k>` (exit status 1 when an alert was printed). It
alerts at 45 C, above 4360 mV, more than 100 mA above the ceiling of `q20_chg=limit` (1075 mA
without it), on current into the cell while `charge_dis=1` or outside 6-53 C, when IBAT_MAX or
VDD_MAX reads above the ceiling, and when `/proc/q20_batt` or the battery node cannot be read.
The output names no device identifier, but save it yourself and read it before you share it.

## Host test

```sh
sh tools/charge-probe/hosttest/run.sh
```

Needs Python 3. With `ksh` the BB10 script runs under it; without, under the host `sh` with a
stand-in for ksh's `print` built-in, and the test says so. With `dash` the Linux script is also
run under it. The host's shells and awk are not the phone's QNX shell and awk, Android's mksh or
the test kernel's busybox: a passing test says nothing about the phone.
