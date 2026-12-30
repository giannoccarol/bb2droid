#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of boot-chooser.sh - runs inside the container (called by host-test.sh). In a fake tree that stands in for the
# phone, PPS and the project tools, boot-chooser.sh runs under ksh of the same family as the QNX one (loksh = OpenBSD pdksh, and
# mksh); flows, state files and call order are checked.
# Inside the container the uid is 0, so the folder and file permission checks (owner 0 in ls -ldn) really run.
# Faked: the PPS dialog (a request file + a reply file, BB2DROID_CHOOSER_DLGMOCK of boot-chooser.sh), the button, lock
#   (navigator/state) and battery objects, the app channel (request = a FIFO standing in for the blocking read of PPS
#   ?wait, status = a file), /apps/<dname> (gid 950), handoff-loader/pmem-object/tzwdt-state/physmem-read (canned output), sha256-file (the same
#   output via busybox sha256sum - the real sha256-file.c is compared with shasum by hosttest/sum-test.sh on the host),
#   pathtrust, watchdog (-e never returns), the card (a sparse file with A02Q at offset 440), date -t, pidin, the clock
#   (a virtual clock: sleep advances date -t). For storage=emmc (emmc_setup): small image files in a folder that stands in
#   for /var/bb2droid/emmc, and emmc-map (prints a canned map, the "layout now", or fails).
# Android's side of the card markers is not faked: q20-boot.sh boot-ok of the 12L device tree (/a/q20-boot.sh, the file
#   the vendor image carries) runs under mksh, the shell Android has, with its paths moved into the fake tree (android_boot_ok).
# Not faked (visible only on a phone): how the real dialog server and PPS server react, permissions of chowned PPS
#   objects, trust registration, the masked sections, TrustZone, the panel, the installer service.
set -u
Q=/w/boot-chooser.sh
AQ=/a/q20-boot.sh
SHELLS=${SHELLS:-"ksh mksh"}
T=/tmp/chooser-test
R=$T/addon/state
# the autostart hook's start count (/var/rootdata/bb2droid-autostart-hook.count on the phone)
HC=$T/rootdata/bb2droid-autostart-hook.count
APPDN=org.bb2droid.bootchooser.testDev_bootchooser0e27d4af
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  PASS $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; }
has() { grep -q -- "$2" "$1" 2>/dev/null; }
check() { # description file string
	if has "$2" "$3"; then ok "$1"; else bad "$1 (missing: $3 in ${2##*/})"; fi
}
check_not() {
	if has "$2" "$3"; then bad "$1 (must not be there: $3 in ${2##*/})"; else ok "$1"; fi
}
order() { # description file a b: a comes before b
	la=$(grep -n -- "$3" "$2" | head -1 | cut -d: -f1)
	lb=$(grep -n -- "$4" "$2" | head -1 | cut -d: -f1)
	if [ -n "$la" ] && [ -n "$lb" ] && [ "$la" -lt "$lb" ]; then ok "$1"; else bad "$1 ($3@${la:-none} < $4@${lb:-none})"; fi
}
val() { cat "$1" 2>/dev/null; }
eqv() { # description expected actual
	if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (expected $2, got ${3:-nothing})"; fi
}
sha() { sha256sum < "$1" | awk '{print $1}'; }
token() { printf '%s' "$(cat $R/marker.key):$1:$2" | sha256sum | awk '{print $1}'; }
setkv() { # file key value: replaces the key=value line
	grep -v "^$2=" "$1" > "$1.t" 2>/dev/null; echo "$2=$3" >> "$1.t"; mv "$1.t" "$1"
}
mk_sums() {
	{
		echo "sha256-file=$(cksum < "$T/addon/data/sha256-file" | awk '{print $1 ":" $2}')"
		for t in handoff-loader pmem-object tzwdt-state physmem-read; do echo "$t=$(sha "$T/addon/data/$t"):$(wc -c < "$T/addon/data/$t" | awk '{print $1}')"; done
		echo "bundle=$(sha "$R/boot.bundle"):$(wc -c < "$R/boot.bundle" | awk '{print $1}')"
		# storage=emmc (emmc_setup): the map tool and the installed map
		for t in emmc-map emmc-update; do [ -f "$T/addon/data/$t" ] && echo "$t=$(sha "$T/addon/data/$t"):$(wc -c < "$T/addon/data/$t" | awk '{print $1}')"; done
		[ -f "$R/emmc.map" ] && echo "emmc.map=$(sha "$R/emmc.map"):$(wc -c < "$R/emmc.map" | awk '{print $1}')"
	} > "$T/addon/data/sums"
	chmod 600 "$T/addon/data/sums"
}

setup() {
	CMD=; TMO=
	rm -rf "$T"
	mkdir -p "$T/addon/data" "$T/addon/init" "$R" "$T/rundir" "$T/pps" "$T/mock" "$T/sdmnt" "$T/bin" "$T/s" "$T/ch" "$T/apps/$APPDN" "$T/rootdata"
	chmod 700 "$T/addon" "$T/addon/data" "$T/addon/init" "$R"
	chmod 755 "$T/rundir"
	chgrp 950 "$T/apps/$APPDN"
	S=$T/s
	# fake commands
	cat > "$T/bin/date" <<'EOF'
#!/bin/sh
[ "${1:-}" = -t ] && { [ -f /tmp/chooser-test/s/epoch ] && { cat /tmp/chooser-test/s/epoch; exit 0; }; exec /bin/date +%s; }
exec /bin/date "$@"
EOF
	cat > "$T/bin/pidin" <<'EOF'
#!/bin/sh
# without arguments: the thread list (the chooser saves one after a launch that came back with CPU1-NOT-PARKED)
[ $# = 0 ] && { echo pidin >> /tmp/chooser-test/s/calls; echo "     pid tid name               prio STATE       Blocked"; echo "       1   1 procnto-smp-instr    0f READY"; exit 0; }
echo "CPU:ARM Release:8.0.0 FreeMem:1311MB/2048MB BootTime:$(cat /tmp/chooser-test/s/boottime 2>/dev/null || echo Dec_06_03:00:00_KST_2026)"
EOF
	# virtual clock: sleep advances the value of date -t by its argument and really sleeps only 0.02 s
	cat > "$T/bin/fsleep" <<'EOF'
#!/bin/sh
f=/tmp/chooser-test/s/epoch
n=${1:-1}; n=${n%%.*}; case $n in "" | *[!0-9]*) n=1 ;; esac
e=$(cat $f 2>/dev/null || echo 1765000000)
echo $((e + n)) > $f.$$ && mv $f.$$ $f
# a stand-in service that answers within the sleep (deterministic): s/sleep_hook, when a test leaves one
[ -x /tmp/chooser-test/s/sleep_hook ] && /tmp/chooser-test/s/sleep_hook
exec /bin/sleep 0.02
EOF
	cat > "$T/bin/pathtrust" <<'EOF'
#!/bin/sh
echo "pathtrust $*" >> /tmp/chooser-test/s/calls
# untrusted: nothing is trusted; untrusted.paths: the paths listed (one per line) are not
[ "${1:-}" = -t ] && { [ -f /tmp/chooser-test/s/untrusted ] && exit 1; grep -qx -- "${2:-}" /tmp/chooser-test/s/untrusted.paths 2>/dev/null && exit 1; exit 0; }
exit 0
EOF
	cat > "$T/bin/watchdog" <<'EOF'
#!/bin/sh
echo "watchdog $*" >> /tmp/chooser-test/s/calls
case "$1" in
-d) echo off > /tmp/chooser-test/s/wd ;;
-e) echo on > /tmp/chooser-test/s/wd; exec /bin/sleep 30 ;;
esac
EOF
	cat > "$T/addon/data/sha256-file" <<'EOF'
#!/bin/sh
# sha256-file stand-in (only the output format is the same)
case "${1:-}" in
-n) h=$(dd if="$3" bs=1 count="$2" 2>/dev/null | sha256sum | awk '{print $1}'); echo "SHA256FILE sha256=$h size=$2" ;;
-) d=$(mktemp); cat > "$d"; echo "SHA256FILE sha256=$(sha256sum < "$d" | awk '{print $1}') size=$(wc -c < "$d" | awk '{print $1}')"; rm -f "$d" ;;
*) [ -r "$1" ] || { echo "SHA256FILE error open errno=2"; exit 1; }; echo "SHA256FILE sha256=$(sha256sum < "$1" | awk '{print $1}') size=$(wc -c < "$1" | awk '{print $1}')" ;;
esac
EOF
	cat > "$T/addon/data/physmem-read" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
case "$1" in
peek) if [ -s $S/panel_plan ]; then v=$(sed -n 1p $S/panel_plan); [ "$(wc -l < $S/panel_plan)" -gt 1 ] && sed -i 1d $S/panel_plan; else v=$(cat $S/panel 2>/dev/null || echo 0x00000003); fi; echo "PHYSMEM map-ro pa=0x00801614 len=0x4 calling"; echo "PHYSMEM rd 0x00801614 peek = $v"; echo "PHYSMEM RESULT rc=0 PEEK-OK" ;;
ssbi) if [ "$(cat $S/wd 2>/dev/null)" = off ]; then v=0x46; else v=0xc6; fi; echo "PHYSMEM ssbi 0x2b1 reg = $v status=0"; echo "PHYSMEM RESULT rc=0 SSBI-OK" ;;
esac
EOF
	cat > "$T/addon/data/pmem-object" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
shift 2   # -l log
echo "pmem-object $*" >> $S/calls
n=$2
case $n in bb2droid_trace) pa=$(cat $S/pa_bb2droid_trace 2>/dev/null || echo bfefb000) ;; *) pa=bff7b000 ;; esac
echo "PMEM reserve name=$n size=0x$3 expecting pa=0x$pa, calling the daemon"
echo "PMEM reserve name=$n pa=0x$pa size=0x$3 existing=0"
echo "PMEM RESULT rc=0 RESERVED"
EOF
	cat > "$T/addon/data/tzwdt-state" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
echo "tzwdt-state $*" >> $S/calls
[ "$1" = --verified-h ] && shift 2
pop() { # print the first line of the plan file and remove it (the last line stays)
	l=$(sed -n 1p "$1"); n=$(wc -l < "$1"); [ "$n" -gt 1 ] && sed -i 1d "$1"; echo "$l"
}
case "$1" in
status)
	set -- $(pop $S/bide_plan)
	echo "TZWDT begin v1 cmd=status"
	echo "TZWDT timer id=3 found=1 timers=4 period_s=480.000 left_s=$1.123 (otime) left_by_clock_s=$1.1 code=3"
	echo "TZWDT RESULT rc=0 WDT-ACTIVE token=$2" ;;
export)
	set -- "$2" $(pop $S/export_plan)
	( umask 077; echo "counter=0x1" > "$1"; echo "h=$(printf '%064d' 5)" >> "$1" )
	echo "TZWDT export file=$1 counter=0xc6222fa8 H=0011223344556677 tokens=16 first=0xc6222fa9 last=0xc6222fb8 left_s=$2.050"
	echo "TZWDT RESULT rc=0 EXPORTED token=$3" ;;
esac
EOF
	cat > "$T/addon/data/handoff-loader" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
shift 2   # -l log
echo "handoff-loader $*" >> $S/calls
pop() { l=$(sed -n 1p "$1"); n=$(wc -l < "$1"); [ "$n" -gt 1 ] && sed -i 1d "$1"; echo "$l"; }
case "$*" in
*--check*handoff*) echo "LOADER RESULT rc=0 HANDOFF-CHECK-OK"; exit 0 ;;
*--dry\ handoff*)
	case "$*" in *--tzwdt-state\ /tmp/chooser-test/addon/state/tzwdt.txt*) echo "bide-state=state" >> $S/calls ;; *) echo "bide-state=OTHER" >> $S/calls ;; esac
	[ -f $S/tamper_dry ] && echo x >> /tmp/chooser-test/addon/state/boot.bundle
	set -- $(pop $S/dry_plan)
	echo "LOADER RESULT rc=$1 $2"; exit $1 ;;
handoff*)
	echo "LAUNCHED" >> $S/calls
	if [ -f $S/launch_refuse ]; then echo "LOADER RESULT rc=3 $(cat $S/launch_refuse)"; exit 3; fi
	# launch_plan: one line per launch, top down (the last line stays): GO, or a result the loader comes back with after
	# its last look (it prints the time left then; launch_left_ms is that figure)
	if [ -f $S/launch_plan ]; then
		r=$(pop $S/launch_plan)
		if [ "$r" != GO ]; then
			echo "LOADER handoff tz last look: /proc/1703977/as counter 0x000001a4 (export 0x000001a4) next stock pet in $(cat $S/launch_left_ms 2>/dev/null || echo 466000) ms (needs 420 s) 13 s since the export q20z block pa=0xbff7b400 written, read back differing_bytes=0: OK"
			echo "LOADER RESULT rc=3 $r"; exit 3
		fi
	fi
	kill -9 $PPID; exit 0 ;;
info*) [ -f $S/tamper_info ] && echo x >> /tmp/chooser-test/addon/state/boot.bundle; echo "LOADER RESULT rc=0 OK"; exit 0 ;;
*) echo "LOADER RESULT rc=0 OK"; exit 0 ;;
esac
EOF
	chmod 755 "$T/bin/"* "$T/addon/data/"*
	: > "$S/calls"
	echo on > "$S/wd"
	echo "30 UNVERIFIED" > "$S/bide_plan"; echo "478 MATCH" >> "$S/bide_plan"
	echo "477 MATCH" > "$S/export_plan"
	echo "0 HANDOFF-DRY-OK" > "$S/dry_plan"
	# bundle, key, settings (state, 0600)
	head -c 4096 /dev/urandom > "$R/boot.bundle"
	head -c 32 /dev/urandom | sha256sum | awk '{print $1}' > "$R/marker.key"
	cat /w/settings.example > "$R/settings"
	# boot_dialog=1: most scenarios are about the chooser dialog, which is an option (the default is 0: see S26 and S55)
	{ echo "boot_dialog=1"; echo "auto=1"; echo "settle_s=0"; echo "ask_timeout=10"; echo "countdown=8"; echo "confirm_timeout=20"; echo "unlock_wait_s=60"; } >> "$R/settings"
	# the tests written before the start without waiting keep the path through the pet; S70-S73 turn it on
	echo "verified_h=0" >> "$R/settings"
	echo "dname=$APPDN" > "$R/app"; echo "gid=950" >> "$R/app"
	chmod 600 "$R/boot.bundle" "$R/marker.key" "$R/settings" "$R/app"
	mk_sums
	# buttons, battery, brightness, lock
	{ echo "@status"; echo "bid_minus::b_up"; echo "bid_plus::b_up"; } > "$T/pps/buttons"
	battery 80
	{ echo "[n]@state"; echo "CurrentBrightness:n:10.732"; } > "$T/pps/display"
	navst notLocked
	: > "$T/pps/navc"
	# Development Mode off, as after every BB10 restart; the control object receives commands
	devmode_obj false; : > "$T/pps/devc"
	# BB10's power manager, which takes one request a write
	: > "$T/npa"
	# coreServices2's shutdown service (restart)
	: > "$T/pps/shutc"
	# app channel: request is a FIFO (blocking read), status is a file
	mkfifo "$T/ch/request"; : > "$T/ch/status"
	# card: a 4 GiB sparse file with A02Q at offset 440 of the first sector (the disk signature the SD card tool writes). The prefetch cat takes a few seconds
	truncate -s 4G "$T/sd0"
	printf 'A02Q' | dd of="$T/sd0" bs=1 seek=440 conv=notrunc 2>/dev/null
	: > "$T/mock/req"; : > "$T/mock/plan"
	echo boot1 > "$S/boottime"
	echo 1765000000 > "$S/epoch"
}
battery() { # the battery object as it is on a phone (/pps/services/BattMgr/status): the level is inside the JSON value
	{ echo "@status"; echo "BatteryInfo:json:{\"BatteryState\":\"READY\",\"BatteryStatus\":{\"BatteryPresent\":\"YES\",\"BatteryId\":346,\"StateOfBattery\":\"OK\",\"StateOfCharge\":$1,\"StateOfHealth\":91}}"; } > "$T/pps/battery.t"
	mv "$T/pps/battery.t" "$T/pps/battery"
}
charger() { battery 80; echo "ChargerInfo::$1" >> "$T/pps/battery"; } # NONE | PLUGGED | CHARGING | BAD: the line the object has on a phone
# what happens at the given virtual sleeps of a run, e.g. "80 NONE" (the cable is out from the 80th on). s/steps.done lists the
# steps, each with the number of shutdown commands sent until then
steps() {
	printf '%s\n' "$@" > "$S/steps"
	cat > "$S/sleep_hook" <<'EOF'
#!/bin/sh
T=/tmp/chooser-test; S=$T/s; R=$T/addon/state
echo x >> $S/sleeps; n=$(grep -c x $S/sleeps)
while read -r k a; do
	[ "$k" = "$n" ] || continue
	echo "$n $a: $(grep -c '^msg::shutdown' $T/pps/shutc) sent" >> $S/steps.done
	case $a in
	NONE | PLUGGED | CHARGING | BAD) sed "s/^ChargerInfo::.*/ChargerInfo::$a/" $T/pps/battery > $T/pps/battery.t && mv $T/pps/battery.t $T/pps/battery ;;
	passwordLocked | notLocked) { echo "@state"; echo "[n]isDeviceLocked::$a"; } > $T/pps/navst.t && mv $T/pps/navst.t $T/pps/navst ;;
	navclose) printf 'res::show\nid::%s\nerr::dialog cancelled by navigator\n' "$(sed -n -e 's/^id::\(chooser_off_.*\)/\1/p' -e 's/^id::\(chooser_update_.*\)/\1/p' $T/mock/req | tail -1)" > $T/mock/resp.t && mv $T/mock/resp.t $T/mock/resp ;;
	backkey) sed -n 's/^id::\(chooser_off_.*\)/\1/p' $T/mock/req | tail -1 > $S/closed ;;
	keydown) { echo "@status"; echo "bid_minus::b_down"; echo "bid_plus::b_up"; } > $T/pps/buttons ;;
	cancel | disable) : > $R/$a ;;
	esac
done < $S/steps
# the back key closed that dialog without a word. Assumed here: a later cancel for it is answered like an update, with the id only in the error text
if [ -s $S/closed ] && read -r id < $S/closed && grep -q "^dat:json:{\"id\":\"$id\"}$" $T/mock/req; then
	printf 'res::cancel\nerr::dialog not found with id: %s\n' "$id" > $T/mock/resp.t && mv $T/mock/resp.t $T/mock/resp; rm -f $S/closed
