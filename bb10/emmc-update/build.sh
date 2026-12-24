#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds emmc-update (QNX armle-v7 PIE executable): NDK r23c clang against the BB10 headers, the Docker
# image's ARM ld links it with the project's own start-up code (bb10/common) against the BB10
# sysroot's libc.so.3, which is referred to and not copied. Then checks the linked image (imports,
# privileged instructions, the call sites that could change anything).
#
#   bb10/emmc-update/build.sh     (no arguments)
#
# Inputs (git-ignored, under local/ at the repository root), each overridable:
#   DEVICE                         device profile: devices/<DEVICE>/bb10  default classic
#   BB2DROID_BB10_SYSROOT          BB10 NDK target sysroot            default local/bb10-sysroot
#   BB2DROID_NDK_BIN              Android NDK r23c clang bin folder  default local/android-ndk-r23c/toolchains/llvm/prebuilt/<host>/bin
#   BB2DROID_STOCK_LIBC          stock libc.so.3 for the import check (skipped with a notice if absent)
#                                                               default local/stock/libc.so.3
#   BB2DROID_BB10_IMAGE   Docker image with arm-linux-gnueabi binutils   default bb2droid-bb10-build
#   BB2DROID_EMMCUPDATE_WORK          folder for intermediates and listings      default out/work
# Output: out/emmc-update and out/emmc-update.sha256.
set -euo pipefail
[[ $# == 0 ]] || { echo "Usage: $0   (no arguments; see the header for overrides)" >&2; exit 2; }
name=emmc-update
src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
qnx=${BB2DROID_BB10_SYSROOT:-$root/local/bb10-sysroot}
host=$(uname -s | tr '[:upper:]' '[:lower:]')-x86_64
ndk=${BB2DROID_NDK_BIN:-$root/local/android-ndk-r23c/toolchains/llvm/prebuilt/$host/bin}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
device_libc=${BB2DROID_STOCK_LIBC:-$root/local/stock/libc.so.3}
work=${BB2DROID_EMMCUPDATE_WORK:-$src/out/work}
profile=$root/devices/${DEVICE:-classic}/bb10
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
for path in "$qnx/usr/include/sys/neutrino.h" "$qnx/armle-v7/lib/libc.so.3" "$ndk/clang" "$profile/device-profile.h"; do
    [[ -e $path ]] || { echo "missing: $path" >&2; exit 1; }
done
qnx=$(cd "$qnx" && pwd -P); ndk=$(cd "$ndk" && pwd)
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

# Check 1: imports. Nothing that maps memory, truncates, renames, changes protections or privilege,
# or sends a devctl with a vector of parts is on the list, so a new import fails the build.
# pwrite64() and unlink() are tied to one function each below. bcmp is what clang makes of
# memcmp(...) != 0.
allowed="__get_errno_ptr _exit _init_libc atexit bcmp close devctl errno exit free fstat64 fsync
 geteuid getpid getuid lstat64 malloc memcmp memcpy memset open pread64 pwrite64 read sigaction sigemptyset
 siglongjmp snprintf stat64 strchr strcmp strerror strlen strncmp strtoull time unlink vsnprintf write"
allowed=" $(echo $allowed) "
while read -r symbol; do
    [[ $allowed == *" $symbol "* ]] || { echo "import not on the allow list: $symbol" >&2; exit 1; }
done < "$work/$name.imports.txt"

# Check 2: no privileged or coprocessor instruction anywhere in the image.
if grep -Ew 'mcr|mcrr|mrc|mrs|msr|cpsid|cpsie|cps|svc|smc' "$dis"; then
    echo "privileged instruction found in the image" >&2; exit 1
fi

# Check 3: call sites.
calls() { grep -c "bl.*<$1@plt>" "$dis" || true; }
# Which functions hold a call to <symbol>, one per line (a function with two calls is named twice).
callers() { awk -v sym="<$1@plt>" '/^[0-9a-f]+ <.*>:$/ { fn = $2 } index($0, sym) && /\tbl/ { print fn }' "$dis" | sort; }
# devctl: one, the question whether an image file is in in-place mode.
[[ $(calls devctl) == 1 ]] || { echo "expected 1 devctl call site, found $(calls devctl)" >&2; exit 1; }
# pwrite64: only write_run, whose descriptor comes from open_image (system.img or vendor.img).
[[ $(callers pwrite64) == "<write_run>:" ]] || { echo "pwrite64 called outside write_run: $(callers pwrite64)" >&2; exit 1; }
# write: toolio's output, and write_new, whose descriptor comes from create_new.
bad=$(callers write | grep -Ev '^<(tio_put|out|write_new)>:$' || true)
[[ -z $bad ]] || { echo "write called outside toolio's output and write_new: $bad" >&2; exit 1; }
# unlink: only what create_new made and could not be finished.
[[ $(callers unlink) == "<drop_new>:" ]] || { echo "unlink called outside drop_new: $(callers unlink)" >&2; exit 1; }
# open: the flags of every call site are set just before it, and only four values are allowed:
# 32768 (0x8000, O_RDONLY|O_LARGEFILE), 297 (0x129, toolio's log: O_WRONLY|O_CREAT|O_APPEND|O_SYNC,
# a regular file, see main), 34049 (0x8501, O_WRONLY|O_CREAT|O_EXCL|O_LARGEFILE in create_new: a new
# file in the stage folder, opens nothing that exists) and 32769 (0x8001, O_WRONLY|O_LARGEFILE in
# open_image: one of two constant names, no create, no truncation, after lstat64 found a regular
# file). Each writable value appears once in the image.
python3 -I - "$dis" <<'PY' || exit 1
import re, sys
lines = open(sys.argv[1]).read().splitlines()
allowed = {"#32768": None, "#297": "<tio_begin>:", "#34049": "<create_new>:", "#32769": "<open_image>:"}
function, sites, bad = "", 0, []
for number, line in enumerate(lines):
    head = re.match(r"^[0-9a-f]+ (<.*>:)$", line)
    if head:
        function = head.group(1)
    if not re.search(r"\tbl\t.*<open@plt>", line):
        continue
    sites += 1
    flags = None
    for before in reversed(lines[max(0, number - 8):number]):
        set_r1 = re.search(r"\t(?:mov|movw)\tr1, (#\d+)", before)
        if set_r1:
            flags = set_r1.group(1)
            break
        if re.search(r"\t\w+\tr1, ", before) and not re.search(r"\tstr\w*\tr1, ", before):
            break
    if flags not in allowed:
        bad.append("%s %s: flags %s" % (function, line.split(":")[0].strip(), flags))
    elif allowed[flags] and allowed[flags] != function and not (flags == "#297" and function == "<main>:"):
        bad.append("%s: flags %s outside %s" % (function, flags, allowed[flags]))
for value in ("#297", "#34049", "#32769"):
    if sum(1 for line in lines if re.search(r"\tmovw?\tr1, %s\b" % value, line)) != 1:
        bad.append("flags %s set more than once" % value)
if bad:
    print("open call sites: " + "; ".join(bad), file=sys.stderr)
    sys.exit(1)
print("open call sites: %d, flags only O_RDONLY, the log, create_new's and open_image's" % sites)
PY

# Check 4: every import exists in the stock device libc (a copy without section headers).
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
