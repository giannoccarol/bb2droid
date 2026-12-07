#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# sdcard-write.sh: write the Android microSD card for the BlackBerry Classic according to a
# plan (plan.json). Runs on a Mac.
#
# ############################################################################
# WARNING: `write` ERASES THE TARGET. It replaces the partition table and the
# contents of the disk or card it is pointed at. Everything on that card is
# lost. With target mac:diskN it writes to the raw disk /dev/rdiskN through
# `sudo dd`: naming the wrong disk destroys that disk. Check the disk name with
# `diskutil list` immediately before every use.
# ############################################################################
#
# The images (system.img 3 GiB, vendor.img 256 MiB) are in the Docker volume
# bb2droid-android-out (BB2DROID_ANDROID_OUT_VOLUME names another; the helper container
# runs the image BB2DROID_ANDROID_IMAGE, default bb2droid-android-build). They are not
# copied to the Mac: sdcard.py, running in the helper container, emits each range on
# standard output, and that stream is piped straight to the target.
# Layout, the sparse conditions and the checks are described at the top of sdcard.py.
#
# Targets
#   mac:diskN    a card reader on the Mac. Needs sudo. Only an external, whole disk of at
#                most 64 GiB whose size equals the plan is accepted, and the disk name has
#                to be typed in again before anything is written.
#   qnx          the card stays in the phone; the data is streamed over SSH to BB10 (QNX),
#                where sdcard-put.sh writes it. The SSH command must be given in BB2DROID_SSH
#                (there is no default); it is called as "$BB2DROID_SSH '<command>'".
#   file:<path>  an ordinary file (for tests, or to make a card image file)
#
# Usage (from the repository root)
#   sdcard-write.sh size  <target>                 measure the card (reading only): MiB for qnx, bytes for mac
#   sdcard-write.sh plan  --card-mib M | --card-bytes N [--mode sparse|full]
#                                                  make the plan -> <work folder>/sd-plan.json
#   sdcard-write.sh show                           summary of the plan (layout, amount to send, time estimate)
#   sdcard-write.sh write <target> [--from ID]     write according to the plan, reading each range back and
#                                                  comparing its cksum. After an interruption continue with --from
#   sdcard-write.sh write <target> --only ID[,ID...]   write only those ranges (e.g. vendor alone; `show` lists the ids)
#   sdcard-write.sh verify <target>                read every range back and compare its cksum (reading only)
#   sdcard-write.sh verify-sparse                  consistency check of a sparse plan (in the container, e2fsck -fn;
#                                                  needs 3.3 GiB of temporary space)
#
# Environment
#   BB2DROID_SD_PLAN     file name of the plan inside the work folder (default sd-plan.json)
#   BB2DROID_SD_WORK     work folder for the plan and the logs (default installer/sdcard/out/work)
#   BB2DROID_SSH      SSH command for target qnx. No default: the qnx target refuses to run without it
#   BB2DROID_SD_REMOTE   where sdcard-put.sh is placed on the phone (default /var/rootdata/bb2droid/sdcard-put.sh)
#   BB2DROID_SD_DEV      device on the phone (default /dev/emmc/sd0; sdcard-put.sh accepts no other)
#   BB2DROID_SD_YES=1    skip the typed confirmation
#   BB2DROID_SD_WIPE_DATA=1  `write` also writes the "p4 userdata" range, which zeroes the head of p4 = ERASES ALL
#                       OF /data (Android formats it on the next boot). Skipped by default. Needed once, for
#                       a card that is written for the first time
#   BB2DROID_SD_WIPE_FAT=1   `write` also writes the "p1 fat32" range, which empties the FAT partition that BB10
#                       uses. Skipped by default. Needed once, for a card that is written for the first time
#   BB2DROID_SD_IMAGES   image folder inside the container (default /out/target/product/classic)
# Log: <work folder>/sd-<command>-<time>.log
set -u
set -o pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${BB2DROID_SD_WORK:-$HERE/out/work}
PLAN=${BB2DROID_SD_PLAN:-sd-plan.json}
IMAGES=${BB2DROID_SD_IMAGES:-/out/target/product/classic}
SSH=${BB2DROID_SSH:-}
REMOTE=${BB2DROID_SD_REMOTE:-/var/rootdata/bb2droid/sdcard-put.sh}
RDEV=${BB2DROID_SD_DEV:-/dev/emmc/sd0}
HELPER=bb2droid-sd-helper
IMAGE=${BB2DROID_ANDROID_IMAGE:-bb2droid-android-build}
OUT_VOLUME=${BB2DROID_ANDROID_OUT_VOLUME:-bb2droid-android-out}
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"

