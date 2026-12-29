<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# NFC, FM radio and video out: feasibility

Roadmap item 11 of [FORK.md](../../FORK.md). No upstream issue covers any of the three
(searched in meowingwhitey/bb2droid for "nfc", "fm", "radio", "hdmi", "miracast", "slimport"
and "video out" on 2026-12-08; the only hit, [#43](https://github.com/meowingwhitey/bb2droid/issues/43),
says that the camera's torch shares the NFC controller's I2C bus).

**NFC is written since 0.3.13** and starts on this fork's phone: see [NFC on the phone](#nfc-on-the-phone-2026-12-29). The
rest of this page has not been tried on a phone and is a study: what the hardware is, what
the kernel and the LineageOS 18.1 trees already have, what each feature would take, and the
read-only checks that can settle the open points now. Confidence is stated for every claim;
"guess" means a guess.

## Summary

| Feature | Hardware | Confidence | What exists | Effort | Recommendation |
|---|---|---|---|---|---|
| NFC | Broadcom BCM2079x family NFC controller (upstream's table: BCM20795) on GSBI8 I2C, address 0x76 | address and pins: verified (declared by BB10). Part: inferred | Kernel: `bcm2079x-i2c` driver in the base tree. Android: LineageOS 18.1 has the Broadcom NCI HAL (`hardware/broadcom/nfc`), the HIDL 1.0 passthrough service and the NFC app | medium: about a week once GSBI8 has an I2C bus | Worth doing, first of the three. Reader/writer mode only; no secure element |
| FM radio | Most likely the FM receiver inside the BCM4334 Wi-Fi and Bluetooth chip | chip has one: verified (data sheet). Wired on the Classic: unknown | Kernel: nothing. Android: no Broadcom FM stack in LineageOS 18.1 | large: weeks, with unknown antenna and audio wiring | Not worth doing now. Revisit only if the BB10 checks below show FM wiring and after audio works |
| Video out, wired | SlimPort: Analogix ANX7808 on GSBI10 I2C, behind the micro-USB port, fed (inferred) by the SoC's HDMI transmitter | chip and pins: verified (BB10's driver uses them). HDMI feed: inferred | Kernel: `slimport_anx7808` driver and the MSM HDMI driver in the base tree, neither usable with the series' own display driver | very large: a second display path in the kernel and in Android | Last, if ever |
| Video out, wireless | Miracast over Wi-Fi Direct (BB10 offered Miracast on this phone) | Wi-Fi Direct support of the firmware: likely, not checked | AOSP's Wi-Fi display source is in LineageOS 18.1; P2P is switched off in the device tree; no hardware video encoder | medium: Wi-Fi Direct first, then the display source with a software encoder | Second of the three: it needs no new kernel driver |

Suggested order inside item 11: NFC, then Wi-Fi Direct and Miracast, then SlimPort; FM
radio stays a study. Against the rest of the roadmap, see [Order and dependencies](#order-and-dependencies).

## NFC

### NFC on the phone (2026-12-29)

Option 1 below is what 0.3.13 has: the kernel's `bcm2079x-i2c` client on GSBI8 (patches 0224 and 0226, `q20_nfc=off` leaves it out),
Broadcom's HAL behind `android.hardware.nfc@1.0-service`, and Android's NFC app. It is set up to read and write tags.
It does not act as a card.

- BB10 hands the controller over switched on and asleep: GPIO 72 and 68 high, and no answer at 0x76. With 68 low, or after 72 low
  and high again, it answers. After power-on it needs between 5 and 200 ms before the first command.
- After a pause it sleeps, and the first write to it is not acknowledged. The base tree's driver gave up then, the command was lost, and
  Android's NFC service restarted once in ten rounds of switching NFC off and on. Patch 0230 writes again until it answers.
- `libnfc-nci.conf` must name the node twice. Without `POWER_CONTROL_DRIVER` Broadcom's HAL never switches the controller on, and the
  only sign is `failed to write -107` in the kernel's log.
- AOSP's `android.hardware.nfc@1.0-impl` asks for a module called `nfc_nci` and refuses Broadcom's, which calls itself
  `nfc_nci.bcm2079x`. LineageOS has `android.hardware.nfc@1.0-impl-bcm` for it.
- No firmware is loaded: the controller reports a patch in its own memory, BB10's, and the HAL leaves it.
- Android switched it off and on again, and looks for tags while the screen is on and unlocked.

### The hardware

| Fact | Value | Source | Confidence |
|---|---|---|---|
| Bus | I2C on GSBI8, SoC GPIO 36 (SDA) and 37 (SCL), function 1 | `devices/classic/hardware/gsbi.csv`, BB10's bus `i2c8` | verified (BB10 opens the bus; GSBI number = bus number is inferred, [hardware-inventory.md](../research/hardware-inventory.md)) |
| Address | 0x76 (7-bit) | BB10's board info table for this board ([hardware-inventory.md](../research/hardware-inventory.md)) | verified: it answers there (2026-12-29) |
| Interrupt | SoC GPIO 106 (`NFC_INT`) | BB10's GPIO table and its NFC driver `nfca3_nfa.so` | verified |
| Power enable or reset | SoC GPIO 72 (`NFC_RST`, board revision 5 and later) | same | verified pin; that it is the controller's power enable (`REG_PU` on Broadcom parts) is inferred |
| Wake | SoC GPIO 68 (`NFC_WAKE_N`, active low) | same | verified |
| Supply | PM8921 LVS4 | upstream's `devices/classic/hardware/i2c-devices.csv` | on at every handoff seen |
| Bus neighbour | camera torch, Maxim MAX77387 at 0x4A | issue #43 | verified by its reporter |
| Part | Broadcom BCM20795, revision A1 | it says so: `20795A1`, firmware of 13 December 2013 | verified (2026-12-29) |

Why Broadcom: 0x76 is the address Broadcom NCI controllers usually answer at; the pin is
called `NFC_WAKE`, the Broadcom name for the host-to-controller wake line; and BB10's NFC
driver is `nfca3_nfa.so`, and "NFA" is the name of the API layer of Broadcom's NFC stack, the
stack AOSP's `libnfc-nci` was made from. Broadcom announced the BCM20795 for phones in 2014
(TweakTown), the year the Classic came out. Against it: the BlackBerry Z10 and the Q10, the
Classic's predecessors, used an Inside Secure SecuRead module (MicroRead controller with a
secure element; TechInsights and iFixit for the Z10, Chipworks for the Q10). No teardown of the
Classic that names its NFC part was found. The first BB10 check under
[Phone test](#phone-test-read-only) decides it (firmware file names and log lines).

Secure elements: BB10's NFC API knows a UICC secure element (reached over the SIM's SWP line)
and an embedded one (`nfc/nfc_types.h` of the BB10 SDK). Whether the Classic has an embedded
secure element is unknown. Both are off limits: nothing in this plan talks to them.

### What exists

Kernel (base tree, not in the series):

- `drivers/nfc/bcm2079x-i2c.c`, `CONFIG_BCM2079X`, platform data
  `struct bcm2079x_platform_data` in `include/linux/nfc/bcm2079x.h` (`irq_gpio`, `en_gpio`,
  `wake_gpio`). It is a pass-through: it registers `/dev/bcm2079x-i2c`, hands NCI packets
  between user space and the chip and switches the two pins through `ioctl`. At probe it drives
  both pins low, which switches the controller off. Its `BCMNFC_CHANGE_ADDR` ioctl sends an
  address change to the chip; the plan never uses it (BB10 already uses 0x76).
- No I2C bus on GSBI8. Each board file of the series that needs a bus brings up its own QUP
  (GSBI3 in `board-q20-batt.c`, GSBI2, 9 and 11 in `board-q20-input.c`, GSBI12 for the sensors);
  GSBI8 has none yet.
- The configurations have no NFC option.

Android (LineageOS 18.1 tree):

- `hardware/broadcom/nfc`: the Broadcom NCI HAL, a legacy `nfc_nci` module
  (`nfc_nci.bcm2079x.default`). It knows the BCM20795 (chip IDs `0x20795a00`, `0x20795a10`).
  LineageOS builds it with `NFC_RW_ONLY=TRUE`: reader/writer and peer-to-peer, no card
  emulation.
- `hardware/interfaces/nfc/1.0/default`: the HIDL passthrough service, which loads a legacy
  `nfc_nci` module. Android 11's NFC stack accepts a 1.0 HAL.
- `system/nfc` (`libnfc-nci`) and `packages/apps/Nfc`: the stock NFC stack.
- The device tree (`devices/classic/android-11/device/device.mk`) declares no NFC feature on
  purpose ("not supported yet").

### Options

1. **Broadcom HAL, reader/writer only (recommended).** Kernel: a GSBI8 I2C bus and the
   `bcm2079x-i2c` client. Android: the Broadcom HAL, the HIDL 1.0 service, the NFC app, two
   configuration files and the feature declaration. Tags can be read and written; Android Beam
   was deprecated in Android 10 and is not offered in 11, so peer-to-peer brings little.
2. A Linux NFC subsystem driver instead of the pass-through: there is none for this family in
   3.4, and Android's stack does not use the Linux NFC subsystem. Not an option.
3. Card emulation (payments, transit cards): needs a secure element or host card emulation.
   The secure elements are off limits; host card emulation would need a HAL built without
   `NFC_RW_ONLY`, which sets up routing tables in the controller. Not planned.

### Recommended path

1. BB10 read-only checks (below): confirm the part and its firmware version, and whether BB10
   leaves LVS4 on and GPIO 72 high when NFC is on in its settings.
2. A GSBI8 I2C bus in the kernel, modelled on the GSBI3 code of `board-q20-batt.c`: take the
   clock as BB10 left it, refuse when GPIO 36 and 37 are not on function 1. The camera's torch
   needs the same bus; whichever change lands first provides it and the other adds its client.
   About a day.
3. The `bcm2079x-i2c` client at 0x76 with `irq_gpio` 106, `en_gpio` 72, `wake_gpio` 68,
   registered only when a command-line switch asks for it (for example `q20_nfc=on`, off by
   default, added to `SWITCH_OPTIONS` of `make-atags.py`), and `CONFIG_BCM2079X` in the two
   Android configurations in a separate commit. About a day, plus the phone test.
4. Android: `nfc_nci.bcm2079x.default`, `android.hardware.nfc@1.0-impl` and its service, the
   `Nfc` app, a `ueventd` rule for `/dev/bcm2079x-i2c` (owner `nfc`), the manifest entry, and
   `android.hardware.nfc.xml`. Configuration: `TRANSPORT_DRIVER="/dev/bcm2079x-i2c"`, **no
   `FW_PATCH` and no `FW_PRE_PATCH`** (see risks), no address change, and no execution
   environments (`NFA_MAX_EE_SUPPORTED=0` in `libnfc-nci.conf`, a key Android 11's `libnfc-nci`
   reads in `NfcAdaptation.cc`), so that the stack never enables the SWP line to a SIM. Two to four days.
5. Test with a tag: read, write a tag of your own, switch NFC off and on, restart into BB10 and
   check that BB10's NFC still works.

### Risks

- **Firmware patch in the controller's memory.** The Broadcom HAL downloads a patch file when
  the configuration names one, and Broadcom controllers keep the patch in non-volatile memory
  (the HAL compares "NVM patch" versions). A download from Android could replace the patch BB10
  put there and break NFC under BB10. Rule: never configure a patch file; the HAL then starts
  the controller on what is already in it ("No patchfile specified or disabled").
- **Secure element and SIM.** Enabling the SWP line or sending commands to a secure element is
  off limits. The reader/writer build and a configuration without execution environments keep
  the stack away from both. The test phone had no SIM card then.
- **Supply.** Linux does not drive PMIC regulators (the PMIC core is kept off in the
  configurations). If BB10 switches LVS4 off while NFC is off in its settings, Linux cannot
  switch it on and NFC works only when BB10 had it on at the handoff. The BB10 check below
  answers this.
- **Pins at probe.** The driver drives GPIO 72 and 68 low at probe. Both pins belong to the NFC
  controller alone (BB10's GPIO table), so this only switches the controller off; it is still
  behind a switch so that a kernel without the switch behaves as today.
- **Shared bus.** The torch at 0x4A is on the same bus. Both clients are ordinary I2C devices;
  the risk is only in the bus bring-up, which is shared code.

### What this branch implemented

No code. `devices/classic/hardware/i2c-devices.csv` now records the address 0x76 and where the
part name comes from; this page has the plan and the checks.

## FM radio

### The hardware

| Fact | Value | Source | Confidence |
|---|---|---|---|
| Receiver | The BCM4334 has an FM receiver (65-108 MHz), controlled through Bluetooth HCI | BCM4334 / CYW4334 data sheet | verified for the chip |
| Fitted chip | BCM4334 for Wi-Fi (SDIO) and Bluetooth (UART on GSBI6) | [hardware-inventory.md](../research/hardware-inventory.md), status page | verified |
| FM on the Classic | spec databases list "FM radio: yes" (bbref.ca, Phone Scoop) | | claim only |
| FM in BB10 | no FM header in the BB10 SDK (`bps`, `audio`), no FM app known | BB10 SDK headers | verified for the SDK; the phone's files are not checked |
| Antenna | usually the headset cable's ground, wired to the chip's FM input | | guess; no schematic |
| Audio out | the chip's FM audio leaves on its PCM/I2S lines or analog outputs; where they go on this board is unknown | | unknown |

No separate FM chip appears in BB10's board info or GPIO table, so if the Classic has FM it is
the BCM4334's. Whether the antenna input and the FM audio lines are wired at all cannot be read
from BB10's tables; BB10 never offered FM, which makes "not wired" a reasonable guess.

### What exists

- Kernel: nothing for Broadcom FM. Mainline Linux has no FM driver for this family either.
- Bluetooth: the chip is driven through the UART by Android's Bluetooth stack
  (`hardware/broadcom/libbt` and the HAL); `tools/bluetooth-hci` drives it directly from the test
  shell. Older Broadcom Bluetooth stacks reached the FM block with a vendor HCI command
  (opcode `0xFC15`, read or write of one FM register); that opcode comes from those sources and
  is not verified on this chip.
- Android: LineageOS 18.1 has the `FMRadio` app, whose native part expects a backend; the only
  one in the tree is Qualcomm's (`vendor/qcom/opensource/libfmjni`, for Qualcomm's own FM
  chips). There is no Broadcom FM backend, and no FM audio route in any HAL of this port.

### Options

1. Do nothing until the BB10 checks show FM wiring (recommended).
2. A probe: power the FM block through the vendor command, read its identification and signal
   strength registers with a headset plugged in, power it off. This writes to the BCM4334's own
   FM registers, which are volatile and belong to a chip Linux already drives; it touches no
   rail, clock or pin that BB10 owns. It would extend `tools/bluetooth-hci`, whose host test
   runs in Docker. Not done on this branch: the opcode is unverified and an untested probe
   would only look finished.
3. Full support: an FM backend for the `FMRadio` app that sends vendor commands through the
   Bluetooth HAL (the UART belongs to the Bluetooth stack, so the HAL would have to share it),
   an audio route from the chip into the WCD9310 codec or the audio DSP, and headset detection
   for the antenna. Weeks of work, all of it blocked on audio.

### Blocked on

Roadmap item 5 (speaker, microphone, headset): its own branch documents the audio path in
docs/hardware/audio.md. FM needs headset detection (antenna) and a capture or loop path in the
codec or DSP for the chip's audio.

### What this branch implemented

Nothing beyond this page.

## Video out

### Wired: SlimPort

The Classic has no HDMI or MHL connector. Its micro-USB port carries SlimPort (spec sheets:
"SlimPort" video out; BB10's `deviceinfo.h` knows a micro-HDMI connector, which this phone does
not have). The transmitter is an Analogix ANX7808:

| Fact | Value | Source | Confidence |
|---|---|---|---|
| Bus | I2C on GSBI10, SoC GPIO 73, 74, function 2 | `devices/classic/hardware/gsbi.csv` | verified (bus opened by BB10) |
| Addresses | 0x38, 0x39, 0x3D, 0x3F, 0x40 | BB10's board info | verified (declared), not seen answering |
| Interrupt, cable detect, reset, power-down | SoC GPIO 23, 24, 39, 107 | BB10's GPIO table, driver `mydp_mgr` | verified |
| Supply | PMIC GPIO 19 enables the "ucbrg" (bridge) supply | BB10's GPIO table: unnamed entry next to `ucbrg` | inferred |
| Video source | the MSM8960's HDMI transmitter (HDMI pins: SoC GPIO 99-102, function 1) feeding the ANX7808's HDMI receiver | the ANX7808 has an HDMI input and two receiver ports (0x3F, 0x40) answer in BB10's table; the Nexus 4 (`arch/arm/mach-msm/lge/mako`) is wired this way | inferred |

The base tree's driver (`drivers/misc/slimport_anx7808`) addresses the chip's ports at 0x39
(TX_P2), 0x3C (TX_P0), 0x3D, 0x3F and 0x40. BB10 lists 0x38 where the driver has 0x3C: the
driver's TX_P0 address may need changing for this chip (guess: a strap or revision
difference). Its identification registers (TX_P2 0x02, 0x03: 0x08 0x78 for revision BA, 0x06
0x78 for AA) answer only while the chip is out of power-down, which BB10 does only with an
adapter plugged in.

