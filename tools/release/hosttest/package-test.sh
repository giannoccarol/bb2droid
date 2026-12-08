#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the release zip: tools/release/package.py, the installer's reading of a zip
# (installer/lib/package.py) and the macOS launcher, against the installer's fake phone. Needs python3, a C
# compiler and a ksh (ksh93, mksh or the OpenBSD ksh; set B2D_FAKE_SH to choose); ditto or unzip when present.
# No container, no phone, no network.
#
#   tools/release/hosttest/package-test.sh [unittest arguments, e.g. -k Launcher]
#
# Temporary files go to a new folder under TMPDIR and are removed at the end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ -z "${B2D_FAKE_SH:-}" ]; then
	for shell in ksh ksh93 mksh loksh oksh; do
		if command -v "$shell" > /dev/null 2>&1; then B2D_FAKE_SH=$(command -v "$shell"); break; fi
	done
fi
[ -n "${B2D_FAKE_SH:-}" ] || { echo "release zip host test: no ksh found (ksh, ksh93, mksh, loksh, oksh)" >&2; exit 1; }
export B2D_FAKE_SH
echo "release zip host test: phone shell $B2D_FAKE_SH"
exec python3 -B "$here/test_package.py" "$@"
