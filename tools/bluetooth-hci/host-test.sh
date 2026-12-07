#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Test bt-hci without a phone: against a fake controller (fake-bcm.py, a pty)
# it runs reset, info, patch download, baud change and inquiry.
#
#   sh tools/bluetooth-hci/host-test.sh [patch.hcd]
#
# The patch file is a Broadcom patchram file for the BCM4334 (the one the phone's
# own system ships).  It is not part of the repository: give it as the argument
# or in BT_HCD.  With one, that file is downloaded and the bytes the fake
# controller received are compared with it.  Without one that comparison is
# skipped and a made-up patch of three records is used instead.
# Uses the host gcc and python (2) of the image bb2droid-kernel-build
# (BB2DROID_KERNEL_IMAGE names another).  No network.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
HCD=${1:-${BT_HCD:-}}
if ! command -v docker >/dev/null 2>&1; then
	PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"; export PATH
fi
MNT=""
if [ -n "$HCD" ]; then
	[ -f "$HCD" ] || { echo "!! no such patch file: $HCD" >&2; exit 2; }
	echo "== patch file given: the download is compared with it"
else
	echo "== no patch file (argument or BT_HCD): comparison with a real patch SKIPPED, made-up patch used"
fi
if [ -n "$HCD" ]; then
	HCD=$(cd "$(dirname "$HCD")" && pwd)/$(basename "$HCD")
	MNT="-v $HCD:/hcd/real.hcd:ro"
fi
# shellcheck disable=SC2086
docker run --rm -v "$HERE":/t:ro $MNT "${BB2DROID_KERNEL_IMAGE:-bb2droid-kernel-build}" sh -c '
set -eu
cd /tmp
gcc -O2 -Wall -Wextra -Werror -o bt-hci /t/bt-hci.c
if [ -f /hcd/real.hcd ]; then P=/hcd/real.hcd; else
	# three records: two Write_RAM, one Launch_RAM
	printf "\114\374\010\000\000\040\000\001\002\003\004\114\374\005\004\000\040\000\377\116\374\004\377\377\377\377" > fake.hcd
	P=fake.hcd
fi
run() {
	rm -f pty.path
	python /t/fake-bcm.py pty.path "$@" > fake.out 2>&1 &
	FP=$!
	while [ ! -s pty.path ]; do sleep 0.1; done
}
echo "== 1: reset, info, patch (115200), 3000000, inquiry 3 s"
run "$P"
./bt-hci -n -d "$(cat pty.path)" -p "$P" -B 3000000 -i 3; rc=$?
wait $FP || true; cat fake.out
echo "== 2: patch at 3686400 (BB10 rate), -v for the first packets"
run "$P"
./bt-hci -n -v -d "$(cat pty.path)" -p "$P" -b 3686400 | sed -n "1,12p;/patch:/p;/patched/p;/RESULT/p"
wait $FP || true; cat fake.out
echo "== 3: no answer (no controller on the pty): reset gives up after 10 tries"
python - <<PY &
import os, time
m, s = os.openpty(); open("pty.path", "w").write(os.ttyname(s) + "\n"); time.sleep(15)
PY
sleep 0.5
./bt-hci -n -d "$(cat pty.path)" || echo "exit $? (4 expected)"
exit $rc
'
