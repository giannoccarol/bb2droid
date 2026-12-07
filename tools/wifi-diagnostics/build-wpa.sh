#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Builds a static wpa_supplicant (armhf) in Docker for the diagnostic Wi-Fi ramdisk.
#
#   sh tools/wifi-diagnostics/build-wpa.sh
#
# Output: tools/wifi-diagnostics/out/wpa_supplicant and wpa_supplicant.build.txt (override the
# folder with OUT).
#
# Why: joining a WPA2-PSK access point from the diagnostic shell, far enough to see DHCP and a
#   ping, needs a program that does the 4-way handshake ("iw connect" only handles open and
#   WEP networks). Android brings its own wpa_supplicant; this one is for the bare kernel.
# Configuration: nl80211 driver, WPA/WPA2-PSK only. No EAP or TLS, no control socket
#   (ctrl_interface), no P2P, WPS or AP mode. The built-in ("internal") crypto is used, so
#   OpenSSL is not needed. libnl 3.2.25 is built with --disable-pthreads (see build-iw.sh).
# Sources and their sha256 are pinned in wpa.source and iw.source: wpa_supplicant 2.10
#   (BSD-3-Clause), libnl 3.2.25 (LGPL-2.1).
# Needs network access (apt, github.com, w1.fi). Does not touch the phone.
# The container is based on the bb2droid-kernel-build image (BB2DROID_KERNEL_IMAGE names another).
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
. /tool/wpa.source
apt-get update -qq >/dev/null
apt-get install -y -qq --no-install-recommends gcc-arm-linux-gnueabihf libc6-dev-armhf-cross \
	pkg-config curl flex bison >/dev/null 2>&1
cd /tmp
curl -fsSL -o libnl.tar.gz "$LIBNL_URL"
curl -fsSL -o wpa.tar.gz "$WPA_URL"
echo "$LIBNL_SHA256  libnl.tar.gz" | sha256sum -c - >/dev/null || { echo "!! libnl sha256 mismatch" >&2; exit 1; }
echo "$WPA_SHA256  wpa.tar.gz" | sha256sum -c - >/dev/null || { echo "!! wpa_supplicant sha256 mismatch: $(sha256sum wpa.tar.gz)" >&2; exit 1; }
mkdir libnl wpa && tar xf libnl.tar.gz -C libnl --strip-components=1 && tar xf wpa.tar.gz -C wpa --strip-components=1
cd /tmp/libnl
./configure --host=arm-linux-gnueabihf CC=arm-linux-gnueabihf-gcc --prefix=/opt/nl \
	--enable-static --disable-shared --disable-cli --disable-pthreads >/tmp/libnl-configure.log 2>&1 || { tail -20 /tmp/libnl-configure.log; exit 1; }
make -j4 >/tmp/libnl-make.log 2>&1 || { tail -30 /tmp/libnl-make.log; exit 1; }
make install >/dev/null 2>&1
export PKG_CONFIG_LIBDIR=/opt/nl/lib/pkgconfig
cd /tmp/wpa/wpa_supplicant
cat > .config <<CFG
CONFIG_DRIVER_NL80211=y
CONFIG_LIBNL32=y
CONFIG_TLS=internal
CONFIG_INTERNAL_LIBTOMMATH=y
CONFIG_INTERNAL_LIBTOMMATH_FAST=y
CONFIG_BACKEND=file
CONFIG_NO_CONFIG_WRITE=y
CONFIG_DEBUG_FILE=y
CONFIG_OS=unix
CONFIG_ELOOP=eloop
CONFIG_L2_PACKET=linux
CFG
LDFLAGS="-static -L/opt/nl/lib" EXTRALIBS=-lm make CC=arm-linux-gnueabihf-gcc wpa_supplicant >/tmp/wpa-make.log 2>&1 || { tail -40 /tmp/wpa-make.log; exit 1; }
arm-linux-gnueabihf-strip wpa_supplicant
cp wpa_supplicant /out/wpa_supplicant
{
	echo "wpa_supplicant=$WPA_URL"
	echo "wpa_tar_sha256=$WPA_SHA256"
	echo "libnl=$LIBNL_URL"
	echo "libnl_tar_sha256=$LIBNL_SHA256"
	echo "libnl_configure=--enable-static --disable-shared --disable-cli --disable-pthreads"
	echo "config=$(tr "\n" " " < .config)"
	echo "cc=$(arm-linux-gnueabihf-gcc --version | sed -n 1p)"
	echo "libc=$(dpkg-query -W -f "\${Version}" libc6-dev-armhf-cross)"
	echo "wpa_supplicant_size=$(stat -c %s wpa_supplicant)"
	echo "wpa_supplicant_sha256=$(sha256sum wpa_supplicant | cut -d" " -f1)"
} > /out/wpa_supplicant.build.txt
cat /out/wpa_supplicant.build.txt
'
echo "== $OUT/wpa_supplicant"
