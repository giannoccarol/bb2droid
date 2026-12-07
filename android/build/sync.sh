#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Shallow source sync of LineageOS 19.1.
#
# The default manifest is LineageOS-UL/android, branch lineage-19.1. It is the LineageOS
# 19.1 manifest with the forks that Linux 3.x kernels need already in place (art, bionic,
# frameworks/{av,base,native}, system/{core,bpf,netd,sepolicy}, adb,
# hardware/qcom/{audio,display,media}, device/qcom/sepolicy-legacy and others; see its
# snippets/losul.xml), so those need no separate patching. To start from the official
# manifest instead:
#   BB2DROID_MANIFEST_URL=https://github.com/LineageOS/android.git
#
# Run inside the build container:
#   android/build/run.sh '/bb2droid/android/build/sync.sh plan'    # print the plan and free space, fetch nothing
#   android/build/run.sh '/bb2droid/android/build/sync.sh init'    # repo init + local manifest (hundreds of MiB)
#   android/build/run.sh 'BB2DROID_SYNC_CONFIRM=1 /bb2droid/android/build/sync.sh sync'   # full sync (tens of GiB)
#   android/build/run.sh '/bb2droid/android/build/sync.sh one <path>...'   # only the named projects
#   android/build/run.sh '/bb2droid/android/build/sync.sh size'    # report sizes after a sync
#
# Environment:
#   BB2DROID_SYNC_JOBS      parallel fetches (default 6). Lower it when GitHub answers 429.
#   BB2DROID_SYNC_MIN_FREE  free space in GiB required to start a full sync (default 100: about
#                      90 for the source plus a margin of 10)
#   BB2DROID_SYNC_CONFIRM   must be 1 to start a full sync (guards against starting one by mistake)
#   BB2DROID_MANIFEST_URL / BB2DROID_MANIFEST_BRANCH   default LineageOS-UL/android, lineage-19.1
#   BB2DROID_PREFLIGHT      1: `sync` only runs the checks that can refuse a start (free space,
#                      confirmation), the other commands do nothing; nothing is fetched or
#                      written. run.sh uses it before it starts a sync in the background.
#   BB2DROID_HOST_FREE_GIB  free space on the Mac host disk in GiB, passed in by run.sh. The
#                      Docker virtual disk can only grow that far.
set -euo pipefail

ROOT="${LINEAGE_ROOT:-/lineage}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MANIFESTS="$HERE/../manifests"
# The manifest this script installs. q20.xml (the device's projects) is installed by
# install-device-tree.sh, which picks the variant that matches the base manifest.
TRIM="$MANIFESTS/q20-trim.xml"
URL="${BB2DROID_MANIFEST_URL:-https://github.com/LineageOS-UL/android.git}"
BRANCH="${BB2DROID_MANIFEST_BRANCH:-lineage-19.1}"
JOBS="${BB2DROID_SYNC_JOBS:-6}"
MIN_FREE="${BB2DROID_SYNC_MIN_FREE:-100}"
# Leaves out the nine darwin host prebuilts (clang, gcc, go, gdb, bazel, python).
GROUPS_ARG="default,-darwin"

cd "$ROOT"

# Usable space = min(free space of the Docker virtual disk, free space of the Mac host).
vm_free_gib() { df -BG --output=avail "$ROOT" | tail -1 | tr -dc '0-9'; }
free_gib() {
  local v h; v=$(vm_free_gib); h="${BB2DROID_HOST_FREE_GIB:-}"
  if [ -n "$h" ] && [ "$h" -lt "$v" ]; then echo "$h"; else echo "$v"; fi
}

plan() {
  echo "manifest       : $URL ($BRANCH)"
  echo "groups         : $GROUPS_ARG"
  echo "local manifest : $(basename "$TRIM")"
  echo "parallel jobs  : $JOBS"
  echo "source volume  : $ROOT  virtual disk free $(vm_free_gib) GiB, Mac host free ${BB2DROID_HOST_FREE_GIB:-unknown} GiB"
  echo "usable space   : $(free_gib) GiB (a full sync needs at least ${MIN_FREE} GiB)"
  if [ -d .repo/manifests ]; then
    echo "projects       : $(repo manifest -o - 2>/dev/null | grep -c '<project') (after remove-project and groups)"
  else
    echo "projects       : unknown before repo init"
  fi
}

init() {
  # --depth=1: the latest commit only, no history. --git-lfs: the LineageOS WebView prebuilt uses LFS.
  repo init -u "$URL" -b "$BRANCH" --depth=1 --git-lfs --no-clone-bundle -g "$GROUPS_ARG"
  mkdir -p .repo/local_manifests
  cp -v "$TRIM" .repo/local_manifests/
  plan
}

# The checks that can refuse a full sync.
sync_checks() {
  local free; free=$(free_gib)
  if [ "$free" -lt "$MIN_FREE" ]; then
    echo "Free space ${free} GiB < ${MIN_FREE} GiB. Not starting (BB2DROID_SYNC_MIN_FREE sets the threshold)." >&2
    exit 2
  fi
  if [ "${BB2DROID_SYNC_CONFIRM:-0}" != 1 ]; then
    echo "A full sync downloads tens of GiB. Run again with BB2DROID_SYNC_CONFIRM=1." >&2
    plan
    exit 3
  fi
}

sync_all() {
  [ -d .repo/manifests ] || init
  cp -v "$TRIM" .repo/local_manifests/
  sync_checks
  date
  # -c current branch only, --no-tags skip tags, --no-clone-bundle skip bundles,
  # --optimized-fetch do not re-query pinned revisions that are already present,
  # --prune drop projects that left the manifest, --force-sync allow a revision change in a
  # shallow repository, --retry-fetches retry transient errors.
  repo sync -c --no-tags --no-clone-bundle --optimized-fetch --prune --force-sync \
            --retry-fetches=5 -j"$JOBS" 2>&1 | tee "$ROOT/.q20-sync.log"
  date
  size
}

sync_one() {
  [ -d .repo/manifests ] || init
  # Copied here too: a single project is often re-fetched right after editing q20-trim.xml.
  cp "$TRIM" .repo/local_manifests/
  repo sync -c --no-tags --no-clone-bundle --force-sync --retry-fetches=5 -j"$JOBS" "$@"
}

size() {
  echo "== sizes (GiB)"
  du -s -BM --exclude=out . 2>/dev/null | awk '{printf "source (with .repo, without out): %.1f\n", $1/1024}'
  du -s -BM .repo 2>/dev/null | awk '{printf ".repo: %.1f\n", $1/1024}'
  du -s -BM out 2>/dev/null | awk '{printf "out: %.1f\n", $1/1024}'
  echo "free: $(free_gib)"
  echo "== the 20 largest projects (work tree, MiB)"
  repo list -p 2>/dev/null | xargs -r du -s -BM 2>/dev/null | sort -rn | head -20
}

if [ "${BB2DROID_PREFLIGHT:-0}" = 1 ]; then
  [ "${1:-plan}" = sync ] && sync_checks
  echo "sync.sh: checks passed (${1:-plan})"
  exit 0
fi

case "${1:-plan}" in
  plan) plan ;;
  init) init ;;
  sync) sync_all ;;
  one)  shift; sync_one "$@" ;;
  size) size ;;
  *) echo "usage: $0 plan|init|sync|one <path>...|size" >&2; exit 64 ;;
esac
