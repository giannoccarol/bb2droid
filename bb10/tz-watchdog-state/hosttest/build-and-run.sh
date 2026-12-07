#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Logic test of tzwdt-state on the host:
#
#   bb10/tz-watchdog-state/hosttest/build-and-run.sh
#
# mkfake.py lays out fake /proc trees from the stock bide-msm8x60, trustzone-msm8x60 and libc.so.3
# files and computes the expected digests with hashlib; tzwdt-state is then built natively for Linux
# against shim/shim.h inside the bb2droid-bb10-build container (gcc) and cases.sh runs there.
# It says nothing about QNX procfs or about TrustZone.
#
# The three stock files belong to the BB10 firmware (10.3.3.3216, the build tzwdt-firmware-profile.h
# describes) and cannot be part of this repository. Copy them from your own phone's /proc/boot:
#   BB2DROID_STOCK_DIR          folder that holds them                 default local/stock
#   BB2DROID_TZWDT_HOSTTEST_WORK   folder for the fake trees and the test binary   default out/work/hosttest
#   BB2DROID_BB10_IMAGE      Docker image with gcc                  default bb2droid-bb10-build
# Without the files the test is skipped with a notice (exit status 0). The fake trees contain
# copies of the stock files, so they are removed again when the test ends. Output goes to stdout
# only.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/.." && pwd)
root=$(cd "$src/../.." && pwd)
stock=${BB2DROID_STOCK_DIR:-$root/local/stock}
work=${BB2DROID_TZWDT_HOSTTEST_WORK:-$src/out/work/hosttest}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
profile=$root/devices/${DEVICE:-classic}/bb10
for name in bide-msm8x60 trustzone-msm8x60 libc.so.3; do
    if [[ ! -f $stock/$name ]]; then
        echo "SKIPPED: tzwdt-state host test: $stock/$name is missing." >&2
        echo "It needs the stock bide-msm8x60, trustzone-msm8x60 and libc.so.3 of BB10 10.3.3.3216" >&2
        echo "(from the phone's /proc/boot) in local/stock/ or in the folder named by BB2DROID_STOCK_DIR." >&2
        exit 0
    fi
done
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
mkdir -p "$work"
work=$(cd "$work" && pwd)
trap 'rm -rf "$work/fake"' EXIT
python3 -I "$here/mkfake.py" "$stock" "$work/fake"
docker run --rm --network none --entrypoint /bin/sh -v "$src:/src:ro" -v "$profile:/profile:ro" -v "$work:/t" "$image" -euc '
    gcc -std=gnu11 -O2 -Wall -Wextra -Wno-unused-function -I /src/hosttest/shim -I /profile \
        -include /src/hosttest/shim/shim.h /src/tzwdt-state.c -o /t/tzwdt-state-linuxtest
    sh /src/hosttest/cases.sh'
