#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of the shared BB10 build pieces: the project's own start-up code and the link-map
# check. From anywhere:
#
#   bb10/common/hosttest/run.sh
#
# 1. check-no-sdk-code.py against small link maps written here: a clean one passes; an SDK
#    start-up object, an archive member, a toolchain library and a file that only looks like a
#    shared library each fail.
# 2. start-emu.py full: start-test.c is linked with the start-up code against a stand-in library
#    (libc-stub.c, so the BB10 SDK is not needed) and run from _start under the Unicorn CPU
#    emulator. See the header of start-emu.py for what is checked.
# 3. start-emu.py handover: every BB10 executable already built under bb10/*/out and
#    tools/ram-map/out, from _start to the call of main().
# Needs the Android NDK r23c (BB2DROID_NDK_BIN, default under local/android-ndk-r23c), the Docker
# image with the ARM linker (BB2DROID_BB10_IMAGE, default bb2droid-bb10-build) and a Python with
# the Unicorn package (BB2DROID_EMU_PYTHON, default python3). Intermediates go to
# BB2DROID_COMMON_WORK (default bb10/common/out/work). Says nothing about the phone.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
common=$(cd "$here/.." && pwd)
root=$(cd "$common/../.." && pwd)
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
python=${BB2DROID_EMU_PYTHON:-python3}
work=${BB2DROID_COMMON_WORK:-$common/out/work}
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
[[ -x $ndk/clang ]] || { echo "missing: $ndk/clang" >&2; exit 1; }
"$python" -I -c 'import unicorn' 2> /dev/null || { echo "unicorn is not installed in $python (see the header of this script)" >&2; exit 1; }
mkdir -p "$work/sdk"
work=$(cd "$work" && pwd)

echo "### 1. check-no-sdk-code.py"
check() { python3 -I "$common/check-no-sdk-code.py" "$work/case.map" /sdk "$work/sdk" > "$work/case.out" 2>&1; }
map() { printf 'Archive member included to satisfy reference by file (symbol)\n\n%s\nDiscarded input sections\n\nLinker script and memory map\n\n%s\n' "$1" "$2" > "$work/case.map"; }
expect() {      # expect pass|fail TEXT
    local got=pass; check || got=fail
    [[ $got == "$1" ]] || { echo "FAIL $2: expected $1, got $got"; cat "$work/case.out"; exit 1; }
    echo "PASS $2 ($1)"
}
# A real shared object for the "allowed" case, and a text file with the same kind of name.
printf 'int stub;\n' > "$work/stub.c"
"$ndk/clang" -x c --target=armv7-none-linux-gnueabi -fPIC -c "$work/stub.c" -o "$work/stub.o"
docker run --rm --network none --entrypoint /bin/sh -v "$work:/build" "$image" -euc '
    cd /build && arm-linux-gnueabi-ld.bfd -shared -soname libc.so.3 -o sdk/libc.so.3 stub.o'
printf 'GROUP ( libc.a )\n' > "$work/sdk/libc.so"
clean=$'LOAD bb2droid-start.o\nLOAD tool.o\nLOAD /sdk/libc.so.3\n .text 0x00000100 0x10 tool.o'
map "" "$clean";                                             expect pass "own objects and a reference to the shared library"
map "" "LOAD /sdk/crt1S.o"$'\n'"$clean";                     expect fail "start-up object of the SDK on the link line"
map "" "$clean"$'\n .text 0x00000200 0x8 /sdk/libc.a(x.o)';  expect fail "section taken from an SDK archive"
map "/sdk/libc.a(x.o)"$'\n              tool.o (f)' "$clean"; expect fail "archive member included"
map "" "$clean"$'\nLOAD /usr/lib/gcc-cross/arm-linux-gnueabi/12/libgcc.a'; expect fail "toolchain library on the link line"
map "" "${clean/libc.so.3/libc.so}";                         expect fail "linker script named like a shared library"
map "" "${clean/libc.so.3/libm.so.2}";                       expect fail "shared library that is not on the allowed list"
printf 'not a map\n' > "$work/case.map";                     expect fail "file that is not a link map"

echo "### 2. start-emu.py full (Unicorn $("$python" -I -c 'import unicorn; print(unicorn.__version__)'))"
"$common/build-start.sh" "$ndk" "$work"
flags=(--target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=soft -nostdinc -std=gnu17 -O2 -Wall -Wextra)
"$ndk/clang" -x c "${flags[@]}" -fPIE -c "$here/start-test.c" -o "$work/start-test.o"
"$ndk/clang" -x c "${flags[@]}" -fPIC -c "$here/libc-stub.c" -o "$work/libc-stub.o"
docker run --rm --network none --entrypoint /bin/sh -v "$work:/build" "$image" -euc '
    cd /build
    arm-linux-gnueabi-ld.bfd -shared -soname libc.so.3 -o libc-stub.so libc-stub.o
    arm-linux-gnueabi-ld.bfd -pie --no-undefined --hash-style=both --build-id=none \
        -z relro -z now -z noexecstack -z max-page-size=4096 --dynamic-linker=/usr/lib/ldqnx.so.2 \
        -o start-test bb2droid-start.o bb2droid-start-libc.o start-test.o libc-stub.so'
"$python" -I "$here/start-emu.py" full "$work/start-test"

echo "### 3. start-emu.py handover (built executables)"
built=()
for path in "$root"/bb10/loader/out/handoff-loader "$root"/bb10/tz-watchdog-state/out/tzwdt-state \
    "$root"/bb10/preserved-memory/out/pmem-object "$root"/bb10/physmem-read/out/physmem-read \
    "$root"/bb10/boot-chooser/out/sha256-file "$root"/bb10/boot-chooser-app/out/work/stage/boot-chooser-app \
    "$root"/tools/ram-map/out/ram-map; do
    if [[ -f $path ]]; then built+=("$path"); else echo "NOTE not built, skipped: ${path#"$root"/}"; fi
done
if [[ ${#built[@]} -gt 0 ]]; then
    "$python" -I "$here/start-emu.py" handover "${built[@]}"
fi
echo "### all host tests passed"
