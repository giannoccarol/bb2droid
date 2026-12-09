#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Fetch the prebuilt apps of the Android 11 image that this repository does not hold.
#
#   android/lineage-18.1/fetch-apps.sh <LineageOS 18.1 source root>
#
# Each APK is downloaded from its project's own release over https, checked against the size and
# sha256 pinned below, and put with its Android.bp (from android/lineage-18.1/apps/) into
# <root>/vendor/q20-apps/<module>/. devices/classic/android-11/device/apps.mk includes a module only
# when that folder holds it. A file that is already there with the right sha256 is not fetched
# again. Needs bash, curl and sha256sum; runs on the host or in the build container.
#
# Aurora Store 4.8.5 (versionCode 77), AuroraOSS, GPL-3.0: the official release APK
#   https://gitlab.com/AuroraOSS/AuroraStore/-/releases/4.8.5 (2026-11-28)
#   signing certificate SHA-256 4c626157ad02bda3401a7263555f68a79663fc3e13a4d4369a12570941aa280f
#   (apksigner verify --print-certs); updates the app downloads must carry the same certificate.
set -euo pipefail

root=${1:?usage: fetch-apps.sh <LineageOS 18.1 source root>}
here=$(cd "$(dirname "$0")" && pwd)
[ -d "$root/build/make" ] || { echo "not a LineageOS source root: $root" >&2; exit 1; }

# module url size sha256
fetch() {
	local module=$1 url=$2 size=$3 sha=$4
	local dir="$root/vendor/q20-apps/$module" apk
	apk="$dir/$module.apk"
	mkdir -p "$dir"
	if [ -f "$apk" ] && echo "$sha  $apk" | sha256sum -c --status -; then
		echo "$module: already in place"
	else
		local tmp
		tmp=$(mktemp "$dir/.fetch.XXXXXX")
		curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp" "$url"
		if [ "$(stat -c %s "$tmp")" != "$size" ] || ! echo "$sha  $tmp" | sha256sum -c --status -; then
			rm -f "$tmp"
			echo "$module: the download does not match the pinned size and sha256; nothing installed" >&2
			exit 1
		fi
		mv "$tmp" "$apk"
		chmod 0644 "$apk"
		echo "$module: fetched and checked"
	fi
	install -m 0644 "$here/apps/$module.bp" "$dir/Android.bp"
}

fetch AuroraStore \
	"https://gitlab.com/-/project/6922885/uploads/4607a6c0c99b23c9f29d978dc7b44169/AuroraStore-4.8.5.apk" \
	9951544 \
	8de3fee45516ceff15564606adc63e1032c9460c49521aa0c2fee9065d0424a1