What a picture on an external screen would take:

- the GSBI10 I2C bus and the ANX7808 client with its platform data (the pins above and the
  supply, which needs a PMIC GPIO write);
- the HDMI transmitter of the SoC: its clocks, PHY and PLL, its rails, and an MDP4 output for
  the second display (DMA_E or the second overlay to the TV interface). The series drives the
  panel with its own framebuffer driver (`CONFIG_Q20_FB`, `board-q20-display.c`) and does not
  build `drivers/video/msm`, where `hdmi_msm.c` and `external_common.c` live; those need the
  whole `msm_fb` stack;
- Android: a second display with hot plug. The current composer path (`HWC2OnFbAdapter` on one
  framebuffer) has no external display;
- the USB side: `msm_otg` asks `slimport_is_connected()` during charger detection; with SlimPort
  built, an adapter changes how the port is treated (item 4, USB).

Effort: weeks to months; much of it is work no other item needs. Recommendation: last, if
ever. With no driver, an adapter plugged in under Android does nothing: the bridge stays in
power-down, where BB10 leaves it without a cable.

### Wireless: Miracast

BB10 offered Miracast on this phone (spec sheets; GSMArena's review), so its Wi-Fi firmware
very likely supports Wi-Fi Direct. Android 11 can be a Miracast source with AOSP code alone:

- `frameworks/av/media/libstagefright/wifi-display` (the source) is built into the media
  server in LineageOS 18.1, and the framework's Wi-Fi display controller starts it when the
  overlay `config_enableWifiDisplay` is true;
- it encodes the screen with MediaCodec's AVC encoder. There is no hardware encoder in this
  port: the MSM8960 video core (`drivers/video/msm/vidc`, not built) needs `vidc_1080p.fw`,
  loaded through TrustZone (`pil-vidc.c`), which has not been tried with BB10's TrustZone
  build, plus the Qualcomm media libraries. The software encoder (`c2.android.avc.encoder`)
  works without any of that, at a frame rate that has to be measured;
- it needs Wi-Fi Direct. The kernel side is built: `bcmdhd` has `WLP2P` and
  `WL_ENABLE_P2P_IF`. The device tree switches it off: `p2p_disabled=1` in
  `devices/classic/android-11/device/wifi/wpa_supplicant_overlay.conf`, and
  `android.hardware.wifi.direct.xml` is listed as "add only once the hardware works".

Recommended path:

1. Check that the phone's own Wi-Fi firmware has P2P (BB10 check A4 below; never copy the
   firmware into the repository).
