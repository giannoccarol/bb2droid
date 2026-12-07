#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# sdcard-put.sh: the part that runs on the phone, under BB10 (QNX). It writes one range
# received on standard input to a given MiB position of the microSD card, reads it back and
# checks it with cksum. sdcard-write.sh (target "qnx") uploads this script and calls it once
# per range; it is not meant to be called by hand.
#
# WARNING: `put` overwrites the microSD card in the phone.
#
# It avoids what the QNX shell lacks (printf, head, tr, od, xargs, find) and uses only dd,
# cksum, awk, mount, echo and shell built-ins.
#
# Safety checks
#   - The only device accepted is /dev/emmc/sd0 (the whole microSD card). The internal
#     eMMC (/dev/emmc/user0, boot0, boot1, ...) is refused by comparing the name.
#   - Nothing is written while a partition of the card is mounted (BB10 could later flush
#     its cache of the old FAT over the new layout).
#   - A range that extends past the card size of the plan is not written. `check` compares
#     the card size with the plan by actually reading.
#   - After writing, the same range is read back; OK is reported only if cksum and length
#     equal the plan.
#
# Usage
#   sh sdcard-put.sh size  <dev>                                  measure the card size (MiB, rounded down), reading only
#   sh sdcard-put.sh check <dev> <card_mib>                       check device, mounts and size (reading only)
#   sh sdcard-put.sh put   <dev> <seek_mib> <mib> <cksum> <bytes> <card_mib>   standard input -> card, then read-back check
#   sh sdcard-put.sh read  <dev> <seek_mib> <mib>                 read-back cksum only ("SDCARD READ <cksum> <bytes>")
# The last output line is "SDCARD OK ..." on success and "SDCARD FAIL ..." on failure (exit
# code 0 or 1).
#
# For tests: with BB2DROID_SD_TEST=1 an ordinary file outside /dev is accepted in place of the
# device (self-test on the host).

DEV_OK=/dev/emmc/sd0
MIB=1048576

die() {
	echo "SDCARD FAIL $*"
	exit 1
}

isnum() {
	case $1 in
	"" | *[!0-9]*) return 1 ;;
	esac
	return 0
}

CONV=
chkdev() {
	if [ "$1" = "$DEV_OK" ]; then
		[ -b "$1" ] || [ -c "$1" ] || die "$1 is not a device file (is a card inserted?)"
	elif [ "${BB2DROID_SD_TEST:-0}" = 1 ]; then
		case $1 in
		/dev/*) die "test mode only accepts files outside /dev: $1" ;;
		esac
		[ -f "$1" ] || die "test target file $1 does not exist"
		CONV="conv=notrunc"
	else
		die "the only device accepted is $DEV_OK (got: $1)"
	fi
}

# Returns 0 if any partition of the card is mounted
mounted() {
	[ "${BB2DROID_SD_TEST:-0}" = 1 ] && return 1
	mount | awk -v d="$1" 'index($1, d) == 1 { n++; print "SDCARD mounted: " $0 } END { exit n ? 0 : 1 }'
}

# Reads 1 MiB at MiB number $2 and prints the number of bytes read
readlen() {
	set -- $(dd if="$1" bs=$MIB skip="$2" count=1 2>/dev/null | cksum)
	echo "${2:-0}"
}

# Measures the card size (MiB) by bisection: the number of the last MiB that reads
# completely, plus 1.
cardsize() {
	lo=0
	hi=131072
	[ "$(readlen "$1" 0)" = $MIB ] || die "could not read the first MiB of $1"
	while [ $((hi - lo)) -gt 1 ]; do
		mid=$(((lo + hi) / 2))
		if [ "$(readlen "$1" $mid)" = $MIB ]; then lo=$mid; else hi=$mid; fi
	done
	echo $((lo + 1))
}

cmd=${1:-}
case $cmd in
size)
	[ $# -eq 2 ] || die "usage: size <dev>"
	chkdev "$2"
	n=$(cardsize "$2")
	echo "SDCARD OK size dev=$2 card_mib=$n"
	;;
check)
	[ $# -eq 3 ] || die "usage: check <dev> <card_mib>"
	chkdev "$2"
	isnum "$3" || die "card_mib is not a number"
	if mounted "$2"; then die "a partition of $2 is mounted. Unmount it first (umount)"; fi
	[ "$(readlen "$2" $(($3 - 1)))" = $MIB ] || die "the card is smaller than the plan ($3 MiB)"
	[ "$(readlen "$2" "$3")" = $MIB ] && die "the card is larger than the plan ($3 MiB). Make the plan again for the real size"
	echo "SDCARD OK check dev=$2 card_mib=$3 unmounted"
	;;
put)
	[ $# -eq 7 ] || die "usage: put <dev> <seek_mib> <mib> <cksum> <bytes> <card_mib>"
	dev=$2 seek=$3 mib=$4 want=$5 bytes=$6 card=$7
	chkdev "$dev"
	for v in "$seek" "$mib" "$want" "$bytes" "$card"; do
		isnum "$v" || die "argument is not a number: $v"
	done
	[ "$mib" -ge 1 ] && [ "$mib" -le 1024 ] || die "range size of $mib MiB is outside 1-1024"
	[ $((mib * MIB)) -eq "$bytes" ] || die "bytes ($bytes) does not match mib ($mib)"
	[ $((seek + mib)) -le "$card" ] || die "range (seek $seek + $mib) extends past the card ($card MiB)"
	if mounted "$dev"; then die "a partition of $dev is mounted"; fi
	# With different ibs and obs, dd collects the short reads of the pipe into 1 MiB blocks
	# for writing (seek counts in units of obs).
	dd of="$dev" ibs=65536 obs=$MIB seek="$seek" $CONV 2>&1 || die "dd write failed seek=$seek"
	set -- $(dd if="$dev" bs=$MIB skip="$seek" count="$mib" 2>/dev/null | cksum)
	got=${1:-none} len=${2:-0}
	[ "$len" = "$bytes" ] || die "read-back length $len != $bytes (seek=$seek)"
	[ "$got" = "$want" ] || die "read-back cksum $got != $want (seek=$seek mib=$mib)"
	echo "SDCARD OK put seek=$seek mib=$mib cksum=$got"
	;;
read)
	[ $# -eq 4 ] || die "usage: read <dev> <seek_mib> <mib>"
	chkdev "$2"
	isnum "$3" && isnum "$4" || die "argument is not a number"
	set -- $(dd if="$2" bs=$MIB skip="$3" count="$4" 2>/dev/null | cksum)
	echo "SDCARD READ ${1:-none} ${2:-0}"
	echo "SDCARD OK read"
	;;
*)
	die "usage: size|check|put|read (see the comment at the top of the file)"
	;;
esac
exit 0
