#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Run a LineageOS 19.1 build for the BlackBerry Classic.
#
# Run inside the build container:
#   # Analysis only (soong bootstrap, Android.bp analysis, kati). Compiles nothing.
#   # 15-25 minutes, about 5 GiB in out/.
#   BB2DROID_ANDROID_DETACH=1 android/build/run.sh 'BB2DROID_FLAVOUR=dev /bb2droid/android/build/build.sh nothing'
#   # Full build of the dev flavour (signed with the public AOSP test keys).
#   BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
#       'BB2DROID_FLAVOUR=dev BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
#   # Full build of the standard flavour, signed with your own keys. run.sh mounts the folder of the
#   # computer that BB2DROID_SIGNING_KEYS names (outside the quotes) and passes its place on.
#   BB2DROID_SIGNING_KEYS=/Volumes/<keys>/bb2droid BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
#       'BB2DROID_FLAVOUR=standard BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
#   # The standard flavour signed with the public AOSP test keys, for a release that says so
#   # (tools/release/assemble.py --test-keys; docs/security.md, item 1 of the minimum bar).
#   BB2DROID_TEST_KEYS=1 BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
#       'BB2DROID_FLAVOUR=standard BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh systemimage vendorimage ramdisk'
#   # One image again, to go with images of an earlier build (see BUILD_DATETIME below).
#   BB2DROID_ANDROID_DETACH=1 android/build/run.sh \
#       'BB2DROID_FLAVOUR=dev BUILD_DATETIME=<seconds> BB2DROID_BUILD_CONFIRM=1 /bb2droid/android/build/build.sh vendorimage'
#   # Progress: docker logs -f bb2droid-android-build
#   # Result:   the last "rc=" line of /lineage/.q20-build/<number>-<targets>.log
#
# What it does: checks the flavour, its build switches and the signing keys against
# devices/classic/android/flavours.json (android/build/flavour.py), then lunch and m <targets>,
# keeping a log (.log) and a record of the size of out/ and of memory use every 30 seconds (.mon)
# under /lineage/.q20-build/ in the source volume. The logs survive if Docker restarts and the
# container is lost; running the same command again lets ninja continue where it stopped.
# When the targets make images (systemimage, vendorimage, ramdisk, droid), it also makes the list
# of app certificates (apkcerts-list) and, after a successful build, writes the build record
# out/target/product/classic/bb2droid-build.json: flavour, switches, signing certificates, the
# SHA-256 and file list of each image built, the certificate of every app and the state of the
# device tree. tools/release/assemble.py checks images against it.
#
# Environment:
#   BB2DROID_FLAVOUR        standard or dev (required). See flavours.json and android/README.md.
#                      standard: own signing keys required, Q20_FIRMWARE_IN_IMAGE=true
#                      refused.
#   BB2DROID_SIGNING_KEYS   the signing key folder, relative to the source tree root. run.sh sets
#                      it to vendor/bb2droid-keys when it mounts a folder of the computer there.
#                      Required for standard. For dev it may be empty (the public AOSP test keys,
#                      the build's default) or aosp-test (the same keys through a folder of links
#                      named like a key folder, vendor/bb2droid-aosp-test-keys, so that the
#                      signing path runs exactly as it does with real keys). Of the folder only the
#                      certificates are read here; the build itself signs with the private keys.
#   BB2DROID_TEST_KEYS      1: sign the standard flavour with the build's default keys, the public
#                      AOSP test keys, instead of refusing them. For a release that says it is
#                      signed with them (assemble.py --test-keys); BB2DROID_SIGNING_KEYS must be
#                      empty, and the images say ro.build.tags=test-keys. Refused for dev, which
#                      takes those keys as it is. Everything else of standard stays.
#   BB2DROID_LUNCH          lunch combination (default lineage_classic-userdebug)
#   BB2DROID_JOBS           value for m -j (default: soong's own choice for analysis, 8 otherwise)
#   BB2DROID_HIGHMEM_JOBS   NINJA_HIGHMEM_NUM_JOBS (default 1: how many large jobs such as
#                      metalava or R8 run at once)
#   BB2DROID_BUILD_CONFIRM  must be 1 to start any target other than `nothing` (guards against
#                      starting a build of several hours by mistake)
#   BB2DROID_MIN_FREE       free space in GiB required to start a target other than `nothing`
#                      (default 120)
#   BB2DROID_PREFLIGHT      1: only run the checks that can refuse a start (flavour, switches, keys,
#                      confirmation, free space), print the result and exit; nothing is built,
#                      no log is opened and nothing is written. run.sh uses it before it starts a
#                      build in the background.
#   BUILD_DATETIME     the build's date in seconds since 1970-01-01 UTC (default: the time the build
#                      starts). The build system reads it itself; build.sh only checks that it is a
#                      number and logs it. It becomes ro.*.build.date.utc and, as month, day, hour
#                      and minute, part of the build fingerprint of every image whose build.prop
#                      this run writes. Android compares the fingerprints of the system and the
#                      vendor image at every start and shows "There's an internal problem with your
#                      device" when they differ, so images built at different times do not go
#                      together. To build one image again for images that exist, give this run their
#                      date: the value of ro.system.build.date.utc (or ro.vendor.build.date.utc) of
#                      the image that stays. tools/release/assemble.py compares the fingerprints of
#                      the two images and names the value when they differ. The build record of such
#                      a run names only the image it made, so it does not serve for a release of both
#                      images (a standard release needs one record for both: build them in one run).
#   CCACHE_MAXSIZE     ccache limit (default 30G). run.sh sets USE_CCACHE=1, CCACHE_DIR=/ccache.
set -o pipefail   # no -u: the functions of build/envsetup.sh read undefined variables