2. Wi-Fi Direct: drop `p2p_disabled=1`, give the P2P supplicant its configuration, declare
   `android.hardware.wifi.direct.xml`, and test a Wi-Fi Direct connection to another phone. One
   to three days. This is also item "Wi-Fi tethering" territory and touches no other driver.
3. Miracast: set `config_enableWifiDisplay` in the device overlay, test "Cast screen" with a
   Miracast receiver, measure frame rate and CPU load. One to two days. Some receivers ask for
   HDCP, which this path does not have.
4. A hardware encoder only together with the camera's video recording (item 10).

Risks: none for the hardware beyond what Wi-Fi already does; the cost is CPU time and heat
while casting (item 2 of the roadmap, thermal read-out, is only partly working).

### What this branch implemented

`devices/classic/hardware/i2c-devices.csv` records the addresses BB10 declares for the ANX7808
and the address difference with the base tree's driver. No code.

## Order and dependencies

| Feature | Depends on | Could go |
|---|---|---|
| NFC | a GSBI8 I2C bus (also needed by the torch, item 10); the BB10 checks | any time; it does not depend on items 1-9. Best right after or together with the torch |
| Miracast | Wi-Fi Direct; thermal read-out (2) for long casts | any time after the BB10 check; no kernel work |
| SlimPort | USB (4), a second display path in kernel and Android | after everything else |
| FM radio | audio and headset (5); proof that FM is wired | not planned |

