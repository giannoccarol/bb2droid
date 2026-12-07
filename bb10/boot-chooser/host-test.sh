#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of the boot chooser (on the host computer, no phone involved).
#   1. Builds sha256-file.c for the host and compares it with shasum -a 256 (hosttest/sum-test.sh).
#   2. Syntax check with the host's /bin/ksh (ksh93).
#   3. In Docker's alpine, with loksh (OpenBSD pdksh - the same family as the QNX sh) and mksh: runs device-install.sh with
#      the phone's own paths (hosttest/install-test.sh, skipped when ONLY is set) and boot-chooser.sh in a fake phone tree (hosttest/run.sh).
# Run (from anywhere):
#   sh bb10/boot-chooser/host-test.sh                                    # everything
#   SHELLS=ksh ONLY="S40 S42" SHOW=1 sh bb10/boot-chooser/host-test.sh   # a subset, verbose
# Success: "sum-test ... FAIL=0", "install-test ... FAIL=0" (per shell), last line "== result PASS=<n> FAIL=0", exit code 0. Send the full output to a file instead of cutting it with a pipe.
# Leaves nothing behind (the container is --rm). apk add needs network access. To drop the alpine image: docker rmi alpine:latest.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
export PATH
sh "$HERE/hosttest/sum-test.sh"
/bin/ksh -n "$HERE/boot-chooser.sh" && echo "  PASS ksh93 (/bin/ksh) syntax"
docker run --rm -e SHELLS="${SHELLS:-ksh mksh}" -e ONLY="${ONLY:-}" -e SHOW="${SHOW:-}" -v "$HERE":/w:ro alpine:latest \
	sh -c 'apk add -q loksh mksh procps >/dev/null 2>&1 || { echo "apk failed (network?)"; exit 2; }
		r=0; [ -n "$ONLY" ] || for s in $SHELLS; do sh /w/hosttest/install-test.sh $s || r=1; done
		sh /w/hosttest/run.sh || r=1; exit $r'
