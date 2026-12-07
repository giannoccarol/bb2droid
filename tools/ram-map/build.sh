#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds ram-map (QNX armle-v7 PIE executable) the way the tools under bb10/ are built: NDK r23c
# clang against the BB10 headers, the Docker image's ARM ld links it with the project's own
# start-up code (bb10/common) against the BB10 sysroot's libc.so.3, which is referred to and not
# copied.
#
#   tools/ram-map/build.sh        (no arguments)
#
# Inputs (git-ignored, under local/ at the repository root), each overridable:
#   BB2DROID_BB10_SYSROOT          BB10 NDK target sysroot            default local/bb10-sysroot
#   BB2DROID_NDK_BIN              Android NDK r23c clang bin folder  default local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_BB10_IMAGE   Docker image with arm-linux-gnueabi binutils   default bb2droid-bb10-build
# Output: out/ram-map and out/ram-map.sha256; intermediates in out/work.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0   (no arguments; see the header for overrides)" >&2; exit 2; }
name=ram-map
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
work=$src/out/work
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
for path in "$qnx/usr/include/sys/syspage.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
qnx=$(cd "$qnx" && pwd); ndk=$(cd "$ndk" && pwd)
mkdir -p "$work"

"$ndk/clang" -x c --target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=softfp \
    -U__linux__ -U__linux -D__QNXNTO__ -D__ARM__ -D__LITTLEENDIAN__ -D_QNX_SOURCE -D_C99 \
    -std=gnu17 -O2 -Wall -Wextra -fPIE -nostdlibinc -isystem "$qnx/usr/include" \
    -c "$src/$name.c" -o "$work/$name.o"
"$root/bb10/common/build-start.sh" "$ndk" "$work"
docker run --rm --network none --entrypoint /bin/sh -v "$work:/build" \
    -v "$qnx/armle-v7/lib:/sdk:ro" "$image" -euc "
    cd /build
    arm-linux-gnueabi-ld.bfd -pie --no-undefined --hash-style=both --build-id=sha1 \
        -z relro -z now -z noexecstack -z max-page-size=4096 --dynamic-linker=/usr/lib/ldqnx.so.2 \
        -Map $name.map -o $name bb2droid-start.o bb2droid-start-libc.o $name.o /sdk/libc.so.3"
cp "$work/$name" "$src/out/$name"
chmod 755 "$src/out/$name"
# Nothing from the BB10 SDK may be inside the output: the link map must name only objects built here
# and, from the SDK, the shared library the executable refers to.
python3 -I "$root/bb10/common/check-no-sdk-code.py" "$work/$name.map" /sdk "$qnx/armle-v7/lib"

# The program only reads the system page and prints: it must import nothing that opens, maps or
# controls anything.
"$ndk/llvm-readelf" --dyn-syms "$src/out/$name" | awk '$7 == "UND" && $8 != "" { print $8 }' | sort > "$work/$name.imports.txt"
if grep -Ex 'open|open64|mmap|mmap64|devctl|devctlv|ioctl|ThreadCtl|ThreadCtl_r|system|fork|spawn|execve' "$work/$name.imports.txt"; then
    echo "unexpected import in a read-only tool" >&2; exit 1
fi
(cd "$src/out" && shasum -a 256 $name | tee $name.sha256)