die() { echo "sdcard-write: $*" >&2; exit 1; }
now() { date '+%Y-%m-%d %H:%M:%S %Z'; }

helper_start() {
	docker inspect "$HELPER" >/dev/null 2>&1 && return 0
	mkdir -p "$WORK"
	docker run -d --rm --name "$HELPER" --platform linux/amd64 \
		-v "$OUT_VOLUME":/out:ro -v "$HERE":/bb2droid/sd:ro -v "$WORK":/work \
		"$IMAGE" sleep 28800 >/dev/null || die "could not start the helper container"
	STARTED_HELPER=1
}
helper_stop() {
	[ "${STARTED_HELPER:-0}" = 1 ] && docker rm -f "$HELPER" >/dev/null 2>&1
	return 0
}
trap helper_stop EXIT
# Standard input is not passed on (no -i, </dev/null), so that this does not consume the
# input of the while loop that reads the list of runs.
sd() { docker exec "$HELPER" python3 -I /bb2droid/sd/sdcard.py "$@" </dev/null; }

# ---- per-target operations ---------------------------------------------------------------------
parse_target() {
	TARGET=$1
	case $TARGET in
	qnx) KIND=qnx ;;
	mac:disk[0-9]*) KIND=mac; DISK=${TARGET#mac:}; [[ $DISK =~ ^disk[0-9]+$ ]] || die "give the target as mac:diskN" ;;
	file:*) KIND=file; FILE=${TARGET#file:}; [ -n "$FILE" ] || die "file:<path>" ;;
	*) die "the target must be one of qnx, mac:diskN, file:<path>" ;;
	esac
}

rsh() { "$SSH" "$1"; }

qnx_upload() {
	[ -n "$SSH" ] || die "target qnx needs the SSH command for the phone in BB2DROID_SSH (there is no default)"
	[ -x "$SSH" ] || command -v "$SSH" >/dev/null || die "cannot run the SSH command $SSH (BB2DROID_SSH)"
	rsh "cat > $REMOTE" <"$HERE/sdcard-put.sh" || die "could not upload sdcard-put.sh to the phone"
	local a b
	a=$(cksum <"$HERE/sdcard-put.sh" | awk '{print $1 ":" $2}')
	# The QNX shell cannot open a script file that is not registered as trusted
	# (Operation not permitted). It is registered after every upload.
	rsh "chmod 755 $REMOTE; /proc/boot/pathtrust '!$REMOTE'" >/dev/null 2>&1
	b=$(rsh "cksum < $REMOTE" | awk '{print $1 ":" $2}')
	[ "$a" = "$b" ] || die "cksum of the uploaded sdcard-put.sh differs ($a != $b)"
	echo "on the phone: $REMOTE cksum $a"
}

# Safety checks for a Mac disk: it must be external, a whole disk, and at most 64 GiB.
mac_info() {
	MINFO=$(diskutil info "/dev/$DISK") || die "diskutil info /dev/$DISK failed"
	echo "$MINFO" | grep -Eq 'Device Location: +External' || die "/dev/$DISK is not an external disk"
	echo "$MINFO" | grep -Eq 'Whole: +Yes' || die "/dev/$DISK is not a whole disk"
	MBYTES=$(echo "$MINFO" | sed -n 's/.*Disk Size:.*(\([0-9]*\) Bytes).*/\1/p')
	[ -n "$MBYTES" ] && [ "$MBYTES" -le $((64 * 1024 * 1024 * 1024)) ] || die "could not read the size, or it exceeds 64 GiB (${MBYTES:-?})"
}

