# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# BB10's own Wi-Fi, Bluetooth and GPU files, and the boot chooser's marker key, for Android. Sent after common.sh to
# a BB10 root shell:
#	sh -s <operation> <slot>=<sha256>:<size> ...
# The files may not be passed on (the Wi-Fi and Bluetooth files are BlackBerry's and Broadcom's; the GPU microcode has
# no licence that allows it), so they never leave the phone: this script reads
# them where BB10 keeps them, checks each against the SHA-256 and size the installer gives (installer/lib/profile.py;
# a slot may be given more than once, one per known variant) and makes the image of the card's firmware area from
# those that match, in the stage folder. The last slot is the marker key, which is not a BB10 file and has no pin.
# The card writer (card.sh area) puts that image on the card. What comes back is record lines with states and
# hashes, never a byte of the files or of the key.
#
# Slots, and where BB10 keeps the file
#	wifi-fw    /lib/firmware/bcm/firmware_bcm4334.bin                 Wi-Fi firmware of the BCM4334
#	wifi-cal   /lib/firmware/bcm/bcm_cfg_bcm4334_<variant>.ini         Wi-Fi calibration (NVRAM) text. The stock image
#	           carries one per hardware variant; the one this phone needs is the one BB10 itself links to from
#	           /var/wlan/ (seen on a phone: BB10 keeps links there to the files its Wi-Fi driver loads). Nothing that
#	           identifies the phone is read to choose it
#	bt-patch   /lib/firmware/bluetooth/BCM_BCM4334_R044_Nevada.hcd    Bluetooth patch file of the same chip
#	gpu-pm4p5  /usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw     Adreno 225 PM4 microcode for MSM8960 chips of
#	           patch level 5; Android's kernel asks for it as a225p5_pm4.fw, and only when the GPU chip id it is given
#	           says patch level 5 (the switch board_q20_gpu.chipid; its default, 2.2.0.6, takes the microcode built
#	           into the kernel). BB10's other microcode files in that folder are not taken
#	marker-key $S/marker.key (common.sh)                               the boot chooser's marker key, which Android needs
#	           to answer the chooser's attempt marker (bb10/boot-chooser/README.md, "Card markers"). Not a BB10
#	           file and not pinned: the key is made on this phone (step.sh marker-key) and is a secret of it, so the
#	           installer has no value to compare it with and takes no pin for this slot. What goes into the area is
#	           the key's 64 hex digits and a line end, 65 bytes; the slot is ok when the key file's first line is 64
#	           lowercase hex digits, differs when it is anything else, missing without the file. The key goes from
#	           the file through awk into the stage copy or the hash: it is never in a variable of this shell, an
#	           argument or a record line. The header's SHA-256 of the slot (of the 65 bytes) does leave the phone,
#	           inside the hash of the header
# The slots are in the order of the area; a new slot goes at the end, so that the files before it keep their offsets
# for as long as the same files are there.
#
# Fork, the Adreno user-space driver: ten more slots after those four (GPU_SLOTS below). These files are not
# BB10's: no release image carries them, the installer fetches them on the computer, checks them against its
# profile, compresses each with gzip and uploads it into the stage folder as gpu.<slot> before "compose". The values
# given for such a slot are those of the compressed file, and only one may be given. A slot without a value is left
# out of the area (a run without the driver); Android then renders in software. Android unpacks each file and
# checks it against its own list (q20-boot.sh firmware-import), as it does with the others.
#	check      fw-file name=<slot> state=offered for a slot with a value: nothing is looked at (the file is
#	           uploaded only for compose); the header counts it, so that it is the header compose will write
#	compose    the uploaded file must be there and match (state=ok); otherwise the step fails with staged-differs
#	           and writes no image
#
# Operations
#	check      read-only. For each slot: fw-file name=<slot> state=ok|missing|differs|unknown
#	           then: fw-check result=ok header=<sha256> area=<sha256>|unknown
#	           header = SHA-256 of the header the area gets for the files that are ok; area = SHA-256 of what the
#	           card's firmware area holds now (unknown without a card)
#	compose    writes only in the stage folder: copies each file there, checks the copy (so what was checked is what
#	           is written), and makes stage/firmware.area. The same fw-file lines, then
#	           fw-compose result=ok header=<sha256> area=<sha256 of the image>
#	ok = the file is there and matches one of the slot's values; missing = no such file; differs = a file that matches
#	none (another BB10 build, or a changed file); unknown = BB10's choice of calibration file could not be read (no
#	link, or links to more than one).
#
# The firmware area: FA_MIB MiB from MiB FA_AT of the card (common.sh), between the partition table and the BB10
# partition, outside every partition. Android's reader (q20-boot.sh firmware-import in the device tree) relies on
# this format:
#	bytes 0 to 4095  text lines: "bb2droid-firmware-area 1", then "<slot> <offset> <size> <sha256>" per file, then
#	                 "end"; zero bytes after them
#	each file at its offset: a multiple of 4096, in the order of the lines, the first at 4096
#	zero bytes everywhere else, to the end of the area
# Android trusts none of it: it checks every file it takes against its own list of values. The marker key has no
# such value; Android takes it (q20-boot.sh marker-key-import) only as 65 bytes that have the header's SHA-256 and
# are 64 lowercase hex digits and a line end.

