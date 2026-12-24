<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Camera: sources for the kernel drivers and the Android 11 user space

> The cameras work since 2026-12-24 without any of the donors below: with upstream's capture driver and camera HAL
> ([camera.md](camera.md)). This page is kept for its register tables and sources.

State on 2026-12-09. This page goes with the [feasibility study](camera.md#the-study-of-2026-12-08). It lists, for each of
the two possible rear sensors (Samsung S5K3H7, OmniVision OV8835) and for the front sensor
(Aptina MT9D015, the part BB10 calls "A2030"), where a kernel driver and a donor user space
can come from, what each would cost, and what can break. Nothing here was run on a phone, and
no binary was downloaded or opened: every statement about a blob comes from file lists, commit
messages and kernel headers.

Labels, as in [camera.md](camera.md):

| Label | Meaning here |
|---|---|
| **verified** | read in the named file at the named commit (kernel sources, device trees, file lists, headers), or computed from those files as described |
| **inferred** | follows from verified facts, not observed directly |
| **unknown** | not found, or the evidence is not enough |

## Summary

### Rear candidate 1: Samsung S5K3H7

| Part | Best source | Effort (rough) | Risk |
|---|---|---|---|
| Kernel sensor driver | `drivers/media/video/msm/sensors/s5k3h7.c` in [xiaomi-classic-dev/android_kernel_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_kernel_xiaomi_aries), branch `lineage-18.1`, commit `65715e5f62d6` (first published by Xiaomi in [MiCode/mi2_kernel](https://github.com/MiCode/mi2_kernel) `562eeb943008`). GPL-2.0, `msm_sensor` v1 of 2012. Chip ID 0x3087 at 0x0000, the value BB10 reads (**verified**) | 1-2 weeks after the board bring-up: move to the base's `msm_sensor_common.h` API, BB10's power sequence, new PLL settings for a 16 MHz MCLK (the donor runs at 19.2 MHz), fixed chromatix name | medium |
| Actuator (TI DRV201) | the base's generic `msm_actuator.c`, with a DRV201 register table; register map from the GPL-2.0 driver in Linux v4.14 `drivers/staging/media/atomisp/i2c/imx/drv201.c` | days | medium: the donor daemon carries no DRV201 table (**inferred**) |
| Board camera block | the base's own `board-8960-camera.c`, `devices-8960.c`, `clock-8960.c` and Sony's `board-viskan_huashan-camera.c` (same MCLK pins and camera bus as the Classic); Xiaomi's `board-taurus-camera.c` for the S5K3H7 platform data | the bulk of the kernel work (camera.md section 3.1) | high (first writes to clocks, rails, VFE) |
| Donor phone | Xiaomi MI 2A (`taurus`, MSM8960T) or MI 2 / MI 2S (`aries`, APQ8064): same VFE 3.2 generation | | |
| Donor blobs | [xiaomi-classic-dev/android_vendor_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_msm8960-common) `lineage-18.1` `7523123611c6` (daemon and `liboemcamera.so`, taken from the Nexus 4 and binary-patched) plus the S5K3H7 tuning in [android_vendor_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_aries) `lineage-18.1` `2c203538fdf1` (`libchromatix_s5k3h7_*`) or [android_vendor_xiaomi_taurus](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_taurus) `mkq-mr1` `d52efa1031f2` (`libchromatix_s5k3h7a_*`) | local build input only | licence: never in a release |
| HAL | open-source QCamera HAL1 (`QCameraHWI*` and `mm-camera-interface`, BSD) in [xiaomi-classic-dev/android_device_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_device_xiaomi_msm8960-common) `lineage-18.1` `4aa7e9a04d7c`, already ported to Android 11 | days to adapt | low-medium |
| Kernel ABI | the Xiaomi daemon was built for the Nexus 4 / Xiaomi kernel line, whose `msm_camera.h` differs from the base's in ioctl numbers and structure sizes (section 2.4) | 2-4 weeks to align the base's camera subsystem with the Xiaomi kernel's | **high**: the main risk of this route |
| App | Snap from LineageOS 18.1 | none | low |

### Rear candidate 2: OmniVision OV8835

| Part | Best source | Effort (rough) | Risk |
|---|---|---|---|
| Kernel sensor driver | `drivers/media/video/msm/sensors/ov8835_v4l2.c` in [LineageOS/android_kernel_motorola_msm8960dt-common](https://github.com/LineageOS/android_kernel_motorola_msm8960dt-common) `cm-14.1` `d6b57b709b15` (from Motorola's Droid Ultra source drop, commit `4033f359db96`). GPL-2.0. Its sensor framework header is identical to the base's, so it drops in. Second source: ZTE's `ov8835.h` for MSM8930 in [zte8930/msm8930](https://github.com/zte8930/msm8930) `86fa106ff8b2` (same `power_seq` generation as the base, ID 0x300A = 0x8830, the value BB10 reads) | about 1 week: BB10's power sequence instead of Motorola's, the ID check of the ZTE driver instead of Motorola's OTP byte, new PLL settings for 16 MHz (both donors run at 24 MHz) | medium |
| Actuator (TI DRV201) | as for candidate 1 | days | medium |
| Board camera block | as for candidate 1; Motorola's `board-mmi-camera.c` for the OV8835 platform data | as for candidate 1 | high |
| Donor phone | no public user space of this generation carries OV8835 tuning (section 2.3). Daemon donor: Motorola Moto X 2013 / Droid Ultra (MSM8960DT), whose rear sensor is the OV10820, not the OV8835 | | |
| Donor blobs | [TheMuppets/proprietary_vendor_motorola](https://github.com/TheMuppets/proprietary_vendor_motorola) `cm-14.1` `a4cfd5bd2147`, directory `msm8960dt-common` (Moto X 2013, Android 5.1 package); stand-in tuning: `libchromatix_ov8820_*` from the same set (OV8820, used by Motorola's 2012 MSM8960 phones) | local build input only | tuning: **high** (colour, shading and focus will be off) |
| HAL | Motorola's binary `camera.vendor.msm8960.so` behind a CameraWrapper (CyanogenMod 13 precedent) and Android 11 shims (huashan precedent); no open HAL for this daemon version was found | 2-3 weeks of shims | medium-high |
| Kernel ABI | Motorola's `msm_camera.h` and the base's agree on every ioctl number and every structure size but one; only the sensor command numbers from 57 up and the actuator command structure differ (section 2.4) | days, kernel side only | **low** |
| App | Snap from LineageOS 18.1 | none | low |

### Front camera: Aptina MT9D015 ("A2030")

| Part | Finding |
|---|---|
| Identity | BB10 reads 0x1501 from 0x3000 (upstream patch 0121); HTC's driver checks the same 0x1501 at 0x0000 (**verified**). The SMIA register 0x0000 and Aptina's 0x3000 both hold the model ID (**inferred**) |
| Output | raw Bayer, RAW10, one MIPI lane: the datasheet's "RGB Bayer pattern", single-lane MIPI and RAW10 rates, and HTC's driver (`CSI_10BIT`, one lane, "Aptina 2M Bayer sensor driver") (**verified**). Option C of the study (YUV path) does **not** apply |
| Kernel driver | no `msm_sensor` v1 driver exists. Register tables and ID from HTC's MSM8x60 driver in [CyanogenMod/android_kernel_htc_msm8660](https://github.com/CyanogenMod/android_kernel_htc_msm8660) `cm-10.1-ds` `32e3500e7b4c` (older non-V4L2 framework); a new driver in the base's framework is needed. Effort: about 1 week |
| Tuning | none in the MSM8960 generation: the public `libchromatix_mt9d015_*` files belong to HTC MSM8x60 phones (VFE 3.1) and Huawei MSM8916 phones (`camera_v2`) |

### What to ship as camera app

Snap (`org.codeaurora.snapcam`, [LineageOS/android_packages_apps_Snap](https://github.com/LineageOS/android_packages_apps_Snap) `lineage-18.1` `df790318398b`), with `camera2.portability.force_api=1`. Both LineageOS 18.1 HAL1 precedents ship exactly this: Sony huashan and Xiaomi msm8960-common (**verified**).

## 1. Kernel

### 1.1 What the base is

**Verified** in a clone of `LineageOS/android_kernel_sony_msm8x60` at `e52cfeafb72d`:

- `CONFIG_MSM_CAMERA_V4L2` stack of Code Aurora's late `jb_2.6` / KitKat line: `sensors/msm_sensor.c`
  with the split `msm_sensor_common.c` / `msm_sensor_init.c` / `msm_sensor_bayer.c`,
  `power_seq` tables in `struct msm_sensor_ctrl_t`, `io/msm_camera_i2c.c` (which shifts the board
  address right by one: board files give 8-bit addresses), the generic `actuators/msm_actuator.c`,
  VFE 3.2, CSID/CSIPHY/ISPIF, the camera server, VPE, Gemini and Mercury JPEG.
- Board files pass `struct msm_camera_sensor_info` with `camera_vreg_t`, `msm_camera_gpio_conf`,
  `msm_camera_csi_lane_params` and `msm_actuator_info`, the `board-8960-camera.c` style.
- Sony additions: `sensors/sony_camera_v4l2.c`, `sony_vpe.c`, and four sensor commands 59-62
  (`CFG_SET_GPIO_CTRL`, `CFG_SET_WRITE_CMD`, `CFG_SET_READ_CMD`, `CFG_GET_ROM`) in
  `include/media/msm_camera.h`.
- The camera headers (`msm_camera.h`, `msm_isp.h`, `sony_camera_v4l2.h`) are byte-identical to
  those of the kernel LineageOS 18.1 actually builds for the Xperia SP,
  [LineageOS/android_kernel_sony_msm8960t](https://github.com/LineageOS/android_kernel_sony_msm8960t)
  `lineage-18.1` `93319b1e5aa3`. The huashan device tree uses that repository, not the msm8x60
  one, but the camera ABI is the same.

### 1.2 Sensor and actuator drivers

| Driver | Repository, path, commit | Author / organisation | Licence | Framework | Porting to the base |
|---|---|---|---|---|---|
| S5K3H7 | [xiaomi-classic-dev/android_kernel_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_kernel_xiaomi_aries) `lineage-18.1` `65715e5f62d652decf56fb81c9a58cd172993e61`, `drivers/media/video/msm/sensors/s5k3h7.c` (2469 lines), imported in `ad7a9b3312da` ("import aries", huangqiwu, 2015); also `arch/arm/mach-msm/board-taurus-camera.c` (MI 2A) and `board-aries-camera.c` (MI 2/2S) | Xiaomi (header: Code Aurora Forum 2012); maintained for LineageOS 18.1 by GuaiYiHu | GPL-2.0 | `msm_sensor` v1, 2012 single-header API (`msm_sensor.h` with `csi_params` in `msm_sensor_ctrl_t`) | **verified** differences: the base moved the types to `msm_sensor_common.h`, dropped `csi_params`/`csic_params` from the control structure (the base uses `sensor_get_csi_params`), changed `sensor_adjust_frame_lines`, added `power_seq`. Driver content: 4 lanes, RAW10 plus embedded data, sizes 3264x2448, 1312x736, 800x600, `op_pixel_clk` 269 MHz, MCLK 19.2 MHz (`clk_rate = 19200000`), ID 0x3087 (also 0x0803, 0x0A0A) at 0x0000, OTP read that picks the chromatix name `s5k3h7` (Primax M2), `s5k3h7a` (Primax M2A) or `s5k3h7l` (Liteon M2A) from the module vendor and the actuator (`cam_name` 0 or 1) from the VCM vendor. For the Classic: BB10's power sequence (upstream patch 0121), address 0x20 (8-bit), PLL registers recomputed for 16 MHz, OTP logic removed or rewritten (the Classic module's OTP layout is **unknown**), a fixed name |
| S5K3H7 (original) | [MiCode/mi2_kernel](https://github.com/MiCode/mi2_kernel) `master` `562eeb94300806df79ad0f0be02902e823bb7ae4`, same path; Kconfig "Sensor s5k3h7 (Samsung 8M 4 lanes)" | Xiaomi | GPL-2.0 | as above | use the xiaomi-classic-dev copy: it carries later camera fixes |
| S5K3H7 (others) | [MoKee/android_kernel_xiaomi_aries](https://github.com/MoKee/android_kernel_xiaomi_aries) `mkq-mr1` `2df7ffbaeab9`; [M1cha/android_kernel_xiaomi_aries](https://github.com/M1cha/android_kernel_xiaomi_aries) (`camera_legacy` layout) | MoKee, M1cha | GPL-2.0 | same | none needed |
| OV8835 | [LineageOS/android_kernel_motorola_msm8960dt-common](https://github.com/LineageOS/android_kernel_motorola_msm8960dt-common) `cm-14.1` `d6b57b709b15144836925093213b47635f93baf2`, `drivers/media/video/msm/sensors/ov8835_v4l2.c` (931 lines), added in `4033f359db96` ("Overlay Ultra 3.4.42 open source drop from Motorola", dhacker29, 2013); platform data in `arch/arm/mach-msm/board-mmi-camera.c` and `board-mmi-i2c.c`. Same file in [CyanogenMod/android_kernel_motorola_ghost](https://github.com/CyanogenMod/android_kernel_motorola_ghost) `cm-12.1` `4f8752581c2a` | Motorola Mobility (header: Code Aurora Forum 2011) | GPL-2.0 | `msm_sensor` v1, the base's generation: Motorola's `msm_sensor.h` is identical to the base's (**verified**); `msm_sensor_common.h` differs only by Motorola extras (`sensor_otp`, `sensor_get_module_info`, strobe, gamma, an I2C delay command type) | small: the driver uses Motorola's `sensor_otp` and `info->sensor_pwd`/`sensor_reset`, its own `power_up` with Motorola regulator names and a power-down pin the Classic does not have, and checks OTP byte 0x3D00 = 0x35 instead of the chip ID. 4 lanes, 3264x2448 / 1632x1224 / 1920x1080, `op_pixel_clk` 264 MHz, MCLK 24 MHz, DW9714 actuator in Motorola's board file |
| OV8835 (ZTE) | [zte8930/msm8930](https://github.com/zte8930/msm8930) `master` `86fa106ff8b2822b8927b77881f3b6969b117430`, `drivers/media/video/msm/sensors/ov8835.h` (included by `msm_sensor_init.c`) and `ov8830_v4l2.c`; same in [stedman420/android_kernel_zte_hera](https://github.com/stedman420/android_kernel_zte_hera) `c3158ae2f705` (ZTE Source N9511); `ov8835_bayer.h` in [superr/android_kernel_n9510_n9520](https://github.com/superr/android_kernel_n9510_n9520) `13044b193355` (ZTE Warp 4G / Max, Android 4.4.2) | ZTE | GPL-2.0 (Code Aurora / Linux Foundation headers) | the base's generation, with `msm_camera_power_seq_t` | small: ID 0x300A = 0x8830 as BB10 reads it, OTP white-balance and lens-shading code (module-specific), MCLK 24 MHz |
| MT9D015 | [CyanogenMod/android_kernel_htc_msm8660](https://github.com/CyanogenMod/android_kernel_htc_msm8660) `cm-10.1-ds` `32e3500e7b4c33510f202123afb0bb8f74ce9434`, `drivers/media/video/msm/sensors/mt9d015.c`, `mt9d015.h`, `mt9d015_reg_vigor.c` | HTC (header: Code Aurora Forum 2011) | GPL-2.0 | old MSM8x60 framework (`msm_camera_sensor.h`, `camera-8x60.h`), despite the path | a new `msm_sensor` v1 driver is needed; this file gives the register tables (SMIA map, 1 lane, 10 bit) and the ID check |
| MT9D015 (Huawei) | [CyanogenMod/android_kernel_huawei_msm8226](https://github.com/CyanogenMod/android_kernel_huawei_msm8226) `cm-12.1` `b500e677867c`, `drivers/media/platform/msm/camera_v2/sensor/hw_mt9d015.c` | Huawei | GPL-2.0 | `camera_v2` (register tables live in user space) | not useful beyond the name |
| DRV201 | no driver in any `msm_camera` tree (code search). Register map: Linux tag v4.14 `drivers/staging/media/atomisp/i2c/imx/drv201.{c,h}` (Intel, GPL-2.0): 7-bit address 0x0E, CONTROL 2 (reset bit 1, default 2), VCM_CURRENT 3 (16-bit write, 10-bit code), STATUS 5, MODE 6, VCM_FREQ 7. Another implementation: NVIDIA's `drivers/media/platform/tegra/drv201.c` in [CyanogenMod/android_kernel_htc_flounder](https://github.com/CyanogenMod/android_kernel_htc_flounder) `cm-14.1` `88c5eacfff34` | Intel; NVIDIA | GPL-2.0 | not `msm_camera` | the base's generic actuator takes its register table and init settings from user space through `CFG_SET_ACTUATOR_INFO` (**verified**, `msm_actuator.c` copies `reg_tbl_params` and `init_settings` from the caller). One `MSM_ACTUATOR_WRITE_DAC` row with register 0x03 and word data, plus init writes to register 2, describe the DRV201. The daemons pick their table by `cam_name` (`ACTUATOR_MAIN_CAM_0..5`; Xiaomi's driver switches `cam_name` by VCM vendor), and no DRV201 table is known in them (**inferred**). So the kernel should substitute the DRV201 table for whatever the daemon sends for the Classic's `cam_name` |

### 1.3 Board camera block

Everything needed as a pattern is in the base itself (**verified** at `e52cfeafb72d`):

| Need | Where in the base | Classic specifics |
|---|---|---|
| Platform devices | `devices-8960.c`: `msm8960_device_csiphy0..2`, `csid0..2`, `ispif`, `vfe` (0x04500000, `VFE_IRQ`), `vpe`, and `msm_camera_server` registered from `board-8960-camera.c` | CSI port 0 (rear, 4 lanes), port 1 (front, 1 lane) |
| Clocks | `clock-8960.c` lookups `cam_clk` per I2C client name ("4-0010", "4-0020", "4-006c" ...), `csi_src_clk`/`csi_clk`/`csi_phy_clk`/`csi_pclk` per `msm_csid.N`, `csiphy_timer_clk` per `msm_csiphy.N`, `vfe_clk`, `csi_vfe_clk`, `vfe_pclk`, `vpe_clk` | the reference maps the rear device to `cam0_clk`; on the Classic the rear runs on CAMCLK1 (`cam1_clk`, TLMM 4) and the front on CAMCLK0 (`cam0_clk`, TLMM 5), so the lookups are swapped. The fork has no clock table and makes its own clock objects (camera.md 3.1) |
| VFE power domain | `footswitch-8x60.c`: `FOOTSWITCH(FS_VFE, "fs_vfe", ..., VFE_GFS_CTL_REG)` (0x0198) | not registered by the fork |
| Bus scaling | `board-8960-camera.c` `cam_bus_client_pdata` (masters VFE, VPE, JPEG_ENC; preview, video, snapshot, ZSL vectors) | the fork has one fixed multimedia fabric request (`q20_mmfab=`) |
| Memory | camera buffers through ION; with `CONFIG_MSM_IOMMU` the camera server registers `CAMERA_DOMAIN` (contexts in `devices-8960.c`) and the VFE attaches `vfe_imgwr`/`vfe_misc`; without it, buffers must be physically contiguous (**inferred** from `msm_mem.c`, `videobuf2-msm-mem.c`, `msm_vfe32.c`) | the fork registers its ION device late from `board-q20-gpu.c` (patch 0079) and already uses `ION_CAMERA_HEAP_ID` as display scan-out carve-out "q20-scan1" (patch 0044, **verified**). A camera heap needs another ID or a change there |
| I2C addresses | 8-bit in board files (`msm_camera_i2c.c` shifts right) | rear 0x20, front 0x6C, DRV201 0x1C |
| Rails and pins | `camera_vreg_t` names `cam_vana`, `cam_vdig`, `cam_vio`, `cam_vaf`; `msm_gpio_set_tbl` reset sequences | BB10's sequences and RPM words of upstream patch 0121 (L12 1.25 V rear core, L16 2.825 V analogue, TLMM 22 1.8 V switch, resets TLMM 25 and 1). They need a custom `power_up` or `power_seq`, because the rails are RPM requests the fork sends itself |

Sony's own board file is the closest template: `board-viskan_huashan-camera.c` (Xperia SP,
MSM8960T) has the rear MCLK on TLMM 4 function 2 (CAMCLK1), the front MCLK on TLMM 5 function 1
(CAMCLK0) and the camera bus on GSBI4 (TLMM 20/21 function 1), as on the Classic (**verified**).
Its CAF entries under `#else` (imx074, mt9m114, ov2720, s5k3l1yx, imx091, imx135) show the
`msm_sensor` platform data. The `board-blue_*-camera.c` files (Xperia T/TX/V) follow the same
Sony pattern. For the sensors themselves, Xiaomi's `board-taurus-camera.c` (S5K3H7 on CSID 0,
lane mask 0xF, `MSM_ACTUATOR_MAIN_CAM_5` at 0x18 with VCM power-down GPIO 79) and Motorola's
`board-mmi-camera.c` (OV8835 with DW9714 at 0x18) are the donors.

Clock rates: the donors' full-size modes run the CSI link at 264-269 MHz pixel clock, beyond
what the VFE gets at the LOW voltage corner (camera.md section 2: 110 MHz). The binned modes are
the first target until Linux can ask for NOMINAL (**inferred**).

## 2. User space (option A)

### 2.1 How the MSM8960-generation stack is split

| Layer | Files | Open or binary | Talks to |
|---|---|---|---|
| Camera HAL1 | `camera.msm8960.so` (Xiaomi, built from source) or a vendor `camera.vendor.*.so` behind a wrapper | open: AOSP `platform/hardware/qcom/camera` at tag `android-4.2.2_r1` holds this HAL (`QCameraHWI*.cpp`, `QualcommCamera2.cpp`, `mm-camera-interface/`, `MODULE_LICENSE_BSD`, **verified**); AOSP `android11-release` keeps only `msm8998` | `mm-camera-interface` |
| `libmmcamera_interface2` / `libmmcamera_interface` | `mm-camera-interface/*.c` | open (BSD) in the Xiaomi tree and AOSP 4.2.2; Motorola ships a binary one | the kernel (`/dev/video*`, config node) |
| Daemon and ISP control | `mm-qcamera-daemon`, `liboemcamera.so` (VFE programming, 3A, actuator tables), `libmmcamera_*` (3A, frame processing, HDR, face) | binary | the kernel, by `msm_camera.h` and `msm_isp.h` ioctls |
| Sensor tuning | `libchromatix_<name>_<mode>.so` | binary | loaded by the daemon under the name the kernel driver reports |
| JPEG | `libmmjpeg.so`, `libgemini.so`, `libmercury.so`, `libmmstillomx.so`, `libimage-jpeg-*-omx-comp.so` | binary | kernel Gemini/Mercury nodes |

The HAL and `mm-camera-interface` are compiled against the running kernel's headers, so their
ABI follows the kernel. The daemon and `liboemcamera.so` are not: they must match the kernel they
were built for. Sensor-specific code in this generation is the kernel driver plus the chromatix
files. The daemon itself is not tied to one sensor: Xiaomi's driver chooses the chromatix name
from the module's OTP, and Xiaomi's Android 11 stack runs the Nexus 4's daemon with Xiaomi's
chromatix (**verified**: `s5k3h7.c` naming code; vendor commit `75821a3f6036` below).

### 2.2 Donors

**A. Xiaomi MI 2 / MI 2S / MI 2A, LineageOS 18.1 (xiaomi-classic-dev)**: the only public
MSM8960-generation HAL1 stack being worked on for Android 11, and the only public S5K3H7 tuning
of this generation.

- Device tree [xiaomi-classic-dev/android_device_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_device_xiaomi_msm8960-common)
  `lineage-18.1` `4aa7e9a04d7c8617f51c1493aa2745418dd5725e` (**verified**):
  - `camera/`: QCamera HAL1 source (`QCameraHAL.cpp`, `QCameraHWI*.cpp`, `QCameraStream.cpp`,
    `QualcommCamera2.cpp`, `QCameraParameters.cpp`) and `camera/mm-camera-interface/`; builds
    `camera.msm8960` and `libmmcamera_interface2`; `-DCAMERA_ION_HEAP_ID=ION_IOMMU_HEAP_ID`
    (heap IDs are build flags; the MSM8660 branch of the same file uses `ION_CAMERA_HEAP_ID`).
    History: imported by huangqiwu in 2013, "Update include for R" (2020), and 2026 commits by
    GuaiYiHu: HAL1 module metadata, facing and orientation, preview start-up recovery, media
    device discovery.
  - `msm8960-common.mk`: `android.hardware.camera.provider@2.4-impl`, `camera.device@1.0-impl`,
    `camera.msm8960`, `libmmcamera_interface2`, `Snap`.
  - `manifest.xml`: `android.hardware.camera.provider` `ICameraProvider` `legacy/0`.
  - `BoardConfigCommon.mk`: `USE_DEVICE_SPECIFIC_CAMERA`, `TARGET_NEEDS_PLATFORM_TEXT_RELOCATIONS`,
    `TARGET_PROCESS_SDK_VERSION_OVERRIDE` = 22 for `/system/bin/cameraserver`,
    `/system/bin/mediaserver` and `/system/vendor/bin/mm-qcamera-daemon`,
    `TARGET_SPECIFIC_CAMERA_PARAMETER_LIBRARY := camera_parameters_xiaomi_msm8960`,
    `BOARD_USES_LEGACY_MMAP`; kernel command line `androidboot.selinux=permissive`.
    `TARGET_HAS_LEGACY_CAMERA_HAL1` is not set.
  - `rootdir/etc/init.qcom.rc`: service `qcamerasvr` (`/vendor/bin/mm-qcamera-daemon`, user
    `camera`), started after the sensors service; `restart cameraserver` once the daemon runs,
    because the legacy provider probes the HAL only once.
  - `rootdir/etc/ueventd.qcom.rc`: `/dev/video*`, `/dev/v4l-subdev*`, `/dev/media*`,
    `/dev/msm_camera/*`, `/dev/gemini*`, `/dev/mercury0` to group `camera`.
  - `system_prop.mk`: `camera2.portability.force_api=1`.
- Common blobs [xiaomi-classic-dev/android_vendor_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_msm8960-common)
  `lineage-18.1` `7523123611c63fa8284a3787b18e007543568182`, under `proprietary/vendor/`:
  `bin/mm-qcamera-daemon`, `lib/liboemcamera.so`, `lib/libmmcamera_faceproc.so`,
  `libmmcamera_frameproc.so`, `libmmcamera_hdr_lib.so`, `libmmcamera_image_stab.so`,
  `libmmcamera_statsproc31.so`, `libmmcamera_wavelet_lib.so`, `libgemini.so`, `libmercury.so`,
  `libmmjpeg.so`, `libmmmpo.so`, `libmmmpod.so`, `libmmstillomx.so`,
  `libimage-jpeg-dec-omx-comp.so`, `libimage-jpeg-enc-omx-comp.so`, `libstlport.so`
  (**verified** file list). Provenance from the commit messages (**verified**):
  - `75821a3f6036` "Kang camera blobs from mako" (2019): daemon, `liboemcamera.so`,
    `libmmjpeg.so`, `libmercury.so` from the Nexus 4, and `liboemcamera.so` patched with `sed` to
    open `/dev/%s` instead of `/dev/msm_camera/%s`;
  - `7523123611c6` "Patch legacy camera blob" (2026): `liboemcamera.so` patched again to clear
    stale `pollfd` `revents` that blocked on an empty C2D pipe and timed out `STREAMON`, and to
    disable the DSPS `sensor1` client.
  The device tree pins these modified files by SHA-1 (`common-proprietary-files.txt`).
- S5K3H7 tuning (**verified** file lists):
  - MI 2 / MI 2S: [xiaomi-classic-dev/android_vendor_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_aries)
    `lineage-18.1` `2c203538fdf1406972140774af1f498f030bb192`, `proprietary/vendor/lib/`
    `libchromatix_s5k3h7_{preview,zsl,default_video,hfr_60fps,hfr_90fps,hfr_120fps}.so`
    (device tree [android_device_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_device_xiaomi_aries)
    `lineage-18.1` `33516d065e9b`);
  - MI 2A: [xiaomi-classic-dev/android_vendor_xiaomi_taurus](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_taurus)
    `mkq-mr1` (MoKee, Android 10) `d52efa1031f2237b31997f4985d9ad1d4301553f`,
    `libchromatix_s5k3h7a_*` (same six modes), with `imx175`, `imx175l`, `imx132` (device tree
    [android_device_xiaomi_taurus](https://github.com/xiaomi-classic-dev/android_device_xiaomi_taurus)
    `mkq-mr1` `cc80ccba0f05`). No `lineage-18.1` branch exists for taurus.
- Kernel of this stack: [xiaomi-classic-dev/android_kernel_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_kernel_xiaomi_aries)
  `lineage-18.1` `65715e5f62d6` (Linux 3.4.113; camera history from Google's
  `android-msm-mako-3.4` line and CAF; 2026 fixes "Harden stream teardown and recovery",
  "Release vb2 buffers before mctl teardown").
- Status: the 2026 commits show preview being made to work on Android 11. That stills and video
  work end to end is **unknown** here.
- [TheMuppets/proprietary_vendor_xiaomi](https://github.com/TheMuppets/proprietary_vendor_xiaomi)
  is blocked (HTTP 451, a 2019 DMCA notice by SenseTime), so the xiaomi-classic-dev and MoKee
  repositories are the public copies.

**B. Motorola Moto X 2013 / Droid Ultra (MSM8960DT)**: the closest kernel ABI, no OV8835 tuning.

- Blobs: [TheMuppets/proprietary_vendor_motorola](https://github.com/TheMuppets/proprietary_vendor_motorola)
  `cm-14.1` `a4cfd5bd2147cba254e986d109063ec712070a99`, `msm8960dt-common/proprietary/`
  (last updated in `68f3b1c54204`, package `VZW_XT1060_5.1_LPA23.12-39.7`): `bin/mm-qcamera-daemon`,
  `lib/hw/camera.vendor.msm8960.so`, `lib/liboemcamera.so`, `lib/libmmcamera_interface.so`,
  `libmmcamera_3a_bayer.so`, `libmmcamera_3a_legacy.so`, `libmmcamera_frameproc.so`,
  `libmmcamera_hdr_lib.so`, `libmmcamera_image_stab.so`, `libmmcamera_imx091.so`,
  `libmmcamera_plugin.so`, `libmmcamera_statsproc31.so`, `libmmcamera_tintless_algo.so`,
  `libmmcamera_tintless_wrapper.so`, `libmmcamera_wavelet_lib.so`, `libmotcameracalibration.so`,
  the JPEG libraries, and chromatix for `ais_ov10820`, `qc3a_ov10820`, `ais_s5k5b3g`,
  `qc3a_s5k5b3g`, `ov8820`, `ov8825`, `imx074`, `imx091`, `imx135`, `mt9e013`, `ov2720`,
  `ov5647`, `ov9726`, `s5k3l1yx`, `s5k4e1` (**verified** file list).
- The Moto X 2013's rear sensor is the OV10820 (driver `ov10820_v4l2.c` with a DW9735 actuator
  in `board-mmi-camera.c`, tuning `*_ov10820_*`); its front sensor is the S5K5B3G (**verified**
  in code and file lists; the phone mapping is **inferred** from them). No Motorola blob set on
  any branch checked (`cm-10.2`, `cm-11.0`, `cm-14.1`; `msm8960-common`, `msm8960dt-common`,
  `msm8960_jbbl-common`, `ghost`, `obake`, `xt907`, `xt925`, `xt926`, `xt897`, `mb886`) has an
  OV8835 chromatix. The nearest stand-in is `libchromatix_ov8820_*` (OV8820, rear sensor of
  Motorola's 2012 MSM8960 phones); OV8820 and OV8835 are related OmniVision 8 MP parts, but the
  tuning will not fit the Classic's module (**inferred**).
- Device tree: [LineageOS/android_device_motorola_msm8960dt-common](https://github.com/LineageOS/android_device_motorola_msm8960dt-common)
  `cm-13.0` `d3f86be37fa0` (last branch, Android 6.0): `camera/CameraWrapper.cpp`
  (CyanogenMod 2014, wraps `camera.vendor.msm8960`, sets parameter fixups such as video
  stabilisation off), `libshims/`, `sepolicy/mm-qcamerad.te`. No LineageOS 15+ branch.

**C. Sony Xperia SP (huashan, MSM8960T), LineageOS 18.1**: exact kernel ABI, unusable sensor
stack.

- [LineageOS/android_device_sony_huashan](https://github.com/LineageOS/android_device_sony_huashan)
  `lineage-18.1` `ecddb29fe76493132205023890ca23e9d5e780f0` (**verified**):
  `board/camera.mk` sets `TARGET_HAS_LEGACY_CAMERA_HAL1`, `TARGET_PROVIDES_CAMERA_HAL`,
  `USE_DEVICE_SPECIFIC_CAMERA`, `TARGET_USES_MEDIA_EXTENSIONS`, `MALLOC_SVELTE_FOR_LIBC32`;
  `camera/CameraWrapper.cpp` builds `camera.qcom` over Sony's `camera.vendor.qcom.so`;
  `product/camera.mk` adds `Snap`, the shims and `camera2.portability.force_api=1`;
  `product/qcom-camera.mk` adds `android.hardware.camera.provider@2.4-impl`.
- Blobs (`proprietary-files-sony.txt`): `lib/hw/camera.vendor.qcom.so`, `libcald_client.so`,
  `libcald_hal.so`, `libcald_imageutil.so`, `libcald_pal.so`, `libcald_server.so`,
  `libcald_util.so`, `libcamera_clientsemc.so`, `libcameralight.so`, `libmmcamera_3a_legacy.so`,
  `libmmcamera_faceproc.so`, `libmmcamera_frameproc.so`, `libmmcamera_plugin.so`,
  `libmmcamera_statsproc31.so`, `liboemcamera.so`, and module files `vendor/camera/*.dat`
  (`SOI08BS2_IMX134.dat`, `SMC08BS2_IMX134.dat` ...). There is no `mm-qcamera-daemon`: Sony's
  `cald` drives the sensor through `sony_camera_v4l2` and Sony's raw I2C commands 60-62, with
  register settings and tuning in the `.dat` files (**inferred** from the file list and the
  kernel header). A `.dat` for an S5K3H7 or OV8835 module would mean reverse-engineering
  Sony's format, so this stack is not a donor. It is the precedent for running a KitKat-era
  binary HAL on Android 11.
- Kernel: `LineageOS/android_kernel_sony_msm8960t` `lineage-18.1`, camera headers identical to
  the base (section 1.1).

**D. Google Nexus 4 (mako, APQ8064)**: origin of the Xiaomi daemon. Its kernel line
([LineageOS/android_kernel_lge_mako](https://github.com/LineageOS/android_kernel_lge_mako)
`lineage-15.1` `f8d7bda4a1f0`, KitKat-era header) differs from the base as much as Xiaomi's does
(section 2.4). Which mako release the Xiaomi files come from is **unknown**: the commit does not
say, and the HAL source they pair with matches AOSP `android-4.2.2_r1` (**inferred**).

**Other generations, not usable**: OV8835 tuning exists for the Amazon Kindle Fire HDX
([LineageOS/android_device_amazon_thor](https://github.com/LineageOS/android_device_amazon_thor)
`cm-14.1` `8c9a732d395c`, MSM8974, `camera_v2`) and the ZTE `draconis` (MSM8226, `camera_v2`,
[RepoBackups/device_zte_draconis](https://github.com/RepoBackups/device_zte_draconis) `72cc7cbe87c6`).
S5K3H7 tuning exists for MSM8939, MSM8998 and later phones (Xiaomi Redmi 3, Oppo MSM8939, Razer
Phone 2). These are the `mm-camera2` / `camera_v2` generation, with a different kernel interface
and chromatix format. The ZTE MSM8930 phones whose kernels carry an OV8835 driver (Source N9511,
Warp 4G N9510, Max N9520) are the same generation as the base. Their stock firmware would hold an
OV8835 chromatix, but no public repository with those files was found (**unknown**).

### 2.3 Which pieces are open

| Piece | Open? | Where |
|---|---|---|
| HAL1 (`QCameraHWI`, `QualcommCamera2`, `QCameraParameters`) | yes, BSD | AOSP `platform/hardware/qcom/camera` `android-4.2.2_r1`; Xiaomi device tree `camera/` (ported to Android 11) |
| `mm-camera-interface` (`libmmcamera_interface2`) | yes, BSD | same |
| Camera provider 2.4 legacy, `camera.device@1.0-impl`, cameraserver HAL1 device | yes | LineageOS 18.1 / AOSP |
| CameraWrapper (parameter fixups) | yes, Apache-2.0 (CyanogenMod / LineageOS) | huashan, Motorola msm8960dt-common |
| Shims | yes, Apache-2.0 | huashan `libshims/`, Xiaomi `libshims/` |
| `mm-qcamera-daemon`, `liboemcamera.so`, `libmmcamera_*`, `libchromatix_*`, JPEG libraries | no | vendor blobs, local build input only |
| Vendor HAL (`camera.vendor.msm8960.so`, `camera.vendor.qcom.so`) | no | vendor blobs |
| Kernel sensor, actuator, VFE, CSI drivers | yes, GPL-2.0 | the kernel trees above |

### 2.4 Kernel ABI: base against the donors

Method (**verified**, reproducible): `include/media/msm_camera.h` and `include/media/msm_isp.h`
of each kernel were compiled with `clang --target=armv7a-linux-gnueabi`. Every object-like macro
and enumerator was evaluated, and every `struct` defined in the header was measured with
`sizeof`. The few outside types (`v4l2_event`, `v4l2_control`, `v4l2_queryctrl`, the ION
structures, `timeval`, `timespec`) used the same stub definitions for every kernel, so they cancel
out. Field offsets were not compared, so a reordering that keeps a size would not show. For
Motorola a full text diff was read as well.

| Donor kernel | ioctl numbers | Structure sizes | Other constants |
|---|---|---|---|
| Sony huashan production (`android_kernel_sony_msm8960t` `lineage-18.1`) | identical (headers byte-identical) | identical | identical |
| ZTE Warp 4G, Android 4.4.2 (`superr/android_kernel_n9510_n9520`) | identical | identical | only `CFG_MAX` (59 against 63: Sony's commands 59-62) |
| Motorola msm8960dt-common `cm-14.1` | identical, all of them (`MSM_CAM_IOCTL_*`, `MSM_CAM_V4L2_IOCTL_*`, `VIDIOC_MSM_*`) | identical, except `msm_actuator_cfg_data` 56 against 76 bytes (Motorola adds `lens_mode`, `cur_lens_pos` and an 8-entry I2C table to the union) | sensor commands from 57 up: Motorola `CFG_GET_MODULE_INFO` 57, `CFG_SET_LENS_MODE` 58, `CFG_GET_CUR_LENS_POS` 59, `CFG_DIRECT_I2C_WRITE` 60, `CFG_DIRECT_I2C_READ` 61, `CFG_HDR_UPDATE` 62, `CFG_SET_STROBE` 63, `CFG_ACTUAOTOR_REG_INIT` 64, `CFG_GET_SNAPSHOTDATA` 65, gamma/sharpening/lens shading/target exposure 66-69; base `CFG_HDR_UPDATE` 57, `CFG_ACTUAOTOR_REG_INIT` 58, Sony 59-62. `sensor_cfg_data` stays 528 bytes in both. `msm_isp.h`: Motorola adds `VFE_CMD_STATS_BG_CFG`/`BF_CFG`/`BHIST_CFG` 167-169 (Bayer statistics, used only when the VFE version reports them, **inferred** from `msm_vfe32.c`) |
| Xiaomi `android_kernel_xiaomi_aries` `lineage-18.1` (runs the Nexus 4 daemon) | `MSM_CAM_IOCTL_V4L2_EVT_NOTIFY` (base `_IOW`, 144 bytes; Xiaomi `_IOR`, 4), `MSM_CAM_V4L2_IOCTL_GET_CAMERA_INFO`/`GET_CONFIG_INFO`/`GET_MCTL_INFO`/`CTRL_CMD_DONE`/`GET_EVENT_PAYLOAD` (size field 16 against 4, so different numbers). The base adds many ioctls Xiaomi lacks (AXI, CSIPHY/CSID I/O, VPE, CPP) | `msm_camera_v4l2_ioctl_t` 16/4, `sensor_output_info_t` 8/24, `msm_stats_buf` 92/88, `msm_pp_frame` 228/224, `msm_isp_event_ctrl` 244/240, `msm_cam_evt_divert_frame` 240/236, `msm_eeprom_cfg_data` 48/40, `msm_camera_eeprom_info_t` 40/32 | `MSM_V4L2_EXT_CAPTURE_MODE_RAW`/`RDI`/`RDI1`/`RDI2` 7-10 against 5-8, `CFG_HDR_UPDATE` 57/47, `MSM_STATS_TYPE_MAX` 12/11, `STAT_MAX` 11/8, `INTF_MAX` 5/6, `RDI_2` 16/32, `MSM_PMEM_MAX` 23/20 |
| LineageOS mako `lineage-15.1` | as Xiaomi plus `VIDIOC_MSM_VFE_INIT`/`RELEASE` renumbered | as Xiaomi, plus `sensor_cfg_data` 528/936, `msm_camsensor_info` 68/100, `exp_gain_cfg` 16/8, `sensor_calib_data` 16/920 | capture modes shifted, including the statistics modes |

What this means:

- A daemon built for the base's ABI exists: Motorola's 5.1 daemon for the Moto X 2013 (CyanogenMod
  shipped it with the `cm-14.1` kernel whose header was compared, **inferred** from the
  repositories), and ZTE's for MSM8930 (not public). The remaining differences sit in the kernel,
  which this project builds: give the base Motorola's numbers for commands 57-69 (only Sony's
  `cald` uses Sony's 59-62) and Motorola's `msm_actuator_cfg_data`. Without that, Motorola's
  command 57 (`CFG_GET_MODULE_INFO`) would reach the base's `CFG_HDR_UPDATE` handler.
- The Xiaomi / Nexus 4 daemon does not match the base. The only realistic way to use it is to
  bring the base's `drivers/media/video/msm` and the two headers to the Xiaomi kernel's state
  (same Linux 3.4, same SoC family). That is mechanical but large, and it touches the camera
  server, mctl, VFE and statistics code. A user-space translation layer cannot do it, because
  the daemon makes the ioctls itself.
- Mixing is **unknown**: a Motorola daemon with Xiaomi's S5K3H7 chromatix, or the Xiaomi daemon
  with Motorola's OV8820 chromatix, depends on the chromatix format version each
  `liboemcamera.so` expects. The open HAL1 with a non-JB 4.2 daemon depends on the control
  command enumerations in `QCamera_Intf.h` matching. Both can be checked offline before
  anything is built: compare the chromatix version field and the `QCamera_Intf.h` enumerations
  against strings and tables in the binaries.

### 2.5 Android 11 integration: what the precedents do and why

| Item | Xiaomi msm8960-common (open HAL1) | Sony huashan (vendor HAL) | Why |
|---|---|---|---|
| Provider | `android.hardware.camera.provider@2.4-impl` `legacy/0`, `camera.device@1.0-impl` | `android.hardware.camera.provider@2.4-impl` | Android 11 reaches HAL1 modules only through the legacy provider |
| Camera service | cameraserver; daemon start triggers `restart cameraserver` | `TARGET_HAS_LEGACY_CAMERA_HAL1`: LineageOS's `camera_in_mediaserver_defaults` builds the camera service into mediaserver, overrides `cameraserver` and adds `-DNO_CAMERA_SERVER` (**verified** in `vendor/lineage/build/soong/Android.bp`, `lineage-18.1`) | Sony's HAL expects to live in mediaserver; Xiaomi's open HAL does not |
| Old-binary concessions | `TARGET_PROCESS_SDK_VERSION_OVERRIDE` 22 for cameraserver, mediaserver and the daemon; `TARGET_NEEDS_PLATFORM_TEXT_RELOCATIONS` (both LineageOS 18.1 switches, **verified** in `config/BoardConfigSoong.mk`) | `TARGET_LD_SHIM_LIBS`: `libshim_camera` for `camera.vendor.qcom.so`, `libshim_cald` for `libcald_pal.so`, `libshim_unwind` for mediaserver | 2012-2013 blobs need text relocations and pre-API-23 linker behaviour, and call platform symbols Android 11 removed |
| Shims (huashan) | | `checkCallingPermission` forced true for camera permissions; `SurfaceComposerClient::getBuiltInDisplay` mapped to `getInternalDisplayToken`; old `GraphicBuffer`, `GraphicBufferAllocator`, `GraphicBufferMapper`, `Looper`, `VectorImpl`, `Parcel` symbols; `SensorManager` for `cald` | each replaces a symbol the KitKat-era binary imports |
| Wrapper | none: the HAL is source | `camera.qcom` (CameraWrapper.cpp, CyanogenMod 2012-2016): maps Sony keys (`sony-iso`, `sony-is`, `sony-vs`, `sony-video-hdr`, `sony-ae-mode`) to standard ones, sets the preferred video preview size | apps only know AOSP parameter keys |
| Binary patches | `liboemcamera.so`: device path, `pollfd` clearing, DSPS `sensor1` off | none | the donor's daemon assumed another kernel and a DSPS sensor hub |
| SELinux | permissive on the command line | `device/qcom/sepolicy-legacy` plus device policy | |

For the Classic: the Xiaomi route needs no HAL shims (the HAL is source), but needs the kernel
ABI alignment and `liboemcamera.so` as Xiaomi patched it. The Motorola route keeps the kernel ABI
but needs a wrapper and huashan-style shims for Motorola's 5.1 binary HAL; which symbols it
imports is **unknown** until the binary's dynamic symbol table is read.

## 3. Front camera: MT9D015

- Raw Bayer, not YUV: the onsemi datasheet (rev. M, 2015, as indexed by
  [jiepei.com](https://pdf.jiepei.com/mt9d015-33499747.html)) gives an RGB Bayer colour filter,
  single-lane MIPI, RAW10 frame rates, 6-27 MHz input clock, 2.4-2.9 V analogue (2.8 V nominal)
  and 1.7-1.9 V digital supply. HTC's driver programs `CSI_10BIT` on one lane and calls itself a
  Bayer driver (**verified**). Its on-chip defect correction and lens shading are not an image
  processor: the sensor sends raw frames.
- The supplies match the Classic's front camera table: L16 (2.825 V) for analogue, the TLMM 22
  1.8 V switch for digital, no L12 (**inferred**).
- Option C (YUV pass-through, no Qualcomm 3A) is therefore not available for the front camera.
  What remains: (a) the same option A stack as the rear, with a new `msm_sensor` driver and a
  stand-in front chromatix from the donor (colour will be off); or (b) option B, raw frames
  through the VFE's RDI path with demosaicing and exposure in software. At 1600x1200 on one lane
  this is the lightest raw case the phone has, and a good first target for option B.

## 4. Camera app

- Snap: [LineageOS/android_packages_apps_Snap](https://github.com/LineageOS/android_packages_apps_Snap)
  `lineage-18.1` `df790318398b9ba2278389edf54fbf5ac182b025`, package `org.codeaurora.snapcam`,
  `minSdkVersion` 23, privileged `system_ext` app, `LOCAL_OVERRIDES_PACKAGES := Camera2`. The
  LineageOS 18.1 manifest carries both `packages/apps/Snap` and `packages/apps/Camera2` (LineageOS
  fork). `vendor/lineage` adds neither by default, so devices choose (**verified**).
- Huashan's `product/camera.mk` and Xiaomi's `msm8960-common.mk` both add `Snap`, and both set
  `camera2.portability.force_api=1`, which makes the camera portability layer use API1 on these
  HAL1 devices (**verified** settings; the effect is **inferred** from the property name).
- Recommendation: ship Snap, with `camera2.portability.force_api=1`. AOSP Camera2 should work
  over the same HAL1 path, but no HAL1 precedent ships it on 18.1.

## 5. Plan

Common first steps, before any donor matters (camera.md section 4): torch, state check, guarded
sensor identification (upstream patch 0121 tells S5K3H7 from OV8835), then the board camera
block (clocks, footswitch, rails, GSBI4, interrupts, contiguous memory with its own ION heap ID),
the sensor driver, and raw frames through RDI at a LOW-corner clock. Then:

**If the sensor is the S5K3H7** (Xiaomi route):

1. Port `s5k3h7.c` from xiaomi-classic-dev `lineage-18.1` onto the base API; BB10's power
   sequence; 8-bit address 0x20; PLL for 16 MHz; fixed name `s5k3h7a` or `s5k3h7` (which
   Xiaomi module's tuning comes closer is **unknown**; try both).
2. DRV201 through the generic actuator with a kernel-side table (section 1.2).
3. Bring the base's camera subsystem to the Xiaomi kernel's `msm_camera.h`/`msm_isp.h` ABI (or
   move the Xiaomi tree's `drivers/media/video/msm` across), keeping the Classic's board code.
4. Android: take the open HAL1 and configuration from the Xiaomi `lineage-18.1` device tree;
   daemon, `liboemcamera.so` (Xiaomi-patched), JPEG libraries and `libchromatix_s5k3h7*` as
   `local/` build inputs only; Snap.

**If the sensor is the OV8835** (Motorola route):

1. Port `ov8835_v4l2.c` from Motorola (drops into the base's framework), with the ZTE driver's
   ID check (0x300A = 0x8830); BB10's power sequence; address 0x20; PLL for 16 MHz.
2. Kernel compatibility with the Motorola daemon: Motorola's sensor command numbers 57-69 and
   actuator command structure; DRV201 table as above.
3. Android: Motorola `msm8960dt-common` daemon, `liboemcamera.so`, `libmmcamera_*`, JPEG
   libraries and `camera.vendor.msm8960.so` as local inputs; a CameraWrapper (CyanogenMod
   msm8960dt-common pattern) and shims found from the HAL's imports (huashan pattern); stand-in
   tuning `libchromatix_ov8820_*` under the name the driver reports; Snap.
4. Look for better tuning: ZTE MSM8930 stock firmware (OV8835, same generation), or BB10's own
   camera libraries if they turn out to contain Qualcomm chromatix data for the Classic's module
   (**unknown**; nobody has looked).

**Front MT9D015, either case**: a new `msm_sensor` driver from HTC's register tables (1 lane,
RAW10, ID 0x1501); option A with a stand-in chromatix, or option B through RDI.

## 6. Risks specific to these sources

- **ABI** (main risk): binary daemons cannot be adapted, only the kernel can. A daemon on a
  mismatched kernel fails at its first ioctl, or worse, passes structures of the wrong size.
  Compare headers as in section 2.4 before trying any donor.
- **Tuning**: no public OV8835 or MT9D015 chromatix of this generation exists; the S5K3H7 tuning
  belongs to Xiaomi's modules and lenses. Colour, lens shading and focus will be wrong to some
  degree.
- **Chromatix and HAL pairing**: mixing files from different vendors or releases is unproven.
- **Actuator**: the daemon's actuator table selection by `cam_name` has to be met by a kernel
  substitute for the DRV201.
- **Memory**: the HAL uses IOMMU heap IDs by default, and the fork has `ION_CAMERA_HEAP_ID` taken
  for display scan-out.
- **Licences**: every blob above is redistributable by nobody here. They stay under `local/`,
  as in camera.md section 3.2. The kernel drivers (GPL-2.0) and the HAL1 source (BSD) can be
  used in published code, with their notices kept and their authors credited.

## Sources and credits

Kernel sources (GPL-2.0):

- LineageOS, Sony Mobile and the Linux Foundation / Code Aurora Forum:
  [LineageOS/android_kernel_sony_msm8x60](https://github.com/LineageOS/android_kernel_sony_msm8x60)
  `e52cfeafb72d86941552af50afeb21407fb96778` (the base) and
  [LineageOS/android_kernel_sony_msm8960t](https://github.com/LineageOS/android_kernel_sony_msm8960t)
  `93319b1e5aa343ec1c1aabcb028c5e88c7df7c01`.
- Xiaomi (MiCode), huangqiwu, GuaiYiHu and xiaomi-classic-dev:
  [xiaomi-classic-dev/android_kernel_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_kernel_xiaomi_aries)
  `65715e5f62d652decf56fb81c9a58cd172993e61`;
  [MiCode/mi2_kernel](https://github.com/MiCode/mi2_kernel) `562eeb94300806df79ad0f0be02902e823bb7ae4`;
  MoKee: [MoKee/android_kernel_xiaomi_aries](https://github.com/MoKee/android_kernel_xiaomi_aries)
  `2df7ffbaeab9d35e1354b4946573f1829e1cc5ee`; M1cha:
  [M1cha/android_kernel_xiaomi_aries](https://github.com/M1cha/android_kernel_xiaomi_aries).
- Motorola Mobility, dhacker29, CyanogenMod and LineageOS:
  [LineageOS/android_kernel_motorola_msm8960dt-common](https://github.com/LineageOS/android_kernel_motorola_msm8960dt-common)
  `d6b57b709b15144836925093213b47635f93baf2` (OV8835 driver from commit `4033f359db96`);
  [CyanogenMod/android_kernel_motorola_ghost](https://github.com/CyanogenMod/android_kernel_motorola_ghost)
  `4f8752581c2a1449d36ae5432e6642b331545187`.
- ZTE, via [zte8930/msm8930](https://github.com/zte8930/msm8930)
  `86fa106ff8b2822b8927b77881f3b6969b117430`,
  [stedman420/android_kernel_zte_hera](https://github.com/stedman420/android_kernel_zte_hera)
  `c3158ae2f70533833f645eb81052d592f12f11a6` and superr:
  [superr/android_kernel_n9510_n9520](https://github.com/superr/android_kernel_n9510_n9520)
  `13044b1933555150499bdaa6c7fedebd65e2f886`.
- HTC and CyanogenMod:
  [CyanogenMod/android_kernel_htc_msm8660](https://github.com/CyanogenMod/android_kernel_htc_msm8660)
  `32e3500e7b4c33510f202123afb0bb8f74ce9434`. Huawei and CyanogenMod:
  [CyanogenMod/android_kernel_huawei_msm8226](https://github.com/CyanogenMod/android_kernel_huawei_msm8226)
  `b500e677867c8fd5f357c26da3eda8576f0a0784`.
- Google and LG: [LineageOS/android_kernel_lge_mako](https://github.com/LineageOS/android_kernel_lge_mako)
  `f8d7bda4a1f09606287fe1f709f370fe4069cbbb`.
- Intel: DRV201 driver in Linux tag v4.14,
  [drivers/staging/media/atomisp/i2c/imx/drv201.c](https://github.com/torvalds/linux/blob/v4.14/drivers/staging/media/atomisp/i2c/imx/drv201.c).
  NVIDIA: [CyanogenMod/android_kernel_htc_flounder](https://github.com/CyanogenMod/android_kernel_htc_flounder)
  `88c5eacfff34874e543d583a8614cc88d76596e5`, `drivers/media/platform/tegra/drv201.c`.

Android sources and file lists:

- GuaiYiHu and xiaomi-classic-dev:
  [android_device_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_device_xiaomi_msm8960-common)
  `4aa7e9a04d7c8617f51c1493aa2745418dd5725e`,
  [android_vendor_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_msm8960-common)
  `7523123611c63fa8284a3787b18e007543568182` (commits `75821a3f6036`, `7523123611c6`),
  [android_device_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_device_xiaomi_aries)
  `33516d065e9b2238260966b2388c876e6ce3e534`,
  [android_vendor_xiaomi_aries](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_aries)
  `2c203538fdf1406972140774af1f498f030bb192`,
  [android_device_xiaomi_taurus](https://github.com/xiaomi-classic-dev/android_device_xiaomi_taurus)
  `cc80ccba0f05f9af6b27485e4b3afec6a53d3cf7`,
  [android_vendor_xiaomi_taurus](https://github.com/xiaomi-classic-dev/android_vendor_xiaomi_taurus)
  `d52efa1031f2237b31997f4985d9ad1d4301553f`.
- TheMuppets: [proprietary_vendor_motorola](https://github.com/TheMuppets/proprietary_vendor_motorola)
  `a4cfd5bd2147cba254e986d109063ec712070a99` (`msm8960dt-common`, update `68f3b1c54204`);
  [proprietary_vendor_xiaomi](https://github.com/TheMuppets/proprietary_vendor_xiaomi)
  (blocked, HTTP 451).
- CyanogenMod and LineageOS:
  [android_device_motorola_msm8960dt-common](https://github.com/LineageOS/android_device_motorola_msm8960dt-common)
  `d3f86be37fa0f055062dbcc08b4e623ca815dc57`;
  [android_device_sony_huashan](https://github.com/LineageOS/android_device_sony_huashan)
  `ecddb29fe76493132205023890ca23e9d5e780f0`;
  [android_vendor_lineage](https://github.com/LineageOS/android_vendor_lineage) `lineage-18.1`
  (`config/BoardConfigSoong.mk`, `build/soong/Android.bp`);
  [android](https://github.com/LineageOS/android) `lineage-18.1` manifest;
  [android_packages_apps_Snap](https://github.com/LineageOS/android_packages_apps_Snap)
  `df790318398b9ba2278389edf54fbf5ac182b025`;
  [android_hardware_qcom_camera](https://github.com/LineageOS/android_hardware_qcom_camera)
  (branches checked: no MSM8960 HAL).
- AOSP and Qualcomm: [platform/hardware/qcom/camera](https://android.googlesource.com/platform/hardware/qcom/camera/)
  at `android-4.2.2_r1` (MSM8960 HAL1, BSD), `android-4.4.4_r1` and `android11-release`.
- Other generations, checked and set aside:
  [LineageOS/android_device_amazon_thor](https://github.com/LineageOS/android_device_amazon_thor)
  `8c9a732d395cfa3aae5af6f2bc1ca3a2bce29766`;
  [RepoBackups/device_zte_draconis](https://github.com/RepoBackups/device_zte_draconis)
  `72cc7cbe87c6a8408d4d72950b07c33205a7b27f`.

Data sheets and specifications:

- onsemi (formerly Aptina), MT9D015 data sheet rev. M (2015), as indexed by
  [jiepei.com](https://pdf.jiepei.com/mt9d015-33499747.html).
- Xiaomi MI 2A specifications: [GSMArena](https://m.gsmarena.com/xiaomi_mi_2a-5646.php),
  [Wikipedia](https://en.wikipedia.org/wiki/Xiaomi_Mi_2A) (MSM8960T, 8 MP rear, 2 MP front).

This fork:

- meowingwhitey and the bb2droid authors upstream: the BB10 camera finder and the sensor IDs,
  addresses and power sequences of upstream patch 0121 (this fork's
  `kernel/msm8960/patches/0121-*.patch`), which this page compares the drivers against.
