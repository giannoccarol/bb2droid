#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Copy the images of the last build out of the Docker output volume, to a new folder on this
# computer, for tools/release/assemble.py.
#
#   android/build/export.sh <new folder>
#
# Copies from target/product/classic/ of the output volume the build record bb2droid-build.json
# (written by build.sh; it names the flavour, the switches, the signing certificates and the SHA-256
# of each image the build made) and the images it names (system.img, vendor.img, ramdisk.img).
# Then checks every copied image against the record. The folder must not exist yet; it is made
# as <folder>.part and renamed at the end. system.img is about 3 GiB.
#
# Environment:
#   BB2DROID_ANDROID_IMAGE        image name (default bb2droid-android-build)
#   BB2DROID_ANDROID_OUT_VOLUME   output volume (default bb2droid-android-out)
#   BB2DROID_ANDROID_NAME         container name prefix (default bb2droid-android-build; the
#                                 container is <prefix>-export and is removed at the end)
set -euo pipefail

[ $# = 1 ] || { awk 'NR > 3 && /^#/ { sub(/^# ?/, ""); print; next } NR > 3 { exit }' "$0" >&2; exit 64; }
IMAGE="${BB2DROID_ANDROID_IMAGE:-bb2droid-android-build}"
OUT_VOLUME="${BB2DROID_ANDROID_OUT_VOLUME:-bb2droid-android-out}"
NAME="${BB2DROID_ANDROID_NAME:-bb2droid-android-build}-export"
command -v docker >/dev/null 2>&1 || export PATH="$PATH:/Applications/Docker.app/Contents/Resources/bin"
command -v docker >/dev/null 2>&1 || { echo "docker not found on PATH." >&2; exit 1; }

target="$1"
case $target in /*) ;; *) target="$PWD/$target" ;; esac
if [ -e "$target" ] || [ -e "$target.part" ]; then
  echo "$target or $target.part exists already; give a new folder." >&2
  exit 1
fi
docker volume inspect "$OUT_VOLUME" >/dev/null 2>&1 || { echo "No volume $OUT_VOLUME." >&2; exit 1; }
mkdir -p "$target.part"
trap 'rm -rf "$target.part"' EXIT

docker run --rm --name "$NAME" --platform linux/amd64 \
  -v "$OUT_VOLUME":/out:ro -v "$target.part":/export \
  "$IMAGE" /bin/bash -c '
    set -e
    p=/out/target/product/classic
    [ -f "$p/bb2droid-build.json" ] || { echo "no build record in the output volume: build with android/build/build.sh first" >&2; exit 1; }
    names=$(python3 -I -c "import json, sys; print(\" \".join(sorted(json.load(open(sys.argv[1]))[\"images\"])))" "$p/bb2droid-build.json")
    for f in bb2droid-build.json $names; do
      cp "$p/$f" /export/
    done'

# Every image copied must be the one the record names.
python3 -I - "$target.part" <<'EOF'
import hashlib, json, os, sys
folder = sys.argv[1]
with open(os.path.join(folder, 'bb2droid-build.json'), encoding='utf-8') as source:
    images = json.load(source).get('images', {})
for name in sorted(os.listdir(folder)):
    if not name.endswith('.img'):
        continue
    digest = hashlib.sha256()
    with open(os.path.join(folder, name), 'rb') as image:
        for block in iter(lambda: image.read(1 << 24), b''):
            digest.update(block)
    expected = images.get(name, {}).get('sha256')
    if expected != digest.hexdigest():
        sys.exit('%s is not the image the build record names (built by another build than the record?)' % name)
    print('%s  %s' % (digest.hexdigest(), name))
EOF
mv "$target.part" "$target"
trap - EXIT
echo "Exported to $target"
