#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# sdcard-write.sh: apply a card plan to an ordinary file. For tests and for making a card
# image file; it does not write to a disk, a card reader or a phone.
#
# The card in the phone is written by the installer (installer/bb2droid install), through
# the phone. There is no way here to write to a disk of the computer: the only target is
# file:<path>, and a path under /dev is refused.
#
# Usage (from anywhere; needs python3 only)
#   sdcard-write.sh plan  --card-mib M | --card-bytes N --system system.img --vendor vendor.img [--mode sparse|full]
#                                          make the plan -> <work folder>/sd-plan.json
#   sdcard-write.sh show                   summary of the plan (layout, ranges, amount of data)
#   sdcard-write.sh write  file:<path>     make <path> a card image: a sparse file of the card's size with every
#                                          range of the plan in it, then compare every range with the plan
#   sdcard-write.sh verify file:<path>     compare every range of the plan with <path> (reading only)
#
# Environment
#   BB2DROID_SD_WORK     work folder for the plan (default installer/sdcard/out/work)
#   BB2DROID_SD_PLAN     file name of the plan inside the work folder (default sd-plan.json)
# Layout, the sparse conditions and the checks are described at the top of sdcard.py.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
work=${BB2DROID_SD_WORK:-$here/out/work}
plan=$work/${BB2DROID_SD_PLAN:-sd-plan.json}

die() { echo "sdcard-write: $*" >&2; exit 1; }
sd() { python3 -I "$here/sdcard.py" "$@"; }

target() {
	case ${1:-} in
	file:/dev/* | file:) die "the target must be file:<path> of an ordinary file" ;;
	file:*) file=${1#file:} ;;
	*) die "the only target is file:<path>. The card in the phone is written by installer/bb2droid" ;;
	esac
	if [ -e "$file" ] && [ ! -f "$file" ]; then die "$file is not an ordinary file"; fi
}

cmd=${1:-}
[ $# -ge 1 ] && shift
case $cmd in
plan)
	mkdir -p "$work"
	sd plan "$@" -o "$plan"
	echo "plan: $plan"
	;;
show)
	[ -f "$plan" ] || die "no plan $plan. Run plan first"
	sd show "$plan"
	;;
write)
	[ $# -eq 1 ] || die "usage: write file:<path>"
	target "$1"
	[ -f "$plan" ] || die "no plan $plan. Run plan first"
	sd apply "$plan" "$file" --whole-card
	sd verify-file "$plan" "$file"
	;;
verify)
	[ $# -eq 1 ] || die "usage: verify file:<path>"
	target "$1"
	[ -f "$plan" ] || die "no plan $plan. Run plan first"
	[ -f "$file" ] || die "no file $file"
	sd verify-file "$plan" "$file"
	;;
*)
	# Usage: the comment block at the top of this file, without the licence lines.
	awk 'NR > 3 && /^#/ { sub(/^# ?/, ""); print; next } NR > 3 { exit }' "$0"
	exit 2
	;;
esac
