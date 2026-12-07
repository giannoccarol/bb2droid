#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Prepare the fetched Adreno 225 driver for Android 12L: copy it and overwrite one
# extension-name string in one library.
#
# The one change: in vendor/lib/egl/eglsubAndroid.so, in the list of EGL extensions the
# sub-driver advertises,
#   "EGL_KHR_gl_colorspace" -> "DIS_ABL_ED_colorspace"   (file offset 0x775f, 21 bytes, same length)
# No code is altered.
#
# Why: since Android 8, libhwui (EglManager::createSurface) passes
# EGL_GL_COLORSPACE_KHR = EGL_GL_COLORSPACE_LINEAR_KHR to eglCreateWindowSurface whenever the
# driver advertises EGL_KHR_gl_colorspace. This driver, built for Android 4.4, rejects that
# attribute with EGL_BAD_ATTRIBUTE, so no window surface can be created. With the name gone,
# hasColorSpaceSupport in the libEGL wrapper and EglExtensions.glColorSpace in hwui are
# false and the attribute is not passed. Android 12L still has that code
# (frameworks/base libs/hwui/renderthread/EglManager.cpp, frameworks/native
# opengl/libs/EGL/egl_display.cpp and egl_platform_entries.cpp).
#
# The same change was published in the source repository as commit
# 4506ae269bc412a256fcdcd1d0f7e138010055d6, "blue-common: Disable EGL_KHR_gl_colorspace
# extension declaration". The result of this script must have the same sha256 as that
# commit's eglsubAndroid.so.
#
# Usage: patch-blobs.sh [source folder] [result folder]
#   default source: <repository>/local/gpu-driver/original   (made by fetch-blobs.sh)
#   default result: <repository>/local/gpu-driver/patched
# The source is not modified: everything is copied to the result folder and changed there.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"
SRC="${1:-$REPO_ROOT/local/gpu-driver/original}"
OUT="${2:-$REPO_ROOT/local/gpu-driver/patched}"

[ -d "$SRC" ] || { echo "source folder missing: $SRC (run fetch-blobs.sh first)" >&2; exit 1; }
[ "$SRC" != "$OUT" ] || { echo "source and result are the same folder" >&2; exit 1; }

echo "checking the source against blobs-original.sha256"
( cd "$SRC" && shasum -a 256 -c "$HERE/blobs-original.sha256" >/dev/null ) || {
    echo "the source differs from blobs-original.sha256" >&2; exit 1; }

mkdir -p "$OUT"
cp -R "$SRC/." "$OUT/"

# file | offset (hex) | string to replace | new string | sha256 before | sha256 after
PATCHES='vendor/lib/egl/eglsubAndroid.so|775f|EGL_KHR_gl_colorspace|DIS_ABL_ED_colorspace|b55d0b528c93474bee70a6f60af86a86300a597ca8b6b03d00946b4174dc6558|f5fafdd1d7ba712d321083accd90ded4e0889f59758a934a9e191ff0d7984873'

printf '%s\n' "$PATCHES" | while IFS='|' read -r file off old new sha_before sha_after; do
    [ -n "$file" ] || continue
    python3 -I - "$OUT/$file" "$off" "$old" "$new" "$sha_before" "$sha_after" <<'PY'
import hashlib
import sys

path, off, old, new, sha_before, sha_after = sys.argv[1:7]
off = int(off, 16)
old_b, new_b = old.encode(), new.encode()
data = bytearray(open(path, "rb").read())
before = hashlib.sha256(data).hexdigest()
if before == sha_after:
    print("already modified: %s" % path)
    sys.exit(0)
if before != sha_before:
    sys.exit("sha256 before the change does not match: %s\n  expected %s\n  actual   %s" % (path, sha_before, before))
if len(old_b) != len(new_b):
    sys.exit("refusing a replacement of a different length")
if data.count(old_b) != 1:
    sys.exit("'%s' must occur exactly once (found %d times)" % (old, data.count(old_b)))
if data.find(old_b) != off:
    sys.exit("offset mismatch: expected 0x%x, found 0x%x" % (off, data.find(old_b)))
data[off:off + len(old_b)] = new_b
after = hashlib.sha256(data).hexdigest()
if after != sha_after:
    sys.exit("sha256 after the change does not match: expected %s, actual %s" % (sha_after, after))
open(path, "wb").write(data)
print("modified: %s @0x%x  %s -> %s" % (path, off, old, new))
print("  sha256 before %s" % before)
print("  sha256 after  %s" % after)
PY
done

( cd "$OUT" && find . -type f ! -name 'PATCHED.sha256' | sed 's|^\./||' | LC_ALL=C sort | xargs shasum -a 256 > PATCHED.sha256 )
echo "result: $OUT (file list in PATCHED.sha256)"

# Reference copy fetched by fetch-blobs.sh into the folder next to the source.
REF="$(dirname "$SRC")/reference/vendor/lib/egl/eglsubAndroid.so"
if [ -f "$REF" ]; then
    if cmp -s "$REF" "$OUT/vendor/lib/egl/eglsubAndroid.so"; then
        echo "compare: byte-identical to the eglsubAndroid.so published in the source repository (lineage-18.1)"
    else
        echo "compare FAILED: differs from the eglsubAndroid.so published in the source repository (lineage-18.1)" >&2; exit 1
    fi
fi
