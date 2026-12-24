# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# The update worker (fork; docs/update-from-android.md): an update that Android has prepared, put in place under BB10
# without a computer. The boot chooser runs it at the start of BB10 that follows, on the phone, after common.sh:
#	cat common.sh update.sh | sh -s <operation> <pid of the chooser's flow>
# It is the one that comes with the new release, so that what an older release did wrong here can be put right.
#
# What is where
#	/var/addons/bb2droid/update/   0700 root, made by the chooser: state (key=value), plan, common.sh, update.sh, and
#	                          copies of the installed emmc-update, sha256-file, emmc-map and emmc.map. The copies are
#	                          there because an update can be cut short while the installed ones are being replaced
#	the plan                  what the update consists of, and where Android put it (bb10/emmc-update). emmc-update
#	                          reads the pieces from Android's user data and compares each with its SHA-256
#	update/old/               made here: the files of the installed release, for the way back
#
# It does the installer's work with the installer's own phone-side scripts, taken from the new release: step.sh,
# device-install.sh, firmware.sh and emmc.sh, in the order of installer/lib/install.py. What is not done here: the Boot
# Chooser app (BB10's app installer gives no answer while the phone is locked) and the autostart hook.
#
#	run        put the update in place
#	undo       put the release that was there before back: its parts of the images are in the same stage (the plan's file
#	           undo.plan), its small files in update/old. Only while Android's stage is still there
#
# The state in update/state, and what may happen in it
#	ready      nothing is changed yet. A failure leaves it: the chooser drops the update, Android is as it was
#	write      system.img and vendor.img are being written: neither release until that is done. Android must not start
#	place      the images are done, the small files and the records are being replaced. Android must not start
#	trial      done. The chooser deletes the folder when the new release has started fine
#	undo-write, undo-place   the same on the way back; at its end the chooser finds state=undone
# Every step can be repeated: an update that was cut short (the battery) goes on at the next start of BB10.
#
# Answers, for the chooser's dialog and its log (emmc-update's own progress lines come in between)
#	UPDATE phase <n> <of> <text>
#	UPDATE result=ok | UPDATE result=fail why=<word>       the last line
# why: check (the stage or the plan is not what it was), space, old (no copy of the installed files), write, map (the image
#	files moved), tools, firmware, bundle, records, lock

UP=$A/update
OLD=$UP/old
UST=$UP/state
ED=/var/bb2droid/emmc
# the installer's phone-side scripts of the new release, and the list of BB10's files for the firmware area
PARTS="step.sh device-install.sh firmware.sh emmc.sh radio-pins"
# what device-install.sh places, by its names (installer/lib/install.py, placed())
TOOLS="sha256-file boot-chooser.sh start.sh handoff-loader pmem-object tzwdt-state physmem-read emmc-map emmc-update"
GPU_SLOTS="adreno-egl adreno-gles2 adreno-gles1 adreno-eglsub adreno-q3d adreno-s3d adreno-gsl adreno-utils adreno-sc adreno-stl"
LOCKED=0
STAGED=0