Proposal for the roadmap: split item 11 into its three parts and move NFC and Miracast ahead
of camera (10), since both build on drivers that already work (I2C buses, Wi-Fi); leave
SlimPort and FM radio at the end.

## Phone test (read-only)

Everything here only reads. Nothing switches a rail, a clock or an enable pin, and nothing
writes to an I2C device, the NFC controller or the SIM.

### Part A: BB10

Needs a root shell on BB10 that accepts commands (`<phone>` stands for whatever gives you one,
as in [tools/register-dump/README.md](../../tools/register-dump/README.md)). Log lines can hold
identifiers of your phone and tag IDs: read every capture before you share it, and do not commit
one.

1. NFC on in BB10's settings (Settings, Network Connections, NFC). No SlimPort adapter plugged
   in.
2. Firmware files (names only):
   `ssh <phone> 'ls -lR /lib/firmware'`. A file with 2079 or "ncd" in its name means a
   Broadcom controller (the name usually carries the chip, for example 20795A1); a name with
   "microread" or "inside" means Inside Secure. Note any file with "fm" in its name.
3. Driver command lines: `ssh <phone> 'pidin arg' | grep -i -E 'nfc|mydp|ucbrg'`. Shows how
   `nfca3` and `mydp_mgr` were started (bus, address, configuration file).
