<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Camera and flash

Both cameras of the Classic work in Android 11 on this fork's phone since 2026-12-24: preview, photos and video in
the camera app. They go the open way of [meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid)
(upstream): a capture driver in the kernel, and a camera HAL that makes the pictures out of the sensors' raw frames
on the processor. No file of another phone's camera software is used.

The first part of this page says what works, how, and what is missing. From
[The study of 2026-12-08](#the-study-of-2026-12-08) on it is the record of the way there, kept as it was written:
its hardware tables still hold, its plans are past.

## What works

| | Rear | Front |
|---|---|---|
| Sensor on this phone | OmniVision OV8835 (8 MP) with a TI DRV201 lens driver | Aptina MT9D015 (2 MP), BB10's "A2030", fixed focus |
| Raw frames | 1640x1232 for preview and video, 3280x2464 for photos: the whole sensor. For 16:9 pictures 1640x926 and 3280x1852 | 1612x1208 |
| Preview | 30 frames per second, down to 17 in the dark, where the exposure gets longer | the same |
| Photo | up to 3280x2464 (8 MP), in the file about 1.2 s after the key; 16:9, square and upright ones too (below) | up to 1612x1208, a third of a second |
| Video | 720x480, H.264 and AAC, 24 to 27 frames per second | the same size, 26 frames per second |
| Focus | by itself, following the scene, and where the picture is touched | fixed |
| Flash | the white LED at its torch current (100 mA), also in the app's automatic mode | none |

The camera app is LineageOS's Snap. Space, Enter and a click of the trackpad take the picture or start and stop a
video, the trackpad up and down zooms. They also work as the first key after a touch.

**Up to 0.3.8** the rear camera focused only after a touch, and until then everything was a little soft, far things as well: the
lens rested below the place for infinity. Photos had 6 megapixels at most. And after some hours of use they came out small
(1640x926) until the phone was restarted ([the memory for the frames](#the-memory-for-the-frames)).

## Picture sizes and the way the phone is held

The menu "Picture size" of the camera app lists every size of the camera, with its shape:

| Shape | Rear camera | On the square screen, phone upright | The photo, phone upright | The photo, phone on its side |
|---|---|---|---|---|
| 4:3 | 3280x2464, 2592x1944, 2048x1536 and smaller | as wide as the screen | wide | upright |
| 16:9 | 3280x1852, 1920x1080, 1280x720 | as wide as the screen, lower | wide | upright |
| Square | 2464x2464, 1080x1080 | the whole screen | square | square |
| 3:4 | 1848x2464, 1080x1440 | as high as the screen | upright | wide |

A photo shows what the preview showed. The sensor lies across the phone, so with the keyboard below the ordinary sizes give a wide
picture; 3:4 is for an upright one without turning the phone. How the phone was held comes from the motion sensor and goes into
the file (EXIF orientation), and programs turn the picture by it.

The app takes the largest size when it is opened for the first time, and from then on the one it has noted. Where it was used
with 0.3.8 that is 3280x1852, and an update does not change it: choose 3280x2464 once.

## How it works

- **Kernel.** `board-q20-camera-capture.c` (upstream's patches 0156-0158, 0166, 0183 and 0194, the fork's 0205-0207)
  powers a sensor with BB10's own sequence and register tables, takes its raw frames through the CSI receiver and the
  VFE into contiguous memory, and offers one V4L2 node per sensor. The boot words `q20_cam=v4l2,pll2` turn it on and
  `cma=64M` reserves the memory; the four boot configurations of `devices/classic/boot` have them. Since 0205 it is in
  the release kernel too, 0208 keeps its memory free of pages that cannot be moved, and 0209 adds the mode 1640x1232.
  [kernel/msm8960/README.md](../../kernel/msm8960/README.md), "Camera capture", has the details.
- **Android.** `camera.q20v4l2` (`devices/classic/android-11/device/camera/v4l2/`, `Q20_CAMERA_HAL=camera`, the default
  of both flavours) is a camera HAL3 device. It sets exposure, white balance and focus from each frame and draws the
  preview, the video frames and the JPEG on the processor. On a kernel without the capture nodes it offers what the
  torch-only HAL did: a rear camera that has only the torch.
- **App.** Snap, with the fork's patches for the keys (`android/patches/packages_apps_Snap-q20-shutter-and-zoom-keys.patch`)
  and for a square screen (`packages_apps_Snap-q20-square-screen.patch`: the preview has the picture's shape, the list names
  3:4), and zero shutter lag off (`overlay/packages/apps/Snap`): that mode restarted the preview over and over.

Properties for trials, read when a camera is opened, are listed in `camera/v4l2/camera.c`. `/proc/q20_cam_cap` has the
driver's state and test commands, for root and in both kernels; `dev` images also have upstream's Q20 Camera Test.

## What is missing

- **Smoother video.** The encoder is software and takes two thirds of a core. With the camera beside it both cores are
  full at 720x480, so larger sizes are not offered for recording.
- **Colour and lens correction.** There is white balance, a tone curve and a fixed saturation, but no colour matrix of the
  sensor and no correction of the lens' shading: colours are close, not exact.
- **Brighter flash.** The LED never gets more than BB10's torch current.
- **A quicker photo.** Of the 1.4 s that the camera is busy with an 8 MP photo, the sensor's change of mode takes 0.35 s and
  drawing and JPEG on one core 0.85 s.

## Tried on the phone, and not tried

On 2026-12-24, SQC100-1, a `dev` image and the test kernel (0201-0204, before 0205-0207):

- the first frames of both sensors with their own colour bars, then of a room; the colours of the rear one were
  confirmed by eye (`BGGR`);
- Snap: preview, photos with both cameras, the automatic flash in a dark room, a recording with sound; Space, Enter and
  the trackpad click each took a photo;
- a touch to focus, with the phone's own light on: the lens went through its range and stayed where the picture was
  sharpest (code 372 of 0 to 744, on a chair in the room);
- 47 starts and stops of the stream, more than 250000 writes to the sensors, none refused.

In the night to 2026-12-25, a `standard` candidate of 0.3.8 with the release kernel (0201-0207), installed from Android over
0.3.7, in a dark room and without the phone's light:

- both previews, photos and recordings with sound with both cameras, and a video played in the gallery in its colours;
- the longer frames of 0206: the preview at a frame time of 60 ms, a photo with 1/17 s;
- 0207: after more than 100 starts of the stream no memory is missing, where 279 MiB were after 47;
- the zoom of the trackpad is in the photo: the one taken at 1.64 times is the middle of the one without zoom;
- Space, Enter and the trackpad click right after a touch took no photo in that candidate, the second press did. With the
  camera app that is in 0.3.8, put over the candidate's, the first one does, and it also zooms and starts a video.

On 2026-12-25, by day, a kernel with 0208 and 0209 and the new HAL and app put over the running 0.3.8:

- photos of 3280x2464, 3280x1852, 2464x2464 and 1848x2464: each shows exactly what its preview did, and the 8 MP one has the
  colours of the 6 MP one of the same scene;
- the preview at 30 frames per second in all four shapes, a video of 9 s with 26.1 frames per second, both with the phone's
  other work going on; the front camera's preview at 17 (1/16 s of exposure) and its photo;
- the focus by itself: 1.4 to 15 times the detail of 0.3.8 in the parts at the distance in focus, about 0.4 s for a search, no
  movement in 45 s of a still scene, a touch on something near in 1.1 s;
- the flash and the torch by day, a video with the light on.

Later that day, a complete `standard` candidate with kernel patches up to 0215, installed from Android over an earlier one:

- photos of the same four sizes, again as their previews; Space right after a touch took the picture at once, at 8 megapixels and
  upright; two photos with the front camera;
- a photo with the flash (1/33 s) and the torch from the quick settings; a video of 9 s with sound and 25.6 frames per second;
- in the last light of the day the frames of the preview were 60 ms long, as they should be then: 17 per second, none dropped.

Not tried: a Classic with the Samsung S5K3H7 as its rear camera (upstream's phone has it, with upstream's images),
other camera apps.

## The memory for the frames

The camera needs 40 MB in one piece, and Linux keeps 64 MB (`cma=64M`) that other programs may use in the meantime as long as
their pages can be moved away. KSM, which shares equal pages between programs, made pages that Linux 3.4 never moves. A single one
in the wrong place was enough, after some hours: the photo's large buffers found no room, and the HAL took the photo from the
preview's mode instead. Patch 0208 keeps KSM out of that memory. In a trial on 2026-12-25 that made KSM merge as fast as it can
(1143 pages that stood for 13917 others), none of the shared pages stood there, and three photos in a row had all 8 megapixels.

## The fork's changes to the HAL

The sources in `camera/v4l2/` are those of upstream's Android 12L tree as they came in on 2026-12-11, with these changes. All
but the priority have a case in `camera/v4l2/hosttest`.

- **The preview has a drawing path of its own** (`preview.c`), in whole numbers and with NEON: 16 ms for a picture instead
  of 34. The rear preview went from 17 to 30 frames per second. The NEON loops give the same bytes as the
  plain ones, checked on the phone with 400 random pictures.
- **One picture, several buffers.** The outputs of a request that have the same size are drawn once: a preview and the
  video encoder's frame, an old app's preview and its callback.
- **Exposure.** 1/60 s, 1/30 s, then with more gain 1/20 s and what the request's frame rate allows (1/15 s in the usual
  range of 15 to 30). A photo goes to the longer times with less gain than the preview. Times beyond the length of a frame
  need kernel patch 0206, which makes the frame longer; without it the HAL stays inside the frame as before.
- **Focus.** In the continuous modes the HAL watches the contrast and the light of the focus window. When they have become
  different for some frames and the picture is calm again, it searches: from where the lens is towards the side that gets sharper,
  in steps of 24 codes, until it has passed the sharpest place on both sides. Upstream's search measured the whole range, at a
  request only. The lens of the OV8835 starts to move at code 260 or so, infinity is at about 316 and 744, the end, is 6 cm; it rests
  at the hyperfocal distance (325), where upstream's rests at 0. A film waits longer before it searches, and a photo waits for a
  search that runs.
- **Two pairs of modes.** Outputs that are all 16:9 or wider come from the modes that show the middle of the sensor, any
  others from the modes that show all of it, so that preview and photo always have the same field. Without kernel patch
  0209 there is one pair.
- **Flicker of lamps.** Exposure times are whole periods of the lamps' flicker. "Auto" takes 50 or 60 Hz from the phone's
  time zone, where upstream has 60 Hz for everybody.
- **The sensor is written only when something changes.** In the dark it was written at every frame.
- **JPEG quality** stops at 95: Snap asks for 100, which made files several times the size and took a second longer.
- **Priority.** The capture thread has the one of Android's video threads, so that a recording does not starve it.
- **Old apps.** A preview that goes on when the app adds its photo stream keeps its format. Snap got no photo without this.

## The study of 2026-12-08

What followed it, in short:

- 2026-12-09: the torch and both sensors answered on the phone (section 7a). The way with another phone's binary HAL1 was
  chosen and begun (section 7b); its first step ran, the rest never did.
- 2026-12-10: upstream's open way took its place. The kernel's `q20_cam=stack` (test configuration) and `camera/donor`
  stay in the tree for reference; there is one value of `q20_cam=` at a time.
- 2026-12-11: upstream's capture driver (kernel patches 0156-0158 and 0166, and 0159, which keeps the multimedia fabric up
  while a camera is held) and its HAL3 came in, for the test kernel and `dev` images. `tools/camera-probe` has the
  read-only camera finder for BB10, `raw2png.py` and `pull-frame.sh` for the test node's frames.
- 2026-12-24: they ran on this fork's phone and went into the release kernel and both flavours.

State on 2026-12-08: the Classic has no camera and no torch under Linux or Android. This study
collects what is known about the hardware, what open and closed paths exist to a working
camera on the kernel base and Android 11 (LineageOS 18.1) of this fork, what each would cost
and risk, and what has to happen first. It also describes the small, read-only kernel step
this branch adds and how to run it on a phone. Upstream tracks the item as
[meowingwhitey/bb2droid#43](https://github.com/meowingwhitey/bb2droid/issues/43).

Nothing in the study had been run on a phone by this fork when it was written. Statements carry one of these
labels:

| Label | Meaning |
|---|---|
| **verified** | read on the phone, or in source code of this repository or the LineageOS 18.1 tree |
| **reported** | read on the phone by upstream and reported in issue #43 or upstream's commit messages; not repeated here |
| **inferred** | follows from verified or reported facts, not observed directly |
| **unknown** | nobody has looked, or the evidence disagrees |
| **guess** | a value or plan that rests on an assumption; it must not be written to hardware unchecked |

## Summary

- **Parts.** Rear camera: an 8 MP autofocus sensor that BB10 knows as either a Samsung
  S5K3H7 or an OmniVision OV8835 (two-source part; which one this phone carries is
  **unknown**), with a voice-coil actuator at 7-bit address 0x0E (part **unknown**). Front
  camera: a 2 MP sensor BB10 calls "A2030" (vendor and output format **unknown**). Flash and
  torch: a Maxim MAX77387 flash driver on the GSBI8 I2C bus at 0x4A (**reported**, high
  confidence).
- **Torch.** It is the only part of this item within reach soon. Upstream has written a torch
  driver for the MAX77387 (test kernel, not yet run on a phone); this fork should take it
  when it next merges upstream rather than write a second one. Android 11 cannot show the
  quick-settings flashlight without a camera HAL (**verified** in the LineageOS 18.1 source):
  the torch needs either a small device-specific tile or a torch-only camera provider.
- **Camera.** The kernel base carries Qualcomm's `msm_camera` stack for the MSM8960 (VFE 3.2,
  CSID, CSIPHY, ISPIF, sensor and actuator frameworks) but none of the Classic's sensors, and
  the board files of the series register none of what that stack needs (clock table,
  regulators, bus scaling, camera memory, camera GPIOs). Drivers for both rear candidates exist in
  other 3.4 trees of the same framework. On the Android side the only path with full image
  quality is Qualcomm's HAL1 with `mm-camera` binaries and tuning taken from another MSM8960
  phone, which this repository can never ship. A fully open path (raw frames through the VFE,
  processing in software or on the GPU) is possible in principle but large.
- **Recommendation.** Torch first (upstream's driver, then an Android tile); then the
  read-only state check of this branch; then a guarded sensor identification that powers the
  rear camera for a moment with BB10's own rail requests; only then decide between the
  binary HAL1 path (local builds only) and the open raw path. A photo from either camera is
  weeks to months of work away, and the steps after the identification cannot be planned
  in detail before it has run.

## 1. The hardware

### 1.1 Parts

| Part | What is known | Evidence | Confidence |
|---|---|---|---|
| Rear sensor | 8 MP, autofocus, BSI, f/2.2. BB10's camera stack carries support for a Samsung S5K3H7 and an OmniVision OV8835; the phone run of issue #43 found the sensor at 7-bit 0x10 on the GSBI4 bus but could not tell which part it is | Issue #43 (BB10 camera finder run and static analysis of the stock libraries); [hardware-inventory.md](../research/hardware-inventory.md) names an OV8835 from a BB10 log line; published specifications ([PhoneArena](https://www.phonearena.com/phones/BlackBerry-Classic_id8501)) | one of the two: high. Which one on a given phone: **unknown** (a two-source design may fit either) |
| Rear actuator | voice-coil motor driver at 7-bit 0x0E on the GSBI4 bus | issue #43 | address **reported**, part **unknown** |
| Front sensor | 2 MP, 720p video. BB10 names it "A2030" | issue #43, specifications | name **reported**; vendor, register map, raw or YUV output **unknown**. A web search found no part of that name |
| Flash and torch LED driver | Maxim MAX77387, I2C, chip ID register 0x00 reads 0x91 per its datasheet. BB10 drives the torch over I2C only, at about 100 mA (register 0x06 = 0xB2), with the chip's torch timer off | issue #43 and the commit message of upstream's torch driver (upstream commit 5aaf200f7): `libmax77387.so` writes `/dev/i2c8` at 400 kHz; the BB10 finder saw no pin or PMIC output follow the torch | **reported**, high |
| PMIC flash current sinks | the PM8921 family has two (`FLASH_DRV0/1`, SSBI 0x049 and 0x0FB) | `drivers/leds/leds-pm8xxx.c` of the kernel base; the BB10 finder saw them not move with the torch | not used by BB10's torch: **reported** |

The [BlackBerry Classic hardware tables](../../devices/classic/hardware/README.md) record the
same parts in `i2c-devices.csv` and `gsbi.csv`. No public teardown of the Classic names the
sensors or the flash chip; the closest is iFixit's teardown of the BlackBerry Z10, a
different phone.

The older inventory decoded BB10's per-board I2C table as "front camera 0x07, rear camera
0x36" on bus 4, while the phone run of issue #43 reports the rear sensor at 0x10 and the front
sensor at 0x36. The phone run is the newer and more direct evidence; the identification step
below settles it.

### 1.2 Connections

All **reported** from the BB10 camera finder run of issue #43 unless marked.

| Signal | Rear camera | Front camera |
|---|---|---|
| Common 1.8 V switch | TLMM 22 (`CAM_1V8_EN`, **verified** name in BB10's GPIO table) | the same |
| Camera power enable | TLMM 78 (`CAM_PWR_EN`, name **verified** in BB10's GPIO table; which rail it switches is **unknown**) | the same (**inferred**) |
| Reset, active low | TLMM 25 | TLMM 1 |
| Master clock, 16 MHz | TLMM 4, CAMCLK1 | TLMM 5, CAMCLK0 |
| Rails | L12 1.25 V (core), L16 2.825 V (analogue) | L16 only |
| MIPI CSI | port 0, 4 lanes | port 1, 1 lane |
| Control bus | GSBI4 I2C (TLMM 20, 21), sensor 0x10, actuator 0x0E | GSBI4 I2C, sensor 0x36 |
| Flash | MAX77387 on GSBI8 I2C (TLMM 36, 37) at 0x4A, supply LVS4 | none |

16 MHz is a row of the camera clock table of `clock-8960.c` (PLL8 / 4 x 1/6). Upstream's
torch driver also names TLMM 3 (`FLASHEN`) and TLMM 91 as lines it leaves alone; their role
is a **guess**.

## 2. What BB10 leaves at the handoff

What is expected, from the BB10 readings reported in issue #43 and upstream's camera finder
notes, with the camera app closed: L12 and L16 off (control bytes 0x54 and 0x7A, enable bit
clear), TLMM 22 and 78 outputs driven low, LVS4 on (it also feeds the NFC controller), the
camera clocks off. BB10 powers the cameras only while its camera service runs, and a handoff
normally starts with the Camera app closed (a **guess**: nothing checks it), so the
**inferred** state at the handoff is: nothing of either camera is powered or clocked; LVS4 and the GSBI8 bus are as the
NFC stack left them.

What Linux does with it: the board files of the series register no clock table, no RPM
regulator driver and no PMIC core (`board-q20.c`), so nothing is switched off as "unused" and
nothing is switched on either. Whatever BB10 left stays as it was. This branch's
`q20_camera=state` (section 7) reads exactly these items after the handoff, so the inference
can be checked on the phone without writing anything.

Resources the camera path would share with blocks that already run under Linux:

| Resource | Also used by | What it means for a camera driver |
|---|---|---|
| Multimedia clock controller (`0x04000000`) | display (MDP, DSI), GPU | camera clocks have their own registers; writing them does not touch the display's, but a mistake in an offset could |
| PLL8 (384 MHz) | GPU core clock in the fork's configuration, GSBI QUP clocks, SDCC | the camera, CSI, CSIPHY timer and VFE clocks all have PLL8 rows; staying on PLL8 needs no new PLL |
| PLL2 (MM_PLL1, 800 MHz) | nothing: the GPU bring-up found it off | the faster VFE and CSI rows need it; starting a PLL BB10 left off is a step to avoid at first |
| VDD_DIG voltage corner | everything on the SoC | `clock-8960.c` allows VFE up to 110 MHz and CSI up to 86 MHz at the LOW corner (PLL8 rows 109.71 MHz and 85.33 MHz exist), enough for preview sizes; higher rates need NOMINAL, which Linux cannot request yet |
| Multimedia fabric bandwidth | display, GPU | the fork asks the RPM for 76.8 MHz at boot (`q20_mmfab=76800`); full-size frames need more |
| L12, L16 | **unknown**: the RPM adds up every master's votes, the modem's included | their consumers on this board are not known beyond the cameras; enabling them means sending RPM requests, which the series has only done for the multimedia fabric clock |
| LVS4 | NFC controller | on at the handoff; never switched by a camera or torch driver |
| GSBI8 I2C | NFC controller (no Linux driver) | the torch driver registers the bus only when it finds it as BB10 left it |
| GSBI4 I2C | nothing else known | BB10's board table lists only the camera parts on it |

## 3. Open paths

### 3.1 Kernel

**In the kernel base** (**verified**, `drivers/media/video/msm` and `arch/arm/mach-msm` of
the series tree):

- `CONFIG_MSM_CAMERA_V4L2`: the V4L2-based `msm_camera` stack with the MSM8960's VFE 3.2
  (`vfe/msm_vfe32.c`), CSIPHY, CSID and ISPIF drivers (`csi/`), the generic sensor framework
  (`sensors/msm_sensor.c`), the generic actuator driver (`actuators/msm_actuator.c`), the
  camera server node the user-space daemon talks to (`server/`), VPE and the Gemini JPEG
  encoder.
- Sensor drivers for Sony, OmniVision and Aptina parts of 2012-2013 phones (among them
  OV8825, a relative of the OV8835, and MT9M114, a YUV sensor) and Sony's own
  `sony_camera_v4l2.c`. No S5K3H7, OV8835 or A2030 driver.
- Board examples: `board-8960-camera.c` (Qualcomm reference board) and Sony's
  `board-blue_*-camera.c` and `board-viskan_huashan-camera.c`.
- No MAX77387 driver. The I2C flash drivers present (`flash.c`, `flash_lm3559.c`, SC628A,
  TPS61310) are for other chips.

**Elsewhere, same framework and kernel generation** (found by code search; licence headers
GPL-2.0, Code Aurora Forum):

- OV8835: `drivers/media/video/msm/sensors/ov8835_v4l2.c` in
  [CyanogenMod/android_kernel_motorola_ghost](https://github.com/CyanogenMod/android_kernel_motorola_ghost)
  (Motorola MSM8960DT phones, branch cm-12.1): 4-lane raw, ID register 0x3D00 (OTP) as the
  driver uses it, register tables tuned for Motorola's module.
- S5K3H7: `drivers/media/video/msm/sensors/s5k3h7.c` in
  [MiCode/mi2_kernel](https://github.com/MiCode/mi2_kernel) (Xiaomi MI 2 and MI 2A, APQ8064
  and MSM8960 Pro, `CONFIG_S5K3H7` "Samsung 8M 4 lanes"): 4-lane raw, registered at 8-bit
  address 0x6E (the sensor has two selectable addresses; the Classic's is 0x10, 8-bit 0x20).
- MAX77387: NVIDIA's Tegra kernels carry a GPL driver (`drivers/media/platform/tegra/max77387.c`),
  and upstream bb2droid has its own torch driver (`board-q20-torch.c`, upstream patches
  0096-0098).

**What a camera driver needs from the board, and the series does not provide**:

| Need | In the reference board | On the Classic today |
|---|---|---|
| clocks: `cam_clk`, `csi_src_clk`, `csi_clk`, `csi_phy_clk`, `csiphy_timer_*`, `vfe_clk`, `csi_vfe_clk`, `vfe_pclk`, `vfe_axi_clk`, `csi_pclk`, `csi_pix_clk`, `csi_rdi_clk` | `clock-8960.c` table | no clock table; each block of the series supplies its own clock objects (`board-q20-gpu.c`, `board-q20-audio.c` show the pattern) |
| VFE power domain (footswitch `VFE_GFS_CTL`) | `footswitch-8x60.c` | not registered |
| regulators `cam_vdig` (L12), `cam_vana`/`cam_vaf` (L16), `cam_vio` | RPM regulator driver | not registered; no rail of the series is switched by Linux |
| multimedia fabric bandwidth | `msm_bus` tables | one fixed RPM request at boot (`q20_mmfab=`) |
| camera memory | ION camera heap or the camera IOMMU domain | the fork runs with the display and GPU IOMMUs off; a contiguous carve-out would be needed |
| GSBI4 I2C adapter | `devices-8960.c` | not registered |
| GPIOs 1, 4, 5, 22, 25, 78 | gpiomux tables | not configured |
| interrupts of VFE, CSID, CSIPHY, ISPIF | `devices-8960.c` | not registered |

Every row is a write to hardware BB10 owned, done for the first time. That is the bulk of the
kernel work, more than the sensor driver itself.

### 3.2 Android 11 camera HAL

| Option | What it is | Can it work here | Cost | Confidence |
|---|---|---|---|---|
| A. QCOM HAL1 with `mm-camera` binaries from another MSM8960 phone | Qualcomm's camera HAL (`camera.<board>.so`), the `mm-qcamera-daemon` user-space ISP control and 3A, `libmmcamera_*` sensor and `libchromatix_*` tuning libraries of a donor phone with the same sensor | LineageOS 18.1 still builds HAL1 support: `TARGET_HAS_LEGACY_CAMERA_HAL1` (`vendor/lineage/config/BoardConfigSoong.mk`), the HAL1 device in `frameworks/av/services/camera/libcameraservice/device1` and `hardware/interfaces/camera/device/1.0` (**verified**). The official LineageOS 18.1 tree of the Sony Xperia SP (huashan, MSM8960T, Linux 3.4) ships exactly this: a wrapped HAL1 binary, `mm-camera` libraries and `android.hardware.camera.provider@2.4-impl` ([LineageOS/android_device_sony_huashan](https://github.com/LineageOS/android_device_sony_huashan), branch lineage-18.1). Donor candidates for the sensors: Xiaomi MI 2A (S5K3H7), Motorola MSM8960DT phones (OV8835) | hard requirements: the daemon must speak the exact `msm_camera` ioctl layout of this kernel (`include/media/msm_camera.h` here is, **inferred** from its Sony options, a Sony variant of the 2012-2013 Code Aurora version), the donor's sensor library must match the fitted sensor, and the tuning belongs to the donor's lens and module (colour, shading and focus will be off) | high: weeks of shims and ABI matching after the kernel works | that it can produce a picture: medium. That it gives good pictures: low |
| B. Open raw path | CSIPHY, CSID, ISPIF and the VFE's raw dump interface (RDI, the `csi_rdi_clk` path) write raw Bayer frames to memory; demosaic, white balance and exposure in our own code (CPU or GLES on the Adreno 225); a small HAL3 of our own on top; focus through `msm_actuator` | no closed code; nothing in the repository that cannot be published. The VFE's pixel pipeline is not documented publicly, so it would stay unused | very high: months; slow previews, basic image quality | that it can work: medium (RDI capture exists in the base driver). Quality: low |
| C. YUV-only path | if the front "A2030" is a sensor with its own image processor that outputs YUV, the VFE only passes frames through and a simple HAL can show them | depends on the A2030's output format: **unknown**. The rear sensors are raw sensors, so this covers the front camera at best | medium, after the same kernel bring-up | **unknown** until the part is identified |
| D. AOSP's V4L2 camera HAL (external camera provider) | `hardware/interfaces/camera/device/3.4/default/ExternalCameraDevice.cpp` | no: it takes MJPEG (and Z16 depth) from UVC-like V4L2 capture nodes and always reports no flash (**verified** in the LineageOS 18.1 source). `msm_camera` is not such a node | | high (that it does not fit) |

**What "no blobs in this repository" means for option A.** AGENTS.md rule 3 keeps binary
blobs out of every commit, and no licence allows passing on another vendor's camera
libraries. Option A could therefore only ever be a local build input, like the Adreno user-space
driver today (`devices/classic/android/graphics`): the person building supplies the files
under `local/`, the build picks them up when present, and no published image carries them. A
release of this project would still have no camera. Option B is the only path to a camera in
images that can be shared.

### 3.3 The torch on Android 11

**Verified** in the LineageOS 18.1 source:

- The quick-settings flashlight (`FlashlightTile`, `FlashlightControllerImpl` of SystemUI)
  looks for a back-facing camera with `FLASH_INFO_AVAILABLE` through `CameraManager` and
  switches it with `setTorchMode()`. With no camera there is no camera id, the controller
  reports the torch unavailable and the tile is not offered.
- `cameraserver` switches the torch through the camera provider HAL
  (`CameraFlashlight.cpp`: `ProviderFlashControl` for current HALs,
  `CameraHardwareInterfaceFlashControl` for HAL1).

So the framework cannot use an LED class device by itself. Two ways to the stock tile, or
around it:

| Way | What | Cost | Remarks |
|---|---|---|---|
| Device tile | a `TileService` in a small privileged app of the device tree (or in the existing key-mapping app) that writes `/sys/class/leds/torch/brightness`; an init rule hands the node to the app's user | small | not the stock tile, but the same place in quick settings; works without any camera HAL; LineageOS's other torch shortcuts (power-button torch) still need a camera and stay unavailable (**guess**: not checked in LineageParts) |
| Torch-only camera provider | a camera provider HAL that lists one back camera with a flash, implements `setTorchMode()` on the LED class device and refuses to open the camera | medium (C++, HIDL, SELinux) | the stock tile and every torch shortcut work; but apps see a camera that cannot be opened, which some apps handle badly; it has to be replaced once a real camera HAL exists |

Neither is in this branch: the fork has no torch kernel driver yet (upstream's is not
merged), and an untested Android change for a device node that does not exist would only add
risk.

## 4. Recommended path

| Step | What | Writes to hardware | Blocked on | Effort (rough) |
|---|---|---|---|---|
| 0 | Merge upstream into the fork: the BB10 camera finder (upstream commit a3c58854f) and the torch driver (upstream commit 5aaf200f7, patches 0096-0098, renumbered after the fork's own patches) | torch only, behind `q20_torch=on` | the next upstream merge | a day of merging plus one phone run of the torch test |
| 1 | `q20_camera=state` on the phone after a handoff (section 7) | none | a test kernel built from this branch | one phone run |
| 2 | Android torch: the device tile of section 3.3, in the dev flavour first | none beyond step 0 | step 0 run on a phone | a few days, one phone run |
| 3 | Sensor identification, behind a switch that defaults to off: register GSBI4 as an I2C adapter only when found as BB10 left it (as upstream's torch driver does for GSBI8); copy BB10's RPM request words for L16, then L12 (read with the BB10 finder's RPM pages, step 0); drive TLMM 22 and 78 to the levels BB10 drives while its viewfinder runs; CAMCLK1 at 16 MHz from PLL8; release TLMM 25; read the ID registers at 0x10 (OV8835: 0x300A/0x300B, **guess** from the sensor family; S5K3H7: 0x0000-0x0001, **guess**), and 0x36 for the front sensor; then everything off again in reverse order, also on a timer | RPM requests for L12 and L16, two TLMM outputs, one clock, one reset line, I2C reads | steps 0 and 1; BB10's viewfinder readings of the finder (the exact RPM words and pin levels) | one to two weeks, several phone runs |
| 4 | Kernel bring-up of the rear camera: board camera file with its own clock objects, the VFE footswitch, a contiguous memory carve-out, the GSBI4 bus, the rails of step 3, interrupts; port the matching sensor driver (from the Motorola or the Xiaomi tree above); generic actuator; first raw frames through RDI at a LOW-corner clock | many registers of the multimedia clock controller and the VFE block | step 3 | weeks to months |
| 5 | Choose the HAL: option A as a local build input (never in a release) or option B (open, publishable) | none | step 4 shows frames | A: weeks; B: months |
| 6 | Front camera, once "A2030" is identified; flash for photos (the flash current registers stay unwritten until then) | as step 4 | steps 3 and 4 | weeks |

Effort is a guess for one developer with the phone at hand; every step after step 1 has
unknowns that can change it by a factor of two or more.

**Decision of 2026-12-09 (step 5).** The user chose option A: Qualcomm's HAL1 with the `mm-camera`
daemon, sensor and tuning libraries of a donor phone that uses the same sensor, fetched at build
time from a public vendor repository at a pinned commit and checked against pinned sha256 values,
the way the Adreno 225 driver is fetched (`devices/classic/android/graphics/fetch-blobs.sh`). These
files are never stored in this repository or in images the project publishes. The camera app
(LineageOS's Snap from the 18.1 tree) is in the image since 2026-12-09, ahead of that HAL, at the
user's request; until the HAL gives frames it reports that the camera cannot be used. Steps 0
to 3 of the table are done in the fork as kernel patches 0117-0125 and the torch HAL; the sensor ID
read on a phone is still open. The sources found for the drivers and donors are in
[camera-sources.md](camera-sources.md).

**Decision of 2026-12-10.** Option B after all: upstream had written the open path, so the fork took that over and stopped
the work on the donor's stack.

## 5. Risks

- **Rails.** L12 and L16 are switched through the RPM, which arbitrates between the
  applications processor and the modem. A wrong voltage on the 2.825 V analogue rail or the
  1.25 V core rail can damage a sensor. Only BB10's own request words may be sent, after they
  have been read on BB10, and the identification switches them off again by itself.
- **Clocks.** The multimedia clock controller also clocks the display and the GPU; a wrong
  offset can blank the screen or stop the GPU. Starting PLL2 or asking for the NOMINAL voltage
  corner is avoided by staying on PLL8 rows at the LOW corner.
- **Bus stalls.** Reading the CSIPHY, CSID, ISPIF or VFE blocks, the camera SMMU or a QUP
  while its clock is off stalls the bus; the AP watchdog then returns the phone to BB10. That
  is recoverable, but every new read needs its clock checked first. This branch reads none of
  them.
- **The VFE power domain.** Switching its footswitch on runs a reset sequence; done wrongly it
  can leave the multimedia fabric hung until the next reset.
- **Shared buses and rails.** GSBI8 and LVS4 are shared with the NFC controller. A torch or
  camera driver must not change them; upstream's torch driver only uses the bus as found.
- **Flash heat and battery.** The MAX77387 can drive far more current than the torch needs.
  Upstream's driver writes only BB10's torch value, never the flash current registers, sets
  the chip's own timer as a hard limit and refuses on a low battery or a warm SoC.
- **Memory.** A camera carve-out comes out of the 1.75 GiB Linux has.
- **Blobs (option A).** Licences and redistribution; images built with them must stay private.

None of these steps touches the eMMC, the BB10 boot areas or the modem calibration data, and
a reset in any of them brings BB10 back.

## 6. What is blocked on what

| Item | Blocked on |
|---|---|
| Torch under Linux in the fork | merging upstream's torch driver; then one phone run |
| Torch in Android's quick settings | the torch under Linux; then the device tile (or a torch-only provider) |
| Knowing the state after the handoff | one phone run of this branch's test kernel |
| Which rear sensor, front sensor part | the identification of step 3, which needs BB10's viewfinder readings (step 0) |
| Any camera picture | steps 3 and 4: rails, clocks, bus, memory, sensor driver |
| A camera in released images | an open HAL (option B); option A can never ship |

## 7. What this branch implemented

- Kernel patches 0097 and 0098: `CONFIG_Q20_CAMERA_PROBE`, `arch/arm/mach-msm/board-q20-camera.c`, in
  `q20_android_test_defconfig` only. With `q20_camera=state` on the command line it logs,
  once at boot and on every read of `/proc/q20_camera` (root only):
  - TLMM 1, 3, 4, 5, 20, 21, 22, 25, 36, 37, 78 and 91: function, pull, drive, output enable,
    input and output level;
  - the GSBI4 and GSBI8 bus and QUP clock words with their halt bits, the PLL8 vote and status;
  - the multimedia clock controller's camera AHB and AXI gates, CAMCLK0-2, CSI0-2 and the
    CSIPHY timer (with the rate the settings give), the VFE clock, `MISC_CC`, the VFE
    footswitch, the reset words and the halt bits of every camera branch;
  - the RPM request and acknowledge words of L11, L12, L16, LVS4 and LVS5;
  - over SSBI, read requests only: the PMIC model, the control bytes of those five rails and
    the two flash current sinks.
  It writes nothing, reads no block whose clock may be off and addresses no I2C device.
  `make-atags.py` knows the switch, `check-android-config.py` lists the option as a test
  aid, and [the kernel README](../../kernel/msm8960/README.md) and
  [the boot configuration README](../../devices/classic/boot/README.md) describe it.
- `kernel/msm8960/check-image.py`: reviewed entries for the four static I/O regions the file
  reads (TLMM, global and multimedia clock controllers, RPM message RAM), test profile only.
- This page.
- Nothing on the Android side, for the reasons in section 3.3.

**Known check result.** On a build of this branch, `check-image.py --android` passes and
`check-image.py --android --test` fails one row: `SDCC1 address 0x12400edc` at
`kernel_config_data+0xd54 (.rodata)`. It is not a reference to the eMMC controller.
`kernel_config_data` is the in-kernel configuration (`CONFIG_IKCONFIG`): the marker
`IKCFG_ST`, a gzip stream of the configuration text, the marker `IKCFG_ED`, 19468 bytes in
that build. Offset 0xd54 lies inside the gzip stream, and the stream decompresses to the
configuration with `CONFIG_Q20_CAMERA_PROBE=y`. Adding one line to the test defconfig changed
the compressed bytes, and four of them happen to read as a word in the SDCC1 range.
`check-image.py` already treats `kernel_config_data` as noise for its RAM-top check
(`RAMTOP_NOISE`) and initramfs data as noise for this SDCC1 check, but not
`kernel_config_data` here. Changing that rule is left to the maintainer: this branch does not
touch it. Any later change to the test configuration can make the row appear or go away again.

## 7a. Results on a phone (2026-12-09)

Classic SQC100-1, BB10 10.3.3.3216, Android 11 from the internal storage. Test kernel from kernel
patches 0001-0126 (`tree_state` patched-53d404b011c762ea), development boot configuration with
`q20_torch=on q20_cam=on`. Both probes ran with the screen on, after the launcher was up.

| What | Result |
|---|---|
| Rear sensor | **OmniVision OV8835**: register 0x300A/0x300B = 0x88/0x30 at 7-bit 0x10, rc 0, powered 13.2 ms. The S5K3H7 read (0x0000) came first and did not answer as an S5K3H7 |
| Rear lens driver | the DRV201 at 0x0E answered: STATUS (0x05) = 0x00 |
| Front sensor | **A2030 = Aptina MT9D015**: register 0x3000 = 0x1501 at 0x36, rc 0, powered 19.8 ms |
| Power and rails | `/proc/q20_cam` judged pins, MCLK and rails "as BB10 leaves it with the cameras closed" before and after; 6 RPM requests, 0 failed; no backstop, no refusal |
| Torch (kernel) | `echo 1 > /sys/class/leds/torch/brightness`: state on, lit 3062 ms, then off on request; GSBI8 at 400 kHz, LVS4 on, the chip read 0x91 at boot. The LED was seen lit |
| Torch (Android) | the Quick Settings flashlight tile switches it on and off: `dumpsys media.camera` shows one camera device with a flash unit, the camera service logged "Torch for camera id 0 turned on" and "turned off" for SystemUI, and `/proc/q20_torch` counted 2 ons, 2 offs, no refusal and no fault |

So this phone carries the OV8835 of the two-source rear part. "Rear candidate 2" of
[camera-sources.md](camera-sources.md) applies: the Motorola MSM8960DT `ov8835_v4l2.c` driver for the
kernel and a Motorola donor for the user-space stack, with the OV8820 tuning as the nearest public
one. Another Classic may carry the S5K3H7; the probe tells which.

## 7b. Kernel bring-up of the rear camera (OV8835): plan

Each milestone is a patch set at the end of the series, in the test configuration only, behind
a new command-line switch (`q20_camera_stack=on`, default off), and runs on the phone before the
next one starts. The base kernel already has what is needed around the sensor:
- the `msm_sensor` framework, whose `msm_sensor.h` is byte for byte the one of Motorola's MSM8960DT
  tree;
- the platform devices of the camera blocks in `devices-8960.c` (CSIPHY0-2, CSID0-2, ISPIF, VFE,
  VPE, JPEG);
- Sony's camera boards for their MSM8960 phones in the same tree (`board-blue_mint-camera.c` and
  the others) as a model of how a board registers them.

| Milestone | What | Writes to hardware | Done when |
|---|---|---|---|
| M1: the kernel knows the sensor | `CONFIG_Q20_CAMERA_STACK` turns on `MSM_CAMERA`/`MSM_CAMERA_V4L2` and an OV8835 driver ported from Motorola's `ov8835_v4l2.c` (camera-sources.md), with the ID check the probe confirmed (0x300A/0x300B = 0x88/0x30). Power up and down is BB10's sequence, taken from the tables of `board-q20-campower.c` rather than written a second time. The camera server device and the sensor's `i2c_board_info` (0x10, and 0x0E for the DRV201) are added on the GSBI4 adapter that file registers. The probe's claim of those addresses passes to the stack when the switch is on | the probe's: TLMM 22, 25; RPM L12/L16 with BB10's words; CAMCLK1 | "ov8835 probe succeeded" in the log and the sensor's V4L2 subdevice node, at boot and after a reboot |
| M2: first raw frames | CSIPHY0, CSID0, ISPIF and VFE (VFE32) registered. A clock table for the camera branches only, with its own clock objects (as `board-q20-gpu.c`), at the LOW VDD_DIG corner on PLL8 rows (VFE up to 110 MHz, CSI up to 86 MHz). The VFE footswitch as a regulator. A contiguous carve-out with an ION heap ID of its own (the camera heap is the display's scan-out since patch 0044), the IOMMU left off. The fixed `q20_mmfab` request, no bus client | MMCC camera, CSI, CSIPHY timer and VFE clock registers; VFE_GFS_CTL; the camera blocks' own registers | a raw frame through the RDI path read by a test tool, at a reduced size first |
| M3: the donor daemon can talk to it | Motorola's sensor command numbers 57-69 and actuator command structure (camera-sources.md, ABI section); the DRV201 through the generic actuator with a kernel-side table | as M2, plus the DRV201 over I2C | the daemon opens the sensor and streams a preview |
| M4: Android | the donor's user space fetched at build time (decision above), a CameraWrapper and shims, Snap | none beyond M3 | a photo from Snap |

**M1 result (2026-12-09).** The first M1 test kernel panicked 0.8 s into the boot: the camera
core's gesture subdevice registered with the camera server before the server's device existed (RAM
console). Patch 0130 makes the server refuse such early subdevices and registers the server at
arch_initcall with `q20_cam=stack`. With it (release-all3, test kernel 0001-0130), Android came up
and the stack registered the sensor:
- `v4l-subdev1` "ov8835 4-0020", and the sensor's `video0` and `video1`;
- the camera server's `video100`;
- the gesture subdevice `v4l-subdev0`.

**Without `q20_cam=stack` (2026-12-10).** The refusal of patch 0130 had a second victim. The
gesture subdevice registers from a plain initcall, in every kernel that builds the camera core,
and ignored the refusal: on the first boot after `q20_cam=stack` left the development boot
configurations the test kernel read through a NULL pointer 0.29 s into the boot
(`msm_gesture_init_module+0x100`, address 0x1f4) and init died. Patch 0149 makes the initcall
take the refusal and free its subdevice. It is the only unconditional initcall of the camera
core that does work: the others register drivers, and the board's own are behind `q20_cam=`.
`kernel/msm8960/gesture-initcall-test.py` runs that initcall from a built kernel on the host.
With the patch the phone booted the same evening without the word (release-final2): the USB serial
shell came up and stayed up.

The framework registers the sensor only after its power-up and ID read (0x300A = 0x8830) succeed.
`/proc/q20_cam` showed afterwards no camera held, everything as BB10 leaves it, and no flag. M2 is
next.

**M2 and M3 written together (2026-12-09), not run on a phone yet.** At the user's request the
rest of the kernel side was written in one go, so that one install shows where the frames stop.
Patches 0132-0139 (test configuration, `q20_cam=stack`):

| Patch | What |
|---|---|
| 0132 | Motorola's sensor commands 57-69 and actuator command structure in `msm_camera.h` (section 2.4 of camera-sources.md), Motorola's statistics command numbers, and a bound on the VFE command table |
| 0133 | `MSM_CAMERA_PHYS_ADDR`: the camera blocks get each buffer's physical address (`ion_phys()`), buffers without one are refused, the VFE is not attached to IOMMU contexts. Without it the VFE would write to addresses of an IOMMU domain that no context translates |
| 0134 | the media device model `qcamera-<mount angle>-<camera type>`, from which the HAL1 interface library reads orientation and facing |
| 0135 | an actuator's registers from the board instead of the daemon's tables |
| 0136 | `board-q20-camclk.c`: the CSI0, CSI PHY timer, ISPIF and VFE clocks of `clock-8960.c` at one rate each (85.33 MHz CSI, 109.71 MHz VFE, PLL8, LOW corner), the VFE power domain with `footswitch-8x60.c`'s sequence, and the boot state of these registers and of the RPM's fabric port halts, read only |
| 0137 | CSI PHY 0, CSID 0, ISPIF and VFE registered, the sensor's CSID core and no VPE, the DRV201 at 0x0E, `/proc/q20_camstack` |
| 0138 | a 64 MiB carve-out taken out of the kernel's memory at boot, ION heap 25 `q20-camera` |
| 0139 | the rear MCLK at 24 MHz during the camera driver's hold, BB10's 16 MHz words back at the power-down |

The choices behind them:
- **Memory.** Every camera allocation of Motorola's HAL, daemon and JPEG libraries asks for heaps
  25 and 8, and 8 is a display scan-out carve-out here. So the camera heap has id 25. Preview
  buffers come from gralloc (`gralloc.q20ion`), which must place them in heap 25 too.
- **Sensor name.** The daemon has tables for both "ov8835" and "ov8820" and loads the tuning by
  the name the kernel reports. The kernel reports "ov8835". The build installs the OV8820 tuning
  under the OV8835 names (stand-in tuning: colours, shading and focus will be off).
- **Lens.** The daemon chooses its actuator tuning by the kernel's `cam_name`. Value 9 is the DW9714
  of Motorola's OV8835 module, which has a 10-bit code like the DRV201. The kernel writes the
  DRV201's registers (reset through CONTROL, then VCM_CURRENT), taken from Intel's driver.
- **Clocks.** The VFE at 110 MHz takes one pixel per clock. It is enough for the binned modes
  (1632 x 1224 at 30 frames per second), not for the full-size mode at its pixel rate (264 MHz).
  Snapshots at full size may overflow until the VFE can run at the NOMINAL corner.

What a first run shows:
- `/proc/q20_camstack`: the blocks registered, the camera heap, the registers as BB10 left them, each
  clock's enables and failures, the VFE power domain, and whether the VFE's fabric port is halted;
- `/proc/interrupts`: the CSID, ISPIF and VFE interrupts counting once frames arrive;
- `dmesg`: the camera core's errors, e.g. a buffer refused for having no physical address.

A note for whoever builds these patches: while they were written, one test build failed
check-image.py item 3 with "SDCC1 address 0x1240095f kallsyms_names+... (.rodata)". It was a
chance hit: four bytes of the compressed symbol name table fell in the eMMC controller's address
range. The check stays as it is. Renaming a symbol moves the table (the lens data of patch 0137 is
`q20_camstack_lens*` for that reason). A hit that names `kallsyms_names` in `.rodata` is this case.

**M4, the Android side (2026-12-09), not built yet.** `Q20_CAMERA_HAL := donor` (dev flavour only;
`devices/classic/android-11/device/camera/donor/README.md` has the details and the credits):
- `fetch-donor.sh` downloads 39 Motorola files at build time from
  [TheMuppets/proprietary_vendor_motorola](https://github.com/TheMuppets/proprietary_vendor_motorola)
  `a4cfd5bd2147`. It checks each one by sha256 and never puts them in the repository or in a
  published image. `flavours.json` lists them as forbidden for the standard flavour;
- shims: `libmot_sensorlistener`'s old `SensorManager` symbols, and `libmmcamera_frameproc`'s old
  `GraphicBuffer` constructor. That library allocates 128 bytes for a `GraphicBuffer`, which is 152
  bytes on Android 11, so the fetch also patches two bytes of it (0x80 to 0x98) and checks the
  result's sha256. `libqc-opt` is a stub of our own (`perf_lock_acq`/`perf_lock_rel`);
- `camera.msm8960`, a HAL1 wrapper around `camera.vendor.msm8960.so` that keeps the torch of
  `camera.q20`; the daemon's service, started only when `/dev/video100` exists; the camera nodes'
  owner and mode from init, because this tree's ueventd rules are not read on Android 11;
- `gralloc.q20ion` places the buffers the camera writes (`GRALLOC_USAGE_HW_CAMERA_WRITE`) in heap 25,
  with the YUV formats of the msm8960 HAL;
- the process SDK override 22 for `cameraserver` and the daemon, for the libraries with text
  relocations; `camera2.portability.force_api=1` for Snap.

Known gaps: video recording, because the HAL passes metadata of type 1 and the Android 11 HAL1
device rewrites type 3 only. Also no `lock_ycbcr` in gralloc, no face detection, and no front
camera driver.

Not built: VPE, the JPEG encoder blocks (Gemini, Mercury), C2D. The donor's JPEG library has a
software encoder. A halted VFE fabric port is reported, not unhalted: unhalting is an RPM request
of a new kind and waits for the first report.

Two choices are open for M1. The first is the sensor's input clock:
- 24 MHz from PLL8 (384 MHz / 16) lets Motorola's register tables, which are written for 24 MHz,
  apply as they are, with only the CAMCLK1 divider differing from BB10;
- 16 MHz, which BB10 uses, would need the sensor's PLL settings worked out again.

The plan starts with 24 MHz. The second is where the power sequence lives: an interface exported by
`board-q20-campower.c` (upstream's file, extended in a later patch) or a board camera file of the
fork. Every new register write gets an entry in `check-image.py`, as items 8b and 8c do for the
torch and the probe, before a kernel with it goes on the phone.

## 8. Testing on the phone

What it shows: the state of section 2 as Linux finds it. It writes nothing, so it cannot
change the phone; the risk is that of any test-kernel handoff.

1. Build the test kernel from this branch on the computer:
   `kernel/msm8960/build.sh q20_android_test_defconfig` (needs `local/gpu-firmware`). Then
   `python3 kernel/msm8960/check-image.py --android --test` must end without a failure.
2. Make a boot configuration outside the repository from the one the phone already boots
   with, with the switch added at the end of the command line, for example for the eMMC
   installation:

   ```sh
   python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); c["cmdline"]+=" q20_camera=state"; json.dump(c,open(sys.argv[2],"w"),indent=2)' \
       devices/classic/boot/development-emmc.json /tmp/camera-state.json
   ```

   (`development.json` for a microSD installation.) `make-atags.py` refuses the word for a
   kernel without `CONFIG_Q20_CAMERA_PROBE`, so a bundle made with the wrong kernel stops here.
3. On BB10, close the Camera app and leave the torch off. Hand over as usual for a
   development boot, with the kernel of step 1 and the file of step 2, for example
   `KOUT=kernel/msm8960/out/q20_android_test_defconfig ANDROID=1 tools/host-run/handoff.sh <Np> <Nb> <Nh> /tmp/camera-state.json <work> <id> <log> <ramdisk>`
   ([tools/host-run/README.md](../../tools/host-run/README.md)).
4. In the USB serial root shell of the development boot, once Android is up:

   ```sh
   dmesg | grep 'q20: camera'
   cat /proc/q20_camera
   cat /proc/q20_camera
   ```

5. Success: a line `q20: camera: state (read only; nothing is written)`, then twelve `TLMM`
   lines, two `GSBI` lines, a `PLL8` line, the clock lines, five `rpm` lines and six `pmic`
   lines with `rc 0` and `model ... 0x0a`; `/proc/q20_camera` prints the same set, and the two
   reads agree (nothing moves while the cameras are off). Expected values (a **guess** from
   section 2): `pmic L12` and `pmic L16` with `enable 0`, `pmic LVS4` with `enable 1`, TLMM 22
   and 78 in function 0 with `out 0`, every camera branch `branch 0` and `halted ... 1`, the
   VFE footswitch `enable 0`. Any other value is a finding, not a failure: report it.
6. Failure, and what it means:
   - `q20: camera: off (q20_camera=state ...)`: the switch did not reach the kernel; check the
     bundle's command line.
   - no `q20: camera` line at all: the kernel was not built from this branch or not from the
     test configuration.
   - `pmic: no SSBI bus`: the PMIC bus of the TFT watchdog code is not registered
     (`q20_tft=none`); the other lines still count.
   - the phone resets into BB10 during the boot: should not happen (every block read is always
     clocked); read the RAM console with `tools/host-run/ramconsole.sh` and report the last
     `q20: camera` line.
7. Back to BB10: `reboot` in the root shell (a restart is a watchdog reset into BB10), or wait
   for the watchdog if the shell is gone.
8. Report the `q20: camera` lines (they hold register values only; pass the capture through
   `tools/host-run/filter-log.sh` and read it before sharing, as for any log).

## Sources and credits

- meowingwhitey and the bb2droid authors upstream: the BB10 camera finder, its phone run and
  the static analysis of the stock camera and flash libraries reported in
  [issue #43](https://github.com/meowingwhitey/bb2droid/issues/43), and the MAX77387 torch
  driver (upstream commits a3c58854f and 5aaf200f7). The connection table of section 1.2 and
  the flash findings are theirs.
- [docs/research/hardware-inventory.md](../research/hardware-inventory.md) (research brought
  into the fork from giannoccarol/blackberry-classic-android): BB10's GPIO names and I2C table.
- Code Aurora Forum `msm_camera` drivers in the kernel base, and the OV8835 and S5K3H7 drivers
  of [CyanogenMod/android_kernel_motorola_ghost](https://github.com/CyanogenMod/android_kernel_motorola_ghost)
  and [MiCode/mi2_kernel](https://github.com/MiCode/mi2_kernel), read for this study, not copied.
- [LineageOS/android_kernel_motorola_msm8960dt-common](https://github.com/LineageOS/android_kernel_motorola_msm8960dt-common)
  `cm-14.1` `d6b57b709b15` (Motorola's Droid Ultra source drop, imported by dhacker29): the OV8835
  driver (patch 0128), the sensor command numbers, actuator structures and statistics command
  numbers of patch 0132, and the actuator commands' behaviour.
- Intel's DRV201 driver in Linux v4.14 (`drivers/staging/media/atomisp/i2c/imx/drv201.c`): the
  DRV201's registers and wake-up sequence (patch 0137).
- Code Aurora Forum `clock-8960.c` and `footswitch-8x60.c` in the kernel base: the camera clocks'
  registers and rows and the power domain sequence of `board-q20-camclk.c` (patch 0136).
- The LineageOS project: the LineageOS 18.1 source tree and the
  [huashan device tree](https://github.com/LineageOS/android_device_sony_huashan) as the
  precedent for HAL1 on an MSM8960 phone under Android 11.
- Published specifications of the Classic: [PhoneArena](https://www.phonearena.com/phones/BlackBerry-Classic_id8501).
  iFixit's [BlackBerry Z10 teardown](https://www.ifixit.com/Teardown/BlackBerry+Z10+Teardown/13445)
  was checked and does not cover the Classic.