up_say() { print -r - "UPDATE $*"; }
up_phase() { up_n=$((up_n + 1)); up_say "phase $up_n 5 $*"; }
up_fail() {
	[ $LOCKED = 1 ] && up_step step.sh unlock
	[ $STAGED = 1 ] && rm -rf "$STG"
	up_say "result=fail why=$1"
	exit 1
}
up_state() {
	{ awk 'index($0, "state=") != 1' "$UST"; print -r - "state=$1"; } > "$UST.new" && chmod 600 "$UST.new" && mv -f "$UST.new" "$UST" || up_fail records
	sync
}
# the first line of the plan with these words -> its words from the third on, or from the second when $3 is empty
plan_words() { awk -v a="$2" -v b="${3:-}" '$1 == a && (b == "" || $2 == b) { $1 = ""; if (b != "") $2 = ""; sub(/^ +/, ""); print; exit }' "$1"; }
# one of the installer's phone-side scripts: <script> <arguments>. Its answer is in $UP/out and in the log
up_step() {
	us_f=$1; shift
	cat "$UP/common.sh" "$UP/$us_f" | sh -s "$@" > "$UP/out" 2>&1
	us_rc=$?
	awk '{ print "  " $0 }' "$UP/out"
	[ $us_rc = 0 ] && ! awk '$1 == "B2D" && index($0, " result=fail ") { f = 1 } END { exit f ? 0 : 1 }' "$UP/out"
}
# a field of the answer's line with this second word
up_field() { awk -v w="$1" -v k="$2=" '$1 == "B2D" && $2 == w { for (i = 3; i <= NF; i++) if (index($i, k) == 1) { print substr($i, length(k) + 1); exit } }' "$UP/out"; }
# device-install.sh: <mode>. The flow that runs this script is the one it may ignore
up_place() {
	BB2DROID_UPDATE_FLOW=$FLOW sh -s "$1" < "$UP/device-install.sh" > "$UP/out" 2>&1
	awk '{ print "  " $0 }' "$UP/out"
	awk -v w="CHOOSER $1 OK" '{ l = $0 } END { exit (index(l, w) == 1) ? 0 : 1 }' "$UP/out"
}
# the copy of emmc-update in $UP
up_tool() { "$UP/emmc-update" "$@" < /dev/null; }
# a file whose execution was tried while it was not registered stays refused for that start of BB10: register first
up_trust() {
	[ -f "$1" ] || return 1
	$PT "!$1" > /dev/null 2>&1
	$PT -t "$1" > /dev/null 2>&1
}
up_sha() { "$UP/sha256-file" "$1" 2> /dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }'; }
# where an installed file is
installed() {
	case $1 in
	start.sh) print -r - "$A/init/start.sh" ;;
	boot.bundle) print -r - "$S/boot.bundle" ;;
	settings.example) print -r - "$S/settings" ;;		# device-install.sh wants the file; the settings stay as they are
	*) print -r - "$DATA/$1" ;;
	esac
}

# ---- the files of the release that is put in place: the plan's (run), or the ones kept in update/old (undo) ----
# their sums
want() {
	if [ $UNDO = 1 ]; then kv "$OLD/sums" "$1"; else set -- $(plan_words "$UP/plan" file "$1"); print -r - "${3:-}"; fi
}
# get <name> <file in the stage folder>
get() {
	rm -f "$2"
	if [ $UNDO = 1 ] && [ -f "$OLD/$1" ]; then cp "$OLD/$1" "$2"; else up_tool extract "$UP/plan" "$1" "$2"; fi
}
keep_old() {
	[ -f "$OLD/sums" ] && return 0
	rm -rf "$OLD"
	mkdir "$OLD" && chmod 700 "$OLD" || return 1
	for ko_n in $TOOLS settings.example boot.bundle; do
		ko_f=$(installed "$ko_n")
		cp "$ko_f" "$OLD/$ko_n" || return 1
		ko_h=$(up_sha "$OLD/$ko_n")
		is_hex64 "$ko_h" && [ "$ko_h" = "$(up_sha "$ko_f")" ] || return 1
		print -r - "$ko_n=$ko_h" >> "$OLD/sums.new" || return 1
	done
	mv -f "$OLD/sums.new" "$OLD/sums" || return 1
	sync
}

