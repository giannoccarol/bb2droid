#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Logic test only: builds emmc-update natively for Linux against shim/shim.h inside a container (gcc)
# and runs cases.py there. It says nothing about QNX or about the real file system.
#
#   bb10/emmc-update/hosttest/build-and-run.sh        (no arguments)
#
# Overrides: BB2DROID_BB10_IMAGE (default bb2droid-bb10-build; any Linux image with gcc and python3
#            works), BB2DROID_EMMCUPDATE_HOSTTEST_WORK (default ../out/work/hosttest; receives the
#            binary and hosttest-output.txt).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/.." && pwd)
root=$(cd "$src/../.." && pwd)
profile=$root/devices/${DEVICE:-classic}/bb10
work=${BB2DROID_EMMCUPDATE_HOSTTEST_WORK:-$src/out/work/hosttest}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
mkdir -p "$work"
work=$(cd "$work" && pwd)
docker run --rm --network none --entrypoint /bin/sh -v "$src:/src:ro" -v "$src/../common:/common:ro" \
    -v "$profile:/profile:ro" -v "$root/installer/lib:/installer/lib:ro" -v "$work:/out" --tmpfs /t:exec "$image" -euc '
    gcc -std=gnu11 -O2 -Wall -Wextra -Wno-unused-function -I /src/hosttest/shim -I /profile \
        -include /src/hosttest/shim/shim.h /src/emmc-update.c -o /t/emmc-update-linuxtest
    cp /t/emmc-update-linuxtest /out/
    python3 -B /src/hosttest/cases.py /t/emmc-update-linuxtest' 2>&1 | tee "$work/hosttest-output.txt"
