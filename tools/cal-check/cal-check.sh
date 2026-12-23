#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# cal-check.sh: are the eMMC areas below user0 the same at the end of a Linux run as at its start?
# Those areas hold BB10's partition table, the per-phone data (nvram0 and the unnamed region), the
# modem calibration (cal_work0), dmi0, both BB10 OS slots and the modem firmware (radio0). Issue
# #42 asks for the calibration to be byte-identical before and after any modem work; BB10 itself
# writes cal_work0 all the time, so both hashes are taken within one Linux run.
#
#   sh cal-check.sh check     what is there: the device, its size and type, where the state would
#                             go. Reads no sector
#   sh cal-check.sh save      hashes every range and keeps the hashes in a file in RAM (tmpfs,
#                             ramfs or the initramfs root); refuses when a saved state exists
#   sh cal-check.sh compare   hashes every range again and prints "CALCHECK same" or
#                             "CALCHECK changed <range names>"
#   sh cal-check.sh forget    removes the saved state
#
# Read-only for the eMMC: dd only reads the whole-disk node, with if= and never of=. No hash is
# ever printed: a hash of per-phone data identifies the phone. The state file goes away at the
# next restart. Runs under Android's mksh and toybox (root shell of a dev image) and under the
# busybox sh of the test kernel's initramfs. About 1.4 GiB is read per hash pass.
#
# Output lines start with CALCHECK; a failure prints "CALCHECK FAIL <reason>" and exits 1.
# The host test (hosttest/run.sh) runs it against a sparse file: only then (CALCHECK_DEV naming a
# regular file) are CALCHECK_DIR and CALCHECK_SYS taken from the environment.

# name:first sector:sector count, from docs/research/emmc.md. Every value is a multiple of 128
# sectors, so dd reads in 64 KiB blocks.
RANGES='ptable:0:128 nvram0:128:8064 cal_work0:8192:73728 unnamed:81920:114688 dmi0:196608:65536 os0:262144:1048576 os1:1310720:1048576 radio0:2359296:524288'
NRANGES=8
USER0_FIRST=2883584
EMMC_SIZES='30777344 30535680'     # the chips seen in a Classic
STATE_NAME=q20-cal-check.sums

say() { echo "CALCHECK $*"; }
fail() { echo "CALCHECK FAIL $*"; exit 1; }

TEST=0
if [ -n "${CALCHECK_DEV:-}" ] && [ -f "$CALCHECK_DEV" ]; then
	TEST=1
	DEV=$CALCHECK_DEV
	SYS=${CALCHECK_SYS:-}
else
	DEV=
	for d in /dev/block/mmcblk0 /dev/mmcblk0; do
		if [ -b "$d" ]; then
			DEV=$d
			break
		fi
	done
	SYS=/sys/block/mmcblk0
fi

# The file system type that holds directory $1, from /proc/mounts (longest matching mount point).
fstype_of() {
	awk -v d="$1" '
		{ mp = $2; ok = (mp == "/" || d == mp || index(d "/", mp "/") == 1) }
		ok && length(mp) > best { best = length(mp); t = $3 }
		END { print t }' /proc/mounts
}

# Sets STATE to the state file in a RAM file system, or leaves it empty.
find_state() {
	STATE=
	if [ "$TEST" = 1 ]; then
		[ -n "${CALCHECK_DIR:-}" ] && [ -d "$CALCHECK_DIR" ] && STATE=$CALCHECK_DIR/$STATE_NAME
		STATE_FS=test
		return 0
	fi
	for d in /tmp /mnt /dev; do
		[ -d "$d" ] && [ -w "$d" ] || continue
		t=$(fstype_of "$d")
		case $t in
		tmpfs | ramfs | rootfs)
			STATE=$d/$STATE_NAME
			STATE_FS=$t
			return 0
			;;
		esac
	done
	return 0
}

