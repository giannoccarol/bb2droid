#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds pmem-object (QNX armle-v7 PIE executable): NDK r23c clang against the BB10 headers, the
# Docker image's ARM ld links it with the project's own start-up code (bb10/common) against the BB10
# sysroot's libc.so.3, which is referred to and not copied. Then checks the linked image
# (imports, privileged instructions, mapping and devctl call sites).
#
#   bb10/preserved-memory/build.sh        (no arguments)
#
# Inputs (git-ignored, under local/ at the repository root), each overridable:
#   DEVICE                         device profile: devices/<DEVICE>/bb10  default classic
#   BB2DROID_BB10_SYSROOT          BB10 NDK target sysroot            default local/bb10-sysroot
#   BB2DROID_NDK_BIN              Android NDK r23c clang bin folder  default local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_STOCK_LIBC          stock libc.so.3 for the import check (skipped with a notice if absent)
#                                                               default local/stock/libc.so.3
#   BB2DROID_BB10_IMAGE   Docker image with arm-linux-gnueabi binutils   default bb2droid-bb10-build
#   BB2DROID_PMEM_WORK             folder for intermediates and listings      default out/work
# Output: out/pmem-object and out/pmem-object.sha256.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0   (no arguments; see the header for overrides)" >&2; exit 2; }
name=pmem-object
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
device_libc=${BB2DROID_STOCK_LIBC:-$root/local/stock/libc.so.3}
work=${BB2DROID_PMEM_WORK:-$src/out/work}
profile=$root/devices/${DEVICE:-classic}/bb10
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
for path in "$qnx/usr/include/sys/neutrino.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang" "$profile/device-profile.h"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
qnx=$(cd "$qnx" && pwd); ndk=$(cd "$ndk" && pwd)
mkdir -p "$work" "$src/out"
work=$(cd "$work" && pwd)

"$ndk/clang" -x c --target=armv7-none-linux-gnueabi -march=armv7-a -marm -mfloat-abi=softfp \
    -U__linux__ -U__linux -D__QNXNTO__ -D__ARM__ -D__LITTLEENDIAN__ -D_QNX_SOURCE -D_C99 \
    -std=gnu17 -O2 -Wall -Wextra -Wno-unused-function -fPIE -nostdlibinc -isystem "$qnx/usr/include" \
    -I "$profile" -c "$src/$name.c" -o "$work/$name.o"
"$root/bb10/common/build-start.sh" "$ndk" "$work"
docker run --rm --network none --entrypoint /bin/sh -v "$work:/build" \
    -v "$qnx/armle-v7/lib:/sdk:ro" "$image" -euc "
    cd /build
    arm-linux-gnueabi-ld.bfd -pie --no-undefined --hash-style=both --build-id=sha1 \
        -z relro -z now -z noexecstack -z max-page-size=4096 --dynamic-linker=/usr/lib/ldqnx.so.2 \
        -Map $name.map -o $name bb2droid-start.o bb2droid-start-libc.o $name.o /sdk/libc.so.3
    arm-linux-gnueabi-objdump -d $name > $name.objdump-bfd.txt"
cp "$work/$name" "$src/out/$name"
chmod 755 "$src/out/$name"
# Nothing from the BB10 SDK may be inside the output: the link map must name only objects built here
# and, from the SDK, the shared library the executable refers to.
python3 -I "$root/bb10/common/check-no-sdk-code.py" "$work/$name.map" /sdk "$qnx/armle-v7/lib"

"$ndk/llvm-readelf" -h -l -d "$src/out/$name" > "$work/$name.readelf.txt"
"$ndk/llvm-readelf" --dyn-syms "$src/out/$name" > "$work/$name.dynsyms.txt"
dis=$work/$name.objdump-bfd.txt
awk '$7 == "UND" && $8 != "" { print $8 }' "$work/$name.dynsyms.txt" | sort > "$work/$name.imports.txt"

# Check 1: imports. Nothing that changes protections, raises privilege, maps device memory by
# another route, loads code or sends a vectored devctl is on the list.
allowed="__get_errno_ptr __sigjmp_prolog _exit _init_libc
 _setjmp atexit close devctl errno exit getpid getuid geteuid lseek memcpy memset mmap64 msync
 munmap open read sigaction sigemptyset siglongjmp snprintf strchr strcmp strerror strlen strncmp
 strstr strtoull time vsnprintf write"
