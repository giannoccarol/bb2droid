<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# audio-probe

Developer tools for bringing up audio, published as they are. Two read-only scripts that show
the state of the audio hardware of a BlackBerry Classic: one for stock BB10, one for the root
shell of the test kernel after the handoff. A third read-only BB10 script, the amplifier finder,
samples every pin and PMIC control that could switch the speaker amplifier, and a host tool
compares its runs. A fourth read-only script, for the Linux shell, reads the headset chip and
watches its jack status. Together with the kernel's `q20_audio=` switch
(`CONFIG_Q20_AUDIO_PROBE`, [`kernel/msm8960`](../../kernel/msm8960/README.md)) they answer the
questions the first audio step depends on: does the SLIMbus clock run at the handoff, which
PM GPIO drives the speaker amplifier and with which polarity, and does the WCD9310 codec
answer on SLIMbus once Linux is its manager. Nothing in the handoff or in Android depends on
them.

| File | Purpose |
|---|---|
| `bb10-audio-state.sh` | Runs on BB10 as root, fed on standard input. Samples the audio clocks, TLMM 59-62, the codec rails and PM GPIO 18 and 34 through `physmem-read` |
| `linux-audio-state.sh` | Runs in the root shell of the test kernel. The kernel's `q20: audio` lines, the same clocks and pins through `devmem`, the SLIMbus manager registers while its clock runs, and register 0x0B of the headset chip |
| `linux-headset-state.sh` | Runs in the root shell of a test kernel or a development boot. Reads the headset chip on I2C bus 9 (address 0x40) with `i2cget`: its vendor ID, its configuration and block enables, and on request its jack status, once or once a second while a headset goes in and out |
| `bb10-amp-finder.sh` | Runs on BB10 as root, fed on standard input. Samples every TLMM pin, every PM GPIO and MPP, the codec and supply rails and RPM status words 0-31 through `physmem-read`, so that runs taken while quiet, while playing and after can be compared |
| `amp-finder-diff.py` | Host side, Python 3 standard library. Compares the saved finder runs and lists what follows playback, what is noisy, and the candidates for the amplifier enable |
| `hosttest/run.sh` | Host test of all of them with fake readers |
| `hosttest/headset-test.sh` | The part of the host test for the headset script; `run.sh` reads it in, and it also runs alone |
| `hosttest/amp-finder-test.sh` | The part of the host test for the finder and the diff; `run.sh` reads it in, and it also runs alone |
| `hosttest/fake-physmem-read.py` | Fake `physmem-read` for the host test. Never copied to a phone |

## What they will not do

- None of them writes a register, RAM, the PMIC or an I2C device. The BB10 scripts only call the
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
- `linux-headset-state.sh` reads the headset chip only, one register at a time, and nothing but
  register 0x0B until that register shows the Maxim vendor ID. Its status registers are read only
  with `status` or `watch` (reading them clears their event bits, see below).
- `physmem-read` is executed only when its checksum equals `BB2DROID_AUDIO_PROBE_CKSUM` and
  PathTrust reports it as trusted. The BB10 scripts do not register it; the `trust` stage of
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

## Finding the amplifier switch

`bb10-amp-finder.sh` answers one question: which pin or PMIC control turns the speaker amplifier
on. It samples BB10 while the phone is quiet, while BB10 plays a sound through the speaker and
after the sound has stopped; `amp-finder-diff.py` then lists what changed with the sound.

Each sample is 11 `physmem-read` runs, about 250 lines:

| Run | What |
|---|---|
| `tlmm 0 151` | Every TLMM pin: function, direction and output enable, pull, drive, input and output level |
| `ssbi 150 44` | PM GPIO 1-44, one register each (`pm8xxx-gpio.c`) |
| `ssbi 050 12` | MPP 1-12, one control register each: type, level, control (`pm8xxx-mpp.c`) |
| `ssbi <reg> 1`, seven times | Regulator control registers from `regulator_data` in `pm8921-core.c`: L25 `0x0DE` and S4 `0x1E8` (the codec rails), L9 `0x0BE` (headset chip), L26 `0x0E0` (DSP boot rail), the negative charge pump `0x090`, and the two switches fed by the external 5 V supply, USB OTG `0x06E` and HDMI MVS `0x070` |
| `peek 00108000 32` | RPM status page, words 0-31 (versions, sequence, the clock words, the fabric settings), named after `MSM_RPM_8960_STATUS_ID_*` in `rpm-8960.h` |

