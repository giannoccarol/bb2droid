#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Run a LineageOS 19.1 build for the BlackBerry Classic.
#
# Run inside the build container:
#   # Analysis only (soong bootstrap, Android.bp analysis, kati). Compiles nothing.
#   # 15-25 minutes, about 5 GiB in out/.
#   BB2DROID_ANDROID_DETACH=1 android/build/run.sh '/bb2droid/android/build/build.sh nothing'
#   # Full build.
#   BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
#       'BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
#   # Progress: docker logs -f bb2droid-android-build
#   # Result:   the last "rc=" line of /lineage/.q20-build/<number>-<targets>.log
#
# What it does: lunch, then m <targets>, keeping a log (.log) and a record of the size of
# out/ and of memory use every 30 seconds (.mon) under /lineage/.q20-build/ in the source
# volume. The logs survive if Docker restarts and the container is lost; running the same
# command again lets ninja continue where it stopped.
#
# Environment:
#   BB2DROID_LUNCH          lunch combination (default lineage_classic-userdebug)
#   BB2DROID_JOBS           value for m -j (default: soong's own choice for analysis, 8 otherwise)
#   BB2DROID_HIGHMEM_JOBS   NINJA_HIGHMEM_NUM_JOBS (default 1: how many large jobs such as
#                      metalava or R8 run at once)
#   BB2DROID_BUILD_CONFIRM  must be 1 to start any target other than `nothing` (guards against
#                      starting a build of several hours by mistake)
#   BB2DROID_MIN_FREE       free space in GiB required to start a target other than `nothing`
#                      (default 120)
#   BB2DROID_PREFLIGHT      1: only run the checks that can refuse a start (confirmation, free
#                      space), print the result and exit; nothing is built and no log is
#                      opened. run.sh uses it before it starts a build in the background.
#   CCACHE_MAXSIZE     ccache limit (default 30G). run.sh sets USE_CCACHE=1, CCACHE_DIR=/ccache.
set -o pipefail   # no -u: the functions of build/envsetup.sh read undefined variables

ROOT="${LINEAGE_ROOT:-/lineage}"
LUNCH="${BB2DROID_LUNCH:-lineage_classic-userdebug}"
LOGDIR="$ROOT/.q20-build"
# Usage: the comment block at the top of this file, without the licence lines.
[ $# -ge 1 ] || { awk 'NR > 3 && /^#/ { sub(/^# ?/, ""); print; next } NR > 3 { exit }' "$0" >&2; exit 64; }

analysis_only=0
[ "$*" = "nothing" ] && analysis_only=1

cd "$ROOT" || exit 1
free_gib() {
  local v h; v=$(df -BG --output=avail "$ROOT/out" | tail -1 | tr -dc '0-9'); h="${BB2DROID_HOST_FREE_GIB:-}"
  if [ -n "$h" ] && [ "$h" -lt "$v" ]; then echo "$h"; else echo "$v"; fi
}
# The checks that can refuse a start. Before anything is written.
if [ $analysis_only = 0 ]; then
  if [ "${BB2DROID_BUILD_CONFIRM:-0}" != 1 ]; then
    echo "Any target other than 'nothing' starts a real compile. Run again with BB2DROID_BUILD_CONFIRM=1." >&2
    exit 3
  fi
  min="${BB2DROID_MIN_FREE:-120}"; f=$(free_gib)
  if [ "$f" -lt "$min" ]; then
    echo "Free space ${f} GiB < ${min} GiB (the smaller of the Docker virtual disk and the Mac host). Not starting (BB2DROID_MIN_FREE sets the threshold)." >&2
    exit 2
  fi
fi
if [ "${BB2DROID_PREFLIGHT:-0}" = 1 ]; then
  echo "build.sh: checks passed ($*)"
  exit 0
fi

mkdir -p "$LOGDIR"
n=$(ls "$LOGDIR" 2>/dev/null | sed -n 's/^\([0-9][0-9]*\)-.*\.log$/\1/p' | sort -n | tail -1)
n=$(printf '%02d' $(( 10#${n:-0} + 1 )))
tag="$n-$(echo "$*" | tr ' /' '__')"
LOG="$LOGDIR/$tag.log"
MON="$LOGDIR/$tag.mon"

if [ $analysis_only = 0 ]; then
  JOBS="${BB2DROID_JOBS:-8}"
  export NINJA_HIGHMEM_NUM_JOBS="${BB2DROID_HIGHMEM_JOBS:-1}"
  ccache -M "${CCACHE_MAXSIZE:-30G}" >/dev/null 2>&1 || true
else
  JOBS="${BB2DROID_JOBS:-}"
fi

( while true; do
    echo "$(date +%T) out=$(du -sm "$ROOT/out" 2>/dev/null | cut -f1)MiB mem_used=$(free -m | awk 'NR==2{print $3}')MiB swap=$(free -m | awk 'NR==3{print $3}')MiB load=$(cut -d' ' -f1 /proc/loadavg)"
    sleep 30
  done ) > "$MON" 2>&1 &
monpid=$!
trap 'kill $monpid 2>/dev/null' EXIT

{
  echo "== $(date) build.sh $* (lunch $LUNCH, -j${JOBS:-default}, highmem ${NINJA_HIGHMEM_NUM_JOBS:-default}, free $(free_gib) GiB)"
  # shellcheck disable=SC1091
  source build/envsetup.sh >/dev/null
  lunch "$LUNCH" || { echo "lunch rc=$?"; exit 1; }
  start=$(date +%s)
  if [ -n "$JOBS" ]; then m -j"$JOBS" "$@"; else m "$@"; fi
  rc=$?
  echo "== $(date) m $* rc=$rc elapsed=$(( $(date +%s) - start ))s out=$(du -sm out | cut -f1)MiB free=$(free_gib)GiB"
  [ $analysis_only = 0 ] && ccache -s 2>/dev/null | grep -E 'cache size|hit rate|cache hit|cache miss' || true
  exit $rc
} 2>&1 | tee "$LOG"
exit "${PIPESTATUS[0]}"
