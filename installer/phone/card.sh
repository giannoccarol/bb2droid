# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# The card writer: the only script of the installer that writes to the microSD card. It runs on the phone, under BB10.
# The installer uploads common.sh followed by this file as /var/addons/bb2droid/stage/card.sh (a 0700 root folder, so
# nobody else can replace the script between the comparison of its cksum and its use), registers it as trusted and
# calls it once per operation:
#	sh /var/addons/bb2droid/stage/card.sh <operation> ...
#
# WARNING: `put` overwrites the microSD card in the phone.
#
#	info                      card result=ok bytes=<size> mounted=0|1
#	mbr                       the first 512 bytes of the card, raw, between the lines B2D-SECTOR and B2D-SECTOR-END
#	unmount                   unmount the card's BB10 partition; fails when it stays mounted
#	hash <id> <mib> <count> [<id> <mib> <count> ...]
#	                          card-range id=<id> sha256=<hash> for <count> MiB starting at MiB <mib>. Reading only
#	put <mib> <count> <sha256>
#	                          standard input -> the card at MiB <mib>, as one sequential stream; then the range is read
#	                          back and its SHA-256 compared: card-put result=ok ... only when it equals <sha256>
#	area <sha256>             stage/firmware.area (made on the phone by firmware.sh compose, never sent from the
#	                          computer) -> the card's firmware area (MiB 1 to 3, outside every partition), then read
#	                          back: card-area result=ok only when the image and the card both have <sha256>
#
# What it is built around
#   - The only device is /dev/emmc/sd0, the whole card. The name is a constant; no argument can point the script at
#     the internal storage.
#   - Reading never uses `dd skip=`: on BB10 that reads from the start of the card up to the position, so reading
#     back a range near the end of the card took minutes. sha256-file -m seeks to the range and reads only it, and
#     sha256-file -z gives the size of the card with one seek.
#   - Writing uses `dd seek=` with a 1 MiB output block, which goes straight to the position.
#   - Before every write the BB10 partition of the card is unmounted and checked again, because BB10 could flush
#     what it holds of the old file system over the new contents.
#   - The order of the writes is the installer's (installer/lib/card.py): the first MiB, which holds the partition
#     table, is zeroed first and written last, so a card whose writing was interrupted has no valid table and the
#     boot chooser does not take it for an Android card.

MIB=1048576
MNT=/accounts/1000/removable/sdcard

cd_node() { case $(ls -ln "$CARD" 2> /dev/null | awk 'NR == 1 { print substr($1, 1, 1) }') in b | c) return 0 ;; esac; return 1; }
# size of the card: "bytes mib"
cd_size() { "$SUMT" -z "$CARD" 2> /dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "size=") == 1 && index($3, "mib=") == 1 { print substr($2, 6) " " substr($3, 5) }'; }
cd_mounted() { mount 2> /dev/null < /dev/null | awk -v d="$CARD" 'index($1, d) == 1 { n++ } END { exit n ? 0 : 1 }'; }
cd_unmount() {
	cd_mounted || return 0
	umount "$MNT" > /dev/null 2>&1 < /dev/null
	cd_mounted && return 1
	return 0
}
cd_range() { "$SUMT" -m "$1" "$2" "$CARD" 2> /dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }'; }

main() {
STEP=card
cd_op=${1:-}
[ $# -gt 0 ] && shift
need_root
case $cd_op in
info)
	cd_node || fail no-card
	tool_ok || fail no-tool
	set -- $(cd_size)
	is_uint "${1:-}" && is_uint "${2:-}" || fail size
	if cd_mounted; then cd_m=1; else cd_m=0; fi
	rec "card result=ok bytes=$1 mounted=$cd_m"
	;;
mbr)
	cd_node || fail no-card
	print -r - "B2D-SECTOR"
	dd if="$CARD" bs=512 count=1 2> /dev/null < /dev/null
	print
	print -r - "B2D-SECTOR-END"
	;;
unmount)
	cd_node || fail no-card
	cd_unmount || fail mounted
	rec "card result=ok mounted=0"
	;;
hash)
	cd_node || fail no-card
	tool_ok || fail no-tool
	while [ $# -ge 3 ]; do
		is_uint "$1" && is_uint "$2" && is_uint "$3" || fail usage
		cd_h=$(cd_range "$2" "$3")
		is_hex64 "$cd_h" || fail read
		rec "card-range id=$1 sha256=$cd_h"
		shift 3
	done
	rec "card result=ok"
	;;
put)
	[ $# = 3 ] && is_uint "$1" && is_uint "$2" && is_hex64 "$3" || fail usage
	[ ${#1} -le 7 ] && [ "$2" -ge 1 ] && [ "$2" -le 1024 ] || fail usage
	cd_node || fail no-card
	tool_ok || fail no-tool
	set -- "$1" "$2" "$3" $(cd_size)
	is_uint "${5:-}" || fail size
	[ $(($1 + $2)) -le "$5" ] || fail beyond-card
	cd_unmount || fail mounted
	# Different input and output block sizes make dd collect the short reads of the pipe into whole 1 MiB blocks;
	# seek counts in output blocks.
	dd of="$CARD" ibs=65536 obs=$MIB seek="$1" > /dev/null 2>&1 || fail write
	cd_h=$(cd_range "$1" "$2")
	[ "$cd_h" = "$3" ] || fail readback
	rec "card-put result=ok seek=$1 mib=$2"
	;;
area)
	[ $# = 1 ] && is_hex64 "$1" || fail usage
	cd_node || fail no-card
	tool_ok || fail no-tool
	[ "$(size_of "$FA_IMG")" = $((FA_MIB * MIB)) ] || fail missing
	[ "$(sha_of "$FA_IMG")" = "$1" ] || fail staged-differs
	set -- "$1" $(cd_size)
	is_uint "${3:-}" || fail size
	[ $((FA_AT + FA_MIB)) -le "$3" ] || fail beyond-card
	# The area lies outside the BB10 partition, but it is written as everything else is: with that partition unmounted
	# (the way writes to the card have been seen to work on a phone).
	cd_unmount || fail mounted
	dd if="$FA_IMG" of="$CARD" bs=$MIB seek=$FA_AT count=$FA_MIB > /dev/null 2>&1 || fail write
	[ "$(cd_range $FA_AT $FA_MIB)" = "$1" ] || fail readback
	rec "card-area result=ok"
	;;
*)
	fail usage
	;;
esac
exit 0
}

# `put` reads the data from standard input; everything else must not touch it (the script itself may arrive there)
if [ "${1:-}" = put ]; then main "$@"; else main "$@" < /dev/null; fi
