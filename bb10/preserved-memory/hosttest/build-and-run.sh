#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Logic test only: builds pmem-object natively for Linux against shim/shim.h inside a container (gcc)
# and runs cases.sh there. It says nothing about QNX or about the real preservedmem daemon.
#
#   bb10/preserved-memory/hosttest/build-and-run.sh        (no arguments)
#
# Overrides: BB2DROID_BB10_IMAGE (default bb2droid-bb10-build; any Linux image with gcc works),
#            BB2DROID_PMEM_HOSTTEST_WORK (default ../out/work/hosttest; receives the binary and
#            hosttest-output.txt).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
bb10=$(cd "$here/../.." && pwd)
profile=$(cd "$bb10/.." && pwd)/devices/${DEVICE:-classic}/bb10
work=${BB2DROID_PMEM_HOSTTEST_WORK:-$here/../out/work/hosttest}
image=${BB2DROID_BB10_IMAGE:-bb2droid-bb10-build}
command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
mkdir -p "$work"
work=$(cd "$work" && pwd)
docker run --rm --network none --entrypoint /bin/sh -v "$bb10:/src:ro" -v "$profile:/profile:ro" -v "$work:/t" "$image" -euc '
    gcc -std=gnu11 -O2 -Wall -Wextra -Wno-unused-function -I /src/preserved-memory/hosttest/shim -I /profile \
        -include /src/preserved-memory/hosttest/shim/shim.h /src/preserved-memory/pmem-object.c -o /t/pmem-object-linuxtest
    sh /src/preserved-memory/hosttest/cases.sh' 2>&1 | tee "$work/hosttest-output.txt"