fi
exit 0
EOF
	chmod 755 "$S/sleep_hook"
}
POFF='msg::shutdown|id::bb2droid_poweroff|dat:json:{"reason":"bb2droid power off","initiator":"bb2droid","shutdownType":1}|'
PLUGTXT="it turns off when you unplug it"; CNTTXT="The phone turns off in 10 s"
sent() { awk '{ printf "%s|", $0 }' "$T/pps/shutc"; }
shows() { # how many power-off dialogs were shown with the text $1
	awk -v w="$1" 'index($0, "id::chooser_off_") == 1 { f = 1; next } f { if (index($0, w)) n++; f = 0 } END { print n + 0 }' "$T/mock/req"
}
devmode_obj() { # Development Mode state object as coreServices2 writes it. $1 = true|false
	{ echo "@devmode"; echo "[n]debug_token_installed:b:false"; echo "[n]dev_mode_enabled:b:$1"; echo "[n]dev_mode_expiration::10d"; echo "[n]dev_mode_waiting:b:true"; } > "$T/pps/devmode.t"
	mv "$T/pps/devmode.t" "$T/pps/devmode"
}
# stand-in for coreServices2's devmode service: at each virtual sleep, an enable command in the control object switches it on
devmode_service() {
	cat > "$S/sleep_hook" <<'EOF'
#!/bin/sh
T=/tmp/chooser-test
grep -q '^msg::enable$' $T/pps/devc 2>/dev/null || exit 0
grep -q 'dev_mode_enabled:b:true' $T/pps/devmode && exit 0
sed 's/dev_mode_enabled:b:false/dev_mode_enabled:b:true/' $T/pps/devmode > $T/pps/devmode.t && mv $T/pps/devmode.t $T/pps/devmode
echo "devmode enabled" >> /tmp/chooser-test/s/calls
EOF
	chmod 755 "$S/sleep_hook"
}
navst() { # lock state object. No argument = no attribute (unknown)
	{ echo "@state"; echo "backlightTimeoutSeconds::30"; if [ -n "${1:-}" ]; then echo "[n]isDeviceLocked::$1"; fi; } > "$T/pps/navst.t"
	mv "$T/pps/navst.t" "$T/pps/navst"
}
# storage=emmc. The map lines as emmc-map prints them between MAP BEGIN and MAP END (the format of bb10/emmc-map/README.md;
# the boot chooser compares bytes, so the crc32 value is not computed here). $1 = eMMC sector of vendor.img's extent (line 8)
# $2 = marker: the map of an installation with the marker file (a fifth file, 1 MiB)
emmc_map_text() {
	echo "BB2DROID-EMMC-MAP 1"
	echo "device /dev/emmc/user0 offset 2883584 size 27893760"
	for f in system vendor userdata firmware; do echo "file $f.img bytes 4096 inplace 1"; done
	[ "${2:-}" = marker ] && echo "file marker.img bytes 1048576 inplace 1"
	echo "extent system.img 0 19398656 8"
	echo "extent vendor.img 0 $1 8"
	echo "extent userdata.img 0 19660800 8"
	echo "extent firmware.img 0 19791872 8"
	[ "${2:-}" = marker ] && echo "extent marker.img 0 19922944 2048"
	echo "crc32 85f78a8c"
}
# one line at the start of a sector of marker.img, zero bytes after it (as Android writes a marker: q20-boot.sh marker)
mslot() { # sector line
	{ printf '%s\n' "$2"; head -c $((511 - ${#2})) /dev/zero; } | dd of="$T/emmc/marker.img" bs=512 seek="$1" count=1 conv=notrunc 2>/dev/null
}
newnonce() { head -c 32 /dev/urandom | sha256sum | awk '{print $1}'; }
# Android was turned off $1 s ago, $2 s after its launch: the attempt record of that launch and the request Android leaves. NB = its nonce
off_request() {
	{ echo "stage=launch"; echo "launch_epoch=$(($(cat "$S/epoch") - $1 - $2))"; echo "fails_before=0"; echo "nonce=$(newnonce)"; } > "$R/attempt"
	NB=$(newnonce)
	mslot 2 "b2dnext v1 off up=$2 n=$NB t=$(token "next-off:$2" "$NB")"
}
# The phone as the installer leaves it for storage=emmc: the four image files, data/emmc-map, state/emmc.map (0600) and both in
# data/sums, storage=emmc in the settings, and no card at all (so any use of the card fails the test).
# The emmc-map stand-in prints $S/emmc_now as the map (the layout now). $S/emmc_rc: fails with that code. $S/emmc_nomap: success
# without a map. $S/emmc_later from call number $S/emmc_change_at on: the layout changed during a flow. $S/emmc_delay: the first
# call (the boot flow's map, made in the background) ends only once the virtual clock has moved on that many seconds; with
# $S/emmc_delay_calls the first that many calls do.
# emmc_setup marker: an installation with the marker file: marker.img as the installer makes it (the header with the key of
# state/marker.key, zero bytes to 1 MiB) and in the map.
emmc_setup() {
	mkdir -p "$T/emmc"
	for f in system vendor userdata firmware; do head -c 4096 /dev/urandom > "$T/emmc/$f.img"; done
	if [ "${1:-}" = marker ]; then
		head -c 1048576 /dev/zero > "$T/emmc/marker.img"
		{ echo "bb2droid-marker 1"; echo "key $(cat "$R/marker.key")"; } | dd of="$T/emmc/marker.img" conv=notrunc 2>/dev/null
	fi
	cat > "$T/addon/data/emmc-map" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
echo "emmc-map $*" >> $S/calls
n=$(( $(cat $S/emmc_n 2>/dev/null || echo 0) + 1 )); echo $n > $S/emmc_n
if [ "$n" -le "$(cat $S/emmc_delay_calls 2>/dev/null || echo 1)" ] && [ -f $S/emmc_delay ]; then
	t0=$(cat $S/epoch); d=$(cat $S/emmc_delay); k=0
	while [ "$(cat $S/epoch)" -lt $((t0 + d)) ] && [ $k -lt 3000 ]; do /bin/sleep 0.01; k=$((k + 1)); done
fi
echo "EMMCMAP begin v1 cmd=map"
for a in "$@"; do case $a in /*) [ -f "$a" ] || { echo "EMMCMAP open file=$a errno=2"; echo "EMMCMAP RESULT rc=2 no map"; exit 2; } ;; esac; done
rc=$(cat $S/emmc_rc 2>/dev/null || echo 0)
[ "$rc" = 0 ] || { echo "EMMCMAP devctl DCMD_FSYS_MAP_OFFSET errno=5"; echo "EMMCMAP RESULT rc=$rc no map"; exit $rc; }
m=$S/emmc_now
[ -f $S/emmc_later ] && [ "$n" -ge "$(cat $S/emmc_change_at)" ] && m=$S/emmc_later
echo "EMMCMAP device /dev/emmc/user0 offset 2883584"
if [ ! -f $S/emmc_nomap ]; then echo "MAP BEGIN"; cat $m; echo "MAP END"; fi
echo "EMMCMAP RESULT rc=0 map"
EOF
	chmod 755 "$T/addon/data/emmc-map"
	emmc_map_text 19529728 "${1:-}" > "$S/emmc_now"
	cp "$S/emmc_now" "$R/emmc.map"; chmod 600 "$R/emmc.map"
	echo "storage=emmc" >> "$R/settings"
	rm -f "$T/sd0"
	mk_sums
}
# An installation that takes updates left by Android (after emmc_setup marker): stand-ins of data/emmc-update, which gives the
# plan and the files of $S/up, and of the worker that comes with the new release (installer/phone/update.sh; its own tests are
# in installer/hosttest). What the worker does is in $S/up/does, one word per call, top down (the last stays):
#   ok       it goes through the states to trial or undone      ready   it fails before anything was changed
#   write    it fails after the images were changed             cut     the phone goes off in the middle (the flow is killed)
# $S/up/ticks: seconds of the virtual clock it takes. $S/up/undo: it makes what the way back needs.
update_setup() {
	mkdir -p "$S/up/files"
	echo ok > "$S/up/does"; echo 9 > "$S/up/ticks"; : > "$S/up/undo"
	{ echo "BB2DROID-UPDATE 1"; echo "from 0.3.7-testkeys"; echo "to 0.3.8-testkeys standard"; echo "the rest is for the tool"; } > "$S/up/plan"
	cat > "$T/addon/data/emmc-update" <<'EOF'
#!/bin/sh
S=/tmp/chooser-test/s
echo "emmc-update $*" >> $S/calls
case $1 in
plan) [ "$2" = "$(wc -c < $S/up/plan | awk '{print $1}')" ] && [ "$3" = "$(sha256sum < $S/up/plan | awk '{print $1}')" ] || { echo "EMMCUPDATE RESULT rc=3 the plan differs"; exit 3; }
	cp $S/up/plan "$4" ;;
extract) [ -f "$S/up/files/$3" ] && cp "$S/up/files/$3" "$4" || { echo "EMMCUPDATE RESULT rc=6 refused"; exit 6; } ;;
*) exit 1 ;;
esac
echo "EMMCUPDATE RESULT rc=0 done"
EOF
	chmod 755 "$T/addon/data/emmc-update"
	echo "FROM_COMMON=yes" > "$S/up/files/common.sh"
	cat > "$S/up/files/update.sh" <<'EOF'
main() {
T=/tmp/chooser-test; S=$T/s; R=$T/addon/state; U=$T/addon/update
st() { sed 's/^state=.*/state='"$1"'/' "$U/state" > "$U/state.t" && mv "$U/state.t" "$U/state"; }
ticks() { t0=$(cat $S/epoch); k=0; while [ "$(cat $S/epoch)" -lt $((t0 + $1)) ] && [ $k -lt 3000 ]; do /bin/sleep 0.01; k=$((k + 1)); done; }
does=$(sed -n 1p $S/up/does); [ "$(wc -l < $S/up/does)" -gt 1 ] && sed -i 1d $S/up/does
if [ "$2" = "$(cut -d' ' -f1 $R/run.pid)" ]; then f=own; else f=OTHER; fi
echo "worker $1 flow=$f common=${FROM_COMMON:-no} state=$(sed -n 's/^state=//p' $U/state) does=$does" >> $S/calls
echo "UPDATE phase 1 5 Checking the update"
echo "EMMCUPDATE progress check 176 176"
[ "$does" = ready ] && { echo "UPDATE result=fail why=check"; exit 1; }
if [ "$1" = undo ]; then a=undo-write; b=undo-place; z=undone; else a=write; b=place; z=trial; fi
[ -f $S/up/undo ] && { mkdir -p $U/old; : > $U/undo.plan; echo "sha256-file=x" > $U/old/sums; }
st $a
echo "UPDATE phase 2 5 Writing Android 0.3.8-testkeys"
echo "EMMCUPDATE progress write 64 176"
ticks "$(cat $S/up/ticks)"
[ "$does" = cut ] && { kill -9 $2; exit 1; }
[ "$does" = write ] && { echo "UPDATE result=fail why=write"; exit 1; }
st $b
echo "UPDATE phase 3 5 Placing the tools"
ticks 6
st $z
echo "UPDATE result=ok"
exit 0
}
main "$@" < /dev/null
EOF
	mk_sums
}
# Android left an update $1 s ago, $2 s after its launch: the attempt record, the plan's length and sum in the marker. NU = its nonce
update_request() {
	{ echo "stage=launch"; echo "launch_epoch=$(($(cat "$S/epoch") - $1 - $2))"; echo "fails_before=0"; echo "nonce=$(newnonce)"; } > "$R/attempt"
	NU=$(newnonce); up_p=$(sha "$S/up/plan"); up_l=$(wc -c < "$S/up/plan" | awk '{print $1}')
	mslot 2 "b2dnext v1 update up=$2 plan=$up_p len=$up_l n=$NU t=$(token "next-update:$2:$up_p:$up_l" "$NU")"
}
android_fine() { NA=$(newnonce); mslot 1 "b2dok v1 n=$NA t=$(token ok "$NA")"; } # the started-fine marker of the Android that ran last
upstate() { sed -n 's/^state=//p' "$T/addon/update/state" 2>/dev/null; }
no_update_left() { if [ -d "$T/addon/update" ]; then bad "$1: the folder update/ is left"; else ok "$1: the folder update/ is gone"; fi; }
EMMC_CMD="emmc-map --offset 2883584 map $T/emmc/system.img $T/emmc/vendor.img $T/emmc/userdata.img $T/emmc/firmware.img"
EMMC_CMD5="$EMMC_CMD $T/emmc/marker.img"
# line number of the last line with the first string comes after the first line with the second one
last_after() { # description file last-of first-of
	if awk -v a="$3" -v b="$4" 'index($0, a) { la = NR } index($0, b) && !lb { lb = NR } END { exit !(la && lb && la > lb) }' "$2"; then ok "$1"; else bad "$1 (last $3 not after $4)"; fi
}
# Android after a boot: its helper answers the attempt marker on the card folder, with the key file given. What is moved:
# the key file, the mount point, /proc/mounts (one line: the partition mounted read-write), the kernel log, setprop.
android_boot_ok() { # key file -> $T/android/props (vendor.q20.boot_ok=<state>), $T/android/kmsg, $T/android/out
	rm -rf "$T/android"; mkdir -p "$T/android/bin"
	sed -e "s|/data/vendor/q20-marker/marker.key|$1|g" -e "s|/mnt/vendor/q20-card|$T/sdmnt|g" -e "s|/dev/block/mmcblk0p1|$T/p1|g" \
		-e "s|/proc/mounts|$T/android/mounts|g" -e "s|> /dev/kmsg|>> $T/android/kmsg|g" "$AQ" > "$T/android/q20-boot.sh"
	echo "$T/p1 $T/sdmnt vfat rw,nosuid,nodev,noexec 0 0" > "$T/android/mounts"
	printf '#!/bin/sh\necho "$1=$2" >> %s/android/props\n' "$T" > "$T/android/bin/setprop"
	chmod 755 "$T/android/bin/setprop"
	PATH="$T/android/bin:$PATH" mksh "$T/android/q20-boot.sh" boot-ok > "$T/android/out" 2>&1
}
next_power_on() { # name: the same phone at its next boot
	# The reader of the card of the boot before is gone with that boot. The stand-in card is made again as setup makes it:
	# a second or third read of the same file sometimes ended within the prefetch pause here ("SD card read stopped at
	# once"), and with a new file it did not. Why was not looked into.
	pkill -f "cat $T/sd0" 2>/dev/null
	rm -f "$T/sd0"; truncate -s 4G "$T/sd0"
	printf 'A02Q' | dd of="$T/sd0" bs=1 seek=440 conv=notrunc 2>/dev/null
	: > "$S/calls"; : > "$T/mock/req"; echo "$1" > "$S/boottime"
}
as_installed() { # the settings a new installation has (settings.example as it is); only the settle pause is taken out
	cat /w/settings.example > "$R/settings"; echo "settle_s=0" >> "$R/settings"; chmod 600 "$R/settings"
}
no_android_at_boot() { # what a boot with boot_dialog=0 must look like, whatever else the settings say
	check "result: BB10, no chooser" "$R/last" "bbos: no chooser at boot (boot_dialog=0)"
	[ ! -s "$T/mock/req" ] && ok "nothing sent to the dialog service (no chooser, no toast, no notice)" || bad "something was sent to the dialog service: $(head -c 120 "$T/mock/req")"
	[ ! -s "$S/calls" ] && ok "no tool was run (no pathtrust query, loader, reservation, TrustZone read, watchdog)" || bad "tools were run: $(head -c 200 "$S/calls")"
	check_not "the Android path was not entered" "$T/out" "step info begin"
	check_not "no lock wait" "$T/out" "lock state:"
	check_not "no preflight" "$T/out" "preflight:"
	check_not "nothing launched from the navigator" "$T/pps/navc" "msg::"
	[ ! -f "$R/attempt" ] && ok "no attempt record" || bad "an attempt record was written"
	[ ! -f "$R/run.pid" ] && ok "run.pid deleted (the app can start Android)" || bad "run.pid left"
	check "the flow ended by itself" "$T/out" "^rc=0$"
}
armed_once_tested() { # armed=1 with the record of the loader self-tests, as after a first real start
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
}
teardown() {
	if [ -s "$T/mock/req" ]; then
		na=$(tr -d '\000-\177' < "$T/mock/req" | wc -c | awk '{print $1}')
		[ "$na" = 0 ] && ok "all dialog text is ASCII (English)" || bad "${na} non-ASCII bytes in the dialogs: $(tr -d '\000-\177' < "$T/mock/req" | head -c 60)"
	fi
	kill $RESP 2>/dev/null
	pkill -f "cat $T/sd0" 2>/dev/null
	return 0
}

# Dialog responder.
#   chooser and progress window: RESP_CHOICE android|bbos|none|back, RESP_CHK true|false, RESP_WAIT none|cancel|hide, RESP_LOCK_ON_CHOICE 1
#   other dialogs (confirmation, notice ...): lines "<id prefix> <button context|none|back> [checkbox true|false]" in $T/mock/plan are
#   consumed top down, one each time a new dialog with that prefix appears. back = not found at that dialog's next update, - = no answer.
responder() {
	: > "$T/mock/state"
	while :; do
		if [ ! -s "$T/mock/resp" ]; then
			cid=$(awk 'index($0, "id::chooser_choice") == 1 { v = substr($0, 5) } END { print v }' "$T/mock/req")
			if [ -n "$cid" ] && ! grep -q "^c $cid$" "$T/mock/state"; then
				[ "${RESP_LOCK_ON_CHOICE:-0}" = 1 ] && navst screenLocked
				case $RESP_CHOICE in
				android | bbos)
					printf '@system-control\ndat:json:{"resp_obj":{"checkboxChecked":%s,"responseBtnContext":"%s","responseBtnLabel":"x","selectedIndex":1}}\nid::%s\nres::show\n' "$RESP_CHK" "$RESP_CHOICE" "$cid" > "$T/mock/resp.t" && mv "$T/mock/resp.t" "$T/mock/resp"
					echo "c $cid" >> "$T/mock/state" ;;
				back)
					if grep -q "\"id\":\"$cid\"" "$T/mock/req"; then
						printf 'res::update\nerr::dialog not found with id: %s\n' "$cid" > "$T/mock/resp.t" && mv "$T/mock/resp.t" "$T/mock/resp"
						echo "c $cid" >> "$T/mock/state"
					fi ;;
				*) [ "${RESP_LOCK_ON_CHOICE:-0}" = 1 ] && echo "c $cid" >> "$T/mock/state" ;;
				esac
			fi
			wid=$(awk 'index($0, "id::chooser_wait") == 1 { v = substr($0, 5) } END { print v }' "$T/mock/req")
			if [ -n "$wid" ] && [ "$RESP_WAIT" != none ] && ! grep -q "^w $wid$" "$T/mock/state"; then
				nup=$(grep -c "\"id\":\"$wid\"" "$T/mock/req")
				if [ "$nup" -ge 2 ]; then
					printf '@system-control\ndat:json:{"resp_obj":{"checkboxChecked":false,"responseBtnContext":"%s","responseBtnLabel":"x","selectedIndex":0}}\nid::%s\nres::show\n' "$RESP_WAIT" "$wid" > "$T/mock/resp.t" && mv "$T/mock/resp.t" "$T/mock/resp"
					echo "w $wid" >> "$T/mock/state"
				fi
			fi
		fi
		if [ ! -s "$T/mock/resp" ] && [ -s "$T/mock/plan" ]; then
			for id in $(awk 'index($0, "id::") == 1 { print substr($0, 5) }' "$T/mock/req"); do
				grep -q "^p $id$" "$T/mock/state" && continue
				pre=${id%_*}; pre=${pre%_*}
				line=$(awk -v p="$pre" '$1 == p { print; exit }' "$T/mock/plan")
				[ -n "$line" ] || continue
				awk -v p="$pre" 'f || $1 != p { print; next } { f = 1 }' "$T/mock/plan" > "$T/mock/plan.t" && mv "$T/mock/plan.t" "$T/mock/plan"
				set -- $line
				case $2 in
				-) ;;
				back) echo "b $id" >> "$T/mock/state" ;;
				*)
					printf '@system-control\ndat:json:{"resp_obj":{"checkboxChecked":%s,"responseBtnContext":"%s","responseBtnLabel":"x","selectedIndex":0}}\nid::%s\nres::show\n' "${3:-false}" "$2" "$id" > "$T/mock/resp.t" && mv "$T/mock/resp.t" "$T/mock/resp" ;;
				esac
				echo "p $id" >> "$T/mock/state"
				break
			done
		fi
		if [ ! -s "$T/mock/resp" ]; then
			for id in $(awk '$1 == "b" { print $2 }' "$T/mock/state"); do
				grep -q "^bd $id$" "$T/mock/state" && continue
				if grep -q "\"id\":\"$id\",\"desc_obj\"" "$T/mock/req"; then
					printf 'res::update\nerr::dialog not found with id: %s\n' "$id" > "$T/mock/resp.t" && mv "$T/mock/resp.t" "$T/mock/resp"
					echo "bd $id" >> "$T/mock/state"; break
				fi
			done
		fi
		/bin/sleep 0.01
	done
}
plan() { printf '%s\n' "$@" >> "$T/mock/plan"; }

# several launches in one run read the card several times: a card large enough that no read ends while the test looks
# (the second read of the 4 GiB file of setup takes a fraction of a second on a fast host)
long_card() { truncate -s 256G "$T/sd0"; }
run_boot() { # shell -> $T/out
	export BB2DROID_CHOOSER_TEST=1 BB2DROID_CHOOSER_PATH="$T/bin:/usr/bin:/bin" BB2DROID_CHOOSER_A="$T/addon" BB2DROID_CHOOSER_S="$R" BB2DROID_CHOOSER_RUNDIR="$T/rundir"
	export BB2DROID_CHOOSER_DLGMOCK="$T/mock" BB2DROID_CHOOSER_NAVC="$T/pps/navc" BB2DROID_CHOOSER_NAVST="$T/pps/navst" BB2DROID_CHOOSER_BTN="$T/pps/buttons" BB2DROID_CHOOSER_BATT="$T/pps/battery"
	export BB2DROID_CHOOSER_DISP="$T/pps/display" BB2DROID_CHOOSER_SDDEV="$T/sd0" BB2DROID_CHOOSER_SDMNT="$T/sdmnt" BB2DROID_CHOOSER_PT="$T/bin/pathtrust"
	export BB2DROID_CHOOSER_NPA="$T/npa" BB2DROID_CHOOSER_WDOG="$T/bin/watchdog" BB2DROID_CHOOSER_SLEEP="$T/bin/fsleep" BB2DROID_CHOOSER_RESETINFO="$T/reset_info"
	export BB2DROID_CHOOSER_AUTOC="$T/pps/autoc" BB2DROID_CHOOSER_AUTOO="$T/pps/autoo" BB2DROID_CHOOSER_CH="$T/ch" BB2DROID_CHOOSER_APPS="$T/apps" BB2DROID_CHOOSER_APPOWNER=0
	export BB2DROID_CHOOSER_HOOKC="$HC" BB2DROID_CHOOSER_EMMC="$T/emmc" BB2DROID_CHOOSER_DEVMODE="$T/pps/devmode" BB2DROID_CHOOSER_DEVC="$T/pps/devc" BB2DROID_CHOOSER_SHUTC="$T/pps/shutc"
	export RESP_CHOICE RESP_CHK RESP_WAIT
	export RESP_LOCK_ON_CHOICE="${RESP_LOCK_ON_CHOICE:-0}"
	# the phone's sh is the QNX ksh: child calls (serve -> sh boot-chooser.sh go app) must run under the shell being tested too
	ln -sf "$(command -v "$1")" "$T/bin/sh"
	responder &
	RESP=$!
	timeout "${TMO:-120}" "$1" "$Q" "${CMD:-boot}" $ARGS > "$T/out" 2>&1
	echo "rc=$?" >> "$T/out"
	kill $RESP 2>/dev/null
	wait $RESP 2>/dev/null
	if [ -n "${SHOW:-}" ]; then echo "---- out"; cat "$T/out"; echo "---- dialog req"; cat "$T/mock/req"; echo "---- calls"; cat "$S/calls"; echo "----"; fi
}
ARGS=
# ONLY="S40 S42" runs only those scenarios (the syntax check always runs)
want() { [ -z "${ONLY:-}" ] && return 0; case " $ONLY " in *" $1 "*) return 0 ;; esac; return 1; }
# serve tests: write requests to the FIFO; end serve with disable + one more request (serve sees the off file when its read returns)
req_later() { # delay(s) req nonce
	( /bin/sleep "$1"; printf 'req::%s\nn::%s\n' "$2" "$3" > "$T/ch/request" ) &
}
# requests of the full-screen app: the epoch in the nonce is the virtual clock at the time of sending (a flow moves the clock fast)
req_arg_later() { # delay(s) req nonce-prefix arg
	( /bin/sleep "$1"; printf 'req::%s\nn::%s.%s\narg::%s\n' "$2" "$3" "$(cat "$S/epoch")" "$4" > "$T/ch/request" ) &
}
raw_later() { # delay(s) text (printf format, imitating a delta)
	( /bin/sleep "$1"; printf "$2" "$(cat "$S/epoch")" > "$T/ch/request" ) &
}
req_when() { # send once the string appears in boot.log: string req nonce-prefix arg
	( n=0; while [ $n -lt 900 ] && ! grep -q "$1" "$R/boot.log" 2>/dev/null; do /bin/sleep 0.05; n=$((n + 1)); done
	  printf 'req::%s\nn::%s.%s\narg::%s\n' "$2" "$3" "$(cat "$S/epoch")" "$4" > "$T/ch/request" ) &
}
stop_serve_when() { # end serve once the string appears in boot.log
	( n=0; while [ $n -lt 900 ] && ! grep -q "$1" "$R/boot.log" 2>/dev/null; do /bin/sleep 0.05; n=$((n + 1)); done
	  /bin/sleep 0.3; : > "$R/disable"; printf 'req::refresh\nn::0.0\n' > "$T/ch/request" ) &
}
st_last() { awk -v k="$1::" 'index($0, k) == 1 { v = substr($0, length(k) + 1) } END { print v }' "$T/ch/status"; }
# imitates the app's "seen fg" heartbeat (keeps rewriting state/app.fg with the virtual clock)
hb_start() { : > "$T/hb"; ( while [ -f "$T/hb" ]; do cat "$S/epoch" > "$R/app.fg.t" 2>/dev/null && mv -f "$R/app.fg.t" "$R/app.fg"; /bin/sleep 0.05; done ) & HB=$!; }
hb_stop() { rm -f "$T/hb"; wait $HB 2>/dev/null; }
wait_flow_end() { # run the responder again until the detached go process has ended (60 s at most)
	responder & RESP=$!
	n=0; while [ $n -lt 600 ] && ! grep -q "$1" "$R/boot.log" 2>/dev/null; do /bin/sleep 0.1; n=$((n + 1)); done
	n=0; while [ $n -lt 300 ] && [ -f "$R/run.pid" ]; do /bin/sleep 0.1; n=$((n + 1)); done
	kill $RESP 2>/dev/null; wait $RESP 2>/dev/null
}
stop_serve_later() { # delay(s)
	( /bin/sleep "$1"; : > "$R/disable"; printf 'req::refresh\nn::0.0\n' > "$T/ch/request" ) &
}