4. Log lines: `ssh <phone> 'slog2info' | grep -i -E 'nfc|2079|bcm|mydp|slimport|anx' | tail -n 60`.
   A Broadcom controller usually logs its chip and patch version at start.
5. FM traces and Wi-Fi Direct support:
   `ssh <phone> 'find /base /proc/boot /lib -iname "*fmradio*" -o -iname "*fm_rx*" 2>/dev/null'`
   (no output: no FM software in BB10);
   `ssh <phone> 'grep -c p2p /lib/firmware/bcm/firmware_bcm4334.bin'` (a count above 0: the
   firmware carries P2P code).
6. Pins and rails with NFC on: run the `tlmm` and `pmic` stages of
   [`tools/register-dump`](../../tools/register-dump/README.md) as its README says, and save the
   output as `nfc-on`. Then switch NFC off in the settings, wait ten seconds, and run both stages
   again (`nfc-off`).
7. With a SlimPort adapter plugged in and a screen attached (picture visible on the screen),
   run the `tlmm` and `pmic` stages again (`slimport-on`); unplug it and run them once more
   (`slimport-off`).

What to compare (`GPIO_CFG` bits: 1-0 pull, 5-2 function, 8-6 drive, 9 output enable;
`GPIO_IN_OUT` bit 0 input level, bit 1 output level; PM.VS register 0x066 is LVS4, bit 7 its
enable; PM.GPIO register 0x162 is PMIC GPIO 19):

