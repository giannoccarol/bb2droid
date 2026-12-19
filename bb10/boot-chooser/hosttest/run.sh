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
#   (a virtual clock: sleep advances date -t).
# Android's side of the card markers is not faked: q20-boot.sh boot-ok of the Android device tree (/a/q20-boot.sh, the file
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
exec /bin/sleep 0.02
EOF
	cat > "$T/bin/pathtrust" <<'EOF'
#!/bin/sh
echo "pathtrust $*" >> /tmp/chooser-test/s/calls
[ "${1:-}" = -t ] && { [ -f /tmp/chooser-test/s/untrusted ] && exit 1; exit 0; }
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
peek) v=$(cat $S/panel 2>/dev/null || echo 0x00000003); echo "PHYSMEM map-ro pa=0x00801614 len=0x4 calling"; echo "PHYSMEM rd 0x00801614 peek = $v"; echo "PHYSMEM RESULT rc=0 PEEK-OK" ;;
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
	( umask 077; echo "counter=0x1" > "$1"; echo "h=00" >> "$1" )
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
	echo "dname=$APPDN" > "$R/app"; echo "gid=950" >> "$R/app"
	chmod 600 "$R/boot.bundle" "$R/marker.key" "$R/settings" "$R/app"
	mk_sums
	# buttons, battery, brightness, lock
	{ echo "@status"; echo "bid_minus::b_up"; echo "bid_plus::b_up"; } > "$T/pps/buttons"
	battery 80
	{ echo "[n]@state"; echo "CurrentBrightness:n:10.732"; } > "$T/pps/display"
	navst notLocked
	: > "$T/pps/navc"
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
navst() { # lock state object. No argument = no attribute (unknown)
	{ echo "@state"; echo "backlightTimeoutSeconds::30"; if [ -n "${1:-}" ]; then echo "[n]isDeviceLocked::$1"; fi; } > "$T/pps/navst.t"
	mv "$T/pps/navst.t" "$T/pps/navst"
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
	export BB2DROID_CHOOSER_WDOG="$T/bin/watchdog" BB2DROID_CHOOSER_SLEEP="$T/bin/fsleep" BB2DROID_CHOOSER_RESETINFO="$T/reset_info"
	export BB2DROID_CHOOSER_AUTOC="$T/pps/autoc" BB2DROID_CHOOSER_AUTOO="$T/pps/autoo" BB2DROID_CHOOSER_CH="$T/ch" BB2DROID_CHOOSER_APPS="$T/apps" BB2DROID_CHOOSER_APPOWNER=0
	export BB2DROID_CHOOSER_HOOKC="$HC"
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
	if want S51; then
	echo "== $SH S51: export at the pet: tried at once and again after a failed try, no status first (a status first was too late on a phone)"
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
	echo "== $SH S51b: no MATCH in the tries at the pet -> status and the next pet, as before"
	setup; RESP_CHOICE=android RESP_CHK=false RESP_WAIT=none
	{ echo "30 MATCH"; echo "5 UNVERIFIED"; } > "$S/bide_plan"
	{ echo "29 UNVERIFIED"; echo "477 UNVERIFIED"; echo "476 UNVERIFIED"; echo "475 UNVERIFIED"; echo "474 UNVERIFIED"; echo "473 UNVERIFIED"; echo "477 MATCH"; } > "$S/export_plan"
	run_boot $SH
	check "rehearsal finished" "$T/out" "armed=0: rehearsal finished"
	check "said why it went to status" "$T/out" "no export at the pet after 6 tries"
	eqv "seven exports" 7 "$(grep -c 'tzwdt-state export' "$S/calls")"
	teardown

	fi
done
echo "== result PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
