<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# Kernel (MSM8960, Linux 3.4)

The Linux kernel the loader hands the CPU to. It is not a fork kept in this
repository but a recipe:

- **Base**: `LineageOS/android_kernel_sony_msm8x60`, commit
  `e52cfeafb72d86941552af50afeb21407fb96778` (branch `lineage-18.1`, Linux
  3.4.113), an MSM8960 kernel that already carries the Android back-ports
  LineageOS needs.
- **Series**: `patches/*.patch`, applied in order with `git am`. It adds the
  BlackBerry Classic board (a machine that starts from the state BB10 left the
  hardware in: no boot loader has set up clocks, rails or pins for Linux),
  its drivers, and the three configurations below. The kernel is GPL-2.0, and
  so is each patch.

The handoff enters the kernel the way a boot loader would: the payload jumps
to the zImage with a boot parameter (ATAG) list that `make-atags.py` builds
from a boot configuration (`devices/classic/boot/default.json`, or `development.json` next to it).

## Configurations

| defconfig | What it is for |
|---|---|
| `q20_defconfig` | The minimal configuration. Only what is needed to prove a handoff: the board, the watchdogs, the RAM console and breadcrumbs, and a built-in first-stage `/init` (`initramfs/q20-init.c`) that logs that user space was reached and then restarts into BB10. No USB, storage, display or radio. |
| `q20_android_defconfig` | The kernel Android runs on. The board, what Android 12L needs from the kernel, and every Classic driver of the series: USB gadget, PMIC and TrustZone watchdogs, Wi-Fi, microSD, display, keyboard, touch screen and trackpad, second core, GPU, battery and thermal, vibrator, notification LED (off unless `q20_led=` says so, see below), sensors, Bluetooth UART. No built-in initramfs: the Android ramdisk comes from the boot bundle as `ATAG_INITRD2`. No test aids (below), and the kernel log is for readers with `CAP_SYSLOG` only. The boot configurations in `devices/classic/boot` are written for it, and `bb10/loader/make-boot-bundle.sh` takes it by default. It builds the Adreno 225 microcode into the kernel (see "GPU microcode"). |
| `q20_android_test_defconfig` | For development: `q20_android_defconfig` plus the test aids below. A ramdisk passed by the loader is unpacked over the built-in one. |

The two Android configurations have the same driver options with the same values (apart from the default Wi-Fi file paths below). The test
configuration adds what helps bring hardware up and must not be in a kernel for daily use:

| Option | `q20_android_defconfig` | `q20_android_test_defconfig` |
|---|---|---|
| `CONFIG_INITRAMFS_SOURCE` | empty | the busybox initramfs of `initramfs/test/`: its `/init` reports to the kernel log and, when no Android ramdisk is given, opens a root shell on the USB serial gadget (`q20init.usb`, default `acm`). That `/init` restarts into BB10 20 seconds after it started unless the command line has `q20init.hold=<seconds>` or `q20init.halt` (never restart from there); runs longer than that, such as the audio and modem probes, need one of them. The other switches are listed at the top of `initramfs/test/init` |
| `CONFIG_DEVMEM` | off | `/dev/mem` (`busybox devmem` in that shell) |
| `CONFIG_Q20_INPUT_LOG` | off | the first key, touch and trackpad events in the kernel log (and so in the RAM console), the `debug` words of `q20_touch=` and `q20_tpad=`, and `/proc/q20_input_trace` |
| `CONFIG_Q20_TMPFS_USER_XATTR` | off | `user.*` attributes on tmpfs, for `/data` on tmpfs (`androidboot.q20.data=ram`) |
| `CONFIG_SECURITY_DMESG_RESTRICT` | on | off |
| `CONFIG_Q20_CHG_SIM` | off | `chg_sim=<C x10>` in `/proc/q20_batt`: `q20_chg=limit` also decides with that battery temperature and applies the tighter of the two decisions, see "Charge control" below |
| `CONFIG_Q20_SUSPEND_TEST` | off | the bounded test suspend (`q20_suspend=test`), see below |
| `CONFIG_PM_DEBUG` | off | `/sys/power/pm_test`: a suspend that stops after one step (`freezer`, `devices`, `platform`, `processors`, `core`) and resumes 5 s later; `pr_debug` messages of the kernel's power management core |
| `CONFIG_Q20_CAMERA_PROBE` | off | what BB10 left of the cameras and the flash (`q20_camera=state`), read only, see below |
| `CONFIG_Q20_GPU_RATE` | off | `echo rate <MHz> > /proc/q20_gpu`: the GPU's clock rate changed without a boot, see "GPU clock rate without a boot" |
| `CONFIG_Q20_IDLE` | off | WFI in the idle loop after a check of the SPMs (`q20_idle=`), see below. Upstream's phone has booted with `q20_idle=wfi` (`hardened.json`, 2026-12-18); what it changes was not measured |
| `CONFIG_Q20_CAMERA_STACK` (with `CONFIG_MSM_CAMERA`, `CONFIG_OV8835`, `CONFIG_MSM_CAMERA_PHYS_ADDR`, `CONFIG_MSM_MULTIMEDIA_USE_ION`) | off | the rear camera's kernel stack (`q20_cam=stack`, `docs/hardware/camera.md` section 7b): the camera server and the OV8835 registered at boot, powered through the probe's tables (patches 0127-0130, run on a phone: the sensor registers); CSI PHY 0, CSID 0, ISPIF and VFE with clocks at the LOW corner and the VFE power domain of `board-q20-camclk.c`, a 64 MiB carve-out ION heap with id 25, the DRV201 lens, Motorola's daemon commands, the sensor clock at 24 MHz and `/proc/q20_camstack` (patches 0132-0139, not run on a phone yet) |
| `CONFIG_Q20_STANDBY_DEFAULT` | `panel,touch,l2,volt` | `off`: what rests while blanked without a `q20_standby=` word, see below |
| `CONFIG_Q20_MODEM` | off | the modem's QMUX control channels as `/dev/smdcntl0-9` and packet data over the A2 BAM-DMUX as `rmnet0` and `rmnet1` (`q20_modem=`), see below; `MSM_SMD_PKT` and `MSM_RMNET` off. From upstream, where it ran on a phone with the RIL (SIM, registration, mobile data, SMS and calls); on this fork's phone since 2026-12-28 |
| `CONFIG_SND_SOC_VOICE` | off | the voice of circuit-switched calls through the audio DSP (`q20_audio_voice=on`), see "Speaker playback" below. From upstream, where a call had audio, as on this fork's phone since 2026-12-28 |
| `CONFIG_BCMDHD_FW_PATH`, `CONFIG_BCMDHD_NVRAM_PATH` | `/mnt/vendor/q20-firmware/…`: the tmpfs Android fills at boot with the checked Wi-Fi files from the card's firmware area | `/vendor/etc/wifi/…`, where the Wi-Fi diagnostics ramdisk (`tools/wifi-diagnostics`) puts them |

The Krait clock switch (`CONFIG_Q20_CPUFREQ_MUX`, `q20_cpufreq=`) and the slower polls with the screen off
(`CONFIG_Q20_SCREENOFF`, `q20_screenoff=`) are in both Android configurations since patch 0203, and BB10's
real-time clock (`CONFIG_Q20_RTC`, `q20_rtc=`) since patch 0201; all three are off without their words.
So are the cameras, in both since patch 0205: their power file (`CONFIG_Q20_CAMERA_POWER`) and upstream's
capture driver (`CONFIG_Q20_CAMERA_CAPTURE`), `q20_cam=`.

Neither Android configuration has virtual terminals (`CONFIG_VT`) or a framebuffer console since patch 0210. With them
every key of the keyboard also went to `/dev/console`, where Android's `init` keeps a shell on debuggable builds (user
`shell`, no password): a line typed anywhere on the phone was run as a command, with the screen locked as well. Seen on a
phone on 2026-12-25. Kernel messages go to the RAM console, which has no terminal behind it, so opening `/dev/console` now
fails (`ENODEV`) and `init` switches that service off; the log then has `unable to open an initial console` once. The boot
picture is `q20_fb`'s own and never was a console.

The torch (`CONFIG_Q20_TORCH` with `CONFIG_Q20_GSBI8_I2C`, `q20_torch=`) and the charge supervisor
(`CONFIG_Q20_CHARGE`, `q20_charge=`) are in both Android configurations since fork patches 0150 and
0151 (2026-12-10), after they ran on a phone with the test kernel that day: the torch on for 35 s
without the chip timer, a charge at 100 % with no failure. On that run the supervisor started a
charge again about every 40 s on the full battery; patch 0152 adds a rest after an end of charge
(`mach/q20_charge_rest.h`, host test `charge-rest-test.py`): on the phone on 2026-12-11, 1 start
in 1919 s on a full battery, where there had been 10 in 405 s. The release
kernel with both has run on a phone since 2026-12-11.

Patches 0154-0178 are upstream's work of 2026-12-09 to 2026-12-11 (its patches 0108, the standby
half of 0109, 0111-0113 and 0115-0134), taken into this series on 2026-12-11 with upstream's
`From:` lines: standby while blanked, camera capture, the modem and the voice of calls. They have
run on upstream's phone, as the sections below say, and of this fork's phone only camera capture
has; the others are in the test configuration only. Patch 0179 is this fork's: it keeps the voice code of patch 0169 out of the
release kernel, which has sound here and not upstream. The release kernel built from patches
0001-0179 has the symbols of the one built from 0001-0153 (checked with System.map on
2026-12-11).

### Finding the audio codec (test configuration)

Sound is in both Android configurations since fork patch 0148 (2026-12-10): `CONFIG_Q20_AUDIO_PROBE`
(with `CONFIG_SLIMBUS`, `CONFIG_SLIMBUS_MSM_CTRL`, `CONFIG_WCD9310_CODEC`) and `CONFIG_Q20_AUDIO_PLAY`
(with `CONFIG_SND_SOC`, `CONFIG_SND_SOC_Q20_CLASSIC`). Until then they were test aids. On a phone
the speaker and the handset microphone ran with the test kernel (2026-12-08 and since); the release
kernel has run on a phone since 2026-12-11.

`CONFIG_Q20_AUDIO_PROBE` (`arch/arm/mach-msm/board-q20-audio.c`) is the first step towards
sound: it only finds the WCD9310 codec over SLIMbus and reads its identification. By itself it
registers no sound card, never writes a speaker amplifier pin and does not address the audio
DSP (no shared memory, RPM request or firmware). It is off unless the command line says so:

| `q20_audio=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `state` | read only: the audio clocks, TLMM 59-62, the codec rails and PM GPIO 18 and 34 as found, and the SLIMbus manager's registers while its clock runs; logged as `q20: audio:` lines |
| `probe[,noreset]` | `state`, then: the SLIMbus core clock (left alone when it runs at 24.576 MHz; switched on when it is off, or set up but with its branch off as BB10 leaves it when quiet), the SLIMbus manager (without its BAM, without answering the DSP's satellite protocol), a 20 ms codec reset through PM GPIO 34 (not with `noreset`), and the codec core driver reads the codec's ID and version |

The register values the file relies on and which of them are assumptions are listed at its
top. `tools/audio-probe` has the read-only scripts that go with it, for BB10 and for the
Linux test shell.

### Speaker playback through the audio DSP (test configuration)

`CONFIG_Q20_AUDIO_PLAY` adds two `q20_audio=` values. BB10 loads the audio DSP and leaves it
running through the handoff; nothing here loads, stops or restarts it, and nothing is sent to
the modem.

| `q20_audio=` | What happens |
|---|---|
| `dsp` | `state`, then `arch/arm/mach-msm/qdsp6v2/apr_tal_q20.c` adopts the shared-memory channel `apr_audio_svc` that BB10 left open to the DSP (it writes only that channel's FIFO, the head, tail and flag fields `smd.c` writes for an open channel, and bit 15 of the APCS IPC register; `smd.c` is not set up and SMSM is not written), drops what the DSP had written for QNX, and asks the DSP's core service for its version. Nothing else |
| `play[,noreset]` | `dsp`, then `probe` with the SLIMbus manager answering the DSP's satellite protocol, then the sound card (`sound/soc/msm/q20-classic.c`): PCM device 0 (MultiMedia1) through the DSP to SLIMBUS_0_RX and the codec's `tabla_rx1`; every gain control is set to its lowest value when the card completes |

Only packets for the DSP's CORE, AFE, ASM and ADM services leave the transport; voice services
and the modem are refused. The codec master clock (12.288 MHz) is switched on only while a
stream runs, and only when BB10 left it set up for that rate.

Voice of circuit-switched calls (patches 0169-0172, upstream's 0125-0128; on upstream's phone a
call has audio): the test configuration builds the voice driver (`CONFIG_SND_SOC_VOICE`), but it
acts only with `q20_audio_voice=on` next to `q20_audio=play` (default off; `make-atags.py`
refuses the word for a kernel without the option and without `q20_audio=play`). With it the
transport also lets through the commands of such a call to the DSP's voice services MVM, CVS and
CVP, and nothing else of them: passive control of the modem's MVM and CVS, the vocproc of CVP,
start, standby and stop, mute, volume index, TTY, wide voice and user interface properties. The
two vocproc commands that name AFE ports go out only with the card's ports 0x4000 (SLIMBUS_0_RX)
and 0x4001 (SLIMBUS_0_TX), and `q6voice.c` refuses every other port, VoIP, VoLTE, the external
echo reference and in-call music and recording before anything is sent. `check-image.py
--android --test` reads the list from the image (item 8i). The card then has a fourth PCM
device, 3 (`CS-Voice`, hostless): open its playback and capture after setting `SLIM_0_RX_Voice
Mixer CSVoice` and `Voice_Tx Mixer SLIM_0_TX_Voice`; the codec's controls choose the earpiece
(`RX1 MIX1 INP1` RX1, `DAC1 Switch`, `EAR PA Gain`, `RX1 Digital Volume`) or the speaker.
Nothing is sent to the modem; the modem's own voice manager in the DSP is joined as a passive
client. The release configuration has neither `q6voice.c` nor, since patch 0179, the gate in the
transport: there the voice services are refused whatever the command line says.

The speaker amplifier is not switched by the card. `/sys/kernel/q20_audio/amp` (root only)
switches it: `echo on` for `amp_ms` milliseconds (default 1000, at most 10000), after which it
goes off by itself, `echo off` at once. Its pin is not known yet, so it is a parameter:
`q20_audio_amp=tlmm:<n>[,low]` or `q20_audio_amp=pm:<n>[,low]`, from the amplifier finder of
`tools/audio-probe`. Without it the switch refuses. It also refuses until one stream has run
through the codec since boot (the digital path ran with the amplifier off) and unless the pin
is a GPIO output as BB10 left it; it writes only the pin's output value.

Through the copy callback (`read`/`write` on the PCM device, not `mmap`) the card moves every
frame a call asks for, from as many DSP buffers as that needs: playback since patch 0108,
capture since patches 0114 and 0184. A capture buffer goes back to the DSP only once all of its
data was read; a partly read one is kept for the next call.

### Charge control (both Android configurations)

`CONFIG_Q20_BATT` (`arch/arm/mach-msm/board-q20-batt.c`) reads the battery gauge and the
charger and is in both Android configurations. Whether it writes the charger is decided by
`q20_chg=` on the command line; the boot configurations in `devices/classic/boot` do not set it,
so the charger keeps running on what BB10 left.

| `q20_chg=` | What happens |
|---|---|
| `leave` (default) | no charger register is written |
| `guard` | only stops charging (CHG_CNTRL bit 1) outside 6-53 C, above 4360 mV, with a foreign battery, a hot SoC, an unknown temperature, or at the end of charge |
| `stock` | `guard` plus the stock temperature bands written to IBAT_MAX and VDD_MAX (425 or 1075 mA, 4000 or 4350 mV), whatever BB10 left |
| `limit` (patch 0085) | the stock bands, each cut to what BB10 left in IBAT_MAX and VDD_MAX at the handoff and never above 1075 mA / 4350 mV; stops on any failed read; never clears a stop BB10 left. The decisions are in `mach/q20_chg_policy.h`, which `chg-policy-test.py` runs on the host |

Every mode other than `leave` needs `q20_batt=on,...,adc` (the battery thermistor), `stock` and
`limit` also `rt`; `make-atags.py` refuses a command line without them. Writing `chg=stop` to
`/proc/q20_batt` (patch 0086) stops charging at once and keeps it stopped until the next boot;
it is refused when `q20_chg` was `leave` at boot. The approach, the risks and the phone test are in
[docs/hardware/charging.md](../../docs/hardware/charging.md). In the test configuration
(`CONFIG_Q20_CHG_SIM`, patches 0087 and 0088) writing `chg_sim=<C x10>` there makes `limit`
decide a second time with that battery temperature and apply the tighter of the two decisions,
so the bands and the stops at 6 and 53 C can be tried without heating or cooling the cell;
`chg_sim=off` ends it. Android and the thermal shutdown keep the real reading.

### SoC temperature calibration (both Android configurations)

`q20_thermal=` (patch 0050) converts TSENS codes to degrees with one calibration byte per
sensor, from `q20_tsens_cal=b0,..,b4` or, with `q20_thermal=...,fuse`, from QFPROM. Since patch
0089 both are checked against the codes read at boot (`board-q20-tsens-cal.c`) and refused
bytes fall back to the estimate, as no calibration does. `echo fuse > /proc/q20_batt` reads the
fuses at run time and only shows what they would give;
`/sys/devices/platform/q20-batt/tsens_calibration` says which calibration is in use. The boot
configurations do not ask for the fuses yet: see
[docs/hardware/thermal.md](../../docs/hardware/thermal.md).

### Bounded test suspend (test configuration)

`CONFIG_Q20_STAY_AWAKE` (both Android configurations) holds a wakelock and refuses suspend.
`CONFIG_Q20_SUSPEND_TEST` (`arch/arm/mach-msm/board-q20-sleep-test.c`, fork) lets the kernel's
suspend and resume path run without any sleep state of the SoC:

| `q20_suspend=` | What happens |
|---|---|
| `never` (default) | suspend is refused, as before |
| `allow` | no wakelock and no refusal: a suspend runs `msm_pm_enter()` of the tree (WFI with whatever SPM program BB10 left). Never tried; do not use |
| `test[,<s>][,auto]` | `echo mem > /sys/power/state` freezes user space and suspends every driver; then CPU0 polls with interrupts off for at most `<s>` seconds (default 10, at most 300), and never closer than 60 s to the TrustZone watchdog's latest pet, pets the AP and PMIC watchdogs every 5 s and stops early on a pending wakeup interrupt. Afterwards the slept time goes into the wall clock, `CLOCK_BOOTTIME` and the TrustZone pet schedule. The wakelock stays unless `auto` is given, so Android does not suspend by itself. CPU1 must be offline (`q20_smp=off`) |

`/sys/kernel/q20_suspend/seconds` (root) changes the length, `last` shows the last result (time
slept, what ended it, the wakeup set of the GIC), and each suspend leaves one `q20: suspend test`
line in the kernel log. Nothing is saved in power: the CPU spins. `make-atags.py` refuses
`q20_suspend=test` for a kernel without the option. [`docs/hardware/suspend.md`](../../docs/hardware/suspend.md)
has the analysis and the phone test.

### Notification LED (both Android configurations; `q20_led=on` run on this fork's phone on 2026-12-18 and on upstream's)

The red, green and blue LED above the screen hang off the RGB outputs of the PM8922, each fed by
one bank of the PMIC's light pulse generator (LPG). `CONFIG_Q20_LED`
(`arch/arm/mach-msm/board-q20-led.c`, patch 0186 from upstream (its 0142) in place of the
fork's driver of patch 0094, built by both Android configurations since patch 0095; patch 0195 is
upstream's later change to its 0142: the 32 kHz clock, and the value written while the bank runs)
is off unless the command line says so. The four boot configurations of `devices/classic/boot`
and `hardened.json` have `q20_led=on`; upstream's `development.json` has not, because its command
line has no room left under the 1024-byte limit.

| `q20_led=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `probe` | read only: the PMIC model, 0x12D, 0x12E, 0x130, 0x143, 0x144, 0x14D and 0x13C-0x142 of whichever bank is selected, logged at boot (lines starting `q20: led: probe:`) and again on every read of `/sys/devices/platform/q20-led/regs` (root). No LED devices |
| `on` | the same lines, then the LED class devices `red`, `green` and `blue` (0-255), the names `lights.msm8960` writes to, and that HAL's group files on their parent device (`/sys/class/leds/red/device/` = `/sys/devices/platform/q20-led/`): `lock`, `blink`, `grpfreq` (the blink period in 50 ms) and `grppwm` (the lit part of the period, 0-255). Refused unless the PMIC is a PM8922 and 0x12D has only bits 2:0. Gate bits found set at the handoff are cleared; nothing else is written until a light is asked for |

