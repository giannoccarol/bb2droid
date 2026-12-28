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
| `build/` | `Dockerfile` (Ubuntu 20.04 build image), `run.sh` (enter the container), `sync.sh` (source sync), `build.sh` (lunch and `m`, with logs and a build record), `flavour.py` (reads the flavour definition, checks switches and signing keys, writes the build record), `export.sh` (copies the images and the build record out of the volume) |
| `manifests/` | `q20.xml` (local manifest for the LineageOS-UL base), `q20-for-upstream-lineage.xml` (the same for the official LineageOS manifest; never built), `q20-trim.xml` (drops projects this build does not need) |
| `patches/` | `series.txt` (what is applied, in order), the patch files, `apply-patches.sh` |
| `install-device-tree.sh` | Copies the manifest, the device tree, the sources of the hardware test app (`tools/hwtest-app`) and the user-supplied binaries into the source tree |
| `ramdisk/` | `mk-q20-ramdisk.py`: ramdisk for booting; plain by default, a debug ramdisk with `--debug` |
| `gapps/` | Optional Google apps from a package you supply yourself; off by default. See `gapps/README.md` |
| `hosttest/` | Host test of the flavour definition, `flavour.py` and `mk-q20-ramdisk.py` |

## Flavours

Every image is built as one of two flavours. The definition is
[`devices/classic/android/flavours.json`](../devices/classic/android/flavours.json); `build/build.sh` and
[`tools/release/assemble.py`](../tools/release/README.md) both read it.

