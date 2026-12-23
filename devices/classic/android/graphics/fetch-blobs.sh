#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Download the Adreno 225 user-space driver (Qualcomm "V@45.0", CL 3869936, built for
# Android 4.4) into the git-ignored local/ folder.
#
# The driver files are proprietary to their vendors and are NOT part of this repository.
# This script fetches them, at pinned commits, from a public repository of vendor files
# that states no licence terms. Whether you may download and use them is for you to decide;
# see README.md in this folder.
#
# Source: https://github.com/AdrianDC/proprietary_vendor_sony, folder blue-common
#   d982f4e25dee : the tree just before that repository modified eglsubAndroid.so, i.e. the
#                  driver as shipped
#   98e1d35dcbf1 : "blue: use fusion3 4.4 adreno driver"; has yamato_*.fw
#   9f5a81ba2ec1 : head of lineage-18.1 (libstlport.so, and the already modified
#                  eglsubAndroid.so that patch-blobs.sh compares its result with)
#
# Usage: fetch-blobs.sh [destination]   (default: <repository>/local/gpu-driver)
# Files that are already present and not empty are not downloaded again. Every file is
# checked against blobs-original.sha256.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"
DEST="${1:-$REPO_ROOT/local/gpu-driver}"

RAW=https://raw.githubusercontent.com
SONY=AdrianDC/proprietary_vendor_sony
C_ORIG=d982f4e25dee89e48dd6f3f1705a970b2c084107
C_KK=98e1d35dcbf1cce8eacca19b857eb14d4f41232a
C_18=9f5a81ba2ec1a3f95e5869678ee7ea0fedbc794a

get() { # url out
    mkdir -p "$(dirname "$2")"
    if [ -s "$2" ]; then return 0; fi
    # By hand, not with --remove-on-error, which curl has only since 7.83: a download that stopped half way must not
    # be taken for the file at the next run.
    curl -sfL --retry 3 --max-time 300 -o "$2" "$1" || { rm -f "$2"; echo "download failed: $1" >&2; return 1; }
}

ORIG="$DEST/original"
while read -r commit path; do
    [ -z "$commit" ] && continue
    get "$RAW/$SONY/$commit/blue-common/proprietary/$path" "$ORIG/$path"
done <<EOF
$C_ORIG etc/firmware/a225_pfp.fw
$C_ORIG etc/firmware/a225_pm4.fw
$C_ORIG etc/firmware/a225p5_pm4.fw
$C_ORIG etc/firmware/leia_pfp_470.fw
$C_ORIG etc/firmware/leia_pm4_470.fw
$C_KK etc/firmware/yamato_pfp.fw
$C_KK etc/firmware/yamato_pm4.fw
$C_ORIG vendor/lib/egl/eglsubAndroid.so
$C_ORIG vendor/lib/egl/libEGL_adreno.so
$C_ORIG vendor/lib/egl/libGLESv1_CM_adreno.so
$C_ORIG vendor/lib/egl/libGLESv2_adreno.so
$C_ORIG vendor/lib/egl/libGLESv2S3D_adreno.so
$C_ORIG vendor/lib/egl/libq3dtools_adreno.so
$C_ORIG vendor/lib/libC2D2.so
$C_ORIG vendor/lib/libadreno_utils.so
$C_ORIG vendor/lib/libc2d2_a3xx.so
$C_ORIG vendor/lib/libc2d2_z180.so
$C_ORIG vendor/lib/libgsl.so
$C_ORIG vendor/lib/libllvm-a3xx.so
$C_ORIG vendor/lib/libllvm-arm.so
$C_ORIG vendor/lib/libsc-a2xx.so
$C_ORIG vendor/lib/libsc-a3xx.so
$C_18 vendor/lib/libstlport.so
EOF

# Reference copy: eglsubAndroid.so as that repository published it after its own
# modification. patch-blobs.sh checks that its result is byte-identical to this file.
get "$RAW/$SONY/$C_18/blue-common/proprietary/vendor/lib/egl/eglsubAndroid.so" \
    "$DEST/reference/vendor/lib/egl/eglsubAndroid.so"

echo "checking sha256 against $HERE/blobs-original.sha256"
( cd "$ORIG" && shasum -a 256 -c "$HERE/blobs-original.sha256" )
echo "done: $DEST"
