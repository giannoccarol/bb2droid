#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of the installer's window (installer/bb2droid gui) against the fake phone of run.sh. Needs what
# run.sh needs: python3, a C compiler and a ksh (set B2D_FAKE_SH to choose). No container, no phone, no network.
# The tests of the window itself are skipped where python3 has no tkinter with Tk 8.6 or later, or where no
# window can be opened; B2D_PYTHON names another Python to run the tests with.
#
#   installer/hosttest/run-gui.sh [unittest arguments, e.g. -k Plan]
#
# Temporary files go to a new folder under TMPDIR and are removed at the end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ -z "${B2D_FAKE_SH:-}" ]; then
	for shell in ksh ksh93 mksh loksh oksh; do
		if command -v "$shell" > /dev/null 2>&1; then B2D_FAKE_SH=$(command -v "$shell"); break; fi
	done
fi
[ -n "${B2D_FAKE_SH:-}" ] || { echo "installer window host test: no ksh found (ksh, ksh93, mksh, loksh, oksh)" >&2; exit 1; }
export B2D_FAKE_SH
echo "installer window host test: phone shell $B2D_FAKE_SH"
exec "${B2D_PYTHON:-python3}" -B "$here/test_gui.py" "$@"