# Writes standard input at MiB `seek` of the target and prints "cksum length" as read back.
# Arguments: seek mib cksum bytes card_mib
be_put() {
	local seek=$1 mib=$2 crc=$3 bytes=$4 card=$5 out
	case $KIND in
	file)
		dd of="$FILE" ibs=65536 obs=1048576 seek="$seek" conv=notrunc 2>/dev/null || return 1
		dd if="$FILE" bs=1048576 skip="$seek" count="$mib" 2>/dev/null | cksum | awk '{print $1, $2}'
		;;
	mac)
		sudo dd of="/dev/r$DISK" ibs=65536 obs=1048576 seek="$seek" 2>/dev/null || return 1
		sudo dd if="/dev/r$DISK" bs=1048576 skip="$seek" count="$mib" 2>/dev/null | cksum | awk '{print $1, $2}'
		;;
	qnx)
		out=$(rsh "sh $REMOTE put $RDEV $seek $mib $crc $bytes $card") || { echo "$out" >&2; return 1; }
		echo "$out" | grep -q '^SDCARD OK put ' || { echo "$out" >&2; return 1; }
		echo "$crc $bytes"
		;;
	esac
}

be_read() {
	local seek=$1 mib=$2
	case $KIND in
	file) dd if="$FILE" bs=1048576 skip="$seek" count="$mib" 2>/dev/null | cksum | awk '{print $1, $2}' ;;
	mac) sudo dd if="/dev/r$DISK" bs=1048576 skip="$seek" count="$mib" 2>/dev/null | cksum | awk '{print $1, $2}' ;;
	qnx) rsh "sh $REMOTE read $RDEV $seek $mib" | awk '/^SDCARD READ/ {print $3, $4}' ;;
	esac
}

# Checks that the size of the target equals the plan and that it is in a state to be written
be_check() {
	local card_bytes=$1 card_mib=$2 out
	case $KIND in
	file)
		[ -f "$FILE" ] || { : >"$FILE" && echo "new file: $FILE"; }
		;;
	mac)
		mac_info
		[ "$MBYTES" = "$card_bytes" ] || die "the card ($MBYTES bytes) and the plan ($card_bytes bytes) differ in size. Make the plan again with plan --card-bytes $MBYTES"
		echo "$MINFO" | grep -E 'Device / Media Name|Disk Size|Protocol|Removable Media'
		;;
	qnx)
		qnx_upload
		out=$(rsh "sh $REMOTE check $RDEV $card_mib")
		echo "$out"
		echo "$out" | grep -q '^SDCARD OK check ' || die "the check on the phone failed"
		;;
	esac
}

confirm() {
	[ "${BB2DROID_SD_YES:-0}" = 1 ] && return 0
	local word=$1 answer
	echo "EVERYTHING on target $TARGET will be overwritten. To continue, type '$word' exactly:"
	read -r answer
	[ "$answer" = "$word" ] || die "cancelled"
}

need_plan() {
	[ -f "$WORK/$PLAN" ] || die "no plan $WORK/$PLAN. Run plan first"
	set -- $(sd info "/work/$PLAN") || die "could not read the plan"
	CARD_BYTES=$1 CARD_MIB=$2 NRUNS=$3 TOTAL_MIB=$4 MODE=$5
}

# ---- commands ----------------------------------------------------------------------------------
cmd=${1:-}
[ $# -ge 1 ] && shift
case $cmd in
size)
	[ $# -eq 1 ] || die "usage: size <target>"
	parse_target "$1"
	case $KIND in
	qnx) qnx_upload; rsh "sh $REMOTE size $RDEV" ;;
	mac) mac_info; echo "card_bytes=$MBYTES card_mib=$((MBYTES / 1048576))" ;;
	file) s=$(stat -f %z "$FILE"); echo "card_bytes=$s card_mib=$((s / 1048576))" ;;
	esac
	;;
plan)
	helper_start
	sd plan "$@" --system "$IMAGES/system.img" --vendor "$IMAGES/vendor.img" -o "/work/$PLAN" || die "plan failed"
	echo "plan: $WORK/$PLAN"
	;;
show)
	helper_start
	sd show "/work/$PLAN"
	;;
verify-sparse)
	helper_start
	sd verify-sparse "/work/$PLAN" --workdir /tmp
	;;
