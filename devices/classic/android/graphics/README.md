<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Adreno 225 user-space driver for the BlackBerry Classic

The BlackBerry Classic has a Qualcomm MSM8960 with an Adreno 225 GPU. Android can render in
software on this phone without any third-party file. Rendering on the GPU needs Qualcomm's
user-space driver (EGL and OpenGL ES libraries), for which no source exists. This folder
holds the scripts that fetch that driver and prepare it for Android 12L, the list of files
with their checksums, and the board flags for the build.

## What you should know before running anything here

- **Nothing from the driver is in this repository.** No library, no microcode, no part of
  either. The repository contains only scripts, file names and sha256 values.
- **Where the files come from.** `fetch-blobs.sh` downloads them from the public GitHub
  repository `AdrianDC/proprietary_vendor_sony`, folder `blue-common`, at three pinned
  commits:

  | Commit | Used for |
  |---|---|
  | `d982f4e25dee89e48dd6f3f1705a970b2c084107` | the libraries and the `a225*` and `leia*` microcode, as shipped |
  | `98e1d35dcbf1cce8eacca19b857eb14d4f41232a` | `yamato_pfp.fw`, `yamato_pm4.fw` |
  | `9f5a81ba2ec1a3f95e5869678ee7ea0fedbc794a` | `libstlport.so`, and a reference copy of the already modified `eglsubAndroid.so` |

  That repository collects vendor files for Sony Xperia phones. The driver in it is
  Qualcomm's "V@45.0 (CL@3869936)", EGL 1.4, built for Android 4.4, for phones with the
  same GPU.
- **That repository states no licence terms.** It has no licence file and declares no
  licence for the binaries.
- **The files are proprietary to their vendors.** This project does not own them and cannot
  grant any right to them. This repository contains none of them; the scripts here download
  them to the git-ignored `local/` folder. Fork: release images published by the project
  contain none of the driver's files. A `standard` image of the Android 11 tree is built without
  them (`Q20_GPU_DRIVER_IN_IMAGE=false`) and has a link at each file's path; the installer
  fetches the files on the user's computer from the same source and commits, checks them against
  the same SHA-256 values, and has the phone put them into its firmware area, from where Android
  unpacks them at boot ([docs/install.md](../../../../docs/install.md), "The GPU driver"). The
  release kernels carry the microcode `a225_pm4.fw` and `a225_pfp.fw`, which linux-firmware lets
  anyone pass on. [THIRD-PARTY-NOTICES.md](../../../../THIRD-PARTY-NOTICES.md) lists each file
  with its source. No licence that allows redistributing `a225p5_pm4.fw` is known: no kernel
  builds it in and no release image carries it (a phone takes its own copy from its BB10;
  THIRD-PARTY-NOTICES.md, F5). Whether you may download and use the files is for you to
  decide. If you do not want to, build without them
  (see "Building without the driver").
- **One library is modified.** `patch-blobs.sh` overwrites one string in
  `vendor/lib/egl/eglsubAndroid.so`: in the list of EGL extensions that the library
  advertises, the name `EGL_KHR_gl_colorspace` is replaced by the same-length dummy name
  `DIS_ABL_ED_colorspace` (21 bytes at file offset `0x775f`). No code is changed.
  Why: since Android 8, the framework passes a colour-space attribute to
  `eglCreateWindowSurface` whenever the driver advertises that extension. This driver was
  built for Android 4.4 and rejects the attribute with `EGL_BAD_ATTRIBUTE`, so no window
  could be created. Once the name is no longer advertised, the framework does not pass the
  attribute. The source repository itself later published the same change; the script
  checks that its result is byte-identical to that published file.

  | `eglsubAndroid.so` | sha256 |
  |---|---|
  | as fetched | `b55d0b528c93474bee70a6f60af86a86300a597ca8b6b03d00946b4174dc6558` |
  | after `patch-blobs.sh` | `f5fafdd1d7ba712d321083accd90ded4e0889f59758a934a9e191ff0d7984873` |

## Files

| File | Purpose |
|---|---|
| `fetch-blobs.sh` | Downloads 23 files at the pinned commits into `local/gpu-driver/original/` and checks them against `blobs-original.sha256` |
| `blobs-original.sha256` | sha256 of the 23 files as fetched |
| `patch-blobs.sh` | Copies them to `local/gpu-driver/patched/`, applies the one string change with checks before and after, writes `PATCHED.sha256` |
| `proprietary-files-graphics.txt` | The 15 files that `android/install-device-tree.sh` copies into the LineageOS source tree, with the sha256 each must have |
| `check-blob-symbols.py` | Optional static check: do the driver's libraries find every library and symbol they need in Android 12L? |
| `BoardConfigGraphics.mk` | Board flags; the device tree's `BoardConfig.mk` includes it |