# Checks that DEV is this phone's eMMC user area (as android/emmc-init does: type MMC and the
# size of the whole user area).
check_dev() {
	[ -n "$DEV" ] || fail "no mmcblk0 (is the eMMC registered? q20_emmc=on or rw)"
	if [ -n "$SYS" ]; then
		[ -r "$SYS/size" ] || fail "no $SYS/size"
		size=$(cat "$SYS/size")
		case " $EMMC_SIZES " in
		*" $size "*) ;;
		*) fail "mmcblk0 has $size sectors, not one of $EMMC_SIZES: not this phone's eMMC" ;;
		esac
		type=$(cat "$SYS/device/type" 2>/dev/null)
		[ "$type" = MMC ] || fail "mmcblk0 is of type '$type', not MMC"
	fi
	return 0
}

# hash_range <first> <count>: prints the sha256 of the sectors, or fails.
hash_range() {
	rm -f "$STATE.rc"
	h=$( { dd if="$DEV" bs=65536 skip=$(($1 / 128)) count=$(($2 / 128)) 2>/dev/null; echo $? > "$STATE.rc"; } | sha256sum)
	rc=$(cat "$STATE.rc" 2>/dev/null)
	rm -f "$STATE.rc"
	[ "$rc" = 0 ] || fail "dd could not read sectors $1+$2 (rc=$rc)"
	h=${h%% *}
	[ ${#h} = 64 ] || fail "sha256sum gave no hash"
	echo "$h"
}

# Prints "<name> <hash>" for every range.
hash_all() {
	for r in $RANGES; do
		name=${r%%:*}
		rest=${r#*:}
		first=${rest%%:*}
		count=${rest#*:}
		h=$(hash_range "$first" "$count") || { echo "$h"; return 1; }
		echo "$name $h"
	done
}

st_check() {
	say "check device=${DEV:-none}"
	check_dev
	say "check size and type ok ($EMMC_SECTORS sectors, MMC); ranges=$NRANGES sectors=$USER0_FIRST"
	find_state
	if [ -z "$STATE" ]; then
		say "check no RAM file system for the state"
	else
		say "check state=$STATE fs=$STATE_FS"
		[ -f "$STATE" ] && say "check a saved state exists" || say "check no saved state"
	fi
	return 0
}

st_save() {
	check_dev
	find_state
	[ -n "$STATE" ] || fail "no RAM file system for the state (looked at /tmp, /mnt, /dev)"
	[ -f "$STATE" ] && fail "a saved state exists; compare against it, or forget it first"
	umask 077
	t0=$(date +%s)
	out=$(hash_all) || { echo "$out"; exit 1; }
	echo "$out" > "$STATE"
	n=$(grep -c . "$STATE")
	[ "$n" = "$NRANGES" ] || { rm -f "$STATE"; fail "only $n of $NRANGES ranges hashed"; }
	say "saved $n ranges, $USER0_FIRST sectors, in $(( $(date +%s) - t0 )) s"
}

st_compare() {
	check_dev
	find_state
	[ -n "$STATE" ] && [ -f "$STATE" ] || fail "no saved state: run save first, in the same Linux run"
	t0=$(date +%s)
	out=$(hash_all) || { echo "$out"; exit 1; }
	changed=
	for r in $RANGES; do
		name=${r%%:*}
		old=$(grep "^$name " "$STATE")
		new=$(echo "$out" | grep "^$name ")
		[ -n "$old" ] || fail "the saved state has no $name"
		[ "$old" = "$new" ] || changed="$changed $name"
	done
	if [ -z "$changed" ]; then
		say "same ($NRANGES ranges, $USER0_FIRST sectors, $(( $(date +%s) - t0 )) s)"
	else
		say "changed$changed"
	fi
}

st_forget() {
	find_state
	[ -n "$STATE" ] && rm -f "$STATE" "$STATE.rc"
	say "forgotten"
}

case ${1:-} in
check) st_check ;;
save) st_save ;;
compare) st_compare ;;
forget) st_forget ;;
*)
	echo "usage: sh cal-check.sh check|save|compare|forget"
	exit 2
	;;
esac