allowed=" $(echo $allowed) "
while read -r symbol; do
    [[ $allowed == *" $symbol "* ]] || { echo "import not on the allow list: $symbol" >&2; exit 1; }
done < "$work/$name.imports.txt"

# Check 2: no privileged or coprocessor instruction anywhere in the image.
if grep -Ew 'mcr|mcrr|mrc|mrs|msr|cpsid|cpsie|cps|svc|smc' "$dis"; then
    echo "privileged instruction found in the image" >&2; exit 1
fi

# Check 3: call sites. mmap64 twice (the read-only mapping in tio_map_ro, the writable one in
# map_rw_object), devctl once (pmem_call).
calls() { grep -c "bl.*<$1@plt>" "$dis" || true; }
body() { awk -v f="<$1>:" 'index($0, f){on=1} on&&/^$/{on=0} on' "$dis"; }
[[ $(calls mmap64) == 2 ]] || { echo "expected 2 mmap64 call sites, found $(calls mmap64)" >&2; exit 1; }
[[ $(calls devctl) == 1 ]] || { echo "expected 1 devctl call site, found $(calls devctl)" >&2; exit 1; }
body tio_map_ro > "$work/$name.tio_map_ro.txt"
body map_rw_object > "$work/$name.map_rw_object.txt"
body pmem_call > "$work/$name.pmem_call.txt"
grep -q 'bl.*<mmap64@plt>' "$work/$name.tio_map_ro.txt" || { echo "tio_map_ro does not call mmap64" >&2; exit 1; }
grep -Eq '#2304\b' "$work/$name.tio_map_ro.txt" || { echo "tio_map_ro: prot 0x900 not found" >&2; exit 1; }
if grep -Eq '#(512|768|2816)\b' "$work/$name.tio_map_ro.txt"; then
    echo "tio_map_ro: a writable prot constant appears" >&2; exit 1
fi
grep -q 'bl.*<mmap64@plt>' "$work/$name.map_rw_object.txt" || { echo "map_rw_object does not call mmap64" >&2; exit 1; }
grep -Eq '#2816\b' "$work/$name.map_rw_object.txt" || { echo "map_rw_object: prot 0xB00 not found" >&2; exit 1; }
grep -q 'bl.*<devctl@plt>' "$work/$name.pmem_call.txt" || { echo "pmem_call does not call devctl" >&2; exit 1; }

# Check 4: devctl command words. The two callers load 0xC0980501 and 0xC0980502 (movw/movt) and
# nothing else with the 0xC098 high half exists; pmem_call itself range-checks the command
# (dcmd - 0xC0980501 <= 1, which the compiler writes as dcmd + 0x3F67FAFF).
high=$(grep -c 'movt.*#49304\b' "$dis" || true)
low=$(grep -B3 'movt.*#49304\b' "$dis" | grep -Eo 'movw.*#128[12]\b' | grep -Eo '128[12]' | sort | tr '\n' ' ')
[[ $high == 2 && $low == "1281 1282 " ]] || {
    echo "devctl command words: expected exactly 0xC0980501 and 0xC0980502, found high=$high low=$low" >&2; exit 1; }
grep -q 'movw.*#64255\b' "$work/$name.pmem_call.txt" && grep -q 'movt.*#16231\b' "$work/$name.pmem_call.txt" || {
    echo "pmem_call: the command range check was not found" >&2; exit 1; }
if grep -Ev 'movt.*#49304\b' "$dis" | grep -Eqi '\bc098050[0-9a-f]\b'; then
    echo "an unexpected devctl literal appears in the image" >&2; exit 1
fi
echo "devctl command words: c0980501 c0980502"

# Check 5: every import exists in the stock device libc (a copy without section headers).
if [[ -f $device_libc ]]; then
    python3 -I "$root/bb10/common/qnxsyms.py" "$device_libc" |
        awk '$4 == "DEF" { print $6 }' | sort -u > "$work/device-libc.exports.txt"
    missing=$(comm -23 "$work/$name.imports.txt" "$work/device-libc.exports.txt")
    [[ -z $missing ]] || { echo "not exported by the device libc: $missing" >&2; exit 1; }
    echo "imports: $(wc -l < "$work/$name.imports.txt" | tr -d ' ') symbols, all in the device libc"
else
    echo "notice: $device_libc not found, import check against the stock libc skipped" >&2
fi
(cd "$src/out" && shasum -a 256 $name | tee $name.sha256 && cksum $name)
