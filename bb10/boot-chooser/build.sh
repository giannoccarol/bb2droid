#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds sha256-file (QNX armle-v7 PIE executable), the SHA-256 tool of the boot chooser. Same method as the other BB10
# tools: NDK r23c clang compiles against the BB10 qnx6 headers, and the ARM ld of the Docker image links the object
# with the project's own start-up code (bb10/common) against the SDK's libc.so.3, which is referred to and not copied.
# No network access.
#
#   bb10/boot-chooser/build.sh          (no arguments, from anywhere)
#
# Inputs (git-ignored, under local/ at the repository root), each with an override:
#   BB2DROID_BB10_SYSROOT         BB10 NDK target sysroot (usr/include, armle-v7/lib); default local/bb10-sysroot
#   BB2DROID_NDK_BIN             bin folder of the Android NDK r23c LLVM toolchain; default
#                           local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_BB10_IMAGE  Docker image with the ARM binutils; default bb2droid-bb10-build
# Output: out/sha256-file, out/sha256-file.sha256. Intermediates: out/work/.
# Checks: nothing from the BB10 SDK inside the output (link map), no privileged instruction (mcr, mrc, msr, mrs, cps)
# anywhere in the image, the interpreter is ldqnx.so.2, and libc.so.3 is the only library needed.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0" >&2; exit 2; }
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
work=$src/out/work
PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
for path in "$qnx/usr/include/stdio.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
qnx=$(cd "$qnx" && pwd); ndk=$(cd "$ndk" && pwd)
mkdir -p "$work" "$src/out"

"$ndk/clang" -x c --target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=softfp \
    -U__linux__ -U__linux -D__QNXNTO__ -D__ARM__ -D__LITTLEENDIAN__ -D_QNX_SOURCE -D_C99 \
    -std=gnu17 -O2 -Wall -Wextra -fPIE -nostdlibinc -isystem "$qnx/usr/include" \
    -c "$src/sha256-file.c" -o "$work/sha256-file.o"
"$root/bb10/common/build-start.sh" "$ndk" "$work"
docker run --rm --network none --entrypoint /bin/sh -v "$work:/build" \
    -v "$qnx/armle-v7/lib:/sdk:ro" "$image" -euc '
    cd /build
    arm-linux-gnueabi-ld.bfd -pie --no-undefined --hash-style=both --build-id=none \
        -z relro -z now -z noexecstack -z max-page-size=4096 --dynamic-linker=/usr/lib/ldqnx.so.2 \
        -Map sha256-file.map -o sha256-file bb2droid-start.o bb2droid-start-libc.o sha256-file.o /sdk/libc.so.3'
cp "$work/sha256-file" "$src/out/sha256-file"
chmod 755 "$src/out/sha256-file"
# Nothing from the BB10 SDK may be inside the output: the link map must name only objects built here
# and, from the SDK, the shared library the executable refers to.
python3 -I "$root/bb10/common/check-no-sdk-code.py" "$work/sha256-file.map" /sdk "$qnx/armle-v7/lib"

"$ndk/llvm-readelf" -h -l -d --dyn-syms "$src/out/sha256-file" > "$work/sha256-file.readelf.txt"
"$ndk/llvm-objdump" -d --no-show-raw-insn "$src/out/sha256-file" > "$work/sha256-file.objdump.txt"
if grep -Ew 'mcr|mcrr|mrc|mrrc|msr|mrs|cpsid|cpsie|cps' "$work/sha256-file.objdump.txt"; then
    echo "privileged/system instruction found in sha256-file" >&2; exit 1
fi
grep -q 'Requesting program interpreter: /usr/lib/ldqnx.so.2' "$work/sha256-file.readelf.txt" || { echo "interpreter is not ldqnx.so.2" >&2; exit 1; }
grep -E '\(NEEDED\)' "$work/sha256-file.readelf.txt" | grep -v 'libc.so.3' && { echo "sha256-file needs a library other than libc.so.3" >&2; exit 1; }
(cd "$src/out" && shasum -a 256 sha256-file | tee sha256-file.sha256 && cksum sha256-file)