# ---- the installer's steps ----
# the image files are where they were: the map made now is the installed one
same_map() {
	up_step emmc.sh quickmap && [ "$(up_field emmc-map sha256)" = "$MAP" ]
}
place_tools() {
	set --
	for pt_n in $TOOLS; do
		pt_h=$(want "$pt_n"); is_hex64 "$pt_h" || return 1
		set -- "$@" "$pt_n=$pt_h"
	done
	up_step step.sh check-files "$@" && [ "$(up_field check-files state)" = ok ] && return 0
	up_step step.sh stage || return 1
	for pt_n in $TOOLS settings.example; do
		get "$pt_n" "$STG/$pt_n" || return 1
		pt_h=$(up_sha "$STG/$pt_n")
		is_hex64 "$pt_h" || return 1
		print -r - "$pt_n=$pt_h:$(size_of "$STG/$pt_n")" >> "$STG/manifest" || return 1
		[ "$pt_n" = sha256-file ] && print -r - "sha256-file.cksum=$(cksum < "$STG/sha256-file" | awk '{ print $1 ":" $2 }')" >> "$STG/manifest"
	done
	up_step step.sh pre-files "$@" && up_place install && up_step step.sh done-files "$@"
}
# <bytes> of a file from <offset>, a multiple of 4096. One dd after the other reads on from the same open file: no skip=,
# as in the installer's other scripts (card.sh). count=0 is never given to dd: what it means there is not known
cut_out() {
	{
		[ $(($2 / 4096)) = 0 ] || dd bs=4096 count=$(($2 / 4096)) > /dev/null 2>&1
		[ $(($3 / 4096)) = 0 ] || dd bs=4096 count=$(($3 / 4096)) 2> /dev/null
		[ $(($3 % 4096)) = 0 ] || dd bs=1 count=$(($3 % 4096)) 2> /dev/null
	} < "$1"
}
# BB10's Wi-Fi, Bluetooth and GPU files, when the new release knows others than the installed one: the area is composed
# anew, the GPU driver's files taken from the area there is (the installer on the computer fetched them). When that cannot
# be done, Android goes on with the area it has
renew_firmware() {
	# an area whose writing was cut short is no source: the copy made before is
	rf_f=$ED/firmware.img
	[ -f "$UP/firmware.area" ] && rf_f=$UP/firmware.area
	dd if="$rf_f" of="$UP/fw.head" bs=4096 count=1 > /dev/null 2>&1 < /dev/null || return 1
	rf_g=$(awk -v s=" $GPU_SLOTS " '$1 == "end" { exit } NR > 1 && NF == 4 && index(s, " " $1 " ") { printf "%s=%s:%s ", $1, $4, $3 }' "$UP/fw.head")
	rf_p=$(awk 'index($1, "#") != 1 && NF == 1 { printf "%s ", $1 }' "$UP/radio-pins")
	# shellcheck disable=SC2086
	up_step firmware.sh check $rf_p $rf_g || return 1
	rf_h=$(up_field fw-check header)
	is_hex64 "$rf_h" && up_step step.sh fw-state || return 1
	[ "$(up_field fw-manifest state)" = written ] && [ "$(up_field fw-manifest header)" = "$rf_h" ] && return 0
	if [ ! -f "$UP/firmware.area" ]; then
		cp "$rf_f" "$UP/firmware.new" && mv -f "$UP/firmware.new" "$UP/firmware.area" || return 1
		rf_f=$UP/firmware.area
	fi
	up_step step.sh stage || return 1
	for rf_s in $rf_g; do
		set -- $(awk -v s="${rf_s%%=*}" '$1 == s { print $2, $3; exit }' "$UP/fw.head")
		is_uint "${1:-}" && is_uint "${2:-}" && cut_out "$rf_f" "$1" "$2" > "$STG/gpu.${rf_s%%=*}" || return 1
	done
	# shellcheck disable=SC2086
	up_step firmware.sh compose $rf_p $rf_g || return 1
	rf_h=$(up_field fw-compose header); rf_a=$(up_field fw-compose area)
	up_step step.sh fw-begin "$rf_h" "$rf_a" || return 1
	up_step emmc.sh area "$rf_a" && up_step step.sh fw-done "$rf_h" "$rf_a" || up_fail firmware
}
# the kernel and ramdisk, with this phone's map
place_bundle() {
	up_step step.sh stage || return 1
	if [ $UNDO = 1 ]; then
		get boot.bundle "$STG/boot.bundle" || return 1
	else
		get boot-emmc.bundle "$STG/boot-emmc.bundle" || return 1
		up_tool fill "$STG/boot-emmc.bundle" "$UP/emmc.map" "$STG/boot.bundle" || return 1
		rm -f "$STG/boot-emmc.bundle"
	fi
	cp "$UP/emmc.map" "$STG/emmc.map" || return 1
	pb_b=$(up_sha "$STG/boot.bundle"); pb_m=$(up_sha "$STG/emmc.map")
	is_hex64 "$pb_b" && [ "$pb_m" = "$MAP" ] || return 1
	set -- "boot.bundle=$pb_b" "emmc.map=$pb_m"
	if up_step step.sh check-files "$@" && [ "$(up_field check-files state)" = ok ]; then return 0; fi
	{
		print -r - "boot.bundle=$pb_b:$(size_of "$STG/boot.bundle")"
		print -r - "emmc.map=$pb_m:$(size_of "$STG/emmc.map")"
	} > "$STG/manifest" || return 1
	up_step step.sh pre-files "$@" && up_place bundle && up_step step.sh done-files "$@"
}

