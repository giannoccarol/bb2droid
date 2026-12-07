<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# audio-probe

Developer tools for bringing up audio, published as they are. Two read-only scripts that show
the state of the audio hardware of a BlackBerry Classic: one for stock BB10, one for the root
shell of the test kernel after the handoff. Together with the kernel's `q20_audio=` switch
(`CONFIG_Q20_AUDIO_PROBE`, [`kernel/msm8960`](../../kernel/msm8960/README.md)) they answer the
questions the first audio step depends on: does the SLIMbus clock run at the handoff, which
PM GPIO drives the speaker amplifier and with which polarity, and does the WCD9310 codec
answer on SLIMbus once Linux is its manager. Nothing in the handoff or in Android depends on
them.

| File | Purpose |
|---|---|
| `bb10-audio-state.sh` | Runs on BB10 as root, fed on standard input. Samples the audio clocks, TLMM 59-62, the codec rails and PM GPIO 18 and 34 through `physmem-read` |
| `linux-audio-state.sh` | Runs in the root shell of the test kernel. The kernel's `q20: audio` lines, the same clocks and pins through `devmem`, the SLIMbus manager registers while its clock runs, and register 0x0B of the headset chip |
| `hosttest/run.sh` | Host test of both scripts with fake readers |
| `hosttest/fake-physmem-read.py` | Fake `physmem-read` for the host test. Never copied to a phone |

## What they will not do

- Neither writes a register, RAM, the PMIC or an I2C device. The BB10 script only calls the
  `peek`, `tlmm` and `ssbi` subcommands of `physmem-read` (built in
  [`bb10/physmem-read`](../../bb10/physmem-read/README.md), at
  `/var/rootdata/bb2droid/physmem-read` on the phone); the Linux script only calls `devmem` with an
  address and `i2cget` for one register.
- The SLIMbus block (`0x28080000`) is never read on BB10, and on Linux only right after the
  SLIMbus core clock's status bit was seen set: reading a block whose clock is off stalls the bus
  and the watchdog returns the phone to BB10. The check and the read are separate commands, so a
  clock that stops in between is not caught.
- A PM GPIO register shows the bank its last writer selected; selecting another bank is a write.
  The BB10 script therefore decodes only the bank it finds, and the level of PM GPIO 18 is known
  only in the samples where that is bank 1. On Linux the PMIC cannot be read from user space: the
  kernel logs the PMIC state itself (`q20_audio=state` or `probe`).
- Of the headset chip only register 0x0B is read (a vendor ID on the Maxim part); its status
  registers clear when read.
- `physmem-read` is executed only when its checksum equals `BB2DROID_AUDIO_PROBE_CKSUM` and
  PathTrust reports it as trusted. The script does not register it; the `trust` stage of
  [`tools/register-dump/device-regdump.sh`](../register-dump/README.md) does.

## Running it

BB10 (`ssh` stands for whatever gives you a root shell that accepts a script on standard input):

```sh
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
S=tools/audio-probe/bb10-audio-state.sh
ssh <phone> 'sh -s check' < $S                                       # no hardware
ssh <phone> "BB2DROID_AUDIO_PROBE_CKSUM=$SUM sh -s sample 10 1" < $S   # quiet phone
ssh <phone> "BB2DROID_AUDIO_PROBE_CKSUM=$SUM sh -s sample 20 0" < $S   # while a sound plays on the speaker
ssh <phone> 'sh -s lastlog' < $S                                     # after a hang
```

Linux: the test kernel (`q20_android_test_defconfig`) has `/dev/mem`; busybox and the Android
toybox both have `devmem`. Copy the script to the phone (or paste it: it has no tab characters)
and run `sh linux-audio-state.sh` in the root shell.

Output is one item per line, `AUDIOPROBE <what> key=value ...`. Fields are decoded only where
their meaning is known from the msm-3.4 drivers (`clock-8960.c`, `clock-local.h`,
`pm8xxx-gpio.c`, `pm8xxx-regulator.c`, `gpio-msm-v2.c`, `slim-msm-ctrl.c`); everything else is
raw. `khz_if_on` is the rate the clock settings give, with PLL4 taken as 491.52 MHz when its L
value is 0x12 and 393.216 MHz otherwise, as `clock-8960.c` does. The output names no device
identifier, but save it yourself and read it before you share it.

## Testing

```sh
sh tools/audio-probe/hosttest/run.sh
```

Needs `sh`, `ksh`, `awk` and Python 3 on the host; no phone and no Docker. Last line
`HOSTTEST pass=<n> fail=0`. It checks both scripts statically (no write of any kind, the
commands the BB10 shell has, no tab characters in the Linux script), runs a copy of each with
only its paths changed against fake readers, and inspects what they asked for. The host's
shells and `awk` are not the phone's QNX `sh` and `awk` or the busybox of the test kernel.
`BB2DROID_AUDIO_SH` names another shell for the Linux script; note that a busybox built with
its applets preferred runs its own `devmem` and `dmesg` instead of the fakes. Test output goes
to `out/work/hosttest/`.
