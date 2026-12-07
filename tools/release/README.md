<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Release assembly

`assemble.py` makes the folder that [`installer/bb2droid`](../../installer/README.md) installs from: one file per
role, and the `release.json` that [`installer/lib/release.py`](../../installer/lib/release.py) describes. It builds
no program and no image; it takes finished build outputs, checks them, makes the ramdisk and the boot bundle for the
release, and reads the finished folder back with the installer's own module. It runs on the computer and contacts no
phone. Python 3.8 or later, standard library only.

```sh
tools/release/assemble.py --flavour dev --version 0.0.0-dev1 --out <new folder> \
    --kernel kernel/msm8960/out/<name> \
    --ramdisk <ramdisk.img> --system <system.img> --vendor <vendor.img>
```

The BB10 programs, the boot chooser scripts and the app package come from the `out/` folders of this repository
unless `--input ROLE=PATH` names another file. The head of `assemble.py` lists every option and every check.

## Flavours

One folder holds one flavour.

| | `dev` | `standard` |
|---|---|---|
| Boot configuration (default) | `devices/classic/boot/development.json`: root shell on the USB port | `devices/classic/boot/default.json` |
| Ramdisk | debug ramdisk (`android/ramdisk/mk-q20-ramdisk.py`) | repacked without debug additions |
| Refused | nothing beyond the common checks | a USB shell switch on the command line, a debug ramdisk, the hardware test app (as a file or inside an image), images signed with the public AOSP test certificate, a kernel with `/dev/mem`, a built-in ramdisk or a configuration fragment |

Common checks: every input is there and equals the `.sha256` record of its build; the BB10 programs are ARM
programs; `settings.example` has `armed=0`; the kernel was built from the pinned base commit and from the patch
series as it is in this repository; the bundle, read back, holds that kernel, the release's ramdisk and the
preserved-memory addresses of `settings.example`.

A `standard` release cannot be made yet: there is no kernel configuration with the phone's drivers but without
`/dev/mem` and the built-in shell, and no signing with keys of the project.

A release made with `development.json`, with a debug ramdisk or with a kernel that holds `a225p5_pm4.fw` is for your
own phone. Do not publish it.

## Output

The same inputs give the same bytes. Nothing comes from the clock; `SOURCE_DATE_EPOCH`, when set, is recorded and
becomes the modification time of the files. Next to the assets the folder holds `release-info.txt` (hashes of what
went in, the kernel's build record, the command line; no path of the computer) and, when the kernel has GPU
microcode built in, `LICENSE.qcom` and `NOTICE.qcom`. Intermediates are in `tools/release/out/work/`.

## Test

```sh
tools/release/hosttest/run.sh
```

Tiny made-up inputs, no phone, no container, no network. It runs the real `bb10/loader/make-boot-bundle.sh`, so the
payload template must exist (`bb10/payload/build.sh`).