main() {
need_root
up_op=${1:-}; FLOW=${2:-}
case $up_op in
run) UNDO=0; PLAN=$UP/plan; ST_W=write; ST_P=place; ST_D=trial ;;
undo) UNDO=1; PLAN=$UP/undo.plan; ST_W=undo-write; ST_P=undo-place; ST_D=undone ;;
*) up_say "result=fail why=usage"; exit 1 ;;
esac
is_uint "$FLOW" || up_fail usage
root_dir_ok "$UP" && [ -f "$UST" ] || up_fail records
up_n=0
ST=$(kv "$UST" state)
for up_t in emmc-update sha256-file emmc-map; do up_trust "$UP/$up_t" || up_fail tools; done
MAP=$(up_sha "$UP/emmc.map")
is_hex64 "$MAP" || up_fail map

up_phase "Checking the update"
STAGED=1
rm -rf "$STG"
mkdir "$STG" && chmod 700 "$STG" || up_fail space
for up_t in $PARTS undo.plan; do
	[ -f "$UP/$up_t" ] && continue
	# Android keeps the old parts only when it has the space for them
	[ $up_t = undo.plan ] && [ -z "$(plan_words "$UP/plan" file undo.plan)" ] && continue
	up_tool extract "$UP/plan" "$up_t" "$STG/$up_t" && mv -f "$STG/$up_t" "$UP/$up_t" || up_fail check
done
[ -f "$PLAN" ] && up_tool check "$PLAN" || up_fail check
set -- $(plan_words "$PLAN" to); TO=${1:-}; FLAVOUR=${2:-}
set -- $(plan_words "$PLAN" image system); SYSTEM=${2:-}
set -- $(plan_words "$PLAN" image vendor); VENDOR=${2:-}
is_hex64 "$SYSTEM" && is_hex64 "$VENDOR" && [ -n "$TO" ] && [ -n "$FLAVOUR" ] || up_fail check

# A lock at this point is a leftover: an installer that is at work has turned the chooser off (step.sh prepare)
up_step step.sh lock break || up_fail lock
LOCKED=1
up_step step.sh emmc-state || up_fail records
USERDATA=$(up_field emmc-manifest userdata)
case $USERDATA in "" | *[!0-9]*) up_fail records ;; esac
if [ $UNDO = 0 ]; then keep_old || up_fail old; fi

case $ST in
"$ST_P") up_n=$((up_n + 1)) ;;		# the images were done before it was cut short
*)
	up_state $ST_W
	if ! up_step step.sh prepare "$TO" "$FLAVOUR" update || ! up_step step.sh emmc-begin "$SYSTEM" "$VENDOR" "$USERDATA"; then
		[ "$ST" = $ST_W ] || up_state "$ST"	# no image was touched yet
		up_fail records
	fi
	up_phase "Writing Android $TO"
	up_tool apply "$PLAN" || up_fail write
	same_map || up_fail map
	up_state $ST_P
	;;
esac
up_phase "Placing the tools"
place_tools || up_fail tools
up_phase "Placing the kernel"
if [ $UNDO = 0 ]; then renew_firmware || print -r - "  the firmware area stays as it is"; fi
place_bundle || up_fail bundle
up_phase "Finishing"
if [ $UNDO = 1 ]; then up_t=undone; else up_t=ok; fi
up_step step.sh emmc-done "$SYSTEM" "$VENDOR" "$USERDATA" "$MAP" && up_step emmc.sh marker have "$TO" "$FLAVOUR" "$up_t" \
	&& up_step step.sh finish update || up_fail records
rm -rf "$STG"
up_step step.sh unlock
LOCKED=0
up_state $ST_D
up_say "result=ok"
exit 0
}

main "$@" < /dev/null
