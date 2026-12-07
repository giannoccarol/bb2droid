#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Build a static bt-hci (armhf) for the busybox shell of the test kernel
# configuration, in Docker.
#
#   sh tools/bluetooth-hci/build.sh
#
# Result: out/bt-hci and out/bt-hci.build.txt (compiler, sha256) in this
# folder; OUT=<folder> selects another place.
# A throw-away container of the kernel build image bb2droid-kernel-build (Ubuntu
# 16.04) installs gcc-arm-linux-gnueabihf 5.4 + glibc 2.23 (armhf) and links
# with -static: the program depends on libc only.  Needs the network (apt).
# On the phone: bt-hci -p /path/patch.hcd [-b 3686400] [-B 3000000] [-i 5]
# (see the head of bt-hci.c).
# BB2DROID_KERNEL_IMAGE names another image (default bb2droid-kernel-build).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$HERE/out}
if ! command -v docker >/dev/null 2>&1; then
	PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"; export PATH
fi
IMAGE=${BB2DROID_KERNEL_IMAGE:-bb2droid-kernel-build}
docker image inspect "$IMAGE" >/dev/null 2>&1 || {
	echo "!! image $IMAGE is missing: run kernel/msm8960/build.sh once" >&2; exit 1; }
mkdir -p "$OUT"
OUTABS=$(cd "$OUT" && pwd)

docker run --rm -v "$HERE":/t:ro -v "$OUTABS":/out "$IMAGE" sh -c '
set -eu
apt-get update -qq >/dev/null
apt-get install -y -qq --no-install-recommends gcc-arm-linux-gnueabihf libc6-dev-armhf-cross >/dev/null 2>&1
arm-linux-gnueabihf-gcc -O2 -Wall -Wextra -Werror -static -march=armv7-a -mfpu=vfpv3-d16 -mfloat-abi=hard \
	-o /out/bt-hci /t/bt-hci.c
arm-linux-gnueabihf-strip /out/bt-hci
{
	echo "source_sha256=$(sha256sum /t/bt-hci.c | cut -d" " -f1)"
	echo "gcc=$(arm-linux-gnueabihf-gcc --version | sed -n 1p)"
	echo "libc=$(dpkg-query -W -f="\${Version}" libc6-dev-armhf-cross)"
	echo "file=$(file -b /out/bt-hci 2>/dev/null || true)"
	echo "size=$(stat -c %s /out/bt-hci)"
	echo "sha256=$(sha256sum /out/bt-hci | cut -d" " -f1)"
} > /out/bt-hci.build.txt
cat /out/bt-hci.build.txt
'