PM8921 has no boost regulator of its own (the one in the regulator data is PM8917's); on the
reference board the external 5 V supply is switched by MPP 7, which the MPP read covers. Item
lines name pins and registers and give values; they carry no addresses. The run's
`physmem-read` log, `/var/rootdata/bb2droid/amp-finder.log` on the phone, grows by some 35 KB per
sample. The time a sample takes is dominated by the 152-pin TLMM read with its synchronous log;
expect seconds, not milliseconds, and use `pause` 0 for the playing run so the samples fall
inside the sound.

What it will not do, beyond the rules above:

- It reads nothing outside that list, never the SLIMbus block, and never a regulator's test
  registers (they show the bank last selected, like a PM GPIO). So an LDO's voltage range, an
  SMPS's mode and a rail's pin control are unknown; the enable bit is decoded where the control
  register holds it.
- A PM GPIO register shows the bank its last writer selected, and selecting another bank is a
  write, so the finder never does it. The output level of a PM GPIO is visible only while its
  register shows bank 1. A PM GPIO that shows another bank in every sample can be neither
  confirmed nor ruled out read-only. The BB10 samples taken so far show PM GPIO 18 (and 34) in
  bank 3 whether quiet, playing or after, so they neither confirm nor rule out PM GPIO 18 as the
  amplifier enable. If a PM GPIO's shown bank itself changes with playback, BB10 wrote that pin
  while playing: the diff lists that too.
- An MPP's input level and a PM GPIO's input level are read through the PMIC's interrupt block,
  which takes a block select write: not read.

Running it (`$SUM` as above; start the sound for the playing run first and keep it going, for
example a long ringtone preview):

```sh
F=tools/audio-probe/bb10-amp-finder.sh
ssh <phone> 'sh -s check' < $F                                                  # no hardware
ssh <phone> "BB2DROID_AUDIO_PROBE_CKSUM=$SUM sh -s sample quiet 5 1" < $F > quiet.txt
ssh <phone> "BB2DROID_AUDIO_PROBE_CKSUM=$SUM sh -s sample playing 5 0" < $F > playing.txt
ssh <phone> "BB2DROID_AUDIO_PROBE_CKSUM=$SUM sh -s sample after 5 1" < $F > after.txt
ssh <phone> 'sh -s lastlog' < $F                                                # after a hang
python3 -I tools/audio-probe/amp-finder-diff.py quiet.txt playing.txt after.txt --json diff.json
```

Output lines are `AMPFIND <label> sample=<i>/<n> <kind> key=value ...`, with kind `tlmm`,
`pmgpio`, `mpp`, `reg` or `rpm`, and the run ends in `AMPFIND VERDICT sample ok`. A failed read
stops the run with the raw `physmem-read` lines of that run (these do hold addresses), `FAIL
physmem-read rc=<rc>` and `AMPFIND VERDICT sample stopped at sample <i>`.

Reading the diff. The files are taken by position: quiet, playing, after (optional); each may
hold any number of samples. Every field of every item is judged on its own:

- (a) follows playback: one value in every quiet sample, another in every playing sample. Each
  item shows the fields that moved, what the after samples show (`back to quiet`, `stays` or
  `mixed`) and the item's state while playing.
- (b) noisy: more than one value within the quiet or the playing samples, with how often each
  value was seen. Input pins, the RPM sequence word and anything a background task touches end
  up here; they are not judged. With fewer than three samples in a state, noise cannot be told
  from playback, and the diff says so.
- (c) candidates for the amplifier enable: TLMM pins in GPIO function 0, driven while playing,
  whose output level or output enable follows playback; PM GPIOs whose register shows bank 1 in
  both states and whose value follows; PM GPIOs whose shown bank changes with playback; MPPs and
  regulator enables that follow; RPM status words that follow (a later kernel step may make an
  RPM clock request, and these show which ones BB10's playback moves). Last, the PM GPIOs never
  seen in bank 1, whose level the samples cannot show.

Input lines it does not recognise (for example an ssh banner saved into the file) are refused
with the file and line number and exit code 2; a failed or cut-short run is reported as a
warning and its incomplete sample left out. `--json` writes the same result as JSON.

## The headset chip

The Classic's headset jack goes through a chip of its own on I2C bus 9 at address 0x40 (BB10
names its pins `SPARK_INT_N`, GPIO 43; `SPARK_RST_N`, GPIO 2; `SPARK_CLOCK`, GPIO 52). Register
0x0B reads 0x9x on a Maxim MAX97236, an audio amplifier with jack detection: the codec feeds its
headphone amplifier, it biases and amplifies the headset microphone, and it detects the plug, its
wiring and the buttons. That the Classic carries this part is a guess from the address and the
vendor ID; the decoding follows the MAX97236 datasheet (Maxim 19-5810, register map and register
descriptions). So headset detection on the Classic is this chip's job, not the codec's MBHC
([docs/hardware/audio.md](../../docs/hardware/audio.md)).

```sh
sh linux-headset-state.sh            # vendor ID, interrupt masks, volume, microphone, enables
sh linux-headset-state.sh status     # the same, then the jack status once
sh linux-headset-state.sh watch 30   # status once a second for 30 s; plug a headset in and out
```

Needs `i2cget` (busybox or toybox) and `/dev/i2c-9`, which exists when the command line has
`q20_bl=on` (the backlight driver on the same bus registers it). Output lines are
`HEADSET <what> key=value ...`; `enable` shows whether BB10 left the chip on (`shdn=1`) and in
automatic mode, `status` and `change` lines show `kind=none|switch_only|headphones|headset` and
the raw bits (`jkin`, `jacksw`, `mic_in`, `hp_l`, `hp_r`, `line_l`, `line_r`, `common`). The run
ends in `HEADSET VERDICT done` or `HEADSET VERDICT stopped`. Reading the status registers clears
their event bits (detection done, volume slew, button presses) and releases the chip's interrupt
line, which nothing services after the handoff; the jack state bits stay.

## Testing

```sh
sh tools/audio-probe/hosttest/run.sh
```

Needs `sh`, `ksh`, `awk` and Python 3 on the host; no phone and no Docker. Last line
`HOSTTEST pass=<n> fail=0`. It checks the scripts statically (no write of any kind, the
commands the BB10 shell has, no tab characters in the Linux script), runs a copy of each with
only its paths changed against fake readers, and inspects what they asked for. For the finder
it also checks the exact read list (11 `physmem-read` runs per sample, only the listed
registers), the decoding of planted values, and runs the diff end to end on quiet, playing and
after runs with planted followers (a TLMM pin driving 0, 1, 0, a PM GPIO in bank 1, an MPP, a
rail enable, an RPM word) and planted noise: the diff must list exactly those.
`sh tools/audio-probe/hosttest/amp-finder-test.sh` runs that part alone. The headset script is
run against a fake `i2cget` with planted registers: the read order (0x0B first, no status register
without `status`), the decoding, a chip that is not Maxim, a jack inserted during `watch`, and
the refusals; `sh tools/audio-probe/hosttest/headset-test.sh` runs that part alone. The host's
shells and `awk` are not the phone's QNX `sh` and `awk` or the busybox of the test kernel.
`BB2DROID_AUDIO_SH` names another shell for the Linux script; note that a busybox built with
its applets preferred runs its own `devmem` and `dmesg` instead of the fakes. Test output goes
to `out/work/hosttest/`.
