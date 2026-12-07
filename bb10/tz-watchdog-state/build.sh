#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds tzwdt-state (QNX armle-v7 PIE executable): NDK r23c clang against the BB10 headers, the
# Docker image's ARM ld links it with the project's own start-up code (bb10/common) against the BB10
# sysroot's libc.so.3, which is referred to and not copied. Then checks the linked image
# (imports, privileged instructions, open and devctl call sites, strings).
#
#   bb10/tz-watchdog-state/build.sh        (no arguments)
#
# Inputs (git-ignored, under local/ at the repository root), each overridable:
#   DEVICE                         device profile: devices/<DEVICE>/bb10  default classic
#   BB2DROID_BB10_SYSROOT          BB10 NDK target sysroot            default local/bb10-sysroot
#   BB2DROID_NDK_BIN              Android NDK r23c clang bin folder  default local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_STOCK_LIBC          stock libc.so.3 for the import check (skipped with a notice if absent)
#                                                               default local/stock/libc.so.3
#   BB2DROID_BB10_IMAGE   Docker image with arm-linux-gnueabi binutils   default bb2droid-bb10-build
#   BB2DROID_TZWDT_WORK             folder for intermediates and listings      default out/work
# Output: out/tzwdt-state and out/tzwdt-state.sha256.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0   (no arguments; see the header for overrides)" >&2; exit 2; }
name=tzwdt-state
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
device_libc=${BB2DROID_STOCK_LIBC:-$root/local/stock/libc.so.3}
work=${BB2DROID_TZWDT_WORK:-$src/out/work}
profile=$root/devices/${DEVICE:-classic}/bb10
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
for path in "$qnx/usr/include/sys/procfs.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang" "$profile/tzwdt-firmware-profile.h"; do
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

"$ndk/llvm-strings" -a "$src/out/$name" > "$work/$name.strings.txt"
"$ndk/llvm-readelf" -h -l -d "$src/out/$name" > "$work/$name.readelf.txt"
"$ndk/llvm-readelf" --dyn-syms "$src/out/$name" > "$work/$name.dynsyms.txt"
dis=$work/$name.objdump-bfd.txt
awk '$7 == "UND" && $8 != "" { print $8 }' "$work/$name.dynsyms.txt" | sort > "$work/$name.imports.txt"

# Check 1: imports. No mmap, no signal sending, no process control, no message passing, no ioctl,
# nothing that loads code. No compiler runtime helpers either (the phone's libc has none): the
# source avoids floating point and 64-bit division.
allowed="__get_errno_ptr _exit _init_libc atexit bcmp
 clock_gettime close closedir devctl errno exit fstat fsync geteuid lseek lseek64 memcmp memcpy
 memset nanosleep open opendir read readdir snprintf strcmp strerror strlen strncmp strrchr strstr
 strtol strtoul sysconf time vsnprintf write"
allowed=" $(echo $allowed) "
while read -r symbol; do
    [[ $allowed == *" $symbol "* ]] || { echo "import not on the allow list: $symbol" >&2; exit 1; }
done < "$work/$name.imports.txt"

# Check 2: no privileged or coprocessor instruction anywhere in the image (no smc in particular).
if grep -Ew 'mcr|mcrr|mrc|mrs|msr|cpsid|cpsie|cps|svc|smc' "$dis"; then
    echo "privileged instruction found in the image" >&2; exit 1
fi

# Check 3: call sites. open twice (ro_open: O_RDONLY; out_open: the log and export files), devctl
# once (proc_query), opendir once.
# (tail calls show up as a plain "b")
calls() { grep -Ec "[[:space:]]bl?[[:space:]].*<$1@plt>" "$dis" || true; }
body() { awk -v f="<$1>:" 'index($0, f){on=1} on&&/^$/{on=0} on' "$dis"; }
[[ $(calls open) == 2 ]] || { echo "expected 2 open call sites, found $(calls open)" >&2; exit 1; }
[[ $(calls devctl) == 1 ]] || { echo "expected 1 devctl call site, found $(calls devctl)" >&2; exit 1; }
[[ $(calls opendir) == 1 ]] || { echo "expected 1 opendir call site, found $(calls opendir)" >&2; exit 1; }
body ro_open > "$work/$name.ro_open.txt"
body out_open > "$work/$name.out_open.txt"
body proc_query > "$work/$name.proc_query.txt"
grep -Eq '[[:space:]]bl?[[:space:]].*<open@plt>' "$work/$name.ro_open.txt" || { echo "ro_open does not call open" >&2; exit 1; }
grep -Eq 'mov[[:space:]]+r1, #0\b' "$work/$name.ro_open.txt" || { echo "ro_open: flags are not the constant O_RDONLY" >&2; exit 1; }
grep -Eq '[[:space:]]bl?[[:space:]].*<open@plt>' "$work/$name.out_open.txt" || { echo "out_open does not call open" >&2; exit 1; }
grep -q 'bl.*<fstat@plt>' "$work/$name.out_open.txt" || { echo "out_open does not check the file type" >&2; exit 1; }
grep -Eq '[[:space:]]bl?[[:space:]].*<devctl@plt>' "$work/$name.proc_query.txt" || { echo "proc_query does not call devctl" >&2; exit 1; }

# Check 4: devctl command words. proc_query compares against the three query commands; each has
# direction "from device" (0x4000xxxx), and proc_query holds the image's only devctl call (check 3).
for want in 0x40100803 0x40300814 0x40500817; do
    lo=$((want & 0xffff)); hi=$((want >> 16))
    grep -Eq "movw[a-z]*[[:space:]].*#$lo\b" "$work/$name.proc_query.txt" && grep -Eq "movt[a-z]*[[:space:]].*#$hi\b" "$work/$name.proc_query.txt" || {
        echo "proc_query: command $want not found in the whitelist" >&2; exit 1; }
done
echo "devctl command words: 40100803 40300814 40500817"

# Check 5: strings. The tool names no device node; /proc and the output folder only.
if grep -E '^/dev/|trustzone$' "$work/$name.strings.txt" | grep -v 'trustzone-msm8x60'; then
    echo "an unexpected device path appears in the image" >&2; exit 1
fi

# Check 6: every import exists in the phone's stock libc (a copy without section headers).
if [[ -f $device_libc ]]; then
    python3 -I "$root/bb10/common/qnxsyms.py" "$device_libc" |
        awk '$4 == "DEF" { print $6 }' | sort -u > "$work/device-libc.exports.txt"
    missing=$(comm -23 "$work/$name.imports.txt" "$work/device-libc.exports.txt")
    [[ -z $missing ]] || { echo "not exported by the stock libc: $missing" >&2; exit 1; }
    echo "imports: $(wc -l < "$work/$name.imports.txt" | tr -d ' ') symbols, all in the stock libc"
else
    echo "notice: stock libc.so.3 not found at $device_libc, import check skipped" >&2
fi
(cd "$src/out" && shasum -a 256 $name | tee $name.sha256 && cksum $name)
