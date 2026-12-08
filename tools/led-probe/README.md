<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# led-probe

Developer tool for bringing up the notification LED, published as it is. One read-only script
that shows, on a BlackBerry Classic running stock BB10, the PMIC registers that could drive the
LED: the PM8922's RGB driver, its light pulse generator (LPG), the PM8921 LED sinks (absent on a
PM8922) and the keypad backlight block. Run once with the LED dark and once while BB10 lights
or blinks it, the registers that change with the LED are its controls. That confirms, or rules
out, the registers the kernel's `q20_led=` switch (`CONFIG_Q20_LED`,
[`kernel/msm8960`](../../kernel/msm8960/README.md)) writes, before anything is written. Nothing
in the handoff or in Android depends on it. [docs/hardware/notification-led.md](../../docs/hardware/notification-led.md)
has the evidence and the whole test on the phone.

| File | Purpose |
|---|---|
| `bb10-led-state.sh` | Runs on BB10 as root, fed on standard input. Samples 26 PMIC registers through `physmem-read` and prints them decoded, then a summary of the values each register took |
| `hosttest/run.sh` | Host test of the script with a fake reader |
| `hosttest/fake-physmem-read.py` | Fake `physmem-read` for the host test. Never copied to a phone |

On Linux the PMIC cannot be read from user space; the test kernel reads the same RGB driver and
LPG registers itself with `q20_led=probe` (kernel log lines `q20: led:` and
`/sys/devices/platform/q20-led/regs`).

## What it will not do

- It writes no register, RAM or PMIC. It calls only the `ssbi` subcommand of `physmem-read`
  (built in [`bb10/physmem-read`](../../bb10/physmem-read/README.md), at
  `/var/rootdata/bb2droid/physmem-read` on the phone), which uses the PMIC server's single "read
  byte" command.
- The LPG control registers `0x13C`-`0x142` show the bank `0x143` selects, and selecting another
  bank is a write, so only the bank BB10 left selected is decoded. Which channel is in use shows
  in the enable bits of `0x130` and `0x144` (bit n is channel n).
- `physmem-read` is executed only when its checksum equals `BB2DROID_LED_PROBE_CKSUM` and
  PathTrust reports it as trusted. The script does not register it; the `trust` stage of
  [`tools/register-dump/device-regdump.sh`](../register-dump/README.md) does.

## Running it

`ssh` stands for whatever gives you a root shell that accepts a script on standard input:

```sh
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
S=tools/led-probe/bb10-led-state.sh
ssh <phone> 'sh -s check' < $S                                            # no hardware
ssh <phone> "BB2DROID_LED_PROBE_CKSUM=$SUM sh -s sample dark 5 1" < $S > dark.txt
ssh <phone> "BB2DROID_LED_PROBE_CKSUM=$SUM sh -s sample blink 40 0" < $S > blink.txt
ssh <phone> 'sh -s lastlog' < $S                                          # after a hang
```

For the `blink` run, make BB10 light the LED first (for example a new message or a missed call,
with a notification setting that uses the LED) and keep it going; `pause` 0 takes the samples back to back so that
both phases of a blink are caught.

Output lines are `LEDPROBE <label> sample=<i>/<n> <kind> key=value ...`, kind `raw` (every
register as `<address>=<value>`), `model`, `rgb`, `lpg`, `pm8921_sinks` or `kpdbl`. After the
last sample comes one `LEDPROBE <label> summary reg=<address> values=<value>:<count>,...` line per
register, marked `CHANGES` when the register took more than one value, then `LEDPROBE VERDICT
sample ok`. A failed read stops the run with the raw `physmem-read` lines of that run, `FAIL
physmem-read rc=<rc>` and `LEDPROBE VERDICT sample stopped at sample <i>`. The output holds
register values only; read it all the same before you share it.

What to look for: in the `blink` summary, the registers marked `CHANGES` that are steady in the
`dark` one. If `0x12D` and `0x12E` change with the colour bits (bit 2 red, 1 green, 0 blue), the
kernel's registers are the right ones. If only `0x130`, `0x144` or the LPG control registers
change, BB10 blinks the LED through an LPG channel, and the bits that change name the channel.
If none of the 26 changes, the LED is driven from somewhere else and `q20_led=on` must not be
used.

## Testing

```sh
sh tools/led-probe/hosttest/run.sh
```

Needs `sh`, `ksh`, `awk` and Python 3 on the host; no phone and no Docker. Last line `HOSTTEST
pass=<n> fail=0`. It checks the script statically (no write of any kind, `physmem-read` only
with `ssbi` and the log, only the five listed reads, the commands the BB10 shell has), runs a
copy with only its paths changed against the fake reader, and checks the refusals (bad label,
no or wrong checksum, untrusted reader), the decoding of a dark LED and of a planted blink (red
on, LPG channel 5 with a 9-bit PWM value), the summary, a failed read and the access record.
The host's `ksh` and `awk` are not the phone's QNX `sh` and `awk`. Test output goes to
`out/work/hosttest/`.
