#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# Host tests of the update from Android (fork): the updater app (test_app.py; with a JDK also VersionCheck.java) and
# q20-update, the program that prepares the update (test_update.py). Needs a C and a C++ compiler, zlib with its header,
# and Python 3. With arguments only test_update.py runs, with these.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
[ $# -gt 0 ] || python3 -I "$here/test_app.py"
exec python3 -I "$here/test_update.py" "$@"