| Item | Expected | Meaning |
|---|---|---|
| GPIO 36, 37 | function 1 | GSBI8 I2C as the inventory says |
| GPIO 72 | output; high with NFC on, low with NFC off | GPIO 72 is the controller's enable. If it stays high with NFC off, BB10 keeps the controller powered and puts it to sleep by command |
| LVS4 (0x066 bit 7) | on with NFC on | if it goes off with NFC off, Linux can use NFC only when it was on at the handoff |
| GPIO 106 | input | NFC interrupt |
| GPIO 24 | level differs between `slimport-on` and `slimport-off` | cable detect, and its polarity |
| GPIO 107, 39 | 107 low and 39 high only with the adapter | power-down and reset of the bridge, and their polarity |
| GPIO 99-102 | function 1 with the adapter | the SoC's HDMI transmitter feeds the bridge; function 0 in both runs argues against it |
| PMIC GPIO 19 | changes with the adapter | the bridge supply as inferred |

### Part B: Linux, after the handoff

The kernel of `q20_android_test_defconfig` (it has `/dev/mem`), the boot configuration
`devices/classic/boot/development.json`, and the Android 11 `dev` image from the eMMC as it ran
on 2026-12-08, through `tools/host-run/handoff.sh` (see [tools/host-run/README.md](../../tools/host-run/README.md)).
Without an Android ramdisk the test kernel's own shell works as well; then add
`q20init.hold=600` to the command line so that it does not restart into BB10 after 20 seconds.

