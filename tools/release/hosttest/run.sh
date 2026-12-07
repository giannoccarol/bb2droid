#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of tools/release/assemble.py with tiny made-up inputs. Needs python3, sh, shasum, cksum and the
# payload template (bb10/payload/build.sh must have run: the bundle is made by the real make-boot-bundle.sh).
# No container, no phone, no network.
#
#   tools/release/hosttest/run.sh [unittest arguments, e.g. -k standard]
#
# Temporary files go to a new folder under TMPDIR and are removed at the end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
exec python3 -B "$here/test_assemble.py" "$@"
