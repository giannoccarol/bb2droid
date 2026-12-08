#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds the boot chooser app: QNX executable + icon -> unsigned development-mode BAR.
# Compile and link: NDK r23c clang with the BB10 (qnx6) headers, then the ARM ld of the Docker image links the objects
# with the project's own start-up code (bb10/common) against libc.so.3 only, which is referred to and not copied
# (libscreen and libbps are loaded with dlopen at run time, so only their declarations are used).
# Sources: main.c (window, input, channel thread), ui.c (screens), gfx.c (drawing), chan.c (PPS) and font_data.c,
# which make-font.py generates from DejaVu Sans 2.33 (it compares the two font files with dejavu-2.33.sha256 and stops
# when they differ); the font licence FONT-LICENSE.txt is packed into the BAR.
# The BAR is written by make-bar.py in the format of the SDK's "BlackBerry Elf BAR Packager 1.11" -devMode, so no SDK
# jar is needed. The build uses no network.
#
#   bb10/boot-chooser-app/build.sh        (no arguments, from anywhere)
#
# Inputs (git-ignored local/ folder at the repository root, each overridable):
#   BB2DROID_BB10_SYSROOT          BB10 NDK target sysroot (usr/include, armle-v7/lib)   local/bb10-sysroot
#   BB2DROID_NDK_BIN              Android NDK r23c LLVM bin folder                      local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_BB10_SDK_INCLUDE             BB10 SDK headers for screen and bps                   local/bb10-sdk-include
#   BB2DROID_FONT_DIR             DejaVuSans.ttf, DejaVuSans-Bold.ttf of DejaVu 2.33    local/dejavu
#   BB2DROID_BB10_IMAGE   Docker image with arm-linux-gnueabi-ld.bfd            bb2droid-bb10-build
#   BB2DROID_APP_DATE              time stamp of the entries in the BAR                  2026-12-07 (fixed, so the build is reproducible)
# Output (not committed): out/boot-chooser.bar, out/boot-chooser.bar.sha256, out/boot-chooser-app.info (dname, Package-Id).
# Intermediates: out/work/.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0" >&2; exit 2; }
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
bbinc=${BB2DROID_BB10_SDK_INCLUDE:-$root/local/bb10-sdk-include}
fonts=${BB2DROID_FONT_DIR:-$root/local/dejavu}
work=$src/out/work
PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
for path in "$qnx/usr/include/dlfcn.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang" \
    "$bbinc/screen/screen.h" "$bbinc/bps/navigator.h" "$fonts/DejaVuSans.ttf" "$fonts/DejaVuSans-Bold.ttf"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
qnx=$(cd "$qnx" && pwd); ndk=$(cd "$ndk" && pwd)
rm -rf "$work/stage"
mkdir -p "$work/stage" "$src/out"

python3 -I "$src/make-font.py" "$fonts" "$work/font_data.c"
for unit in main ui gfx chan font_data; do
    if [[ $unit == font_data ]]; then file=$work/font_data.c; else file=$src/$unit.c; fi
    "$ndk/clang" -x c --target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=softfp \
        -U__linux__ -U__linux -D__QNXNTO__ -D__ARM__ -D__LITTLEENDIAN__ -D_QNX_SOURCE -D_C99 \
        -std=gnu17 -O2 -Wall -Wextra -fPIE -nostdlibinc -I "$src" -isystem "$bbinc" -isystem "$qnx/usr/include" \
        -c "$file" -o "$work/$unit.o"
done
"$root/bb10/common/build-start.sh" "$ndk" "$work"
# As the user running the build, so that the linked file belongs to them on a Linux host as well
# (Docker on Linux would otherwise make it root's, and the chmod below would fail).
docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint /bin/sh -v "$work:/build" \
    -v "$qnx/armle-v7/lib:/sdk:ro" "$image" -euc '
    cd /build
    arm-linux-gnueabi-ld.bfd -pie --no-undefined --hash-style=both --build-id=none \
        -z relro -z now -z noexecstack -z max-page-size=4096 --dynamic-linker=/usr/lib/ldqnx.so.2 \
        -Map boot-chooser-app.map -o stage/boot-chooser-app bb2droid-start.o bb2droid-start-libc.o main.o ui.o gfx.o chan.o font_data.o /sdk/libc.so.3'
chmod 755 "$work/stage/boot-chooser-app"
# Nothing from the BB10 SDK may be inside the output: the link map must name only objects built here
# and, from the SDK, the shared library the executable refers to.
python3 -I "$root/bb10/common/check-no-sdk-code.py" "$work/boot-chooser-app.map" /sdk "$qnx/armle-v7/lib"

"$ndk/llvm-readelf" -h -l -d --dyn-syms "$work/stage/boot-chooser-app" > "$work/boot-chooser-app.readelf.txt"
"$ndk/llvm-objdump" -d --no-show-raw-insn "$work/stage/boot-chooser-app" > "$work/boot-chooser-app.objdump.txt"
if grep -Ew 'mcr|mcrr|mrc|mrrc|msr|mrs|cpsid|cpsie|cps' "$work/boot-chooser-app.objdump.txt"; then
    echo "privileged/system instruction found in the app" >&2; exit 1
fi
grep -q 'Requesting program interpreter: /usr/lib/ldqnx.so.2' "$work/boot-chooser-app.readelf.txt" || { echo "interpreter is not ldqnx.so.2" >&2; exit 1; }
if grep -E '\(NEEDED\)' "$work/boot-chooser-app.readelf.txt" | grep -v 'libc.so.3'; then
    echo "the app needs a library other than libc.so.3 at load time" >&2; exit 1
fi

python3 -I "$src/make-icon.py" "$work/stage/icon.png"
cp "$src/FONT-LICENSE.txt" "$work/stage/FONT-LICENSE.txt"
python3 -I "$src/make-bar.py" "$src/bar-descriptor.xml" "$work/stage" "$src/out/boot-chooser.bar" \
    --date "${BB2DROID_APP_DATE:-2026-12-07}" | tee "$src/out/boot-chooser-app.info"
unzip -tq "$src/out/boot-chooser.bar"
(cd "$src/out" && shasum -a 256 boot-chooser.bar | tee boot-chooser.bar.sha256 && cksum boot-chooser.bar)
