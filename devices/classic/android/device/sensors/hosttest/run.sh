#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the sensors HAL sensors.q20 (../sensors.c, ../magcal.c): the sensor list and its flags, rates and
# enable writes, samples and the axes the kernel leaves out, poll with little room, time stamps, flush order and
# flush waking a blocked poll, on-change reporting, SYN_DROPPED, the magnetometer calibration (restore, a damaged
# file, accuracy after a full turn, a magnet, saving), close, a device that goes away.
# The HAL is built for the computer with the stand-in headers of stub/ and runs against a fake sysfs and one FIFO
# per input device (test_sensors.c says how). No phone, no Android source tree.
#
#   devices/classic/android/device/sensors/hosttest/run.sh [case ...]
#
# Needs Linux and a C compiler (CC, default cc). Elsewhere it runs itself in a container of the image
# BB2DROID_SENSORS_TEST_IMAGE (default bb2droid-kernel-build, kernel/msm8960/Dockerfile; any Linux image with gcc
# does); BB2DROID_SENSORS_TEST_NAME names the container. Output: one line per case and
# "SENSORS-HOSTTEST pass=N fail=M"; the exit status is 0 when every case passed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
hal=$(dirname "$here")

if [ "$(uname -s)" != Linux ]; then
    command -v docker >/dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
    command -v docker >/dev/null 2>&1 || { echo "sensors host test: needs Linux, or Docker to run in a Linux container" >&2; exit 2; }
    exec docker run --rm --name "${BB2DROID_SENSORS_TEST_NAME:-bb2droid-sensors-hosttest-$$}" \
        -v "$hal":/hal:ro "${BB2DROID_SENSORS_TEST_IMAGE:-bb2droid-kernel-build}" sh /hal/hosttest/run.sh "$@"
fi

# A short fixed prefix: the HAL keeps device paths in small buffers.
work=$(mktemp -d /tmp/b2d-sensors-XXXXXX)
trap 'rm -rf "$work"' EXIT INT TERM
root=$work/root
"${CC:-cc}" -std=gnu11 -O1 -Wall -Wextra -Werror -Wno-unused-parameter -pthread \
    -I"$here/stub" -I"$hal" -DLOG_TAG='"sensors.q20"' \
    -DQ20_SYS_INPUT="\"$root/sys\"" -DQ20_DEV_INPUT="\"$root/dev\"" -DQ20_MAGCAL_FILE="\"$root/mag.cal\"" \
    -DQ20_TEST_ROOT="\"$root\"" \
    -o "$work/test_sensors" "$hal/sensors.c" "$hal/magcal.c" "$here/test_sensors.c" -lm
"$work/test_sensors" "$@"
