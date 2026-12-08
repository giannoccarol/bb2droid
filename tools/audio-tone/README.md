<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# audio-tone

A developer tool for bringing up audio, published as it is and not supported. Nothing in the
handoff or in Android depends on it.

`audio-tone` is one small static program for 32-bit ARM Linux that plays a short, quiet sine
tone on an ALSA PCM device and lists, reads and sets ALSA controls. The shells used while
audio is brought up have no player and no mixer: the root shell of the test kernel has a
static busybox 1.22, and the Android development shell has toybox; neither has `aplay`,
`tinyplay` or `tinymix`. `audio-tone` needs nothing on the phone: no C library, no alsa-lib,
no tinyalsa. It talks to `/dev/snd/pcmC<card>D<device>p` and `/dev/snd/controlC<card>` with the
raw ioctls of the Linux 3.4 sound interface.

Status: checked on a computer (host build, simulated sound card, the ARM binary's generator
under emulation); not yet run against the phone's ALSA driver.

| File | Purpose |
|---|---|
| `audio-tone.c` | The program. Built for the phone by `build.sh`; with `-DAUDIO_TONE_HOST` it builds for a computer |
| `build.sh` | ARM build with the Android NDK r23c, twice, compared byte for byte |
| `hosttest/run.sh` | Host test: no phone, no Docker |
| `hosttest/check.py` | The checks `run.sh` runs (Python 3, standard library) |
| `hosttest/fake-alsa.c` | A simulated sound card for the host test. Never copied to a phone |

## Commands

```
audio-tone play [-c card] [-d device] [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]
audio-tone gen  [-f hz] [-a dbfs] [-t ms] [-r rate] [-n channels]  > tone.raw
audio-tone info [-c card] [-d device]
audio-tone ctl list [-c card]
audio-tone ctl get  [-c card] <name|#numid>
audio-tone ctl set  [-c card] <name|#numid> <value>[,<value>...]
```

Defaults: card 0, device 0, 1000 Hz, -30 dBFS, 200 ms, 48000 Hz, 2 channels. Options take
their value as the next argument or attached (`-a -20`, `-a-20`); values are decimal integers.

- `play` opens the playback device, prints the protocol version and the PCM information, asks
  the driver what it allows for the rate and channels (`hw_refine`), sets interleaved S16_LE
  with a 20 ms period and 4 periods if the driver allows that and otherwise lets the driver
  choose (`hw_params_try`), prints what the driver accepted (`hw_params`, `sw_params`), writes
  the tone and waits until the driver has played it (`drain`, `status`).
- `gen` writes the samples `play` would write, raw S16_LE interleaved, to standard output and
  nothing else; its messages go to standard error. For checking the tone on a computer, and
  for checking the binary on the phone: `audio-tone gen | sha256sum` must print the value of
  `GEN_DEFAULT_SHA256` in `hosttest/check.py`.
- `info` reads the card information and every PCM device and stream through the control device
  (no PCM device is opened), then the playback stream of the selected device.
- `ctl list` prints one line per control: numid, interface, name, index, type, access, count,
  and min/max/step for integers or the item names for enumerated controls.
- `ctl get` prints the values (for enumerated controls also the item names).
- `ctl set` takes integers, booleans (`0`, `1`, `on`, `off`) and enumerated items by number or by
  exact item name. One value sets every value of the control; otherwise give one value per
  value, separated by commas. It prints the values before and after.

A control is named exactly as `ctl list` prints it (quote it in the shell) or by `#numid`. A
name shared by several controls is refused; use the numid.

Output is one item per line, `AUDIOTONE <what> key=value ...`; names are quoted with `'`, and a
quote, backslash or non-printable byte in a name is printed as `\xNN`. The last line is
`AUDIOTONE RESULT rc=<n> <word>`, and the exit status is `n`:

| rc | words | meaning |
|---|---|---|
| 0 | `ok` | done |
| 2 | `usage`, `refused`, `ambiguous` | bad arguments, a value outside the limits, a name shared by several controls; nothing was opened or written |
| 3 | `open_failed`, `not_found` | no such device, control or stream; `EBUSY` means another program has the device |
| 4 | `ioctl_failed`, `not_supported`, `bad_state`, `write_failed` | the driver refused an ioctl (the line before names it and its errno) |
| 5 | `underrun` | the driver ran out of samples (`EPIPE`); the stream was stopped |
| 6 | `timeout` | the driver did not take or play the samples in time; the stream was stopped |
| 7 | `readback_differs` | `ctl set` wrote, but the control reads back something else |

## Safety limits

The program refuses, before it opens anything:

- a frequency outside 20..8000 Hz, or not below half the sample rate;
- a level above -6 dBFS or below -60 dBFS (0 dBFS is a peak of 32767);
- a duration outside 10..3000 ms;
- a sample rate outside 8000..48000 Hz, or other than 1 or 2 channels;
- a card above 31 or a device above 63.

Every tone fades in and out over 5 ms (raised cosine), so it starts and ends at 0 without a
click. The level is the digital level only: what comes out of the speaker also depends on the
codec and amplifier gains, so set those low before the first tone.

`play` never waits without a limit: the device is opened non-blocking (a device in use fails at
once with `EBUSY`), writing gives up after the tone's length plus two buffers plus 2 s, draining
after one buffer plus the tone's length plus 2 s, and on any error the stream is stopped
(`DROP`) before the device is closed.

