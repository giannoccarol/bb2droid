#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the GNSS reports. Does not contact a phone.
#
#   sh tools/gnss-probe/hosttest/run.sh
#
# What it does
#   1. Static checks of gnss-report.py: only the standard modules it needs (nothing that opens
#      a socket, a serial port or a process), files opened for reading except its JSON output.
#   2. test_gnss_report.py: the channel report against snapshots decoded by
#      tools/modem-probe/decode.py from synthetic shared-memory images (every verdict, the
#      after-handoff warnings, hostile input, planted identifiers), and the marker search
#      (markers only, never the bytes around them). About one minute.
# Everything it writes goes to out/work/hosttest/ beside gnss-report.py.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOOL=$(dirname "$HERE")
REPORT=$TOOL/gnss-report.py
WORK=$TOOL/out/work/hosttest
fails=0

ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

mkdir -p "$WORK"
echo "# gnss-probe host test $(date)"

# ---------- 1. static checks ----------
imports=$(grep -E '^(import|from) ' "$REPORT" | tr '\n' ' ')
check "imports only argparse, json, os, re, sys, tempfile" \
	"[ \"\$imports\" = 'import argparse import json import os import re import sys import tempfile ' ]"
check "no socket, serial port, subprocess or network module" \
	"! grep -nE 'socket|serial\\.|subprocess|urllib|http\\.|os\\.system|popen|open\\([^)]*/dev/' '$REPORT' | grep -q ."
check "opens files for reading, and writes only its JSON output" \
	"[ \"\$(grep -cE '(^|[^.a-z_])open\\(|fdopen\\(' '$REPORT')\" = 3 ] && grep -q 'with open(path) as handle:' '$REPORT' && grep -q \"with open(path, 'rb') as handle:\" '$REPORT' && grep -q \"with os.fdopen(fd, 'w') as handle:\" '$REPORT'"
check "python3 -I compiles it" "python3 -I -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], \"exec\")' '$REPORT'"

# ---------- 2. unit tests ----------
python3 -I "$HERE/test_gnss_report.py" > "$WORK/unittest.txt" 2>&1
rc=$?
check "test_gnss_report.py ($(grep -E '^Ran [0-9]+ tests' "$WORK/unittest.txt" | cut -d' ' -f2) tests)" "[ $rc = 0 ]"
[ $rc = 0 ] || tail -40 "$WORK/unittest.txt"

echo "HOSTTEST fail=$fails"
[ "$fails" = 0 ]
