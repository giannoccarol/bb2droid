#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Uploads handoff-loader (the handoff loader) to the phone. Developer tool, run on the host; it connects to
# the phone.
#
#   BB2DROID_SSH=<command> sh bb10/loader/push.sh
#
# BB2DROID_SSH (required, no default): your own command that runs its single argument in a root shell
# on the phone under BB10 and passes standard input through, for example a wrapper script around
# `ssh root@<phone>`. It is called as  $BB2DROID_SSH '<shell command>'.
# BB2DROID_LOADER_BIN: the file to upload (default out/handoff-loader next to this script).
#
# What it does: compares the file with out/handoff-loader.sha256 -> creates /var/rootdata/bb2droid on the
#   phone (0:0, 755) and uploads with `cat > /var/rootdata/bb2droid/handoff-loader.up` (mode 644) -> compares
#   the cksum (sum:size) of both sides.
# Success: the line "LOADER push OK cksum=<sum>:<size>". Otherwise "LOADER push FAIL ..." and exit 1.
# Good to know:
#   - The uploaded handoff-loader.up is a stored copy that is never run (mode 644). The `prep` step of
#     loader-stage.sh makes a fresh copy (handoff-loader.r<seconds>) from it and registers that copy as
#     trusted BEFORE its first run: a file that was once run while untrusted is refused for the
#     rest of that boot even when registered afterwards.
#   - This script runs nothing on the phone. The next step is the prep command its last line prints.
set -eu

src=$(cd "$(dirname "$0")" && pwd)
# BB2DROID_SSH (tools/host-run) and BB2DROID_SSH (the boot chooser's installers) name the same
# kind of helper and are accepted when BB2DROID_SSH is not set.
RSSH=${BB2DROID_SSH:-${BB2DROID_SSH:-${BB2DROID_SSH:-}}}
BIN=${BB2DROID_LOADER_BIN:-$src/out/handoff-loader}
DST_DIR=/var/rootdata/bb2droid
DST=$DST_DIR/handoff-loader.up

die() { echo "LOADER push FAIL $*" >&2; exit 1; }

[ -n "$RSSH" ] || die "BB2DROID_SSH is not set (see the header of this script)"
[ -f "$BIN" ] || die "$BIN does not exist. Run bb10/loader/build.sh first"

if [ -f "$BIN.sha256" ]; then
	want=$(awk '{print $1; exit}' "$BIN.sha256")
	have=$(shasum -a 256 "$BIN" | awk '{print $1}')
	[ "$want" = "$have" ] || die "the sha256 differs from $BIN.sha256 ($have). Run build.sh again"
	echo "LOADER push sha256=$have"
fi

local_sum=$(cksum < "$BIN" | awk '{print $1 ":" $2}')
echo "LOADER push local  cksum=$local_sum $BIN ($(date '+%Y-%m-%d %H:%M:%S %Z'))"

"$RSSH" "umask 022; mkdir -p $DST_DIR && chown 0:0 $DST_DIR && chmod 755 $DST_DIR && cat > $DST && chown 0:0 $DST && chmod 644 $DST" < "$BIN" \
	|| die "the upload failed"

remote_sum=$("$RSSH" "cksum < $DST" < /dev/null | awk '{print $1 ":" $2}')
echo "LOADER push device cksum=$remote_sum $DST"
"$RSSH" "ls -ln $DST" < /dev/null || true

[ "$local_sum" = "$remote_sum" ] || die "cksum mismatch: host $local_sum, phone $remote_sum"
echo "LOADER push OK cksum=$local_sum"
echo "Next: \$BB2DROID_SSH 'sh -s prep $local_sum' < bb10/loader/loader-stage.sh"