Where the register use comes from:

| Fact | Source |
|---|---|
| LPG bank 5 is red, 4 green, 3 blue; 0x12D gates the outputs with bit 2 red, bit 1 green, bit 0 blue | BB10's LED driver for this board, its PM8922 branch run on a computer against a made-up SSBI bus |
| Setting a bank up: 0x143 = bank, 0x13C bits 3:0 cleared, 0x14D bits 3:2 set, 0x13D bit 6 set, 0x140 = `6A`, 0x13F = 0, the bank's bit of 0x130 and 0x144 set. A light: 0x13C bits 3:2, 0x13F = the PWM value, the gate bit | the same run |
| BB10's driver writes bit 2 of 0x13C (PWM on) first and 0x13F after it. It treats the PWM value as 8 bits on this PMIC, up to `FF`; 0x14D bits 3:2 seem to choose that (an inference) | read from its code |
| BB10's PWM value of a colour at full: red `DC`, green `50`, blue `B4` | BB10's LED configuration for this board |
| 0x13C-0x142 are the LPG controls of the bank 0x143 selects, 0x130/0x144 the bank enables, 0x12D/0x12E `RGB_CNTL1/2`; 0x140 bits 6:5 choose the clock (1 = 1 kHz, 2 = 32 kHz, 3 = 19.2 MHz), bits 4:3 the pre-divider, bits 2:0 the exponent; 0x141 bit 0 set means a PWM value of 9 bits, clear 6 bits, in those drivers | `pm8xxx-pwm.c` and `leds-pm8xxx.c` of the base tree, which drive the same PMIC family |
| 0x12D = `00` and 0x12E = `06` under BB10 with the LED dark | read on a phone |
| Under Linux the LED stays dark with a bank on the 19.2 MHz clock (0x140 = `6A`): in BB10's set-up above, and in the state BB10 itself had lit it in (table mode, 0x13C-0x142 = `de 06 c5 dc 6a 42 64`, gates `07`) | seen on upstream's phone, 2026-12-20, with the raw register files below, every register read back |
| BB10's set-up with only 0x140 changed to `40` (32 kHz, pre-divider bits 0, exponent 0) lights the LED at once: bank 5 with 0x13C-0x142 = `dc 46 c5 3f 40 40 64` and 0x12D = `04` is red | the same phone and day |
| 0x141 bit 0 is clear on every boot (`40` after BB10 had the LED dark, `42` after it had it lit). By `pm8xxx-pwm.c` that is a value of 6 bits; BB10's code treats it as 8 bits, and `FF` written to 0x13F was accepted and lit. The period of the PWM is not established. 0x12E stayed `06` and blue lit with it, so 0x12E needs no write | the same phone and day |
| With all three banks on 0x140 = `40`, red/green/blue: the low 6 bits of BB10's values (`1C`/`10`/`34`) looked plain blue, `36`/`14`/`2C` light purple, `36`/`26`/`26` close to white; red alone at `3F` is clearly visible | the same phone and day, judged by eye |
| The value must be written while the bank runs. On a boot where BB10 handed over with its LED off (banks as found `d8 4x cx 00 6a 40 64`, 0x14D `0c` in each bank), the driver as it was then (0x13F = the value first, 0x13C bits 3:2 after it) left the bank at `dc 46 c5 36 40 40 64` with its gate set, and the LED was dark. Clearing and setting the bank's bit of 0x130 and 0x144 did not light it. One more write of 0x13F while 0x13C held `dc` lit it at once: with `FF`, and with the very `36` that was there already, nothing else changed. The same for green and blue | the same phone and day, the lights service stopped, every register read back |
| On another boot, where BB10 handed over with its LED blinking (banks as found `da 0x cx 00 6a 42 64`, gates `07`), the driver as it was then lit the LED: blue steady for the camera, green blinking for a notification. Why there and not on the other boot is not explained | the same phone and day |
| 0x216 (charger block; bits 5:4 choose the supply of the LED) reads `18` under Linux, BB10's setting (`01` = VPH_PWR): no write is needed, and the driver does not touch it | the same phone and day |

So after the handoff the 19.2 MHz clock does not reach the LPG. That is what was seen; the reason
is not established, and 0x140 = `20` (1 kHz) was not tried in a valid state. The driver therefore
sets a bank up as BB10 does except 0x140 = `40`, and its values at full are red `36`, green `26`,
blue `26`: the ones that looked close to white, not a known fraction of the PWM period. Android's 1-255 scales linearly onto 1 to the colour's value at full, rounded up, so no
brightness above 0 gives the value 0. What the driver writes:

| Step | Writes, in this order |
|---|---|
| A bank's set-up, once before its first light, whatever BB10 left in it (BB10 hands a bank it had lit over running in table mode) | its gate bit of 0x12D cleared; 0x143 = bank; 0x13C bits 3:0 cleared; 0x14D bits 3:2 set; 0x13D bit 6 set; 0x140 = `40`; 0x13F = 0; the bank's bit of 0x130 and of 0x144 set |
| A light, and every change of its value | 0x143 = bank; 0x13C bits 3:2 set and bits 1:0 clear (PWM and output on, no ramp; written when it does not hold that already); then 0x13F = the value, written every time; then the gate bit of 0x12D |
| Dark | the gate bit cleared; 0x13F = 0; 0x13C bits 3:0 cleared |
| A turn of the blink | the gate bits of 0x12D alone. The banks keep running with their values while the gates are closed, so no value is written again |

Seen on upstream's phone with this sequence (2026-12-20, the hardened configuration, through
Android's lights HAL): blue while the camera was in use and dark when the camera closed; red,
green, blue and white from the LED screen of the hardware test app; and the same on a boot where
BB10 handed over with its LED off, the case the earlier order left dark. A green blink for a
notification with the screen off was seen once there, on an earlier build of this driver. On this
fork's phone, with patch 0186 alone and `q20_led=on` in the boot configurations since 0.3.1, each
colour lit and turned off, and a notification blinked the LED with the screen off (2026-12-18).

Not confirmed on a phone:

- That the LED goes dark at a restart (step 5 below).
- That a running bank keeps its value while its gate is closed and opened again. The blink relies
  on it.
- The period of the PWM, and so which fraction of full brightness the values at full are.
- What 0x14D is, and whether the light needs its bits 3:2 or the bank enables.
- BB10's LED after a restart into BB10. The driver leaves 0x140 = `40` in the banks it used.
  BB10's driver writes 0x140 = `6A` itself when it sets a bank up (the run on a computer above),
  so BB10's LED should work again; this has not been checked on a phone.
- 0x141 is not written. The bank that lit had `40`; a light with the `42` BB10 leaves after a lit
  LED was not recorded.

Every PMIC write goes through one function that lets through only: 0x143 = 3, 4 or 5; 0x13F up to
the value at full of the bank selected; 0x140 = `40`; changes of 0x13C bits
3:0, 0x13D bit 6, 0x14D bits 3:2, 0x12D bits 2:0 and 0x130/0x144 bits 5:3. No regulator, charger
or boot area; LPG banks 0-2 and the keyboard light's block (0x270-0x27F) are not touched. Blinking is done by the gate bits
on a timer, all lit colours together. The lights go off at reboot, halt and power off; at a panic
or a hang a lit LED stays lit. `/sys/devices/platform/q20-led/state` shows what was asked for, what
was written and the counters without touching the bus.

For finding out by experiment what lights the LED, patch 0199 (upstream 0154) adds `CONFIG_Q20_LED_RAW`. It is for
debugging only and never part of a release: no configuration sets it, `check-android-config.py`
fails a release or hardened kernel that has it, and `check-image.py` fails every kernel that has it
(`PMIC writes of board-q20-led.c`: a second function calls `msm_ssbi_write`), which is expected for
such a build. A kernel with it has two more files for root in
`/sys/devices/platform/q20-led`:

| File | What it does |
|---|---|
| `raw` (0600) | `echo "ADDR VALUE" > raw` (hex) writes one register without the filter above, with `q20_led=on` only. Refused (`EPERM`) unless the address is 0x12D, 0x12E, 0x130, 0x13C-0x146, 0x14D or 0x216. Of 0x216 only bits 5:4 change: `echo "216 VAL" > raw` writes `(old & ~0x30) \| (VAL & 0x30)`. `echo ADDR > raw` chooses the register `cat raw` returns as `0xADDR 0xVAL`: any PMIC address 0x000-0x3FF, since a read changes nothing |
| `dump` (0400) | 0x12D, 0x12E, 0x130, 0x143, 0x144, 0x145-0x147, 0x216, 0x10C and 0x112-0x118, one per line, then a line for each of banks 3, 4 and 5 with 0x13C-0x142 and that bank's 0x14D. With `q20_led=on` it selects each bank through 0x143 and writes back the selection it found; with `q20_led=probe` it writes nothing and shows the bank that is selected |

0x145 and 0x146 are `LPG_LUT_CFG0/1` of `pm8xxx-pwm.c`: the lookup table of the LPG's ramp mode, one
table of 64 values for all eight banks. An entry is stored by writing bits 7:0 of the value to
0x145, then bit 8 of the value (in bit 7) and the index (bits 5:0) to 0x146. 0x147 is `LPG_TEST`
and is only read. After a raw write the driver forgets the bank selected, the gates and every
colour's set-up, so the next light sets its bank up from the start; a blinking light keeps writing
the gates, so switch the lights off before an experiment. To build such a kernel, put the line
`CONFIG_Q20_LED_RAW=y` in a file under `kernel/msm8960/out/work/` and build with

    CONFIG_FRAGMENT=out/work/led-raw.config OUT_NAME=q20_android_test_defconfig-ledraw \
        kernel/msm8960/build.sh q20_android_test_defconfig

Used on upstream's phone (2026-12-20, `q20_led=on`) for the findings in the table above.

To try the driver on a phone, with a test kernel and a `dev` image (root shell), one step at a time:

1. Boot with `q20_led=probe` added to the command line of a copy of
   `devices/classic/boot/development.json` (`BB2DROID_BUNDLE_CONFIG` names the copy when the boot
   bundle is made; a new kernel or command line reaches the phone as a new boot bundle, installed
   from BB10). Expect three
   lines `q20: led: probe:` in the kernel log: the PMIC model `0x0a`; 0x12D `0x00` when BB10 left
   the LED dark (a bit of 2:0 set if it was lit) and 0x12E (`0x06` when read under BB10); the bank
   enables, the bank select and 0x14D; seven bytes for 0x13C-0x142; then `nothing written, no LED
   devices`. A model other than `0x0a`, a read failure or 0x12D with a bit above bit 2 means stop:
   `on` would refuse too. Keep the lines; they are the first reading of these registers under
   Linux.
2. Boot with `q20_led=on`. Expect the same lines and `q20: led: /sys/class/leds/red, green, blue
   on LPG banks 5, 4, 3 ...`. The LED must stay dark.
3. `echo 255 > /sys/class/leds/red/brightness`: the log shows `q20: led: red: bank 5 as found ...`
   once, and the LED should light red. `cat /sys/devices/platform/q20-led/state` must show
   `errors=0 refused=0`, `value=54` for red and `gates=4`. `echo 0` switches it off. Repeat with
   `green` (`value=38`, `gates=2`) and `blue` (`value=38`, `gates=1`), then all three at 255,
   which should look close to white, and red at 255, then 128, then 1 without a 0 between
   (`value=54`, `28`, `1`): the light must dim at each step. A colour that lights the wrong LED,
   or none, or a value that does not show, is the finding: note it with the `state` and `regs`
   output.
4. Blink: `echo 255 > /sys/class/leds/green/brightness`, then in `/sys/devices/platform/q20-led`
   `echo 40 > grpfreq; echo 64 > grppwm; echo 1 > blink` gives 0.5 s lit every 2 s; `echo 0 >
   blink` makes it steady again.