write | verify)
	[ $# -ge 1 ] || die "usage: $cmd <target> [--from ID]"
	parse_target "$1"
	shift
	FROM=0
	ONLY=
	while [ $# -gt 0 ]; do
		case $1 in
		--from) FROM=${2:?--from ID}; shift 2 ;;
		--only) ONLY=,${2:?--only ID[,ID...]},; shift 2 ;;
		*) die "unknown argument $1" ;;
		esac
	done
	helper_start
	need_plan
	LOG=$WORK/sd-$cmd-$(date +%Y%m%d-%H%M%S).log
	echo "### $(now) sdcard-write $cmd target=$TARGET plan=$PLAN mode=$MODE card_mib=$CARD_MIB runs=$NRUNS total_mib=$TOTAL_MIB from=$FROM only=${ONLY:-all}" | tee "$LOG"
	be_check "$CARD_BYTES" "$CARD_MIB" 2>&1 | tee -a "$LOG"
	[ "${PIPESTATUS[0]}" = 0 ] || exit 1
	if [ "$cmd" = write ]; then
		case $KIND in
		qnx) confirm sd0 ;;
		mac) confirm "$DISK"; diskutil unmountDisk "/dev/$DISK" || die "unmountDisk failed" ;;
		file) : ;;
		esac
	fi
	T0=$(date +%s)
	done_mib=0
	fail=0
	RUNS=$(sd runs "/work/$PLAN") || die "runs failed"
	while read -r id seek mib crc bytes sha what; do
		[ "$id" -ge "$FROM" ] || continue
		if [ -n "$ONLY" ]; then case $ONLY in *,"$id",*) : ;; *) continue ;; esac; fi
		# /data lives on p4 of the card and holds the user's accounts and apps. The run that
		# zeroes the head of p4 erases all of it (it is formatted again on the next boot), and
		# the run with the FAT metadata of p1 empties BB10's partition. Both are written only
		# when asked for explicitly. (`sdcard.py runs` prints the run names with '_' in place
		# of spaces.)
		if [ "$cmd" = write ]; then
			case $what in
			*p4_userdata*)
				[ "${BB2DROID_SD_WIPE_DATA:-0}" = 1 ] || { echo "skip id=$id ($what): this erases /data. If that is intended, set BB2DROID_SD_WIPE_DATA=1" | tee -a "$LOG"; continue; } ;;
			*fat32*)
				[ "${BB2DROID_SD_WIPE_FAT:-0}" = 1 ] || { echo "skip id=$id ($what): this empties the FAT partition p1. If that is intended, set BB2DROID_SD_WIPE_FAT=1" | tee -a "$LOG"; continue; } ;;
			esac
		fi
		t1=$(date +%s)
		if [ "$cmd" = write ]; then
			# pipefail: the status is non-zero if either emit (exit code 3 when the image
			# differs from the plan) or the write fails.
			got=$(sd emit "/work/$PLAN" "$id" | be_put "$seek" "$mib" "$crc" "$bytes" "$CARD_MIB")
			rc=$?
			[ "$rc" = 0 ] || { echo "FAIL id=$id seek=$seek mib=$mib: emit or write failed (exit code $rc)" | tee -a "$LOG"; fail=1; break; }
		else
			got=$(be_read "$seek" "$mib" </dev/null)
		fi
		if [ "$got" != "$crc $bytes" ]; then
			echo "FAIL id=$id seek=$seek mib=$mib: read back '$got' != plan '$crc $bytes'" | tee -a "$LOG"
			fail=1
			[ "$cmd" = write ] && break
			continue
		fi
		done_mib=$((done_mib + mib))
		t2=$(date +%s)
		echo "ok id=$id seek=$seek mib=$mib cksum=$crc ${what} $((t2 - t1))s  [$done_mib MiB, $((t2 - T0))s]" | tee -a "$LOG"
	done <<EOF
$RUNS
EOF
	T1=$(date +%s)
	el=$((T1 - T0))
	[ "$el" -gt 0 ] || el=1
	if [ "$fail" = 0 ]; then
		echo "### $(now) $cmd finished: $done_mib MiB, ${el}s, average $((done_mib * 10 / el / 10)).$((done_mib * 10 / el % 10)) MiB/s (including read-back)" | tee -a "$LOG"
		[ "$cmd" = write ] && [ "$KIND" = mac ] && { sync; diskutil eject "/dev/$DISK" || true; }
		[ "$cmd" = write ] && [ "$KIND" = qnx ] && echo "next: restart BB10 so that it reads the new partition table. If BB10 offers to format the card, decline."
	else
		echo "### $(now) $cmd FAILED. To continue: $0 write $TARGET --from <id that failed>" | tee -a "$LOG"
		exit 1
	fi
	echo "log: $LOG"
	;;
*)
	# Usage: the comment block at the top of this file, without the licence lines.
	awk 'NR > 3 && /^#/ { sub(/^# ?/, ""); print; next } NR > 3 { exit }' "$0"
	exit 2
	;;
esac
