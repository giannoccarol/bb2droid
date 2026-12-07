#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Says which of the path-dependent jobs a change needs.
#
#   tools/ci/changed-areas.sh <event> [<base> <head>]
#
# Prints three lines, `bb10=true|false`, `chooser=true|false`, `kernel=true|false`, in the form
# a workflow appends to $GITHUB_OUTPUT. The file list goes to stderr.
#   pull_request   files that differ between the merge base of <base> and <head>, and <head>
#   push           files that differ between <base> (the previous tip) and <head>
#   anything else  (schedule, workflow_dispatch): everything is true
# Everything is also true when the list cannot be made (first push of a branch, a rewritten
# branch, a shallow clone) and when the change touches the checks themselves.
#   bb10      bb10/**, devices/*/bb10/**, kernel/msm8960/tz-proto-test.*  -> job bb10-host
#             and what the boot bundle and release assembly host tests read: tools/release/**,
#             installer/lib/**, android/ramdisk/**, android/build/flavour.py, devices/*/boot/**,
#             devices/*/android/flavours.json, the fstab of a device tree,
#             kernel/msm8960/{make-atags.py,patch-crumb-addr.py,build.sh}
#   chooser   bb10/boot-chooser/**                                        -> job chooser
#   kernel    kernel/**                                                   -> job kernel-series
# The host-tests job runs on every change, so its tests need no entry here (among them the
# autostart hook's failsafe test, android/hosttest, the perf tool's test and the installer's
# host test).
set -eu
event=${1:-}
base=${2:-}
head=${3:-}
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
all() {
    echo "changed-areas: $1; every job runs" >&2
    printf 'bb10=true\nchooser=true\nkernel=true\n'
    exit 0
}
case $event in
    pull_request) range="$base...$head" ;;
    push) range="$base..$head" ;;
    *) all "event '$event'" ;;
esac
case $base in '' | 0000000000000000000000000000000000000000) all "no previous commit" ;; esac
[ -n "$head" ] || all "no head commit"
files=$(git diff --name-only "$range" 2>/dev/null) || all "cannot compare $range"
bb10=false
chooser=false
kernel=false
for file in $files; do
    case $file in
        .github/workflows/* | tools/ci/*) all "the change touches the checks" ;;
    esac
    case $file in
        bb10/* | devices/*/bb10/* | kernel/msm8960/tz-proto-test.*) bb10=true ;;
        tools/release/* | installer/lib/* | android/ramdisk/* | devices/*/boot/*) bb10=true ;;
        android/build/flavour.py | devices/*/android/flavours.json) bb10=true ;;
        devices/*/android/device/rootdir/etc/fstab.*) bb10=true ;;
        kernel/msm8960/make-atags.py | kernel/msm8960/patch-crumb-addr.py | kernel/msm8960/build.sh) bb10=true ;;
    esac
    case $file in bb10/boot-chooser/*) chooser=true ;; esac
    case $file in kernel/*) kernel=true ;; esac
done
echo "changed-areas: $(printf '%s\n' "$files" | grep -c .) files changed in $range" >&2
printf 'bb10=%s\nchooser=%s\nkernel=%s\n' "$bb10" "$chooser" "$kernel"
