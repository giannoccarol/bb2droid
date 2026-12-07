#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the autostart hook's failsafe: builds failsafe.c and hosttest/failsafe-test.c for this computer and runs
# every case (failsafe-test.c lists them). Needs a C compiler (CC, default cc); no phone, no Docker, no network.
#
#   bb10/autostart-hook/hosttest/run.sh [OUTPUT_DIR]      default: bb10/autostart-hook/out/work
#
# Success: last line "failsafe-test PASS=<n> FAIL=0", exit status 0.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-$here/out/work}
mkdir -p "$out"
${CC:-cc} -std=c17 -O2 -Wall -Wextra -Werror -D_DEFAULT_SOURCE -D_DARWIN_C_SOURCE -o "$out/failsafe-test" \
    "$here/hosttest/failsafe-test.c" "$here/failsafe.c"
"$out/failsafe-test" selftest
