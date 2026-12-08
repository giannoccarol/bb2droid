#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of the desktop installer's server against the installer's fake phone. Needs python3, a C
# compiler and a ksh, as installer/hosttest/run.sh. No phone, no browser, no network.
#
#   installer/gui/hosttest/run.sh [unittest arguments]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
exec python3 -B "$here/test_desktop.py" "$@"