5. Restart into BB10 with a colour lit: the LED must go dark at the restart, and BB10's own LED
   must still work afterwards (the driver leaves 0x140 = `40` in the banks it used; see "Not
   confirmed" above).

Android's side: `init.classic.rc` of both device trees gives user `system` the three `brightness`
files and `/sys/class/leds/red/device/{lock,grpfreq,grppwm,blink}`, and the lights HAL (in
upstream's 12L tree `devices/classic/android/device/lights`, or `lights.msm8960` with
`Q20_LIGHTS_HAL := caf`; in the fork's Android 11 tree `lights.msm8960`) writes them in the order
`lock` 1, the colours, `grpfreq` and `grppwm` for a blinking light, `blink`, `lock` 0. In the 12L
tree the same can be watched from Android with the LED
screen of the hardware test app (steady colours set at once; a notification light that blinks
with the screen off) and with the camera or the sound recorder open (blue, magenta); `logcat -s lights.q20` shows a node the HAL could not
write. Seen on upstream's phone (2026-12-20): the test app's red, green, blue and white, and blue with the
camera open. Not seen: magenta with the microphone in use. Steps 1 to 5 above have not been gone
through one by one on a phone with the driver as it is now.

[docs/hardware/notification-led.md](../../docs/hardware/notification-led.md) has the earlier
evidence and the read-only probe for BB10.

### Camera and flash state (test configuration, not run on a phone yet)

`CONFIG_Q20_CAMERA_PROBE` (`arch/arm/mach-msm/board-q20-camera.c`, patches 0097-0098) is the first
step of issue #43 on the Linux side: it shows what BB10 left of the two cameras and the flash at
the handoff. It registers no camera, I2C bus or regulator and writes nothing.

| `q20_camera=` | What happens |
|---|---|
| `off` (default) | nothing is read |
| `state` | at boot, logged as `q20: camera:` lines, and again on every read of `/proc/q20_camera` (root only): TLMM 1, 3, 4, 5, 20, 21, 22, 25, 36, 37, 78 and 91; the GSBI4 and GSBI8 clock words and halt bits, the PLL8 vote and status; the multimedia clock controller's camera AHB and AXI gates, CAMCLK0-2, CSI0-2, the CSIPHY timers, the VFE, `MISC_CC`, the VFE footswitch, the reset words and halt vectors; the RPM request and acknowledge words of L11, L12, L16, LVS4 and LVS5; over SSBI (read requests only) the PMIC model, those rails' control bytes and the flash current sinks `FLASH_DRV0/1` |

It reads only through the static I/O map (TLMM, the two clock controllers, the RPM message RAM)
and `msm_ssbi_read()`. It does not read the CSIPHY, CSID, ISPIF or VFE blocks, the camera SMMU
or a QUP, whose clocks may be off (an unclocked block stalls the bus and the watchdog returns the
phone to BB10), and it addresses no sensor, actuator or flash chip.
[`docs/hardware/camera.md`](../../docs/hardware/camera.md) has the camera feasibility study and the
phone test.

### WFI in the idle loop (test configuration; booted on upstream's phone, effect not measured)

Every configuration has `CONFIG_Q20_NO_WFI`: the idle loop spins, so both cores stay busy at the
clock BB10 left. On this SoC a WFI also starts whatever sequence the core's power controller
(the SPM in its SAW2 block) is programmed for, and the L2's SPM may start its own; nothing in
Linux programs them, so they are as BB10 left them. `CONFIG_Q20_IDLE`
(`arch/arm/mach-msm/board-q20-idle.c`, patch 0092) reads them before it lets the loop execute WFI:

| `q20_idle=` | What happens |
|---|---|
| `spin` (default) | nothing is read; the loop spins |
| `survey` | read only, early in the boot (before CPU1 is released and before the GPIO chip is set up): SAW2 of CPU0 (`0x02089000`), CPU1 (`0x02099000`) and the L2 (`0x02012000`), registers +0x04-+0x2C (SPM_CTL at +0x20) and the sequence memory +0x80-+0xFC; TLMM GPIO 104 (the PMIC interrupt line of the reference design) and the ten direct-connect slots; logged as `q20: idle:` lines. The loop keeps spinning |
| `wfi` | `survey`, then WFI through the stock cpuidle path of `pm-8x60.c` (`msm_arch_idle`), but only if the SPM of each possible core is off or starts at the clock-gating sequence `03 0F` and the L2's SPM is off. Otherwise it refuses with the three dumps in the log and the loop keeps spinning |

Nothing is written to a SAW2, the TLMM or the PMIC: only the hlt counter of the idle loop
changes, from 1 to 0 and back (so `hlt` on the command line and the debugfs file `nohlt`, which
both turn WFI on without any check, are left alone). With the option built in, retention and both
power collapse modes are marked unsupported in the sleep-mode table at every boot.

`/proc/q20_idle` (root only; with `survey` or `wfi`) shows WFI entries and time per CPU
(cpuidle state 0), the AP watchdog's pet count and the registers as found at boot and now;
`echo wfi` checks again and switches WFI on, `echo spin` switches it off, `echo gpio [n]` samples a
GPIO (default 104) every 20 ms for 10 s. While WFI is on, each other CPU gets an IPI every 10 s; a
CPU that misses a round is logged and WFI goes off again.

### NFC controller (both Android configurations; run on this fork's phone on 2026-12-29)

`CONFIG_Q20_NFC` (`arch/arm/mach-msm/board-q20-nfc.c`, patches 0224 and 0226) registers the controller, a Broadcom BCM20795 at 0x76 on
GSBI8, as a client of the base tree's `drivers/nfc/bcm2079x-i2c.c` with its interrupt (TLMM 106), its power enable (72) and its wake line
(68). `/dev/bcm2079x-i2c` passes the packets of Android's HAL. At probe the controller is switched off, and it stays off until Android switches NFC on.
No PMIC register is written. `q20_nfc=off` leaves it as BB10 left it. After a pause the controller sleeps and does not answer the first
write; the driver of the base tree gave up then, a command was lost, and Android's NFC service restarted. Since patch 0230 it writes again, up to 30
times about 1 ms apart (`dmesg`: `asleep: answered at try N`). What it answers and what Android needs:
[docs/hardware/nfc-fm-video-out.md](../../docs/hardware/nfc-fm-video-out.md#nfc-on-the-phone-2026-12-29).

### Torch through the MAX77387 (test configuration)

The Classic's flash and torch LED driver is a Maxim MAX77387 at 0x4A on the I2C bus of GSBI8,
which also carries the NFC controller. BB10 switches its torch over I2C only.
`CONFIG_Q20_TORCH` (`arch/arm/mach-msm/board-q20-torch.c`, patches 0117-0120; the bus is
`board-q20-gsbi8.c`) is off unless the command line says so:

| `q20_torch=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `on` | at boot: LVS4 (PMIC 0x066, the chip's supply) read over SSBI; GSBI8 registered as I2C adapter 8 at 400 kHz once TLMM 36/37 are on function 1, its QUP clock holds the 24 MHz BB10 programs, PLL8 runs and GSBI8_CTRL carries I2C (GSBI8_CTRL is never written and PLL8 is not voted for); the chip's registers 0x00-0x0E, 0x10 and 0x11 read and logged. Then the LED class device `torch`. Nothing is written to the chip before the first switch-on, except 0x08 = `C0` when a trigger was left set at the handoff |

The chip is written through one function that lets through BB10's values only: 0x08 `C0`/`F8`,
0x06 `00`/`B2` (code 25, 101.6 mA, BB10's 100 mA; every brightness above 0 gives this level),
0x07 and 0x0A-0x0C `00`, 0x10 `5F`, 0x11 `01`, 0x09 `C6`, 0x0D `CF`, plus one value BB10 does not
use: 0x0E `7C`, the chip's one-shot torch timer at 22.5 s (BB10 writes `80`, timer off; 22.5 s is
the longest the chip offers). The flash current registers 0x04/0x05 and the flash trigger bits of
0x08 are never written; no pin, PMIC register, regulator or RPM request is touched. While lit the
torch is re-triggered every 10 s: 0x08 `C0`, then, once STATUS2 reports the event done (after the
ramp-down, about 7 ms), 0x08 `F8`, which starts a new event and a new timer; the LED dips for about
15 ms. `C0` and `F8` written back to back do not restart the timer (seen on the phone: the LED went
dark 22.5 s after the switch-on, STATUS2 0x44). When Linux stops (a panic or a hang, where I2C
cannot be used) the chip ends the torch within 22.5 s of the last re-trigger. STATUS1/2 are read
every second while lit, so an end by the chip shows as brightness 0 within about a second.

Switching on is refused with LVS4 off, the battery at 5 % or less, overheating or at 45 C or more,
the SoC at the warm level, CHIP_ID1 not 0x91, a flash current register not 0, a chip fault, or
without the readings of `q20_batt=on` and `q20_thermal=ro|on`. The torch goes off after `limit_s`
seconds (`/sys/class/leds/torch/limit_s`, 1-300, default 300; a lower value acts at once), on
suspend, reboot and power off, and on a fault or a failed check while lit. `/proc/q20_torch`
(root only) shows the state, the bus and chip registers and the counters; `echo read` reads the
registers again, `echo chiptimer` lights the torch once without re-triggers so that the chip's
timer must end it.

### Camera power and sensor ID probe (both Android configurations; run on this fork's phone since 2026-12-09)

`CONFIG_Q20_CAMERA_POWER` (`arch/arm/mach-msm/board-q20-campower.c`, patches 0121-0122) is the first
step towards the cameras: it powers one camera the way BB10 does, reads the sensor's identification
over I2C and powers it down again. It sets up no CSI receiver, VFE or V4L2 device.

| `q20_cam=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `on` | at boot, nothing powered: GSBI4 registered as I2C adapter 4 at 100 kHz once TLMM 20/21 are on function 1, its QUP clock holds BB10's 24 MHz, PLL8 runs and GSBI4_CTRL carries I2C (never written; no PLL8 vote); the camera pins (TLMM 1, 4, 5, 20, 21, 22, 25), CAMCLK0/1, the RPM request and acknowledge words of L12/L16 and their PMIC enable bits read and logged; `/proc/q20_cam` (root only) |
| `stack` | everything of `on`, and the camera driver may hold one camera powered through `q20_campower_hold()` (patch 0127): the same refusals and power-up table as a probe, no 2 s limit and no backstop timer, powered down on suspend, reboot and power off; probes are refused while it holds one, and 0x10 and 0x0E are left to the rear camera's driver. `CONFIG_Q20_CAMERA_STACK` (patch 0129) then adds the camera server and the OV8835 at 0x10, and from patch 0137 the camera blocks, the DRV201 at 0x0E and `/proc/q20_camstack`. During the driver's hold the rear MCLK runs at 24 MHz (patch 0139), BB10's 16 MHz words go back at the power-down. With this value 64 MiB of memory are set aside at boot for the camera heap (patch 0138) |

Power is applied only by `echo probe rear > /proc/q20_cam` or `echo probe front > /proc/q20_cam`.
The power tables follow BB10's camera platform and sensor libraries:

| Camera | Power-up | ID read | Power-down |
|---|---|---|---|
| rear (S5K3H7 or OV8835 at 0x10, TI DRV201 lens driver at 0x0E) | TLMM 1 and 25 low; TLMM 22 (CAM_1V8_EN) high; RPM L16 (2.825 V) and L12 (1.25 V); CAMCLK1 at 16 MHz on TLMM 4 function 2; TLMM 25 high; 5 ms | S5K3H7: 16-bit register 0x0000 = 0x3087 (or 0x0032); OV8835, 350 us later: 0x300A/0x300B = 0x88/0x30; then the DRV201's STATUS (0x05; it has no ID register), logged only | 50 us; TLMM 25 low; L12, L16 off; CAMCLK1 off; TLMM 22 low; the reset pins back as found |
| front (A2030 = Aptina MT9D015 at 0x36) | TLMM 25 and 1 low, 1 ms; TLMM 22 high; RPM L16; CAMCLK0 at 16 MHz on TLMM 5 function 1; TLMM 1 high 1 ms, low 2 ms, high 5 ms | 16-bit register 0x3000 = 0x1501 | TLMM 1 low, 5 ms; L16 off; CAMCLK0 off; TLMM 22 low; the reset pins back as found |

The one deliberate difference from BB10 is the 5 ms after the rear reset release for both rear
sensors (BB10 waits only for the OV8835). The RPM words are BB10's: L16_0/1 `0x00AB1B28`
`0x0010012C` and L12_0/1 `0x009312D0` `0` while a camera runs, `0x00800000` `0x00100000` and
`0x00800000` `0` closed. One regulator per request, polled for the answer as `q20_mmfab=` does,
and then the PMIC enable bit is read until it follows (at most 20 ms). CAMCLK MD/NS must already
hold BB10's 16 MHz values (`0x1F9`, `0xFA00C002`); only the M/N, root and branch bits of CC are
written. The I2C side is one function that sends a register pointer from a fixed table and reads;
no sensor or DRV201 register is written.

A probe is refused unless everything is found as BB10 leaves it with the cameras closed (TLMM 22 an
output at 0, the reset and MCLK pins inputs, CAMCLK0/1 off, PLL8 running, the closed RPM words, the
PMIC enable bits of L12/L16 clear, no RPM answer waiting). For the RPM words the acknowledge word
decides, since it is what the RPM has applied: a request word that reads 0 beside a closed
acknowledge word counts as closed (patch 0197, upstream 0152; BB10 handed one boot over with L16_0 that way, and
every power-up of that boot was refused). A request is written whole before the RPM is told and
every power-down writes the closed words, so nothing depends on what the request word held. The
first time, the log has one line `q20: cam: RPM request word 0 beside BB10's closed acknowledge
word, taken as closed: ...` with the words of both rails. It is also refused less than 1 s after
the last probe, during reboot or suspend, and until the next boot after an RPM request got no
answer or another request's answer (a rail may then stay on until that boot) or after a switch-on
was rejected. No step and no read
starts later than 2 s after the first power step, an hrtimer at 3 s and the panic notifier switch the
reset pins, the MCLK and TLMM 22 off, and the first failed step ends the power-up. TLMM 2, 3 and 91
are never accessed. `cat /proc/q20_cam` shows the state as found at boot and at the last read, the
last probe with every step and its time, the tables and the counters; `echo read` reads the state
again (no write). The tables `q20_cam_up_rear`, `q20_cam_up_front`, `q20_cam_down_rear` and
`q20_cam_down_front` at the top of the file are where order and delays change; `check-image.py`
checks the pin, RPM and I2C tables (item 8c).

### Camera capture (both Android configurations, from upstream; run on this fork's phone since 2026-12-24)

`CONFIG_Q20_CAMERA_CAPTURE` (`arch/arm/mach-msm/board-q20-camera-capture.c`, patches 0156-0158)
takes raw 10-bit Bayer frames from the rear camera (S5K3H7 or OV8835, picked by the ID read at
power-up) and the front A2030 through CSIPHY, CSID, ISPIF RDI0 and a VFE32 write master into
memory. It brings in the V4L2 core and videobuf2 and nothing else of `drivers/media`. In the test configuration only
until patch 0205; what the pictures of this fork's phone are like is in
[docs/hardware/camera.md](../../docs/hardware/camera.md).

| `q20_cam=` | What happens |
|---|---|
| `on` | the probe above alone |
| `stack` | the probe and the camera stack above; the capture driver stays off (one value of `q20_cam=` at a time) |
| `v4l2` | the probe, and at boot two V4L2 capture nodes (cards `q20-rear`, `q20-front`) and `/proc/q20_cam_cap`, `/proc/q20_cam_frame` (root); nothing powered. Clocks from PLL8 only: CSI and CSIPHY timer 85.33 MHz, VFE 153.6 MHz (rear) / 76.8 MHz (front) |
| `v4l2,pll2` | the same with BB10's clock rates (CSI 177.78 MHz, rear VFE 228.57 MHz; the development line's choice). PLL2 is started for a stream while a camera is held, only when found off and with the L/M/N/CONFIG found at boot (BB10's: 29/17/27), MODE alone written; stopped with the stream, on an error, at reboot and at a panic. It starts in the order the 8960 tree uses for it (`sr_pll_clk_enable()`, patch 0166): out of reset, 10 us, bypass off, 60 us; its output goes on only once its lock bit (STATUS b0 on the phone; b16 is accepted too) holds for 50 us, at most 5 ms later; otherwise it goes back off and the stream runs on PLL8. `echo var pll2legacy 1` gives the earlier order (bypass off first) for a comparison; the `PLL2 started` line names the order used, how often the lock bit came, and TEST_CTL (read only). With a GPU clock rate from PLL2 (`q20_gpu_mhz=200` and above, patch 0189) the GPU code has started PLL2 and keeps it running: a stream then checks that it runs locked with BB10's L/M/N, uses it, and neither starts nor stops it. The same for a PLL2 that nobody in this kernel started and that runs all the same (patch 0197, upstream 0152, not run on a phone yet): BB10 hands it over running when its GPU was busy at the handoff, and before the patch every stream of such a boot fell back to PLL8 and delivered no frame at 1640x926. The line is `PLL2 found running, not started by this kernel ...: used as it is` |

Power comes from the probe's tables (patch 0121, `board-q20-campower.c`) through `q20_cam_hold()`; this file writes nothing in the
TLMM, the RPM or the PMIC. Sensor writes go through `q20_cap_i2c_write()` alone, which accepts the
registers and values of BB10's tables of the fitted sensor (init, modes, stream on/off, colour bars)
and, at runtime, only the exposure, gain, frame length and lens registers BB10 writes at runtime, inside BB10's
ranges (`q20_cap_rt`, checked by `check-image.py` item 8c2). The frame length is the mode's, and an exposure is clamped
to it, unless the client sets `V4L2_CID_EXPOSURE_AUTO_PRIORITY` (patch 0206): then an exposure longer than the mode's
frame makes the frame longer, up to 250 ms, as BB10 does in low light. Without it the rear preview, whose frames last
16.6 ms, stayed dark in a room lit by a lamp. The SoC side: the camera clocks (found
off as BB10 leaves them, written back as found afterwards), the VFE footswitch as
`footswitch-8x60.c` does it, CSIPHY and CSID with BB10's register values, ISPIF and the VFE as the
vendor VFE32 code sets up an RDI0 dump, and SCTLR.M of the VFE SMMU's context banks when found on.
The five ISPIF clocks run as `msm_ispif.c` enables them for 8960, and for the front camera CSI0 runs
beside CSI1 while the pix/rdi muxes point at CSID1 (both inputs of these muxes must run when they
switch; BB10 does the same). Before the VFE, its SMMU, a CSID, a CSIPHY or the ISPIF is touched (also
from the interrupt handler, the stop path and the panic notifier), the halt and reset bits of the
clock controller must show it clocked and out of reset; otherwise it is left alone. The VFE interrupt
is pinned to CPU0, and every hardware step of a start or stop is logged unthrottled as
`q20: cap: step N cpuM: ...` (the RAM console names the last step before a hang).
`echo var <name> 0|1` selects variants of the VFE and ISPIF set-up and of the PLL2 start order, for
the next start (`cat /proc/q20_cam_cap` lists them); with `var dump 1` (the default) `grab` and `rx`
add the VFE, ISPIF, CSID and SMMU registers, read 300 ms after the start, to the report. The
default path is BB10's viewfinder path (ISPIF PIX0 into the CAMIF, raw output), for V4L2 and the
test node: its frames are QCOM-packed, 6 pixels per 64-bit word, lines padded to 16 bytes (V4L2
fourccs `QB10`, `QG10`, `Qg10`, `QR10`; `raw2png.py --packing qcom10`). `echo path rdi0|rdi1` gives
MIPI RAW10 instead; no RDI path has delivered a frame on the phone yet.
The multimedia fabric needs `q20_mmfab=`. When the first start of a power-up gets no VFE interrupt
and RPM status word 27 shows the VFE port halted, board-q20-campower.c sends one RPM request (ids
88/89: `0x00000000 0x00000080`) to un-halt it, checks the answer as for the rails, and halts the port
again (`0x00000080 0x00000080`) at the power-down; BB10's camera finder read that word 0 in every
phase, so normally nothing is sent.

Buffers come from the default CMA area (`cma=`; 16 MiB unless the command line asks for more),
cached, at most 40 MiB together. Patch 0147 (upstream's 0114, in both configurations) removes the extra unlock of
`cma_mutex` after the allocation loop of `dma_alloc_from_contiguous()`, which let two CMA
allocations run at once; it changes the release kernel. Freed blocks are kept for 10 s (at most 6)
and given to the next allocation of the same size, so that a HAL that starts the same stream again
and again takes its buffers from the CMA area once (patch 0197, upstream 0152): on upstream's phone a loop of ten
such starts a second had ended with the Normal zone's free counter at 0 while its free lists held 563 MB.
Patch 0207 corrects what loses the count. A pageblock has three bits for its type and one that lets compaction skip it,
and `set_pageblock_skip()` also cleared the lowest type bit of the block after it. `alloc_contig_range()` marks the
blocks it has isolated, so in a range over two blocks or more the second one was not isolated any more: the allocation
failed at once, or the block's 4 MB stayed on the isolate list and the next allocation took them out of the counter
again. On this fork's phone the second full-size picture got no buffers, and 24 starts had cost 128 MB of the counter
(2026-12-24, before the patch); with it, after more than 100 starts, none of it is missing. Both corrections are Linux's
own of 2012 and 2013, which this kernel had taken the change without: [627260595ca6](https://github.com/torvalds/linux/commit/627260595ca6abcb16d68a3732bac6b547e112d6) (3.7) and
[6815bf3f233e](https://github.com/torvalds/linux/commit/6815bf3f233e0b10c99a758497d5d236063b010b) (3.13).
Patch 0208 keeps KSM's pages out of the area. Linux 3.4 never moves a page that KSM shares between processes, so one of
them in the middle of the area blocks every buffer around it. After 10 hours on this fork's phone 23 to 30 of 954 shared
pages stood there, no range of 8 MB was free of them, and the HAL took its photos from the preview, with a quarter of the
pixels (2026-12-25). With the pages separated again the next four photos were whole.
Patch 0209 gives the OV8835 a fourth mode, 1640x1232 at 30 frames per second: binned like 1640x926, with the rows of
3280x2464. BB10 has no such mode. A 4:3 preview then shows what an 8 MP photo takes; from 1640x926 it would lack a quarter
of the height. The other three modes, and the S5K3H7, are as before.
A stall watchdog (no frame for 1 s, or 8 bus overflows in a row),
an interrupt limit, close, suspend, reboot and the panic notifier stop the receiver and power down.
The HAL contract is in the notes (`camera-v4l2-interface.md`); the test node:

    echo clocks > /proc/q20_cam_cap; cat /proc/q20_cam_cap         read only
    echo smmu > /proc/q20_cam_cap                                  VFE SMMU state (two clocks on and off)
    echo init front > /proc/q20_cam_cap                            power, tables, read back, power down
    echo grab front bars > /proc/q20_cam_cap                       one colour-bar frame
    echo grab rear [bars] [full] > /proc/q20_cam_cap               1640x926, or 3280x2464 with full
    echo stream front 5 > /proc/q20_cam_cap                        5 s into one buffer, frame rate
    echo order rear GRBG > /proc/q20_cam_cap                       Bayer order the node reports
    echo csid df8|df10|bb10|auto > /proc/q20_cam_cap               CSID CID 0 decode (auto: 8-bit RDI, 10-bit pix)
    echo pll2 > /proc/q20_cam_cap                                  PLL2 started and stopped (lock check)
    echo fe front [pll8] > /proc/q20_cam_cap                       front end on and off, no receiver
    echo rx front [bars] [pll8] > /proc/q20_cam_cap                1 s of receiver, no write master
    echo rdi 734|6fc|auto > /proc/q20_cam_cap                      VFE register for RDI0's configuration
    echo grab front bars pll8 > /proc/q20_cam_cap                  pll8: this command on PLL8 alone
    echo var ispifctrl 0|1 > /proc/q20_cam_cap                     a variant of the VFE/ISPIF set-up (cat lists them)
    echo dump > /proc/q20_cam_cap                                  register dump of a running stream (read only)
    echo path rdi0|rdi1|pix > /proc/q20_cam_cap                    ISPIF interface and VFE input (pix: the default)
    echo ispif > /proc/q20_cam_cap                                 ISPIF 0x000-0x2FF of a running stream (read only)
    echo wmdump > /proc/q20_cam_cap                                write master 0 and CAMIF registers (read only)

The last frame is read from `/proc/q20_cam_frame`; `tools/camera-probe/pull-frame.sh` copies it to
the host and `tools/camera-probe/raw2png.py` makes a PNG.


### BB10's real-time clock (both Android configurations; run on this fork's phone on 2026-12-24)

The board starts no pm8xxx MFD core, so `rtc-pm8xxx.c` cannot bind. `CONFIG_Q20_RTC`
(`arch/arm/mach-msm/board-q20-rtc.c`, patch 0201) reads the PM8922's clock over the SSBI bus: control 0x11D (bit 7: it
runs) and the seconds in 0x123 to 0x126, each byte by itself and the whole twice. BB10 keeps it in UTC (lvdanseni's fork
read it on a phone on 2026-12-15, and it was right).

| `q20_rtc=` | What happens |
|---|---|
| `off` (default) | nothing is read |
| `on` | `/dev/rtc0`; `CONFIG_RTC_HCTOSYS` sets the system clock from it at boot |

There is no operation that sets the clock and no alarm: BB10 finds its clock as it left it, and Android logs that it
could not set the hardware clock.

### Touch: the controller's jitter filter (both Android configurations; run on this fork's phone on 2026-12-24)

Patch 0200 writes byte 8 of the F12 control 11 register of the S2716 to 4 after the controller is set up and after each
reset it reports. BB10's `libmtouch` writes 1 there. `/sys/devices/platform/q20-touch/f12_jitter` reads and sets it, 0 to
255; 0 switches the filter off. Measured on the phone of vietsman's fork (one 5 s hold per value, what is left after the
slow drift is taken out): 0 1.04 px, 1 0.66 to 0.91 px, 4 0.00 to 0.37 px, 8 0.00 px, at the same report rate. How much
it slows a fast drag was not measured.

### Krait clock switch (both Android configurations; `idle` run on this fork's phone on 2026-12-24)

`CONFIG_Q20_CPUFREQ_MUX` (`arch/arm/mach-msm/board-q20-cpufreq.c`, patches 0123, 0202, 0204, 0223) moves both cores
between the clock BB10 left (each core's HFPLL) and PLL8 (384 MHz), or HFPLL/2, with each core's clock multiplexer
alone. No cpufreq driver is registered. BB10 changes its clocks with the load, so the clock it leaves differs from one
handoff to the next: 1512 MHz at 1150 mV was measured first, 1242 MHz at 1100 mV on 2026-12-24, 594 MHz and 384 MHz (the
HFPLLs off, so that no switch is possible) on 2026-12-29. Since then the loader waits up to 700 ms for BB10 to reach full speed
([bb10/loader](../../bb10/loader/README.md)). That is not enough every time: 1512 MHz in a start with the cable in, 1026 MHz in one on
battery the same day. So the kernel does the rest itself, see "Full speed at boot" below.

| `q20_cpufreq=` | What happens |
|---|---|
| `off` (default) | nothing is read or written |
| `on` | at boot: each core's L2CPMR, AUX_CLK_SEL, HFPLL and SAW2 VCTL read and logged; `/proc/q20_cpufreq` (root only). Then full speed, see below |
| `idle` | the same, and 384 MHz while the backlight is at 0. Needs `q20_screenoff=on`, whose blank signal it follows; the clock found at the blank comes back first when the screen comes on. A switch that a check refuses leaves the clock as it is |

`echo 384`, `echo 756` or `echo 1512 > /proc/q20_cpufreq` switches every online core, each from
itself (`smp_call_function_single`), with the writes of `acpuclock-krait.c`'s
`set_sec_clk_src()` and `set_pri_clk_src()` to its L2CPMR (L2 indirect `0x4501`, `0x5501`): once
per core the secondary mux to AUX (`AUX_CLK_SEL` is already 3, PLL8) with SECCLKAGD around it,
then the primary mux (0 PLL8, 1 HFPLL, 2 HFPLL/2). 1512 and 756 are the names of the HFPLL and of HFPLL/2, whatever
they run at, and between them the core passes through 384 MHz. Every write is read back; when a field differs, every
core goes back to its HFPLL and no switch is made until the next boot. Before every switch, read only: AUX_CLK_SEL 3,
HFPLL MODE 7, L and SAW2 VCTL of both cores as they were at boot, the voltage 950 mV (`0x94`) or more, and PLL8 running
before a move onto it. These switches write no voltage, HFPLL, L2, RPM, SPM or PLL vote: 384 MHz needs 950 mV in the slowest PVS
column of `acpuclock-8960.c` (850 mV in this phone's), and the way back leads to the clock and the voltage the core had
together. BB10 itself parks a core on PLL8 at its present voltage on every clock change. `udelay`, `sched_clock` and the
clock events run from the TMR block (DGT, GPT), not from the CPU clock, so the watchdog pets and the
idle loop keep their times. `cat` shows each core's mux state and clock, the checks, the switch
counts, the time at each clock and the last switches; a reboot puts the cores back on their HFPLLs.
`echo cpu > /proc/q20_clk` measures the real core clocks independently.

`idle` on this fork's phone, 2026-12-24: 26 blanks of 1 to 150 s in 17 minutes, 144 switches, none refused or failed, the
cores 85 % of that time at 384 MHz. From the power key to the backlight it takes 490 to 580 ms (5 tries), against 230 to
270 ms when the cores are put back on their HFPLLs before the key: Android gets the screen ready at 384 MHz, because the
clock comes back only with the backlight. What it saves was not measured.

**Full speed from the key (patch 0225; on this fork's phone since 2026-12-29).** The keypad's poll sees the power key, and every other key,
up to 40 ms after it is pressed. It now asks for the voltage and the clocks at once and tells the GPU, so Android gets the screen ready at full
speed. From the key to the backlight: 210, 240, 350, 330 and 290 ms with it and 610, 710, 830, 720 and 570 ms without, taken in turns in one
start. When no screen follows within 2.5 s the cores go back to 384 MHz and 950 mV. `/proc/q20_cpufreq` counts both (`keys while off:`), and
`echo key > /proc/q20_screenoff` does the same as a key.

**Full speed at boot (patch 0223; on 2026-12-29 it took both cores from 1242 to 1512 MHz in 2 ms, at 0.76 s after the kernel's start).** A core that BB10 left slower than 1512 MHz is brought there once, in the
order of `acpuclock-krait.c`: the voltage up and settled (SAW2, through `board-q20-cpurest.c`), the core on PLL8, its HFPLL off, the new
L, the HFPLL on again (10 and 60 us apart), the core back on it. The voltage is that of `acpuclock-8960.c` for the phone's PVS column, and the
column is the one that has the clock and the voltage BB10 left together: 594 MHz at 900 mV, 1026 at 1025, 1242 at 1100 and 1512 at 1150 mV,
all seen on this fork's phone, are four rows of the fast one. Nothing is written when a pair is in no column, when the cores are in different
ones, when a core is not on its HFPLL, or when the L2's HFPLL is not above L 42: an HFPLL that fast needs the digital rail at its highest level,
which this code cannot ask the RPM for, and an L2 at 1350 MHz has asked for it already. `q20_fast=off` leaves the cores alone,
`echo fast > /proc/q20_cpufreq` does the same by hand, and the line `full speed at boot:` of that file says what was done, or why not.

### Three speeds for the cores (both Android configurations; run on this fork's phone since 2026-12-29)

`CONFIG_Q20_CPUGOV` (`arch/arm/mach-msm/board-q20-cpugov.c`, patches 0228 and 0229). Until 0.3.12 both cores ran at 1512 MHz and 1150 mV for
as long as the screen was on. Now:

| Speed | Clock and voltage | When |
|---|---|---|
| burst | 1620 MHz, 1250 mV | from a touch, a key or the trackpad until 1 s after the last one, and up to 5 s while the cores stay busy, as when an app starts. Not on a warm SoC (75 C) |
| base | 1512 MHz, 1150 mV | otherwise |
| ease | 1026 MHz, 1025 mV | nobody touches the phone and the busier core has been below 35 % for half a second. Back to base at 60 % |

Work costs energy with the square of the voltage: about a fifth less at ease, 18 % more in a burst. **What it does to the battery has not been
measured.** `q20_cpugov=off` leaves the cores at 1512 MHz, `q20_cpugov=<MHz>` sets the burst; `/proc/q20_cpugov` (root) shows the time at each
speed and takes `auto`, `off`, `fixed <MHz>`, `burst <MHz>`, `ease <MHz>` and `burst_ms <ms>`.

Up to 1512 MHz every voltage is the one of `acpuclock-8960.c` for the phone's PVS column. That table ends there. 1566 MHz at 1225 mV and 1620 MHz
at 1250 mV are rows of kernels that people have used on phones with this chip for years: showp1984's
[bricked](https://github.com/showp1984/bricked-ville-3.4) has both, faux123's [SGH-Krait](https://github.com/faux123/SGH-Krait) and imoseyon's
[leanKernel](https://github.com/imoseyon/leanKernel-d2vzw) the same 1620 MHz at 1250 mV. 1250 mV is also the highest voltage of the stock table, for
the slowest chips, and nothing goes above it here. So only a phone of the fast column gets a burst; the two others keep 1512 MHz and the ease. The
first Classic (fast column) computed right on both cores for 18 s each at 1620 MHz with 1200 mV, 1674 with 1225 and 1728 with 1250, at 49 C at most.

The L2 can run faster too: `q20_l2=1458` or `1512`, or `echo l2 1512 > /proc/q20_cpufreq` (1350 is stock), the way of flar2's
[ElementalX](https://github.com/flar2/evita-ElementalX) kernels, at the voltage it has. It is not on: there is no margin to give it, and the
start of six apps got 3 % shorter at 1512 MHz and no shorter at 1458.

**On a charger with the screen off.** The cores rest at 384 MHz then, and Android's daily job that compiles installed apps from what it has seen of
their use seldom got through. A core that has been busy for 5 s brings 1512 MHz back, the way a key does, for as long as the work, the charger and a
cool SoC last. On battery nothing changes.

### Cheaper page faults (both Android configurations, patches 0231 to 0233; run on this fork's phone since 2026-12-29)

Starting an app takes some 36,000 page faults, and the kernel had a third of the cores' work in it. Three changes in the memory management, with
the cost of one page on the phone at 1512 MHz (`pf`, a test program that maps and touches pages one after the other):

| | until 0.3.12 | 0231 and 0233 | and 0232 |
|---|---|---|---|
| a page of a program (`libart.so`) | 4.93 us | 3.05 us | 1.09 us |
| a page of a file, for reading | 2.85 to 3.07 us | 3.0 us | 1.05 us |
| a new page of memory | 5.0 to 7.3 us | 4.5 us | 4.5 us |
| a page copied after a `fork()` | 10.3 to 12.2 us | 9.6 us | 9.7 us |

- **0231**: the whole instruction cache of both cores was emptied each time a page of a program was mapped. On a Krait (PIPT) once after the page
  was written is enough, which is what arm64 does. The places that mark a page as clean without having emptied that cache (DMA,
  `flush_dcache_page()`) follow; without that the change would be wrong.
- **0232**: a read fault maps the pages around it that are in memory already, up to 64 KiB. This is Kirill A. Shutemov's `->map_pages()` and
  `do_fault_around()` of Linux 3.15 ([8c6e50b0290c](https://github.com/torvalds/linux/commit/8c6e50b0290c4c708a3e6462729e1e9151a9a7df),
  [f1820361f83d](https://github.com/torvalds/linux/commit/f1820361f83d556a7f0a9f629100f3825e594328)) brought to 3.4, for ext4.
  `vm.fault_around_bytes` sets how much; 4096 turns it off.
- **0233**: copying a page takes 1.8 us instead of 3.0, with memory asked for eight lines ahead instead of two.

What it does to the start of an app: six apps started from cold, three rounds of each setting in turns, on 2026-12-30 (sum of the six, mean).

| | Time | Work of both cores | Page faults |
|---|---|---|---|
| 0231 and 0233; 0232 and the three speeds off | 6.10 s | 19.3 s | 221,000 |
| and 0232 | 6.01 s | 18.5 s | 134,000 |
| and the three speeds (as released) | 5.89 s | 18.0 s | 132,000 |

Against the kernel of before, measured the evening before with the same apps, all of it together was about 7 % less time. That is modest: an app that is compiled gains
far more ([docs/performance-research.md](../../docs/performance-research.md)).

### A task stuck in `kmalloc()` after a move to the other core (both Android configurations, patch 0234; run on this fork's phone since 2026-12-30)

On 2026-12-29 Android stood still in a trial until its watchdog restarted `system_server` two minutes later. The stacks of both cores in the log
showed the animation thread at 100 % in `kmem_cache_free()`, under `epoll_ctl()`, with three others waiting for it.

SLUB takes and frees small objects without a lock: it reads which slab this core works on, and starts again when the task was moved to the other
core in between. "This core" comes from the register TPIDRPRW, and gcc moved the read of it out of the loop. A task moved at the wrong moment then
compared the slab of its old core with that of its new one, for ever, or until it happened to be moved again. Linux 3.10 corrected
`__my_cpu_offset()` in 2013 (Will Deacon, [509eb76ebf97](https://github.com/torvalds/linux/commit/509eb76ebf9771abc9fe51859382df2571f11447), which
describes this very livelock). The base tree has the function from a newer Linux, but not the correction. The kernel of 0.3.12 has the same machine
code in `kmem_cache_free()`, so earlier releases could stop like this as well.

On the phone with 0234 a test that takes and frees 67 million small objects in two minutes, while other threads push it from core to core, never had a
thread without progress for more than 10 ms. The same test was not run on the old kernel: that this was the cause is read from the stacks and from the
machine code, not from a comparison.


### Charging after a start without a cable (both Android configurations, patch 0235; run on this fork's phone on 2026-12-30)

`q20_charge=on` starts a charge only from the state BB10 leaves with a cable in. Without one BB10 leaves the charger's limits at their
rest values and the USB input suspended (PMIC 0x216 bit 2), so the supervisor found the wrong state, stayed off until the reboot, and the
phone did not charge from any cable plugged in later.

With 0235 that state is a third answer beside "ready" and "wrong": waiting for a source. Two polls in a row with a source on the USB input
(0x004 bit 7) make it write what BB10 writes when a cable comes in, in this order: 0x221 VDD_SAFE 4360 mV, 0x213 VBATDET 4280 mV, 0x220
VDD_MAX 4350 mV, 0x005 the USB input at 500 mA, 0x216 bit 2 off. From there on everything is as after a start with a cable: the
temperature bands, the end of charge, the 480 minutes. Any register that does not read back as written puts the input to rest again and
ends charging until the reboot. The table and the decisions are in `mach/q20_charge_source.h` (`charge-source-test.py`).

The input stays at 500 mA until the next start, because Linux does not tell a wall charger from a computer: BB10 does that before it
raises the limit. A wall charger therefore charges slowly after such a start. `/proc/q20_charge` says "waiting for a source, started
without one".

On the phone the cable came in 362 s after the start. 10 s later the limits were written and read back (0x005 0x1e to 0x06, 0x216 0x1c to
0x18), and 20 s after that the charge began in the 18-42 °C row: 4329 mV, 287 mA, 27.2 °C at the end of the seven minutes it was watched,
no error, no failed write. A charge from a low battery, or to its end, has not been seen after such a start.

### USB after a start without a cable (both Android configurations, patch 0237; run on this fork's phone on 2026-12-30)

BB10 puts the USB PHY to sleep when the cable goes out. Since the boot chooser asks BB10 to switch the port on again before the hand-over,
the kernel finds its clocks running and the controller stopped, and takes that as a start without a cable. Two things are then different:

- the resets `msm_otg` makes of the controller and of the PHY are real (`0x00902910` and `0x00902E20`, bit 0, as in `clock-8960.c`). On this
  board they were dummies, and after such a start the PHY, which answers at the hand-over, answered none of the driver's ULPI accesses;
- VBUS is what the charger's USB input says, at each poll of `q20_batt=on` (10 s, 60 s with the screen off), and not a constant "there".
  The port sleeps until the first cable, and looks at every cable anew.

The kernel log has one line with what it found: `q20: usb: started without a cable: …`. A start with a cable is as before, down to the
register writes.

On the phone a computer that was plugged in 11 minutes after such a start had it as a high-speed device, with adb
([docs/hardware/usb.md](../../docs/hardware/usb.md)).

### The vibrator below 2.5 V (both Android configurations, patch 0236; run on this fork's phone on 2026-12-30)

BB10 drives the motor with 2.5 to 3.0 V. `vtg_level` now goes from 12 to 30 (1.2 to 3.0 V) instead of from 25: the lowest voltage the
PM8922's output has, and BB10's highest. Without a write to `vtg_level` the motor still gets 3.0 V.

### Slower polls while the screen is blanked (both Android configurations; run on this fork's phone on 2026-12-24)

`CONFIG_Q20_SCREENOFF` (`arch/arm/mach-msm/board-q20-screenoff.c`, patch 0124) lengthens the
board drivers' polls while the panel backlight is at 0, the screen-off signal the kernel already
gets (Android's lights HAL writes `lcd-backlight`; q20fb has no `fb_blank`, and none is added: no
panel command, no rail).

| `q20_screenoff=` | What happens |
|---|---|
| `off` (default) | every poll as before |
| `on` | while blanked: keypad work every 40 ms (20 ms) with the key matrix every 200 ms and the power, volume and mute keys every 40 ms (as before; the power key reaches Linux only through this poll), no PMIC block rotation; no display refresh frame, the timer looking every 2 s (1 s); holster switch 500 ms (200 ms); USB watch and TSENS 10 s (2 s); fuel gauge 60 s (10 s). Normal again when the backlight leaves 0, and for 5 s after a key or side key event. `/proc/q20_screenoff` (root only) |

The AP, PMIC and TrustZone watchdog pets are not changed, and nothing in the file touches hardware.
The drivers call the hooks of `mach/q20_screenoff.h` on the lines that held the intervals; without
the option the hooks are macros that give back the old expressions and the header declares
nothing, so those drivers compile to the same code. `cat /proc/q20_screenoff` shows the state, the intervals, the blank/unblank cycles and the
polls counted per hook with the screen on and blanked; `echo blank` and `echo unblank` test it
without Android.

### Standby while blanked (both Android configurations; run on this fork's phone on 2026-12-29)

`CONFIG_Q20_STANDBY` (from upstream, patch 0154: `board-q20-standby.c`, and parts at the ends of
`board-q20-display.c` and `board-q20-clkmeas.c`; patch 0159: the camera; the fork's patch 0220: `touch`, `l2` and
`volt`, in `board-q20-input.c` and `board-q20-cpurest.c`) acts on the blank signal of `q20_screenoff=on`, one switch per part:

| `q20_standby=` | What happens while the backlight is at 0 |
|---|---|
| `off` | nothing |
| `panel` | Display Off (28h); back with one frame and Display On (29h), the reinit chain's order, through the display's DSI command path under its lock. No Sleep In or Out, no LM3585, rail, DSI PLL or lane change |
| `mmfab` | the multimedia fabric request of `q20_mmfab=` (patch 0041) to 0 kHz while the GPU sleeps and no camera is held; back to the last value before the GPU wakes, before a camera powers up, and on the unblank |
| `touch` | the touch controller in its own sensor sleep (RMI4 F01 control, sleep mode 1, and NoSleep off: BB10 leaves it on, and it overrides the sleep mode; patch 0221); the byte it had before anything else on the unblank |
| `l2` | with the cores at 384 MHz (`q20_cpufreq=idle`): the L2's clock multiplexer from its HFPLL (up to 1350 MHz, as BB10 left it) to PLL8, 384 MHz |
| `volt` | the same moment: both cores from the voltage BB10 left (1100 or 1150 mV on our phone) to 950 mV, through each core's SAW2 |
| `on` | all five; any of them comma-separated, `panel,mmfab` |
| no `q20_standby=` | what `CONFIG_Q20_STANDBY_DEFAULT` says (patch 0222): `panel,touch,l2,volt` in the release configuration, `off` in the test configuration, where each part is switched on by hand to be measured. The command line of the internal storage has no room for another word |

The first phone test of upstream's patch 0108 had Sleep In/Out in the panel part, a third part `gpu` (the
GFX3D core clock branch off while kgsl had the clock disabled) and a fabric that rested whatever the
GPU was doing. The panel showed full-screen noise at every wake, and after about eight quick
blank/unblank cycles the GPU hung (kgsl fault tolerance, "Device start failed", a BUG). Sleep In/Out
and the `gpu` part are gone; `make-atags.py` refuses `q20_standby=` with `gpu`, which the kernel
would ignore whole. kgsl has no msm_bus table on this board, so `q20_mmfab=` is the GPU's only vote
for the fabric, and Android draws before the backlight comes back: the GPU core clock's prepare and
unprepare ops (`Q20_SB_GPU_CORE_OPS` on the `.get_rate` line of `board-q20-gpu.c`) tell standby
when kgsl wakes the GPU from sleep or slumber and when it goes there. A GPU wake while the fabric
rests brings it back before `clk_prepare()` returns; the fabric rests a second after the GPU sleeps
(or a held camera is released) if still blanked.

The work runs on its own high-priority workqueue, the last request wins, and every part is timed;
`q20: standby: awake in N us` gives the unblank's cost before the first picture. A part that fails
is undone where it can be and switched off until reboot. `/proc/q20_standby` (root only): state,
times, counters, the GPU and camera state; `echo blank|unblank` acts like the screen-off signal,
`echo panel=off` (the same for the other four) wakes that part and switches it off, `echo panel=on`
switches it on without another boot. In the files the release builds, the parts sit
inside `#ifdef CONFIG_Q20_STANDBY`; `board-q20-gpu.c` has an include in place of a blank
line and an empty macro on its `.get_rate` line, and what `board-q20-cpufreq.c` calls is empty there, so a kernel
without the option does the same as before.

`l2` and `volt` belong to the clock switch and run under its lock. They go down only after every online core has been read back
on PLL8 at 384 MHz, and come back before a core leaves it: first the voltage, read back from the SAW2 and given
300 us to settle, then the clocks. If a voltage does not come back, the cores stay at 384 MHz and the next unblank tries again.
950 mV is what the stock table (`acpuclock-8960.c`) asks for at 384 MHz in the slowest of the three speed bins,
so the bin of the phone does not matter; no other level but the one found at boot is ever written. `volt` refuses to start
when the SAW2's own voltage control (AVS) or its sleep program (SPM) is on.

`mmfab` looks at what the RPM did: it acknowledges 0 kHz and may leave the fabric where it is. The part then says so in the log
and in `/proc/q20_standby`, and does not ask again before the screen has been on. So it was on this fork's phone: the
fabric stayed at 222 MHz, and asking for it again took 88 ms at a wake of the GPU. The release leaves this part out.

[docs/hardware/suspend.md](../../docs/hardware/suspend.md#screen-off-on-battery) says why these parts were chosen and how to measure them.

### Modem control channels and packet data (from upstream)

BB10 leaves the modem running with its QMUX control channels and its A2 BAM-DMUX open; the modem
keeps BB10's packet data call on DMUX channel 0 (`DATA5_CNTL`). `CONFIG_Q20_MODEM` (patches
0160-0162) adopts both the way BB10 runs them, without `smd.c`, `smd_pkt.c`, `bam_dmux.c`, SMSM
writes or PIL:

| `q20_modem=` | What happens |
|---|---|
| `off` (default) | nothing |
| `cntl` | `board-q20-modem.c`: `/dev/smdcntl0-9` = `DATA5_CNTL`-`DATA9_CNTL`, `DATA12_CNTL`-`DATA16_CNTL` and `/proc/q20_modem` (root, read only). The first open of a device adopts its channel as 0074 adopts the DSP's: the fields `smd.c` writes for an open channel, our FIFO half, APCS IPC bit 3; `INT_A9_M2A_0`. Stale packets the modem queued for BB10 are dropped. Every write must be one QMUX message with a QMI request of the allow-list (CTL; WDS start/stop network and reads; WDA data format; DMS, NAS, UIM queries); voice, SMS, operating mode, SIM PIN and profile writes are refused, except what `q20_modem_allow=` adds (below) |
| `data` | `cntl`, and `board-q20-bamdmux.c`: `rmnet0` on DMUX channel 0 and `rmnet1` on DMUX channel 1 (patch 0175). At the first `up` of either, after read-only checks (modem SMSM `0x2` set and `0x40` clear, applications `0x2` set, the BAM revision and pipes 4/5 as BB10 sets them up), QNX's pipes 4 and 5 are switched off and set up again with Linux's own FIFOs and 32 receive buffers, and the BAM interrupt (SPI 209) is taken. No SMSM write, no global BAM reset, no other pipe; every BAM write goes through `q20_bd_w()` and its register list. `up` sends no OPEN (the modem holds channel 0 open from BB10); OPEN (command 4) goes only in reply to the modem's own OPEN, as BB10 does; `down` only stops the queue (BB10 never sends CLOSE). `rmnet0` starts in Ethernet mode; `RMNET_IOCTL_SET_LLP_IP` and `RMNET_IOCTL_SET_QOS_ENABLE` (msm_rmnet_bam.c semantics) give raw IP with the 6-byte QoS header on uplink; uplink frames are padded to a multiple of 4 bytes with `pad_len` set, as `msm_bam_dmux_write()` frames them |
| `dataearly` | `data`, with the BAM taken over at arch_initcall, so the A2 stops writing into the buffers QNX had posted (now Linux memory) a few seconds after the handoff instead of at the first `up`, and the takeover is minutes apart from the first uplink frame |

Patch 0163 reserves, at boot and read only, the downlink buffers QNX left posted on pipe 5 and its
descriptor FIFO (since patch 0216 `q20_a2_init_early()` in `q20_init_early()`, before the page
allocator runs); the takeover is refused unless that succeeded, and for the FIFO that the BAM names.
Since patch 0211 every kernel does that at every boot, see "What BB10 leaves running" below. Patch 0164 cuts the QMI allow-list to what qmi-query and the RIL
send, restricts the TLVs of the requests that change state, ties client IDs to the open file that
obtained them (the kernel releases leftovers at the last close), reads every ring index once, keeps
`/dev/mem` out of shared memory, the APCS IPC page and the A2 BAM while `q20_modem` is not `off`,
and makes the rmnet SET ioctls need CAP_NET_ADMIN. Patch 0165 reads a packet from the modem that is
longer than the FIFO half in pieces, as `smd.c` does (the modem answered the RIL with a 1030-byte
QMUX message on a channel with 1024-byte halves): the part in the FIFO is read, the tail moved and
the modem interrupted so that it writes the rest. A packet of up to 2048 bytes is queued for the
reader once complete; one of up to 65535 bytes is read and dropped (the `long` column of
`/proc/q20_modem`).

Patch 0167 follows the first data attempt on the phone: the modem went into reset
(its SMSM word gained `0x40`) within 181 ms of the first `up`, after the pipe set-up, an OPEN and
the first uplink frame had all gone out within about 1 ms. It stops sending OPEN on `up`, pads
uplink frames as `bam_dmux.c` does (they were not padded), and adds read-only diagnostics:

- the modem's own failure records in SMEM (item 421 SSR reason, 6 DIAG error message, 408 error
  crash log), read at boot as a baseline and 100 ms and 2 s after a stop. They are read by walking
  the SMEM table of contents, not through `smem_get_entry()`: once `msm_smd_init()` (a
  `module_init`) has run, that takes SFPB hardware mutex 3 and spins with interrupts off, and a
  stopped modem may hold it. Nothing in SMEM is written;
- an event ring of the last 128 events (takeover steps, `up`/`down`, OPEN, uplink frames with their
  length, IP version and protocol, interrupts, downlink frames, SMSM changes, the stop) with the
  printk clock, in `/proc/q20_modem` (`a2 ev` lines) and in the log 100 ms after a stop;
- a 1 ms sampler of the modem's SMSM word for 10 s after the takeover and after each `up`, which
  stops the data path at once when `0x2` drops or `0x40` comes;
- a stop message that says which of the two it was and gives both SMSM words.

Patch 0168 adds the RIL's SMS and call control messages to the allow-list, each with the TLVs it
may and must carry, behind the boot word `q20_modem_allow=` (`wms`, `voice`, comma-separated;
default `off`). Patch 0173 adds three NAS reads for qmi-query: get system selection preference
(0x0034), get system information (0x004D) and get signal information (0x004F); they change
nothing. Patch 0174 adds the word `mode`, for radio tests: NAS set system selection preference
with the mode preference (GSM, UMTS and LTE bits only) and the change duration 0x00 (until the
next power cycle) and nothing else, and DMS set operating mode to low power or online only. The
modem keeps neither after its next start and writes neither to its settings; a permanent
preference, band, roaming, network selection, offline, reset and shutdown stay refused.
`/proc/q20_modem` prints the words in effect. Patch 0218 adds the word `head`: message 0x0010 of
BlackBerry's service 0xE3 with the state 0 or 1, with which the RIL tells the modem that the phone
is held at the head ([docs/hardware/telephony.md](../../docs/hardware/telephony.md#the-phone-at-the-head)).
Patch 0219 adds the word `pin`: the four UIM messages of the SIM's PIN (0x0025 lock on or off, 0x0026
verify, 0x0027 unblock with the PUK, 0x0028 change), for the primary application only, with PINs of 4 to
8 digits and a PUK of 8; a code of another shape is refused before the card can count it, and no code is
logged ([docs/hardware/telephony.md](../../docs/hardware/telephony.md#the-sims-pin)).

**The clocks of the A2 (patch 0218).** The A2 BAM answers only while its clocks run, and a read of a
stopped block hangs the phone. BB10's driver asks the RPM for two of them before it opens the BAM and
after each idle time, waits for the answer, and gives them back 2 s after the last packet: CXO on, and
the daytona fabric (DFAB) at 64 MHz. `bam_dmux.c` votes for the same two. With a computer on the cable
BB10's USB driver keeps both on, which is why the takeover worked with a cable only.
`board-q20-a2-clocks.c` makes the same two requests at the first `up`, before the first read of the
block, and goes on only when the RPM acknowledged both and its status page shows both on; if not,
`rmnet0` stays down and the block is not touched. They are held for as long as the data path is in use
and put back to their old values when it has stopped. `/proc/q20_modem` has a line for them. The three
files that send requests to the RPM take turns with a mutex.

Patch 0175 adds `rmnet1` on DMUX channel 1, the data channel of `DATA6_CNTL` (`/dev/smdcntl1`):
`msm_rmnet_bam.c` gives `rmnetN` DMUX channel N, and `smd_pkt.c` and `msm_rmnet.c` pair it with
the control channel of the same index, so a packet data call a WDS client starts on
`DATA6_CNTL` (an IMS call, for example) is carried on channel 1. `rmnet1` works as `rmnet0` does,
with its own mode, QoS header, carrier, OPEN state and counters (a `dmux: rmnet1` line in
`/proc/q20_modem`): no OPEN on `up`, OPEN (command 4) only in reply to the modem's OPEN for
channel 1, never CLOSE; the channel counts as open until the modem closes it. Both interfaces
share pipes 4 and 5 and the uplink buffers; the BAM registers written stay the same. Channel 0
works as before. Patch 0176 adds the word `ims`: UIM authenticate (0x0034) with the SIM
application TLV (the USIM, or an application on slot 1 named by its AID such as the ISIM) and
the authentication data TLV only, the 3G security (USIM AKA) or IMS AKA context only, and the
RAND/AUTN challenge of TS 31.102. No PIN, no file write, no GBA, no GSM algorithm run. Patch 0177
refuses any request in which a TLV type comes twice, for every service and message (CTL too),
before the allow-lists are looked at: the value checks read the first copy, and a second copy
(a permanent change duration after an allowed one, say) could otherwise reach the modem.
qmi-query and the RIL never repeat a TLV. Patch 0178 adds to the word `ims` a non-persistent
IMS profile, made as stock BB10 makes the profile of its IMS PDN so that the network gives the
P-CSCF by PCO: WDS create profile (0x0027) with exactly the profile type 3GPP (TLV 0x01 = 0) and
persistent = 0 (TLV 0x8F), both required; the index of a successful answer then belongs to the
open file that sent the request (read from the answers, as client IDs are). WDS modify profile
(0x0028) and delete profile (0x0029) pass only for an index the file owns: modify with the PDP
type (0x11), the APN name (0x14), the P-CSCF address request via PCO (0x1F) and the IM CN flag
(0x22) only, no authentication, user name, password, QoS or TFT; delete with TLV 0x01 only. A
file owns at most four. At the close the indexes are forgotten and nothing is sent (the modem
drops non-persistent profiles at its next start). The modem's persistent profiles, the internet
APN's among them, can never be named. `/proc/q20_modem` counts the profiles owned, made and
deleted per channel.

Fail-safe: a channel that leaves the OPENED state or loses its framing (a packet header with a
length of 0 or above 65535) is stopped until the next boot; the BAM is never touched once the
modem's SMSM word loses `0x2` or gains `0x40`; a BAM or pipe error switches pipes 4 and 5 off
and stops the data path. At a panic only the interrupts are disabled; at a restart pipes 4 and 5
are switched off. The file headers of `board-q20-modem.c` and `board-q20-bamdmux.c` give the
device semantics, the QMI allow-list and every register written.


### CPU clock survey (`/proc/q20_clk`, read only)

No CPU frequency driver runs: both Kraits and the L2 stay at the clock BB10 left. The file of
`board-q20-clkmeas.c` (`CONFIG_Q20_CLK_MEASURE`, both Android configurations; present with
`q20_clkmeas=on` or `q20_mmfab=`) has a read-only survey of it: `echo cpu > /proc/q20_clk` reads the
HFPLL mode, L, M, N and status of both cores and the L2, the L2CPMR multiplexer words (primary and
secondary source), the AUX source selects, SAW2 ID, status and VCTL of both cores (the core
voltages), the PTE fuse word (speed bin and PVS) and `loops_per_jiffy`, and measures krait0,
krait1 and l2 with the clock counter; with `q20_rail_pmic=on` it also reads the PM8922 S3, S5, S6,
S8, L23 and L24 registers over SSBI. `cat /proc/q20_clk` shows the results after the clock table.
The measurement writes only the debug multiplexer and counter registers (CLK_TEST, PDM_CLK_NS,
RINGOSC_NS, RINGOSC_TCXO_CTL, GCC_APCS_CLK_DIAG), each saved first and put back; no PLL, mux,
SAW2, PMIC or RPM write.

### GPU core clock (`q20_gpu_mhz=`; every rate run on this fork's phone on 2026-12-29)

The GPU's core clock has one fixed rate while the phone is on; kgsl has no power levels to move
between. `board-q20-gpu.c` (both Android configurations) takes it from the command line:

| `q20_gpu_mhz=` | Source | VDD_DIG the kernel wants to see | State |
|---|---|---|---|
| none or `128` | PLL8 x 1/3 | any | ran on a phone |
| `192` | PLL8 x 1/2 | 1.05 V | ran on a phone; the boot configurations' value |
| `200` | PLL2 x 1/4 | 1.05 V | compiled only. The rate BB10 left in the clock's registers |
| `228` | PLL2 x 2/7 (228.571 MHz) | 1.05 V | compiled only |
| `266` | PLL2 x 1/3 (266.667 MHz) | 1.05 V | compiled only. BB10's other rate |
| `320` | PLL2 x 2/5 | 1.15 V | compiled only |
| `400` | PLL2 x 1/2 | 1.15 V | compiled only. The top rate of the vendor kernel for this SoC |

The PLL2 rows and their M/N values are those of `clk_tbl_gfx3d_8960` in `clock-8960.c`, and the
voltages are that file's limits for the clock (128 MHz at the low corner of VDD_DIG, 300 MHz at
1.05 V, 400 MHz at 1.15 V). `make-atags.py` refuses any other value; the kernel would ignore it
and run 128 MHz.

**Voltage.** The kernel asks nobody for the rail. It reads what BB10 left: the applications
processor's last request for PM8921 S3 in the RPM's message RAM and its acknowledgement, and with
`q20_rail_pmic=on` the regulator's register in the PMIC. On the phone these say 1.15 V. A rate is
taken only when a reading shows the voltage of its row and none contradicts it; otherwise the
highest lower row whose voltage is shown runs, and the log and `/proc/q20_gpu` say why. No RPM
request is sent and no regulator is written, so a phone whose rail reads lower cannot have the
higher rates; that would take a request to the RPM for S3, which this series does not make.

**PLL2.** It is off after the handoff and keeps BB10's settings (L 29, M 17, N 27: 800 MHz). For
a PLL2 rate the core step of the bring-up starts it once, writing its MODE register alone in the
order the vendor code uses (out of reset, bypass off, wait for the lock, output on), and only
when it is found off with those settings. This is the start the camera code has used on a phone.
It then stays on while the screen is: the GPU's clock is never gated. BB10 leaves it running when
its own GPU was at work at the handoff (once in two starts on 2026-12-29). Locked and with those
settings it is then used as it is and never stopped (patch 0227); before, every PLL2 rate was
refused in such a start. If it has other settings or does not lock, its MODE goes back as found
and the GPU runs at 192 MHz from PLL8. The camera's `pll2`
clock plan (test configuration) is the other user of PLL2: it uses a PLL2 the GPU code keeps
running as it is, and neither starts nor stops it.

**Power and heat.** The clock runs at the chosen rate also while the GPU has nothing to draw, so a
higher rate costs power as long as the screen is on; how much was not measured. Nothing gates the
clock: an earlier attempt to stop it while blanked hung the GPU (see "Standby while blanked").
Since patch 0227 it goes down to 128 MHz from PLL8 when the screen goes off (`board_q20_gpu.blank_mhz`,
0 leaves it alone), PLL2 stops if this kernel started it and no camera uses it, and the boot's rate
comes back with the screen or with a key.

**What it brings, on this fork's phone on 2026-12-29.** One textured 720x720 quad and a clear, thousands of
times (`q20-gltest -b`), the SoC's hottest sensor before and after 17 to 19 s of it:

| MHz | ms a frame | °C |
|---|---|---|
| 192 | 2.88 | 40 to 42, 41 to 43 |
| 266 | 2.29 | 40 to 43 |
| 320 | 2.00 | 40 to 44 |
| 400 | 1.72 | 41 to 45 |

In the launcher the GPU's time for a frame went from 8 to 5 ms (median, 192 and 320 MHz), and the late frames
from 6 to 4 %; the notification shade was as late as before at every rate, because there the CPU is what is
slow. The order of the runs changes the launcher's figures more than the rate does: the first run after a start was
three quarters late at 192 MHz. No rate was refused and no GPU fault was logged. 320 is the default because 400 adds
little to it in Android's own screens and runs all the time the screen is on. `q20_thermal=on` restarts the phone on over-temperature as before.

`/proc/q20_gpu` (root) shows the outcome, and the `gfx3d` line of `/proc/q20_clk` measures the
clock:

    rate: q20_gpu_mhz=400, gfx3d_clk is programmed for 400000000 Hz (PLL2 x 1/2 = 400 MHz; as asked); PLL2 started here and kept running; needs VDD_DIG 1150000 uV; VDD_DIG <the readings>; refused: nothing
    pll2: started here (...): locked and held 50 us after <n> us; kept running; MODE 0x7 L 29 M 17 N 27 CONFIG <value> STATUS <value> (running, locked); camera streams on it: 0

A refused rate reads `(<the row that runs>; the rate asked for REFUSED)` with the reason after
`refused:`. A first try on a phone goes up one row at a time (200, 266, 320, 400) and looks for
drawing errors, a GPU that stops (`kgsl` lines in the log) and the temperature; a phone that
hangs restarts into BB10 through its watchdogs, and the boot bundle with the earlier value starts
Android again.

### GPU clock rate without a boot (both Android configurations; run on this fork's phone on 2026-12-29)

`CONFIG_Q20_GPU_RATE` (patches 0190-0191; in the release configuration since 0227, which uses it
when the screen goes off) lets root try the rows of the table above in one boot:

    echo rate 266 > /proc/q20_gpu

The same rows and the same two gates as at boot apply: the voltage readings are taken again and
must show the row's voltage, and PLL2 is started at the first PLL2 rate, as described above, and
never stopped. A refused write returns an error and changes nothing; `/proc/q20_gpu` says why.

**The sequence** is the vendor kernel's for this clock (`set_rate_mnd_banked()`,
`arch/arm/mach-msm/clock-local.c` lines 113-188; gfx3d is a banked clock, `bmnd_info_gfx3d` in
`clock-8960.c`). The clock has two sets of divider fields and a glitch-free multiplexer between
them. Only the set that is not in use is written: its counter is held in reset, its source, N and
M/D fields and mode are written, the counter is enabled and released, the three registers are
read back, and then the one bank-select bit of `GFX3D_CC` is flipped. The vendor code's comment
at lines 179-183 says the multiplexer needs six cycles of the slower bank's clock to change over
without a glitch (it waits 1 us; this code 10 us). The running bank is never written. Afterwards
the clock's halt bit is read: if the clock stopped, or the select bit did not take, the select is
flipped back to the bank that ran before and the write fails with `-EIO`. Then the old bank's
counter is switched off, as the vendor code does.

**Locking.** A second write while one is in flight is refused (`-EBUSY`), as is a write while
the bring-up runs. The change itself runs inside kgsl (`kgsl_q20_core_rate()` in
`kgsl_pwrctrl.c`) under the GPU device's mutex, which every kgsl power transition holds, and
under a spinlock shared with the clock's enable callback, the only other writer of `GFX3D_CC`.
Under the same mutex kgsl's record of the rate (`pwrlevels[0].gpu_freq`, what `gpuclk` and
`max_gpuclk` in sysfs print) is set to the new rate. kgsl's time-outs are wall-clock constants
and do not depend on the rate. The GPU is not idled first: the vendor's 8960 board data does not
ask for that (`idle_needed` is not set), which is what the glitch-free multiplexer is for. kgsl
never gates this clock on this board: the clock's operations have no `disable`.

**What can go wrong.** The multiplexer waits for an edge of both clocks, so a bank whose source
is not running would hang it: both sources are checked before and the halt bit after. A rate
above what the core voltage carries gives drawing errors or a GPU that stops; the gate reads the
rail again but nothing raises it. A PLL2 that does not lock at its first start leaves the rate as
it was. Heat rises with the rate. None of this was seen in the 40 or so changes on 2026-12-29.

`/proc/q20_gpu` gains:

    switch: bank=1 hz=266666666 done=1 same=0 refused=0 failed=0 busy=0 last_mhz=266 last_rc=0 last: <what the last write did>
    bank0: idle, source PLL8, ...
    bank1: in use, source PLL2, ...
    bus: stock_khz=166000 fabric_khz=222000 (enough): ...

**The GPU's memory bus.** The vendor board data votes for the multimedia fabric with each GPU
rate (`grp3d_*_vectors` in `devices-8960.c`: 1000, 2048, 2656 and 3968 MB/s for 128, 200, 300
and 400 MHz); over the fabric's 16-byte gateway that is a fabric clock request of 62.5, 128, 166
and 248 MHz. This kernel has no bus driver; every request for the fabric's clock goes through
`board-q20-clkmeas.c` (the boot's `q20_mmfab=76800`, the standby's rest and wake, the camera). On
the phone the RPM answers the 76.8 MHz request with 222 MHz, measured and in its status word. So
the fabric already runs above the stock request of every rate up to 266 MHz, and below it only
for 320 and 400 MHz, which fall under the stock 400 MHz level (248 MHz). The standby lowers the fabric only while the screen is blanked and the GPU
sleeps, and restores it before the GPU's clock is prepared again, so it does not drop while the
GPU draws. The rate switch therefore sends no request: one above 177.78 MHz is refused by that
file's limit, and which steps the RPM has above 222 MHz is not known. The `bus:` line shows the
stock request for the running rate next to the RPM's status word, so that a sweep shows whether
the two top rates are short of bus. `tools/perf`'s `gpu-rates` measurement runs the sweep.

**GPU clock rate kept across boots** (`dev` flavour of the Android image, not run on a phone
yet). The boot bundle fixes the rate of the boot (`q20_gpu_mhz=`), and one bundle is on the phone
at a time. To try a higher rate over several boots without another bundle, the `dev` image has a
property:

    setprop persist.vendor.q20.gpu_mhz 266      # root; "" takes the request back

`q20-boot.sh gpu-rate` (service `q20-gpu-rate` of `init.classic.rc`) runs once
`sys.boot_completed` is 1 and when the property changes after that, and writes `rate <MHz>` to
`/proc/q20_gpu`. A rate that hangs the phone would otherwise be written again at every boot, so:

1. Before the write the helper sets `persist.vendor.q20.gpu_mhz_trying` to the rate and reads it
   back. init keeps both properties in `/data/property`.
2. It writes the rate; the `switch:` line must then show the clock at that rate. If not, the
   request and the mark are cleared.
3. For 120 seconds it looks every ten seconds. At the end the clock must still run at the rate,
   and kgsl must have taken no snapshot of a hung GPU (`snapshot/timestamp` of the kgsl device
   unchanged). A snapshot ends the try at once: the rate from before is written back and the
   request cleared.
4. Only then the mark is cleared. The request stays, and the next boot goes through the same
   steps.

A helper that finds the mark when it starts concludes that the try before did not reach step 4:
it clears the request and the mark, writes nothing and logs one line. The phone then stays at the
boot's rate until the property is set again. A restart or power-off on purpose within the 120
seconds has the same effect. Every outcome is one `q20-gpu-rate:` line in the kernel log. With a
kernel that has no rate switch (the release configuration) the helper logs that and sets and
writes nothing; the `standard` image does not start it at all.

What the guard does not see: a rate that draws wrongly without a hang, and heat. Look at the
screen and at `/proc/q20_batt` before leaving a rate set; `tools/perf`'s `gpu-rates` measures
both and sets the property itself with `PERF_GPU_KEEP=<MHz>`. `/data` in RAM
(`androidboot.q20.data=ram`) keeps no property across a boot, so there the request lasts one
boot and the guard has nothing to protect.

**Looked at in kgsl and not changed** (candidates, each with the measurement that decides it):
the idle timer of 80 ms after which kgsl puts the GPU to sleep (first-frame latency against idle
current); the empty page-table command kgsl sends before every submission on this GPU
(`kgsl_setstate` with no flags: frame time and `gpubusy` with and without, then a soak); memory
pages allocated, zeroed and flushed per allocation without a pool (an allocation trace during
app start); the bus fraction `io_fraction` (unused without a bus driver).

### GPU busy at the handoff (both Android configurations; the smmu step ran on this fork's phone on 2026-12-24)

BB10 stops the GPU's clock when it has nothing to draw, but the handoff can come in the middle of a
frame (3 of 7 recorded starts of this fork's phone). Once a phone was handed over with the
GPU drawing: `GFX3D_CC 0x80ff08a5` (branch on) in the `found:` line, `FSR 0x4000000a` in context
0 of the GPU's SMMU (a fault with the access stalled: QNX's driver, like `msm_iommu.c`, makes a
faulting access wait until `RESUME` is written) and `RBBM_STATUS 0x80050110` instead of the idle
`0x110`, through the core reset. kgsl waited 20 s for an idle GPU at the first open of
`/dev/kgsl-3d0`, went into its hang handling and locked up in the snapshot; the panic took the
phone back to BB10. Patches 0192, 0193 and 0188 (upstream's 0148 to 0150):

- **The smmu step** (0192) ends what BB10 left. For a context whose `FSR` is not 0 it writes
  `FSR` back to itself and 1 to `RESUME` (terminate, no retry; the two writes of
  `msm_iommu_fault_handler()`), before it switches translation off. After such a fault, or when
  `RBBM_STATUS` is not `0x110`, it pulses the core reset once more and reads `RBBM_STATUS` for up
  to 50 ms. A GPU that is still busy fails the step: the chain stops, `kgsl-3d0` is not
  registered, and the boot goes on without a GPU (Android then gets no picture, since
  surfaceflinger cannot start; the serial console and `/proc/q20_gpu` work). A handoff with an idle GPU and no fault gets one more read.
- **kgsl's first start** (0193) reads `RBBM_STATUS` for up to 200 ms and fails the open with
  `-EBUSY` when the GPU is not idle, instead of the 20 s wait and the hang handling. Later starts
  are unchanged.
- **The snapshot** (0188) took the process list's head for a process when no process matched,
  and its memory for a lock: the lock-up. It now writes an empty section.

Lines to look for (`q20: gpu:` in the kernel log):

| Line | Meaning |
|---|---|
| `smmu: the GPU is idle (RBBM_STATUS 0x00000110), no context had a fault` | the usual handoff; nothing new was written |
| `smmu: gfx3d ctx 0 has a fault BB10 left: FSR 0x… (an access is STALLED) FAR … FSYNR0 … FSYNR1 … ACTLR …: cleared and terminated 1 time(s), FSR now 0x00000000` | the fault was found and ended |
| `smmu: the GPU BB10 left busy is idle: RBBM_STATUS 0x… -> 0x00000110 … after a second core reset, …` | recovered; kgsl is registered |
| `smmu: the GPU BB10 left busy does not get idle: RBBM_STATUS … FSR found … now … SCTLR … GFX3D_CC …: kgsl-3d0 is not registered` | not recovered; the chain stops with `-EBUSY` |
| `kgsl kgsl-3d0: \|adreno_start\| q20: the GPU is busy before its first start (RBBM_STATUS 0x…, idle is 0x110): the open fails` | the second line (0193) |

`/proc/q20_gpu` has the same in its `smmu:` line (`fsr_found`, `fsr_now`, `faults_cleared`,
`rbbm_status`, `reset_again`) and the writes in its write list.

Seen at work on this fork's phone on 2026-12-24, in the first start of a candidate of 0.3.6: `FSR 0x4000000a`
in context 0, as in the two starts of 0.2.2 that had ended without a picture, `cleared and terminated 4 time(s)`,
`RBBM_STATUS 0x80010110 -> 0x00000110 0 ms after a second core reset`, and Android drew with the GPU.

**A GPU handed over at work** (patch 0212). Until it stalls, a GPU that BB10 left drawing follows commands and page
tables in memory Linux has already taken, and the chain above looks at it only after 8 s. `q20_gpu_quiet()` runs in
`q20_map_io()`, before any page has been given out, whatever `q20_gpu=` says. With the GPU's domain and core clock on it
reads `RBBM_STATUS` until the GPU is idle, at most 200,000 times. One that does not get there has the micro engine of its
command processor halted (`CP_ME_CNTL` b28) and is read as many times again, until the pipeline and the memory hub have
nothing left. A stopped GPU is left alone. Nothing is put into reset and no clock is touched: a master that is reset with
accesses on their way leaves them open in the fabric, and Qualcomm's `footswitch-8x60.c` halts the GPU's port there
first, which goes through the RPM. The line is `q20: gpu: at the handoff: ...`, and `handoff:` in `/proc/q20_gpu`.
`handoff-quiet-test.py` runs this function and the one of 0213 against a model of the registers, and the search of 0216
against made-up memory.

**No GPU at all**: when the chain ends with an error, `/dev/kgsl-3d0` does not appear, and Android 11 draws in software
for that start (`q20-boot.sh firmware-import`, `vendor.q20.gfx.fallback=1`). `q20_gpu=probe` gives that state at will.

A defconfig of the base tree (for example `blue_mint_defconfig`) builds the
unpatched base commit, which is useful for checking the toolchain.

### What BB10 leaves running (both Android configurations, patches 0211-0213 and 0216)

The handoff stops BB10's processors, not the parts of the chip that work on their own. Three of them go on using memory
that BB10 had given them and that is Linux's from then on. The kernel deals with each before the page allocator gives the
first page out: with the GPU and the USB controller in `q20_map_io()`, with the modem in `q20_init_early()`.

| Part | What it would write | What the kernel does | Line in the log |
|---|---|---|---|
| Modem (A2 BAM) | with a SIM and a data connection, each packet from the network, into the next of 32 buffers of 2 KiB BB10 left posted, and its descriptor into QNX's queue | `q20_a2_init_early()` (`board-q20-a2-reserve.c`) looks for the queue in memory and reserves it and the buffers still posted in it, page by page. It only reads, and only memory. Pages in the area for contiguous buffers are taken out of that area for good once it is set up (`dma_contiguous_take_out()`) | `q20: a2: QNX's downlink queue at the handoff (pipe 5): ...` and, for the second part, `... taken out of the area for contiguous buffers ...` |
| GPU | what BB10 was drawing | `q20_gpu_quiet()` waits until it has finished, see above | `q20: gpu: at the handoff: ...` |
| USB controller | with a cable to a computer, what the computer goes on sending to BB10's USB network | `q20_usb_quiet()` clears the controller's run bit; `msm_otg` resets it 0.8 s later, as before. Without a cable BB10 has stopped the controller's core clock, and it is left alone | `q20: usb: at the handoff: ...` |

**A register of a block that is asleep never answers.** The processor that reads it stands still until the watchdog resets
the phone, a minute after the handoff, and BB10 starts again. Patch 0211 asked the A2 BAM where the queue is when the
modem's SMSM word showed the A2 powered, but that word shows it at all times. On 2026-12-25 the A2 answered with a computer
on the cable and never without one: five starts of 0.3.9 and of its last candidate ended there, and so did BB10 itself when
it read the same register, with the bus clock (DFAB) at 27 MHz and at 64 MHz. Every start tried before that release had the
cable. What was missing is a second clock, CXO (patch 0218, "Modem" above). Since 0216 the kernel knows the queue by its look: a page that begins with 128 descriptors, at least 32 of them used,
each with a buffer at a multiple of 2 KiB and either posted by QNX (2048 bytes, no flag) or written back by the BAM (a flag
and a length). In the breadcrumb page the stages 0x28, 0x29 and 0x30 are around the checks of `q20_map_io()`, and 0x32 comes
after the search, so a boot that ends in one of them says in which.

The first was in the test kernel alone, and only with `q20_modem=` other than `off` (patch 0163): with a SIM whose data
connection was up when Android started, every release up to 0.3.8 could have memory overwritten without a word. Nobody has
reported it; the phone of this fork had no SIM until 2026-12-28.

### From one process to the next (both Android configurations, patches 0214 and 0215)

Two mistakes in `arch/arm/mm/context.c` and `proc-v7-2level.S` that this source tree had before the project began. Every
process has a number of 8 bits, its ASID, and the TLB keeps translations by that number.

- **0214.** A switch set the number of the next process while `TTBR0` still had the tables of the last one. The processor
  looks up pages on its own account at any time, and what it read in that moment stayed as a page of the next process. The
  tree had one half of each of two methods. Now `TTBR0` goes to the tables of `TTBR1` first, which have no user pages.
- **0215.** After 255 processes the numbers are used again. A process that a core is still running keeps its number, but
  only once: at the second time it could get another one while a thread on the other core went on with the old number and no
  longer heard what its process unmapped. Now it keeps the number until that core has switched. Each core also empties its
  branch predictor when it empties its TLB.

The code follows Linux: "ARM: Use TTBR1 instead of reserved context ID" (`3c5f7e7b4a03`), "ARM: 7661/1: mm: perform explicit
branch predictor maintenance when required" (`89c7e4b8bbb3`) and "ARM: 8465/1: mm: keep reserved ASIDs in sync with mm after
multiple rollovers" (`40ee068ec09b`), all by Will Deacon, and "ARM: 7767/1: let the ASID allocator handle suspended
animation" (`ae120d9edfe9`) by Marc Zyngier.

`asid-switch-test.py` runs this code of a built kernel and finds both in a kernel of the series up to 0213. On the phone neither
could be made to happen (2026-12-25). With the old order, also with the moment between the two writes made longer, processes
with different pages at the same addresses gave each other the core 5.7 million times, and none found a page of another one.
And a thread saw all 456 changes that its process made to a page it was reading, with 50 to 600 new processes before each
change; in 164 of them it had its core to itself. They are corrected because they are wrong, not because a fault was traced
to them.

### Trackpad: arrow keys or a pointer (both Android configurations)

Patch 0196 (upstream 0151) gives the trackpad (`q20_tpad=on`, `arch/arm/mach-msm/board-q20-input.c`) two modes, after the
keyboard driver of the Zinwa Q25, which carries the same keyboard and trackpad part. No new command-line
switch and no new configuration option.

| Mode | What leaves the kernel |
|---|---|
| `keys` (default) | The motion is added up per axis. When the sum on one axis is more than the threshold (26 counts), one press and release of `KEY_UP`, `KEY_DOWN`, `KEY_LEFT` or `KEY_RIGHT` leaves on the input device `q20-trackpad-keys`, and both sums start again at 0 (also after 300 ms without motion). One key per report of the sensor at most. Nothing leaves on the pointer device |
| `mouse` | `REL_X` and `REL_Y` on `BlackBerry Classic Trackpad`, as before the patch. While the special key `click` has its default action, the click leaves as `BTN_LEFT` of that device, and as `BTN_RIGHT` with Alt held, instead of key 352 of the keypad |

26 is the Q25 driver's number. There a controller of the keyboard part sits between the sensor and the
driver; what it does to the counts is not known, and neither is the resolution BB10 leaves the Classic's
sensor at. So the threshold is a starting point, to be set on a phone.

Seen on a phone on 2026-12-18: the device `q20-trackpad-keys` registers, and `mode` and `threshold` take
the values written to them at boot and afterwards. How far a finger moves for one key has not been
measured; the keys were exercised by injecting key events. Mouse mode, `flick` and `guard_ms` have not
been tried with a finger.

Files of `/sys/devices/platform/q20-trackpad/` (root only to write):

| File | Values |
|---|---|
| `mode` | `keys` or `mouse`; takes effect with the next report. At boot: the word `keys` or `mouse` of `q20_tpad=` |
| `threshold` | 4 to 255, default 26. At boot: the word `thr<n>` of `q20_tpad=` (`q20_tpad=on,thr40`) |
| `flick` | `<n> [<ms>]`, default `0 70` (off). In keys mode, n (2 to 10) steps up or down, each at most ms (20 to 500) after the one before, send one `KEY_PAGEUP` or `KEY_PAGEDOWN` in place of the n-th step; the rest of that run is dropped and the next page key waits 350 ms. Steps to the side are never changed |
| `guard_ms` | 0 (off) to 1000, default 150. A contact that starts in the bottom 15 % of the touch screen at most that long after the trackpad sent a key or a motion report is not reported, to its end: a thumb on the trackpad brushes the lower edge of the screen |
| `info` | a third line with the mode, the threshold and the counters (steps, page keys, touches held back) |

On the Android side the device tree has a key layout and a device configuration for `q20-trackpad-keys`,
`cursor.mode = pointer` for the pointer device, and `/vendor/bin/q20-keys.sh trackpad`, which writes the four
files from the properties `persist.q20.trackpad.*`.

## Build

Linux 3.4 needs GCC 4.9, and a kernel tree needs a case-sensitive file
system. Docker provides both: the image `bb2droid-kernel-build` (Ubuntu 16.04
with `gcc-4.9-arm-linux-gnueabi`, from `Dockerfile`; `BB2DROID_KERNEL_IMAGE`
names another) and a named volume (`bb2droid-kernel-src` unless
`BB2DROID_KERNEL_VOLUME` says otherwise) that holds the source and the
build directories. `build.sh` creates either when missing. The first run
needs the network (the base commit, and the busybox package for the test
configuration).

    kernel/msm8960/build.sh q20_defconfig
    kernel/msm8960/build.sh q20_android_defconfig
    kernel/msm8960/build.sh q20_android_test_defconfig

`build.sh <defconfig> [make targets]`:

1. fetches the base commit into `/src/kernel` of the volume (shallow);
2. applies `patches/*.patch` when the defconfig name starts with `q20`
   (`PATCHES=0|1` forces it), and remembers the tree state so that an
   unchanged tree is not checked out again;
3. prepares what the configurations refer to by in-container path: the
   first-stage `/init` in `/src/q20-initramfs`, the test initramfs in
   `/src/q20-initramfs-test`, the GPU microcode in `/src/q20-gpu-fw`;
4. builds in `/src/build/<OUT_NAME>` and copies `zImage`, `Image`, `vmlinux`,
   `System.map`, `kernel.config`, `build-info.txt` and `build.log` to
   `out/<OUT_NAME>/` (not committed).

Environment: `JOBS`, `LOG`, `CLEAN=1`, `PATCHES`, `CONFIG_FRAGMENT`,
`OUT_NAME`, `KERNEL_REPO`, `KERNEL_COMMIT`, `BB2DROID_KERNEL_VOLUME`,
`BB2DROID_KERNEL_IMAGE`, `GPU_FW_DIR`; the head of `build.sh` explains each.

### Reproducible output

The same base commit, series, configuration and inputs give the same
`zImage`, byte for byte:

- the builder identity in the kernel banner is fixed by the build script
  (`KBUILD_BUILD_USER=bb2droid`, `KBUILD_BUILD_HOST=build`), and so is the
  build number (`KBUILD_BUILD_VERSION=1`);
- the build time (`KBUILD_BUILD_TIMESTAMP`) is the commit time of the base
  commit, not the time of the build or of `git am`;
- files that go into a built-in initramfs or are built in as firmware get
  that same time as their modification time;
- the compiler is the distribution's GCC 4.9.3 package, the busybox of the
  test initramfs is a distribution package pinned by sha256
  (`initramfs/test/busybox.source`), and the microcode is pinned by sha256
  (`gpu-fw.sha256`).

`build-info.txt` records the base commit, a hash of the applied series, the
sha256 of the `zImage`, and the symbol addresses the loader side uses.

## Inputs

| Input | Where it comes from |
|---|---|
| Base kernel | fetched by `build.sh` from `KERNEL_REPO` at `KERNEL_COMMIT` |
| Patch series | `patches/` |
| Toolchain | the Docker image built from `Dockerfile` |
| busybox (test configuration only) | downloaded by the build, checked against `initramfs/test/busybox.source` |
| Adreno 225 microcode (both Android configurations) | supplied by you in `local/gpu-firmware`, see below |

### GPU microcode

The GPU's driver (kgsl) loads two microcode files into the Adreno 225 at the
first open of `/dev/kgsl-3d0`, with `request_firmware()`, under the names the
chip id selects. The Classic is an MSM8960 v3: its GPU reads patch level 5,
and the board code gives kgsl chip id 2.2.0.6 instead
(`board_q20_gpu.chipid`), for which kgsl asks for `a225_pm4.fw` and
`a225_pfp.fw`.

Both Android configurations build these two files into the kernel
(`CONFIG_EXTRA_FIRMWARE`). They are not part of this repository. Put them in
`local/gpu-firmware` at the repository root (or point `GPU_FW_DIR` at another
folder) and check them:

    kernel/msm8960/check-gpu-fw.sh

The script only compares the files with `gpu-fw.sha256`; it copies and
downloads nothing. A build of that configuration stops with an error that
names the folder when the folder is missing, when a file is missing, or when
a hash differs. `q20_defconfig` does not use the folder.

| File | Where to get it |
|---|---|
| `a225_pm4.fw` | The linux-firmware repository, `qcom/a225_pm4.fw`. That file has the sha256 listed in `gpu-fw.sha256`. Redistributable under linux-firmware's Qualcomm licence; this repository carries the texts as `LICENSES/LICENSE.qcom` and `LICENSES/NOTICE.qcom`. |
| `a225_pfp.fw` | The linux-firmware repository, `qcom/a225_pfp.fw`. Same remarks. |

A third file, `a225p5_pm4.fw`, is the PM4 microcode for chips of patch level 5
(MSM8960 v2). No licence that allows passing it on is known, so no kernel of
this series builds it in, and `check-image.py` and `check-android-config.py`
fail a kernel that has it. Nothing distributes it: when the chip id says patch
level 5 (`board_q20_gpu.chipid=0x02020005` on the command line, a test aid;
`0` makes kgsl read the chip's own value, which is patch level 5 on the
Classic), kgsl asks the file system for it. Under Android, ueventd serves it
from `/mnt/vendor/q20-firmware` (`firmware_directories` in the device tree's
`ueventd.classic.rc`), where `q20-boot.sh firmware-import` puts the phone's own
BB10 copy (`/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw`, the same
bytes) after the installer has copied it into the card's firmware area and
Android has checked it against `/vendor/etc/q20-firmware.txt`.

A microcode file that cannot be had fails that open of `/dev/kgsl-3d0` with
the loader's error, not the kernel (patch 0070; upstream kgsl calls `BUG()`,
a panic under Android). The kernel log then shows
`Reading pm4 microcode failed <name>` and `no GPU microcode: the open fails`;
a successful read shows one `microcode: pm4 ... pfp ...` line with the names,
sizes and versions.

For a build check on a machine without the files, the configuration fragment
`no-gpu-firmware.config` empties `CONFIG_EXTRA_FIRMWARE`:

    CONFIG_FRAGMENT=no-gpu-firmware.config OUT_NAME=q20_android_defconfig-no-gpu-firmware \
        kernel/msm8960/build.sh q20_android_defconfig

The GPU code is compiled as usual, but such a kernel cannot start the GPU;
`check-image.py --android` reports that as a warning. It is not a kernel for a
phone.

A kernel image of either Android configuration has `a225_pm4.fw` and
`a225_pfp.fw` built in. The repository never contains the files or such an
image. Release kernels contain these two files, and any image with them inside
is accompanied by the texts of `LICENSES/LICENSE.qcom` and
`LICENSES/NOTICE.qcom` (`tools/release/assemble.py` puts both into the release
folder).

## Boot parameters

`make-atags.py` builds and checks the ATAG list (memory banks, command line,
ramdisk position) for a given kernel build:

    python3 kernel/msm8960/make-atags.py build -c <boot configuration.json> \
        --build-info out/<name>/build-info.txt --kernel-config out/<name>/kernel.config \
        --zimage-file out/<name>/zImage -o atags.bin --dump atags.txt
    python3 kernel/msm8960/make-atags.py parse atags.bin

It refuses lists the kernel or the handoff could not live with, such as
banks that overlap memory that must survive (preserved memory, the RAM
console, the park page of the parked core) or a ramdisk on top of the kernel.
With `--kernel-config` it also refuses a command-line switch whose code the
kernel does not have, and names the option: `q20_sd=rw` needs `CONFIG_Q20_SD`,
the `debug` word of `q20_touch=` needs `CONFIG_Q20_INPUT_LOG`. The table of
switches and options is `SWITCH_OPTIONS` in the script; a `q20_*` switch it
does not know gives a warning. A kernel without a built-in initramfs
(`q20_android_defconfig`, and the test configuration built with
`hardened.config`) is refused without a ramdisk, since it would find no
`/init`.
`patch-crumb-addr.py` moves the breadcrumb page address inside a built
`zImage` without a rebuild, for when the preserved-memory object is not at
its usual address. The bundle script in `bb10/loader` runs both.

### The hardened fragment

`hardened.config` is a configuration fragment for `q20_android_test_defconfig`, for a phone in
daily use that needs the hardware only the test configuration drives:

    CONFIG_FRAGMENT=hardened.config OUT_NAME=q20_android_test_defconfig-hardened \
        kernel/msm8960/build.sh q20_android_test_defconfig

| Option | Value | What it closes |
|---|---|---|
| `CONFIG_DEVMEM` | off | `/dev/mem`. The register reads of the diagnostic tools that use busybox `devmem` (`tools/modem-probe`, `tools/audio-probe`) no longer work with this kernel |
| `CONFIG_Q20_INPUT_LOG` | off | key, touch and trackpad events in the kernel log, the RAM console and `/proc/q20_input_trace` |
| `CONFIG_SECURITY_DMESG_RESTRICT` | on | the kernel log for readers without `CAP_SYSLOG` |
| `CONFIG_STRICT_MEMORY_RWX` | on | one writable and executable mapping of all low memory: kernel text becomes read-only, data not executable. The sections are padded to 1 MiB (`_stext` moves from `0xc0008200` to `0xc0100000`, the uncompressed image grows by about 3.3 MiB, the zImage by 5 kB) |
| `CONFIG_KALLSYMS_ALL` | off | data symbols in `/proc/kallsyms` |
| `CONFIG_MAGIC_SYSRQ` | off | the SysRq key and `/proc/sysrq-trigger` |
| `CONFIG_SYN_COOKIES` | on | (adds SYN cookies) |
| `CONFIG_DEFAULT_MMAP_MIN_ADDR`, `CONFIG_LSM_MMAP_MIN_ADDR` | 32768 | mappings below 32768 before init sets the sysctl |
| `CONFIG_INITRAMFS_SOURCE` | `""` | the test initramfs inside the kernel: busybox and an `/init` that opens a root shell on the USB serial port when no Android ramdisk comes with the kernel. The zImage shrinks by about 0.8 MiB |

Every `Q20_*` driver of the test configuration stays. Until patch 0198 (upstream 0153) the drivers depended on
`CONFIG_INITRAMFS_SOURCE` being the test list (`arch/arm/mach-msm/Kconfig` of the series), which
kept the initramfs in every kernel that has sound, camera, torch, modem and charging; they now
also accept an empty value. Such a kernel has no `/init` of its own: the boot bundle must carry
the Android ramdisk (`make-atags.py` refuses a bundle without one), and a ramdisk the kernel
cannot unpack ends in a kernel panic instead of a shell. `build-info.txt` of such a build names
no file of the test initramfs, and `check-image.py --hardened` fails when vmlinux holds more
than the kernel's own empty list. `devices/classic/boot/hardened.json` still carries
`q20init.usb=off`: this kernel ignores the word, and a test kernel built without the fragment
opens no shell with it. `CONFIG_SECURITY_SELINUX_DEVELOP` stays on (whether SELinux enforces is
the command line's choice, and `androidboot.selinux=permissive` of the other boot configurations
needs it), and so do `CONFIG_IKCONFIG_PROC` and `CONFIG_DIAG_CHAR` (its node is root 0600).
One phone has booted the fragment as it was before it emptied `CONFIG_INITRAMFS_SOURCE`
(2026-12-18), and a kernel without the built-in initramfs, to the Android launcher (2026-12-19).

One phone has booted a kernel built with this fragment to the Android launcher (2026-12-18),
with Wi-Fi, the mobile network and the camera working; `/proc/config.gz` showed the fragment's
options. The kernel built without `CONFIG_STRICT_MEMORY_RWX` was not needed and has not run. `CONFIG_STRICT_MEMORY_RWX` is the option of the list that changes how the
kernel maps itself before it can print; the msm8960 configurations of this source tree have it
on (`msm8960_defconfig`). Should a phone return to BB10 without a kernel line in the RAM
console, build the fragment without that line. `check-android-config.py --test --hardened` and
`check-image.py --android --test --hardened` check a kernel built with the fragment (they report
a kernel without `CONFIG_STRICT_MEMORY_RWX` as one failure).

## Checks

None of these needs the phone.

| Command | What it verifies |
|---|---|
| `python3 make-atags.py selftest` | the built-in RAM map against `devices/classic/hardware/memory-map.csv`, encode/decode round trips, and that bad lists are refused |
| `python3 patch-crumb-addr.py selftest` | finding and rewriting the address block on synthetic images, and every refusal |
| `python3 check-android-config.py [--test [--hardened]] [out name]` | a built `kernel.config`/`System.map` has what Android 12L and the Classic's hardware require, the parts that must stay off (eMMC host, PMIC core and charger, download-mode cookie, …) are off, and the test aids are off. Written for `q20_android_defconfig` (the default); `--test` (default `q20_android_test_defconfig`) lists the test aids instead of failing on them |
| `python3 check-image.py [--android [--test [--hardened]]] [out name]` | static safety check of a built kernel before it goes on a phone: forbidden symbols and addresses are unreferenced, the breadcrumb and RAM-console addresses stay inside their window, the breadcrumb machine code writes nowhere else (emulated), and every sensitive call reachable from the board code is on a reviewed list. No option for `q20_defconfig`, `--android` for `q20_android_defconfig`, `--android --test` for `q20_android_test_defconfig` |
| `python3 tsens-cal-test.py` | the TSENS calibration arithmetic and check of patch 0089 (`board-q20-tsens-cal.c`, compiled with the host's cc), the SoC thresholds it must keep reachable, and that the QFPROM read only reads; needs a host C compiler |
| `python3 tz-proto-test.py` | the data formats of the TrustZone watchdog pet driver agree with the payload and the loader (`bb10/payload`, `bb10/loader`); needs a host C compiler |
| `python3 chg-policy-test.py` | the decisions of `q20_chg=limit` (`mach/q20_chg_policy.h`, taken from the series): its limits against `devices/classic/hardware/charge-limits.tsv`, the register encodings, the write gate, the bands with their hysteresis, the stops on failed reads, and 300000 made-up polls in which charging is never allowed above what BB10 left or outside 6-53 C; also that `board-q20-batt.c` routes the writes through the gate. Needs a host C compiler |
| `python3 charge-rest-test.py` | when the charge supervisor of `q20_charge=on` may start a charge while none runs (`mach/q20_charge_rest.h`, taken from the series): the thresholds of a new source and of the rest after an end of charge, a full battery that relaxes as the phone's did (10 starts in 40 polls without the rest, one with it), made-up polls, and that `board-q20-batt.c` takes every start from it; needs a host C compiler |
| `python3 charge-source-test.py` | what the charge supervisor does after a start without a cable (`mach/q20_charge_source.h`, taken from the series): only the five registers with BB10's own values and in their order, two polls in a row with a source before the first write, nothing written while the state is not the one BB10 leaves, and that `board-q20-batt.c` goes through it; needs a host C compiler |
| `python3 handoff-quiet-test.py` | what `q20_gpu_quiet()` and `q20_usb_quiet()` (patches 0212 and 0213, compiled with the host's cc) read and write, against a model of the registers: a stopped GPU, an idle one, one that finishes, one that has to be halted and one that never ends, a USB controller without its clocks, and that no reset and no clock register is written. And `board-q20-a2-reserve.c` (0216) against made-up memory: the queue read on a phone, queues stopped at other places, pages that only look like one, whose the pages are, and that no register is read; needs a host C compiler |
| `python3 smp-entry-test.py [out dir]` | the second core's entry code of a built Android-configuration kernel (default `out/q20_android_defconfig`), run under the Unicorn emulator (needs the `unicorn` Python package) |
| `python3 asid-switch-test.py [-v] [out dir]` | the switch from one process to the next in a built kernel (default `out/q20_android_defconfig`), run under the Unicorn emulator beside a model of the TLB and the branch predictor, in which the processor looks up every page it may after each register write: no process finds a page of another one, or one that is gone, also after its number has been used again. A kernel without patches 0214 and 0215 fails it. Ten scenarios side by side, half a minute (needs the `unicorn` Python package) |
| `python3 gesture-initcall-test.py [out dir]` | the camera core's gesture initcall of a built test kernel (default `out/q20_android_test_defconfig`), run under the Unicorn emulator with no camera server, as a boot without `q20_cam=stack` runs it: it must return 0, touch no unmapped address and leave no pointer to the subdevice it frees. Written after the panic of 2026-12-10 (patch 0149); a kernel without that patch fails it at the instruction where the phone died |
| `tools/ci/kernel-series.sh` (from the repository root) | the series applies to the base commit and gives the tree recorded in `series.tree`; needs git and, the first time, the network |
| `initramfs/test/sim-init.py` | the `/init` of the test initramfs, run with the real busybox inside the build image against fake sysfs files; the command is at the top of the file |

`series.tree` holds the git tree id of the base commit with the whole series applied. When
the series changes, refresh it in the same commit:
`tools/ci/kernel-series.sh --print > kernel/msm8960/series.tree`.

`tz-proto-test.py`, `chg-policy-test.py`, `charge-rest-test.py`, `charge-source-test.py`, `tsens-cal-test.py`, `handoff-quiet-test.py` and
`smp-entry-test.py` read kernel files that exist only in the series; `series_files.py` rebuilds them from `patches/` into
`out/work/`.

## Files

| File | |
|---|---|
| `build.sh`, `container-build.sh`, `Dockerfile` | the build (host side, in-container side, image) |
| `patches/` | the series |
| `series.tree` | git tree id the series gives on the base commit |
| `initramfs/q20-init.c`, `initramfs/initramfs.list.in` | first-stage `/init` of `q20_defconfig` (no libc) and its file list |
| `initramfs/test/` | `/init` of the test configuration, its file list, the busybox pin, the simulation |
| `gpu-fw.sha256`, `check-gpu-fw.sh` | microcode hashes and the verifier |
| `make-atags.py`, `patch-crumb-addr.py` | boot parameter list; breadcrumb address in a built image |
| `no-gpu-firmware.config` | configuration fragment for a build check without the GPU microcode |
| `hardened.config` | configuration fragment that closes the debugging doors of `q20_android_test_defconfig` ("The hardened fragment") |
| `check-*.py`, `*-test.py`, `tz-proto-test.c`, `chg-policy-test.c`, `charge-rest-test.c`, `charge-source-test.c`, `series_files.py` | the checks above |
