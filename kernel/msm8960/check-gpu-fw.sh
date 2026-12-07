#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Verify the Adreno 225 microcode the user has placed in local/gpu-firmware
# against gpu-fw.sha256.  q20_android_test_defconfig builds these files into
# the kernel (CONFIG_EXTRA_FIRMWARE); they are not part of the repository.
# README.md ("GPU microcode") says where each file can be obtained.
#
#   kernel/msm8960/check-gpu-fw.sh [folder]
#
# The folder defaults to $GPU_FW_DIR, then to local/gpu-firmware at the
# repository root.  Nothing is copied, downloaded or modified.
# Exit status: 0 when every file is present and matches, 1 otherwise.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
DIR=${1:-${GPU_FW_DIR:-$ROOT/local/gpu-firmware}}
if [ ! -d "$DIR" ]; then
    echo "microcode folder does not exist: $DIR" >&2
    echo "create it and put the files listed in gpu-fw.sha256 there (see README.md, \"GPU microcode\")" >&2
    exit 1
fi
bad=0
while read -r sum name; do
    if [ ! -f "$DIR/$name" ]; then
        echo "MISSING  $name"
        bad=1
        continue
    fi
    got=$(shasum -a 256 "$DIR/$name" | cut -d' ' -f1)
    if [ "$got" = "$sum" ]; then
        echo "ok       $name $(wc -c < "$DIR/$name" | tr -d ' ') bytes $sum"
    else
        echo "MISMATCH $name: sha256 $got, gpu-fw.sha256 has $sum"
        bad=1
    fi
done < "$HERE/gpu-fw.sha256"
if [ "$bad" != 0 ]; then
    echo "microcode in $DIR is incomplete or differs from gpu-fw.sha256" >&2
    exit 1
fi
echo "all files in $DIR match gpu-fw.sha256"