`blobs-original.sha256` and `PATCHED.sha256` have no licence header because `shasum -c`
reads them.

## Use

From the repository root, on the host:

```sh
devices/classic/android/graphics/fetch-blobs.sh    # -> local/gpu-driver/original
devices/classic/android/graphics/patch-blobs.sh    # -> local/gpu-driver/patched (+ PATCHED.sha256)
```

`local/` is git-ignored. `android/build/run.sh` mounts it into the build container, and
`android/install-device-tree.sh` copies the files named in `proprietary-files-graphics.txt`
from `local/gpu-driver/patched` (override with `BB2DROID_GFX_BLOBS_SRC`) to
`vendor/blackberry/q20/proprietary/` in the source tree after checking each sha256. The
device tree installs ten libraries into the vendor image. They cannot be installed
elsewhere: the libraries open `/vendor/lib/egl/eglsubAndroid.so`,
`/vendor/lib/egl/libGLESv2_adreno.so` and `/vendor/lib/libsc-a2xx.so` by absolute path.

Of the 23 fetched files, the Android image uses ten libraries. Two microcode files
(`a225_pm4.fw`, `a225_pfp.fw`, the same bytes as in linux-firmware) are what the kernel
build takes from `local/gpu-firmware` (see `kernel/msm8960`). The third, `a225p5_pm4.fw`, goes
into the vendor image only of a `dev` build with `Q20_FIRMWARE_IN_IMAGE=true` (`gfx-sw.mk`);
otherwise a phone gets the same bytes from its own BB10 through the card's firmware area. The
two C2D libraries are verified but not installed. The remaining eight (Adreno 3xx compilers
and microcode for other chips) are not used.

The renderer is chosen when the phone boots, with the kernel command-line switch
`androidboot.q20.gfx=sw|sw-ion|adreno` (see `devices/classic/boot/README.md`). With
`adreno`, init mounts the three `*_adreno.so` EGL/GLES libraries over the software
renderer's files.

### Building without the driver

`android/install-device-tree.sh` stops when `local/gpu-driver/patched` is missing. To
build an image without the driver on purpose, run it with `BB2DROID_WITHOUT_GPU_DRIVER=1`, or
build with `Q20_GPU_DRIVER_IN_IMAGE=false` (Android 11 tree; fixed for the `standard` flavour),
which leaves the files out of the image whether they are in the source tree or not.

Fork, Android 11 tree: such an image has a link at each of the driver's paths into the tmpfs
`/mnt/vendor/q20-gpu` (`gpu-driver/Android.mk`). When the installer put the driver into the
phone's firmware area, `q20-boot.sh firmware-import` unpacks it there at boot, checks every file
against `/vendor/etc/q20-gpu-driver.txt` (`gpu-driver/q20-gpu-driver.txt`, the values of
`proprietary-files-graphics.txt`), and the boot goes on with `adreno`. When the phone has no
complete driver, the same step turns `androidboot.q20.gfx=adreno` into `sw`: the image renders
in software, with the software path's settings, and the kernel log says so
(`vendor.q20.gpu.driver`, `vendor.q20.gfx`, `vendor.q20.gfx.fallback`). The boot configurations
keep `adreno`. Neither state has been run on a phone yet. The 12L tree has none of this: an
image of it without the driver must be booted with `androidboot.q20.gfx=sw`.

### Optional symbol check

`check-blob-symbols.py` needs the ARM32 libraries of an Android 12L system image and the
LLVM tools of the Android NDK:

```sh
python3 -I devices/classic/android/graphics/check-blob-symbols.py \
    --blobs local/gpu-driver/original \
    --syslib <system image root>/system/lib \
    --syslib <system image root>/apex/com.android.runtime/lib/bionic \
    --llvm-bin local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
```

Expected: no library that Android 12L lacks (`libstlport.so` is satisfied from the driver
files themselves) and one unresolved symbol, `android_atomic_acquire_load` in
`libc2d2_a3xx.so`, a library for Adreno 3xx that is not installed. No shim library is
needed.

## Constraints the driver puts on the build

- Non-Treble configuration (`BOARD_VNDK_VERSION` not set). `eglsubAndroid.so` needs
  `libui.so`, and the `sphal` linker namespace of a Treble configuration only allows LLNDK
  and VNDK-SP libraries.
- The kernel must provide `/dev/kgsl-3d0` and ION, and the Adreno 225 microcode. A kernel
  without the microcode, or one that does not know the chip id, stops with `BUG_ON` when
  the GPU is first opened.
- `ro.opengles.version` is 131072 (OpenGL ES 2.0); the driver's `libgsl` reads it too.
