#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of tools/cal-check: syntax of the scripts, then test_cal_check.py (static checks of
# cal-check.sh, runs under every installed shell against a sparse file in place of the eMMC, and
# serial-cal.py over a pseudo-terminal). No phone, no Docker. About ten seconds per shell.
#
#   sh tools/cal-check/hosttest/run.sh

HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(dirname "$HERE")
PASS=0
FAIL=0
ok() { echo "ok   $1"; PASS=$((PASS + 1)); }
bad() { echo "FAIL $1"; FAIL=$((FAIL + 1)); }
check() { if eval "$2" > /dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }

check "sh -n cal-check.sh" "sh -n '$TOP/cal-check.sh'"
for shell in dash ksh mksh; do
	if command -v $shell > /dev/null 2>&1; then
		check "$shell -n cal-check.sh" "$shell -n '$TOP/cal-check.sh'"
	else
		echo "skip $shell -n ($shell not installed)"
	fi
done
check "Python files compile" "python3 -I -m py_compile '$TOP/serial-cal.py' '$HERE/test_cal_check.py'"

OUT=$(python3 -I "$HERE/test_cal_check.py" 2>&1)
rc=$?
if [ $rc = 0 ]; then
	ok "test_cal_check.py ($(echo "$OUT" | grep -E '^Ran [0-9]+ tests' | cut -d' ' -f2) tests)"
else
	bad "test_cal_check.py"
	echo "$OUT" | tail -40
fi
# py_compile leaves caches next to the sources.
rm -rf "$TOP/__pycache__" "$HERE/__pycache__"

echo "HOSTTEST pass=$PASS fail=$FAIL"
[ $FAIL = 0 ]