| | `standard` | `dev` |
|---|---|---|
| For | people who use the phone | developing on your own phone |
| Signing | your own keys, required; the AOSP test keys are refused | any; the public AOSP test keys by default |
| Ramdisk in the boot bundle | plain (the build's, repacked) | debug (`mk-q20-ramdisk.py --debug`: adb without authorisation, debuggable system) |
| Boot configuration | `devices/classic/boot/default.json` | `devices/classic/boot/development.json` |
| USB root shell (`androidboot.q20.usb=acm` or `acm-first`) | never starts, whatever the command line says | starts when the command line asks. With `acm`, from the moment adbd can run (init's `zygote-start`), adb joins the serial port on the same cable, **without authentication and as root**; `androidboot.q20.acmadb=0` keeps the serial port alone. The steps were typed into a phone's serial shell once (2026-12-17); the init rules that do them at boot have not run on a phone ([`devices/classic/boot/README.md`](../devices/classic/boot/README.md), "adb beside the serial shell") |
| Logcat copied into the kernel log, GL test at boot | never | when the command line asks |
| debugfs | not mounted | mounted |
| GPU clock rate from `persist.vendor.q20.gpu_mhz` | never applied | written to the test kernel's rate switch after boot and dropped when the phone does not run 120 seconds at it (`q20-boot.sh gpu-rate`; "GPU clock rate kept across boots" in [`kernel/msm8960/README.md`](../kernel/msm8960/README.md)) |
| Clock tuner app (`/vendor/app/Q20Tuner`, "Q20 Tuner") and the CPU clock from `persist.vendor.q20.cpu_mhz` | not in the image | the app sets the GPU and CPU requests without root; `q20-boot.sh gpu-rate` and `cpu-rate` apply them through the test kernel's switches ([`docs/security.md`](../docs/security.md), "The clock tuner app and its helpers") |
| Lock screen | stock: swipe lock after a fresh installation | off after a fresh installation (`ro.lockscreen.disable.default`, set in `device.mk`); in both, Settings can choose Swipe, PIN, password, pattern or None ([lock-screen.md](../docs/hardware/lock-screen.md)) |
| Setup wizard, screen timeout | stock (wizard shown, timeout left alone) | wizard skipped, screen kept on while powered; `androidboot.q20.suw` and `.stayon` change both |
| Hardware test app (`/system/system_ext/priv-app/Q20HwTest`, built from `tools/hwtest-app`) | included | included |
| Telephony (`Q20_WITH_TELEPHONY`) | on (`devices/classic/android/flavours.json`) | on in the fork's builds; the device trees alone default to `false`. It builds rild with the QMI RIL (`devices/classic/android-11/device/ril/`, 12L: `devices/classic/android/device/modem/ril/`): SIM and its PIN, registration, signal, SMS, calls and mobile data (`ro.vendor.q20.ril.data_default`; `setprop vendor.q20.ril.data hold` holds it). It needs a kernel with `CONFIG_Q20_MODEM` and the boot words `q20_modem=data`, `q20_modem_allow=wms,voice,head,mode,pin` and, for the sound of a call, `q20_audio_voice=on`, which the default boot configurations have ([docs/hardware/telephony.md](../docs/hardware/telephony.md)) |
| BB10's Wi-Fi and Bluetooth files, and the GPU microcode `a225p5_pm4.fw` of the driver files, in the vendor image (`Q20_FIRMWARE_IN_IMAGE=true`) | refused: the installer copies them from the phone to the card | allowed, for bring-up without the installer |
| Release assembly | needs the build record, a release kernel configuration and a command line without the debug switches | no extra rules |

The image carries its flavour as `ro.vendor.q20.flavour` in `/vendor/build.prop`; the init scripts take
their defaults from it, so a standard image keeps those guarantees even when booted with a development
command line. What `standard` still does not have (SELinux enforcing, a `user` build, encrypted user
data, verified boot, hardware-backed keys) is listed in [`docs/security.md`](../docs/security.md).

## What you need

- Docker with about 200 GB for its volumes (about 90 GB of sources, the rest build output
  and ccache) and 16 GB or more of memory for the Docker VM. On Apple silicon the image
  runs as `linux/amd64` under emulation, which is slow.
- Inputs that are not in this repository, placed in the git-ignored `local/` folder at the
  repository root (`run.sh` mounts it read-only at `/bb2droid/local`):

  | Path | What | Needed |
  |---|---|---|
  | `local/gpu-driver/patched/` | Adreno 225 user-space driver, made by `devices/classic/android/graphics/fetch-blobs.sh` and `patch-blobs.sh`. Proprietary; read `devices/classic/android/graphics/README.md` first | Yes, unless you set `BB2DROID_WITHOUT_GPU_DRIVER=1` (software rendering only) |
  | `local/firmware/android/` | Wi-Fi and Bluetooth firmware taken from your own phone's stock BB10 image, staged by `tools/wifi-diagnostics/stage-wifi-firmware.sh`; the file list is in the device tree's `wifi/proprietary-files-wifi.txt` | No; `dev` only, with `Q20_FIRMWARE_IN_IMAGE=true`, to put the files into the vendor image as well. An installed phone gets them from its own BB10: the installer copies them into the card's firmware area, and Android checks them at boot (`q20-boot.sh firmware-import`) |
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

# 3. Build (dev flavour, AOSP test keys)
BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_FLAVOUR=dev BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'

# 3. Build (standard flavour, your own keys; see "Signing keys")
BB2DROID_SIGNING_KEYS=/Volumes/bb2droid-keys/keys BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_FLAVOUR=standard BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'

# 4. Copy the images and the build record out of the volume
android/build/export.sh <new folder>
```

Variables for the scripts inside the container go inside the quoted command, as above;
for example `'BB2DROID_WITHOUT_GPU_DRIVER=1 /bb2droid/android/install-device-tree.sh /lineage --tree-only'`.

Fork, Android 11 tree: `Q20_GPU_DRIVER_IN_IMAGE=false` builds a vendor image without the files of
the Adreno user-space driver, with a link at each file's path instead; the `standard` flavour
fixes it, since those files may not be passed on. The installer then fetches them for the phone
([docs/install.md](../docs/install.md), "The GPU driver"), and an image whose phone has none falls
back to software rendering at boot. The default `true` (the `dev` flavour) keeps the files in the
image, for the builder's own phone.
Each script documents its variables in the comment at its top and prints that comment when
called without arguments.

`BB2DROID_FLAVOUR` is required. `build.sh` checks the flavour's fixed switches and the signing keys
before it starts, so a refusal comes before hours of building.

Build the system and the vendor image in one run. Their build fingerprints hold the build's date, and
Android shows "There's an internal problem with your device" at every start when the two differ. To
build one image again for images that exist, pass their build date in `BUILD_DATETIME`
([`docs/building.md`](../docs/building.md), "One image again"; the head of `build.sh`).

The images end up in the `bb2droid-android-out` volume under `target/product/classic/`, next to
`bb2droid-build.json`, the build record: flavour, switches, the signing certificates, the SHA-256 and
file list of each image built, the certificate of every app and the state of the device tree.
`export.sh` copies the images the record names and the record itself to a new folder and checks them
against each other; [`tools/release/assemble.py`](../tools/release/README.md) takes them from there and
makes the boot ramdisk itself. By hand, the ramdisk for booting is made from the built one:

```sh
python3 -I android/ramdisk/mk-q20-ramdisk.py <folder>/ramdisk.img -o <folder>/boot-ramdisk.img
```

By default this is the **plain ramdisk**: the build's ramdisk repacked, nothing added. `--debug` makes
a **debug ramdisk** for the dev flavour: adb without authorisation, a debuggable system, and several
core services made non-fatal. The comment at the top of `mk-q20-ramdisk.py` lists exactly what it
weakens. `--list` prints what a ramdisk holds.

## Signing keys

Images are signed while they are built. Without keys the build uses the public AOSP test keys
of `<source tree>/build/make/target/product/security`, with which anyone can sign an app the phone
treats as a system app; only the `dev` flavour accepts that. A `standard` image is signed with a key folder of your own:
`releasekey`, `platform`, `shared`, `media`, `networkstack` and `testkey`, each as `<name>.x509.pem` and
`<name>.pk8`, as the AOSP tool `development/tools/make_key` writes them. Every certificate must differ
from the others and from the AOSP test certificates; `build.sh` refuses otherwise.

The build system only takes a key folder inside the source tree. `run.sh` therefore mounts the folder
that `BB2DROID_SIGNING_KEYS` names on the computer read-only at `vendor/bb2droid-keys` of the source
volume (an empty mount point stays behind) and passes that place to `build.sh`, which hands it to the
device tree (`PRODUCT_DEFAULT_DEV_CERTIFICATE`). Only the certificates of the folder are read by the
checks; the private keys are read by the build's signing steps only. `ro.build.tags` of such an image
reads `dev-keys`.

Make the keys once, for a private build as for a release, and keep them off the repository and every
Docker volume. The short way on macOS, with the keys in an encrypted disk image (*tried with stand-ins for
`hdiutil` in the host tests, and its key making with LibreSSL 3.3, OpenSSL 3.6 and OpenSSL 4.1; it has not
made a real disk image yet*):

```sh
android/build/make-keys.py          # asks for a passphrase, twice, without showing it
```

It makes `~/.bb2droid-private` (mode 700) and in it the encrypted APFS image `bb2droid-keys.dmg` (64 MiB,
AES-256, volume `bb2droid-keys`), attaches it, makes the folder `keys` with the six pairs, runs
`flavour.py check-keys` on them, prints the platform certificate's SHA-256 and detaches the volume again;
`--leave-attached` leaves it attached, and `--image <file>.dmg` names another place. Run again, with an image
that is there, it attaches the image (asking for the passphrase unless it is attached already, in which case
it stays attached), makes only the pairs that are missing and checks all of them: it never writes the image
anew and never replaces a key. The passphrase is read from the terminal without echo, or as one line of
standard input, and handed to `hdiutil` on its standard input; it is no argument and is never printed. The
keys are made with the computer's `openssl` (`--openssl <program>` names another) as `make_key` of AOSP makes
them with an empty password: RSA 2048 with the exponent 65537, a self-signed SHA-256 certificate valid 10000
days with the subject `/CN=bb2droid/O=bb2droid` (`--subject`), the private key as PKCS#8 DER without
encryption, which is why the volume is encrypted. The working copies of the private keys are written on the
volume only. The image part needs macOS; `--keys-folder <folder>` makes the same pairs in a folder that
exists on any system, and what protects that folder is then yours to arrange. The installer's window has a
button for the same script, **Signing keys ...** ([`docs/install.md`](../docs/install.md), "From a window").

The same by hand, with AOSP's own tool:

```sh
mkdir -p ~/.bb2droid-private && chmod 700 ~/.bb2droid-private
hdiutil create -size 64m -fs APFS -encryption AES-256 -volname bb2droid-keys \
    ~/.bb2droid-private/bb2droid-keys.dmg            # asks for a passphrase
hdiutil attach ~/.bb2droid-private/bb2droid-keys.dmg
mkdir /Volumes/bb2droid-keys/keys
docker run --rm -it --platform linux/amd64 -v /Volumes/bb2droid-keys/keys:/keys \
    -v bb2droid-android-src:/lineage:ro bb2droid-android-build bash -c '
  for k in releasekey platform shared media networkstack testkey; do
    /lineage/development/tools/make_key /keys/$k "/CN=bb2droid/O=bb2droid"
  done'                                             # press Enter at each password prompt
python3 android/build/flavour.py check-keys standard keys --root /Volumes/bb2droid-keys
hdiutil detach /Volumes/bb2droid-keys
```

The last command but one checks the folder as the build will and prints the platform certificate's
SHA-256, which `release.json` carries. For a build, attach the image read-only
(`hdiutil attach -readonly …`) and detach it after the build container has ended. Keep two copies of
the disk image on separate offline media.

**Losing or replacing the keys means every phone that runs images signed with them must erase its
Android user data to install an image signed with other keys.** The same holds for the first change
from the AOSP test keys to your own. Say so in the release notes.

### A standard image with the AOSP test keys

A `standard` image can be signed with the public AOSP test keys instead, for a release that says so
([`docs/security.md`](../docs/security.md), item 1 of the minimum bar: the maintainer's decision for
the project's public releases, and what such a signature is worth). It takes an explicit request:

```sh
BB2DROID_TEST_KEYS=1 BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
    'BB2DROID_FLAVOUR=standard BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
```

`BB2DROID_TEST_KEYS=1` goes with no key folder: the build signs with its default keys, so that
`ro.build.tags` of the image reads `test-keys`, and the build record says `build-default`. `build.sh`
refuses it together with `BB2DROID_SIGNING_KEYS` and for the `dev` flavour, which takes those keys as it
is. Nothing else of the flavour changes. The release is then assembled with `assemble.py --test-keys`
([`tools/release/README.md`](../tools/release/README.md)); without that flag `assemble.py` refuses these
images as before.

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

```sh
android/hosttest/run.sh
```

checks the flavour definition, `build/flavour.py` (switches, key folders made of stand-in certificate
files, the build record, the device tree state), `mk-q20-ramdisk.py` (plain and debug output, refusals,
same bytes for the same input), that the init scripts, `device.mk`, the overlays and `run.sh` do what
the definition says, and that the hardware test app is in every image, privileged for one permission
only (manifest, module definition, allow-list, no logging or file calls in its source). It also checks the
USB gadget rules of both device trees (`init.classic.usb.rc`, and `init.classic.dev.rc` for the serial
modes): the product IDs and function list of each composition, the serial port first in the `acm-first`
mode, no storage or modem function, only `dev` images leaving the normal mode, and nothing that turns
adb authorisation off ([docs/hardware/usb.md](../docs/hardware/usb.md)). No container, source tree,
network or key is needed.

The rest needs the sources: `apply-patches.sh --dry-run` against a synced tree, and
`install-device-tree.sh /lineage --check`.