FWD=/lib/firmware
GFX=/usr/lib/graphics/msm8960
SLOTS="wifi-fw wifi-cal bt-patch gpu-pm4p5"
GPU_SLOTS="adreno-egl adreno-gles2 adreno-gles1 adreno-eglsub adreno-q3d adreno-s3d adreno-gsl adreno-utils adreno-sc adreno-stl"
KEY_SLOT=marker-key
MKEY=$S/marker.key
HEAD_BYTES=4096
FW_PINS=

# the arguments: <slot>=<sha256>:<size> ...
fw_pins() {
	for fp_a in "$@"; do
		case ${fp_a%%=*} in
		wifi-fw | wifi-cal | bt-patch | gpu-pm4p5) ;;
		*)	is_gpu_slot "${fp_a%%=*}" || fail usage
			# one value per driver slot: its uploaded file
			case $FW_PINS in *" ${fp_a%%=*}="*) fail usage ;; esac ;;
		esac
		fp_v=${fp_a#*=}
		is_hex64 "${fp_v%%:*}" && is_uint "${fp_v#*:}" || fail usage
		FW_PINS="$FW_PINS $fp_a "
	done
	[ -n "$FW_PINS" ] || fail usage
}
# fw_pinned <slot> <sha256>:<size>: does it match one of the slot's values
fw_pinned() { case $FW_PINS in *" $1=$2 "*) return 0 ;; esac; return 1; }
# is it a slot of the GPU driver
is_gpu_slot() { case " $GPU_SLOTS " in *" $1 "*) return 0 ;; esac; return 1; }
# fw_given <slot>: the <sha256>:<size> given for a driver slot, in FS_KEY; fails when none was given
fw_given() {
	FS_KEY=
	case $FW_PINS in *" $1="*) ;; *) return 1 ;; esac
	fg_r=${FW_PINS#*" $1="}
	FS_KEY=${fg_r%% *}
}

