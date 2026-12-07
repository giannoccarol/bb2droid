#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Uploads a payload blob or a boot bundle (blob + the bytes of its segments) to the phone.
# Developer tool, run on the host; it connects to the phone.
#
#   BB2DROID_SSH=<command> sh bb10/loader/push-blob.sh <blob or boot bundle file>
#     the file is the output of bb10/payload/make-payload.py build, or of make-boot-bundle.sh
#
# BB2DROID_SSH (required, no default): see push.sh.
#
# What it does: checks the checksums and the policy again with pack-bundle.py and make-payload.py show
#   -> `cat > /var/rootdata/bb2droid/payload.blob` (mode 644, a data file that is never run; no size
#   limit here) -> compares the cksum (sum:size) of both sides.
# Success: the line "LOADER push-blob OK cksum=<sum>:<size>" (second to last). Otherwise
#   "LOADER push-blob FAIL ..." and exit 1.
# A blob is made anew for every boot (with the address `pmem-object reserve` printed) and for every
# run (with a new --run-id).
set -eu

src=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$src/../.." && pwd)
# BB2DROID_SSH (tools/host-run) and BB2DROID_SSH (the boot chooser's installers) name the same
# kind of helper and are accepted when BB2DROID_SSH is not set.
RSSH=${BB2DROID_SSH:-${BB2DROID_SSH:-${BB2DROID_SSH:-}}}
BLOB=${1:-}
MK=$root/bb10/payload/make-payload.py
BUNDLE=$src/pack-bundle.py
DST_DIR=/var/rootdata/bb2droid
DST=$DST_DIR/payload.blob

die() { echo "LOADER push-blob FAIL $*" >&2; exit 1; }

[ -n "$BLOB" ] || die "usage: push-blob.sh <blob or boot bundle file>"
[ -n "$RSSH" ] || die "BB2DROID_SSH is not set (see the header of push.sh)"
[ -f "$BLOB" ] || die "$BLOB does not exist. Make it first with bb10/payload/make-payload.py build or make-boot-bundle.sh"
# A blob with segments comes as a boot bundle (blob + segment bytes, pack-bundle.py). pack-bundle.py
# show checks the whole bundle again, make-payload.py show the policy of the blob part. A blob
# without segments is its own bundle.
PART=$(mktemp "${TMPDIR:-/tmp}/payload-part.XXXXXX") || die "could not make a temporary file"
trap 'rm -f "$PART"' EXIT
python3 -I "$BUNDLE" split "$BLOB" "$PART" || die "pack-bundle.py refused the file (length, blob checksum or a segment checksum). Make it again"
python3 -I "$MK" show "$PART" > /dev/null || die "make-payload.py show refused the blob (checksum or policy). Make it again"
python3 -I "$BUNDLE" show "$BLOB" | grep -E '^(entry|segment)' || true

local_sum=$(cksum < "$BLOB" | awk '{print $1 ":" $2}')
echo "LOADER push-blob local  cksum=$local_sum sha256=$(shasum -a 256 "$BLOB" | awk '{print $1}') $BLOB ($(date '+%Y-%m-%d %H:%M:%S %Z'))"

"$RSSH" "umask 022; mkdir -p $DST_DIR && cat > $DST && chown 0:0 $DST && chmod 644 $DST" < "$BLOB" \
	|| die "the upload failed"

remote_sum=$("$RSSH" "cksum < $DST" < /dev/null | awk '{print $1 ":" $2}')
echo "LOADER push-blob device cksum=$remote_sum $DST"

[ "$local_sum" = "$remote_sum" ] || die "cksum mismatch: host $local_sum, phone $remote_sum"
echo "LOADER push-blob OK cksum=$local_sum"
echo "Next: \$BB2DROID_SSH 'sh -s handoff-check $local_sum <pmem-base> <park-base>' < bb10/loader/loader-stage.sh"
