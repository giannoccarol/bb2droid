<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# `Q20_CAMERA_HAL := donor`: the Motorola HAL1 camera stack on Android 11

A dev-flavour-only camera for the rear OV8835. It runs Qualcomm's HAL1 with the `mm-qcamera-daemon`, 3A, JPEG
and tuning libraries of the Motorola Moto X 2013 (MSM8960DT, Android 5.1). Its kernel camera ABI is the one the
test kernel's camera stack speaks (kernel patches 0132-0139). The Motorola files are **never in this repository**
or in an image the project publishes: `fetch-donor.sh` downloads them at build time from a pinned commit and
checks each one. The standard flavour refuses `donor` (`flavours.json` fixes `Q20_CAMERA_HAL=camera`, `donor.mk`
stops the build, and the donor files are in its `forbidden_files` and in `not_for_publication`).

State on 2026-12-09: written and checked on the computer only (host test, compile checks against the LineageOS
18.1 headers). Not built, not run on a phone. The fork left this path on 2026-12-10 for upstream's open driver and
HAL (`../v4l2/`), which both flavours carry since 2026-12-24.

## Use

```sh
# once, in the LineageOS 18.1 source tree, after install-device-tree.sh (from the source root)
sh device/blackberry/classic/camera/donor/fetch-donor.sh vendor/blackberry/q20/proprietary-camera
# then a dev build with
export BB2DROID_FLAVOUR=dev Q20_CAMERA_HAL=donor
```

The phone needs a test kernel with `q20_cam=stack` and the ION gralloc (`androidboot.q20.gfx=adreno`, as in the
boot configurations, or `sw-ion`).

## Files

| File | What |
|---|---|
| `fetch-donor.sh` | the 39 files from TheMuppets at `a4cfd5bd2147`, sha256 of each; patches `libmmcamera_frameproc.so` (0x8a42 and 0x8e82: 0x80 to 0x98, the `GraphicBuffer` allocation) and checks the result against a second sha256; `--verify` for the build. Says why each file is needed and why six are left out |
| `donor.mk` | product side, included by `device.mk`: refusals, packages, the copies, the OV8820 chromatix under the `ov8835` names, init, features, media profiles |
| `BoardConfigDonor.mk` | board side, included by `BoardConfig.mk`: passthrough provider fragment, properties, SELinux dirs, target SDK 22 for `/system/bin/cameraserver` and `/vendor/bin/mm-qcamera-daemon` (text relocations), the two `TARGET_LD_SHIM_LIBS` entries |
| `CameraWrapper.cpp` | `camera.msm8960` (`ro.hardware.camera=msm8960`): wraps `camera.vendor.msm8960.so` and forces video stabilisation off. It also carries the torch of `../torch.c`: module API 2.4, every camera device API 1.0, flash modes `off,torch` |
| `qc-opt.c` | `libqc-opt`: `perf_lock_acq` / `perf_lock_rel` returning 0, in place of Qualcomm's perf lock client |
| `shim_sensorlistener.cpp` | for `libmot_sensorlistener.so`: the old `Singleton<SensorManager>` statics (instance preset from `getInstanceForPackage`), default constructor, `createEventQueue()` |
| `shim_graphicbuffer.cpp` | for `libmmcamera_frameproc.so`: the old `GraphicBuffer(w, h, format, usage)` and `lock(usage, vaddr)` |
| `init.q20.camera-donor.rc` | camera nodes `system:camera 0660` and the `/dev/msm_camera/config0` link. The daemon starts after the boot when `/dev/video100` exists, and `cameraserver` restarts when it runs |
| `sepolicy/` | rules for `mm-qcamerad`, `cameraserver` and `vendor_init`, ahead of an enforcing policy (the phone runs permissive) |
| `manifest_camera_donor.xml`, `camera-donor.prop`, `media_profiles_V1_0.xml` | passthrough `legacy/0`; `ro.hardware.camera=msm8960`, `camera2.portability.force_api=1`, `persist.camera.wavelet.enable=0`; camcorder profiles up to 720x480 |

Outside this folder: `../Android.bp` exports the torch sources (`q20_torch_srcs`, `q20_torch_headers`).
`gralloc-ion/` sends buffers with `GRALLOC_USAGE_HW_CAMERA_WRITE` or the qcom IOMMU or MM heap bits (the HAL uses
0xc0020000) to ION heap 25, the camera carve-out, and lays out the camera's YUV formats as the msm8960 HAL does.

## What is left

- On the phone: the whole chain. Watch for the HAL's import of the gralloc fd, the `/data/cam_socket0` mode
  (umask of the daemon), the sensor service wait of the shim, and whether `statsproc31` takes `3a_bayer` or
  `3a_legacy`.
- Video recording: the HAL passes recording frames as metadata type 1 (`kMetadataBufferTypeGrallocSource`). Android
  11's `camera.device@1.0-impl` rewrites only type 3, so recording will need more work. Preview and stills are not
  affected.
- `lock_ycbcr` is not implemented in `gralloc.q20ion`. Flexible YUV for CPU readers (`ImageReader` through the
  camera2 legacy shim) will fail; Snap uses API 1.
- Not shipped on purpose: `libC2D2.so` (the daemon dlopen()s it only for C2D post-processing; the kernel has no
  z180), face detection (`libVdlFaceDetection.so`, its data at `/system/lib`), Gemini and Mercury JPEG hardware
  (not in the kernel configuration; `libmmjpeg` has a software encoder).
