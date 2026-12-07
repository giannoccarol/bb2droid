#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds the autostart hook: a forwarding stand-in for libslog2.so.1 (QNX armle-v7 shared object), from boot-hook.c and
# failsafe.c.
# NDK r23c clang against the BB10 headers, the Docker image's ARM ld against the BB10 libc.so.3.
#
#   bb10/autostart-hook/build.sh [QNX_SYSROOT [OUTPUT_DIR]]
#
# Inputs (git-ignored, under local/ at the repository root), each overridable:
#   QNX_SYSROOT or BB2DROID_BB10_SYSROOT   BB10 NDK target sysroot   default local/bb10-sysroot
#   BB2DROID_BB10_CXX                      C compiler (clang)        default $BB2DROID_NDK_BIN/clang
#   BB2DROID_NDK_BIN                      Android NDK r23c bin      default local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_BB10_IMAGE           Docker image with arm-linux-gnueabi binutils   default bb2droid-bb10-build
# Output: OUTPUT_DIR/libslog2.so.1 and libslog2.so.1.sha256 (default out/); the object files go to
# OUTPUT_DIR/work/.
set -euo pipefail
[[ $# -le 2 ]] || { echo "Usage: $0 [QNX_SYSROOT [OUTPUT_DIR]]" >&2; exit 2; }
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${1:-${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}}
out=${2:-$src/out}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
cc=${BB2DROID_BB10_CXX:-$ndk/clang}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
for path in "$qnx/usr/include/sys/slog2.h" "$qnx/armle-v7/lib/libc.so.3"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
command -v "$cc" >/dev/null 2>&1 || { echo "missing compiler: $cc" >&2; exit 1; }
qnx=$(cd "$qnx" && pwd)
mkdir -p "$out/work"
out=$(cd "$out" && pwd)

# boot-hook.c exports the slog2 calls the stock process makes; failsafe.c exports nothing (hidden symbols).
for unit in boot-hook:default failsafe:hidden; do
    "$cc" -x c --target=armv7-none-linux-gnueabi -march=armv7-a -mfloat-abi=softfp \
        -U__linux__ -U__linux -D__QNXNTO__ -D__ARM__ -D__LITTLEENDIAN__ -D_QNX_SOURCE -D_C99 \
        -std=c17 -O2 -Wall -Wextra -Wno-format-nonliteral -fPIC -fvisibility="${unit#*:}" -nostdlibinc \
        -isystem "$qnx/usr/include" -c "$src/${unit%:*}.c" -o "$out/work/${unit%:*}.o"
done
docker run --rm --network none --entrypoint /bin/sh -v "$out:/build" \
    -v "$qnx/armle-v7/lib:/sdk:ro" "$image" -euc '
    cd /build
    arm-linux-gnueabi-ld.bfd -shared --no-undefined --hash-style=both --build-id=sha1 -z noexecstack \
        -z max-page-size=4096 -soname libslog2.so.1 -o libslog2.so.1 work/boot-hook.o work/failsafe.o /sdk/libc.so.3'
(cd "$out" && shasum -a 256 libslog2.so.1 | tee libslog2.so.1.sha256)
