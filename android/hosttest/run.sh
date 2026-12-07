#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the flavour definition (devices/classic/android/flavours.json), android/build/flavour.py
# and android/ramdisk/mk-q20-ramdisk.py, and of the files that implement the flavours (init scripts,
# device.mk, overlays, run.sh). Needs python3 and bash. No container, no source tree, no phone, no
# network, no real keys.
#
#   android/hosttest/run.sh [unittest arguments, e.g. -k Keys]
#
# Temporary files go to a new folder under TMPDIR and are removed at the end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
exec python3 -B "$here/test_android.py" "$@"