- The camera nodes get their owner from the init script, not from ueventd: until 2026-12-09 the ueventd rules of
  this tree were installed at `/vendor/etc/ueventd.rc`, which Android 11 does not read (it reads
  `/vendor/ueventd.rc`). The path is fixed since then, and the camera nodes stay in the init script.
- The front MT9D015 has no kernel driver yet. Only `android.hardware.camera`, `.any`, `.autofocus` and `.flash`
  are declared.

## Sources and credits

The Motorola files belong to Motorola Mobility and Qualcomm. They are fetched from TheMuppets' public copy and
never redistributed. The open pieces here were adapted from:

| Used for | Repository | Path | Commit |
|---|---|---|---|
| wrapper structure on 18.1, the sensor-service wait; passthrough manifest; `Snap` + `force_api`; camera node rules; old-API shims (approach) | [LineageOS/android_device_sony_huashan](https://github.com/LineageOS/android_device_sony_huashan) | camera/CameraWrapper.cpp, camera/Android.mk, board/camera.mk, board/shim.mk, product/camera.mk, product/qcom-camera.mk, manifest.xml, rootdir/ueventd.qcom.rc, libshims/gui/SensorManager.cpp, libshims/ui/GraphicBuffer.cpp, sepolicy/mediaserver.te, sepolicy/file_contexts | `ecddb29fe76493132205023890ca23e9d5e780f0` (lineage-18.1) |
| daemon user and groups, `restart cameraserver`; camera node rules; SDK overrides; provider and `camera.device@1.0-impl`; passthrough manifest; `force_api` | [xiaomi-classic-dev/android_device_xiaomi_msm8960-common](https://github.com/xiaomi-classic-dev/android_device_xiaomi_msm8960-common) | rootdir/etc/init.qcom.rc, rootdir/etc/ueventd.qcom.rc, BoardConfigCommon.mk, msm8960-common.mk, manifest.xml, system_prop.mk | `4aa7e9a04d7c8617f51c1493aa2745418dd5725e` (lineage-18.1) |
| Motorola parameter fix-up (video stabilisation off), direct callbacks; daemon user and groups; node rules; `execmod` for the daemon; shim list; the file list of the donor set | [LineageOS/android_device_motorola_msm8960dt-common](https://github.com/LineageOS/android_device_motorola_msm8960dt-common) | camera/CameraWrapper.cpp, camera/Android.mk, rootdir/etc/init.qcom.rc, rootdir/etc/ueventd.qcom.rc, sepolicy/mm-qcamerad.te, libshims/, proprietary-files.txt | `d3f86be37fa0f055062dbcc08b4e623ca815dc57` (cm-13.0) |
| the donor files (fetched, never redistributed) | [TheMuppets/proprietary_vendor_motorola](https://github.com/TheMuppets/proprietary_vendor_motorola) | msm8960dt-common/proprietary/ | `a4cfd5bd2147cba254e986d109063ec712070a99` |
| `mm-qcamerad` domain, camera labels and rules (used as they are) | [LineageOS/android_device_qcom_sepolicy](https://github.com/LineageOS/android_device_qcom_sepolicy) (`device/qcom/sepolicy-legacy`) | common/mm-qcamerad.te, legacy-common/mm-qcamerad.te, legacy-common/cameraserver.te, common/file_contexts, msm8960/file_contexts | `a3e5797421fa` (the 18.1 tree's checkout) |
| YUV sizes, the format mapping for camera usage, the heap usage bits | [LineageOS/android_hardware_qcom_display](https://github.com/LineageOS/android_hardware_qcom_display) (`hardware/qcom-caf/msm8960/display`) | libgralloc/alloc_controller.cpp, libgralloc/gpu.cpp, libgralloc/gralloc_priv.h | `51325414dbfd` (the 18.1 tree's checkout) |
| media profiles layout | AOSP `device/generic/goldfish` | camera/media_profiles.xml | `4394963c2eac` (the 18.1 tree's checkout) |
| how the switches act (read, not copied) | LineageOS `vendor/lineage`, `bionic`, `system/core`, `hardware/interfaces`, `frameworks/av`, `build/soong` | config/BoardConfigSoong.mk, build/soong/Android.bp; linker/linker.cpp, linker/linker_main.cpp; init/ueventd.cpp, init/service.cpp; camera/provider/2.4/default, camera/common/1.0/default/CameraModule.cpp; services/camera/libcameraservice/common/CameraProviderManager.cpp, media/libmedia/MediaProfiles.cpp; cc/cc.go | `9acedc7d0e38`, `b67b03356ceb`, `92420679ffbd`, `203e87a39c04`, `7db8eb3de324`, `91bbda1f3319` |
| camera app (already in the tree) | [LineageOS/android_packages_apps_Snap](https://github.com/LineageOS/android_packages_apps_Snap) | — | `df790318398b9ba2278389edf54fbf5ac182b025` (lineage-18.1) |

The symbols the shims define, the 36-byte `SensorManager` and 128-byte `GraphicBuffer` allocations, the text
relocations, the heap mask 0x02000100, the preview usage 0xc0020000 and the sensor and actuator tables come from
this project's static analysis of the donor files (2026-12-09, nothing executed).