for SH in $SHELLS; do
	echo "== shell $SH: syntax"
	if $SH -n "$Q"; then ok "boot-chooser.sh syntax"; else bad "boot-chooser.sh syntax"; fi
	for f in start.sh device-install.sh device-remove.sh; do
		if $SH -n "/w/$f"; then ok "$f syntax"; else bad "$f syntax"; fi
	done

	if want S1; then
	echo "== $SH S1: timeout -> default Android, full rehearsal with armed=0"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	run_boot $SH
	check "choice timeout -> android" "$T/out" "choice: android (how=timeout"
	check "lock read as notLocked" "$T/out" "lock state: notLocked"
	order "self-tests before the reservations" "$S/calls" "handoff-loader mmucycle --stage 1" "pmem-object reserve bb2droid_trace"
	order "bb2droid_trace reserved before bb2droid_park" "$S/calls" "pmem-object reserve bb2droid_trace" "pmem-object reserve bb2droid_park"
	order "check -> status" "$S/calls" "handoff-loader --check handoff" "tzwdt-state status"
	order "export -> dry run" "$S/calls" "tzwdt-state export" "handoff-loader --dry handoff"
	order "dry run -> watchdog -d" "$S/calls" "handoff-loader --dry handoff" "watchdog -d 4"
	check "the dry run gets the state/tzwdt.txt copy" "$S/calls" "bide-state=state"
	check_not "the run folder path is not passed" "$S/calls" "bide-state=OTHER"
	check "recheck (check, dry run, rehearsal launch)" "$T/out" "recheck OK(rehearsal-launch)"
	check "watchdog restored" "$S/calls" "watchdog -e 4"
	check_not "armed=0 does not launch" "$S/calls" "LAUNCHED"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "result rehearsal-ok" "$R/last" "rehearsal-ok"
	eqv "fails restored (0)" 0 "$(val "$R/fails")"
	[ ! -f "$R/attempt" ] && ok "attempt deleted" || bad "attempt left"
	[ ! -f "$T/rundir/chooser-tzwdt.txt" ] && [ ! -f "$R/tzwdt.txt" ] && ok "both bide state files deleted" || bad "a bide state file is left"
	check "progress window shown" "$T/mock/req" "id::chooser_wait"
	check "progress window updated (update, id inside dat)" "$T/mock/req" "msg::update"
	check "cancel format (id inside dat)" "$T/mock/req" 'dat:json:{"id":"chooser_choice'
	check "self-test record" "$R/steps.log" "pass mmucycle5"
	check_not "a rehearsal does not write the attempt marker to the card" "$T/out" "wrote B2DTRY.TXT"
	teardown

	fi
	if want S2; then
	echo "== $SH S2: BB10 button + save as default"
	setup; RESP_CHOICE=bbos RESP_CHK=true RESP_WAIT=none
	run_boot $SH
	check "choice bbos by button" "$T/out" "choice: bbos (how=button save=1)"
	check "default saved" "$R/settings" "^default=bbos"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	fi
	if want S3; then
	echo "== $SH S3: armed=1, Android button -> launch (the fake handoff-loader kills the shell = QNX is gone)"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	run_boot $SH
	check "launch" "$S/calls" "LAUNCHED"
	check_not "skipped when selftest=once has a record" "$S/calls" "mmucycle --stage 1"
	order "watchdog -d -> launch" "$S/calls" "watchdog -d 4" "LAUNCHED"
	check "recheck just before the launch" "$T/out" "recheck OK(launch)"
	check "attempt stage=launch" "$R/attempt" "^stage=launch"
	N3=$(awk -F= '$1 == "nonce" { print $2 }' "$R/attempt")
	[ ${#N3} = 64 ] && ok "64-character nonce in attempt" || bad "nonce=$N3"
	check "the same nonce in B2DTRY.TXT on the card" "$T/sdmnt/B2DTRY.TXT" "b2dtry v1 n=$N3"
	eqv "fails=1 (raised before the launch)" 1 "$(val "$R/fails")"
	check "wake-up message" "$T/pps/navc" "msg::wakeupDevice"
	echo "== $SH S3b: next boot - BB10 right after a launch (quick failure) -> automatic start stopped, the question times out -> BB10"
	RESP_CHOICE=none; : > "$S/calls"; : > "$T/mock/req"
	run_boot $SH
	check "quick failure verdict" "$T/out" "quick-fail"
	check "text for stopped automatic start" "$T/mock/req" "Android won't start on its own"
	check "question timeout -> bbos" "$T/out" "choice: bbos (how=timeout"
	eqv "fails kept (1)" 1 "$(val "$R/fails")"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	[ ! -f "$T/sdmnt/B2DTRY.TXT" ] && ok "leftover B2DTRY.TXT deleted" || bad "B2DTRY.TXT left"
	echo "== $SH S3c: B2DOK.TXT on the card (this attempt's nonce + the right token) -> fails 0, automatic start"
	N=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}')
	{ echo "stage=launch"; echo "launch_epoch=1"; echo "nonce=$N"; } > "$R/attempt"
	echo "b2dok v1 n=$N t=$(token ok "$N")" > "$T/sdmnt/B2DOK.TXT"
	RESP_CHOICE=bbos RESP_CHK=false; : > "$T/mock/req"
	run_boot $SH
	check "success verdict (token)" "$T/out" "android-ok (card marker, token verified)"
	eqv "fails=0" 0 "$(val "$R/fails")"
	[ ! -f "$T/sdmnt/B2DOK.TXT" ] && ok "marker deleted" || bad "marker left"
	check_not "automatic start not stopped" "$T/mock/req" "won't start on its own"
	teardown

	fi
	if want S95; then
	echo "== $SH S95: no cable -> BB10 is asked to switch the USB controller on before the launch, in its driver's own words"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"; charger NONE
	run_boot $SH
	check "launch" "$S/calls" "LAUNCHED"
	printf 'usb:persistent /devcfg/usb/1 5 45\0' > "$T/npa.want"
	cmp -s "$T/npa" "$T/npa.want" && ok "the request, with its NUL and nothing else" || bad "request: $(tr '\0' '@' < "$T/npa")"
	check "logged" "$T/out" "USB: asked for 'usb:persistent /devcfg/usb/1 5 45' (ChargerInfo=NONE) rc=0"
	order_out() { a=$(grep -n -- "$1" "$T/out" | head -1 | cut -d: -f1); b=$(grep -n -- "$2" "$T/out" | head -1 | cut -d: -f1); [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]; }
	order_out "watchdog -d 4 rc" "USB: asked" && order_out "USB: asked" "recheck OK(launch)" && ok "after the watchdog, before the recheck" || bad "order of the USB request"
	[ ! -e "$R/.usbrc" ] && [ ! -e "$R/.usbpid" ] && ok "no leftovers" || bad "leftovers of the USB request"
	teardown
	echo "== $SH S95b: no cable, a rehearsal -> switched on, and off again because the switch does not happen"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none; charger NONE
	mv "$T/npa" "$T/npa.file"; mkfifo "$T/npa"; ( while :; do cat "$T/npa" >> "$T/npa.all"; done ) & NPAC=$!
	run_boot $SH
	kill $NPAC 2> /dev/null; wait $NPAC 2> /dev/null
	check_not "no launch" "$S/calls" "LAUNCHED"
	printf 'usb:persistent /devcfg/usb/1 5 45\0usb:persistent /devcfg/usb/1 4 0\0' > "$T/npa.want"
	cmp -s "$T/npa.all" "$T/npa.want" && ok "on, then off" || bad "requests: $(tr '\0' '@' < "$T/npa.all")"
	teardown
	echo "== $SH S95c: with a cable, a rehearsal -> the request changes nothing, and nothing is switched off afterwards"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none; charger PLUGGED
	run_boot $SH
	check_not "no launch" "$S/calls" "LAUNCHED"
	check "asked with the cable in as well" "$T/out" "USB: asked for 'usb:persistent /devcfg/usb/1 5 45' (ChargerInfo=PLUGGED) rc=0"
	check_not "not switched off" "$T/out" "/devcfg/usb/1 4 0"
	teardown
	echo "== $SH S95d: the power manager does not answer (nobody reads) or is missing -> the launch goes on"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"; charger NONE; rm -f "$T/npa"; mkfifo "$T/npa"
	run_boot $SH
	check "launch without an answer" "$S/calls" "LAUNCHED"
	check "said" "$T/out" "rc=timeout"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"; charger NONE; rm -f "$T/npa"
	run_boot $SH
	check "launch without the device" "$S/calls" "LAUNCHED"
	check "said" "$T/out" "npa is missing"
	[ ! -e "$T/npa" ] && ok "not created" || bad "npa created"
	teardown

	fi
	if want S16; then
	echo "== $SH S16: a forged B2DOK.TXT is not accepted (old format, wrong token, another nonce, not at the launch stage)"
	for kind in plain wrongtok othernonce notlaunch; do
		setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
		echo 1 > "$R/fails"
		N=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}'); N2=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}')
		st=launch; [ $kind = notlaunch ] && st=risk:dry
		{ echo "stage=$st"; echo "launch_epoch=1"; echo "nonce=$N"; echo "fails_before=0"; } > "$R/attempt"
		case $kind in
		plain) echo "ok" > "$T/sdmnt/B2DOK.TXT" ;;
		wrongtok) echo "b2dok v1 n=$N t=$(token next-android "$N")" > "$T/sdmnt/B2DOK.TXT" ;;
		othernonce) echo "b2dok v1 n=$N2 t=$(token ok "$N2")" > "$T/sdmnt/B2DOK.TXT" ;;
		notlaunch) echo "b2dok v1 n=$N t=$(token ok "$N")" > "$T/sdmnt/B2DOK.TXT" ;;
		esac
		run_boot $SH
		check "$kind: rejected" "$T/out" "B2DOK.TXT rejected"
		check_not "$kind: no success verdict" "$T/out" "android-ok"
		[ "$(val "$R/fails")" != 0 ] && ok "$kind: fails not set to 0 ($(val "$R/fails"))" || bad "$kind: fails=0"
		[ ! -f "$T/sdmnt/B2DOK.TXT" ] && ok "$kind: marker deleted" || bad "$kind: marker left"
		teardown
	done

	fi
	if want S17; then
	echo "== $SH S17: B2DNEXT.TXT - bbos is accepted; android only once, when the token of the previous attempt matches"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "default=bbos" >> "$R/settings"
	echo "android" > "$T/sdmnt/B2DNEXT.TXT"
	run_boot $SH
	check "android without a token refused" "$T/out" "B2DNEXT.TXT=android rejected"
	check "default stays BB10 (timeout -> bbos)" "$T/out" "choice: bbos (how=timeout"
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "default=bbos" >> "$R/settings"
	N=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}')
	{ echo "stage=launch"; echo "launch_epoch=1"; echo "nonce=$N"; } > "$R/attempt"
	echo "android n=$N t=$(token next-android "$N")" > "$T/sdmnt/B2DNEXT.TXT"
	run_boot $SH
	check "android with the right token accepted" "$T/out" "card marker B2DNEXT.TXT: android"
	check_not "nonce removed from attempt.prev (no replay)" "$R/attempt.prev" "nonce="
	teardown
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	{ echo "stage=launch"; echo "launch_epoch=1"; echo "nonce=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}')"; } > "$R/attempt"
	run_boot $SH
	check_not "nonce removed after this boot even without a marker" "$R/attempt.prev" "nonce="
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "bbos" > "$T/sdmnt/B2DNEXT.TXT"
	run_boot $SH
	check "bbos marker -> BB10" "$R/last" "B2DNEXT.TXT=bbos"
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S52; then
	echo "== $SH S52: the success marker written by Android's helper (q20-boot.sh boot-ok) -> accepted with the phone's key, rejected with another key"
	for kind in samekey otherkey; do
		setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
		armed_once_tested
		run_boot $SH
		check "$kind: launch" "$S/calls" "LAUNCHED"
		N=$(awk -F= '$1 == "nonce" { print $2 }' "$R/attempt")
		check "$kind: attempt marker on the card" "$T/sdmnt/B2DTRY.TXT" "b2dtry v1 n=$N"
		if [ $kind = samekey ]; then cp "$R/marker.key" "$T/akey"; else head -c 32 /dev/urandom | sha256sum | awk '{print $1}' > "$T/akey"; fi
		android_boot_ok "$T/akey"
		check "$kind: Android's helper wrote the marker" "$T/android/props" "vendor.q20.boot_ok=written"
		eqv "$kind: the helper printed nothing" "" "$(val "$T/android/out")"
		check "$kind: B2DOK.TXT on the card for this nonce" "$T/sdmnt/B2DOK.TXT" "^b2dok v1 n=$N t=[0-9a-f]\{64\}\$"
		check_not "$kind: the key is not in Android's kernel log line" "$T/android/kmsg" "$(cat "$T/akey")"
		[ "$(ls "$T/sdmnt" | sort | tr '\n' ' ')" = "B2DOK.TXT B2DTRY.TXT " ] && ok "$kind: nothing else on the card" || bad "$kind: card holds $(ls "$T/sdmnt" | tr '\n' ' ')"
		RESP_CHOICE=bbos; : > "$S/calls"; : > "$T/mock/req"
		run_boot $SH
		if [ $kind = samekey ]; then
			check "samekey: success verdict" "$T/out" "android-ok (card marker, token verified)"
			eqv "samekey: fails=0" 0 "$(val "$R/fails")"
			check_not "samekey: automatic start not stopped" "$T/mock/req" "won't start on its own"
		else
			check "otherkey: rejected" "$T/out" "card B2DOK.TXT rejected: token does not match"
			check_not "otherkey: no success verdict" "$T/out" "android-ok"
			eqv "otherkey: fails kept (1)" 1 "$(val "$R/fails")"
		fi
		[ ! -f "$T/sdmnt/B2DOK.TXT" ] && [ ! -f "$T/sdmnt/B2DTRY.TXT" ] && ok "$kind: both markers deleted" || bad "$kind: a marker is left"
		teardown
	done
	echo "== $SH S52b: Android's helper without an attempt marker (a rehearsal writes none) -> nothing on the card"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	android_boot_ok "$R/marker.key"
	check "nothing to answer" "$T/android/props" "vendor.q20.boot_ok=no-attempt"
	[ -z "$(ls "$T/sdmnt")" ] && ok "card empty" || bad "card holds $(ls "$T/sdmnt" | tr '\n' ' ')"
	teardown

	fi
	if want S53; then
	echo "== $SH S53: three power-on starts in a row with nothing pressed (auto=1, armed=1), each confirmed by Android's helper -> each goes by itself; then Volume Down held -> BB10"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	b=1
	while [ $b -le 3 ]; do
		next_power_on "boot53-$b"
		run_boot $SH
		[ $b -gt 1 ] && check "start $b: the start before it is confirmed" "$T/out" "android-ok (card marker, token verified)"
		check "start $b: Android after the countdown, nothing pressed" "$T/out" "choice: android (how=timeout"
		check_not "start $b: automatic start not stopped" "$T/mock/req" "won't start on its own"
		check "start $b: launch" "$S/calls" "LAUNCHED"
		eqv "start $b: fails=1 until Android confirms" 1 "$(val "$R/fails")"
		android_boot_ok "$R/marker.key"
		check "start $b: Android's helper wrote the marker" "$T/android/props" "vendor.q20.boot_ok=written"
		# Android runs for an hour, then the phone is restarted
		echo $(($(cat "$S/epoch") + 3600)) > "$S/epoch"
		b=$((b + 1))
	done
	{ echo "@status"; echo "bid_minus::b_down"; } > "$T/pps/buttons"
	next_power_on boot53-4
	run_boot $SH
	check "fourth power-on: the third start is confirmed" "$T/out" "android-ok (card marker, token verified)"
	eqv "fourth power-on: fails=0" 0 "$(val "$R/fails")"
	check "fourth power-on: Volume Down held -> BB10" "$R/last" "skip key"
	check_not "fourth power-on: chooser not shown" "$T/mock/req" "chooser_choice"
	check_not "fourth power-on: no launch" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S53b: the same power-ons without an answer from Android -> two starts, the third power-on only asks and stays on BB10"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	b=1
	while [ $b -le 3 ]; do
		next_power_on "boot53b-$b"
		run_boot $SH
		if [ $b -le 2 ]; then
			check "start $b: Android after the countdown" "$T/out" "choice: android (how=timeout"
			check "start $b: launch" "$S/calls" "LAUNCHED"
			eqv "start $b: fails=$b" $b "$(val "$R/fails")"
		else
			check "third power-on: the start before it is unconfirmed" "$T/out" "unconfirmed (3600 s after launch, no success marker)"
			check "third power-on: automatic start stopped" "$T/mock/req" "the last 2 Android attempts were not confirmed"
			check "third power-on: the question times out -> BB10" "$T/out" "choice: bbos (how=timeout"
			check_not "third power-on: no launch" "$S/calls" "LAUNCHED"
			eqv "third power-on: fails kept (2)" 2 "$(val "$R/fails")"
		fi
		echo $(($(cat "$S/epoch") + 3600)) > "$S/epoch"
		b=$((b + 1))
	done
	teardown

	fi
	if want S18; then
	echo "== $SH S18: locked and not unlocked within unlock_wait_s -> BB10 without the chooser"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	navst passwordLocked
	run_boot $SH
	check "waiting for the unlock" "$T/out" "locked (passwordLocked): waiting"
	check "result: still locked" "$R/last" "still locked after 60 s"
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S19; then
	echo "== $SH S19: locked, then unlocked -> the normal flow afterwards (automatic start)"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	navst screenLocked; echo "unlock_wait_s=900" >> "$R/settings"
	( /bin/sleep 0.4; navst notLocked ) &
	run_boot $SH
	check "unlocked after the wait" "$T/out" "-> notLocked"
	check "chooser (automatic)" "$T/mock/req" "Starting Android (LineageOS) in"
	teardown

	fi
	if want S20; then
	echo "== $SH S20: lock state unknown -> no automatic start (only asks, timeout -> BB10)"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	navst
	run_boot $SH
	check "unknown" "$T/out" "lock state: unknown"
	check "reason for no automatic start" "$T/mock/req" "the lock state is unknown"
	check "title of the question" "$T/mock/req" '"titleText":"Start Android?"'
	check "timeout -> bbos" "$T/out" "choice: bbos (how=timeout"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	fi
	if want S54; then
	echo "== $SH S54: default=ask (a value no longer accepted) with auto=1 -> BB10 is the default, no automatic start (only asks, timeout -> BB10)"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "default=ask" >> "$R/settings"
	run_boot $SH
	check "auto=1 in the file" "$R/settings" "^auto=1$"
	check "value rejected" "$T/out" "config: rejected values (defaults used): default=ask"
	check "safe side said" "$T/out" "config: default= is not android or bbos: BB10 is the default and automatic start is off"
	check "values in effect" "$T/out" "config: default=bbos auto=0 "
	check "reason for no automatic start" "$T/mock/req" "the default in the settings file is not valid"
	check "title of the question" "$T/mock/req" '"titleText":"Start Android?"'
	check "timeout -> bbos" "$T/out" "choice: bbos (how=timeout"
	check_not "not android" "$T/out" "choice: android"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown
	setup
	echo "default=ask" >> "$R/settings"
	CMD=status TMO=10 run_boot $SH
	check "status: values in effect" "$T/out" "config: default=bbos auto=0 "
	teardown

	fi
	if want S21; then
	echo "== $SH S21: locked during the countdown -> does not go automatically"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none RESP_LOCK_ON_CHOICE=1
	run_boot $SH
	check "bbos because locked" "$T/out" "choice: bbos (how=locked(screenLocked)"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	RESP_LOCK_ON_CHOICE=0
	teardown

	fi
	if want S22; then
	echo "== $SH S22: bundle changed after the preflight -> stopped by the recheck before check / changed after the dry run -> stopped by the recheck before the launch"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	: > "$S/tamper_info"
	run_boot $SH
	check "stopped before check" "$T/out" "ANDROID-ABORT: kernel bundle changed: bundle sha256"
	check_not "check not called" "$S/calls" "handoff-loader --check"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"; : > "$S/tamper_dry"
	run_boot $SH
	check "stopped before the launch" "$T/out" "ANDROID-ABORT: kernel bundle changed: bundle sha256"
	check_not "no launch" "$S/calls" "LAUNCHED"
	check "watchdog restored" "$S/calls" "watchdog -e 4"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S23; then
	echo "== $SH S23: state folder not root-only (0777) -> nothing is done"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	chmod 777 "$R"
	run_boot $SH
	check "security check failed" "$T/out" "security check failed"
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S24; then
	echo "== $SH S24: run folder writable by others (0777) -> stops without exporting"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	chmod 777 "$T/rundir"
	run_boot $SH
	check "stopped because of the run folder permissions" "$T/out" "ANDROID-ABORT: handoff folder"
	check_not "no export" "$S/calls" "tzwdt-state export"
	teardown

	fi
	if want S25; then
	echo "== $SH S25: tool sha256 mismatch / sha256-file cksum mismatch -> preflight fails"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "# x" >> "$T/addon/data/pmem-object"
	run_boot $SH
	check "tool sha256" "$R/last" "pmem-object sha256"
	check "notice dialog" "$T/mock/req" "id::chooser_info"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "# x" >> "$T/addon/data/sha256-file"
	run_boot $SH
	check "sha256-file cksum" "$R/last" "sha256-file cksum"
	teardown

	fi
	if want S4; then
	echo "== $SH S4: boot with Volume Down held -> skipped"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "@status"; echo "bid_minus::b_down"; } > "$T/pps/buttons"
	run_boot $SH
	check "skipped" "$R/last" "skip key"
	check_not "chooser not shown" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S5; then
	echo "== $SH S5: Cancel button of the progress window during the wait"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=cancel
	echo "40 UNVERIFIED" > "$S/bide_plan"; echo "478 MATCH" >> "$S/bide_plan"
	run_boot $SH
	check "stopped by cancel" "$T/out" "ANDROID-ABORT: cancelled (button)"
	check "progress window text" "$T/mock/req" "Preparing Android... about"
	check "progress window buttons Cancel/Hide, Hide highlighted" "$T/mock/req" '"label":"Hide","enabled":true,"context":"hide","visible":true}],"defaultButtonIndex":1'
	check "notice title" "$T/mock/req" '"titleText":"Stayed on BB10"'
	eqv "fails restored" 0 "$(val "$R/fails")"
	check_not "watchdog not touched" "$S/calls" "watchdog -d"
	check_not "no export" "$S/calls" "tzwdt-state export"
	teardown

	fi
	if want S6; then
	echo "== $SH S6: no card -> BB10 without the chooser"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	rm -f "$T/sd0"
	run_boot $SH
	check "no card" "$R/last" "SD card not found"
	check "toast: cause + BB10" "$T/mock/req" "The Android SD card was not found. Staying on BB10."
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S7; then
	echo "== $SH S7: bundle sha256 mismatch -> notice"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "x" >> "$R/boot.bundle"
	run_boot $SH
	check "bundle mismatch" "$R/last" "bundle sha256"
	check "notice: cause of the bundle failure and what to do" "$T/mock/req" "The Android kernel bundle failed its check."
	check "notice dialog" "$T/mock/req" "id::chooser_info"
	teardown

	fi
	if want S8; then
	echo "== $SH S8: 2 unconfirmed attempts in a row -> automatic start stopped (the Android button still works)"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 2 > "$R/fails"
	run_boot $SH
	check "automatic start stopped" "$T/mock/req" "the last 2 Android attempts were not confirmed"
	check "explicit Android" "$T/out" "choice: android (how=button"
	eqv "fails restored after the rehearsal (2)" 2 "$(val "$R/fails")"
	teardown

	fi
	if want S9; then
	echo "== $SH S9: chooser closed with the back key (update answers not found) -> BB10"
	setup; RESP_CHOICE=back RESP_CHK=false RESP_WAIT=none
	run_boot $SH
	check "closed -> bbos" "$T/out" "choice: bbos (how=closed"
	teardown

	fi
	if want S10; then
	echo "== $SH S10: the dry run reports CPU1-NOT-IN-STUB once -> passes on the retry"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "3 HANDOFF-ABORTED-CPU1-NOT-IN-STUB" > "$S/dry_plan"; echo "0 HANDOFF-DRY-OK" >> "$S/dry_plan"
	run_boot $SH
	eqv "two dry runs" 2 "$(grep -c 'handoff-loader --dry handoff' "$S/calls")"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	teardown

	fi
	if want S11; then
	echo "== $SH S11: panel off (0x0) -> stops when tz_cycles=1, watchdog not touched"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 0x00000000 > "$S/panel"; echo "tz_cycles=1" >> "$R/settings"
	run_boot $SH
	check "stopped because of the panel" "$T/out" "ANDROID-ABORT: the screen did not turn on"
	check "notice: one line of cause + one line of what to do" "$T/mock/req" "The screen turned off before the switch.*Keep the screen on and try again."
	check_not "no watchdog -d" "$S/calls" "watchdog -d"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S12; then
	echo "== $SH S12: armed=1, launch refused (REFUSED-TZ-LEFT), tz_cycles=1 -> stopped, watchdog restored"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "armed=1"; echo "tz_cycles=1"; } >> "$R/settings"
	echo "REFUSED-TZ-LEFT" > "$S/launch_refuse"
	run_boot $SH
	check "launch attempted" "$S/calls" "LAUNCHED"
	check "stopped by the refusal" "$T/out" "ANDROID-ABORT: loader refused"
	order "launch -> watchdog -e" "$S/calls" "LAUNCHED" "watchdog -e 4"
	eqv "fails restored" 0 "$(val "$R/fails")"
	[ ! -f "$R/attempt" ] && ok "attempt deleted" || bad "attempt left"
	teardown

	fi
	if want S57; then
	echo "== $SH S57: armed=1, the launch comes back with CPU1-NOT-PARKED once -> launched again in the same window -> gone"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	{ echo "HANDOFF-ABORTED-CPU1-NOT-PARKED"; echo "GO"; } > "$S/launch_plan"
	run_boot $SH
	eqv "two launches" 2 "$(grep -c '^LAUNCHED' "$S/calls")"
	check "the first launch is announced as attempt 1 of 3" "$T/out" "(attempt 1 of at most 3)"
	check "the retry is announced with the time left" "$T/out" "LAUNCH-RETRY 1 of 2: CPU1 did not park in time and nothing was switched. 46[0-9] s are left"
	check "the second launch is announced as attempt 2 of 3" "$T/out" "(attempt 2 of at most 3)"
	eqv "one export: the same watchdog window" 1 "$(grep -c 'tzwdt-state export' "$S/calls")"
	eqv "one dry run" 1 "$(grep -c 'handoff-loader --dry handoff' "$S/calls")"
	eqv "the sha256 recheck ran before each launch" 2 "$(grep -c 'recheck OK(launch)' "$T/out")"
	eqv "the watchdog was paused before each launch" 2 "$(grep -c 'watchdog -d 4' "$S/calls")"
	eqv "and restored once, after the launch that came back" 1 "$(grep -c 'watchdog -e 4' "$S/calls")"
	eqv "the card marker was written before each launch" 2 "$(grep -c 'card: wrote B2DTRY.TXT' "$T/out")"
	order "came back -> watchdog restored -> thread list -> paused again -> second launch" "$S/calls" "watchdog -e 4" "^pidin$"
	[ "$(grep -n '^LAUNCHED' "$S/calls" | tail -1 | cut -d: -f1)" -gt "$(grep -n 'watchdog -d 4' "$S/calls" | tail -1 | cut -d: -f1)" ] && ok "the second launch came after the second watchdog pause" || bad "order of the second pause and the second launch"
	eqv "one thread list" 1 "$(grep -c '^pidin$' "$S/calls")"
	check "thread list saved" "$R/pidin-not-parked.txt" "procnto"
	eqv "fails=1: the two launches are one attempt" 1 "$(val "$R/fails")"
	check "attempt stage=launch" "$R/attempt" "^stage=launch"
	check "attempt: fails_before=0" "$R/attempt" "^fails_before=0"
	N57=$(awk -F= '$1 == "nonce" { print $2 }' "$R/attempt")
	check "the card marker has the attempt's one nonce" "$T/sdmnt/B2DTRY.TXT" "b2dtry v1 n=$N57"
	eqv "one line in the card marker" 1 "$(wc -l < "$T/sdmnt/B2DTRY.TXT" | awk '{print $1}')"
	check "history: the retry" "$R/history" "launch-retry 1 of 2 left_s=46[0-9]"
	eqv "history: two launch lines" 2 "$(grep -c ' launch bundle=' "$R/history")"
	echo "== $SH S57b: next boot with Android's success marker for that nonce -> fails 0"
	echo "b2dok v1 n=$N57 t=$(token ok "$N57")" > "$T/sdmnt/B2DOK.TXT"
	next_power_on boot2; RESP_CHOICE=bbos
	run_boot $SH
	check "success verdict (token)" "$T/out" "android-ok (card marker, token verified)"
	eqv "fails=0" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S58; then
	echo "== $SH S58: the launch comes back with CPU1-NOT-PARKED every time -> two more launches, then stopped; fails restored"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	echo "HANDOFF-ABORTED-CPU1-NOT-PARKED" > "$S/launch_plan"
	run_boot $SH
	eqv "three launches" 3 "$(grep -c '^LAUNCHED' "$S/calls")"
	check "second retry announced" "$T/out" "LAUNCH-RETRY 2 of 2"
	check_not "no third retry" "$T/out" "LAUNCH-RETRY 3"
	check "why it stopped" "$T/out" "no further launch: CPU1 not parked in 3 launches"
	check "stopped with the loader's result" "$T/out" "ANDROID-ABORT: loader refused or failed: rc=3 LOADER RESULT rc=3 HANDOFF-ABORTED-CPU1-NOT-PARKED"
	check "notice: nothing was switched" "$T/mock/req" "The second processor core was not ready in time. Nothing was switched."
	eqv "the sha256 recheck ran before each launch" 3 "$(grep -c 'recheck OK(launch)' "$T/out")"
	eqv "watchdog paused three times" 3 "$(grep -c 'watchdog -d 4' "$S/calls")"
	eqv "and restored three times" 3 "$(grep -c 'watchdog -e 4' "$S/calls")"
	eqv "three thread lists (one file, overwritten)" 3 "$(grep -c '^pidin$' "$S/calls")"
	eqv "one export" 1 "$(grep -c 'tzwdt-state export' "$S/calls")"
	eqv "fails restored (0): a back-out that changed nothing is no failed attempt" 0 "$(val "$R/fails")"
	[ ! -f "$R/attempt" ] && ok "attempt deleted" || bad "attempt left"
	check "watchdog on at the end" "$S/wd" "on"
	teardown
	echo "== $SH S58b: launch_retries=0 -> stopped after the first launch, as before"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo "launch_retries=0" >> "$R/settings"
	echo "HANDOFF-ABORTED-CPU1-NOT-PARKED" > "$S/launch_plan"
	run_boot $SH
	eqv "one launch" 1 "$(grep -c '^LAUNCHED' "$S/calls")"
	check_not "no retry" "$T/out" "LAUNCH-RETRY"
	check "stopped" "$T/out" "ANDROID-ABORT: loader refused or failed"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S59; then
	echo "== $SH S59: CPU1-NOT-PARKED with too little of the watchdog window left -> no second launch"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	echo "HANDOFF-ABORTED-CPU1-NOT-PARKED" > "$S/launch_plan"; echo 427000 > "$S/launch_left_ms"
	run_boot $SH
	eqv "one launch" 1 "$(grep -c '^LAUNCHED' "$S/calls")"
	check_not "no retry" "$T/out" "LAUNCH-RETRY"
	check "why: the time left against what a launch needs" "$T/out" "no further launch: CPU1 not parked, and 42[0-3] s are left of the watchdog window (another launch needs 425)"
	check "stopped with the loader's result" "$T/out" "ANDROID-ABORT: loader refused or failed: rc=3 LOADER RESULT rc=3 HANDOFF-ABORTED-CPU1-NOT-PARKED"
	check "thread list saved all the same" "$R/pidin-not-parked.txt" "procnto"
	eqv "fails restored" 0 "$(val "$R/fails")"
	[ ! -f "$R/attempt" ] && ok "attempt deleted" || bad "attempt left"
	teardown
	echo "== $SH S59b: the loader's output has no time left (no last look line) -> no second launch"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	echo "HANDOFF-ABORTED-CPU1-NOT-PARKED" > "$S/launch_refuse"
	run_boot $SH
	eqv "one launch" 1 "$(grep -c '^LAUNCHED' "$S/calls")"
	check "why: unknown" "$T/out" "an unknown number of s are left"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S60; then
	echo "== $SH S60: only CPU1-NOT-PARKED is retried: another back-out (CPU1-NOT-IN-STUB) stops at once; a retry refused for the time left goes the way of a first launch"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested
	echo "HANDOFF-ABORTED-CPU1-NOT-IN-STUB" > "$S/launch_plan"
	run_boot $SH
	eqv "one launch" 1 "$(grep -c '^LAUNCHED' "$S/calls")"
	check_not "no retry" "$T/out" "LAUNCH-RETRY"
	check_not "no thread list" "$S/calls" "^pidin$"
	check "stopped" "$T/out" "ANDROID-ABORT: loader refused or failed: rc=3 LOADER RESULT rc=3 HANDOFF-ABORTED-CPU1-NOT-IN-STUB"
	eqv "fails restored" 0 "$(val "$R/fails")"
	teardown
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo "tz_cycles=1" >> "$R/settings"
	{ echo "HANDOFF-ABORTED-CPU1-NOT-PARKED"; echo "REFUSED-TZ-LEFT"; } > "$S/launch_plan"
	run_boot $SH
	eqv "two launches" 2 "$(grep -c '^LAUNCHED' "$S/calls")"
	check "the loader's refusal of the second stops it (tz_cycles=1)" "$T/out" "ANDROID-ABORT: loader refused: LOADER RESULT rc=3 REFUSED-TZ-LEFT"
	eqv "fails restored" 0 "$(val "$R/fails")"
	check "watchdog on at the end" "$S/wd" "on"
	teardown
	echo "== $SH S60b: loader_prio=20 -> --prio 20 on the dry run and on the launch; without the key neither has it"
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo "loader_prio=20" >> "$R/settings"
	run_boot $SH
	check "dry run with --prio 20" "$S/calls" "handoff-loader --dry handoff .*--min-left-s 0 --prio 20$"
	check "launch with --prio 20" "$S/calls" "^handoff-loader handoff .*--min-left-s 420 --prio 20$"
	teardown
	setup; long_card; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo "loader_prio=5" >> "$R/settings"
	run_boot $SH
	check "a level outside 11..20 is rejected" "$T/out" "config: rejected values (defaults used): loader_prio=5"
	check_not "no --prio without an accepted level" "$S/calls" "--prio"
	check "launch as before" "$S/calls" "^handoff-loader handoff .*--min-left-s 420$"
	teardown

	fi
	if want S13; then
	echo "== $SH S13: export conditions not met after the pet (UNVERIFIED) -> waits for the next pet and tries again"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "20 UNVERIFIED"; echo "478 MATCH"; echo "470 MATCH"; echo "478 MATCH"; } > "$S/bide_plan"
	{ echo "477 UNVERIFIED"; echo "476 MATCH"; } > "$S/export_plan"
	run_boot $SH
	eqv "two exports" 2 "$(grep -c 'tzwdt-state export' "$S/calls")"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	teardown
	echo "== $SH S13b: the status says MATCH with time left, the export after it does not -> status again, the next pet, export at it"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "478 MATCH"; echo "470 MATCH"; } > "$S/bide_plan"
	{ echo "477 UNVERIFIED"; echo "476 MATCH"; } > "$S/export_plan"
	run_boot $SH
	check "said that the export after the status failed" "$T/out" "export conditions not met"
	eqv "two statuses: before the export, after it" 2 "$(grep -c 'tzwdt-state status' "$S/calls")"
	eqv "two exports: after the status, at the next pet" 2 "$(grep -c 'tzwdt-state export' "$S/calls")"
	eqv "one wait" 1 "$(grep -c 'waiting .* for the next stock watchdog pet' "$T/out")"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	teardown

	fi
	if want S14; then
	echo "== $SH S14: cancel file during the wait (sh boot-chooser.sh cancel)"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "200 UNVERIFIED" > "$S/bide_plan"
	( /bin/sleep 3; : > "$R/cancel" ) &
	run_boot $SH
	check "stopped by the cancel file" "$T/out" "ANDROID-ABORT: cancelled (cancel-file)"
	teardown

	fi
	if want S15; then
	echo "== $SH S15: go (by hand, without the chooser) armed=0"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=go run_boot $SH
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	eqv "fails 0" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S26; then
	echo "== $SH S26: boot_dialog=0 -> BB10 without the chooser"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "boot_dialog=0" >> "$R/settings"
	run_boot $SH
	check "does not ask" "$R/last" "no chooser at boot"
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S55; then
	echo "== $SH S55: boot with the settings of a new installation (boot_dialog=0 is the default) -> BB10, no dialog, nothing started"
	setup; RESP_CHOICE=android RESP_CHK=true RESP_WAIT=none
	as_installed
	TMO=20 run_boot $SH
	check "config line says boot_dialog=0" "$T/out" "config: default=android auto=0 boot_dialog=0 "
	no_android_at_boot
	[ ! -f "$R/fails" ] && ok "no failure count written" || bad "a failure count was written: $(val "$R/fails")"
	check "settings not rewritten" "$R/settings" "^boot_dialog=0$"
	teardown

	echo "== $SH S55b: a settings file without the key, with auto=1 default=android armed=1 countdown=3 -> the built-in default is 0: BB10, nothing started"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "default=android"; echo "auto=1"; echo "armed=1"; echo "countdown=3"; echo "boot_app=1"; echo "settle_s=0"; } > "$R/settings"; chmod 600 "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	TMO=20 run_boot $SH
	check "config line says boot_dialog=0" "$T/out" "config: default=android auto=1 boot_dialog=0 "
	no_android_at_boot
	check_not "no launch" "$S/calls" "LAUNCHED"
	teardown

	echo "== $SH S55c: no settings file at all -> the same"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	rm -f "$R/settings"
	TMO=60 run_boot $SH
	no_android_at_boot
	teardown

	echo "== $SH S55d: boot_dialog=0 with auto=1, armed=1 and a valid B2DNEXT.TXT=android from the previous attempt -> still BB10; the marker is used up"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	as_installed; { echo "auto=1"; echo "armed=1"; } >> "$R/settings"
	N=$(head -c 32 /dev/urandom | sha256sum | awk '{print $1}')
	{ echo "stage=launch"; echo "launch_epoch=1"; echo "fails_before=0"; echo "nonce=$N"; } > "$R/attempt"
	echo 1 > "$R/fails"
	echo "b2dok v1 n=$N t=$(token ok "$N")" > "$T/sdmnt/B2DOK.TXT"
	echo "android n=$N t=$(token next-android "$N")" > "$T/sdmnt/B2DNEXT.TXT"
	TMO=20 run_boot $SH
	check "the previous attempt still gets its verdict (success marker accepted)" "$T/out" "previous attempt: android-ok"
	eqv "fails back to 0" 0 "$(val "$R/fails")"
	check "the marker was valid" "$T/out" "card marker B2DNEXT.TXT: android"
	[ ! -f "$T/sdmnt/B2DNEXT.TXT" ] && [ ! -f "$T/sdmnt/B2DOK.TXT" ] && ok "both markers deleted" || bad "a marker was left on the card"
	check_not "nonce removed from attempt.prev (no replay)" "$R/attempt.prev" "nonce="
	check "result: BB10, no chooser" "$R/last" "bbos: no chooser at boot (boot_dialog=0)"
	[ ! -s "$T/mock/req" ] && ok "nothing sent to the dialog service" || bad "something was sent to the dialog service"
	check_not "no loader step" "$S/calls" "handoff-loader"
	check_not "no launch" "$S/calls" "LAUNCHED"
	[ ! -f "$R/attempt" ] && ok "no new attempt record" || bad "a new attempt record was written"
	teardown

	echo "== $SH S55e: boot_dialog=0 with the skip key held, the phone locked, no card -> the same quiet BB10 boot (none of them is looked at)"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	as_installed
	{ echo "@status"; echo "bid_minus::b_down"; echo "bid_plus::b_up"; } > "$T/pps/buttons"
	navst passwordLocked; rm -f "$T/sd0"
	TMO=20 run_boot $SH
	no_android_at_boot
	check_not "the skip key is not read" "$T/out" "skip key"
	check_not "no wait for the unlock" "$T/out" "waiting up to"
	teardown

	echo "== $SH S55f: set boot_dialog (root shell): 1 and 0 are accepted, anything else falls back to 0; the app may set both"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	as_installed
	CMD=set ARGS="boot_dialog 1" run_boot $SH
	check "set boot_dialog 1 in effect" "$T/out" "set boot_dialog=1 -> values in effect after validation: default=android auto=0 boot_dialog=1 "
	check "written" "$R/settings" "^boot_dialog=1$"
	check_not "the old line is gone" "$R/settings" "^boot_dialog=0$"
	CMD=set ARGS="boot_dialog 0" run_boot $SH
	check "set boot_dialog 0 in effect" "$T/out" "set boot_dialog=0 -> values in effect after validation: default=android auto=0 boot_dialog=0 "
	check "written" "$R/settings" "^boot_dialog=0$"
	CMD=set ARGS="boot_dialog yes" run_boot $SH
	check "a value that is not 0 or 1 is rejected" "$T/out" "config: rejected values (defaults used): boot_dialog=yes"
	check "and the default 0 is in effect" "$T/out" "boot_dialog=0 countdown"
	ARGS=
	teardown

	echo "== $SH S56: boot_dialog=0, after the quiet boot: Start Android in the app (go request, app in front) -> the full rehearsal runs"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	as_installed
	TMO=20 run_boot $SH
	no_android_at_boot
	: > "$S/calls"
	hb_start
	req_arg_later 0.3 hello 5601 ""
	req_arg_later 0.7 go 5602 ""
	stop_serve_later 1.6
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "armed=0: rehearsal finished"
	hb_stop
	check "the app is told that there is no chooser at boot" "$T/ch/status" "cfg::default=android;auto=0;countdown=10;skip=bid_minus;boot=0;armed=0;confirm=app"
	check "go app started detached" "$T/out" "starting detached go app"
	check "go(app) started" "$R/boot.log" "==== boot-chooser go(app)"
	check "rehearsal finished" "$R/boot.log" "armed=0: rehearsal finished"
	eqv "final flow" done "$(st_last flow)"
	eqv "result ok" ok "$(st_last result)"
	check_not "no chooser dialog" "$T/mock/req" "chooser_choice"
	eqv "fails 0" 0 "$(val "$R/fails")"
	teardown

	echo "== $SH S56b: boot_dialog=0 and armed=1: Start Android in the app -> launch; at the next boot, with the success marker, BB10 stays and the count is 0"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	as_installed; armed_once_tested
	hb_start
	req_arg_later 0.3 hello 5611 ""
	req_arg_later 0.7 go 5612 ""
	stop_serve_later 1.6
	CMD=serve TMO=30 run_boot $SH
	n=0; while [ $n -lt 600 ] && ! grep -q "LAUNCHED" "$S/calls" 2>/dev/null; do /bin/sleep 0.1; n=$((n + 1)); done
	/bin/sleep 0.5
	hb_stop
	check "launched from the app" "$S/calls" "LAUNCHED"
	eqv "the attempt is counted" 1 "$(val "$R/fails")"
	check "attempt at the launch stage" "$R/attempt" "^stage=launch$"
	check "attempt marker on the card" "$T/sdmnt/B2DTRY.TXT" "^b2dtry v1 n="
	rm -f "$R/disable" "$R/run.pid" "$R/serve.pid"
	android_boot_ok "$R/marker.key"
	next_power_on boot2
	TMO=20 run_boot $SH
	check "success marker accepted at the next BB10 boot" "$T/out" "previous attempt: android-ok"
	eqv "fails 0" 0 "$(val "$R/fails")"
	check "result: BB10, no chooser" "$R/last" "bbos: no chooser at boot (boot_dialog=0)"
	[ ! -s "$T/mock/req" ] && ok "nothing sent to the dialog service" || bad "something was sent to the dialog service"
	check_not "Android is not started again" "$S/calls" "handoff-loader"
	teardown

	fi
	if want S30; then
	echo "== $SH S30: serve drops requests it does not accept (unknown verb, nonce format, stale request)"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	E=$(cat "$S/epoch")
	req_later 0.2 shell "1.$E"
	req_later 0.5 refresh "abc"
	req_later 0.8 refresh "1.$((E - 5))"
	stop_serve_later 1.5
	CMD=serve TMO=20 run_boot $SH
	check "unknown verb dropped" "$T/out" "dropped an unknown request"
	check "malformed nonce dropped" "$T/out" "dropped a request with a malformed nonce"
	check "stale request dropped" "$T/out" "stale request (1.$((E - 5)))"
	check_not "none of them is acked" "$T/ch/status.log" "ack::"
	teardown

	fi
	if want S33; then
	echo "== $SH S33: disable -> trust list reduced, enable -> restored"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	printf 'boot-chooser.sh\nsha256-file\nhandoff-loader\npmem-object\ntzwdt-state\nphysmem-read\n' > "$T/addon/data/trusted"
	CMD=disable run_boot $SH
	eqv "after disable, trusted holds only boot-chooser.sh" "boot-chooser.sh" "$(cat "$T/addon/data/trusted")"
	[ -f "$R/disable" ] && ok "state/disable" || bad "no state/disable"
	CMD=enable run_boot $SH
	eqv "after enable, trusted has 6 lines" 6 "$(wc -l < "$T/addon/data/trusted" | awk '{print $1}')"
	[ ! -f "$R/disable" ] && ok "disable deleted" || bad "disable left"
	teardown

	fi
	if want S34; then
	echo "== $SH S35: the chooser cannot be shown -> BB10 even with automatic start"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	: > "$T/mock/noshow"
	run_boot $SH
	check "no dialog -> bbos" "$T/out" "choice: bbos (how=no-dialog"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	echo "== $SH S36: parent of the run folder writable by anyone without the sticky bit -> no export / with the sticky bit it passes"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	chmod 777 "$T"
	run_boot $SH
	check "stopped for the missing sticky bit" "$T/out" "without the sticky bit"
	check "notice: chmod +t advice" "$T/mock/req" "As root, run: chmod +t /var/rootdata"
	check_not "no export" "$S/calls" "tzwdt-state export"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	chmod 1777 "$T"
	run_boot $SH
	check "rehearsal finished with the sticky bit" "$T/out" "armed=0: rehearsal finished"
	teardown

	echo "== $SH S37: a value with a leading zero (countdown=08) is not accepted"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "countdown=08" >> "$R/settings"
	run_boot $SH
	check "rejected value" "$T/out" "countdown=08"
	check "countdown 10 s (default)" "$T/mock/req" "in 10 s..."
	teardown

	echo "== $SH S38: app gid differs from the installed record -> serve does not open the channel"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	setkv "$R/app" gid 951
	CMD=serve TMO=10 run_boot $SH
	check "gid mismatch" "$T/out" "installed record 951"
	check_not "serve not started" "$T/out" "==== boot-chooser serve"
	teardown

	echo "== $SH S39: a run.pid from a previous boot (pid reuse) does not block"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "1 Dec_01_00:00:00_KST_2026" > "$R/run.pid"
	run_boot $SH
	check "reaches the chooser" "$T/out" "choice: bbos (how=button"
	check_not "not 'already running'" "$T/out" "already running"
	teardown

	echo "== $SH S34: the installed path (/var/addons/...) does not accept the test hook (BB2DROID_CHOOSER_TEST)"
	setup
	mkdir -p /var/addons/bb2droid/data && cp "$Q" /var/addons/bb2droid/data/boot-chooser.sh
	BB2DROID_CHOOSER_TEST=1 $SH /var/addons/bb2droid/data/boot-chooser.sh status > "$T/out" 2>&1
	check "root check not skipped (refused: Linux has no /proc/<pid>/as)" "$T/out" "not a root shell"
	rm -rf /var/addons
	teardown
	fi
	if want S40; then
	echo "== $SH S40: full-screen app hello -> settings, readiness and last result in status, ack, app.fg / refresh / leftover flow mark cleared"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "t=2026-12-07 00:11:22 boot=boot1 rehearsal-ok bundle=abc" > "$R/last"
	echo "999 switch 1" > "$R/flow.cur"
	req_arg_later 0.3 hello 5001 ""
	req_arg_later 0.8 refresh 5002 ""
	stop_serve_later 1.6
	CMD=serve TMO=20 run_boot $SH
	check "serve started" "$T/out" "==== boot-chooser serve"
	check "hello received" "$T/out" "serve: app hello n=5001."
	check "cfg" "$T/ch/status" "cfg::default=android;auto=1;countdown=8;skip=bid_minus;boot=1;armed=0;confirm=app"
	check "info (ready)" "$T/ch/status" "info::fails=0;maxf=2;card=ok;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=1"
	check "last result in one line" "$T/ch/status" "last::12-07 00:11 rehearsal-ok bundle=abc"
	eqv "the last ack is the refresh" "5002.$(cat "$S/epoch" | cut -c1-3)" "$(st_last ack | cut -c1-8)"
	[ -f "$R/app.fg" ] && ok "app.fg written (the app is in front)" || bad "no app.fg"
	check "a flow that left only its mark is ended" "$T/ch/status" "why::The switch stopped unexpectedly."
	[ ! -f "$R/flow.cur" ] && ok "flow.cur deleted" || bad "flow.cur left"
	check "down when serve ends" "$T/ch/status" "state::down"
	check "serve ended by disable" "$T/out" "serve: disable"
	na=$(LC_ALL=C tr -d '\000-\177' < "$T/ch/status" | wc -c | awk '{print $1}')
	eqv "status is ASCII" 0 "$na"
	teardown

	fi
	if want S40b; then
	echo "== $SH S40b: serve ended by SIGTERM (serve-restart) ends by itself: a shell of BB10 without a trap would send the signal on to its process group"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	( n=0; while [ $n -lt 200 ] && ! grep -q "==== boot-chooser serve" "$T/out" 2>/dev/null; do /bin/sleep 0.05; n=$((n + 1)); done
	  kill "$(awk '{ print $1 }' "$R/serve.pid")"; /bin/sleep 0.2; printf 'req::refresh\nn::0.0\n' > "$T/ch/request" ) &
	CMD=serve TMO=20 run_boot $SH
	check "serve started" "$T/out" "==== boot-chooser serve"
	check "exit status 0, not 143" "$T/out" "rc=0"
	check_not "the request that woke it up is left to the next serve" "$T/out" "serve: app"
	teardown

	fi
	if want S41; then
	echo "== $SH S41: full-screen app set: only the five allowed keys and values, delta (the unchanged req is omitted), bad characters and armed refused, reset"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo 2 > "$R/fails"
	req_arg_later 0.3 set 5101 "default=bbos"
	raw_later 0.6 'n::5102.%s\narg::countdown=20\n'
	req_arg_later 0.9 set 5103 "armed=1"
	req_arg_later 1.2 set 5104 "auto=0;x"
	req_arg_later 1.5 set 5105 "countdown=7"
	req_arg_later 1.8 reset 5106 ""
	stop_serve_later 2.6
	CMD=serve TMO=20 run_boot $SH
	check "default=bbos saved" "$R/settings" "^default=bbos$"
	check "a delta (req omitted) is a set too: countdown=20" "$R/settings" "^countdown=20$"
	check_not "armed=1 refused" "$R/settings" "^armed=1$"
	check "notice for the refused armed" "$T/ch/status" "notice::That setting can't be changed here."
	check "bad characters refused" "$T/out" "arg has characters outside"
	check_not "countdown=7 refused" "$R/settings" "^countdown=7$"
	check "cfg updated" "$T/ch/status" "cfg::default=bbos;auto=1;countdown=20;"
	eqv "reset -> fails 0" 0 "$(val "$R/fails")"
	check "reset notice" "$T/ch/status" "notice::Attempts reset."
	check "info after reset" "$T/ch/status" "info::fails=0;"
	teardown

	fi
	if want S42; then
	echo "== $SH S42: full-screen app go (app in front) -> full go app rehearsal: steps, log and result in status, no progress or final dialog"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	hb_start
	req_arg_later 0.3 hello 5201 ""
	req_arg_later 0.7 go 5202 ""
	stop_serve_later 1.6
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "armed=0: rehearsal finished"
	hb_stop
	check "go app started detached" "$T/out" "starting detached go app"
	check "go(app) started" "$R/boot.log" "==== boot-chooser go(app)"
	check "rehearsal finished" "$R/boot.log" "armed=0: rehearsal finished"
	check "flow started (rehearsal)" "$T/ch/status" "flow::rehearsal"
	eqv "final flow" done "$(st_last flow)"
	eqv "result ok" ok "$(st_last result)"
	eqv "result text" "Rehearsal finished: every step passed." "$(st_last why)"
	st=$(st_last steps)
	case $st in check:done:*,reserve:done:*,verify:done:*,wait:done:*,export:done:*,dry:done:*,wake:done:*,handover:done:*) ok "all eight steps done" ;; *) bad "steps: $st" ;; esac
	echo "$st" | awk -F, '{ for (i = 1; i <= NF; i++) { split($i, f, ":"); if (f[5] !~ /^[0-9][0-9][0-9][0-9][0-9][0-9]$/) bad = 1 } } END { exit bad }' && ok "every step has a start time HHMMSS" || bad "start time format: $st"
	check "seconds left written" "$T/ch/status" "^left::[0-9]"
	check "log: tools verified" "$T/ch/status" "Switch tools verified (sha256, trusted)"
	check "log: waiting for the pet" "$T/ch/status" "Waiting for the TrustZone watchdog pet"
	check "log: rehearsal stop" "$T/ch/status" "Rehearsal: stopped before the handover"
	check "log: lock check" "$T/ch/status" "Phone unlocked, battery 80%"
	check_not "no progress window (app screen)" "$T/mock/req" "id::chooser_wait"
	check_not "no final notice dialog (app screen)" "$T/mock/req" '"titleText":"Rehearsal finished"'
	check "log line: app screen instead of the progress window" "$R/boot.log" "progress shown in the app"
	eqv "fails 0" 0 "$(val "$R/fails")"
	[ ! -f "$R/run.pid" ] && [ ! -f "$R/flow.cur" ] && ok "run.pid and flow.cur deleted" || bad "run.pid or flow.cur left"
	na=$(LC_ALL=C tr -d '\000-\177' < "$T/ch/status" | wc -c | awk '{print $1}')
	eqv "status is ASCII" 0 "$na"
	teardown

	fi
	if want S43; then
	echo "== $SH S43: full-screen app go with an unknown lock state -> fails at the check step, no handoff-loader"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	navst
	hb_start
	req_arg_later 0.3 hello 5301 ""
	req_arg_later 0.7 go 5302 ""
	stop_serve_later 1.8
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "go stopped"
	hb_stop
	check "go stopped (lock unknown)" "$R/boot.log" "lock state is unknown (unknown)"
	eqv "result fail" fail "$(st_last result)"
	eqv "cause" "The phone is locked." "$(st_last why)"
	case $(st_last steps) in check:fail:*) ok "check step failed" ;; *) bad "steps: $(st_last steps)" ;; esac
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	check_not "no failure dialog while the app is in front" "$T/mock/req" "Can't start Android"
	teardown

	fi
	if want S43b; then
	# serve is ended when the flow's "go stopped" is in boot.log (stop_serve_when), not after a fixed delay
	for nc in "absent:SD card not found" "foreign:not the Android SD card (disk signature is not A02Q)"; do
		echo "== $SH S43b: full-screen app go, card ${nc%%:*} -> refused at the check step with the status text, no handoff-loader"
		setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		case $nc in
		absent:*) rm -f "$T/sd0" ;;
		*) printf 'XXXX' | dd of="$T/sd0" bs=1 seek=440 conv=notrunc 2>/dev/null ;;
		esac
		hb_start
		req_arg_later 0.3 hello 5311 ""
		req_arg_later 0.7 go 5312 ""
		stop_serve_when "go stopped"
		CMD=serve TMO=30 run_boot $SH
		wait_flow_end "go stopped"
		hb_stop
		check "hello: card missing, not ready" "$T/ch/status" ";card=missing;.*;ready=0$"
		check "hello: why not ready" "$T/ch/status" "^readywhy::The Android SD card was not found. Insert it.$"
		check "go app started detached" "$T/out" "starting detached go app"
		check "go stopped (card ${nc%%:*})" "$R/boot.log" "go stopped: ${nc#*:}"
		check "result line" "$R/last" "aborted (app): ${nc#*:}"
		eqv "final flow" done "$(st_last flow)"
		eqv "result fail" fail "$(st_last result)"
		eqv "cause" "The Android SD card was not found." "$(st_last why)"
		eqv "what to do" "Insert the Android card and try again." "$(st_last todo)"
		case $(st_last steps) in check:fail:*) ok "check step failed" ;; *) bad "steps: $(st_last steps)" ;; esac
		check "log: stopped" "$T/ch/status" "Stopped: ${nc#*:}"
		check_not "log: card not reported as found" "$T/ch/status" "Android SD card found"
		check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
		check_not "no reservation" "$S/calls" "pmem-object reserve"
		check_not "no export" "$S/calls" "tzwdt-state export"
		check_not "no failure dialog while the app is in front" "$T/mock/req" "Can't start Android"
		[ ! -f "$R/run.pid" ] && [ ! -f "$R/flow.cur" ] && ok "run.pid and flow.cur deleted" || bad "run.pid or flow.cur left"
		teardown
	done

	fi
	if want S44; then
	echo "== $SH S44: full-screen app go, then the app goes to the background (seen bg) -> progress window and final notice as system dialogs"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	plan "chooser_info ok"
	req_arg_later 0.3 hello 5401 ""
	req_arg_later 0.6 seen 5402 "bg"
	req_arg_later 0.9 go 5403 ""
	stop_serve_later 1.8
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "armed=0: rehearsal finished"
	[ ! -f "$R/app.fg" ] && ok "seen bg -> app.fg deleted" || bad "app.fg left"
	check "progress window" "$T/mock/req" "id::chooser_wait"
	check "final notice dialog" "$T/mock/req" '"titleText":"Rehearsal finished"'
	eqv "result ok (on the app screen too)" ok "$(st_last result)"
	teardown

	fi
	if want S45; then
	echo "== $SH S45: full-screen app cancel (while waiting for the pet) -> cancelled, step stop, result cancel"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	hb_start
	req_arg_later 0.3 hello 5501 ""
	req_arg_later 0.6 go 5502 ""
	req_when "for the next stock watchdog pet" cancel 5503 ""
	stop_serve_when "ANDROID-ABORT"
	CMD=serve TMO=40 run_boot $SH
	wait_flow_end "ANDROID-ABORT"
	hb_stop
	check "cancel request received" "$T/out" "serve: the app asked to cancel"
	check "stopped by the cancel" "$R/boot.log" "ANDROID-ABORT: cancelled (cancel-file)"
	eqv "result cancel" cancel "$(st_last result)"
	case $(st_last steps) in *wait:stop:*) ok "wait step stopped" ;; *) bad "steps: $(st_last steps)" ;; esac
	check "cancel notice" "$T/ch/status" "notice::Cancelling. BB10 stays on."
	check_not "no launch" "$S/calls" "LAUNCHED"
	eqv "fails back at 0" 0 "$(val "$R/fails")"
	teardown

	fi
	if want S46; then
	echo "== $SH S46: go_confirm=system -> a system confirmation dialog even after the app's go; cancelling it means no flow"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "go_confirm=system" >> "$R/settings"
	plan "chooser_confirm cancel"
	hb_start
	req_arg_later 0.3 hello 5601 ""
	req_arg_later 0.6 go 5602 ""
	stop_serve_later 1.8
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "not confirmed on the system dialog"
	hb_stop
	check "system confirmation dialog" "$T/mock/req" '"titleText":"Run a rehearsal?"'
	check "confirm=system in cfg" "$T/ch/status" "confirm=system"
	eqv "result cancel" cancel "$(st_last result)"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	fi
	if want S47; then
	echo "== $SH S47: boot choice -> the choice from the app screen (choose android) is accepted / choose without a chooser is refused"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "countdown=120" >> "$R/settings"
	( n=0; while [ $n -lt 1200 ] && [ ! -s "$R/choose.on" ]; do /bin/sleep 0.01; n=$((n + 1)); done
	  echo "android $(cat "$R/choose.on")" > "$R/choice" ) &
	run_boot $SH
	check "choice from the app" "$T/out" "choice: android (how=app"
	check "choice published in status" "$T/ch/status" "^choose::1$"
	check "chauto and chdef" "$T/ch/status" "^chdef::android$"
	eqv "choice ended" 0 "$(st_last choose)"
	[ ! -f "$R/choose.on" ] && ok "choose.on deleted" || bad "choose.on left"
	check "Android flow started (boot)" "$T/ch/status" "Started from boot"
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	req_arg_later 0.3 choose 5701 "android"
	( /bin/sleep 0.6; echo "777.1" > "$R/choose.on" ) &
	req_arg_later 0.9 choose 5702 "bbos"
	stop_serve_later 1.6
	CMD=serve TMO=20 run_boot $SH
	check "no chooser -> refusal notice" "$T/ch/status" "notice::There is no boot choice to make now."
	eqv "with a chooser up, choice is written" "bbos 777.1" "$(val "$R/choice")"
	teardown
	fi
	if want S48; then
	echo "== $SH S48: battery level from the BattMgr object: shown by status, low level stops automatic start and a start from the app, unreadable is said"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=status TMO=20 run_boot $SH
	check "status shows the level" "$T/out" "battery: 80% (min_battery=15)"
	check "status rc 0" "$T/out" "rc=0"
	battery 100
	CMD=status TMO=20 run_boot $SH
	check "status shows 100" "$T/out" "battery: 100% (min_battery=15)"
	CMD=probe TMO=20 run_boot $SH
	check "probe shows the level" "$T/out" "battery StateOfCharge=100"
	rm -f "$T/pps/battery"
	CMD=status TMO=20 run_boot $SH
	check "no object: status says the check is skipped" "$T/out" "battery: unreadable"
	{ echo "@battery"; echo "StateOfCharge::80"; } > "$T/pps/battery"
	CMD=status TMO=20 run_boot $SH
	check "an object without BatteryInfo: unreadable" "$T/out" "battery: unreadable"
	teardown
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	battery 10
	run_boot $SH
	check "low battery: no automatic start, with the reason" "$T/out" "why=battery is at 10%"
	check_not "the level was read" "$T/out" "battery level unreadable"
	teardown
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	rm -f "$T/pps/battery"
	run_boot $SH
	check "no object at boot: said in the log" "$T/out" "battery level unreadable"
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	battery 10
	hb_start
	req_arg_later 0.3 hello 5801 ""
	req_arg_later 0.7 go 5802 ""
	stop_serve_later 1.8
	CMD=serve TMO=30 run_boot $SH
	wait_flow_end "go stopped"
	hb_stop
	check "go from the app stopped (battery)" "$R/boot.log" "battery 10% is below 15%"
	eqv "result fail" fail "$(st_last result)"
	check "readiness names the battery" "$T/ch/status" "Battery is at 10%"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown
	fi
	if want S49; then
	echo "== $SH S49: autostart hook failsafe, hook-confirm: the start count is deleted only after BB10 ran HOOK_OK_S (virtual clock)"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo 2 > "$HC"; echo 3 > "$HC.new"
	CMD=hook-confirm TMO=20 run_boot $SH
	check "rc 0" "$T/out" "rc=0"
	eqv "the clock moved by 600 s before the deletion" 1765000600 "$(val "$S/epoch")"
	[ ! -e "$HC" ] && [ ! -e "$HC.new" ] && ok "count and its temporary file deleted" || bad "the count is left"
	check "said with the reason" "$T/out" "start count deleted: BB10 has run 600 s since the boot chain started"
	check_not "no dialog for it" "$T/mock/req" "msg::show"
	echo "== $SH S49b: no count: nothing to say"
	CMD=hook-confirm TMO=20 run_boot $SH
	check "rc 0" "$T/out" "rc=0"
	check_not "nothing deleted, nothing said" "$T/out" "start count"
	echo "== $SH S49c: a link in place of the count: the link goes, the file it points to stays"
	echo keep > "$T/target"; ln -s "$T/target" "$HC"
	CMD=hook-confirm TMO=20 run_boot $SH
	[ ! -e "$HC" ] && [ ! -L "$HC" ] && ok "link deleted" || bad "link left"
	eqv "target untouched" keep "$(val "$T/target")"
	check "said" "$T/out" "start count deleted: BB10 has run"
	echo "== $SH S49c2: a FIFO in place of the count is deleted without being opened (opening it would block)"
	mkfifo "$HC"
	CMD=hook-confirm TMO=20 run_boot $SH
	check "rc 0 (no hang)" "$T/out" "rc=0"
	[ ! -e "$HC" ] && ok "FIFO deleted" || bad "FIFO left"
	echo "== $SH S49d: state folder not root-only: the security check stops it, the count stays"
	echo 1 > "$HC"; chmod 755 "$R"
	CMD=hook-confirm TMO=20 run_boot $SH
	chmod 700 "$R"
	check "security check named" "$T/out" "hook-confirm: security check failed"
	eqv "count kept" 1 "$(val "$HC")"
	echo "== $SH S49e: status shows the count, reset deletes it"
	CMD=status TMO=20 run_boot $SH
	check "status shows the count" "$T/out" "autostart hook start count: 1 (the hook starts nothing at 3"
	CMD=reset TMO=20 run_boot $SH
	[ ! -e "$HC" ] && ok "reset deleted the count" || bad "reset left the count"
	check "reset says so" "$T/out" "start count deleted: reset by hand"
	CMD=status TMO=20 run_boot $SH
	check "status without a count" "$T/out" "autostart hook start count: none"
	teardown

	fi
	if want S50; then
	echo "== $SH S50: autostart hook failsafe, boot flow: the launch deletes the start count, a rehearsal does not"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo 2 > "$HC"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	eqv "a rehearsal leaves the count (BB10 stays: hook-confirm judges this start)" 2 "$(val "$HC")"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	echo 1 > "$HC"
	run_boot $SH
	check "launch" "$S/calls" "LAUNCHED"
	[ ! -e "$HC" ] && ok "the launch deleted the count" || bad "count left after the launch"
	order "deleted before the loader is called" "$T/out" "start count deleted: the boot chooser hands over to Android" "LAUNCH handoff-loader handoff"
	teardown

	fi
	if want S60; then
	echo "== $SH S60: storage=emmc, timeout -> Android: full rehearsal without a card; the map is made and compared in the preflight and at the rehearsal's end, the check and dry-run rechecks compare the sha256 values"
	setup; emmc_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "bbos" > "$T/sdmnt/B2DNEXT.TXT"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "storage in the config line" "$T/out" "storage=emmc"
	check "emmc-map called with the offset and the four files in order" "$S/calls" "^$EMMC_CMD$"
	eqv "map made 2 times (preflight, rehearsal launch)" 2 "$(grep -c '^emmc-map ' "$S/calls")"
	check "check recheck: sha256 only" "$T/out" "recheck OK(check): bundle and handoff-loader sha256, emmc-map and emmc.map sha256 (the map itself right before the launch)"
	check "dry-run recheck: sha256 only" "$T/out" "recheck OK(dry): bundle and handoff-loader sha256, emmc-map and emmc.map sha256 (the map itself right before the launch)"
	order "map compared before the first handoff-loader step" "$S/calls" "^emmc-map " "^handoff-loader "
	last_after "map compared again after the dry run" "$S/calls" "emmc-map " "handoff-loader --dry handoff"
	check "recheck names the map" "$T/out" "recheck OK(rehearsal-launch): bundle and handoff-loader sha256, emmc-map and emmc.map sha256, map of the image files unchanged"
	check "card markers not used" "$T/out" "card markers not used (storage=emmc: no card)"
	[ -f "$T/sdmnt/B2DNEXT.TXT" ] && ok "B2DNEXT.TXT on the card neither read nor deleted" || bad "B2DNEXT.TXT was taken"
	check_not "no card reason" "$T/out" "SD card"
	check "verdict recorded for the app" "$R/emmc.check" "^ok sum=$(awk -F= '$1 == "emmc.map" { print $2 }' "$T/addon/data/sums") "
	[ ! -f "$R/emmc.map.now" ] && ok "no emmc.map.now after a match" || bad "emmc.map.now left"
	eqv "fails restored (0)" 0 "$(val "$R/fails")"
	check "flow log names the map" "$T/ch/status" "Tools, kernel bundle and the map of the internal storage verified"
	teardown

	echo "== $SH S60b: storage=emmc, armed=1 -> launch: the map is compared after the watchdog pause, right before the loader; nothing on the card"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	run_boot $SH
	check "launch" "$S/calls" "LAUNCHED"
	check "recheck just before the launch" "$T/out" "recheck OK(launch): bundle and handoff-loader sha256, emmc-map and emmc.map sha256"
	last_after "last map after watchdog -d 4" "$S/calls" "emmc-map " "watchdog -d 4"
	awk '/^emmc-map / { l = NR } /^LAUNCHED/ { c = NR } END { exit !(l && c && l < c) }' "$S/calls" && ok "map compared before the loader is called" || bad "no map before the launch"
	[ ! -f "$T/sdmnt/B2DTRY.TXT" ] && ok "no B2DTRY.TXT written" || bad "B2DTRY.TXT written"
	check "launch result names the map" "$R/last" "storage=emmc map=$(awk -F= '$1 == "emmc.map" { print $2 }' "$T/addon/data/sums")"
	check "attempt stage=launch" "$R/attempt" "^stage=launch"
	eqv "fails=1 (raised before the launch)" 1 "$(val "$R/fails")"
	N60=$(awk -F= '$1 == "nonce" { print $2 }' "$R/attempt")
	echo "== $SH S60c: next boot with storage=emmc: a valid B2DOK.TXT on a card is not used; the attempt record still counts (quick failure)"
	echo "b2dok v1 n=$N60 t=$(token ok "$N60")" > "$T/sdmnt/B2DOK.TXT"
	RESP_CHOICE=none; : > "$S/calls"; : > "$T/mock/req"
	run_boot $SH
	check "quick failure verdict" "$T/out" "quick-fail"
	check_not "no success from the card" "$T/out" "android-ok"
	[ -f "$T/sdmnt/B2DOK.TXT" ] && ok "B2DOK.TXT not touched" || bad "B2DOK.TXT deleted"
	eqv "fails kept (1)" 1 "$(val "$R/fails")"
	check "question timeout -> bbos" "$T/out" "choice: bbos (how=timeout"
	teardown

	fi
	if want S61; then
	echo "== $SH S61: storage=emmc, one extent line differs -> refused in the preflight, nothing changed"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	emmc_map_text 19529736 > "$S/emmc_now"
	run_boot $SH
	check "reason in last" "$R/last" "bbos: not ready: internal storage changed: the map from emmc-map differs from state/emmc.map from line 8 on"
	check "notice: cause" "$T/mock/req" "The map of Android's files on the internal storage changed."
	check "notice: what to do" "$T/mock/req" "Run the installer again from the computer."
	check "notice dialog" "$T/mock/req" "id::chooser_info"
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	check_not "watchdog not touched" "$S/calls" "watchdog "
	f61=$(val "$R/fails"); eqv "fails not raised (0)" 0 "${f61:-0}"
	[ ! -f "$R/attempt" ] && ok "no attempt record" || bad "attempt record written"
	check "verdict changed recorded" "$R/emmc.check" "^changed sum="
	eqv "the new map kept in emmc.map.now" "$(cat "$S/emmc_now")" "$(cat "$R/emmc.map.now" 2>/dev/null)"
	check "the tool output is in the log" "$T/out" "    MAP BEGIN"
	echo "== $SH S61b: the same with go (by hand)"
	: > "$S/calls"
	CMD=go run_boot $SH
	check "go stopped" "$T/out" "go stopped: internal storage changed"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	echo "== $SH S61c: storage=emmc, armed=1, the layout changes after the dry run -> refused by the recheck right before the launch"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	# call 1 is the preflight, call 2 the recheck right before the launch (check and dry run make no map)
	emmc_map_text 20000000 > "$S/emmc_later"; echo 2 > "$S/emmc_change_at"
	run_boot $SH
	check "stopped before the launch" "$T/out" "ANDROID-ABORT: internal storage changed"
	check "the dry run had passed" "$S/calls" "handoff-loader --dry handoff"
	check_not "no launch" "$S/calls" "LAUNCHED"
	check "watchdog restored" "$S/calls" "watchdog -e 4"
	eqv "fails restored" 0 "$(val "$R/fails")"
	[ ! -f "$R/attempt" ] && ok "attempt deleted" || bad "attempt left"
	check "notice: cause" "$T/mock/req" "The map of Android's files on the internal storage changed."
	teardown

	fi
	if want S62; then
	echo "== $SH S62: storage=emmc, emmc-map fails (rc 2) / succeeds without a map -> refused"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 2 > "$S/emmc_rc"
	run_boot $SH
	check "reason" "$R/last" "not ready: internal storage: emmc-map map failed (exit 2, last line: EMMCMAP RESULT rc=2 no map)"
	check "notice: cause" "$T/mock/req" "Android's files on the internal storage failed their check."
	check "notice: what to do" "$T/mock/req" "Run the installer again from the computer."
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	check "verdict failed recorded" "$R/emmc.check" "^failed sum="
	teardown
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	: > "$S/emmc_nomap"
	run_boot $SH
	check "no map" "$R/last" "internal storage: emmc-map printed no map"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	fi
	if want S63; then
	echo "== $SH S63: storage=emmc, an image file missing -> refused before emmc-map runs"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	rm -f "$T/emmc/userdata.img"
	run_boot $SH
	check "reason" "$R/last" "internal storage: image file $T/emmc/userdata.img is missing"
	check "notice: cause" "$T/mock/req" "Android's files on the internal storage failed their check."
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	teardown

	fi
	if want S64; then
	echo "== $SH S64: storage=emmc, emmc-map or emmc.map not matching data/sums, emmc-map not trusted -> refused, emmc-map not run"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "# x" >> "$T/addon/data/emmc-map"
	run_boot $SH
	check "emmc-map sha256" "$R/last" "internal storage: tool check failed: emmc-map sha256"
	check "notice: cause" "$T/mock/req" "Android's files on the internal storage failed their check."
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	teardown
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "extent system.img 8 19398664 8" >> "$R/emmc.map"
	run_boot $SH
	check "emmc.map sha256" "$R/last" "internal storage: installed map check failed: emmc.map sha256"
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	teardown
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	sed -i '/^emmc\.map=/d' "$T/addon/data/sums"
	run_boot $SH
	check "no emmc.map line in sums" "$R/last" "internal storage: installed map check failed: emmc.map has no sha256 in sums"
	teardown
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "$T/addon/data/emmc-map" > "$S/untrusted.paths"
	run_boot $SH
	check "not trusted" "$R/last" "internal storage: tool emmc-map is not trusted"
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	teardown

	fi
	if want S69; then
	echo "== $SH S69: storage=emmc, the map made in the background is not done at the preflight -> the dialog first, the verdict after the choice of Android and before any step towards it"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 3 > "$S/emmc_delay"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "map started in the background" "$T/out" "emmc-map: making the map of the four image files in the background"
	order "started before the verdict on the last attempt" "$T/out" "making the map of the four image files in the background" " quick="
	check "preflight without the map's verdict" "$T/out" "preflight: ok=1 (the map of the internal storage is not done yet"
	order "the dialog before the map's verdict" "$T/out" "chooser: auto=" "emmc-map: the map of the four image files is the installed one"
	check "toast while waiting" "$T/mock/req" "Checking Android's files on the internal storage."
	order "the map's verdict before the Android path" "$T/out" "preflight (map): ok=1" "Android path begin"
	order "map compared before the first handoff-loader step" "$S/calls" "^emmc-map " "^handoff-loader "
	eqv "map made 2 times (background preflight, rehearsal launch)" 2 "$(grep -c '^emmc-map ' "$S/calls")"
	check "verdict recorded for the app" "$R/emmc.check" "^ok sum="
	[ ! -f "$R/.emaprc" ] && [ ! -f "$R/.emappid" ] && ok "no status files of the background map left" || bad "status files left"
	teardown

	echo "== $SH S69b: the same, the map changed -> the dialog was shown, then refused after the choice: no step towards Android"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 3 > "$S/emmc_delay"
	emmc_map_text 19529736 > "$S/emmc_now"
	run_boot $SH
	check "dialog shown" "$T/mock/req" "id::chooser_choice"
	check "choice android" "$T/out" "choice: android"
	check "reason in last" "$R/last" "bbos: not ready: internal storage changed: the map from emmc-map differs from state/emmc.map from line 8 on"
	check "logged" "$T/out" "preflight (map): ok=0 internal storage changed"
	check "notice: cause" "$T/mock/req" "The map of Android's files on the internal storage changed."
	check "notice dialog" "$T/mock/req" "id::chooser_info"
	check_not "no Android path" "$T/out" "Android path begin"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	check_not "watchdog not touched" "$S/calls" "watchdog "
	f69=$(val "$R/fails"); eqv "fails not raised (0)" 0 "${f69:-0}"
	[ ! -f "$R/attempt" ] && ok "no attempt record" || bad "attempt record written"
	check "verdict changed recorded" "$R/emmc.check" "^changed sum="
	teardown

	echo "== $SH S69c: the map not done, BB10 chosen -> BB10 without waiting for the map"
	setup; emmc_setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo 3 > "$S/emmc_delay"
	run_boot $SH
	check "choice bbos" "$R/last" "bbos: chosen (button)"
	check_not "the map's verdict not awaited" "$T/out" "preflight (map)"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown

	echo "== $SH S69d: the map takes 45 s from its start (within the 60 s limit) -> Android"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 45 > "$S/emmc_delay"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check_not "no second try" "$T/out" "mapping once more"
	check "verdict ok recorded" "$R/emmc.check" "^ok sum="
	teardown

	echo "== $SH S69f: the map takes longer than 60 s from its start -> killed, made once more, Android"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 75 > "$S/emmc_delay"
	run_boot $SH
	check "second try said" "$T/out" "emmc-map: no map within 60 s (killed, exit 137): mapping once more"
	check "the second map is the installed one" "$T/out" "emmc-map: the map of the four image files is the installed one"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	eqv "map made 3 times (background, its second try, rehearsal launch)" 3 "$(grep -c '^emmc-map ' "$S/calls")"
	check "verdict ok recorded" "$R/emmc.check" "^ok sum="
	teardown

	echo "== $SH S69g: the map and its second try both take longer than 60 s -> refused after the choice of Android"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo 75 > "$S/emmc_delay"; echo 2 > "$S/emmc_delay_calls"
	run_boot $SH
	check "second try said" "$T/out" "mapping once more"
	check "reason" "$R/last" "bbos: not ready: internal storage: emmc-map map failed (exit 137"
	check "notice: cause" "$T/mock/req" "Android's files on the internal storage failed their check."
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	eqv "map made 2 times" 2 "$(grep -c '^emmc-map ' "$S/calls")"
	check "verdict failed recorded" "$R/emmc.check" "^failed sum="
	teardown

	echo "== $SH S69e: boot_dialog=0 -> no map in the background"
	setup; emmc_setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "boot_dialog=0" >> "$R/settings"
	run_boot $SH
	check "BB10 without the chooser" "$R/last" "bbos: no chooser at boot (boot_dialog=0)"
	check_not "no map" "$S/calls" "^emmc-map "
	teardown

	fi
	if want S65; then
	echo "== $SH S65: storage=sd written out -> the card flow as without the line (markers, card read), no emmc-map"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "storage=sd" >> "$R/settings"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "recheck as before" "$T/out" "recheck OK(rehearsal-launch): bundle and handoff-loader sha256$"
	check "card marker read" "$T/out" "card marker B2DNEXT.TXT:"
	check "flow log: card reading" "$T/ch/status" "Screen on, watchdog paused, SD card reading"
	check_not "no emmc-map" "$S/calls" "emmc-map"
	[ ! -f "$R/emmc.check" ] && ok "no emmc.check" || bad "emmc.check written"
	teardown
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "storage=sd" >> "$R/settings"; rm -f "$T/sd0"
	run_boot $SH
	check "no card: the card reason as before" "$R/last" "SD card not found"
	check "toast as before" "$T/mock/req" "The Android SD card was not found. Staying on BB10."
	teardown

	fi
	if want S66; then
	echo "== $SH S66: an unknown storage value -> refused in the preflight (boot and go), the card is not touched"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "storage=usb" >> "$R/settings"
	echo "bbos" > "$T/sdmnt/B2DNEXT.TXT"
	run_boot $SH
	check "reason" "$R/last" "bbos: not ready: storage setting is not sd or emmc (storage=usb)"
	check "notice: cause" "$T/mock/req" "The storage setting is not valid."
	check "notice: what to do" "$T/mock/req" "Run the installer again from the computer."
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	[ -f "$T/sdmnt/B2DNEXT.TXT" ] && ok "card marker not taken" || bad "card marker taken"
	: > "$S/calls"
	CMD=go run_boot $SH
	check "go stopped" "$T/out" "go stopped: storage setting is not sd or emmc (storage=usb)"
	check_not "handoff-loader not called (go)" "$S/calls" "^handoff-loader "
	CMD=status TMO=20 run_boot $SH
	check "status names it" "$T/out" "storage: storage setting is not sd or emmc (storage=usb)"
	teardown

	fi
	if want S67; then
	echo "== $SH S67: storage=emmc in status and in the app's info line (card=none, storage and map added; not ready when the map changed or a file is missing)"
	setup; emmc_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=status TMO=20 run_boot $SH
	check "status: storage" "$T/out" "storage: emmc (Android's image files in $T/emmc, installed map state/emmc.map; no card, no card markers)"
	check "status: map OK" "$T/out" "map: OK, unchanged (emmc.map sha256 "
	check "status: no card line" "$T/out" "card marker key: not used (storage=emmc)"
	check_not "status: the card is not checked" "$T/out" "card: "
	check "status rc 0" "$T/out" "rc=0"
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6701 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info after a passed check" "$T/ch/status" "info::fails=0;maxf=2;card=none;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=1;storage=emmc;map=ok"
	eqv "serve does not run emmc-map" 1 "$(grep -c '^emmc-map ' "$S/calls")"
	rm -f "$R/disable"
	emmc_map_text 19529736 > "$S/emmc_now"
	CMD=status TMO=20 run_boot $SH
	check "status: map changed" "$T/out" "map: internal storage changed: the map from emmc-map differs from state/emmc.map from line 8 on"
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6702 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info: not ready, map changed" "$T/ch/status" "card=none;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=0;storage=emmc;map=changed"
	check "readywhy" "$T/ch/status" "readywhy::The map of Android's files on the internal storage changed. Run the installer again from the computer."
	rm -f "$R/disable"
	# the installer ran again: a new installed map (another sums value), so the old verdict does not count any more
	cp "$S/emmc_now" "$R/emmc.map"; mk_sums
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6703 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info: ready, map not checked yet" "$T/ch/status" "ready=1;storage=emmc;map=unchecked"
	rm -f "$R/disable"
	rm -f "$T/emmc/firmware.img"
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6704 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info: not ready, file missing" "$T/ch/status" "ready=0;storage=emmc;map=missing"
	check "readywhy: missing" "$T/ch/status" "readywhy::Android's files on the internal storage are missing. Run the installer again from the computer."
	na=$(LC_ALL=C tr -d '\000-\177' < "$T/ch/status" | wc -c | awk '{print $1}')
	eqv "status is ASCII" 0 "$na"
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "storage=usb" >> "$R/settings"
	req_arg_later 0.3 hello 6705 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info: unknown storage, not ready" "$T/ch/status" "card=none;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=0;storage=unknown"
	check "readywhy: storage setting" "$T/ch/status" "readywhy::The storage setting is not valid. Run the installer again from the computer."
	teardown

	fi
	if want S68; then
	echo "== $SH S68: export at the pet: tried at once and again each second, no status first (a status first was too late on a phone)"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "30 MATCH" > "$S/bide_plan"
	{ echo "29 UNVERIFIED"; echo "478 MATCH"; } > "$S/export_plan"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	eqv "one status (before the wait)" 1 "$(grep -c 'tzwdt-state status' "$S/calls")"
	eqv "two exports: before the pet, then at it" 2 "$(grep -c 'tzwdt-state export' "$S/calls")"
	eqv "one wait" 1 "$(grep -c 'waiting .* for the next stock watchdog pet' "$T/out")"
	check "exported at the pet" "$T/out" "export rc=0 left_s=478 TZWDT RESULT rc=0 EXPORTED token=MATCH"
	teardown
	echo "== $SH S68b: no MATCH in the tries at the pet -> status and the next pet, as before"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "30 MATCH"; echo "5 UNVERIFIED"; } > "$S/bide_plan"
	{ echo "29 UNVERIFIED"; echo "477 UNVERIFIED"; echo "476 UNVERIFIED"; echo "475 UNVERIFIED"; echo "474 UNVERIFIED"; echo "473 UNVERIFIED"; echo "477 MATCH"; } > "$S/export_plan"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "said why it went to status" "$T/out" "no export at the pet after 6 tries"
	eqv "seven exports" 7 "$(grep -c 'tzwdt-state export' "$S/calls")"
	teardown

	fi
	if want S70; then
	echo "== $SH S70: verified_h=1, the buffer still holds the last pet: export at once, no wait, launch with --min-left-s 90; H saved"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "armed=1"; echo "verified_h=1"; } >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	echo "300 MATCH" > "$S/export_plan"
	run_boot $SH
	check "early export" "$T/out" "export (early) rc=0 left_s=300 TZWDT RESULT rc=0 EXPORTED token=MATCH"
	eqv "no status" 0 "$(grep -c 'tzwdt-state status' "$S/calls")"
	eqv "no wait" 0 "$(grep -c 'for the next stock watchdog pet' "$T/out")"
	check "launched with the short margin" "$S/calls" "^handoff-loader handoff .*--min-left-s 90$"
	check_not "no verified-H option after a MATCH" "$S/calls" "accept-verified-h"
	check "H saved" "$R/tzwdt.h" "^h=[0-9a-f]\{64\}$"
	teardown
	echo "== $SH S71: verified_h=1, another TrustZone command in the buffer and an H saved before: VERIFIED-H, the loader gets --accept-verified-h"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "armed=1"; echo "verified_h=1"; } >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	printf 'h=%064d\n' 7 > "$R/tzwdt.h"; chmod 600 "$R/tzwdt.h"
	echo "300 VERIFIED-H" > "$S/export_plan"
	run_boot $SH
	check "export with the saved H" "$S/calls" "^tzwdt-state --verified-h /tmp/chooser-test/addon/state/tzwdt.h export "
	check "dry run with the option" "$S/calls" "^handoff-loader --dry handoff .*--min-left-s 0 --accept-verified-h$"
	check "launch with the option" "$S/calls" "^handoff-loader handoff .*--min-left-s 90 --accept-verified-h$"
	check "the saved H was not replaced by a VERIFIED-H export" "$R/tzwdt.h" "^h=0\{63\}7$"
	teardown
	echo "== $SH S72: verified_h=1, the next pet only 100 s away: the pet is waited for, launch with --min-left-s 420"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "armed=1"; echo "verified_h=1"; } >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	{ echo "100 MATCH"; echo "478 MATCH"; } > "$S/export_plan"
	echo "100 MATCH" > "$S/bide_plan"
	run_boot $SH
	check "said why it waits" "$T/out" "no export before the pet"
	eqv "one wait" 1 "$(grep -c 'for the next stock watchdog pet' "$T/out")"
	check "launch with the stock margin" "$S/calls" "^handoff-loader handoff .*--min-left-s 420$"
	teardown
	echo "== $SH S73: verified_h=1, VERIFIED-H refused by the dry run (REFUSED-TZ-BUFFER): back to the pet, no second early export"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "armed=1"; echo "verified_h=1"; } >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	printf 'h=%064d\n' 7 > "$R/tzwdt.h"; chmod 600 "$R/tzwdt.h"
	{ echo "300 VERIFIED-H"; echo "478 MATCH"; } > "$S/export_plan"
	{ echo "3 REFUSED-TZ-BUFFER"; echo "0 HANDOFF-DRY-OK"; } > "$S/dry_plan"
	echo "40 UNVERIFIED" > "$S/bide_plan"
	run_boot $SH
	check "the refusal was seen" "$T/out" "the dry run did not accept the TrustZone state"
	eqv "one early export" 1 "$(grep -c 'export (early)' "$T/out")"
	check "launch with the stock margin, without the option" "$S/calls" "^handoff-loader handoff .*--min-left-s 420$"
	teardown

	fi
	if want S74; then
	echo "== $SH S74: locked_ok=1, locked at boot -> no wait, automatic start behind the lock screen, the screen read again right before the switch"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	navst screenLocked; echo "locked_ok=1" >> "$R/settings"
	run_boot $SH
	check "said so" "$T/out" "locked_ok=1: the phone is locked (screenLocked), going on without waiting"
	check "config line" "$T/out" "config: locked_ok=1"
	check_not "no wait for the unlock" "$T/out" "waiting up to"
	check "automatic chooser" "$T/mock/req" "Starting Android (LineageOS) in"
	check "countdown ran out -> android" "$T/out" "choice: android (how=timeout"
	check "screen read right before the switch" "$T/out" "screen right before the switch: panel 0x00000003 (wakes: 0)"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	teardown
	echo "== $SH S74b: locked_ok=1, locked during the countdown -> the countdown goes on"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none RESP_LOCK_ON_CHOICE=1
	echo "locked_ok=1" >> "$R/settings"
	run_boot $SH
	check "countdown ran out -> android" "$T/out" "choice: android (how=timeout"
	check_not "not stopped by the lock" "$T/out" "how=locked"
	RESP_LOCK_ON_CHOICE=0
	teardown
	echo "== $SH S74c: locked_ok=1, lock state unknown -> still no automatic start (asks, timeout -> BB10)"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	navst; echo "locked_ok=1" >> "$R/settings"
	run_boot $SH
	check "reason for no automatic start" "$T/mock/req" "the lock state is unknown"
	check "timeout -> bbos" "$T/out" "choice: bbos (how=timeout"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	teardown
	echo "== $SH S74d: locked_ok=1, armed, the screen is off right before the switch -> woken again, then the launch"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	navst screenLocked; { echo "locked_ok=1"; echo "armed=1"; } >> "$R/settings"
	printf '0x00000003\n0x00000003\n0x00000000\n0x00000003\n' > "$S/panel_plan"
	run_boot $SH
	check "woken once more" "$T/out" "screen right before the switch: panel 0x00000003 (wakes: 1)"
	check "launched" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S74e: locked_ok=1, armed, the screen stays off -> stopped before the launch, watchdog back on"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	navst screenLocked; { echo "locked_ok=1"; echo "armed=1"; } >> "$R/settings"
	printf '0x00000003\n0x00000003\n0x00000000\n' > "$S/panel_plan"
	run_boot $SH
	check "three wakes" "$T/out" "screen right before the switch: panel 0x00000000 after 3 wakes"
	check "stopped" "$T/out" "ANDROID-ABORT: the screen turned off just before the switch (panel 0x00000000)"
	check_not "not launched" "$S/calls" "LAUNCHED"
	check "watchdog restored" "$S/calls" "watchdog -e 4"
	check "the cause for the user" "$T/mock/req" "The screen turned off before the switch."
	teardown
	echo "== $SH S74f: without locked_ok, go over SSH on a locked phone goes on as before (go never looked at the lock), no extra screen read"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	navst screenLocked
	CMD=go run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check_not "no extra screen read" "$T/out" "screen right before the switch"
	teardown

	fi
	if want S75; then
	echo "== $SH S75: devmode_on=1, Development Mode off after the restart -> one enable command, switched on, the flow goes on"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "devmode_on=1" >> "$R/settings"
	devmode_service
	run_boot $SH
	eqv "the command, as Settings sends it, without a password" "msg::enable|id::bb2droid_devmode|" "$(awk '{ printf "%s|", $0 }' "$T/pps/devc")"
	check "switched on" "$T/out" "devmode_on=1: Development Mode switched on"
	check "the service saw it" "$S/calls" "devmode enabled"
	order "before the chooser" "$T/out" "Development Mode switched on" "chooser: auto="
	check "the flow went on" "$T/out" "choice: bbos (how=button"
	teardown
	echo "== $SH S75b: devmode_on=1, already on -> nothing sent"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "devmode_on=1" >> "$R/settings"
	devmode_obj true
	run_boot $SH
	check "said so" "$T/out" "devmode_on=1: Development Mode is already on"
	eqv "nothing sent" 0 "$(wc -c < "$T/pps/devc" | awk '{print $1}')"
	teardown
	echo "== $SH S75c: devmode_on=1, nobody answers -> logged after 5 s, the flow goes on"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "devmode_on=1" >> "$R/settings"
	run_boot $SH
	check "logged" "$T/out" "devmode_on=1: enable sent, but dev_mode_enabled is not true after 5 s (false)"
	check "the flow went on" "$T/out" "choice: bbos (how=button"
	teardown
	echo "== $SH S75d: devmode_on=1 and boot_dialog=0 -> still switched on; without devmode_on nothing is sent"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	{ echo "devmode_on=1"; echo "boot_dialog=0"; } >> "$R/settings"
	devmode_service
	run_boot $SH
	check "switched on" "$T/out" "devmode_on=1: Development Mode switched on"
	check "no chooser" "$R/last" "no chooser at boot"
	teardown
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	devmode_service
	run_boot $SH
	eqv "default: nothing sent" 0 "$(wc -c < "$T/pps/devc" | awk '{print $1}')"
	check_not "default: no line" "$T/out" "devmode_on"
	teardown
	echo "== $SH S75f: devmode, for an installation that was cut short: with the off file there, Development Mode and nothing else"
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	echo "devmode_on=1" >> "$R/settings"
	: > "$R/disable"
	devmode_service
	CMD=devmode TMO=20 run_boot $SH
	eqv "one enable command" "msg::enable|id::bb2droid_devmode|" "$(awk '{ printf "%s|", $0 }' "$T/pps/devc")"
	check "switched on" "$T/out" "devmode_on=1: Development Mode switched on"
	check_not "no boot flow" "$T/out" "boot-chooser boot begin"
	[ -f "$R/disable" ] && ok "the chooser stays off" || bad "the off file is gone"
	teardown
	setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
	: > "$R/disable"
	devmode_service
	CMD=devmode TMO=20 run_boot $SH
	eqv "without devmode_on nothing is sent" 0 "$(wc -c < "$T/pps/devc" | awk '{print $1}')"
	teardown
	echo "== $SH S75e: set devmode_on and locked_ok from a root shell (validated); the app may not set them"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=set ARGS="devmode_on 1" TMO=20 run_boot $SH
	check "written" "$R/settings" "^devmode_on=1$"
	CMD=set ARGS="locked_ok 1" TMO=20 run_boot $SH
	check "locked_ok written" "$R/settings" "^locked_ok=1$"
	ARGS=
	CMD=status TMO=20 run_boot $SH
	check "status shows both" "$T/out" "locked_ok=1 devmode_on=1"
	echo "devmode_on=2" >> "$R/settings"
	CMD=status TMO=20 run_boot $SH
	check "a bad value is rejected" "$T/out" "rejected values (defaults used): devmode_on=2"
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	req_arg_later 0.3 set 7501 "devmode_on=1"
	req_arg_later 0.5 set 7502 "locked_ok=1"
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "app: devmode_on refused" "$T/out" "setting not accepted: devmode_on=1"
	check "app: locked_ok refused" "$T/out" "setting not accepted: locked_ok=1"
	check_not "not written" "$R/settings" "^devmode_on=1$"
	teardown

	fi
	if want S76; then
	echo "== $SH S76: go over SSH, rehearsal passed -> the final notice is a toast, the process and its lock end at once, an armed go can follow"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	e0=$(cat "$S/epoch")
	CMD=go run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "said so" "$T/out" "final notice as a toast (go over SSH): Rehearsal finished"
	check "toast" "$T/out" "toast: Rehearsal finished. Every step up to the switch passed"
	check_not "no notice that waits for OK" "$T/mock/req" '"titleText":"Rehearsal finished"'
	[ ! -f "$R/run.pid" ] && ok "flow lock released" || bad "run.pid left"
	e1=$(cat "$S/epoch"); el=$((e1 - e0))
	[ "$el" -lt 200 ] && ok "ended without the 300 s hold (${el} s of virtual time in all)" || bad "the run took ${el} s of virtual time"
	echo "armed=1" >> "$R/settings"
	CMD=go run_boot $SH
	check "an armed go right after it" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S76b: go over SSH stopped (cancel file) -> a toast as well; the boot flow keeps its notice dialog"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	echo "200 UNVERIFIED" > "$S/bide_plan"
	( /bin/sleep 3; : > "$R/cancel" ) &
	CMD=go run_boot $SH
	check "stopped" "$T/out" "ANDROID-ABORT: cancelled (cancel-file)"
	check "toast" "$T/out" "toast: Stayed on BB10. The switch was cancelled."
	check_not "no notice that waits for OK" "$T/mock/req" '"titleText":"Stayed on BB10"'
	teardown
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	run_boot $SH
	check "boot flow: rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "boot flow: the notice dialog as before" "$T/mock/req" '"titleText":"Rehearsal finished"'
	check_not "boot flow: no toast for it" "$T/out" "final notice as a toast"
	teardown

	fi
	if want S77; then
	echo "== $SH S77: restart -> one shutdown command (reboot, not power off) to coreServices2; refused while a flow runs"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=restart TMO=20 run_boot $SH
	eqv "the command" 'msg::shutdown|id::bb2droid_restart|dat:json:{"reason":"bb2droid restart","initiator":"bb2droid","shutdownType":0}|' "$(awk '{ printf "%s|", $0 }' "$T/pps/shutc")"
	check "said so" "$T/out" "restart: asking BB10 for a clean restart"
	check "exit 0" "$T/out" "^rc=0$"
	: > "$T/pps/shutc"
	/bin/sleep 30 & sp=$!
	echo "$sp unknown" > "$R/run.pid"
	CMD=restart TMO=20 run_boot $SH
	kill $sp 2>/dev/null
	check "refused" "$T/out" "restart refused: an Android flow is running (pid $sp)"
	check "exit 1" "$T/out" "^rc=1$"
	eqv "nothing sent" 0 "$(wc -c < "$T/pps/shutc" | awk '{print $1}')"
	teardown

	fi
	if want S78; then
	echo "== $SH S78: cancel during the final notice's wait -> the process ends, run.pid and the cancel file are gone"
	setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	( n=0; while [ $n -lt 900 ] && ! grep -q "armed=0: rehearsal finished" "$T/out" 2>/dev/null; do /bin/sleep 0.05; n=$((n + 1)); done
	  /bin/sleep 0.2; : > "$R/cancel" ) &
	e0=$(cat "$S/epoch")
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "the notice waited for OK" "$T/mock/req" '"titleText":"Rehearsal finished"'
	check "cancel ended the wait" "$T/out" "cancel file: the final notice's wait ends"
	[ ! -f "$R/cancel" ] && ok "the cancel file was taken" || bad "the cancel file is left"
	[ ! -f "$R/run.pid" ] && ok "run.pid deleted" || bad "run.pid left"
	echo "== $SH S78b: cancel with no flow running leaves nothing; with a flow running it leaves the file"
	CMD=cancel TMO=20 run_boot $SH
	check "said so" "$T/out" "nothing to cancel: no Android flow is running"
	[ ! -f "$R/cancel" ] && ok "no cancel file" || bad "a cancel file was left"
	/bin/sleep 30 & sp=$!
	echo "$sp unknown" > "$R/run.pid"
	CMD=cancel TMO=20 run_boot $SH
	kill $sp 2>/dev/null
	check "left for the flow" "$T/out" "cancel request left"
	[ -f "$R/cancel" ] && ok "cancel file written" || bad "no cancel file"
	rm -f "$R/run.pid"
	echo "== $SH S78c: a cancel file from before never stops the next flow"
	: > "$R/cancel"
	CMD=go run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check_not "not cancelled" "$T/out" "cancelled (cancel-file)"
	teardown

	fi
	if want S80; then
	echo "== $SH S80: storage=emmc with the marker file, armed=1 -> launch: emmc-map maps the five files; BB10 does not write marker.img"
	setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	echo "armed=1" >> "$R/settings"
	echo "pass mmucycle1 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" > "$R/steps.log"
	echo "pass mmucycle5 bin=$(cksum < "$T/addon/data/handoff-loader" | awk '{print $1 ":" $2}') boot=x t=x" >> "$R/steps.log"
	m0=$(sha "$T/emmc/marker.img")
	run_boot $SH
	check "launch" "$S/calls" "LAUNCHED"
	check "emmc-map called with the five files in order" "$S/calls" "^$EMMC_CMD5$"
	check_not "never with four files" "$S/calls" "^$EMMC_CMD$"
	check "the map names the marker file" "$T/out" "the map of the four image files and the marker file is the installed one"
	check "no marker yet" "$T/out" "internal storage marker (next boot): none"
	eqv "marker.img unchanged by BB10" "$m0" "$(sha "$T/emmc/marker.img")"
	eqv "fails=1 (raised before the launch)" 1 "$(val "$R/fails")"
	echo "== $SH S80b: next boot: Android's started-fine marker (a new nonce, the right token) -> fails 0, automatic start; its nonce recorded, the file not written"
	NA=$(newnonce)
	mslot 1 "b2dok v1 n=$NA t=$(token ok "$NA")"
	m1=$(sha "$T/emmc/marker.img")
	RESP_CHOICE=bbos; : > "$S/calls"; : > "$T/mock/req"
	run_boot $SH
	check "success verdict (token)" "$T/out" "android-ok (marker on the internal storage, token verified)"
	eqv "fails=0" 0 "$(val "$R/fails")"
	check "nonce recorded as used" "$R/marker.seen" "^ok=$NA$"
	eqv "marker.img unchanged by BB10" "$m1" "$(sha "$T/emmc/marker.img")"
	check_not "automatic start not stopped" "$T/mock/req" "won't start on its own"
	echo "== $SH S80c: the same marker at a later boot after another launch -> already used: no success (quick failure)"
	{ echo "stage=launch"; echo "launch_epoch=$(cat "$S/epoch")"; echo "fails_before=0"; echo "nonce=$(newnonce)"; } > "$R/attempt"
	echo 1 > "$R/fails"
	RESP_CHOICE=none; : > "$S/calls"; : > "$T/mock/req"
	run_boot $SH
	check "said already used" "$T/out" "internal storage marker (started fine): already used"
	check_not "no success verdict" "$T/out" "android-ok"
	check "quick failure verdict" "$T/out" "quick-fail"
	eqv "fails kept (1)" 1 "$(val "$R/fails")"
	teardown

	fi
	if want S81; then
	echo "== $SH S81: a forged started-fine marker is not accepted (wrong token, a token of another purpose, plain text, the last attempt not at the launch, no attempt record)"
	for kind in wrongtok purpose plain notlaunch norecord; do
		setup; emmc_setup marker; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
		echo 1 > "$R/fails"
		NA=$(newnonce)
		st=launch; [ $kind = notlaunch ] && st=risk:dry
		[ $kind = norecord ] || { echo "stage=$st"; echo "launch_epoch=1"; echo "nonce=$(newnonce)"; echo "fails_before=0"; } > "$R/attempt"
		case $kind in
		wrongtok) mslot 1 "b2dok v1 n=$NA t=$(newnonce)" ;;
		purpose) mslot 1 "b2dok v1 n=$NA t=$(token next-bbos "$NA")" ;;
		plain) mslot 1 "ok" ;;
		notlaunch | norecord) mslot 1 "b2dok v1 n=$NA t=$(token ok "$NA")" ;;
		esac
		m0=$(sha "$T/emmc/marker.img")
		run_boot $SH
		case $kind in
		wrongtok | purpose) check "$kind: rejected" "$T/out" "internal storage marker (started fine) rejected: token does not match"
			check "$kind: its nonce recorded (not logged again)" "$R/marker.seen" "^ok=$NA$" ;;
		plain) check "$kind: rejected" "$T/out" "internal storage marker (started fine) rejected: wrong format" ;;
		notlaunch) check "$kind: not used" "$T/out" "not used: the last attempt did not reach launch (stage=risk:dry)" ;;
		norecord) check "$kind: not used" "$T/out" "internal storage marker (started fine) not used: no attempt record"
			check "$kind: its nonce recorded" "$R/marker.seen" "^ok=$NA$" ;;
		esac
		check_not "$kind: no success verdict" "$T/out" "android-ok"
		[ "$(val "$R/fails")" != 0 ] && ok "$kind: fails not set to 0 ($(val "$R/fails"))" || bad "$kind: fails=0"
		eqv "$kind: marker.img unchanged by BB10" "$m0" "$(sha "$T/emmc/marker.img")"
		teardown
	done

	fi
	if want S82; then
	echo "== $SH S82: Android's next-boot marker (Restart to BB10) -> BB10 without the chooser, once; then the automatic start again"
	setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	NB=$(newnonce)
	mslot 2 "b2dnext v1 bbos n=$NB t=$(token next-bbos "$NB")"
	m0=$(sha "$T/emmc/marker.img")
	run_boot $SH
	check "marker read" "$T/out" "internal storage marker (next boot): bbos"
	check "result names it" "$R/last" "bbos: chosen in Android (Restart to BB10 in Android, marker on the internal storage)"
	check "toast" "$T/mock/req" "Staying on BB10, as chosen in Android."
	check_not "no chooser" "$T/mock/req" "chooser_choice"
	check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
	check "nonce recorded as used" "$R/marker.seen" "^next=$NB$"
	eqv "marker.img unchanged by BB10" "$m0" "$(sha "$T/emmc/marker.img")"
	echo "== $SH S82b: the next boot with the same marker -> already used: the chooser and the automatic start (rehearsal)"
	: > "$S/calls"; : > "$T/mock/req"
	run_boot $SH
	check "said already used" "$T/out" "internal storage marker (next boot): already used"
	check "chooser shown" "$T/mock/req" "chooser_choice"
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	teardown
	for kind in wrongtok purpose plain; do
		echo "== $SH S82c: a forged next-boot marker ($kind) is refused: the chooser runs as usual"
		setup; emmc_setup marker; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
		NB=$(newnonce)
		case $kind in
		wrongtok) mslot 2 "b2dnext v1 bbos n=$NB t=$(newnonce)" ;;
		purpose) mslot 2 "b2dnext v1 bbos n=$NB t=$(token ok "$NB")" ;;
		plain) mslot 2 "bbos" ;;
		esac
		run_boot $SH
		check "$kind: rejected" "$T/out" "internal storage marker (next boot) rejected"
		check "$kind: none taken" "$T/out" "internal storage marker (next boot): none"
		check "$kind: chooser shown" "$T/mock/req" "chooser_choice"
		check_not "$kind: no Android-chosen result" "$R/last" "chosen in Android"
		teardown
	done

	fi
	if want S83; then
	echo "== $SH S83: the marker file missing -> refused in the preflight; a map that lists another file -> refused; status shows the markers"
	setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	rm -f "$T/emmc/marker.img"
	run_boot $SH
	check "reason" "$R/last" "internal storage: image file $T/emmc/marker.img is missing"
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	teardown
	setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	sed -i 's/^file marker.img /file other.img /' "$R/emmc.map"; mk_sums
	run_boot $SH
	check "another file refused" "$R/last" "internal storage: the installed map lists other files than the four image files and the marker file"
	check_not "emmc-map not run" "$S/calls" "^emmc-map "
	teardown
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	NA=$(newnonce); mslot 1 "b2dok v1 n=$NA t=$(token ok "$NA")"
	CMD=status TMO=20 run_boot $SH
	check "status: marker key" "$T/out" "marker key: present (state/marker.key; markers on the internal storage)"
	check "status: markers" "$T/out" "markers: marker.img header ok; started fine: new; next boot BB10: none"
	check "status: map OK with five files" "$T/out" "map: OK, unchanged"
	[ ! -f "$R/marker.seen" ] && ok "status uses no marker" || bad "status recorded a marker"
	head -c 32 /dev/urandom | sha256sum | awk '{print $1}' > "$R/marker.key"; chmod 600 "$R/marker.key"
	CMD=status TMO=20 run_boot $SH
	check "status: another key" "$T/out" "markers: marker.img header differs from state/marker.key"
	check "status: the token no longer matches" "$T/out" "started fine: bad (token does not match)"
	teardown
	setup; emmc_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=status TMO=20 run_boot $SH
	check "status: an installation without the marker file" "$T/out" "markers: none (the installed map has no marker.img; the installer makes it)"
	teardown

	fi
	if want S84; then
	echo "== $SH S84: the app's info line with the marker file: map=ok after a check, missing without marker.img"
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	CMD=status TMO=20 run_boot $SH
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6801 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info after a passed check" "$T/ch/status" "ready=1;storage=emmc;map=ok"
	rm -f "$R/disable" "$T/emmc/marker.img"
	: > "$T/ch/status"
	req_arg_later 0.3 hello 6802 ""
	stop_serve_later 1.2
	CMD=serve TMO=20 run_boot $SH
	check "info without marker.img" "$T/ch/status" "ready=0;storage=emmc;map=missing"
	teardown

	fi
	if want S85; then
	for bd in 0 1; do
		echo "== $SH S85: Android was turned off (power-off request, boot_dialog=$bd) -> a dialog with a countdown, then one power-off command to BB10"
		setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
		setkv "$R/settings" boot_dialog $bd
		navst passwordLocked
		mkdir -p "${HC%/*}"; echo 1 > "$HC"
		charger NONE
		off_request 200 5000
		m0=$(sha "$T/emmc/marker.img")
		run_boot $SH
		check "request read" "$T/out" "internal storage marker (next boot): off"
		check "its age by BB10's clock" "$T/out" "power-off request: Android was turned off 20[0-9] s ago"
		check "dialog" "$T/mock/req" "^id::chooser_off_"
		check "countdown in the dialog" "$T/mock/req" "The phone turns off in 10 s"
		check "the key that keeps it on is named" "$T/mock/req" "Hold Volume Down to keep it on"
		eqv "one power-off command" "$POFF" "$(awk '{ printf "%s|", $0 }' "$T/pps/shutc")"
		check "result written before the command" "$R/history" "off: Android was turned off, BB10 turns the phone off (timeout)"
		check_not "no wait for the unlock" "$T/out" "waiting up to"
		check_not "no chooser" "$T/mock/req" "chooser_choice"
		check_not "handoff-loader not called" "$S/calls" "^handoff-loader "
		check "nonce recorded as used" "$R/marker.seen" "^next=$NB$"
		eqv "marker.img unchanged by BB10" "$m0" "$(sha "$T/emmc/marker.img")"
		eqv "the autostart hook's start count left alone" 1 "$(val "$HC")"
		check "a phone that stays on: said so" "$T/out" "BB10 still runs 120 s after the command"
		check "a phone that stays on: result" "$R/last" "bbos: BB10 did not turn the phone off"
		[ ! -f "$R/run.pid" ] && ok "run.pid deleted" || bad "run.pid left"
		echo "== $SH S85b: the next boot with the same request (boot_dialog=$bd) -> already used, nothing sent"
		: > "$T/pps/shutc"; : > "$S/calls"; : > "$T/mock/req"; navst notLocked
		run_boot $SH
		check "said already used" "$T/out" "internal storage marker (next boot): already used"
		eqv "nothing sent" "" "$(cat "$T/pps/shutc")"
		if [ $bd = 1 ]; then check "automatic start as usual" "$T/out" "armed=0: rehearsal finished"; else check "BB10 as usual" "$R/last" "bbos: no chooser at boot"; fi
		teardown
	done
	for how in button closed key cancel-file off-file; do
		echo "== $SH S85c: the user keeps the phone on ($how) -> BB10, nothing sent, the request is used up"
		setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		off_request 200 5000
		f=
		case $how in
		button) plan "chooser_off stay" ;;
		closed) plan "chooser_off back" ;;
		key) { echo "@status"; echo "bid_minus::b_down"; echo "bid_plus::b_up"; } > "$T/pps/buttons" ;;
		cancel-file) f=cancel ;;
		off-file) f=disable ;;
		esac
		if [ -n "$f" ]; then
			printf '#!/bin/sh\ngrep -q "^id::chooser_off_" %s && : > %s\nexit 0\n' "$T/mock/req" "$R/$f" > "$S/sleep_hook"
			chmod 755 "$S/sleep_hook"
		fi
		run_boot $SH
		eqv "$how: nothing sent" "" "$(cat "$T/pps/shutc")"
		check "$how: result" "$R/last" "bbos: Android was turned off, the phone kept on ($how)"
		check "$how: toast" "$T/mock/req" "The phone stays on, with BB10."
		check "$how: nonce recorded as used" "$R/marker.seen" "^next=$NB$"
		check_not "$how: no chooser" "$T/mock/req" "chooser_choice"
		teardown
	done
	fi
	if want S85d; then
	for kind in now no-dialog no-clock; do
		echo "== $SH S85d: turned off as well: the button Turn off now, no dialog possible, a launch time that cannot be used ($kind)"
		setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		off_request 200 5000
		how=timeout
		case $kind in
		now) plan "chooser_off off"; how=button ;;
		no-dialog) : > "$T/mock/noshow" ;;
		no-clock) setkv "$R/attempt" launch_epoch "" ;;
		esac
		run_boot $SH
		eqv "$kind: one power-off command" "$POFF" "$(awk '{ printf "%s|", $0 }' "$T/pps/shutc")"
		check "$kind: result" "$R/history" "off: Android was turned off, BB10 turns the phone off ($how)"
		teardown
	done
	for kind in norecord notlaunch old notrecorded wrongtok purpose otherup plain; do
		echo "== $SH S85e: a power-off request that does not count ($kind) -> nothing sent, the chooser runs as usual"
		setup; emmc_setup marker; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
		off_request 200 5000
		why="internal storage marker (next boot) rejected: token does not match"
		case $kind in
		norecord) rm -f "$R/attempt"; why="does not follow a start of Android (stage=none)" ;;
		notlaunch) setkv "$R/attempt" stage risk:dry; why="does not follow a start of Android (stage=risk:dry)" ;;
		old) off_request 7200 5000; why="power-off request ignored: Android was turned off 720[0-9] s ago" ;;
		notrecorded) mkdir "$R/marker.seen"; why="could not be recorded as used" ;;
		wrongtok) mslot 2 "b2dnext v1 off up=5000 n=$NB t=$(newnonce)" ;;
		purpose) mslot 2 "b2dnext v1 off up=5000 n=$NB t=$(token next-bbos "$NB")" ;;
		otherup) mslot 2 "b2dnext v1 off up=12000 n=$NB t=$(token next-off:5000 "$NB")" ;;
		plain) mslot 2 "b2dnext v1 off"; why="internal storage marker (next boot) rejected: wrong format" ;;
		esac
		run_boot $SH
		check "$kind: reason" "$T/out" "$why"
		check "$kind: none taken" "$T/out" "internal storage marker (next boot): none"
		eqv "$kind: nothing sent" "" "$(cat "$T/pps/shutc")"
		check_not "$kind: no power-off dialog" "$T/mock/req" "chooser_off"
		check "$kind: chooser shown" "$T/mock/req" "chooser_choice"
		teardown
	done
	echo "== $SH S85f: BB10's shutdown object missing -> said so, BB10 stays; status names an unused request"
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	off_request 200 5000
	CMD=status TMO=20 run_boot $SH
	check "status" "$T/out" "started fine: none; power-off request: new (new = not used yet)"
	CMD=
	rm -f "$T/pps/shutc"
	run_boot $SH
	check "said so" "$T/out" "power off: could not write to $T/pps/shutc"
	check "result" "$R/last" "bbos: BB10 did not turn the phone off"
	[ ! -e "$T/pps/shutc" ] && ok "the object is not created" || bad "the object was created"
	teardown

	fi
	if want S86; then
	for kind in PLUGGED CHARGING BAD no-dialog; do
		echo "== $SH S86: Android was turned off with a cable plugged in ($kind) -> nothing is sent until the cable is out, then the countdown"
		setup; emmc_setup marker; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
		off_request 200 5000
		chg=$kind; [ $kind = no-dialog ] && { chg=PLUGGED; : > "$T/mock/noshow"; }
		charger $chg; steps "80 NONE"
		run_boot $SH
		check "$kind: said so" "$T/out" "a cable is plugged in ($chg), waiting until it is unplugged"
		eqv "$kind: nothing sent before the cable is out" "80 NONE: 0 sent" "$(cat "$S/steps.done")"
		check "$kind: the cable is out" "$T/out" "power off: the cable was unplugged (NONE)"
		eqv "$kind: then one power-off command" "$POFF" "$(sent)"
		check "$kind: result" "$R/history" "off: Android was turned off, BB10 turns the phone off (timeout)"
		if [ $kind != no-dialog ]; then
			eqv "$kind: one dialog about the cable, one with the countdown" "1 1" "$(shows "$PLUGTXT") $(shows "$CNTTXT")"
			check_not "$kind: no Turn off now while the cable is in" "$T/mock/req" "$PLUGTXT.*Turn off now"
			eqv "$kind: the text about the cable is sent once" 1 "$(grep -c "$PLUGTXT" "$T/mock/req")"
		fi
		check_not "$kind: no chooser" "$T/mock/req" "chooser_choice"
		teardown
	done
	echo "== $SH S86b: a cable that loses contact for 2 s, is unplugged, plugged in during the countdown and unplugged again"
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	off_request 200 5000
	charger CHARGING; steps "20 NONE" "22 CHARGING" "40 NONE" "47 PLUGGED" "80 NONE"
	run_boot $SH
	eqv "nothing sent before the last change" "20 NONE: 0 sent|22 CHARGING: 0 sent|40 NONE: 0 sent|47 PLUGGED: 0 sent|80 NONE: 0 sent|" "$(awk '{ printf "%s|", $0 }' "$S/steps.done")"
	eqv "two dialogs about the cable, two countdowns" "2 2" "$(shows "$PLUGTXT") $(shows "$CNTTXT")"
	check "plugged in during the countdown: said so" "$T/out" "power off: a cable was plugged in (PLUGGED), waiting until it is unplugged"
	eqv "one power-off command" "$POFF" "$(sent)"
	teardown
	fi
	if want S87; then
	for how in button key cancel-file off-file closed; do
		echo "== $SH S87: the user keeps the phone on while the cable is in ($how) -> BB10, nothing sent"
		setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		off_request 200 5000; charger PLUGGED
		case $how in
		button) plan "chooser_off stay" ;;
		key) steps "30 keydown" ;;
		cancel-file) steps "30 cancel" ;;
		off-file) steps "30 disable" ;;
		closed) steps "30 navclose" ;;
		esac
		run_boot $SH
		eqv "$how: nothing sent" "" "$(sent)"
		check "$how: result" "$R/last" "bbos: Android was turned off, the phone kept on ($how)"
		check "$how: nonce recorded as used" "$R/marker.seen" "^next=$NB$"
		[ ! -f "$R/run.pid" ] && ok "$how: run.pid deleted" || bad "$how: run.pid left"
		teardown
	done
	for kind in lock-first close-first; do
		echo "== $SH S87b: the phone locks during the wait and its dialog goes away ($kind) -> the wait goes on, the dialog is back after the unlock"
		setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		off_request 200 5000; charger PLUGGED
		if [ $kind = lock-first ]; then steps "20 passwordLocked" "25 navclose" "50 notLocked" "80 NONE"; else steps "20 navclose" "21 passwordLocked" "50 notLocked" "80 NONE"; fi
		run_boot $SH
		check "$kind: said so" "$T/out" "power-off dialog gone with the phone locked (passwordLocked), going on without it"
		eqv "$kind: the dialog about the cable twice, one countdown" "2 1" "$(shows "$PLUGTXT") $(shows "$CNTTXT")"
		check "$kind: nothing sent before the cable is out" "$S/steps.done" "^80 NONE: 0 sent$"
		eqv "$kind: one power-off command" "$POFF" "$(sent)"
		teardown
	done
	echo "== $SH S87c: the dialog about the cable closed with the back key -> the countdown still comes when the cable is out, and counts"
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	off_request 200 5000; charger PLUGGED; steps "20 backkey" "40 NONE"
	run_boot $SH
	check "the answer about the closed dialog came" "$T/out" "dialog< err::dialog not found with id: chooser_off_"
	eqv "one dialog about the cable, one countdown" "1 1" "$(shows "$PLUGTXT") $(shows "$CNTTXT")"
	eqv "one power-off command" "$POFF" "$(sent)"
	teardown
	echo "== $SH S87d: no cable, the phone is locked and the dialog with the countdown goes away -> turned off all the same"
	setup; emmc_setup marker; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	off_request 200 5000; charger NONE; navst passwordLocked; plan "chooser_off back"
	run_boot $SH
	check "said so" "$T/out" "power-off dialog gone with the phone locked (passwordLocked), going on without it"
	eqv "one power-off command" "$POFF" "$(sent)"
	teardown

	fi
	if want S88; then
	for bd in 0 1; do
		echo "== $SH S88: Android left an update (boot_dialog=$bd) -> the plan and the worker of the new release are taken, the worker runs, and the same start goes on to Android"
		setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		armed_once_tested; setkv "$R/settings" boot_dialog $bd; echo "settle_s=25" >> "$R/settings"
		android_fine; update_request 60 5000; echo 20 > "$S/up/ticks"
		m0=$(sha "$T/emmc/marker.img")
		run_boot $SH
		check "request read" "$T/out" "internal storage marker (next boot): update"
		check "nonce recorded as used" "$R/marker.seen" "^next=$NU$"
		check "the plan asked for with its length and sum" "$S/calls" "^emmc-update plan $up_l $up_p $T/addon/stage/plan$"
		check "the worker: this flow's pid, after common.sh, nothing changed yet" "$S/calls" "^worker run flow=own common=yes state=ready does=ok$"
		eqv "the worker ran once" 1 "$(grep -c '^worker ' "$S/calls")"
		check "a dialog says what goes on" "$T/mock/req" "BB10 is updating Android to 0.3.8-testkeys."
		check "with the step and how far it is" "$T/mock/req" "Step 2 of 5: Writing Android 0.3.8-testkeys: 64 of 176 MB"
		order "the dialog goes away before the start of Android is announced" "$T/mock/req" "chooser_update_.*\"}$" "chooser_choice"
		eqv "one pause before the work, none after it" 1 "$(grep -c "settle 25 s" "$T/out")"
		order "the worker, then the launch in the same start" "$S/calls" "^worker " "LAUNCHED"
		eqv "the update is on trial" trial "$(upstate)"
		eqv "fails counted from the new release's first start" 1 "$(val "$R/fails")"
		check "history" "$R/history" "update: Android 0.3.8-testkeys is in place (run)"
		[ ! -e "$R/update.go" ] && ok "the note for the second half is gone" || bad "update.go left"
		[ ! -e "$T/addon/stage" ] && ok "the stage folder is gone" || bad "stage/ left"
		eqv "marker.img unchanged by the boot chooser" "$m0" "$(sha "$T/emmc/marker.img")"
		echo "== $SH S88b: the next start, Android says it started fine -> the update is over (boot_dialog=$bd)"
		next_power_on boot2; rm -f "$T/sd0"; android_fine
		CMD=; RESP_CHOICE=bbos
		run_boot $SH
		check "said so" "$T/out" "update: Android 0.3.8-testkeys has started fine"
		no_update_left "over"
		check_not "the request does not count twice" "$S/calls" "^worker "
		if [ $bd = 0 ]; then check "BB10 as usual" "$R/last" "bbos: no chooser at boot"; else check "the chooser as usual" "$R/last" "bbos: chosen"; fi
		teardown
	done
	fi
	if want S89; then
	for how in timeout button keep locked gone; do
		echo "== $SH S89: the new release was started twice and never said it started fine ($how)"
		setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		bd=0; case $how in button | keep) bd=1 ;; esac
		armed_once_tested; setkv "$R/settings" boot_dialog $bd
		update_request 60 5000
		run_boot $SH
		eqv "$how: on trial after the first start" "trial 1" "$(upstate) $(val "$R/fails")"
		next_power_on boot2; rm -f "$T/sd0"
		run_boot $SH
		check "$how: BB10 came back early" "$T/out" "previous attempt: quick-fail"
		check "$how: one start without a word: once more" "$T/out" "update: one start without the started-fine marker, once more"
		check_not "$how: nothing asked yet" "$T/mock/req" "chooser_undo"
		check "$how: started by itself (boot_dialog=$bd)" "$S/calls" "LAUNCHED"
		eqv "$how: on trial after the second start" "trial 2" "$(upstate) $(val "$R/fails")"
		next_power_on boot3; rm -f "$T/sd0"
		case $how in
		button) plan "chooser_undo undo" ;;
		keep) plan "chooser_undo keep" ;;
		locked) navst passwordLocked ;;
		gone) echo ready > "$S/up/does" ;;
		esac
		run_boot $SH
		check "$how: asked" "$T/mock/req" "Android 0.3.8-testkeys does not start"
		if [ $how = locked ]; then check "locked: the log says what it waits for" "$T/out" "update: locked (passwordLocked), waiting for the unlock"
		else check_not "$how: no wait for an unlock" "$T/out" "waiting for the unlock"; fi
		case $how in
		keep)
			check_not "keep: nothing changed" "$S/calls" "^worker "
			eqv "keep: still on trial, so asked again" trial "$(upstate)"
			check_not "keep: Android not started" "$S/calls" "LAUNCHED" ;;
		gone)
			check "gone: tried" "$S/calls" "^worker undo flow=own common=yes state=trial does=ready$"
			check "gone: said what to do" "$T/mock/req" "Run the installer on the computer."
			check_not "gone: Android not started" "$S/calls" "LAUNCHED"
			next_power_on boot4; rm -f "$T/sd0"
			run_boot $SH
			check_not "gone: not asked again" "$T/mock/req" "chooser_undo"
			check_not "gone: not tried again" "$S/calls" "^worker " ;;
		*)
			check "$how: the worker puts the old release back" "$S/calls" "^worker undo flow=own common=yes state=trial does=ok$"
			check "$how: the dialog names the old release" "$T/mock/req" "BB10 is putting Android 0.3.7-testkeys back."
			no_update_left "$how"
			if [ $how = locked ]; then
				check "locked: Android waits for the unlock, as at every start" "$R/last" "bbos: still locked after 60 s (passwordLocked)"
				eqv "locked: no failed start counted" 0 "$(val "$R/fails")"
			else
				order "$how: then Android starts" "$S/calls" "^worker undo" "LAUNCHED"
				eqv "$how: fails counted anew" 1 "$(val "$R/fails")"
			fi ;;
		esac
		teardown
	done
	fi
	if want S89; then
	echo "== $SH S89b: the second start is the user's to refuse, and is not tried again without a start of Android in between"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; setkv "$R/settings" boot_dialog 0; update_request 60 5000
	run_boot $SH
	next_power_on boot2; rm -f "$T/sd0"; plan "chooser_choice bbos"
	run_boot $SH
	check "the countdown is there" "$T/mock/req" "chooser_choice"
	check_not "BB10 chosen: not started" "$S/calls" "LAUNCHED"
	next_power_on boot3; rm -f "$T/sd0"
	run_boot $SH
	check "BB10 as usual" "$R/last" "bbos: no chooser at boot"
	eqv "still on trial" "trial 1" "$(upstate) $(val "$R/fails")"
	CMD=go; run_boot $SH; CMD=
	eqv "started by hand" 2 "$(val "$R/fails")"
	next_power_on boot4; rm -f "$T/sd0"
	run_boot $SH
	check "asked after that one" "$T/mock/req" "Android 0.3.8-testkeys does not start"
	teardown
	echo "== $SH S89c: Restart to BB10, chosen in Android before its started-fine marker -> BB10"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; update_request 60 5000
	run_boot $SH
	next_power_on boot2; rm -f "$T/sd0"
	NB=$(newnonce); mslot 2 "b2dnext v1 bbos n=$NB t=$(token next-bbos "$NB")"
	run_boot $SH
	check "BB10, as chosen" "$R/last" "bbos: chosen in Android"
	check_not "not started" "$S/calls" "LAUNCHED"
	teardown
	fi
	if want S90; then
	for st in ready write place undo-write undo-place; do
		echo "== $SH S90: an update that was cut short (state=$st) goes on at the next start, without a marker"
		setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		armed_once_tested; setkv "$R/settings" boot_dialog 0
		echo cut > "$S/up/does"; echo ok >> "$S/up/does"
		update_request 60 5000
		run_boot $SH
		eqv "$st: cut short while the images were written" write "$(upstate)"
		check_not "$st: Android not started" "$S/calls" "LAUNCHED"
		setkv "$T/addon/update/state" state $st; chmod 600 "$T/addon/update/state"
		next_power_on boot2; rm -f "$T/sd0"
		case $st in ready) ;; *)
			CMD=go; run_boot $SH; CMD=
			check "$st: go is refused" "$T/out" "go stopped: an update of Android is not finished ($st)"
			check_not "$st: nothing launched by go" "$S/calls" "LAUNCHED"
			CMD=status; run_boot $SH; CMD=
			check "$st: status names it" "$T/out" "update from Android: $st (Android 0.3.7-testkeys -> 0.3.8-testkeys)" ;;
		esac
		: > "$S/calls"
		run_boot $SH
		w=run; case $st in undo-*) w=undo ;; esac
		check "$st: the worker goes on" "$S/calls" "^worker $w flow=own common=yes state=$st does=ok$"
		order "$st: then Android starts" "$S/calls" "^worker " "LAUNCHED"
		if [ $w = undo ]; then no_update_left "$st"; else eqv "$st: on trial" trial "$(upstate)"; fi
		teardown
	done
	echo "== $SH S90b: cut short, and a file of update/ has changed since -> not run; BB10 says what to do"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo cut > "$S/up/does"; update_request 60 5000
	run_boot $SH
	echo "# changed" >> "$T/addon/update/update.sh"
	next_power_on boot2; rm -f "$T/sd0"; plan "chooser_info ok"
	run_boot $SH
	check_not "the worker did not run" "$S/calls" "^worker "
	check "said why" "$T/out" "the files in update/ are not as they were left"
	check "a notice" "$T/mock/req" "The update of Android to 0.3.8-testkeys is not finished"
	check_not "Android not started" "$S/calls" "LAUNCHED"
	check "result" "$R/last" "bbos: the update of Android is not finished"
	teardown
	fi
	if want S91; then
	echo "== $SH S91: the worker fails before anything is changed -> a notice, and Android starts as it was"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; setkv "$R/settings" boot_dialog 0; echo ready > "$S/up/does"; update_request 60 5000; plan "chooser_info ok"
	run_boot $SH
	check "said why" "$T/out" "update: not put in place: UPDATE result=fail why=check"
	check "a notice" "$T/mock/req" "The update of Android was not put in place. Android stays as it is."
	no_update_left "failed before"
	check "Android starts" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S91b: it fails after the images were changed -> the old release is put back at once, and starts"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; setkv "$R/settings" boot_dialog 0; { echo write; echo ok; } > "$S/up/does"; update_request 60 5000
	run_boot $SH
	order "run, then undo" "$S/calls" "^worker run " "^worker undo flow=own common=yes state=write does=ok$"
	no_update_left "put back"
	check "history" "$R/history" "update: Android 0.3.7-testkeys is in place (undo)"
	check "Android starts" "$S/calls" "LAUNCHED"
	teardown
	for kind in nothing-kept undo-fails; do
		echo "== $SH S91c: it fails after the images were changed and cannot go back ($kind) -> BB10, a notice, and the next start tries again"
		setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
		armed_once_tested; echo write > "$S/up/does"; [ $kind = undo-fails ] || rm -f "$S/up/undo"
		update_request 60 5000; plan "chooser_info ok"
		run_boot $SH
		check "$kind: a notice" "$T/mock/req" "is not finished, so Android can't start."
		check_not "$kind: Android not started" "$S/calls" "LAUNCHED"
		check "$kind: result" "$R/last" "bbos: the update of Android is not finished (UPDATE result=fail why=write)"
		[ ! -f "$R/run.pid" ] && ok "$kind: run.pid deleted" || bad "$kind: run.pid left"
		w=write; [ $kind = undo-fails ] && w=undo-write
		eqv "$kind: state" $w "$(upstate)"
		echo ok > "$S/up/does"; next_power_on boot2; rm -f "$T/sd0"
		run_boot $SH
		order "$kind: the next start finishes it" "$S/calls" "^worker " "LAUNCHED"
		teardown
	done
	fi
	if want S92; then
	for kind in tok plan-changed length used no-file no-tool untrusted tool-changed; do
		echo "== $SH S92: an update that is not taken ($kind) -> nothing is changed"
		setup; emmc_setup marker; update_setup; RESP_CHOICE=bbos RESP_CHK=false RESP_WAIT=none
		armed_once_tested; update_request 60 5000; plan "chooser_info ok"
		took=0
		case $kind in
		tok) mslot 2 "b2dnext v1 update up=5000 plan=$up_p len=$up_l n=$NU t=$(token next-bbos "$NU")" ;;
		length) mslot 2 "b2dnext v1 update up=5000 plan=$up_p len=$((up_l + 1)) n=$NU t=$(token "next-update:5000:$up_p:$up_l" "$NU")" ;;
		used) echo "next=$NU" > "$R/marker.seen"; chmod 600 "$R/marker.seen" ;;
		plan-changed) echo x >> "$S/up/plan"; took=1 ;;
		no-file) rm -f "$S/up/files/update.sh"; took=1 ;;
		no-tool) rm -f "$T/addon/data/emmc-update"; mk_sums; took=1 ;;
		untrusted) echo "$T/addon/data/emmc-update" > "$S/untrusted.paths"; took=1 ;;
		tool-changed) echo "# changed" >> "$T/addon/data/emmc-update"; took=1 ;;
		esac
		run_boot $SH
		check_not "$kind: the worker did not run" "$S/calls" "^worker "
		no_update_left "$kind"
		if [ $took = 1 ]; then
			check "$kind: said so" "$T/mock/req" "The update of Android was not put in place."
			check "$kind: why, in the log" "$T/out" "update: not put in place: "
		else
			check_not "$kind: a marker that does not count is no update" "$T/mock/req" "Android update"
		fi
		check "$kind: the chooser" "$T/mock/req" "chooser_choice"
		teardown
	done
	fi
	if want S93; then
	echo "== $SH S93: the phone gets locked during the work -> the dialog is back after the unlock; a lock at the end does not stop the start of Android"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo 60 > "$S/up/ticks"; update_request 60 5000
	steps "10 passwordLocked" "10 navclose" "30 notLocked" "50 passwordLocked"
	run_boot $SH
	eqv "two dialogs about the update" 2 "$(grep -c '^id::chooser_update_' "$T/mock/req")"
	check "said why it goes on behind the lock screen" "$T/out" "update: on to Android (the phone was notLocked when the work began)"
	check "Android starts" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S93b: the phone was locked from the start -> the update is put in place, but Android waits for the unlock"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; update_request 60 5000; navst passwordLocked
	run_boot $SH
	eqv "on trial" trial "$(upstate)"
	check "waited for the unlock" "$R/last" "bbos: still locked after 60 s (passwordLocked)"
	check_not "Android not started" "$S/calls" "LAUNCHED"
	teardown
	echo "== $SH S93c: Hide and the back key only close the dialog"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; echo 30 > "$S/up/ticks"; update_request 60 5000; plan "chooser_update hide"
	run_boot $SH
	eqv "one dialog about the update" 1 "$(grep -c '^id::chooser_update_' "$T/mock/req")"
	eqv "on trial" trial "$(upstate)"
	check "Android starts" "$S/calls" "LAUNCHED"
	teardown
	fi
	if want S94; then
	echo "== $SH S94: a low battery without a charger -> it waits for one before anything is changed"
	setup; emmc_setup marker; update_setup; RESP_CHOICE=none RESP_CHK=false RESP_WAIT=none
	armed_once_tested; update_request 60 5000
	battery 12; echo "ChargerInfo::NONE" >> "$T/pps/battery"; steps "40 PLUGGED"
	run_boot $SH
	check "said so" "$T/mock/req" "The battery is at 12%. Connect the charger: BB10 then goes on with the update of Android."
	check "the charger came" "$S/steps.done" "^40 PLUGGED"
	check "then the worker" "$S/calls" "^worker run "
	eqv "on trial" trial "$(upstate)"
	teardown
	fi
done
echo "== result PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