`ctl set` refuses values outside the control's min..max (and integers that are not min plus a
multiple of a non-zero step), item numbers past the last item, controls that are not writable,
and byte and IEC958 controls. The 3.4 kernel does not check the range of most controls itself.

## Build

```sh
bash tools/audio-tone/build.sh
```

Needs the Android NDK r23c in `local/android-ndk-r23c` (git-ignored; `BB2DROID_NDK_BIN` names
another clang bin folder). No Docker. The compiler is the NDK's clang with
`--target=armv7a-none-linux-gnueabi -march=armv7-a -mthumb -mfloat-abi=soft -mfpu=none -Oz
-ffreestanding -fno-builtin -nostdlib -nostdinc`, the linker its `ld.lld` with `-static
--build-id=none --gc-sections --strip-all`. The program brings its own `_start`, system calls,
`memset`/`memcpy` and 32-bit division helpers; the tone generator is integer-only (a 257-point
quarter-wave table, a 32-bit phase accumulator, a level table per dB).

The script builds twice, from the source where it is and from a copy in another folder, and fails
unless both give the same bytes. It also fails if the result is not a static 32-bit ARM
executable, has a program interpreter or a dynamic section, contains a floating-point, NEON or
divide instruction, or contains a path of the build machine. Output: `out/audio-tone` (about
16 KB) and `out/audio-tone.sha256`; the disassembly and readelf output are in `out/work/`.

The structure sizes and ioctl numbers of the 3.4 interface (`include/sound/asound.h`, PCM
protocol 2.0.10, control protocol 2.0.7) are checked at compile time for the ARM build:
`snd_pcm_info` 288 bytes, `snd_pcm_hw_params` 604, `snd_pcm_sw_params` 104, `snd_pcm_status`
108, `snd_xferi` 12, `snd_ctl_card_info` 376, `snd_ctl_elem_id` 64, `snd_ctl_elem_list` 72,
`snd_ctl_elem_info` 272, `snd_ctl_elem_value` 712.

## Testing

```sh
sh tools/audio-tone/hosttest/run.sh
```

Needs a C compiler (`cc`, or `CC`) and Python 3 on the computer; no phone and no Docker. When
the NDK is present it runs `build.sh` first. Last line `HOSTTEST pass=<n> fail=0`. Output goes
to `out/work/hosttest/`. It checks:

- `gen`: the byte count (rate × ms / 1000 × channels × 2), equal channels, every sample within
  1 LSB of the ideal tone, the peak within 1 LSB of the requested level, the frequency by zero
  crossings within 1 %, fades that start and end at 0 and rise and fall monotonically, the
  same bytes on a second run, and the sha256 of the default tone;
- refusals: out-of-range and malformed arguments give rc 2 and write nothing; `play` refuses
  before it opens anything;
- `play`, `info` and `ctl` against a folder without devices and against plain files;
- `play`, `info` and `ctl` against the simulated card of `fake-alsa.c`: `play` writes exactly
  the frames `gen` writes; the fallback when the driver refuses the period; underrun; timeout;
  a busy device; listing, reading and setting controls; refused values write nothing;
- the ARM binary: 32-bit ARM, static, no interpreter, no dynamic section, the recorded sha256,
  no build path inside. On a computer with `qemu-arm`, its `gen` output is compared with the
  host build's.

Limit: the ALSA ioctls are exercised only against the simulated card, which follows the 3.4
interface as written in the header, not the phone's driver.

## Copying it to the phone

Android development shell (USB serial root shell; toybox has `base64` and `md5sum`):

```sh
tools/host-run/serial-push.sh tools/audio-tone/out/audio-tone /data/local/tmp/audio-tone
tools/host-run/serial-cmd.sh -c 'chmod 755 /data/local/tmp/audio-tone'
```

Busybox root shell of the test kernel: paste the file as base64 in pieces of 900 characters into
a writable folder such as `/tmp`, then decode it. Whether this busybox build has the `base64`
applet has not been checked; run `busybox base64 --help` first. On the computer:

```sh
base64 < tools/audio-tone/out/audio-tone | tr -d '\n' | fold -w 900 |
    sed "s|.*|echo -n '&' >> /tmp/audio-tone.b64|" > tools/audio-tone/out/paste.txt
```

Paste the lines of `out/paste.txt` into the shell, then:

```sh
base64 -d /tmp/audio-tone.b64 > /tmp/audio-tone && chmod 755 /tmp/audio-tone && sha256sum /tmp/audio-tone
```

and compare the sum with `out/audio-tone.sha256`.

## Examples

```sh
audio-tone info                              # card, PCM devices, playback device 0
audio-tone ctl list > /data/local/tmp/ctl.txt
audio-tone ctl get '#12'
audio-tone ctl set '<routing control from ctl list>' 1
audio-tone play                              # 1 kHz, -30 dBFS, 200 ms on card 0 device 0
audio-tone play -d 1 -f 440 -a -40 -t 500 -r 48000 -n 2
audio-tone gen -f 440 -t 100 | sha256sum
```

Typical first failures: `open_failed` with `EBUSY` (Android's audio server holds the device:
stop it first), `not_supported` (the front end does not take that rate or channel count; the
`hw_supported` line shows what it takes), `timeout` with the stream state `RUNNING` and `hw_ptr`
not moving (the DSP or the route behind the front end is not running).