# The name of the calibration file BB10 uses: the one file in /lib/firmware/bcm/ named bcm_cfg_bcm4334_<variant>.ini
# that BB10's links in /var/wlan/ point to. Nothing when there is no such link, or links to two different files.
fw_cal_name() {
	ls -ln /var/wlan 2> /dev/null | awk -v p="$FWD/bcm/bcm_cfg_bcm4334_" -v d="$FWD/bcm/" '
		substr($0, 1, 1) == "l" && $(NF - 1) == "->" {
			t = $NF
			if (index(t, p) != 1 || substr(t, length(t) - 3) != ".ini") next
			n = substr(t, length(d) + 1)
			if (n ~ /[^A-Za-z0-9_.-]/ || index(n, "..")) next
			if (!(n in seen)) { seen[n] = 1; c++; name = n }
		}
		END { if (c == 1) print name }'
}
# where BB10 keeps the file of a slot (nothing for wifi-cal when BB10's choice is not known)
fw_source() {
	case $1 in
	wifi-fw) print -r - "$FWD/bcm/firmware_bcm4334.bin" ;;
	bt-patch) print -r - "$FWD/bluetooth/BCM_BCM4334_R044_Nevada.hcd" ;;
	gpu-pm4p5) print -r - "$GFX/pm4_microcode_a225_v2.fw" ;;
	wifi-cal) fs_n=$(fw_cal_name); [ -n "$fs_n" ] && print -r - "$FWD/bcm/$fs_n" ;;
	esac
}
# fw_check <slot> <source> <file to hash>: FS_STATE, and FS_KEY=<sha256>:<size> when it is ok
fw_check() {
	FS_KEY=
	if [ -z "$2" ]; then FS_STATE=unknown; return 0; fi
	if [ ! -f "$2" ] || [ ! -f "$3" ]; then FS_STATE=missing; return 0; fi
	fc_h=$(sha_of "$3"); fc_z=$(size_of "$3")
	if ! is_hex64 "$fc_h" || ! is_uint "$fc_z"; then FS_STATE=missing; return 0; fi
	if fw_pinned "$1" "$fc_h:$fc_z"; then FS_STATE=ok; FS_KEY=$fc_h:$fc_z; else FS_STATE=differs; fi
}
# The marker key as it goes into the area: the first word of the key file's first line when that is 64 lowercase
# hex digits (what the boot chooser takes as the key), and a line end. Nothing otherwise. On standard output only.
fw_key_line() { awk 'NR == 1 && length($1) == 64 && $1 !~ /[^0-9a-f]/ { print $1 } { exit }' "$MKEY" 2> /dev/null; }
# fw_key <file to hash, or nothing>: the same answers as fw_check, for the marker key. With a file name the 65
# bytes are written there (compose: the copy is what is hashed and what goes on the card).
fw_key() {
	FS_KEY=
	if [ ! -f "$MKEY" ]; then FS_STATE=missing; return 0; fi
	FS_STATE=differs
	if [ -n "$1" ]; then
		fw_key_line > "$1" || return 0
		fk_h=$(sha_of "$1"); fk_z=$(size_of "$1")
	else
		fk_h=$(fw_key_line | sha_in)
		fk_z=$(fw_key_line | awk '{ n += length($0) + 1 } END { print n + 0 }')
	fi
	is_hex64 "$fk_h" && [ "$fk_z" = 65 ] || return 0
	FS_STATE=ok; FS_KEY=$fk_h:$fk_z
}
# The header for the files <slot>=<sha256>:<size> ... (in slot order). Fails when they do not fit into the area.
fw_head() {
	print -r - "bb2droid-firmware-area 1"
	fh_o=$HEAD_BYTES
	for fh_a in "$@"; do
		fh_v=${fh_a#*=}; fh_z=${fh_v#*:}
		print -r - "${fh_a%%=*} $fh_o $fh_z ${fh_v%%:*}"
		fh_o=$((fh_o + (fh_z + 4095) / 4096 * 4096))
	done
	print -r - "end"
	[ $fh_o -le $((FA_MIB * 1048576)) ]
}
# SHA-256 of standard input
sha_in() { "$SUMT" - 2> /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }'; }
# <n> zero bytes on standard output (n under 4096, or a multiple of it)
fw_zeros() {
	[ "$1" -gt 0 ] || return 0
	if [ $(($1 % 4096)) = 0 ]; then dd if=/dev/zero bs=4096 count=$(($1 / 4096)) 2> /dev/null
	else dd if=/dev/zero bs="$1" count=1 2> /dev/null; fi
}

main() {
fw_op=${1:-}
[ $# -gt 0 ] && shift
STEP=fw-$fw_op
case $fw_op in check | compose) ;; *) STEP=fw-check; fail usage ;; esac
need_root
tool_ok || fail no-tool
fw_pins "$@"
if [ "$fw_op" = compose ]; then
	root_dir_ok "$STG" || fail perms
	rm -f "$FA_IMG" "$STG/fw.head"
fi
fw_in=
fw_gpu=
for fw_s in $GPU_SLOTS; do
	# the driver's files come from the installer, not from BB10: only the slots it gave values for
	fw_given "$fw_s" || continue
	if [ "$fw_op" = check ]; then
		rec "fw-file name=$fw_s state=offered"
		fw_gpu="$fw_gpu $fw_s=$FS_KEY"
		continue
	fi
	fw_c=$STG/fw.$fw_s
	rm -f "$fw_c"
	[ -f "$STG/gpu.$fw_s" ] && [ ! -h "$STG/gpu.$fw_s" ] && cp "$STG/gpu.$fw_s" "$fw_c" 2> /dev/null
	fw_check "$fw_s" "$STG/gpu.$fw_s" "$fw_c"
	rec "fw-file name=$fw_s state=$FS_STATE"
	[ "$FS_STATE" = ok ] || fail staged-differs
	fw_gpu="$fw_gpu $fw_s=$FS_KEY"
done
fw_k=
for fw_s in $SLOTS $KEY_SLOT; do
	fw_f=$(fw_source "$fw_s")
	fw_c=$fw_f
	if [ "$fw_op" = compose ]; then
		# the copy is what is checked and what goes on the card
		fw_c=$STG/fw.$fw_s
		rm -f "$fw_c"
		[ -n "$fw_f" ] && [ -f "$fw_f" ] && cp "$fw_f" "$fw_c" 2> /dev/null
	fi
	if [ "$fw_s" = $KEY_SLOT ]; then fw_key "$fw_c"; else fw_check "$fw_s" "$fw_f" "$fw_c"; fi
	rec "fw-file name=$fw_s state=$FS_STATE"
	if [ "$FS_STATE" != ok ]; then
		[ "$fw_op" = compose ] && rm -f "$fw_c"
	elif [ "$fw_s" = $KEY_SLOT ]; then
		fw_k=" $fw_s=$FS_KEY"
	else
		fw_in="$fw_in $fw_s=$FS_KEY"
	fi
done
# the driver's slots come after BB10's, and the marker key, the newest slot, after them (fork: a new slot goes at
# the end, so that the files before it keep their offsets)
fw_in="$fw_in$fw_gpu$fw_k"
# shellcheck disable=SC2086
fw_h=$(fw_head $fw_in | sha_in)
is_hex64 "$fw_h" || fail unreadable
if [ "$fw_op" = check ]; then
	fw_a=
	[ -e "$CARD" ] && fw_a=$("$SUMT" -m "$FA_AT" "$FA_MIB" "$CARD" 2> /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }')
	is_hex64 "$fw_a" || fw_a=unknown
	rec "fw-check result=ok header=$fw_h area=$fw_a"
	exit 0
fi
# shellcheck disable=SC2086
fw_head $fw_in > "$STG/fw.head" || fail usage
fw_z=$(size_of "$STG/fw.head")
is_uint "$fw_z" && [ "$fw_z" -lt $HEAD_BYTES ] || fail usage
{
	cat "$STG/fw.head"
	fw_zeros $((HEAD_BYTES - fw_z))
	for fw_a in $fw_in; do
		fw_v=${fw_a#*=}; fw_z=${fw_v#*:}
		cat "$STG/fw.${fw_a%%=*}"
		fw_zeros $(((fw_z + 4095) / 4096 * 4096 - fw_z))
	done
} > "$FA_IMG" || fail write
fw_z=$(size_of "$FA_IMG")
is_uint "$fw_z" && [ "$fw_z" -le $((FA_MIB * 1048576)) ] || fail write
fw_zeros $((FA_MIB * 1048576 - fw_z)) >> "$FA_IMG" || fail write
[ "$(size_of "$FA_IMG")" = $((FA_MIB * 1048576)) ] || fail write
chmod 600 "$FA_IMG"
fw_a=$(sha_of "$FA_IMG")
is_hex64 "$fw_a" || fail unreadable
rm -f "$STG"/fw.* "$STG"/gpu.*
rec "fw-compose result=ok header=$fw_h area=$fw_a"
exit 0
}

main "$@" < /dev/null
