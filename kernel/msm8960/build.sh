#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Build the Linux 3.4.113 kernel for the BlackBerry Classic in Docker (image
# bb2droid-kernel-build): a pinned commit of LineageOS/android_kernel_sony_msm8x60 plus
# the patch series in patches/.
#
#   kernel/msm8960/build.sh <defconfig> [make targets...]
#   e.g.  build.sh q20_android_defconfig          # zImage
#         build.sh blue_mint_defconfig zImage modules
#
# The kernel source and the build directories live in a Docker named volume
# (the macOS file system is case-insensitive, so a kernel tree cannot be
# checked out on it).  Only the results are copied to out/<OUT_NAME>/.
#
# Environment:
#   JOBS            make -j value (default 4, sized for a Docker VM with 4 GiB)
#   LOG             build log path (default out/<OUT_NAME>/build.log)
#   KERNEL_REPO     default https://github.com/LineageOS/android_kernel_sony_msm8x60
#   KERNEL_COMMIT   pinned base commit (default: a commit of the lineage-18.1 branch)
#   CONFIG_FRAGMENT configuration fragment merged after the defconfig (path
#                   relative to this folder)
#   PATCHES         1 applies patches/*.patch on the base commit, 0 does not
#                   (default: only when the defconfig name starts with q20)
#   OUT_NAME        name of the result and build directory (default: the
#                   defconfig name; give one when a fragment is merged)
#   CLEAN=1         delete that build directory and build from scratch
#   BB2DROID_KERNEL_VOLUME  Docker volume holding the kernel tree and the build
#                   directories (default bb2droid-kernel-src)
#   BB2DROID_KERNEL_IMAGE   Docker image to build in (default
#                   bb2droid-kernel-build; made from the Dockerfile when absent)
#   GPU_FW_DIR      folder with the Adreno 225 microcode (default
#                   local/gpu-firmware at the repository root; see README.md)
set -euo pipefail

if [ $# -lt 1 ]; then
    sed -n '5,34p' "$0" >&2
    exit 2
fi

HERE=$(cd "$(dirname "$0")" && pwd)
DEFCONFIG=$1
shift
TARGETS=${*:-zImage}

IMAGE=${BB2DROID_KERNEL_IMAGE:-bb2droid-kernel-build}
VOLUME=${BB2DROID_KERNEL_VOLUME:-bb2droid-kernel-src}
KERNEL_REPO=${KERNEL_REPO:-https://github.com/LineageOS/android_kernel_sony_msm8x60}
KERNEL_COMMIT=${KERNEL_COMMIT:-e52cfeafb72d86941552af50afeb21407fb96778}
JOBS=${JOBS:-4}
OUT_NAME=${OUT_NAME:-$DEFCONFIG}
OUT=$HERE/out/$OUT_NAME
LOG=${LOG:-$OUT/build.log}

mkdir -p "$OUT" "$(dirname "$LOG")"

# Docker Desktop's docker may exist only as an alias of the interactive shell
# (not on a script's PATH).  If it is missing, use the executable inside Docker.app.
if ! command -v docker >/dev/null 2>&1; then
    for d in /Applications/Docker.app/Contents/Resources/bin "$HOME/.docker/bin" /usr/local/bin /opt/homebrew/bin; do
        if [ -x "$d/docker" ]; then PATH="$d:$PATH"; export PATH; break; fi
    done
fi
command -v docker >/dev/null 2>&1 || { echo "docker not found (is Docker Desktop running, and is docker on PATH?)." >&2; exit 127; }

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    docker build -t "$IMAGE" "$HERE"
fi
docker volume create "$VOLUME" >/dev/null

# Adreno 225 microcode.  It is not part of the repository: the user places the
# files in local/gpu-firmware (see README.md; check them with check-gpu-fw.sh).
# Only configurations whose CONFIG_EXTRA_FIRMWARE names the files need it
# (both Android configurations).  The folder is mounted read-only when present;
# container-build.sh stops the build when such a configuration finds it missing.
ROOT=$(cd "$HERE/../.." && pwd)
GPUFW=${GPU_FW_DIR:-$ROOT/local/gpu-firmware}
GPUFW_MOUNT=()
if [ -d "$GPUFW" ]; then GPUFW_MOUNT=(-v "$GPUFW":/gpufw:ro); fi

# The block ends with the container's exit status, so that a failed build fails this script
# (pipefail; tee itself succeeds) instead of looking like a success next to the results of an
# earlier build in the same folder.
{
    echo "# kernel/msm8960 build.sh"
    echo "# start: $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo "# defconfig=$DEFCONFIG out=$OUT_NAME targets=$TARGETS jobs=$JOBS fragment=${CONFIG_FRAGMENT:-none}"
    echo "# repo=$KERNEL_REPO commit=$KERNEL_COMMIT"
    echo "# image=$IMAGE ($(docker image inspect -f '{{.Id}}' "$IMAGE")) volume=$VOLUME"
    rc=0
    docker run --rm \
        -v "$VOLUME":/src \
        -v "$HERE":/tool:ro \
        -v "$OUT":/out \
        ${GPUFW_MOUNT[@]+"${GPUFW_MOUNT[@]}"} \
        -e KERNEL_REPO="$KERNEL_REPO" \
        -e KERNEL_COMMIT="$KERNEL_COMMIT" \
        -e DEFCONFIG="$DEFCONFIG" \
        -e OUT_NAME="$OUT_NAME" \
        -e TARGETS="$TARGETS" \
        -e JOBS="$JOBS" \
        -e CLEAN="${CLEAN:-0}" \
        -e PATCHES="${PATCHES:-auto}" \
        -e CONFIG_FRAGMENT="${CONFIG_FRAGMENT:-}" \
        -e GPUFW_HOST="$GPUFW" \
        "$IMAGE" sh /tool/container-build.sh || rc=$?
    echo "# end: $(date '+%Y-%m-%d %H:%M:%S %Z') exit $rc"
    exit $rc
} 2>&1 | tee "$LOG"

if [ -f "$OUT/zImage" ]; then
    (cd "$OUT" && shasum -a 256 zImage && ls -l zImage)
fi
