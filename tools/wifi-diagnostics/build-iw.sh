#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds a static iw (armhf) in Docker for the diagnostic Wi-Fi ramdisk.
#
#   sh tools/wifi-diagnostics/build-iw.sh
#
# Output: tools/wifi-diagnostics/out/iw and iw.build.txt (override the folder with OUT).
#
# Why iw: the diagnostic kernel enables CFG80211 without the wireless extensions
#   (CONFIG_CFG80211_WEXT is off) and busybox has no nl80211 tool. bcmdhd reports scans only
#   through nl80211 (NL80211_CMD_TRIGGER_SCAN / GET_SCAN).
# Sources and their sha256 are pinned in iw.source: libnl 3.2.25 (LGPL-2.1) and iw 4.9 (ISC).
#   Both are built from source and linked statically (the libnl-3-dev package of Ubuntu 16.04
#   has no .a). The compiler is gcc-arm-linux-gnueabihf 5.4 with glibc 2.23 from Ubuntu 16.04;
#   the resulting ELF needs kernel 3.2.0 or later, and the phone runs 3.4.
# libnl is configured with --disable-pthreads. With pthread locks linked statically, iw does
#   all its work and then waits for ever on the port lock (a futex) inside nl_socket_free():
#   its output stays in the 4 KiB stdio buffer and the process never ends, which looks like a
#   scan that never finishes and an empty "iw reg get". iw has no threads, so it needs no locks.
# The container is based on the bb2droid-kernel-build image and is thrown away afterwards (--rm);
#   packages are installed only inside it. Needs network access (apt, github.com, kernel.org).
#   Does not touch the phone. BB2DROID_KERNEL_IMAGE names another image.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$HERE/out}
if ! command -v docker >/dev/null 2>&1; then
	PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"; export PATH
fi
IMAGE=${BB2DROID_KERNEL_IMAGE:-bb2droid-kernel-build}
docker image inspect "$IMAGE" >/dev/null 2>&1 || {
	echo "!! Docker image $IMAGE not found. Run kernel/msm8960/build.sh once to create it" >&2; exit 1; }
mkdir -p "$OUT"
OUTABS=$(cd "$OUT" && pwd)

docker run --rm -v "$HERE":/tool:ro -v "$OUTABS":/out "$IMAGE" sh -c '
set -eu
. /tool/iw.source
apt-get update -qq >/dev/null
apt-get install -y -qq --no-install-recommends gcc-arm-linux-gnueabihf libc6-dev-armhf-cross \
	pkg-config curl flex bison >/dev/null 2>&1
cd /tmp
curl -fsSL -o libnl.tar.gz "$LIBNL_URL"
curl -fsSL -o iw.tar.xz "$IW_URL"
echo "$LIBNL_SHA256  libnl.tar.gz" | sha256sum -c - >/dev/null || { echo "!! libnl sha256 mismatch" >&2; exit 1; }
echo "$IW_SHA256  iw.tar.xz" | sha256sum -c - >/dev/null || { echo "!! iw sha256 mismatch" >&2; exit 1; }
mkdir libnl iw && tar xf libnl.tar.gz -C libnl --strip-components=1 && tar xf iw.tar.xz -C iw --strip-components=1
cd /tmp/libnl
./configure --host=arm-linux-gnueabihf CC=arm-linux-gnueabihf-gcc --prefix=/opt/nl \
	--enable-static --disable-shared --disable-cli --disable-pthreads >/tmp/libnl-configure.log 2>&1 || { tail -20 /tmp/libnl-configure.log; exit 1; }
make -j4 >/tmp/libnl-make.log 2>&1 || { tail -30 /tmp/libnl-make.log; exit 1; }
make install >/dev/null 2>&1
cd /tmp/iw
PKG_CONFIG_LIBDIR=/opt/nl/lib/pkgconfig make CC=arm-linux-gnueabihf-gcc LDFLAGS=-static \
	LIBS="-L/opt/nl/lib -lnl-genl-3 -lnl-3 -lm" >/tmp/iw-make.log 2>&1 || { tail -30 /tmp/iw-make.log; exit 1; }
arm-linux-gnueabihf-strip iw
cp iw /out/iw
{
	echo "iw=$IW_URL"
	echo "iw_tar_sha256=$IW_SHA256"
	echo "libnl=$LIBNL_URL"
	echo "libnl_tar_sha256=$LIBNL_SHA256"
	echo "cc=$(arm-linux-gnueabihf-gcc --version | sed -n 1p)"
	echo "libc=$(dpkg-query -W -f "\${Version}" libc6-dev-armhf-cross)"
	echo "iw_size=$(stat -c %s iw)"
	echo "iw_sha256=$(sha256sum iw | cut -d" " -f1)"
	echo "libnl_configure=--enable-static --disable-shared --disable-cli --disable-pthreads"
	echo "iw_version=$(./iw --version 2>/dev/null || echo "(cannot run on this host)")"
} > /out/iw.build.txt
cat /out/iw.build.txt
'
echo "== $OUT/iw"
