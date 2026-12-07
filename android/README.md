<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Android build

Everything needed to build LineageOS 19.1 (Android 12L, 32-bit ARM) for the BlackBerry
Classic: a Docker build environment, the local manifests, the patches applied on top of
the LineageOS sources, the script that installs the device tree, and the tool that turns
the built ramdisk into the one the phone boots.

The device tree itself is in `devices/classic/android/device`, the kernel in
`kernel/msm8960`, and the boot parameters in `devices/classic/boot`.

| Folder | Contents |
|---|---|
| `build/` | `Dockerfile` (Ubuntu 20.04 build image), `run.sh` (enter the container), `sync.sh` (source sync), `build.sh` (lunch and `m`, with logs) |
| `manifests/` | `q20.xml` (local manifest for the LineageOS-UL base), `q20-for-upstream-lineage.xml` (the same for the official LineageOS manifest; never built), `q20-trim.xml` (drops projects this build does not need) |
| `patches/` | `series.txt` (what is applied, in order), the patch files, `apply-patches.sh` |
| `install-device-tree.sh` | Copies the manifest, the device tree and the user-supplied binaries into the source tree |
| `ramdisk/` | `mk-q20-ramdisk.py`: ramdisk for booting, with or without debug access |
| `gapps/` | Optional Google apps from a package you supply yourself; off by default. See `gapps/README.md` |

## What you need

- Docker with about 200 GB for its volumes (about 90 GB of sources, the rest build output
  and ccache) and 16 GB or more of memory for the Docker VM. On Apple silicon the image
  runs as `linux/amd64` under emulation, which is slow.
- Inputs that are not in this repository, placed in the git-ignored `local/` folder at the
  repository root (`run.sh` mounts it read-only at `/bb2droid/local`):

  | Path | What | Needed |
  |---|---|---|
  | `local/gpu-driver/patched/` | Adreno 225 user-space driver, made by `devices/classic/android/graphics/fetch-blobs.sh` and `patch-blobs.sh`. Proprietary; read `devices/classic/android/graphics/README.md` first | Yes, unless you set `BB2DROID_WITHOUT_GPU_DRIVER=1` (software rendering only) |
  | `local/firmware/android/` | Wi-Fi and Bluetooth firmware taken from your own phone's stock BB10 image, staged by `tools/wifi-diagnostics/stage-wifi-firmware.sh`; the file list is in the device tree's `wifi/proprietary-files-wifi.txt` | No. Without it the image builds and Wi-Fi and Bluetooth do not work |
  | `local/gapps/<file>.zip` | A MindTheGapps package you downloaded yourself | No. Used only when `BB2DROID_GAPPS_ZIP` names it |

  Every file copied from `local/` is checked against a sha256 recorded in this repository.

## Build

All commands are run from the repository root on the host. The Docker image is
`bb2droid-android-build`; the volumes are `bb2droid-android-src`,
`bb2droid-android-out` and `bb2droid-android-ccache` (`BB2DROID_ANDROID_IMAGE` and
`BB2DROID_ANDROID_{SRC,OUT,CCACHE}_VOLUME` name others).

```sh
docker build --platform linux/amd64 -t bb2droid-android-build android/build

# 1. Sources
android/build/run.sh '/bb2droid/android/build/sync.sh init'
android/build/run.sh '/bb2droid/android/install-device-tree.sh /lineage --manifest-only'
BB2DROID_ANDROID_DETACH=1 android/build/run.sh 'BB2DROID_SYNC_CONFIRM=1 /bb2droid/android/build/sync.sh sync'

# 2. Patches, device tree, user-supplied binaries
android/build/run.sh '/bb2droid/android/patches/apply-patches.sh /lineage'
android/build/run.sh '/bb2droid/android/install-device-tree.sh /lineage --tree-only'

# 3. Build
BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
```

Variables for the scripts inside the container go inside the quoted command, as above;
for example `'BB2DROID_WITHOUT_GPU_DRIVER=1 /bb2droid/android/install-device-tree.sh /lineage --tree-only'`.
Each script documents its variables in the comment at its top and prints that comment when
called without arguments.

The images end up in the `bb2droid-android-out` volume under `target/product/classic/`.
`installer/sdcard` writes them to a microSD card. The ramdisk for booting is made from the
built one:

```sh
android/build/run.sh 'python3 -I /bb2droid/android/ramdisk/mk-q20-ramdisk.py \
    /lineage/out/target/product/classic/ramdisk.img -o /lineage/out/q20-ramdisk.img'
```

This default is a **debug ramdisk**: adb without authorisation, a debuggable system, and
several core services made non-fatal. The comment at the top of `mk-q20-ramdisk.py` lists
exactly what it weakens. `--no-debug` repacks the ramdisk without any of that.

The repository is the master copy of the device tree. After editing it, run
`install-device-tree.sh /lineage --tree-only` again; `--check` reports differences between
the repository and the source volume without changing anything.

## Patches

`patches/series.txt` lists every change with a grade (`required`, `recommended`, `held`),
the project it applies to and where it comes from. Patches whose file name carries a
commit id are unmodified copies of commits from the named project and keep their authors'
headers. `apply-patches.sh` tags each project `q20-base` before the first change, so
`git reset --hard q20-base` in that project undoes them. `apply-patches.sh --dry-run`
only checks that they apply.

Each patch is under the licence of the project it applies to.

## Reproducibility

`manifests/q20.xml` pins every project it adds or replaces to a commit. The base manifest
(LineageOS-UL `android`, branch `lineage-19.1`) and the `repo` tool are not pinned, so two
syncs at different times can give different sources.

## Tests

Nothing here can be tested without the sources. What can be checked on the host:
`bash -n` on the scripts, `apply-patches.sh --dry-run` against a synced tree, and
`install-device-tree.sh /lineage --check`.
