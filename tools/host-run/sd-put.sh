#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Write freshly built Android images to the microSD card through BB10, without taking the card
# out. BB10 must be up with SSH and the card in the phone; the card must already have the layout
# installer/sdcard creates. The card's first partition is unmounted on BB10.
#
# usage: sd-put.sh system|vendor|wipe-data [N]
#   system     the first 1280 MiB of system.img → card MiB 260. Enough when the image's used
#              blocks end below that; if a build puts data further into the 3 GiB system area,
#              write those pieces with installer/sdcard/sdcard-write.sh.
#   vendor     vendor.img → card MiB 3332
#   wipe-data  zero 1 MiB at card MiB 3588, the head of the data partition. The next Android
#              boot then formats /data: accounts, apps and Wi-Fi settings are lost.
#   N          suffix for this boot's trusted copy of sdcard-put (default 20; BB10's path-trust
#              list resets on every boot)
# env:
#   BB2DROID_SSH    root SSH helper (required, see common.sh)
#   BB2DROID_SD_CARD_MIB   size of the card in MiB (required). The phone-side script refuses a write
#                     beyond it. Read it once with: sh sdcard-put.sh size /dev/emmc/sd0  (on the phone)
#   BB2DROID_IMAGE_DIR     folder holding system.img and vendor.img. Default: read them from the
#                     Docker volume bb2droid-android-out (BB2DROID_ANDROID_OUT_VOLUME) with the image named by BB2DROID_ANDROID_IMAGE
#                     (default bb2droid-android-build), as android/build leaves them.
# The checksum of each piece is computed from the image itself and checked by the phone side.
. "$(dirname "$0")/common.sh"
WHAT=$1; N=${2:-20}
case $WHAT in system|vendor|wipe-data) ;; *) sed -n '5,25p' "$SELF"; exit 2 ;; esac
need_ssh
CARD=${BB2DROID_SD_CARD_MIB:?set BB2DROID_SD_CARD_MIB to the card size in MiB (see the header)}
PUT=/var/rootdata/bb2droid/sdcard-put.r$N
if [ -n "$BB2DROID_IMAGE_DIR" ]; then
	I=$BB2DROID_IMAGE_DIR
	img() { sh -c "$1"; }
	sha() { shasum -a 256 "$1"; }
else
	I=/out/target/product/classic
	img() { docker run --rm -i --platform linux/amd64 -v "${BB2DROID_ANDROID_OUT_VOLUME:-bb2droid-android-out}":/out:ro "${BB2DROID_ANDROID_IMAGE:-bb2droid-android-build}:latest" sh -c "$1"; }
	sha() { img "sha256sum $1"; }
fi
sum() { img "$1 | cksum" | awk '{print $1}'; }
"$RSSH" "cd /var/rootdata/bb2droid; rm -f sdcard-put.r*; cp sdcard-put.sh sdcard-put.r$N; chmod 755 sdcard-put.r$N; /proc/boot/pathtrust \"!$PUT\"; umount /accounts/1000/removable/sdcard 2>/dev/null; mount | grep -c sd0" </dev/null
case $WHAT in
system)
	sha $I/system.img | cut -c1-16
	c=$(sum "head -c 1073741824 $I/system.img")
	img "head -c 1073741824 $I/system.img" | "$RSSH" "sh $PUT put /dev/emmc/sd0 260 1024 $c 1073741824 $CARD" 2>&1 | tail -n 1
	c=$(sum "dd if=$I/system.img bs=1048576 skip=1024 count=256 2>/dev/null")
	img "dd if=$I/system.img bs=1048576 skip=1024 count=256 2>/dev/null" | "$RSSH" "sh $PUT put /dev/emmc/sd0 1284 256 $c 268435456 $CARD" 2>&1 | tail -n 1
	;;
vendor)
	sha $I/vendor.img | cut -c1-16
	c=$(sum "cat $I/vendor.img")
	img "cat $I/vendor.img" | "$RSSH" "sh $PUT put /dev/emmc/sd0 3332 256 $c 268435456 $CARD" 2>&1 | tail -n 1
	;;
wipe-data)
	head -c 1048576 /dev/zero | "$RSSH" "sh $PUT put /dev/emmc/sd0 3588 1 3018728591 1048576 $CARD" 2>&1 | tail -n 1
	;;
esac
date