1. On BB10 before the handoff: NFC on, no SlimPort adapter.
2. In the USB root shell (`tools/host-run/serial-cmd.sh` runs a command there), read the pins:

   ```sh
   for g in 23 24 36 37 39 68 72 73 74 99 100 101 102 106 107; do
     c=$(devmem $(printf '0x%08x' $((0x00801000 + 16 * g))))
     o=$(devmem $(printf '0x%08x' $((0x00801004 + 16 * g))))
     echo "gpio $g cfg $c in_out $o"
   done
   ```

   (TLMM `GPIO_CFG(n)` at `0x00801000 + 0x10 * n` and `GPIO_IN_OUT(n)` at `0x00801004 + 0x10 * n`,
   as in `gpio-msm-v2.c`; the TLMM block is always clocked.)
3. Read the GSBI8 and GSBI10 clock registers (clock controller, always readable):

   ```sh
   for a in 0x00902AA0 0x00902AAC 0x00902AE0 0x00902AEC; do echo "$a $(devmem $a)"; done
   ```

   `0x00902AA0` and `0x00902AE0` are `GSBI8_HCLK_CTL` and `GSBI10_HCLK_CTL` (bit 4: bus clock
   enabled), `0x00902AAC` and `0x00902AEC` the QUP clock settings, as in `clock-8960.c`. They say
   whether BB10 left the two buses clocked, which the GSBI8 bus bring-up has to handle.
4. Wi-Fi Direct readiness: `ls /sys/class/net` (a `p2p0` interface means the driver created
   its P2P interface) and `dmesg | grep -i -E 'p2p|firmware version'`.
5. Back to BB10: `reboot` in the shell. A restart is a watchdog reset; the stock boot chain
   brings BB10 up.

What it means: the pins should read as in part A with NFC on (GPIO 72 high, GPIO 36 and 37 on
function 1); a difference means the handoff or Linux changed them. GPIO 106 high while nothing
reads the controller means it holds a message for the host (expected after BB10 stopped
talking to it). With the bus clock bits off, the GSBI8 bring-up has to switch them on itself,
as the GSBI3 code does.

Send back: the part A answers (file names, the chip and version from the log, the four
register-dump captures reduced to the rows of the table) and the part B output. With those the
kernel step of NFC can be written against facts.

## Sources

- giannoccarol, [blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android)
  at commit 3854e10: the hardware inventory, BB10's board info and GPIO table
  ([hardware-inventory.md](../research/hardware-inventory.md) here).
- meowingwhitey and the bb2droid authors: the hardware tables in `devices/classic/hardware`
  (part name BCM20795, LVS4) and issue [#43](https://github.com/meowingwhitey/bb2droid/issues/43)
  (the torch on GSBI8).
- Broadcom: `bcm2079x-i2c` kernel driver and the NCI HAL in `hardware/broadcom/nfc` (AOSP,
  LineageOS 18.1); BCM4334 data sheet, reissued by Cypress as
  [CYW4334W](https://www.mouser.com/datasheet/2/100/002-14948_CYW4334W_Single-Chip_IEEE_802.11_b_g_n_M-961640.pdf).
- Analogix: `slimport_anx7808` kernel driver; LGE's Nexus 4 board file (`lge/mako`) for its
  platform data, both in the base kernel tree (LineageOS `android_kernel_sony_msm8x60`).
- [TechInsights, BlackBerry Z10 teardown](https://techinsights.com/blog/blackberry-z10-teardown)
  and [iFixit, BlackBerry Z10 teardown](https://www.ifixit.com/Teardown/BlackBerry+Z10+Teardown/13445):
  Inside Secure SecuRead NFC module.
- [Chipworks via Evertiq, BlackBerry Q10](https://evertiq.com/news/24720): Inside Secure SecuRead,
  BCM4334, WCD9310.
- [TweakTown, Broadcom introduces NFC controllers](https://www.tweaktown.com/news/35687/broadcom-introduces-nfc-controllers-for-affordable-devices/index.html):
  the BCM20795 family.
- Spec listings of the Classic: [bbref.ca](https://bbref.ca/Classic) and
  [Phone Scoop](https://www.phonescoop.com/phones/phone.php?p=4631) (FM radio, NFC, SlimPort,
  Miracast), [GSMArena review](https://www.gsmarena.com/blackberry_classic-review-1186p3.php)
  (Miracast).
