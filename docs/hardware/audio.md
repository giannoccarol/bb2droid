<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Audio: speaker, microphones, earpiece, headset

State on 2026-12-08, for the fork (Android 11); the promotion to the release kernel is of
2026-12-10 (next paragraph). Upstream issues
[#40](https://github.com/meowingwhitey/bb2droid/issues/40),
[#41](https://github.com/meowingwhitey/bb2droid/issues/41),
[#63](https://github.com/meowingwhitey/bb2droid/issues/63). Nothing in this page was run on a
phone by the fork; what ran on a phone ran upstream, as noted.

> **In the release kernel and the `standard` flavour** (2026-12-10, kernel patch 0148): after the
> speaker and the handset microphone ran on the fork's phone with the test kernel and a `dev` image
> (step 4 of the phone test below, 2026-12-08, and the builds since), `q20_android_defconfig` builds
> the same sound code, `default.json` and `default-emmc.json` carry
> `q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18`, and the CAF HAL is the default
> of both flavours. No code changed. The release kernel and a `standard` image have not been booted
> on a phone. Where this page says "test kernel" or "`dev` only" below, read it as the state before.

## Most of it comes from upstream

> **Merged into the fork** (2026-12-08): upstream's 0081-0095 are 0099-0113 of the fork's series
> (with upstream's WFI idle check, 0092-0093, which came in the same upstream commit as the
> microphones), and the capture copy fix of step 3 below is 0114. The tables below keep upstream's
> numbers.


Upstream ([meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid)) has moved past
the fork's series on audio, and ran it on a phone with Android 12L. The fork should take that work
by merging upstream, not by rewriting it. What the fork has today and what upstream adds:

| Part | Fork `main` (series 0001-0084) | Upstream `main` (series 0001-0104) |
|---|---|---|
| Codec found over SLIMbus (`q20_audio=probe`) | patches 0065-0067 | the same |
| APR over the channel BB10 left open, speaker card through the DSP, amplifier switch by hand | patches 0073-0080 | the same |
| DSP judged by its version reply; SLIMbus framer woken from clock pause; no interrupt storm | none | 0081 "q20_audio=dsp judges the DSP by its version reply", 0082 "wake the SLIMbus framer BB10 left in clock pause", 0083 "no interrupt storm from what the driver does not service", 0084 "SLIMbus wake-up with the framer interrupts off" |
| Codec driver fixes | none | 0085 "skip unnamed regulator entries", 0091 "no wait for a port report that cannot come" |
| SLIMbus clock kept (`pll4vote`), DSP satellite served (`adoptsat`), message log (`slimlog`) | none | 0086, 0087, 0088 |
| Speaker amplifier (PM8921 GPIO 18, active high) switched from DAPM, no pop | none | 0089 "the speaker amplifier follows the speaker path (DAPM)" |
| 48 kHz playback to the end | none | 0090 "playback copy takes every frame and the pointer counts what was played" |
| Microphones: SLIMBUS_0_TX back end, BB10's bias values, handset and second microphone | none | 0094 "SLIMBUS_0_TX device and BB10's microphone bias", 0095 "capture from the handset and second microphones" |
| Android audio HAL (CAF `audio.primary.msm8960`) for the speaker, voice calls refused | stub HAL only | commit c141f21 (12L tree) |
| HAL microphone input (handset microphone, 48 kHz mono, DEC3 at +10 dB) | none | commit c236e73 (12L tree) |
| Test tool `audio-tone record` with level statistics | `play` and `ctl` only | commit 6f7d385 |
| Development boot words `q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18` | not in `development.json` | commit f0d6dca |

Upstream's 0092/0093 (WFI idle check) and 0096-0104 (torch, camera, CPU clock) belong to other
items. On the phone upstream saw: the codec bound (WCD9310 2.x), the card `q20-classic-snd` with
441 controls, tones and app sound (YouTube) from the speaker at 48 kHz, the volume keys working, and
the handset microphone recording at 48 kHz with a noise floor near -76 dBFS. Still open upstream:
44.1 kHz at the card underruns, earpiece, headset, moving the speaker into the release kernel.

The fork's own 0081-0084 are the eMMC patches, so upstream's audio patches need new numbers at the
merge (after the fork's last patch). Upstream's patches apply to the fork's series unchanged in
that order: this was checked in the kernel worktree of this branch (`git am` of upstream 0081-0091,
0094, 0095 on the fork's 0084, no conflict), but those commits are not part of this branch.

## The hardware, as far as it is known

| Piece | What is known | Source |
|---|---|---|
| Audio DSP (LPASS) | loaded by BB10, left running through the handoff; Linux never loads, stops or restarts it | fork and upstream |
| Codec | Qualcomm WCD9310 ("Tabla") 2.x on SLIMbus; reset PM GPIO 34; interrupt line TLMM 62 not used | upstream, on a phone |
| Speaker | codec RX1 -> RX5 -> LINEOUT2 and, inverted (RX6 DSM), LINEOUT4, into an external amplifier enabled by PM8921 GPIO 18 (active high) | upstream, static analysis of the stock BB10 audio libraries, confirmed on a phone |
| Handset microphone | AMIC4 -> ADC4 -> DEC3 -> SLIM TX7, MIC BIAS2 external at 2.0 V (CFILT3) | upstream, BB10's codec sequences; recorded on a phone |
| Second microphone | AMIC3 -> ADC3 -> DEC4, MIC BIAS3 | upstream, BB10's codec sequences; not recorded yet |
| Earpiece | not known. **Guess**: the codec's EAR output (RX1 -> DAC1 -> EAR PA), as on Qualcomm's MSM8960 reference design | none |
| Headset jack | a chip of its own on I2C bus 9 at 0x40: interrupt SoC GPIO 43, reset SoC GPIO 2, clock SoC GPIO 52 (BB10's names `SPARK_INT_N`, `SPARK_RST_N`, `SPARK_CLOCK`), supply L9 | `docs/research/hardware-inventory.md`, `devices/classic/hardware/i2c-devices.csv` |
| Headset chip part | **guess**: Maxim MAX97236, "audio amplifier with jack detection": I2C address 0x40, vendor ID 0x9x in register 0x0B, an external clock input, a headphone amplifier fed by the codec, a microphone bias and amplifier, jack, plug wiring and button detection | address and the fork's existing read of 0x0B; MAX97236 datasheet (Maxim 19-5810 Rev 3) |
| Headset microphone | **guess**: amplified by the headset chip into codec AMIC2 (ADC2) | upstream's reading of BB10's codec sequences ("headset mic: AMIC2 (later)") |

Why not the codec's own headset detection (Tabla MBHC): MBHC needs the codec interrupt, which the
board does not use (upstream's card registers no codec interrupt), and on the Classic the jack is
sensed by the headset chip, which also biases the headset microphone. The codec's MBHC code and
its MIC BIAS for the headset are therefore not the way in. This is an inference, not a measurement.

## What is missing, and the approach

1. **Merge upstream's audio** (kernel 0081-0091, 0094, 0095; commits c141f21, c236e73 for the 12L
   tree, 6f7d385, f0d6dca). This is the largest step and needs no new code. After it the fork's
   test kernel has the speaker and the microphones.
2. **Android 11 HAL** (this branch): the fork's Android 11 tree gets the same CAF HAL configuration,
   opt-in with `Q20_AUDIO_HAL=caf`, so that it works as soon as step 1 is in.
3. **Capture copy fix** (prepared, not in this branch's series): upstream's capture path keeps the
   base driver's copy callback, which delivers at most one DSP buffer per call while ALSA counts all
   frames it asked for; only reads of exactly one period come out right (upstream's `record` reads
   one period at a time for that reason, and the HAL happens to). A fix in the style of upstream's
   0090 was written on top of upstream's patches in this branch's kernel worktree (commit
   "ASoC: msm: qdsp6: Q20: capture copy takes every frame it is asked for"). It needs upstream's
   0090 and cannot apply to the fork's 0084, so it waits for step 1, or goes upstream as their next
   audio patch.
4. **Earpiece**: no kernel change is needed if the guess is right (the codec's EAR output is a DAPM
   endpoint of its own). First a test with mixer controls only (below); then an `earpiece` path in
   `mixer_paths.xml` and the earpiece in the audio policy.
5. **Headset**, in three phases:
   - read only (this branch): `tools/audio-probe/linux-headset-state.sh` identifies the chip,
     shows how BB10 left it (on or in shutdown, automatic mode, volumes, microphone bias) and
     watches the jack status while a headset goes in and out;
   - detection: a small kernel driver behind a test switch (for example a new word of
     `q20_audio=`) that reads the status registers on the chip's interrupt and reports the jack
     through the switch device Android reads (`/sys/class/switch/h2w`) or input switch events.
     Only after the read-only phase shows the chip detecting with the values BB10 left;
   - playback and microphone: the chip must be switched on (SHDN, enables, volume) and its clock
     and input must be found (which codec outputs feed INL/INR: HPHL/HPHR or LINEOUT1/3); writes,
     so only with BB10's own register values from a read on BB10 and with the volume at its
     lowest first. The headset microphone path would be AMIC2 -> ADC2 -> a decimator -> SLIM TX7.
6. **Release configuration**: unchanged. The sound card stays a test aid until upstream moves it.

## Risks

- **The audio DSP**: BB10 owns it and its firmware; Linux talks to it only over the one APR channel
  BB10 left open. Nothing here loads, stops or restarts it (`CONFIG_MSM_LPASS_8960` and the DSP
  loaders stay out; `check-image.py` refuses them). A DSP that stops answering needs a restart of
  the phone into BB10.
- **The modem**: without `q20_audio_voice=on` no packet for voice services leaves the APR transport (its
  service filter refuses them), and an image without telephony has the Android HAL built with the voice-call
  switch: no voice call starts, `libcsd-client` is never loaded, no voice mixer control is written. For the
  images with telephony see ["Call voice"](#call-voice).
- **Loudness**: every gain starts at its lowest when the card completes; tests start at -30 dBFS or
  quieter with short tones. The earpiece test is done with the phone away from the ear first.
- **The headset chip**: this branch only reads it. Reading its status registers clears their event
  bits and releases its interrupt line, which nothing services after the handoff. Bus 9 also carries
  the backlight driver (LM3585); the script addresses 0x40 only.
- **Guesses**: the headset chip part number, the earpiece wiring and the headset microphone input
  are marked as guesses above; nothing writes to hardware on the strength of them.

## What this branch implements

| Change | Where |
|---|---|
| Read-only headset chip script and its host test | `tools/audio-probe/linux-headset-state.sh`, `tools/audio-probe/hosttest/headset-test.sh`, `tools/audio-probe/README.md` |
| `audio-tone` host test builds with glibc (both host builds failed on Linux) | `tools/audio-tone/audio-tone.c`, `tools/audio-tone/hosttest/fake-alsa.c` |
| A patch series for the Android 11 tree, with upstream's HAL voice-call switch | `android/lineage-18.1/series.txt`, `android/patches/apply-patches.sh` (`BB2DROID_PATCH_SERIES`) |
| CAF audio HAL for the Android 11 tree, opt-in (`Q20_AUDIO_HAL=caf`, `dev` only), copies of upstream's 12L configuration with its host test | `devices/classic/android-11/device/audio/`, `devices/classic/android-11/device/device.mk`, `devices/classic/android-11/device/BoardConfig.mk` |

No kernel patch: everything the kernel needs for the speaker and the microphones is in upstream's
series, and the capture copy fix depends on it (above).

## Testing on the phone

Two stages. Stage A works with the fork as it is; stage B needs upstream's audio merged.

### Stage A: the headset chip (fork as it is)

1. Image and kernel: any fork kernel with `CONFIG_I2C_CHARDEV` (both Android configurations have
   it); a command line with `q20_bl=on` (`development.json`, `development-emmc.json` and the
   default ones have it). A root shell: the USB serial shell of a test kernel (busybox), or
   `adb shell` / the serial shell of a `dev` Android image (toybox).
2. Copy `tools/audio-probe/linux-headset-state.sh` to the phone (or paste it; it has no tab
   characters) and run, with no headset in the jack:
   `sh linux-headset-state.sh status`
3. Success: a line `HEADSET id reg=0x0b value=0x9N vendor=maxim`, then `irq_mask`, `volume`,
   `mic`, `enable`, `detect_settings`, a `status` line with `kind=none`, and
   `HEADSET VERDICT done`. Write down the `enable` line: `shdn=1` and `auto=` say whether BB10 left
   the chip on and detecting.
   Failure: `HEADSET FAIL no answer at bus=9 addr=0x40` (the chip is off or not at 0x40: keep the
   output, no further step), `not the Maxim vendor ID` (another part: the decoding does not apply),
   `FAIL no /dev/i2c-9` (the command line lacks `q20_bl=on`).
4. Run `sh linux-headset-state.sh watch 60`; during the minute plug a headset with a microphone in,
   wait 5 s, pull it out, then plug in headphones without a microphone and pull them out.
   Success: `HEADSET change` lines with `kind=headset` (jkin=1, mic_in=1), `kind=none`,
   `kind=headphones`, and `changes=` at least 3 in the verdict. No change line at all means the chip
   does not detect in the state BB10 left it (expected if `shdn=0` or it is not powered): keep the
   output; detection then needs writes, which are a later step.
5. Back to BB10: restart the phone (`reboot` in the root shell, or the restart of Android); BB10
   starts first as at every restart. The test kernel's first-stage shell restarts into BB10 by
   itself 20 s after it started unless the command line has `q20init.hold=<seconds>`.

### Stage B: speaker, microphone, earpiece (after merging upstream's audio)

Kernel: `q20_android_test_defconfig` of a series that carries upstream's audio patches. Boot
configuration: `devices/classic/boot/development-emmc.json` (or `development.json`) with
`q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18` added to its command line (about
900 of the kernel's 1024 bytes). The amplifier finder of `tools/audio-probe` is not needed any more:
upstream found PM GPIO 18 and confirmed it on a phone.

1. Boot and read the kernel log in the root shell: `dmesg | grep -E 'q20: (snd|audio)'`.
   Success: a line saying the codec bound as `tabla2x-slim` with ID bytes `02 00 00 01`, `card registered for
   tabla_codec, playback and capture`, about 41 `gain control ... (lowest of ...)` lines and
   `gain control(s) at their lowest value, 0 failed`. Failure: no `card registered` line, or
   `playback only (msm-dai-q6.16385 not bound...)` for the microphone part; keep the whole log.
2. Speaker (test shell, with `audio-tone` built by `tools/audio-tone/build.sh` and copied over):
   `audio-tone ctl set 'SLIMBUS_0_RX Audio Mixer MultiMedia1' 1`,
   `audio-tone ctl set 'RX5 MIX1 INP1' RX1`, `audio-tone ctl set 'RX6 DSM MUX' DSM_INV`,
   `audio-tone ctl set 'RX5 Digital Volume' 64`, `audio-tone ctl set 'LINEOUT2 Volume' 0`,
   `audio-tone ctl set 'LINEOUT4 Volume' 0`, then `audio-tone play -f 1000 -a -30 -t 300 -n 1`.
   Success: a short tone from the speaker, `drain` and a final `status` with no underrun, and in
   `dmesg` one `q20: audio: amplifier ... on` and one `... off` line. Silence with a clean run: raise `RX5 Digital
   Volume` in steps of 10 up to 84 (0 dB), never above.
3. Microphone, kernel only: `audio-tone ctl set 'MultiMedia1 Mixer SLIM_0_TX' 1`,
   `audio-tone ctl set 'DEC3 MUX' ADC4`, `audio-tone ctl set 'SLIM TX7 MUX' DEC3`,
   `audio-tone ctl set 'DEC3 Volume' 84`, then `audio-tone record -t 3000` while tapping near the
   microphone and speaking. Success: per-block levels that rise with the taps and speech above a
   floor near -76 dBFS and the verdict `signal`. `zero` or `constant` means no data from the
   codec; an error from the read means the capture side did not start (keep `dmesg`).
4. Microphone through Android (an Android 11 `dev` image built with `Q20_AUDIO_HAL=caf` after
   `android/lineage-18.1/series.txt` was applied, see `android/lineage-18.1/README.md`): open the
   Q20 Hardware Test app, Audio screen, play a test tone (speaker), then make the five-second
   recording and play it back. Success: the tone is heard, the recording plays back recognisably,
   and `logcat -d | grep -i audio_hw` shows no `Could not find PCM device id` or `pcm_open failed`.
   Also check `logcat -d | grep -iE 'voice|csd'` shows no voice call started.
   Result on 2026-12-08 (Classic SQC100-1, BB10 10.3.3.3216, Android 11 from the internal
   storage): the speaker played ringtones and media, and the five-second recording played back
   recognisably. Decoded sound needed `debug.stagefright.c2-poolmask` in `vendor.prop` first: the
   Codec2 decoders could not allocate their buffers from the 3.4 kernel's ION.
5. Earpiece (guess, test shell, phone away from the ear first): set
   `audio-tone ctl set 'RX5 MIX1 INP1' ZERO` (speaker path off), then
   `audio-tone ctl set 'SLIMBUS_0_RX Audio Mixer MultiMedia1' 1`,
   `audio-tone ctl set 'RX1 MIX1 INP1' RX1`, `audio-tone ctl set 'DAC1 Switch' 1`,
   `audio-tone ctl set 'EAR PA Gain' POS_2_DB`, `audio-tone ctl set 'RX1 Digital Volume' 44`
   (-40 dB), then `audio-tone play -f 1000 -a -30 -t 300 -n 1`, with the ear close to the earpiece
   grille only once nothing is heard from a distance. Raise `RX1 Digital Volume` in steps of 10, at
   most to 74. Success: the tone from the earpiece and not from the speaker; that confirms the EAR
   wiring and gives the path for `mixer_paths.xml`. Nothing heard up to 74: the earpiece is on
   another output; stop and report.
6. Headset with stage B's kernel: repeat stage A, steps 2-4. Headset playback and microphone are not
   tested yet: they need the chip switched on (a later step).
7. Back to BB10 as in stage A, step 5.

## Call voice

Upstream ran calls with audio both ways through the earpiece on 2026-12-11 (its commit ba0e3d7); this
fork took the work in the same day. On its phone a call had good sound in the earpiece on 2026-12-28.
The speakerphone and the microphone during a call were not checked one by one there.

- Kernel: patches 0169-0172 (upstream 0125-0128), the voice of
  circuit-switched calls through the audio DSP BB10 left running, acting only with
  `q20_audio_voice=on` next to `q20_audio=play`; the card then has a fourth PCM device, 3
  (`CS-Voice`). Patch 0217 brought it to the release kernel
  ([kernel/msm8960/README.md](../../kernel/msm8960/README.md), "Speaker playback").
- Android 11 tree: the earpiece path (`handset`), the `voice-call` use-case path and PCM device 3 in
  `audio/`, the policy with the earpiece (`primary_audio_policy_configuration_voice.xml`), and
  upstream's two patches of the CAF audio HAL after this fork's build switch
  (`android/lineage-18.1/series.txt`): voice only with `ro.vendor.q20.audio.voice=true`, the call
  volume as the codec's digital gain.
- The voice gate is an image **with telephony** (`Q20_WITH_TELEPHONY=true`, the default of the Android 11
  tree since 2026-12-28): only such an image gets `audio/voice.prop` and the policy with the earpiece, and
  every other one keeps the HAL built without voice calls. It needs a boot configuration with
  `q20_audio_voice=on`; [telephony.md](telephony.md#ported-on-2026-12-11) has the rest.

## Credits

- The speaker and microphone kernel work, the amplifier pin, the microphone wiring, the CAF HAL
  configuration, the HAL voice-call switch and `audio-tone`: the bb2droid authors upstream
  (meowingwhitey/bb2droid, patches 0065-0095 and commits c141f21, c236e73, 6f7d385, f0d6dca).
- The base kernel's WCD9310 (Tabla) codec driver, SLIMbus controller and QDSP6 audio drivers:
  Qualcomm's CodeAurora msm-3.4 tree as carried by LineageOS android_kernel_sony_msm8x60.
- The CAF audio HAL: LineageOS hardware/qcom-caf/msm8960/audio.
- The MAX97236 register map and descriptions: Maxim Integrated, MAX97236 datasheet 19-5810 Rev 3.
