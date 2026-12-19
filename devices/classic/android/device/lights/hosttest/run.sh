#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the lights HAL (../q20_lights.c, everything but its binder part): the backlight value, a steady
# and a blinking LED and the limits of the period, which of the four lights of the LED is shown and that it
# returns when a higher one goes dark, no write for a light that is not shown, lights the HAL does not have,
# a kernel without the nodes.
# The file is built for the computer with the stand-in <log/log.h> of stub/ and writes into a scratch folder of
# plain files in place of /sys/class/leds (test_lights.c says how). No phone, no Android source tree, no
# container.
#
#   devices/classic/android/device/lights/hosttest/run.sh [case ...]
#
# Needs a C compiler (CC, default cc). Output: one line per case and "LIGHTS-HOSTTEST pass=N fail=M"; the exit
# status is 0 when every case passed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
hal=$(dirname "$here")

work=$(mktemp -d "${TMPDIR:-/tmp}/b2d-lights-XXXXXX")
trap 'rm -rf "$work"' EXIT INT TERM
"${CC:-cc}" -std=gnu11 -O1 -Wall -Wextra -Werror -pthread \
    -I"$here/stub" -I"$hal" -DLOG_TAG='"lights.q20"' -DQ20_LEDS_DIR="\"$work/leds\"" \
    -o "$work/test_lights" "$hal/q20_lights.c" "$here/test_lights.c"
"$work/test_lights" "$@"