ROOT="${LINEAGE_ROOT:-/lineage}"
LUNCH="${BB2DROID_LUNCH:-lineage_classic-userdebug}"
LOGDIR="$ROOT/.q20-build"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FLAVOUR_PY="$HERE/flavour.py"
# Usage: the comment block at the top of this file, without the licence lines.
[ $# -ge 1 ] || { awk 'NR > 3 && /^#/ { sub(/^# ?/, ""); print; next } NR > 3 { exit }' "$0" >&2; exit 64; }

analysis_only=0
[ "$*" = "nothing" ] && analysis_only=1
# Goals that make images get the app certificate list and a build record.
makes_images=0
for goal in "$@"; do
  case $goal in systemimage | vendorimage | ramdisk | droid | droidcore) makes_images=1 ;; esac
done

cd "$ROOT" || exit 1

# Flavour, its fixed switches, signing keys. Before anything is written.
FLAVOUR="${BB2DROID_FLAVOUR:-}"
KEYS="${BB2DROID_SIGNING_KEYS:-}"
# 1: the standard flavour signed with the build's default keys, the public AOSP test keys.
case ${BB2DROID_TEST_KEYS:-} in
  "" | 0) TEST_KEYS=() ; unset BB2DROID_TEST_KEYS ;;
  1) TEST_KEYS=(--test-keys) ; export BB2DROID_TEST_KEYS=1 ;;
  *) echo "BB2DROID_TEST_KEYS takes 1 (or nothing), got $BB2DROID_TEST_KEYS." >&2; exit 3 ;;
esac
if [ -z "$FLAVOUR" ]; then
  echo "BB2DROID_FLAVOUR must be standard or dev (devices/classic/android/flavours.json; android/README.md)." >&2
  exit 3
fi
fixed=$(python3 -I "$FLAVOUR_PY" switches "$FLAVOUR") || exit 3
keyinfo=$(python3 -I "$FLAVOUR_PY" check-keys "$FLAVOUR" "$KEYS" --root "$ROOT" "${TEST_KEYS[@]}") || exit 3
platform_cert=$(printf '%s\n' "$keyinfo" | sed -n 's/^platform_cert_sha256=//p')
key_kind=$(printf '%s\n' "$keyinfo" | sed -n 's/^kind=//p')
free_gib() {
  local v h; v=$(df -BG --output=avail "$ROOT/out" | tail -1 | tr -dc '0-9'); h="${BB2DROID_HOST_FREE_GIB:-}"
  if [ -n "$h" ] && [ "$h" -lt "$v" ]; then echo "$h"; else echo "$v"; fi
}
# The checks that can refuse a start. Before anything is written.
case ${BUILD_DATETIME:-} in
  *[!0-9]*) echo "BUILD_DATETIME must be a number of seconds since 1970 (for example the ro.system.build.date.utc of an image), not '$BUILD_DATETIME'." >&2
            exit 3 ;;
esac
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
  echo "build.sh: checks passed ($*; flavour $FLAVOUR, keys $key_kind, platform certificate $platform_cert)"
  exit 0
fi

# The switches the flavour fixes, the flavour itself and the key folder for device.mk.
while IFS='=' read -r name value; do
  [ -n "$name" ] && export "$name=$value"
done <<< "$fixed"
export BB2DROID_FLAVOUR="$FLAVOUR"
case $KEYS in
  "") unset BB2DROID_SIGNING_KEYS ;;
  aosp-test) BB2DROID_SIGNING_KEYS=$(python3 -I "$FLAVOUR_PY" link-aosp-test-keys --root "$ROOT") || exit 3
             export BB2DROID_SIGNING_KEYS ;;
  *) export BB2DROID_SIGNING_KEYS="$KEYS" ;;
esac
goals=("$@")
[ $makes_images = 1 ] && goals+=(apkcerts-list)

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
  echo "== $(date) build.sh $* (flavour $FLAVOUR, keys $key_kind ${BB2DROID_SIGNING_KEYS:-build default}, platform certificate $platform_cert, lunch $LUNCH, BUILD_DATETIME ${BUILD_DATETIME:-not set}, -j${JOBS:-default}, highmem ${NINJA_HIGHMEM_NUM_JOBS:-default}, free $(free_gib) GiB)"
  # shellcheck disable=SC1091
  source build/envsetup.sh >/dev/null
  lunch "$LUNCH" || { echo "lunch rc=$?"; exit 1; }
  record="$OUT/bb2droid-build.json"
  # A record from an earlier build must not stand next to images this build changes.
  [ $makes_images = 1 ] && rm -f "$record"
  start=$(date +%s)
  if [ -n "$JOBS" ]; then m -j"$JOBS" "${goals[@]}"; else m "${goals[@]}"; fi
  rc=$?
  echo "== $(date) m ${goals[*]} rc=$rc elapsed=$(( $(date +%s) - start ))s out=$(du -sm out | cut -f1)MiB free=$(free_gib)GiB"
  [ $analysis_only = 0 ] && ccache -s 2>/dev/null | grep -E 'cache size|hit rate|cache hit|cache miss' || true
  if [ $rc = 0 ] && [ $makes_images = 1 ]; then
    python3 -I "$FLAVOUR_PY" record --flavour "$FLAVOUR" --root "$ROOT" --product-out "$OUT" --keys "$KEYS" \
        --lunch "$LUNCH" --targets "$*" --out "$record" || rc=3
  fi
  exit $rc
} 2>&1 | tee "$LOG"
exit "${PIPESTATUS[0]}"
