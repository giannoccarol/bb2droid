#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of the installer (installer/bb2droid) against a fake phone. Needs python3, a C and a C++ compiler, zlib
# with its header and a ksh (ksh93, mksh or the OpenBSD ksh; set B2D_FAKE_SH to choose). No container, no phone, no network.
#
#   installer/hosttest/run.sh [unittest arguments, e.g. -k Resume]
#
# Temporary files go to a new folder under TMPDIR and are removed at the end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ -z "${B2D_FAKE_SH:-}" ]; then
	for shell in ksh ksh93 mksh loksh oksh; do
		if command -v "$shell" > /dev/null 2>&1; then B2D_FAKE_SH=$(command -v "$shell"); break; fi
	done
fi
[ -n "${B2D_FAKE_SH:-}" ] || { echo "installer host test: no ksh found (ksh, ksh93, mksh, loksh, oksh)" >&2; exit 1; }
export B2D_FAKE_SH
echo "installer host test: phone shell $B2D_FAKE_SH"
exec python3 -B "$here/test_installer.py" "$@"
