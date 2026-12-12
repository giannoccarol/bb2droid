#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Enter the build container for the fork's Android 11 (LineageOS 18.1) build.
#
#   android/lineage-18.1/run.sh                  # interactive shell
#   android/lineage-18.1/run.sh '<command>'      # run one command
#
# Unlike android/build/run.sh (19.1, Docker volumes), the LineageOS 18.1 source tree is a folder
# on the host, bind-mounted at /lineage, because a tree of that version is often already at hand.
# Its path must not contain spaces (the Android build does not take them).
#
# Environment:
#   BB2DROID_LOS18_TREE    the LineageOS 18.1 source tree (required)
#   BB2DROID_LOS18_CCACHE  ccache folder (default ~/.cache/ccache-bb2droid-los18)
#   BB2DROID_ANDROID_IMAGE build image (default bb2droid-android-build, from android/build/Dockerfile)
# Read-only mounts from this repository, as in android/build/run.sh: android/, devices/,
# tools/hwtest-app/, tools/camera-test-app/ and local/ under /bb2droid.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
tree=${BB2DROID_LOS18_TREE:?set BB2DROID_LOS18_TREE to the LineageOS 18.1 source tree}
ccache=${BB2DROID_LOS18_CCACHE:-$HOME/.cache/ccache-bb2droid-los18}
image=${BB2DROID_ANDROID_IMAGE:-bb2droid-android-build}
case $tree in *' '*) echo "the source tree path must not contain spaces: $tree" >&2; exit 1 ;; esac
[ -d "$tree/.repo" ] || { echo "not a repo checkout: $tree" >&2; exit 1; }
mkdir -p "$tree/out" "$ccache"
mounts=(-v "$tree:/lineage" -v "$tree/out:/lineage/out" -v "$ccache:/ccache"
        -v "$repo/android:/bb2droid/android:ro" -v "$repo/devices:/bb2droid/devices:ro"
        -v "$repo/tools/hwtest-app:/bb2droid/tools/hwtest-app:ro"
        -v "$repo/tools/camera-test-app:/bb2droid/tools/camera-test-app:ro")
[ -d "$repo/local" ] && mounts+=(-v "$repo/local:/bb2droid/local:ro")
tty=()
[ -t 0 ] && tty=(-it)
if [ $# -eq 0 ]; then
    exec docker run --rm "${tty[@]}" --name "bb2droid-los18-$$" "${mounts[@]}" "$image" bash
fi
exec docker run --rm "${tty[@]}" --name "bb2droid-los18-$$" "${mounts[@]}" "$image" bash -lc "$1"
