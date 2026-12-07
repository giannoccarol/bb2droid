#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Fetches the two build inputs that anybody may download, checks them, and puts them where the
# builds look for them under local/ (git-ignored):
#
#   tools/ci/fetch-inputs.sh [ndk] [fonts]          (both when no argument is given)
#
#   ndk     Android NDK r23c (23.2.8568313) for Linux x86_64 -> local/android-ndk-r23c
#           from https://dl.google.com/android/repository/android-ndk-r23c-linux.zip (725 MB).
#           Checked against the size and SHA-1 Google publishes for that file (the NDK
#           downloads list and Google's SDK repository index) and against a SHA-256 taken
#           from a download that matched them. By downloading it you accept the terms Google
#           offers the NDK under. Only the LLVM toolchain (bin and lib64, about 1 GB) is
#           unpacked, which is what the builds here use; BB2DROID_NDK_FULL=1 unpacks all of it.
#           Linux x86_64 only: on another host, install r23c yourself (docs/building.md).
#   fonts   DejaVuSans.ttf and DejaVuSans-Bold.ttf of DejaVu Fonts 2.33 -> local/dejavu
#           from the release archive on SourceForge (5 MB). The archive is checked against a
#           recorded SHA-256 and the two files against bb10/boot-chooser-app/dejavu-2.33.sha256.
#
# An input that is already there and passes its check is left alone, so the script is cheap
# to run again (and after a cache was restored). Nothing else is downloaded, and nothing that
# cannot be redistributed is ever fetched: the BB10 sysroot, the GPU microcode and the stock
# files stay your own business.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
local_dir=$root/local

NDK_URL=https://dl.google.com/android/repository/android-ndk-r23c-linux.zip
NDK_SIZE=724733960
NDK_SHA1=e5053c126a47e84726d9f7173a04686a71f9a67a
NDK_SHA256=6ce94604b77d28113ecd588d425363624a5228d9662450c48d2e4053f8039242
FONT_URL=https://downloads.sourceforge.net/project/dejavu/dejavu/2.33/dejavu-fonts-ttf-2.33.tar.bz2
FONT_SHA256=82a5823a270715913af51915cc20594568f57afb7450abb989695d8808a4194d

digest() { # <1|256> <file>
    if command -v shasum >/dev/null 2>&1; then shasum -a "$1" "$2"; else "sha${1}sum" "$2"; fi | awk '{print $1}'
}
download() { # <url> <file>
    curl -fsSL --retry 3 --retry-delay 5 -o "$2" "$1"
}

fetch_ndk() {
    ndk=$local_dir/android-ndk-r23c
    bin=$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
    marker=$ndk/.fetched-from
    if [ -x "$bin/clang" ] && [ "$(cat "$marker" 2>/dev/null)" = "$NDK_SHA256" ]; then
        echo "fetch-inputs: ndk: local/android-ndk-r23c is in place"
        return 0
    fi
    if [ -e "$ndk" ]; then
        echo "fetch-inputs: ndk: local/android-ndk-r23c exists and was not put there by this script; left alone"
        return 0
    fi
    if [ "$(uname -s)-$(uname -m)" != Linux-x86_64 ]; then
        echo "fetch-inputs: ndk: only the Linux x86_64 archive is fetched; install NDK r23c in local/android-ndk-r23c yourself" >&2
        return 1
    fi
    tmp=$(mktemp -d "$local_dir/ndk-download.XXXXXX")
    echo "fetch-inputs: ndk: downloading $NDK_URL"
    download "$NDK_URL" "$tmp/ndk.zip"
    size=$(wc -c < "$tmp/ndk.zip" | tr -d ' ')
    if [ "$size" != "$NDK_SIZE" ] || [ "$(digest 1 "$tmp/ndk.zip")" != "$NDK_SHA1" ] ||
        [ "$(digest 256 "$tmp/ndk.zip")" != "$NDK_SHA256" ]; then
        echo "fetch-inputs: ndk: the download does not have the recorded size, SHA-1 and SHA-256; removed" >&2
        rm -rf "$tmp"
        return 1
    fi
    if [ "${BB2DROID_NDK_FULL:-0}" = 1 ]; then
        unzip -q "$tmp/ndk.zip" -d "$tmp"
    else
        unzip -q "$tmp/ndk.zip" \
            'android-ndk-r23c/toolchains/llvm/prebuilt/linux-x86_64/bin/*' \
            'android-ndk-r23c/toolchains/llvm/prebuilt/linux-x86_64/lib64/*' \
            'android-ndk-r23c/source.properties' 'android-ndk-r23c/NOTICE' \
            'android-ndk-r23c/NOTICE.toolchain' -d "$tmp"
    fi
    grep -q '^Pkg.Revision = 23\.2\.8568313$' "$tmp/android-ndk-r23c/source.properties" || {
        echo "fetch-inputs: ndk: the archive is not revision 23.2.8568313" >&2
        rm -rf "$tmp"
        return 1
    }
    echo "$NDK_SHA256" > "$tmp/android-ndk-r23c/.fetched-from"
    mv "$tmp/android-ndk-r23c" "$ndk"
    rm -rf "$tmp"
    echo "fetch-inputs: ndk: unpacked to local/android-ndk-r23c"
}

fonts_ok() {
    [ -f "$local_dir/dejavu/DejaVuSans.ttf" ] && [ -f "$local_dir/dejavu/DejaVuSans-Bold.ttf" ] || return 1
    grep -v '^#' "$root/bb10/boot-chooser-app/dejavu-2.33.sha256" | while read -r want name; do
        [ "$(digest 256 "$local_dir/dejavu/$name")" = "$want" ] || exit 1
    done
}

fetch_fonts() {
    if fonts_ok; then
        echo "fetch-inputs: fonts: local/dejavu is in place"
        return 0
    fi
    tmp=$(mktemp -d "$local_dir/font-download.XXXXXX")
    echo "fetch-inputs: fonts: downloading $FONT_URL"
    download "$FONT_URL" "$tmp/fonts.tar.bz2"
    if [ "$(digest 256 "$tmp/fonts.tar.bz2")" != "$FONT_SHA256" ]; then
        echo "fetch-inputs: fonts: the download does not have the recorded SHA-256; removed" >&2
        rm -rf "$tmp"
        return 1
    fi
    tar -xjf "$tmp/fonts.tar.bz2" -C "$tmp" \
        dejavu-fonts-ttf-2.33/ttf/DejaVuSans.ttf dejavu-fonts-ttf-2.33/ttf/DejaVuSans-Bold.ttf
    mkdir -p "$local_dir/dejavu"
    mv "$tmp/dejavu-fonts-ttf-2.33/ttf/DejaVuSans.ttf" "$tmp/dejavu-fonts-ttf-2.33/ttf/DejaVuSans-Bold.ttf" "$local_dir/dejavu/"
    rm -rf "$tmp"
    fonts_ok || { echo "fetch-inputs: fonts: the files differ from bb10/boot-chooser-app/dejavu-2.33.sha256" >&2; return 1; }
    echo "fetch-inputs: fonts: DejaVuSans.ttf and DejaVuSans-Bold.ttf are in local/dejavu"
}

mkdir -p "$local_dir"
[ $# -gt 0 ] || set -- ndk fonts
status=0
for what in "$@"; do
    case $what in
        ndk) fetch_ndk || status=1 ;;
        fonts) fetch_fonts || status=1 ;;
        *) echo "usage: $0 [ndk] [fonts]" >&2; exit 2 ;;
    esac
done
exit $status
