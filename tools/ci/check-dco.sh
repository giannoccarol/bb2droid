#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Developer Certificate of Origin: every commit of a range carries the author's sign-off.
#
#   tools/ci/check-dco.sh <base> <head>        e.g.  tools/ci/check-dco.sh origin/main HEAD
#
# Checks each commit of <base>..<head>: the trailer block at the end of its message must hold
# a `Signed-off-by: Name <address>` line whose address is the commit author's address (compared
# without regard to case). Merge commits are checked like any other. Other trailers, such as
# Co-Authored-By, are not looked at.
# Prints the short id of each failing commit and nothing from its message. Exit status 0 when
# every commit passes, 1 when one does not, 2 when the range cannot be read.
# To add a missing sign-off: `git commit --amend -s --no-edit` for the last commit,
# `git rebase --signoff <base>` for several, then force-push the branch.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <base> <head>" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
commits=$(git rev-list "$1..$2") || { echo "FAIL dco: cannot list the commits of $1..$2" >&2; exit 2; }
total=0
bad=0
for commit in $commits; do
    total=$((total + 1))
    author=$(git log -1 --format=%ae "$commit")
    if ! git log -1 --format='%(trailers:key=Signed-off-by,valueonly)' "$commit" |
        AUTHOR="<$author>" awk 'index(tolower($0), tolower(ENVIRON["AUTHOR"])) { found = 1 } END { exit !found }'; then
        bad=$((bad + 1))
        echo "FAIL dco: $(git rev-parse --short "$commit"): no Signed-off-by line with the author's address"
    fi
done
echo "dco: $total commits, $bad without the author's sign-off"
[ "$bad" -eq 0 ]
