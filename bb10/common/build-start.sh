#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Compiles the project's own start-up code (start.S, start-libc.c) for a BB10 executable. Called
# by the build.sh of every component that links an executable:
#
#   bb10/common/build-start.sh NDK_BIN OUTPUT_DIR
#
# NDK_BIN is the bin folder of the Android NDK r23c LLVM toolchain. Writes
# OUTPUT_DIR/bb2droid-start.o and OUTPUT_DIR/bb2droid-start-libc.o, which go first on the link
# line (see README.md). -nostdinc: no header is read, so nothing from the BB10 SDK can enter the
# objects. -mfloat-abi=soft: no VFP or NEON instruction; the objects link with soft and softfp
# code alike. The sources are named relative to this folder so that the objects do not depend on
# where the repository is checked out.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: $0 NDK_BIN OUTPUT_DIR" >&2; exit 2; }
ndk=$1
[[ -x $ndk/clang ]] || { echo "missing: $ndk/clang" >&2; exit 1; }
mkdir -p "$2"
out=$(cd "$2" && pwd)
cd "$(dirname "$0")"
flags=(--target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=soft -nostdinc -Wall -Wextra -Werror)
"$ndk/clang" -x assembler-with-cpp "${flags[@]}" -c start.S -o "$out/bb2droid-start.o"
"$ndk/clang" -x c "${flags[@]}" -std=gnu17 -O2 -fPIE -ffreestanding -fno-builtin -fno-stack-protector \
    -c start-libc.c -o "$out/bb2droid-start-libc.o"
