<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Android 11 (LineageOS 18.1) build — fork

The fork builds Android 11 (LineageOS 18.1) in place of upstream's Android 12L (LineageOS 19.1):
lighter on 2 GB of RAM and an Adreno 225, and it needs neither the LineageOS-UL forks nor the eBPF
work-arounds that 12L needs on a 3.4 kernel. The kernel (`kernel/msm8960`), the BB10 side, the boot
configurations and the installer are the same as upstream's.

> **Started on a phone, to the launcher.** On 2026-12-08 `m systemimage vendorimage ramdisk`
> built LineageOS 18.1 (`lineage_classic-userdebug`, `dev` flavour, the Adreno driver included)
> in about 1.5 hours on 22 cores; the system image holds 938 MB of files, vendor 37 MB. Started
> from the internal storage the same day with the test kernel, it reached `sys.boot_completed=1`
> and the launcher about 2.5 minutes after the handoff on the first boot. The microSD path has not been tried
> with this build. Later the same day it was started through the boot chooser with the normal kernel;
> what answered then is in [docs/android11-emmc-test.md](../../docs/android11-emmc-test.md).

| What | Where |
|---|---|
| Device tree | [`devices/classic/android-11/device`](../../devices/classic/android-11/device): a copy of upstream's 12L tree with the Android 11 HAL versions (below) |
| Build container | `run.sh` here: upstream's image `bb2droid-android-build` (`android/build/Dockerfile`, Ubuntu 20.04), with a LineageOS 18.1 tree on the host bind-mounted at `/lineage` |
| Installing the tree | upstream's `android/install-device-tree.sh` with `BB2DROID_DEVICE_TREE` pointing at the Android 11 tree |

## What differs from the 12L tree

| 12L (19.1) | Android 11 (18.1) | Why |
|---|---|---|
| `android.hardware.security.keymint-service` | `android.hardware.keymaster@4.1-service` | Android 11 has no KeyMint; AOSP's software Keymaster 4.1, which installs its own VINTF fragment |
| `android.hardware.bluetooth.audio@2.1-impl` | `android.hardware.bluetooth.audio@2.0-impl` (and 2.0 in `manifest_bluetooth.xml`) | 2.1 is Android 12 |
| `android.hardware.drm@1.4-service.clearkey` | `android.hardware.drm@1.3-service.clearkey` | 1.4 is Android 12 |
| (Android 12 always splits the property files) | `BOARD_PROPERTY_OVERRIDES_SPLIT_ENABLED := true` | without it the build ignores `TARGET_VENDOR_PROP`: `vendor.prop` and the flavour, graphics and sensor properties never reach `/vendor/build.prop` |
| `dalvik.vm.extra-opts -Xjitzygotepthreadpriority:<nice>` (`androidboot.q20.zvnice`) | not set | the ART of Android 11 has no such option: zygote exits with "Unknown argument" before it loads a class |

Everything else (legacy gralloc, composer 2.1, SwiftShader, health 2.1, audio 6.0, the
LineageOS Wi-Fi, USB and vibrator services) exists in LineageOS 18.1 under the same names.

The hardware test app (`tools/hwtest-app`) is shared with the 12L build. It now builds against
API 30 as well: the default vibrator comes from `getSystemService(Vibrator.class)`, the vibrator
ids and `Build.SOC_*` are read through reflection where Android 12 has them, and
`TYPE_REMOTE_SUBMIX` is its number; the minimum SDK is 30.

## Source tree

A LineageOS 18.1 checkout (`repo init -u https://github.com/LineageOS/android -b lineage-18.1`)
plus two projects: the kernel the build takes its headers from, as in upstream's 19.1 manifest, and
the fork's launcher:

| Path | Source |
|---|---|
| `kernel/sony/msm8x60` | `LineageOS/android_kernel_sony_msm8x60` at `e52cfeafb72d86941552af50afeb21407fb96778` (the base of `kernel/msm8960`), with upstream's patch `android/patches/kernel_sony_msm8x60-413b7c456f89-kbuild-create-build-dir.patch` |
| `packages/apps/Mora10Launcher` | `giannoccarol/mora-10-launcher` at `bf3bd94e9767dd36a687bd17c031dd57e6c743f2`, the BB10-style default home, through the local manifest [`q20-apps.xml`](q20-apps.xml) |

The official 18.1 projects (system/bpf, system/netd, art, frameworks/native,
hardware/qcom-caf/msm8960, device/qcom/sepolicy-legacy) build for 3.4 kernels as they are: LineageOS
18.1 shipped on 3.4 devices.

## Build

```sh
export BB2DROID_LOS18_TREE=/path/to/lineage-18.1        # no spaces in the path
docker build --platform linux/amd64 -t bb2droid-android-build android/build
devices/classic/android/graphics/fetch-blobs.sh          # once, see that folder's README
devices/classic/android/graphics/patch-blobs.sh
android/lineage-18.1/run.sh 'BB2DROID_DEVICE_TREE=/bb2droid/devices/classic/android-11/device /bb2droid/android/install-device-tree.sh /lineage --tree-only'
android/lineage-18.1/fetch-apps.sh "$BB2DROID_LOS18_TREE"            # Aurora Store, checked against its pinned sha256
android/lineage-18.1/run.sh 'source build/envsetup.sh && export BB2DROID_FLAVOUR=dev && lunch lineage_classic-userdebug && m systemimage vendorimage ramdisk'
```

For the internal storage ([docs/emmc-install.md](../../docs/emmc-install.md)) add
`Q20_STORAGE=emmc` to the `export`: the vendor image then carries `fstab.classic.emmc`, which
mounts the device-mapper devices dm-0, dm-1 and dm-2 that `android/emmc-init` creates. The
Android 11 tree builds the system image at 1.2 GiB and vendor at 128 MiB for both storages
(12L: 3 GiB and 256 MiB), so the eMMC files take less of BB10's space. The ramdisk's
`/fstab.classic` is then the eMMC one as well (the build copies the same file to both places);
`android/ramdisk/mk-q20-ramdisk.py --emmc-init --emmc-map` adds the eMMC first step and the map to
that ramdisk.

Sound: the vendor image carries Qualcomm's CAF audio HAL with the speaker and handset microphone
configuration of `devices/classic/android-11/device/audio/` (copies of upstream's 12L files). It
is the default of both flavours (`Q20_AUDIO_HAL=caf`) since the release kernel has the sound card
(kernel patch 0148); on a phone it ran in `dev` images with the test kernel (2026-12-08 and
since), while the `standard` flavour has not been booted. Apply the Android 11 patch series
first, which adds the HAL's voice-call switch:

```sh
android/lineage-18.1/run.sh 'BB2DROID_PATCH_SERIES=/bb2droid/android/lineage-18.1/series.txt /bb2droid/android/patches/apply-patches.sh /lineage'
```

Such an image needs a kernel with the audio patches (both Android configurations) and the speaker
words on the command line, which the four boot configurations carry;
[docs/hardware/audio.md](../../docs/hardware/audio.md) says which. For a kernel or a command line
without them, build with `Q20_AUDIO_HAL=stub` (AOSP's HAL without sound).

The images are in `$BB2DROID_LOS18_TREE/out/target/product/classic/`. The boot bundle and the
release are made from them as for 19.1 (`android/ramdisk`, `bb10/loader/make-boot-bundle.sh`,
`tools/release`), with `tools/release/assemble.py --device-tree android-11`. For a release that also
installs to the internal storage, a second build of the same tree with `Q20_STORAGE=emmc` makes
`vendorimage ramdisk` (the system image serves both storages), and its `vendor.img`, `ramdisk.img`
and `bb2droid-build.json` go in as `--emmc-vendor`, `--emmc-ramdisk` and `--emmc-build-record`
([tools/release/README.md](../../tools/release/README.md)).
