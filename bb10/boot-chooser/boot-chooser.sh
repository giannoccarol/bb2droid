#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# boot-chooser.sh - the boot chooser: the BB10-side service that decides, once BB10 has booted, whether the phone stays on
# BB10 or is handed over to Android. Runs in a BB10 (QNX) root shell.
#
# Location: /var/addons/bb2droid/data/boot-chooser.sh. It is listed in data/trusted, so AutoRoot's btool registers it as
#   trusted at every boot.
#   At boot /var/addons/bb2droid/init/start.sh starts `boot` and `serve` detached (btool context, uid 0).
# By hand (root shell, after installation): sh /var/addons/bb2droid/data/boot-chooser.sh <command>
#   status              settings, state, tools, bundle, storage (card, or the map of the image files), battery, lock, app
#                       channel (changes nothing; with storage=emmc it records the map check's verdict in state/emmc.check)
#   probe               read only: buttons, brightness, lock (both paths), battery, card, TrustZone timer, panel reset
#                       line, reset cause codes
#   dialog-test [s]     show only the chooser and print the answer (no handoff; settings and the failure count stay)
#   wait-test [s]       test only the progress window (time-left updates, hide, cancel)
#   toast-test          one toast
#   wake-test           wake the screen, reading brightness and the panel reset line (0x00801614) before and after
#   set <key> <value>   change one setting (validated). Examples: set default bbos, set armed 1
#   disable | enable    turn off (state/disable, drop the privileged and physical-memory tools from the trust list,
#                       stop serve) / turn on
#   cancel              cancel a wait in progress (this boot stays on BB10), or end the wait of the final notice
#   reset               failure count 0, clear the attempt record and the autostart hook's start count
#   ok                  record the last Android boot as a success (failure count 0)
#   log [lines]         tail of boot.log (60 lines by default)
#   restart             a clean BB10 restart, as the power menu's Restart asks for one (refused while an Android flow runs)
#   go                  take the Android path now, without the chooser (a rehearsal when armed=0). Its final notice is a
#                       toast, so the process ends within seconds of the result. Over SSH, start it detached:
#                       trap "" HUP; ( sh .../boot-chooser.sh go >> /var/addons/bb2droid/state/boot.log 2>&1 < /dev/null & )
#   serve-restart       restart the app channel (serve): right after installation, after enable
#   boot | serve        (start.sh only) the boot flow / the resident loop that waits for app requests
#   hook-confirm        (start.sh only) the autostart hook's failsafe: after HOOK_OK_S seconds of BB10 running, the hook's
#                       start count is deleted (bb10/autostart-hook/README.md)
#
# Boot flow (boot): security check (root-only folders) -> settle_s pause -> verdict on the previous attempt (card markers
#   count only with the secret token; B2DNEXT.TXT, or with storage=emmc the next-boot marker of marker.img, is read and
#   deleted) -> with boot_dialog=0 (the default) the flow ends here: BB10 stays, no dialog, no lock wait, no preflight,
#   and nothing starts Android (not auto=1, not default=android, not a next-boot marker that says android). Android is
#   then started only by `go` or by the app's go request.
#   Before that, with either boot_dialog: when Android was turned off (its power-off request in marker.img, storage=emmc),
#   BB10 turns the phone off after a dialog with a countdown, once no cable is plugged in (power_off).
#   With boot_dialog=1: lock state (navigator/state isDeviceLocked: wait while locked, or with locked_ok=1 go on behind
#   the lock screen; never proceed automatically when unknown) -> preflight (sha256 of tools and bundle, trust, card
#   signature or, with storage=emmc, the map of the image files, battery) -> chooser as a BB10 system dialog -> done if
#   BB10.
#   If Android: raise the failure count first and sync -> handoff-loader info (+ self-tests, once per executable cksum) -> reserve
#   preserved memory bb2droid_trace and bb2droid_park -> (recheck bundle and handoff-loader sha256) handoff --check -> wait for the first stock
#   TrustZone watchdog pet (progress window) -> tzwdt-state export (MATCH, left_s >= min_left_export, result copied to a
#   root-only place) -> (recheck) handoff --dry -> wake the screen, panel 0x3 -> watchdog -d 4, SSBI 0x2b1 = 0x46 ->
#   start reading the card -> (recheck) (only when armed=1) handoff-loader handoff.
#   With armed=0 it stops just before that and undoes everything (rehearsal).
#   storage=emmc (settings, written by the installer): Android's images are files in BB10's data partition instead of the card.
#   The preflight and the recheck right before the launch (or the rehearsal's end) run emmc-map and compare its map with
#   state/emmc.map; the rechecks before the check and the dry run, which write nothing to the eMMC, compare only the
#   sha256 values (about 10 s each saved). At boot the preflight's map is made in the background from the first line on and
#   its verdict is taken before any step towards Android (emmc_bg_start). There are no card markers and no card read. When the
#   installed map lists marker.img (installer/phone/emmc.sh), Android's markers are read from it instead (see "markers on the
#   internal storage"); BB10 only reads that file.
#   A launch that comes back with HANDOFF-ABORTED-CPU1-NOT-PARKED (nothing was switched) is repeated in the same watchdog
#   window, from the card marker on, up to launch_retries times while the time left allows it (launch_again).
# App (serve): the boot chooser app (uid 100, its own gid) writes requests to /pps/services/bb2droid/request
#   (root:<app gid> 0620). Requests of the full-screen app: hello refresh seen go cancel set reset choose. Each is checked
#   here for format, allow-list and value range; for go, the detached "go app" process takes the Android path only after
#   it has checked the lock (notLocked only), battery, tools, bundle sha256 and card (or the map) again.
#   Progress (step, times, seconds left, recent log, result) is written to status (root:<app gid> 0640) by st_put. While the app is in front (state/app.fg) no
#   progress window or final notice dialog is shown: the app screen carries the same content.
#
# Writes to: /var/addons/bb2droid (installed files data/, start-up init/, state state/ - all 0700 root),
#   /pps/services/bb2droid (app channel), /var/rootdata/bb2droid/chooser-tzwdt.txt (tzwdt-state accepts only that folder; the file
#   is copied to state/ and deleted at once), with storage=sd the markers on card partition 1 (writes B2DTRY.TXT; deletes
#   B2DOK.TXT, B2DNEXT.TXT, B2DTRY.TXT); deletes the autostart hook's start count /var/rootdata/bb2droid-autostart-hook.count.
#   Test phones only: with devmode_on=1 one enable command to /pps/system/development/control at boot (Development Mode on).
#   With storage=emmc the image files in /var/bb2droid/emmc are only mapped (emmc-map map reads file-system metadata), and
#   marker.img is only read (state/marker.seen records which of its markers were used).
#   Nothing trusted is kept under the mode-777 /var/rootdata.
#   Never writes to the boot areas, OS slots, qcnv or the eMMC. What handoff-loader, pmem-object and physmem-read do is described in
#   their own READMEs.
# QNX shell limits: no printf, head, tr, od, xargs, find, grep -o, sed -E, $((0x..)). sleep is /usr/bin/sleep.
# Output: every line starts with "<time> ". start.sh appends the output of boot and serve to state/boot.log.

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
umask 077

A=/var/addons/bb2droid
S=$A/state
RUNDIR=/var/rootdata/bb2droid
DLG=/pps/services/dialog/system-control
NAVC=/pps/system/navigator/control
NAVST=/pps/services/navigator/state
BTN=/pps/system/buttons/status
BATT=/pps/services/BattMgr/status
DISP=/pps/services/backlight/display0/state
AUTOC=/pps/services/automation/navigator/control
AUTOO=/pps/services/automation/navigator/output
# Development Mode (devmode_on=1): coreServices2's state object and its command object
DEVMODE=/pps/system/development/devmode
DEVC=/pps/system/development/control
# restart: coreServices2's shutdown service
SHUTC=/pps/services/power/shutdown/control
CH=/pps/services/bb2droid
PPSW='?wait,delta'
PPSNP='?nopersist'
APPS=/apps
APPOWNER=89
APPID=org.bb2droid.bootchooser
SDDEV=/dev/emmc/sd0
SDMNT=/accounts/1000/removable/sdcard
# storage=emmc: the folder of Android's image files in BB10's data partition (user0), and user0's first sector on the eMMC
EMMC_DIR=/var/bb2droid/emmc
EMMC_OFFSET=2883584
PT=/proc/boot/pathtrust
WDOG=/proc/boot/watchdog
# BB10's power manager and the two requests its own USB driver writes there (libpower-qpmic.so.1, QpmicUsbVoteForClocks):
# the phone's USB controller with its clocks and supplies on, and off
NPA=/dev/npa
USB_ON='usb:persistent /devcfg/usb/1 5 45'
USB_OFF='usb:persistent /devcfg/usb/1 4 0'
SLEEP=/usr/bin/sleep
RESETINFO=/tmp/reset_info.txt
URND=/dev/urandom
# the autostart hook's start count (written by the hook as the stock app's user, only ever deleted here) and the time
# BB10 has to keep running after the boot chain reached this add-on for its start to count as healthy
HOOKC=/var/rootdata/bb2droid-autostart-hook.count
HOOK_OK_S=600
TEST=0
DLGMOCK=
# Hooks for the host test (host-test.sh) only. The installed copy (called from under /var/addons/) ignores these variables.
case $0 in
/var/addons/*) ;;
*)
	if [ "${BB2DROID_CHOOSER_TEST:-0}" = 1 ]; then
		TEST=1
		PATH=${BB2DROID_CHOOSER_PATH:-$PATH}
		A=${BB2DROID_CHOOSER_A:-$A}; S=${BB2DROID_CHOOSER_S:-$A/state}; RUNDIR=${BB2DROID_CHOOSER_RUNDIR:-$RUNDIR}
		DLG=${BB2DROID_CHOOSER_DLG:-$DLG}; NAVC=${BB2DROID_CHOOSER_NAVC:-$NAVC}; NAVST=${BB2DROID_CHOOSER_NAVST:-$NAVST}; BTN=${BB2DROID_CHOOSER_BTN:-$BTN}
		BATT=${BB2DROID_CHOOSER_BATT:-$BATT}; DISP=${BB2DROID_CHOOSER_DISP:-$DISP}
		AUTOC=${BB2DROID_CHOOSER_AUTOC:-$AUTOC}; AUTOO=${BB2DROID_CHOOSER_AUTOO:-$AUTOO}
		DEVMODE=${BB2DROID_CHOOSER_DEVMODE:-$DEVMODE}; DEVC=${BB2DROID_CHOOSER_DEVC:-$DEVC}; NPA=${BB2DROID_CHOOSER_NPA:-$NPA}; SHUTC=${BB2DROID_CHOOSER_SHUTC:-$SHUTC}
		CH=${BB2DROID_CHOOSER_CH:-$CH}; PPSW=; PPSNP=; APPS=${BB2DROID_CHOOSER_APPS:-$APPS}; APPOWNER=${BB2DROID_CHOOSER_APPOWNER:-$APPOWNER}
		SDDEV=${BB2DROID_CHOOSER_SDDEV:-$SDDEV}; SDMNT=${BB2DROID_CHOOSER_SDMNT:-$SDMNT}; EMMC_DIR=${BB2DROID_CHOOSER_EMMC:-$EMMC_DIR}
		PT=${BB2DROID_CHOOSER_PT:-$PT}; WDOG=${BB2DROID_CHOOSER_WDOG:-$WDOG}; SLEEP=${BB2DROID_CHOOSER_SLEEP:-$SLEEP}
		RESETINFO=${BB2DROID_CHOOSER_RESETINFO:-$RESETINFO}; URND=${BB2DROID_CHOOSER_URND:-$URND}; HOOKC=${BB2DROID_CHOOSER_HOOKC:-$HOOKC}
		# dialog mock: sent messages are appended to $DLGMOCK/req; replies are read from $DLGMOCK/resp, which is then deleted
		DLGMOCK=${BB2DROID_CHOOSER_DLGMOCK:-}
	fi
	;;
esac
export PATH

DATA=$A/data
# own path, for calling itself as a child process (serve -> go app, serve-restart). On the phone only the installed copy
SELF=$DATA/boot-chooser.sh
[ "$TEST" = 1 ] && SELF=$0
CPU=$DATA/handoff-loader
PMEM=$DATA/pmem-object
BIDE=$DATA/tzwdt-state
PHYS=$DATA/physmem-read
SUM=$DATA/sha256-file
SUMS=$DATA/sums
CFG=$S/settings
STEPS=$S/steps.log
CPULOG=$S/handoff.log
BUNDLE=$S/boot.bundle
BIDES=$S/tzwdt.txt
# H of the last MATCH export (fork): lets tzwdt-state export between two stock pets (VERIFIED-H)
VHF=$S/tzwdt.h
MKEY=$S/marker.key
APPF=$S/app
# storage=emmc: the map tool, the installed map (a copy of the one in the boot bundle's ramdisk) and the last check's verdict
EMAP=$DATA/emmc-map
EMAPF=$S/emmc.map
EMCHK=$S/emmc.check
# storage=emmc: the files of the installed map (emmc_files) and the marker file Android writes (BB10 only reads it), and the
#   nonces of the markers already used
EMMC_FILES="system vendor userdata firmware"
EMMC_MARKER=0
EMARK=$EMMC_DIR/marker.img
MSEEN=$S/marker.seen
# the boot flow's map made in the background (emmc_bg_start): its output, the tool's pid and its exit status
EBG_OUT=$S/out.emmc-map.bg
# How long one `emmc-map map` may take before it is killed (exit 137), and a killed map is made once more before the
#   internal storage counts as failed (fork, 2026-12-13): the map takes 7 to 18 s at boot, but six minutes after one start
#   of BB10 it took longer than the 30 s it had until then, and the automatic start refused Android with files that were fine.
EMMC_MAP_S=60
EBG_PID=$S/.emappid
EBG_RC=$S/.emaprc
EBG=0
EMMC_LATE=0
BIDEF=$RUNDIR/chooser-tzwdt.txt
NL='
'

say() { print -r - "$(now) $*"; }
now() { date '+%Y-%m-%d %H:%M:%S'; }
epoch() { date -t 2>/dev/null; }
sum_of() { cksum < "$1" 2>/dev/null | awk '{print $1 ":" $2}'; }
boot_of() { pidin info 2>/dev/null | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^BootTime:/) { s = $(i + 1); for (j = i + 2; j <= NF; j++) s = s "_" $j; print s; exit } }'; }
# no leading zeros except "0" itself (pdksh arithmetic reads 08 and 09 as octal and stops)
is_uint() { case $1 in "" | *[!0-9]*) return 1 ;; 0) return 0 ;; 0*) return 1 ;; esac; [ ${#1} -le 7 ]; }
in_rng() { is_uint "$1" && [ "$1" -ge "$2" ] && [ "$1" -le "$3" ]; }
is_hex8() { case $1 in [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) return 0 ;; esac; return 1; }
is_epoch() { case $1 in "" | *[!0-9]* | 0*) return 1 ;; esac; [ ${#1} -le 12 ]; }
is_hex64() { case $1 in "" | *[!0-9a-f]*) return 1 ;; esac; [ ${#1} = 64 ]; }
# pid file = "<pid> <BootTime>". A file from a previous boot (the pid may be reused after a reboot) counts as not alive
pid_of() { awk 'NR == 1 { print $1 }' "$1" 2>/dev/null; }
alive() {
	[ -s "$1" ] || return 1
	al_p=$(awk 'NR == 1 { print $1 " " $2 }' "$1" 2>/dev/null)
	[ "${al_p#* }" = "$BOOT" ] || return 1
	kill -0 "${al_p%% *}" 2>/dev/null
}

# value of one attribute of a PPS object. $1 file, $2 attribute name
pps_get() {
	[ -r "$1" ] || return 0
	cat "$1" 2>/dev/null | pps_attr "$2"
}
# one attribute from PPS text on standard input (the value of "[n]name:type:value")
pps_attr() {
	awk -v k="$1" '{
		l = $0
		if (substr(l, 1, 1) == "[") { b = index(l, "]"); if (b > 0) l = substr(l, b + 1) }
		i = index(l, ":"); if (i == 0) next
		if (substr(l, 1, i - 1) != k) next
		r = substr(l, i + 1); j = index(r, ":"); print substr(r, j + 1); exit
	}'
}

# last line starting with the prefix
last_line() { awk -v p="$2" 'index($0, p) == 1 { v = $0 } END { print v }' "$1" 2>/dev/null; }
# value of "key=value" within one line (up to the next blank)
field() { print -r - "$1" | awk -v k="$2" '{ for (i = 1; i <= NF; i++) if (index($i, k) == 1) { print substr($i, length(k) + 1); exit } }'; }
# value from a key=value file
kv() { [ -r "$1" ] || return 0; awk -v k="$2" '{ i = index($0, "="); if (i > 1 && substr($0, 1, i - 1) == k) v = substr($0, i + 1) } END { print v }' "$1"; }

# ---------------------------------------------------------------- permissions (root of trust)
# Everything trusted lives under /var/addons/bb2droid (0700 root). Owner and mode are checked with ls -ldn before use,
#   because /var/rootdata is mode 777 and anything kept there could be replaced by any process.
perm_of() { ls -ldn "$1" 2>/dev/null | awk 'NR == 1 { print $1 " " $3 " " $4 }'; }
# root-only directory: owned by root, drwx------, no ACL (a '+' after the mode does not match)
sec_dir() {
	sd_p=$(perm_of "$1")
	case $sd_p in "drwx------ 0 "*) return 0 ;; esac
	SEC_WHY="permissions of $1 are ${sd_p:-missing} (must be drwx------ root)"; return 1
}
# directory owned by root, not group/other writable, no ACL (/var/rootdata/bb2droid = 0755 root)
sec_dir_nw() {
	sd_p=$(perm_of "$1")
	case $sd_p in d????[!w]??[!w]?" 0 "*) return 0 ;; esac
	SEC_WHY="permissions of $1 are ${sd_p:-missing} (must be root-owned, not group/other writable)"; return 1
}
# regular file owned by root, not group/other writable, no ACL
sec_file() {
	sf_p=$(perm_of "$1")
	case $sf_p in -????[!w]??[!w]?" 0 "*) return 0 ;; esac
	SEC_WHY="permissions of $1 are ${sf_p:-missing} (must be a root-owned file, not group/other writable)"; return 1
}
# The run folder /var/rootdata/bb2droid (the only folder tzwdt-state writes to): owned by root and write-protected, and its parent (/var/rootdata) must be in
# a state where nobody else can rename the run folder away (not group/other writable, or sticky). On a stock phone /var/rootdata is
# drwxrwxrwx without the sticky bit: left like that, someone could swap the folder before tzwdt-state writes and plant a
# symlink, making root truncate an arbitrary file.
rundir_safe() {
	sec_dir_nw "$RUNDIR" || return 1
	ts_par=${RUNDIR%/*}
	ts_p=$(perm_of "$ts_par")
	case $ts_p in
	d????????[tT]" 0 "*) return 0 ;;
	d????[!w]??[!w]?" 0 "*) return 0 ;;
	esac
	SEC_WHY="$ts_par is ${ts_p:-missing}: world-writable without the sticky bit, so the run folder could be swapped (as root: chmod +t $ts_par)"
	return 1
}
base_ok() {
	for bd in "$A" "$DATA" "$A/init" "$S"; do sec_dir "$bd" || return 1; done
	return 0
}

# ---------------------------------------------------------------- integrity (sha256 = data/sha256-file)
# data/sums (written only by the installer, 0600): name=<sha256>:<size>. sha256-file itself is sha256-file=<cksum>:<size> (+ trust).
# sha256-file runs only once its trust registration is confirmed (trying to execute an untrusted file blocks that file for the rest of the boot)
sum_ready() { [ -x "$SUM" ] && "$PT" -t "$SUM" > /dev/null 2>&1; }
sha_of() { sum_ready || return 0; "$SUM" "$1" 2>/dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 && index($3, "size=") == 1 { print substr($2, 8) ":" substr($3, 6) }'; }
sum_ok() {
	SUM_WHY=
	[ -f "$SUM" ] || { SUM_WHY="tool sha256-file is missing"; return 1; }
	sec_file "$SUM" || { SUM_WHY=$SEC_WHY; return 1; }
	sec_file "$SUMS" || { SUM_WHY=$SEC_WHY; return 1; }
	sk_w=$(kv "$SUMS" sha256-file)
	[ -n "$sk_w" ] && [ "$(sum_of "$SUM")" = "$sk_w" ] || { SUM_WHY="tool sha256-file cksum $(sum_of "$SUM") != installed ${sk_w:-none}"; return 1; }
	"$PT" -t "$SUM" > /dev/null 2>&1 || { SUM_WHY="tool sha256-file is not trusted (pathtrust)"; return 1; }
	return 0
}
# name path: is it a root file whose sha256:size equals the value in sums
vf() {
	VF_WHY=
	sec_file "$2" || { VF_WHY=$SEC_WHY; return 1; }
	vf_w=$(kv "$SUMS" "$1")
	is_hex64 "${vf_w%%:*}" || { VF_WHY="$1 has no sha256 in sums"; return 1; }
	vf_h=$(sha_of "$2")
	[ -n "$vf_h" ] && [ "$vf_h" = "$vf_w" ] || { VF_WHY="$1 sha256 ${vf_h:-unreadable} != installed $vf_w"; return 1; }
	return 0
}

# ---------------------------------------------------------------- settings
# If a key appears more than once, the last line wins.
cfg_raw() {
	[ -r "$CFG" ] || return 0
	awk -v k="$1" '
		/^[ \t]*#/ { next }
		{
			i = index($0, "="); if (i < 2) next
			kk = substr($0, 1, i - 1); gsub(/[ \t]/, "", kk)
			if (kk != k) next
			vv = substr($0, i + 1); j = index(vv, "#"); if (j > 0) vv = substr(vv, 1, j - 1)
			gsub(/[ \t\r]/, "", vv); last = vv; seen = 1
		}
		END { if (seen) print last }' "$CFG" 2>/dev/null
}
cfg_num() { # variable key min max default
	v=$(cfg_raw "$2")
	if [ -n "$v" ] && ! in_rng "$v" "$3" "$4"; then CFG_BAD="$CFG_BAD $2=$v"; v=; fi
	[ -n "$v" ] || v=$5
	eval "$1=\$v"
}
cfg_word() { # variable key default allowed-values...
	cw_var=$1; cw_key=$2; cw_def=$3; shift 3
	v=$(cfg_raw "$cw_key"); cw_ok=0
	for a in "$@"; do [ "$v" = "$a" ] && cw_ok=1; done
	if [ $cw_ok = 0 ]; then [ -n "$v" ] && CFG_BAD="$CFG_BAD $cw_key=$v"; v=$cw_def; fi
	eval "$cw_var=\$v"
}
load_cfg() {
	CFG_BAD=
	cfg_word DEFAULT default android android bbos
	cfg_word CAUTO auto 1 1 0
	# 0 (the default, also for a file without the key): BB10 boots without a chooser and nothing starts Android at boot
	cfg_word BOOT_DIALOG boot_dialog 0 0 1
	cfg_num COUNTDOWN countdown 3 120 10
	cfg_word SKIPKEY skip_key bid_minus bid_minus bid_plus none
	cfg_word ARMED armed 0 0 1
	v=$(cfg_raw pmem); is_hex8 "$v" || { [ -n "$v" ] && CFG_BAD="$CFG_BAD pmem=$v"; v=bfefb000; }; PMEM_PA=$v
	v=$(cfg_raw park); is_hex8 "$v" || { [ -n "$v" ] && CFG_BAD="$CFG_BAD park=$v"; v=bff7b000; }; PARK_PA=$v
	cfg_num MAX_FAILS max_fails 1 9 2
	cfg_num QUICK_FAIL_S quick_fail_s 0 86400 1500
	cfg_word SELFTEST selftest once once boot
	cfg_num MIN_LEFT_EXPORT min_left_export 420 480 455
	cfg_num LAUNCH_MIN_LEFT launch_min_left 60 480 420
	cfg_word VERIFIED_H verified_h 1 0 1
	cfg_num MIN_LEFT_EXPORT_VH min_left_export_vh 90 480 150
	cfg_num LAUNCH_MIN_LEFT_VH launch_min_left_vh 60 480 90
	cfg_num TZ_CYCLES tz_cycles 1 3 2
	cfg_num SETTLE_S settle_s 0 300 25
	cfg_num ASK_TIMEOUT ask_timeout 10 3600 600
	cfg_num MIN_BATTERY min_battery 0 100 15
	cfg_num SD_PREFETCH_S sd_prefetch_s 1 10 2
	cfg_num DRY_TRIES dry_tries 1 5 3
	cfg_num LAUNCH_RETRIES launch_retries 0 2 2
	# 0 = the loader's two threads keep the priority they are started with. 11..20 = handoff-loader --prio (dry run and launch)
	cfg_word LOADER_PRIO loader_prio 0 0 11 12 13 14 15 16 17 18 19 20
	PRIO_ARGS=; [ "$LOADER_PRIO" = 0 ] || PRIO_ARGS="--prio $LOADER_PRIO"
	cfg_word COUNTDOWN_UPDATE countdown_update 1 1 0
	cfg_num UNLOCK_WAIT_S unlock_wait_s 10 3600 900
	# test phones only (1): the boot flow and its automatic start go on while the lock screen is up (an unknown lock state
	# still never starts Android by itself)
	cfg_word LOCKED_OK locked_ok 0 0 1
	# test phones only (1): switch Development Mode on again at every boot (devmode_up)
	cfg_word DEVMODE_ON devmode_on 0 0 1
	cfg_num CONFIRM_TIMEOUT confirm_timeout 10 300 60
	cfg_word DIALOG_ICON dialog_icon 0 0 1
	# confirmation after the app's Start Android: app = only the confirmation on the app screen, system = once more with a system dialog (which an app cannot imitate)
	cfg_word GO_CONFIRM go_confirm app app system
	# at the boot choice, launch the app so the choice is made on its screen (1). If the app is not in front within 6 s, the dialog is used
	cfg_word BOOT_APP boot_app 0 0 1
	# where Android's images are, written by the installer (not changed with set or from the app): sd = the microSD card (also
	# when there is no line), emmc = files in BB10's data partition. Another value is not replaced by a default: the preflight
	# stops with STORAGE_WHY
	v=$(cfg_raw storage); STORAGE_WHY=
	case $v in
	"" | sd) STORAGE=sd ;;
	emmc) STORAGE=emmc ;;
	*) STORAGE=bad; STORAGE_WHY="storage setting is not sd or emmc (storage=$(s_clean "$v"))" ;;
	esac
	# a default= that is not accepted (for example ask, which older development versions read) never becomes android:
	# BB10 and no automatic start, whatever auto= says. Only a file without the key gets the default android
	AUTO_CFG=$CAUTO; DEFAULT_BAD=
	case " $CFG_BAD " in *" default="*) DEFAULT=bbos; AUTO_CFG=0; DEFAULT_BAD=1 ;; esac
	[ -n "$CFG_BAD" ] && say "config: rejected values (defaults used):$CFG_BAD"
	[ -n "$DEFAULT_BAD" ] && say "config: default= is not android or bbos: BB10 is the default and automatic start is off"
	return 0
}
# change one key atomically (drop every old line of that key, append the new line)
cfg_set() {
	sec_dir "$S" || return 1
	{
		[ -r "$CFG" ] && awk -v k="$1" '{ i = index($0, "="); kk = (i > 1) ? substr($0, 1, i - 1) : ""; gsub(/[ \t]/, "", kk); if (kk != k) print }' "$CFG"
		print -r - "$1=$2"
	} > "$CFG.new" && chmod 600 "$CFG.new" && mv -f "$CFG.new" "$CFG" && sync
}

# ---------------------------------------------------------------- state
get_fails() { gf=0; [ -r "$S/fails" ] && gf=$(cat "$S/fails" 2>/dev/null); is_uint "$gf" || gf=0; print -r - "$gf"; }
put_fails() { print -r - "$1" > "$S/fails.new" && mv -f "$S/fails.new" "$S/fails"; sync; }
result() { print -r - "t=$(now) boot=$BOOT $*" > "$S/last.new" && mv -f "$S/last.new" "$S/last"; print -r - "t=$(now) boot=$BOOT $*" >> "$S/history"; sync; }

ATT_ON=0
ATT_NONCE=
att_write() {
	{
		print -r - "stage=$1"
		print -r - "epoch=$ATT_EPOCH"
		print -r - "launch_epoch=$ATT_LAUNCH"
		print -r - "fails_before=$ATT_FB"
		print -r - "nonce=$ATT_NONCE"
		print -r - "boot=$BOOT"
		print -r - "t=$(now)"
	} > "$S/attempt.new" && mv -f "$S/attempt.new" "$S/attempt"
	sync
}
# a new nonce per attempt (the card marker tokens are bound to it): sha256 of 32 bytes of urandom, via sha256-file
new_nonce() {
	sum_ready || return 1
	for nn_src in "$URND" /dev/random; do
		nn=$("$SUM" -n 32 "$nn_src" 2>/dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }')
		is_hex64 "$nn" && { print -r - "$nn"; return 0; }
	done
	return 1
}
# The moment Android is chosen, before any risky step: failure count +1 and the attempt record go to disk.
att_begin() {
	ATT_FB=$(get_fails); ATT_EPOCH=$(epoch); ATT_LAUNCH=
	ATT_NONCE=$(new_nonce) || { ATT_NONCE=; say "could not make a nonce (a success marker on the card cannot be accepted)"; }
	put_fails $((ATT_FB + 1)); ATT_ON=1; att_write safe:start
}
att_stage() { [ "$ATT_ON" = 1 ] && att_write "$1"; return 0; }
# Only after a safe retreat within this boot (the phone is alive): restore the count and delete the record.
att_undo() { [ "$ATT_ON" = 1 ] || return 0; put_fails "$ATT_FB"; rm -f "$S/attempt"; sync; ATT_ON=0; }

# ---------------------------------------------------------------- running tools (with a time limit)
# run_tool <seconds> <name> <command...>: output goes to $S/out.<name> (OUTF), exit code to RC (137 on timeout).
#   RT_TICK, when set, is called every second meanwhile.
RT_TICK=
run_tool() {
	rt_tmo=$1; OUTF=$S/out.$2; shift 2
	rm -f "$S/.rc" "$S/.pid" "$OUTF"
	(
		"$@" > "$OUTF" 2>&1 < /dev/null &
		rt_cp=$!
		print -r - "$rt_cp" > "$S/.pid"
		wait $rt_cp
		print -r - "$?" > "$S/.rc"
	) 5<&- 6<&- < /dev/null > /dev/null 2>&1 &
	rt_sp=$!
	rt_w=0
	while [ ! -s "$S/.rc" ] && [ $rt_w -lt $rt_tmo ]; do
		$SLEEP 1
		rt_w=$((rt_w + 1))
		[ -n "$RT_TICK" ] && $RT_TICK
	done
	if [ -s "$S/.rc" ]; then
		RC=$(cat "$S/.rc")
		wait $rt_sp 2>/dev/null
	else
		# a process stopped with interrupts masked does not even get SIGKILL. Do not wait for it.
		[ -s "$S/.pid" ] && kill -9 "$(cat "$S/.pid")" 2>/dev/null
		RC=137
	fi
	rm -f "$S/.rc" "$S/.pid"
}
show_out() { [ -f "$OUTF" ] && awk '{ print "    " $0 }' "$OUTF"; }

# One handoff-loader step. A table change in progress (REFUSED-TABLE-UNSTABLE, rc 3) means it backed out before entering the critical section, so it is retried up to 3 times.
# Steps without masking (info, mmucycle1, check) retry rc 3 and 4 up to 3 times (the first mmucycle1 run sometimes reports verify_bad_words).
cpu_step() { # name timeout handoff-loader-arguments...
	cs_name=$1; cs_tmo=$2; shift 2
	cs_try=1
	while :; do
		say "step $cs_name begin try=$cs_try: handoff-loader -l $CPULOG $*"
		run_tool "$cs_tmo" "$cs_name" "$CPU" -l "$CPULOG" "$@"
		show_out
		RES=$(last_line "$OUTF" "LOADER RESULT")
		say "step $cs_name end rc=$RC ${RES:-(no RESULT line)}"
		[ "$RC" = 0 ] && break
		[ $cs_try -ge 3 ] && break
		case $cs_name:$RC in
		info:3 | info:4 | mmucycle1:3 | mmucycle1:4 | check:3 | check:4) ;;
		*:3) case $RES in *REFUSED-TABLE-UNSTABLE*) ;; *) break ;; esac ;;
		*) break ;;
		esac
		cs_try=$((cs_try + 1))
	done
	[ "$RC" = 0 ] && print -r - "pass $cs_name bin=$CPUSUM boot=$BOOT t=$(now)" >> "$STEPS"
	[ "$RC" = 0 ]
}
# Record that a step passed with this executable (cksum): this script's steps.log, or the handoff-steps.log that the loader's loader-stage.sh writes when the steps are run by hand (same cksum = same code).
# handoff-steps.log is under the mode-777 /var/rootdata, so it is trusted only when the run folder and that file are root-owned and write-protected.
st_passed() {
	awk -v n="$1" -v b="bin=$CPUSUM" '$1 == "pass" && $2 == n && $3 == b { f = 1 } END { exit f ? 0 : 1 }' "$STEPS" 2>/dev/null && return 0
	rundir_safe && sec_file "$RUNDIR/handoff-steps.log" || return 1
	awk -v n="name=$1" -v b="bin=$CPUSUM" '$1 == "LOADER" && $2 == "step" && $3 == "end" && $4 == n && $5 == "rc=0" && $6 == b { f = 1 } END { exit f ? 0 : 1 }' "$RUNDIR/handoff-steps.log" 2>/dev/null
}

# ---------------------------------------------------------------- dialogs (BB10 system dialog PPS)
# Protocol of /pps/services/dialog/system-control, the object the stock shell scripts and libbps
#   (dialog_show/update/cancel) talk to: write a message, then read the reply from the same descriptor (polled once a
#   second with `cat <&5`). Buttons carry a "context" and the reply names the pressed one in
#   resp_obj.responseBtnContext. Toasts use the class ToastBase.
#   show   = msg::show / id::<id> / dat:json:{"className":..,"desc_obj":{..}}   (err if the same id is still alive -> a new id for every show)
#   update = msg::update / dat:json:{"id":"<id>","desc_obj":{..}}                (no reply on success, err::dialog not found for an unknown id)
#   cancel = msg::cancel / dat:json:{"id":"<id>"}                                  (no reply)
#   button reply = dat:json:{"resp_obj":{..,"responseBtnContext":"..",..}} / id::<id> / res::show (the server then closes it itself)
#   When the navigator closes it: err::dialog cancelled by navigator. The back key, a timeout and cancel give no reply.
# An app cannot write to this object (stock pps.conf: services/dialog/system-control 89:0 0660 plus ACLs for a few system uids).
# One descriptor (5) stays open: messages go out on it and replies are read from it. Closing it may make the server drop that connection's dialogs (assumed).
DLG_ON=0
DLG_SHAPE=full
DLG_SEQ=0
dlg_open() {
	[ "$DLG_ON" = 1 ] && return 0
	[ -n "$DLGMOCK" ] && { DLG_ON=1; return 0; }
	[ -e "$DLG" ] || { say "dialog: $DLG is missing"; return 1; }
	exec 5<> "$DLG" || { say "dialog: could not open $DLG"; return 1; }
	DLG_ON=1
}
dlg_close() { [ "$DLG_ON" = 1 ] && [ -z "$DLGMOCK" ] && exec 5<&-; DLG_ON=0; }
# finishing: keep the descriptor open for $1 seconds (or until the reply for id $2) so a notice or toast stays visible, then close it, delete run.pid and exit
finish() { dlg_hold "${1:-0}" "$2"; [ "$(pid_of "$S/run.pid")" = "$$" ] && rm -f "$S/run.pid"; exit 0; }
dlg_write() { # message (lines joined with NL) - one print = one write
	dlg_open || return 1
	if [ -n "$DLGMOCK" ]; then [ -f "$DLGMOCK/noshow" ] && return 1; print -r - "$1${NL}----" >> "$DLGMOCK/req"; return 0; fi
	print -r - "$1" >&5 2>/dev/null || { say "dialog: write failed: $1"; return 1; }
	return 0
}
# a new dialog id. $1 = prefix. Result in DLG_ID
dlg_newid() { DLG_SEQ=$((DLG_SEQ + 1)); DLG_ID="$1_$$_$DLG_SEQ"; }
# show: $1 = id, $2 = className, $3 = desc_obj JSON
dlg_show() { dlg_write "msg::show${NL}id::$1${NL}dat:json:{\"className\":\"$2\",\"desc_obj\":$3}"; }
# update: part of the desc_obj of an open dialog. Not sent when countdown_update=0
dlg_update() { [ "$COUNTDOWN_UPDATE" = 1 ] || return 0; dlg_write "msg::update${NL}dat:json:{\"id\":\"$1\",\"desc_obj\":$2}"; }
dlg_cancel() { [ -n "$1" ] && dlg_write "msg::cancel${NL}dat:json:{\"id\":\"$1\"}"; }
# If there is a reply: it goes to DLG_REPLY and the result is 0. DR_CTX button context, DR_CHK 1=checked, DR_ID, DR_RES, DR_ERR error text,
#   DR_GONE 1=that dialog no longer exists (update answered not found, or the navigator closed it)
dlg_poll() {
	DLG_REPLY=; DR_CTX=; DR_CHK=0; DR_ERR=; DR_GONE=0; DR_ID=; DR_RES=
	[ "$DLG_ON" = 1 ] || return 1
	if [ -n "$DLGMOCK" ]; then
		[ -s "$DLGMOCK/resp" ] && { DLG_REPLY=$(cat "$DLGMOCK/resp"); rm -f "$DLGMOCK/resp"; }
	else
		DLG_REPLY=$(cat <&5 2>/dev/null)
	fi
	[ -n "$DLG_REPLY" ] || return 1
	print -r - "$DLG_REPLY" | awk '{ print "    dialog< " $0 }'
	DR_CTX=$(print -r - "$DLG_REPLY" | awk '{ i = index($0, "\"responseBtnContext\":\""); if (i) { r = substr($0, i + 22); j = index(r, "\""); print substr(r, 1, j - 1); exit } }')
	DR_ID=$(print -r - "$DLG_REPLY" | awk 'index($0, "id::") == 1 { v = substr($0, 5) } END { print v }')
	DR_RES=$(print -r - "$DLG_REPLY" | awk 'index($0, "res::") == 1 { v = substr($0, 6) } END { print v }')
	print -r - "$DLG_REPLY" | awk 'index($0, "\"checkboxChecked\":true") { f = 1 } END { exit f ? 0 : 1 }' && DR_CHK=1
	DR_ERR=$(print -r - "$DLG_REPLY" | awk 'index($0, "err::") == 1 { print substr($0, 6); exit }')
	case $DR_ERR in
	*"not found"* | *"cancelled by navigator"*) DR_GONE=1 ;;
	esac
	return 0
}
# keep the descriptor open while a notice or toast is visible: for $1 seconds, or until the button reply for $2 (id) arrives.
# The cancel file (boot-chooser.sh cancel) ends the wait as well; it is taken here, so it cannot reach a later flow
dlg_hold() {
	dh_n=$1
	while [ "$dh_n" -gt 0 ]; do
		if dlg_poll && [ -n "$2" ] && [ "$DR_ID" = "$2" ] && { [ -n "$DR_CTX" ] || [ "$DR_GONE" = 1 ]; }; then break; fi
		if [ -f "$S/cancel" ]; then rm -f "$S/cancel"; say "cancel file: the final notice's wait ends"; break; fi
		$SLEEP 1
		dh_n=$((dh_n - 1))
	done
	dlg_close
}
# text from outside going into a JSON string (log and result text): quotes, backslashes and control characters are removed
j_esc() { print -r - "$1" | awk '{ gsub(/[\\"]/, "_"); gsub(/[\001-\037]/, " "); printf "%s", $0 }'; }
# button JSON. $1.. = "context=label" pairs. Keys as in libbps dialog_add_button (label, enabled, context, visible)
j_buttons() {
	jb=
	for p in "$@"; do
		jb="$jb${jb:+,}{\"label\":\"${p#*=}\",\"enabled\":true,\"context\":\"${p%%=*}\",\"visible\":true}"
	done
	print -r - "[$jb]"
}
# desc_obj of an AlertDialog. title text button-JSON default-button-index(may be empty) checkbox-label(may be empty) checked(true|false)
# buttonLimit = buttons per row (BPS dialog_set_button_limit: "number of buttons allowed per row", default 2).
#   Always the number of buttons (one row).
# icon: the icon property of AlertDialog (an image URL). The app icon file is added only when dialog_icon=1.
# With DLG_SHAPE=plain only the keys the stock scripts use are sent (titleText, messageText, buttons, buttonLimit, groupId)
j_alert() {
	ja_x=
	ja_n=$(print -r - "$3" | awk '{ print gsub(/"context":/, "") }')
	if [ "$DLG_SHAPE" = full ]; then
		[ -n "$4" ] && ja_x="$ja_x,\"defaultButtonIndex\":$4"
		[ -n "$5" ] && ja_x="$ja_x,\"checkboxLabel\":\"$5\",\"checkboxEnabled\":true,\"checkboxChecked\":${6:-false}"
		[ -n "$JA_ICON" ] && ja_x="$ja_x,\"icon\":\"$JA_ICON\""
	fi
	print -r - "{\"buttonLimit\":${ja_n:-2},\"titleText\":\"$1\",\"messageText\":\"$2\",\"buttons\":$3$ja_x,\"groupId\":null}"
}
JA_ICON=
# app icon URL (only with the setting dialog_icon=1). Whether the dialog service can read /apps/<dname>/native is not confirmed on a phone
app_icon_url() {
	JA_ICON=
	[ "$DIALOG_ICON" = 1 ] || return 0
	ai_dn=$(kv "$APPF" dname)
	case $ai_dn in "$APPID".testDev_*) ;; *) return 0 ;; esac
	case $ai_dn in *[!A-Za-z0-9._]*) return 0 ;; esac
	JA_ICON="file://$APPS/$ai_dn/native/icon.png"
}
j_toast() { print -r - "{\"messageText\":\"$1\",\"groupId\":null,\"priority\":true,\"position\":\"middleCenter\"}"; }

# toast (shows briefly, then disappears). The descriptor stays open (the caller closes it, or dlg_hold)
toast() { say "toast: $1"; dlg_newid chooser_toast; dlg_show "$DLG_ID" ToastBase "$(j_toast "$1")"; }
# notice with a single OK button. $1 text, $2 title (default "Boot Chooser"). The id goes to INFO_ID. To wait until it is closed: dlg_hold <seconds> "$INFO_ID"
dlg_info() {
	say "info: ${2:-Boot Chooser}: $1"
	dlg_newid chooser_info; INFO_ID=$DLG_ID
	dlg_show "$INFO_ID" AlertDialog "$(j_alert "${2:-Boot Chooser}" "$1" "$(j_buttons "ok=OK")" 0 "")"
}
# failure reason (English, as in the log) -> two lines for the user: UF_CAUSE (the cause), UF_DO (what to do). The full reason is in boot.log and Details
ui_fail() {
	case $1 in
	# storage reasons first: they can quote a setting value or a tool's words
	*"internal storage changed"*) UF_CAUSE="The map of Android's files on the internal storage changed."; UF_DO="Run the installer again from the computer." ;;
	*"internal storage"*) UF_CAUSE="Android's files on the internal storage failed their check."; UF_DO="Run the installer again from the computer." ;;
	*"storage setting"*) UF_CAUSE="The storage setting is not valid."; UF_DO="Run the installer again from the computer." ;;
	*"update of Android"*) UF_CAUSE="An update of Android is not finished."; UF_DO="Restart BB10 to go on with it." ;;
	*ancel*) UF_CAUSE="The switch was cancelled."; UF_DO="BB10 stays on." ;;
	*"handoff folder"* | *"sticky bit"*) UF_CAUSE="A system folder (/var/rootdata) is not protected."; UF_DO="As root, run: chmod +t /var/rootdata" ;;
	*"SD card"*) UF_CAUSE="The Android SD card was not found."; UF_DO="Insert the Android card and try again." ;;
	*"is locked"*) UF_CAUSE="The phone is locked."; UF_DO="Unlock it and try again." ;;
	*attery*) UF_CAUSE="The battery is too low ($(j_esc "$1"))."; UF_DO="Charge the phone and try again." ;;
	*"kernel bundle"*) UF_CAUSE="The Android kernel bundle failed its check."; UF_DO="Reinstall it from the computer (bb10/boot-chooser/install.sh)." ;;
	*"tool "* | *ermissions*) UF_CAUSE="The switch tools failed their check."; UF_DO="Reinstall Boot Chooser from the computer (bb10/boot-chooser/install.sh)." ;;
	*screen*) UF_CAUSE="The screen turned off before the switch."; UF_DO="Keep the screen on and try again." ;;
	*TrustZone*) UF_CAUSE="TrustZone timing did not line up."; UF_DO="Try again in a few minutes." ;;
	*"memory reservation"*) UF_CAUSE="The memory reservation did not match."; UF_DO="Restart BB10 and try again." ;;
	*watchdog*) UF_CAUSE="The hardware watchdog could not be paused."; UF_DO="Restart BB10 and try again." ;;
	*CPU1-NOT-PARKED*) UF_CAUSE="The second processor core was not ready in time. Nothing was switched."; UF_DO="BB10 stays on. Try again." ;;
	*"self-test"* | *CPU1*) UF_CAUSE="A handoff self-test failed."; UF_DO="BB10 stays on. Details are in boot.log." ;;
	*"loader refused"*) UF_CAUSE="The loader refused to start Android."; UF_DO="Try again. Details are in boot.log." ;;
	*"already running"*) UF_CAUSE="A switch is already in progress."; UF_DO="Wait for it, or cancel it in the app." ;;
	*) UF_CAUSE="Android did not start."; UF_DO="BB10 stays on. Details are in boot.log." ;;
	esac
}
# dialog that waits until a person picks a button. prefix title text button-JSON default-index [checkbox-label checked(true|false)]
#   Waits ASK_TMO seconds. Result: ASK_CTX (button context), ASK_CHK (1/0), ASK_HOW (button|closed|timeout|error),
#   ASK_CB=1 when the checkbox was really shown (0 after falling back to the plain shape -> the checkbox value is not used).
#   Closing with the back key gives no reply, so every 3 s an update with the same text is sent and "not found" reveals it.
dlg_ask() {
	da_pre=$1; da_title=$2; da_text=$3; da_btn=$4; da_def=$5; da_cl=$6; da_cc=${7:-false}
	ASK_CTX=; ASK_CHK=0; ASK_HOW=timeout; ASK_CB=0
	da_left=${ASK_TMO:-120}
	dlg_newid "$da_pre"; da_id=$DLG_ID
	dlg_show "$da_id" AlertDialog "$(j_alert "$da_title" "$da_text" "$da_btn" "$da_def" "$da_cl" "$da_cc")" || { ASK_HOW=error; return 1; }
	[ -n "$da_cl" ] && [ "$DLG_SHAPE" = full ] && ASK_CB=1
	da_fb=0; da_tick=0
	while [ "$da_left" -gt 0 ]; do
		if dlg_poll && { [ -z "$DR_ID" ] || [ "$DR_ID" = "$da_id" ]; }; then
			if [ -n "$DR_CTX" ]; then
				ASK_CTX=$DR_CTX; ASK_CHK=$DR_CHK; ASK_HOW=button
				say "dialog $da_pre: $ASK_CTX (checkbox $ASK_CHK)"
				return 0
			elif [ "$DR_GONE" = 1 ]; then
				ASK_HOW=closed; say "dialog $da_pre: closed without a button"; return 1
			elif [ -n "$DR_ERR" ] && [ "$DR_RES" = show ] && [ $da_fb = 0 ] && [ "$DLG_SHAPE" = full ]; then
				say "dialog error reply -> showing again in the plain shape: $DR_ERR"
				DLG_SHAPE=plain; da_fb=1; ASK_CB=0
				dlg_newid "$da_pre"; da_id=$DLG_ID
				dlg_show "$da_id" AlertDialog "$(j_alert "$da_title" "$da_text" "$da_btn" "$da_def" "$da_cl" "$da_cc")"
			fi
		fi
		$SLEEP 1
		da_left=$((da_left - 1)); da_tick=$((da_tick + 1))
		[ $((da_tick % 3)) = 0 ] && [ "$da_left" -gt 0 ] && dlg_update "$da_id" "{\"messageText\":\"$da_text\"}"
	done
	dlg_cancel "$da_id"
	say "dialog $da_pre: timed out"
	return 1
}

# ---------------------------------------------------------------- input, screen, card, lock
KEY_PREV=0
key_down() {
	[ "$SKIPKEY" = none ] && return 1
	[ -r "$BTN" ] || return 1
	awk -v k="$SKIPKEY::b_down" '$0 == k { f = 1 } END { exit f ? 0 : 1 }' "$BTN" 2>/dev/null
}
# 0 when held down on two consecutive checks (about 1 s or longer)
key_held() {
	if key_down; then
		[ "$KEY_PREV" = 1 ] && return 0
		KEY_PREV=1
	else
		KEY_PREV=0
	fi
	return 1
}
wake() { print -r - "msg::wakeupDevice${NL}id::bb2droid" >> "$NAVC" 2>/dev/null; }
bright() { pps_get "$DISP" CurrentBrightness; }
# panel reset line, TLMM GPIO 97 (GPIO_IN_OUT97 = 0x00801614). 0x00000003 means the panel is on
panel_val() {
	"$PHYS" peek 00801614 1 > "$S/out.peek" 2>&1 < /dev/null
	PV=$(awk '$1 == "PHYSMEM" && $2 == "rd" && $3 == "0x00801614" { v = $6 } END { print v }' "$S/out.peek")
}
panel_ok() { panel_val; [ "$PV" = 0x00000003 ]; }
ssbi_2b1() {
	"$PHYS" ssbi 2b1 > "$S/out.ssbi" 2>&1 < /dev/null
	SV=$(awk '$1 == "PHYSMEM" && $2 == "ssbi" && $3 == "0x2b1" { v = $6 } END { print v }' "$S/out.ssbi")
}
WD_OFF=0
wd_off() {
	WD_OFF=1
	"$WDOG" -d 4 > "$S/out.wd" 2>&1 < /dev/null 5<&- 6<&-
	wd_rc=$?
	ssbi_2b1
	say "watchdog -d 4 rc=$wd_rc, SSBI 0x2b1=$SV (expected 0x46)"
	[ "$SV" = 0x46 ]
}
# Without a cable BB10 keeps the USB controller switched off, and the kernel takes it over as it is: Android would then
# never notice a cable plugged in later. So BB10 is asked to switch it on before the switch, in its own words; with a
# cable in it is on already and the request changes nothing. A request that fails or hangs does not stop the switch.
USB_ASKED=0
usb_ask() {
	ua_i=0
	rm -f "$S/.usbrc" "$S/.usbpid"
	# one write with the NUL at the end, as BB10's driver does it
	( { print -n "$1\\0" > "$NPA"; print -r - $? > "$S/.usbrc"; } 2> /dev/null < /dev/null & print -r - $! > "$S/.usbpid" ) 5<&- 6<&-
	while [ ! -s "$S/.usbrc" ] && [ $ua_i -lt 3 ]; do $SLEEP 1; ua_i=$((ua_i + 1)); done
	ua_rc=$(cat "$S/.usbrc" 2> /dev/null)
	[ -n "$ua_rc" ] || { ua_rc=timeout; [ -s "$S/.usbpid" ] && kill "$(cat "$S/.usbpid")" 2> /dev/null; }
	rm -f "$S/.usbrc" "$S/.usbpid"
	say "USB: asked for '$1' (ChargerInfo=${CHG:-unreadable}) rc=$ua_rc"
}
usb_on() {
	[ -e "$NPA" ] || { say "USB: $NPA is missing, the controller stays as it is"; return 0; }
	charger_on || USB_ASKED=1
	usb_ask "$USB_ON"
}
# undo, for a switch that does not happen: only what BB10 did not ask for itself
usb_undo() {
	[ "$USB_ASKED" = 1 ] || return 0
	USB_ASKED=0
	charger_on || usb_ask "$USB_OFF"
}
# undo: -e never returns, so it is started detached and the leftover process is killed after 3 s
wd_on() {
	usb_undo
	[ "$WD_OFF" = 1 ] || return 0
	rm -f "$S/.wdpid"
	( "$WDOG" -e 4 > /dev/null 2>&1 < /dev/null & print -r - $! > "$S/.wdpid" ) 5<&- 6<&-
	$SLEEP 3
	[ -s "$S/.wdpid" ] && kill "$(cat "$S/.wdpid")" 2>/dev/null
	rm -f "$S/.wdpid"
	ssbi_2b1
	say "watchdog -e 4, SSBI 0x2b1=$SV (expected 0xc6)"
	WD_OFF=0
}
# the card reader's pid lives only in a variable of this process (so a .sdpid from a previous boot cannot make it kill someone else's pid)
SD_PID=
sd_start() { rm -f "$S/.sdpid"; ( cat "$SDDEV" > /dev/null 2>&1 < /dev/null & print -r - $! > "$S/.sdpid" ) 5<&- 6<&-; SD_PID=$(cat "$S/.sdpid" 2>/dev/null); rm -f "$S/.sdpid"; }
sd_stop() { [ -n "$SD_PID" ] && kill "$SD_PID" 2>/dev/null; SD_PID=; }
sd_alive() { [ -n "$SD_PID" ] && kill -0 "$SD_PID" 2>/dev/null; }
# card: the device exists and the MBR disk signature (offset 440) is the fixed value 0x51323041 ("A02Q") that the SD card tool (installer/sdcard) writes
card_ok() {
	CARD_WHY=
	if [ ! -b "$SDDEV" ] && [ ! -c "$SDDEV" ]; then
		if [ "$TEST" != 1 ] || [ ! -f "$SDDEV" ]; then CARD_WHY="SD card not found"; return 1; fi
	fi
	# a separate file per process (the status refresh of serve and the check of a flow can overlap)
	rm -f "$S/.mbr.$$"
	dd if="$SDDEV" of="$S/.mbr.$$" bs=512 count=1 > /dev/null 2>&1
	co_sig=$(dd if="$S/.mbr.$$" bs=1 skip=440 count=4 2>/dev/null)
	rm -f "$S/.mbr.$$"
	[ "$co_sig" = A02Q ] || { CARD_WHY="not the Android SD card (disk signature is not A02Q)"; return 1; }
	return 0
}
# battery level in percent: the number after "StateOfCharge": in the JSON value of BatteryInfo in /pps/services/BattMgr/status
#   (seen on a phone: BatteryInfo:json:{"BatteryState":"READY","BatteryStatus":{...,"StateOfCharge":100,"StateOfHealth":91}};
#   there is no /pps/services/power/battery). Prints nothing when the object or the number cannot be read; the callers then
#   skip the battery check and say so.
batt_pct() {
	[ -r "$BATT" ] || return 0
	bp=$(awk '{ k = "\"StateOfCharge\":"; i = index($0, k); if (i) { v = substr($0, i + length(k)); n = ""; while (substr(v, 1, 1) ~ /[0-9]/) { n = n substr(v, 1, 1); v = substr(v, 2) } print n; exit } }' "$BATT" 2>/dev/null)
	in_rng "$bp" 0 100 && print -r - "$bp"
}
# lock state: isDeviceLocked in /pps/services/navigator/state (the object libbps navigator_get_device_lock_state reads,
#   with the values notLocked/screenLocked/passwordLocked; stock pps.conf makes it 0:0 0644).
#   LOCK = notLocked | screenLocked | passwordLocked | unknown (attribute missing or another value), LOCK_RAW = the value read
lock_now() {
	LOCK_RAW=$(pps_get "$NAVST" isDeviceLocked)
	case $LOCK_RAW in
	notLocked | screenLocked | passwordLocked) LOCK=$LOCK_RAW ;;
	*) LOCK=unknown ;;
	esac
}
# legacy query (diagnostics, probe only): automation control isDeviceLockScreenUp. On the phone it answers response::error=1
lock_auto_raw() {
	[ -e "$AUTOC" ] || return 0
	print -r - "msg::isDeviceLockScreenUp${NL}id::bb2droidlk" >> "$AUTOC" 2>/dev/null || return 0
	$SLEEP 1
	cat "$AUTOO" 2>/dev/null | awk '{ printf "%s|", $0 }'
}
# only the reset cause codes (the file also holds the device serial number, so no other line is copied)
reset_codes() { [ -r "$RESETINFO" ] && awk '/Reset Cause/ { for (i = 1; i <= NF; i++) if ($i ~ /^0x/) { printf "%s ", $i; break }; n++; if (n >= 4) exit }' "$RESETINFO"; }

# ---------------------------------------------------------------- card markers (against forgery)
# Card partition 1 (the FAT that BB10 mounts) is also writable by any BB10 app with access_shared. Therefore:
#   B2DTRY.TXT  written by BB10 just before the handoff: "b2dtry v1 n=<nonce>" (a new nonce per attempt, also in state/attempt)
#   B2DOK.TXT   written by Android after it has booted: "b2dok v1 n=<nonce> t=<sha256("<K>:ok:<nonce>")>"
#               -> counts as success only when the previous attempt has stage=launch and nonce and token match
#   B2DNEXT.TXT "bbos" is accepted as it is (it only leans towards BB10). "android n=<nonce> t=<sha256("<K>:next-android:<nonce>")>"
#               is accepted only when nonce and token match the previous attempt, and only once
#   K = state/marker.key (64 hex, 0600). installer/bb2droid makes it on the phone (step.sh marker-key) and it never leaves the phone;
#   the development install.sh of this folder uploads one made on the host. The Android side keeps the same K, root-only
#   (/data/vendor/q20-marker/marker.key; q20-boot.sh boot-ok of the 12L device tree writes B2DOK.TXT with it). It gets K from
#   the last slot of the card's firmware area, which the installer fills from state/marker.key on the phone (installer/phone/firmware.sh)
#   and Android copies into its data at boot (q20-boot.sh marker-key-import). The fork's Android 11 tree writes its markers
#   only to marker.img, with storage=emmc.
#   Without the key or sha256-file, token markers are not accepted.
card_marker() { # name -> prints the path if it exists
	for cm in "$SDMNT/$1" "$SDMNT/$(print -r - "$1" | awk '{ print tolower($0) }')"; do
		[ -f "$cm" ] && { print -r - "$cm"; return 0; }
	done
	return 1
}
mk_key() {
	MK=
	[ -f "$MKEY" ] && sec_file "$MKEY" || return 1
	MK=$(awk 'NR == 1 { print $1; exit }' "$MKEY" 2>/dev/null)
	is_hex64 "$MK" || { MK=; return 1; }
}
# token = sha256("<K>:<purpose>:<nonce>"). K is passed into the pipe by print (a builtin), so it never appears in any process's arguments
mk_token() {
	sum_ready || return 1
	mk_key || return 1
	mt_t=$(print -rn - "$MK:$1:$2" | "$SUM" - 2>/dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }')
	MK=
	is_hex64 "$mt_t" || return 1
	print -r - "$mt_t"
}
# check B2DOK.TXT: file nonce -> 0 means a valid success marker. Otherwise OKM_WHY
ok_marker_valid() {
	OKM_WHY=
	is_hex64 "$2" || { OKM_WHY="no nonce for this attempt"; return 1; }
	om_l=$(awk 'NR == 1 { print; exit }' "$1" 2>/dev/null)
	case $om_l in "b2dok v1 "*) ;; *) OKM_WHY="wrong format (not b2dok v1 n=.. t=..)"; return 1 ;; esac
	om_n=$(field "$om_l" n=); om_t=$(field "$om_l" t=)
	[ "$om_n" = "$2" ] || { OKM_WHY="nonce differs from this attempt"; return 1; }
	om_w=$(mk_token ok "$2") || { OKM_WHY="no marker.key or sha256-file to compute the token"; return 1; }
	[ "$om_t" = "$om_w" ] || { OKM_WHY="token does not match"; return 1; }
	return 0
}
try_marker() {
	# only with the card (storage=sd): with storage=emmc there is no card to write to
	[ "$STORAGE" = sd ] || return 0
	[ "$ARMED" = 1 ] && is_hex64 "$ATT_NONCE" || return 0
	# write only when card partition 1 is really mounted (otherwise that path is just a QNX folder). Symlinks are not followed
	if [ "$TEST" != 1 ] && ! mount 2>/dev/null | awk -v m="$SDMNT" '$2 == "on" && $3 == m { f = 1 } END { exit f ? 0 : 1 }'; then
		say "card partition 1 is not mounted at $SDMNT: B2DTRY.TXT not written (a success marker cannot be accepted)"; return 0
	fi
	[ -h "$SDMNT/B2DTRY.TXT" ] && { say "B2DTRY.TXT is a symlink: not written"; return 0; }
	rm -f "$SDMNT/B2DTRY.TXT"
	print -r - "b2dtry v1 n=$ATT_NONCE" > "$SDMNT/B2DTRY.TXT" 2>/dev/null && sync && say "card: wrote B2DTRY.TXT (nonce ${ATT_NONCE%${ATT_NONCE#????????}}...)"
}

# ---------------------------------------------------------------- markers on the internal storage
# storage=emmc, when the installed map lists marker.img (1 MiB in /var/bb2droid/emmc, made and mapped by the installer like the
#   image files, and writable by Android through the kernel's write fence: android/emmc-init). One line at the start of a sector:
#     sector 0  "bb2droid-marker 1", then "key <K>": written by the installer on the phone (K = state/marker.key)
#     sector 1  "b2dok v1 n=<nonce> t=<sha256("<K>:ok:<nonce>")>": written by Android once sys.boot_completed=1 has held for
#               a while. Counts as success when the previous attempt reached the launch
#     sector 2  "b2dnext v1 bbos n=<nonce> t=<sha256("<K>:next-bbos:<nonce>")>": written by Android's "Restart to BB10" right
#               before the restart. This boot stays on BB10
#               or "b2dnext v1 off up=<s> n=<nonce> t=<sha256("<K>:next-off:<s>:<nonce>")>": written when Android shuts
#               down, <s> seconds after Linux started. Linux cannot switch the phone off (its power off is a reset into
#               BB10), so this boot turns it off (power_off)
#               or "b2dnext v1 update up=<s> plan=<sha256> len=<bytes> n=<nonce> t=<sha256("<K>:next-update:<s>:<plan>:
#               <len>:<nonce>")>" (one line): Android left an update, whose plan is in this file from sector 64 on
#     sector 3  "b2dhave v1 ...": written by the installer, read by Android (installer/phone/emmc.sh marker have)
#   Android makes a new nonce for each marker. BB10 never writes the file: its map and the installer's header stay as they are,
#   and nothing needs to reach the eMMC before a handoff. A marker counts once: its nonce goes to state/marker.seen (ok=,
#   next=), and a marker whose nonce is recorded there is an old one. Only a process that can write the file can leave a
#   marker (root on BB10, the fence's file on Android); the token keeps a marker made without the key from counting.
em_marker_on() { [ "$STORAGE" = emmc ] && [ -f "$EMAPF" ] && emmc_files && [ "$EMMC_MARKER" = 1 ]; }
# the first line of a sector of marker.img -> MSLOT (empty when the file is missing or the sector holds no line)
em_slot() {
	MSLOT=
	[ -f "$EMARK" ] || return 1
	MSLOT=$(dd if="$EMARK" bs=512 skip="$1" count=1 2>/dev/null < /dev/null | awk 'NR == 1 { gsub(/[^ -~]/, ""); print; exit }')
	return 0
}
# a slot's line: purpose prefix -> MS_ST = none (no marker), new (valid, not used before), old (valid, used before), bad (MS_WHY);
#   MS_N = its nonce when it has one
em_marker() {
	MS_ST=none; MS_N=; MS_WHY=
	case $3 in 1) em_k=ok ;; *) em_k=next ;; esac
	em_slot "$3" || return 0
	case $MSLOT in "") return 0 ;; esac
	MS_ST=bad
	case $MSLOT in "$2 n="*" t="*) ;; *) MS_WHY="wrong format"; return 0 ;; esac
	MS_N=$(field "$MSLOT" n=); em_t=$(field "$MSLOT" t=)
	is_hex64 "$MS_N" || { MS_N=; MS_WHY="no nonce"; return 0; }
	em_w=$(mk_token "$1" "$MS_N") || { MS_WHY="no marker.key or sha256-file to compute the token"; return 0; }
	[ "$em_t" = "$em_w" ] || { MS_WHY="token does not match"; return 0; }
	if [ "$(kv "$MSEEN" $em_k)" = "$MS_N" ]; then MS_ST=old; else MS_ST=new; fi
	return 0
}
em_ok_marker() { em_marker ok "b2dok v1" 1; }
# MS_NEXT = what the line of sector 2 asks for: off (MS_UP = its up=), update (MS_PLAN, MS_LEN = the plan's SHA-256 and
#   length), or bbos (also for a line that is none of them)
em_next_marker() {
	MS_NEXT=bbos; MS_UP=; MS_PLAN=; MS_LEN=
	em_slot 2
	case $MSLOT in
	"b2dnext v1 off up="*)
		MS_NEXT=off; MS_UP=$(field "$MSLOT" up=)
		em_marker "next-off:$MS_UP" "b2dnext v1 off up=$MS_UP" 2 ;;
	"b2dnext v1 update up="*)
		MS_NEXT=update; MS_UP=$(field "$MSLOT" up=); MS_PLAN=$(field "$MSLOT" plan=); MS_LEN=$(field "$MSLOT" len=)
		em_marker "next-update:$MS_UP:$MS_PLAN:$MS_LEN" "b2dnext v1 update up=$MS_UP plan=$MS_PLAN len=$MS_LEN" 2 ;;
	*) em_marker next-bbos "b2dnext v1 bbos" 2 ;;
	esac
}
# record a marker's nonce as used (ok=, next=)
em_seen() {
	{ awk -v k="$1" 'index($0, k "=") != 1' "$MSEEN" 2>/dev/null; print -r - "$1=$2"; } > "$MSEEN.new" && mv -f "$MSEEN.new" "$MSEEN"
	sync
}
# the header of marker.img holds the key of state/marker.key (awk reads both files: the key is never in an argument)
em_head_ok() {
	dd if="$EMARK" bs=512 count=1 2>/dev/null < /dev/null | awk -v kf="$MKEY" '
		BEGIN { if ((getline kl < kf) > 0) { split(kl, f, " "); want = "key " f[1] } }
		NR == 1 { a = $0 } NR == 2 { b = $0 }
		END { exit (a == "bb2droid-marker 1" && length(want) == 68 && b == want) ? 0 : 1 }'
}

# ---------------------------------------------------------------- preflight
tools_ok() {
	TOOLS_WHY=
	base_ok || { TOOLS_WHY=$SEC_WHY; return 1; }
	sum_ok || { TOOLS_WHY=$SUM_WHY; return 1; }
	for t in handoff-loader pmem-object tzwdt-state physmem-read; do
		f=$DATA/$t
		[ -f "$f" ] || { TOOLS_WHY="tool $t is missing"; return 1; }
		vf "$t" "$f" || { TOOLS_WHY="tool check failed: $VF_WHY"; return 1; }
		"$PT" -t "$f" > /dev/null 2>&1
		tq=$?
		[ "$tq" = 0 ] || { TOOLS_WHY="tool $t is not trusted (pathtrust $tq: btool did not register it at boot)"; return 1; }
	done
	CPUSUM=$(sum_of "$CPU")
	return 0
}
bundle_ok() {
	BUNDLE_WHY=
	[ -f "$BUNDLE" ] || { BUNDLE_WHY="kernel bundle ${BUNDLE##*/} is missing"; return 1; }
	vf bundle "$BUNDLE" || { BUNDLE_WHY="kernel bundle check failed: $VF_WHY"; return 1; }
	return 0
}
# Internal storage (storage=emmc). Android's images are files in BB10's data partition, and the kernel reaches them through the
#   extent map baked into the boot bundle's ramdisk (state/emmc.map holds the same map, its sha256 is in data/sums). QNX6 should
#   never move those files, but that is not relied on: emmc-map maps them again (file-system metadata only: no data reads, it
#   never writes to a device) and the lines between MAP BEGIN and MAP END must be byte for byte state/emmc.map. The image
#   contents are not read again here.
# The full check, in the preflight, before check, dry run and launch (recheck) and in status. EMMC_WHY on failure. The verdict
#   (ok, changed, failed) goes to state/emmc.check with the installed map's sums value, for the app's info line (emmc_state).
emmc_ok() {
	EMMC_WHY=; EMMC_STATE=failed
	emmc_check
	emmc_verdict $?
}
# the verdict of a full check (exit status of emmc_check or emmc_cmp) into state/emmc.check; returns that status
emmc_verdict() {
	eo_r=$1
	[ $eo_r = 0 ] && EMMC_STATE=ok
	print -r - "$EMMC_STATE sum=$(kv "$SUMS" emmc.map) t=$(now)" > "$EMCHK.new" 2>/dev/null && mv -f "$EMCHK.new" "$EMCHK" 2>/dev/null
	return $eo_r
}
emmc_check() {
	emmc_pre || return 1
	emmc_map_try
	[ "$RC" = 137 ] && emmc_map_again
	emmc_cmp
}
# one `emmc-map map` of the installed files (EMMC_FILES, set by emmc_pre), at most EMMC_MAP_S seconds: OUTF, RC
emmc_map_try() {
	set --
	for em_f in $EMMC_FILES; do set -- "$@" "$EMMC_DIR/$em_f.img"; done
	run_tool "$EMMC_MAP_S" emmc-map "$EMAP" --offset "$EMMC_OFFSET" map "$@"
}
# the second and last try after a map that was killed for taking too long. emmc-map only reads file-system metadata, so a
#   first run that did not die yet does no harm.
emmc_map_again() {
	say "emmc-map: no map within $EMMC_MAP_S s (killed, exit 137): mapping once more"
	emmc_map_try
}
# The files of the installed map, in its order: the four image files, and marker.img when the installation has the marker
#   file (an installation made before it existed has none). EMMC_FILES, EMMC_MARKER=0|1. Fails on a map that lists anything
#   else. The callers that trust the result have checked the map's sha256 first (emmc_pre).
emmc_files() {
	ef_l=$(awk '$1 == "file" { n = $2; sub(/[.]img$/, "", n); printf "%s%s", s, n; s = " " }' "$EMAPF" 2>/dev/null)
	case $ef_l in
	"system vendor userdata firmware") EMMC_MARKER=0 ;;
	"system vendor userdata firmware marker") EMMC_MARKER=1 ;;
	*) return 1 ;;
	esac
	EMMC_FILES=$ef_l
	return 0
}
emmc_what() { if [ "$EMMC_MARKER" = 1 ]; then print -r - "the four image files and the marker file"; else print -r - "the four image files"; fi; }
# everything that is checked before emmc-map may run: the tool (sha256, trusted), the installed map (sha256), the files it lists
emmc_pre() {
	[ -f "$EMAP" ] || { EMMC_WHY="internal storage: tool emmc-map is missing"; return 1; }
	vf emmc-map "$EMAP" || { EMMC_WHY="internal storage: tool check failed: $VF_WHY"; return 1; }
	"$PT" -t "$EMAP" > /dev/null 2>&1
	ec_t=$?
	[ "$ec_t" = 0 ] || { EMMC_WHY="internal storage: tool emmc-map is not trusted (pathtrust $ec_t: btool did not register it at boot)"; return 1; }
	[ -f "$EMAPF" ] || { EMMC_WHY="internal storage: the installed map state/${EMAPF##*/} is missing"; return 1; }
	vf emmc.map "$EMAPF" || { EMMC_WHY="internal storage: installed map check failed: $VF_WHY"; return 1; }
	emmc_files || { EMMC_WHY="internal storage: the installed map lists other files than the four image files and the marker file"; return 1; }
	for ec_f in $EMMC_FILES; do
		[ -f "$EMMC_DIR/$ec_f.img" ] || { EMMC_WHY="internal storage: image file $EMMC_DIR/$ec_f.img is missing"; return 1; }
	done
	return 0
}
# the output of one `emmc-map map` run (OUTF, exit status RC) against state/emmc.map
emmc_cmp() {
	# success: exit status 0 and "EMMCMAP RESULT rc=0 ..." as the very last line
	ec_l=$(awk '{ v = $0 } END { print v }' "$OUTF" 2>/dev/null)
	case $RC:$ec_l in
	"0:EMMCMAP RESULT rc=0 "*) ;;
	*) show_out; EMMC_WHY="internal storage: emmc-map map failed (exit $RC, last line: $(s_clean "${ec_l:-none}"))"; return 1 ;;
	esac
	# the map: the lines strictly between the only MAP BEGIN and the only MAP END, each with its newline
	rm -f "$S/emmc.map.now"
	ec_n=$(awk -v o="$S/emmc.map.now" '
		$0 == "MAP BEGIN" { nb++; if (nb == 1 && ne == 0) f = 1; next }
		$0 == "MAP END" { ne++; f = 0; next }
		f { print > o; n++ }
		END { if (nb == 1 && ne == 1 && n > 0) print n; else print 0 }' "$OUTF" 2>/dev/null)
	if ! is_uint "$ec_n" || [ "$ec_n" = 0 ] || [ ! -f "$S/emmc.map.now" ]; then
		show_out; rm -f "$S/emmc.map.now"
		EMMC_WHY="internal storage: emmc-map printed no map (one MAP BEGIN and one MAP END with lines between them)"; return 1
	fi
	ec_h=$(sha_of "$S/emmc.map.now")
	[ -n "$ec_h" ] || { rm -f "$S/emmc.map.now"; EMMC_WHY="internal storage: the sha256 of the new map could not be computed"; return 1; }
	if [ "$ec_h" != "$(kv "$SUMS" emmc.map)" ]; then
		# kept for comparison (state/emmc.map.now). The first line that differs, for the reason
		ec_d=$(awk 'FILENAME == ARGV[1] { a[FNR] = $0; na = FNR; next } { nb = FNR; if (!d && (FNR > na || a[FNR] != $0)) d = FNR }
			END { if (!d && nb != na) d = (nb < na ? nb : na) + 1; print d + 0 }' "$EMAPF" "$S/emmc.map.now" 2>/dev/null)
		show_out
		EMMC_STATE=changed
		if [ "${ec_d:-0}" = 0 ]; then ec_d="in its bytes (the lines read the same)"; else ec_d="from line $ec_d on"; fi
		EMMC_WHY="internal storage changed: the map from emmc-map differs from state/emmc.map $ec_d; the new map is in state/emmc.map.now"
		return 1
	fi
	rm -f "$S/emmc.map.now"
	say "emmc-map: the map of $(emmc_what) is the installed one ($ec_n lines)"
	return 0
}
# Boot flow only (fork): the preflight's map is made in the background from the chooser's first line on, so the dialog does
#   not wait for it (7 to 18 s at boot on a phone, docs/boot-time.md). emmc_pre runs first, and when it fails nothing is
#   started (the preflight then finds the same reason as before). The verdict is emmc_ok's, with the same limit (EMMC_MAP_S)
#   counted from the start and the same second try after a kill. It is taken in the preflight when the map is done by then, otherwise after a choice of Android and before
#   any step towards it (EMMC_LATE). The full map right before the launch is unchanged.
emmc_bg_start() {
	EBG=0
	rm -f "$EBG_RC" "$EBG_PID" "$EBG_OUT"
	EMMC_WHY=
	emmc_pre || return 0
	set --
	for eb_f in $EMMC_FILES; do set -- "$@" "$EMMC_DIR/$eb_f.img"; done
	(
		"$EMAP" --offset "$EMMC_OFFSET" map "$@" > "$EBG_OUT" 2>&1 < /dev/null &
		eb_cp=$!
		print -r - "$eb_cp" > "$EBG_PID"
		wait $eb_cp
		print -r - "$?" > "$EBG_RC"
	) 5<&- 6<&- < /dev/null > /dev/null 2>&1 &
	EBG_SP=$!
	EBG=1; EBG_T0=$(epoch); EBG_W=0
	say "emmc-map: making the map of $(emmc_what) in the background"
}
emmc_bg_done() { [ -s "$EBG_RC" ]; }
# waits for the background map (until EMMC_MAP_S seconds after its start, then it is killed: exit 137, and the map is made
#   once more in the foreground) and gives emmc_ok's verdict
emmc_bg_wait() {
	EMMC_WHY=; EMMC_STATE=failed
	while ! emmc_bg_done; do
		ew_n=$(epoch)
		if is_epoch "$EBG_T0" && is_epoch "$ew_n"; then ew_e=$((ew_n - EBG_T0)); else ew_e=$EBG_W; fi
		[ "$ew_e" -lt "$EMMC_MAP_S" ] || break
		$SLEEP 1
		EBG_W=$((EBG_W + 1))
	done
	OUTF=$EBG_OUT
	if emmc_bg_done; then
		RC=$(cat "$EBG_RC")
		wait $EBG_SP 2>/dev/null
	else
		# a process stopped with interrupts masked does not even get SIGKILL. Do not wait for it.
		[ -s "$EBG_PID" ] && kill -9 "$(cat "$EBG_PID")" 2>/dev/null
		RC=137
	fi
	rm -f "$EBG_RC" "$EBG_PID"
	EBG=0
	[ "$RC" = 137 ] && emmc_map_again
	emmc_cmp
	emmc_verdict $?
}
# Without running anything (serve's info line): missing (a file of the installation is not there) | changed | ok | failed (the
#   last full check's verdict, if it was made for the map installed now) | unchecked. EMMC_STATE
emmc_state() {
	EMMC_STATE=missing
	es_w=$(kv "$SUMS" emmc.map)
	[ -f "$EMAP" ] && [ -f "$EMAPF" ] && [ -n "$es_w" ] && [ -n "$(kv "$SUMS" emmc-map)" ] || return 0
	emmc_files || return 0
	for es_f in $EMMC_FILES; do [ -f "$EMMC_DIR/$es_f.img" ] || return 0; done
	EMMC_STATE=unchecked
	es_l=$(awk 'NR == 1 { print; exit }' "$EMCHK" 2>/dev/null)
	[ -n "$es_l" ] && [ "$(field "$es_l" sum=)" = "$es_w" ] || return 0
	case ${es_l%% *} in ok | changed | failed) EMMC_STATE=${es_l%% *} ;; esac
	return 0
}
# Android's storage: sd = the card (card_ok), emmc = the image files and their map (emmc_ok). STORE_WHY on failure,
#   STORE_SOFT=1 when only the card is missing (a toast at boot instead of a notice), STORE_LOG for the app screen
storage_ok() {
	STORE_WHY=; STORE_SOFT=0; STORE_LOG=
	case $STORAGE in
	sd) card_ok && { STORE_LOG="Android SD card found"; return 0; }; STORE_WHY=$CARD_WHY; STORE_SOFT=1 ;;
	emmc)
		if [ "$EBG" = 1 ]; then emmc_bg_wait; else emmc_ok; fi && { STORE_LOG="Internal storage: the map of Android's files is unchanged"; return 0; }
		STORE_WHY=$EMMC_WHY ;;
	*) STORE_WHY=$STORAGE_WHY ;;
	esac
	return 1
}
# right before check, dry run and launch: compare bundle and handoff-loader against their sha256 again (they could have been replaced after the preflight).
#   With storage=emmc also emmc-map and the installed map, and the map of the image files is made and compared again
recheck() {
	RECHECK_WHY=
	base_ok || { RECHECK_WHY=$SEC_WHY; return 1; }
	vf bundle "$BUNDLE" || { RECHECK_WHY="kernel bundle changed: $VF_WHY"; return 1; }
	vf handoff-loader "$CPU" || { RECHECK_WHY="tool handoff-loader changed: $VF_WHY"; return 1; }
	rc_x=
	if [ "$STORAGE" = emmc ]; then
		case $1 in
		check|dry)
			# Neither the loader's check nor its dry run writes to the eMMC, and the map is made and compared again
			# right before the launch (and the rehearsal's end), so only the sha256 values are compared here.
			vf emmc-map "$EMAP" || { RECHECK_WHY="internal storage: tool check failed: $VF_WHY"; return 1; }
			vf emmc.map "$EMAPF" || { RECHECK_WHY="internal storage: installed map check failed: $VF_WHY"; return 1; }
			rc_x=", emmc-map and emmc.map sha256 (the map itself right before the launch)" ;;
		*)
			emmc_ok || { RECHECK_WHY=$EMMC_WHY; return 1; }
			rc_x=", emmc-map and emmc.map sha256, map of the image files unchanged" ;;
		esac
	elif [ "$STORAGE" != sd ]; then
		RECHECK_WHY=$STORAGE_WHY; return 1
	fi
	say "recheck OK($1): bundle and handoff-loader sha256$rc_x"
	return 0
}

# ---------------------------------------------------------------- verdict on the previous attempt
# If the attempt file (written when Android is chosen, deleted after a safe retreat) is still there, the previous boot ended on its way to Android.
#   card B2DOK.TXT (only when the token matches this attempt's nonce) -> success: failure count 0.
#   stage=safe:*  -> switched off during a wait without risk (by the user, for example): the raised count is restored.
#   stage=risk:*  -> reset during a masked step on the QNX side: quick failure (QUICK=1).
#   stage=launch  -> the handoff happened. Less than quick_fail_s from launch until now: quick failure; otherwise "unconfirmed" (count kept).
#   The card markers count only with storage=sd: otherwise there is no card, and the card is neither read nor written.
#   storage=emmc with the marker file: its "started fine" marker (sector 1) in place of B2DOK.TXT, when it is new and valid.
eval_prev() {
	QUICK=0; PREV_NOTE=none; PREV_STAGE=; PREV_LAUNCH=
	ep_ok=0
	ep_okm=
	ep_em=none
	if [ "$STORAGE" = sd ]; then ep_okm=$(card_marker B2DOK.TXT) || ep_okm=; fi
	if em_marker_on; then
		em_ok_marker; ep_em=$MS_ST; ep_emn=$MS_N
		case $ep_em in
		bad) say "internal storage marker (started fine) rejected: $MS_WHY" ;;
		old) say "internal storage marker (started fine): already used (an Android start before the last one)" ;;
		esac
	fi
	if [ -f "$S/attempt" ]; then
		ep_st=$(kv "$S/attempt" stage); PREV_STAGE=$ep_st
		ep_le=$(kv "$S/attempt" launch_epoch); PREV_LAUNCH=$ep_le
		ep_fb=$(kv "$S/attempt" fails_before)
		ep_n=$(kv "$S/attempt" nonce)
		if [ -n "$ep_okm" ]; then
			if [ "$ep_st" = launch ] && ok_marker_valid "$ep_okm" "$ep_n"; then
				ep_ok=1
			else
				[ "$ep_st" = launch ] || OKM_WHY="the last attempt did not reach launch (stage=$ep_st)"
				say "card B2DOK.TXT rejected: $OKM_WHY"
			fi
		fi
		if [ "$ep_em" = new ]; then
			if [ "$ep_st" = launch ]; then ep_ok=2
			else say "internal storage marker (started fine) not used: the last attempt did not reach launch (stage=$ep_st)"; fi
		fi
		mv -f "$S/attempt" "$S/attempt.prev"
		if [ $ep_ok = 1 ]; then
			put_fails 0; PREV_NOTE="android-ok (card marker, token verified)"
		elif [ $ep_ok = 2 ]; then
			put_fails 0; PREV_NOTE="android-ok (marker on the internal storage, token verified)"
		else
			case $ep_st in
			safe:*)
				is_uint "$ep_fb" && put_fails "$ep_fb"
				PREV_NOTE="interrupted($ep_st)"
				;;
			launch)
				ep_now=$(epoch)
				ep_gap=-1
				if is_epoch "$ep_le" && is_epoch "$ep_now"; then ep_gap=$((ep_now - ep_le)); fi
				if [ "$ep_gap" -lt 0 ]; then
					# launch time unknown or the clock went backwards: treat as a quick failure (never lean towards automatic start)
					QUICK=1; PREV_NOTE="quick-fail (launch time unknown le=$ep_le now=$ep_now)"
				elif [ "$ep_gap" -lt "$QUICK_FAIL_S" ]; then
					QUICK=1; PREV_NOTE="quick-fail (back on BB10 ${ep_gap} s after launch)"
				else
					PREV_NOTE="unconfirmed (${ep_gap} s after launch, no success marker)"
				fi
				;;
			*)
				QUICK=1; PREV_NOTE="died-at-$ep_st"
				;;
			esac
		fi
		say "previous attempt: $PREV_NOTE stage=$ep_st, reset cause codes: $(reset_codes)"
	elif [ -n "$ep_okm" ]; then
		say "card B2DOK.TXT rejected: no attempt record"
	elif [ "$ep_em" = new ]; then
		say "internal storage marker (started fine) not used: no attempt record"
	fi
	# a marker of the internal storage is used once, whatever the verdict: its nonce is recorded (the file is not written)
	case $ep_em in new | bad) [ -n "$ep_emn" ] && em_seen ok "$ep_emn" ;; esac
	[ -n "$ep_okm" ] && rm -f "$ep_okm"
	if [ "$STORAGE" = sd ]; then ep_tm=$(card_marker B2DTRY.TXT) && rm -f "$ep_tm"; fi
	sync
	FAILS=$(get_fails)
}
# card B2DNEXT.TXT (the "next time" left by Android). Read and deleted (once only). NEXT=bbos|android|off|update|empty (off
#   and update: only from the internal storage)
read_next() {
	NEXT=; NEXT_SRC=B2DNEXT.TXT=bbos
	[ "$STORAGE" = sd ] && read_next_file
	em_marker_on && read_next_emmc
	# the previous attempt's nonce is used only for this boot's marker verdict (so a copied marker cannot be replayed later)
	if [ -f "$S/attempt.prev" ]; then
		awk 'index($0, "nonce=") != 1' "$S/attempt.prev" > "$S/attempt.prev.new" && mv -f "$S/attempt.prev.new" "$S/attempt.prev"
	fi
	if [ "$STORAGE" = sd ]; then say "card marker B2DNEXT.TXT: ${NEXT:-(none or rejected)}"; else say "card markers not used (storage=$STORAGE: no card)"; fi
}
# the "next boot" marker of the internal storage (sector 2 of marker.img): bbos, off or update, used once (its nonce is recorded)
# A power-off request that counted at every boot would leave a phone that cannot be used, so two things that do not depend on
#   each other keep it to one boot: its nonce must read back as recorded, and this boot must follow a launch of Android (the
#   attempt record, which eval_prev has moved away by now).
# An old request does not count either: BB10 may go off before the chooser reads it (an empty battery), and the phone would
#   then turn itself off when it is next switched on. Its age is by BB10's clock alone: now - the launch - Android's uptime.
#   Without a usable time (or with a clock set back) it counts, and the dialog's countdown is there for the user
POWER_OFF_FRESH_S=900
read_next_emmc() {
	em_next_marker
	case $MS_ST in
	new)
		NEXT=$MS_NEXT; NEXT_SRC="Restart to BB10 in Android, marker on the internal storage"
		[ "$NEXT" = off ] && NEXT_SRC="power off in Android, marker on the internal storage"
		[ "$NEXT" = update ] && NEXT_SRC="update left by Android, marker on the internal storage"
		;;
	old) say "internal storage marker (next boot): already used" ;;
	bad) say "internal storage marker (next boot) rejected: $MS_WHY" ;;
	esac
	case $MS_ST in new | bad) [ -n "$MS_N" ] && em_seen next "$MS_N" ;; esac
	if [ "$NEXT" = off ]; then
		if [ "$(kv "$MSEEN" next)" != "$MS_N" ]; then
			NEXT=; say "power-off request ignored: it could not be recorded as used"
		elif [ "$PREV_STAGE" != launch ]; then
			NEXT=; say "power-off request ignored: this start of BB10 does not follow a start of Android (stage=${PREV_STAGE:-none})"
		else
			ro_now=$(epoch); ro_age=
			if is_epoch "$MS_UP" && is_epoch "$PREV_LAUNCH" && is_epoch "$ro_now"; then ro_age=$((ro_now - PREV_LAUNCH - MS_UP)); fi
			if [ -n "$ro_age" ] && [ "$ro_age" -gt $POWER_OFF_FRESH_S ]; then
				NEXT=; say "power-off request ignored: Android was turned off ${ro_age} s ago"
			else
				say "power-off request: Android was turned off ${ro_age:-(time unknown)} s ago"
			fi
		fi
	fi
	say "internal storage marker (next boot): ${NEXT:-none}"
}
read_next_file() {
	nm=$(card_marker B2DNEXT.TXT) || return 0
	nx_l=$(awk 'NR == 1 { print; exit }' "$nm" 2>/dev/null)
	rm -f "$nm"; sync
	case $(print -r - "$nx_l" | awk '{ print $1 }') in
	bbos) NEXT=bbos ;;
	android)
		nx_n=$(field "$nx_l" n=); nx_t=$(field "$nx_l" t=); nx_p=$(kv "$S/attempt.prev" nonce)
		if is_hex64 "$nx_p" && [ "$nx_n" = "$nx_p" ] && nx_w=$(mk_token next-android "$nx_p") && [ "$nx_t" = "$nx_w" ]; then
			NEXT=android
		else
			say "card B2DNEXT.TXT=android rejected (nonce or token of the previous attempt does not match)"
		fi
		;;
	*) say "card B2DNEXT.TXT ignored: unknown format" ;;
	esac
}

# ---------------------------------------------------------------- chooser
# CHOICE=android|bbos, SAVE=1 (checkbox), HOW=reason. $1 = automatic start or not (1/0), $2 = the reason when not automatic
choose() {
	ch_auto=$1; ch_why=$2
	CHOICE=; SAVE=0; HOW=
	if [ "$ch_auto" = 1 ]; then
		ch_def=$DEFAULT; ch_left=$COUNTDOWN
	else
		ch_def=bbos; ch_left=$ASK_TIMEOUT
	fi
	# "Stay on BB10" is always the highlighted (Enter) button: the irreversible side (Android) is never the default button. When time runs out the default choice is taken
	ch_idx=0
	ch_btn=$(j_buttons "bbos=Stay on BB10" "android=Start Android")
	ch_key=; [ "$SKIPKEY" = bid_minus ] && ch_key="\nHold Volume Down to stay on BB10."
	[ "$SKIPKEY" = bid_plus ] && ch_key="\nHold Volume Up to stay on BB10."
	if [ "$ch_auto" != 1 ]; then ch_title="Start Android?"; elif [ "$ch_def" = android ]; then ch_title="Starting Android"; else ch_title="Staying on BB10"; fi
	ch_text() {
		if [ "$ch_auto" != 1 ]; then
			print -r - "Android won't start on its own: ${ch_why}.\nIf you don't choose, BB10 stays on."
		elif [ "$ch_def" = android ]; then
			print -r - "Starting Android (LineageOS) in ${ch_left} s...$ch_key"
		else
			print -r - "Staying on BB10 in ${ch_left} s.\nTap Start Android to switch."
		fi
	}
	app_icon_url
	ch_desc() { j_alert "$ch_title" "$(ch_text)" "$ch_btn" "$ch_idx" "Always use this choice"; }
	say "chooser: auto=$ch_auto default=$ch_def countdown=$ch_left${ch_why:+ why=$ch_why} shape=$DLG_SHAPE"
	# the same choice is offered on the app screen (if the app is open, the choice can be made there). Only a choice carrying the number in choose.on is accepted
	ch_seq="$$.$(epoch)"
	rm -f "$S/choice"; print -r - "$ch_seq" > "$S/choose.on"
	st_put choose 1 chseq "$ch_seq" chleft "$ch_left" chdef "$ch_def" chauto "$ch_auto" chwhy "$(s_clean "$ch_why")"
	ch_app=0
	if [ "$BOOT_APP" = 1 ] && app_gid; then
		say "boot_app=1: launching the app ($APPDN)"
		print -r - "msg::launchApp${NL}id::bb2droid${NL}dat::$APPDN" >> "$NAVC" 2>/dev/null
		cw=0; while [ $cw -lt 6 ]; do app_fg && { ch_app=1; break; }; $SLEEP 1; cw=$((cw + 1)); done
		say "the app $( [ $ch_app = 1 ] && print 'came to the front' || print 'did not come to the front -> dialog' )"
	fi
	ch_shown=0
	dlg_newid chooser_choice; CH_ID=$DLG_ID
	if [ $ch_app = 0 ] && dlg_show "$CH_ID" AlertDialog "$(ch_desc)"; then ch_shown=1; fi
	JA_ICON=
	# if the chooser could not be shown (and the app is not in front either), never go to Android automatically with nobody watching
	if [ $ch_shown = 0 ] && [ $ch_app = 0 ]; then CHOICE=bbos; HOW=no-dialog; ch_close; say "could not show the chooser -> BB10"; say "choice: $CHOICE (how=$HOW save=$SAVE)"; return 0; fi
	ch_fb=0
	while [ "$ch_left" -gt 0 ]; do
		if [ -f "$S/choice" ]; then
			read -r cc_v cc_s < "$S/choice"; rm -f "$S/choice"
			case $cc_v in android | bbos) [ "$cc_s" = "$ch_seq" ] && { CHOICE=$cc_v; HOW=app; break; } ;; esac
		fi
		# the choice was shown only in the app and the app went to the background: switch to the dialog
		if [ $ch_app = 1 ] && ! app_fg; then
			ch_app=0; say "the app went to the background -> chooser dialog"
			dlg_show "$CH_ID" AlertDialog "$(ch_desc)" && ch_shown=1
			[ $ch_shown = 1 ] || { CHOICE=bbos; HOW=no-dialog; break; }
		fi
		if [ $ch_shown = 1 ] && dlg_poll && { [ -z "$DR_ID" ] || [ "$DR_ID" = "$CH_ID" ]; }; then
			if [ -n "$DR_CTX" ]; then
				case $DR_CTX in android | bbos) CHOICE=$DR_CTX; SAVE=$DR_CHK; HOW=button; ch_shown=0; break ;; esac
			elif [ "$DR_GONE" = 1 ]; then
				# closed without a button, by the back key for example (update answers not found), or closed by the navigator: this boot stays on BB10
				CHOICE=bbos; HOW=closed; ch_shown=0; break
			elif [ -n "$DR_ERR" ] && [ "$DR_RES" = show ] && [ $ch_fb = 0 ] && [ "$DLG_SHAPE" = full ]; then
				# if the server did not accept the extended keys (default button, checkbox), show again with only the keys the stock scripts use
				say "chooser error reply -> showing again in the plain shape: $DR_ERR"
				DLG_SHAPE=plain; ch_fb=1
				dlg_newid chooser_choice; CH_ID=$DLG_ID
				dlg_show "$CH_ID" AlertDialog "$(ch_desc)"
			fi
		fi
		if key_down; then CHOICE=bbos; HOW=key; break; fi
		if [ -f "$S/cancel" ]; then rm -f "$S/cancel"; CHOICE=bbos; HOW=cancel-file; break; fi
		# if the phone gets locked during an automatic countdown (the user walked away), do not go automatically: this boot stays on BB10.
		# With locked_ok=1 (test phones) the lock screen does not stop it; an unknown lock state still does
		if [ "$ch_auto" = 1 ]; then
			lock_now
			if [ "$LOCK" != notLocked ] && { [ "$LOCKED_OK" != 1 ] || [ "$LOCK" = unknown ]; }; then CHOICE=bbos; HOW="locked($LOCK)"; break; fi
		fi
		$SLEEP 1
		ch_left=$((ch_left - 1))
		st_put chleft "$ch_left"
		if [ $ch_shown = 1 ] && [ "$ch_auto" = 1 ] && [ "$ch_left" -gt 0 ]; then
			# only messageText is sent: the server merges desc_obj key by key, and the checkbox state must not be reset
			dlg_update "$CH_ID" "{\"messageText\":\"$(ch_text)\"}"
		fi
	done
	if [ -z "$CHOICE" ]; then
		CHOICE=$ch_def; HOW=timeout
	fi
	[ $ch_shown = 1 ] && dlg_cancel "$CH_ID"
	ch_close
	say "choice: $CHOICE (how=$HOW save=$SAVE)"
}
ch_close() { rm -f "$S/choose.on" "$S/choice"; st_put choose 0 chleft ""; }

# ---------------------------------------------------------------- state for the app screen (status object)
# The full-screen app reads it with ?wait,delta. One print = one write that overwrites several attributes (PPS changes only
#   the attributes written; opening with >> avoids O_TRUNC). Nothing is written when the object is missing (created here it
#   would be root-only and unreadable for the app; only ch_setup of serve creates it). Values are one line of ASCII.
#   flow: flow(switch|rehearsal|done) fseq step left log result(ok|cancel|fail) why todo
#         steps = "id:pend|run|done|fail|stop:start-epoch:seconds-taken:start-HHMMSS,..." (check reserve verify wait export dry wake handover)
#   boot choice: choose(1|0) chseq chleft chdef chauto chwhy.  notice: notice nseq.  serve: state ack t cfg info readywhy last
st_put() { # attribute value [attribute value ...]
	[ -f "$CH/status" ] || return 0
	sp=
	while [ $# -ge 2 ]; do sp="$sp${sp:+$NL}$1::$2"; shift 2; done
	print -r - "$sp" >> "$CH/status" 2>/dev/null
	return 0
}
s_clean() { print -r - "$1" | awk 'NR == 1 { gsub(/[^ -~]/, " "); printf "%s", substr($0, 1, 160) }'; }
ST_NSEQ=0
st_notice() { ST_NSEQ=$((ST_NSEQ + 1)); say "app notice: $1"; st_put notice "$1" nseq "$$.$ST_NSEQ.$(epoch)"; }
# is the app in front right now: serve writes the time to state/app.fg at every hello and "seen fg" of the app (in front if within 40 s)
app_fg() {
	[ -f "$S/app.fg" ] || return 1
	af_t=$(cat "$S/app.fg" 2>/dev/null); is_epoch "$af_t" || return 1
	af_n=$(epoch); is_epoch "$af_n" || return 1
	[ $((af_n - af_t)) -le 40 ] && [ $((af_t - af_n)) -le 5 ]
}
# final notice: no system dialog while the app is in front (the app screen shows the same two lines). Sets FIN_S (seconds for finish) and INFO_ID
# go over SSH: a toast instead of a notice that waits up to 5 min for OK. The process and its flow lock end within seconds, so
#   the computer, which reads boot.log, can start the next run (an armed go after a rehearsal) at once
end_info() { # text title
	if app_fg; then say "final notice goes to the app screen (no dialog): $2"; INFO_ID=; FIN_S=0; return 0; fi
	if [ "${go_from:-}" = ssh ]; then say "final notice as a toast (go over SSH): $2"; toast "$2. $1"; INFO_ID=; FIN_S=6; return 0; fi
	dlg_info "$1" "$2"; FIN_S=300
}
FL_IDS="check reserve verify wait export dry wake handover"
FL_ON=0
fl_steps() {
	fs=
	for fx in $FL_IDS; do eval "fs=\"\$fs\${fs:+,}$fx:\$FS_$fx:\$FT_$fx:\$FD_$fx:\$FC_$fx\""; done
	print -r - "$fs"
}
fl_begin() { # origin (ssh|app|boot)
	FL_ON=1; FL_SEQ=$(epoch)
	for fx in $FL_IDS; do eval "FS_$fx=pend; FT_$fx=0; FD_$fx=0; FC_$fx=0"; done
	if [ "$ARMED" = 1 ]; then FL_KIND=switch; fb_m=armed; else FL_KIND=rehearsal; fb_m="rehearsal, stops before the handover"; fi
	FL_L1=; FL_L2=; FL_L3=; FL_L4=; FL_L5=
	print -r - "$$ $FL_KIND $FL_SEQ" > "$S/flow.cur"
	st_put flow "$FL_KIND" fseq "$$.$FL_SEQ" step "" left "" result "" why "" todo "" log "" steps "$(fl_steps)"
	fl_log "Started from $1 ($fb_m)"
}
# start of a step: the running step ends, later steps go back to pending (when the same step runs again for the next pet)
fl_step() {
	[ "$FL_ON" = 1 ] || return 0
	fn=$(epoch); is_epoch "$fn" || fn=0
	fcl=$(date +%H%M%S 2>/dev/null); case $fcl in "" | *[!0-9]*) fcl=0 ;; esac
	fa=0
	for fx in $FL_IDS; do
		if [ "$fx" = "$1" ]; then eval "FS_$fx=run; FT_$fx=$fn; FD_$fx=0; FC_$fx=$fcl"; fa=1
		elif [ $fa = 1 ]; then eval "FS_$fx=pend; FT_$fx=0; FD_$fx=0; FC_$fx=0"
		else eval "if [ \"\$FS_$fx\" = run ]; then FS_$fx=done; FD_$fx=\$((fn - FT_$fx)); fi"
		fi
	done
	st_put step "$1" left "" steps "$(fl_steps)"
}
fl_left() { [ "$FL_ON" = 1 ] && st_put left "$1"; return 0; }
# recent log for the app screen (English, 5 lines, joined with " | ")
fl_log() {
	[ "$FL_ON" = 1 ] || return 0
	FL_L1=$FL_L2; FL_L2=$FL_L3; FL_L3=$FL_L4; FL_L4=$FL_L5
	FL_L5="$(date +%H:%M:%S 2>/dev/null) $(s_clean "$1")"
	fl_j=
	for fl_x in "$FL_L1" "$FL_L2" "$FL_L3" "$FL_L4" "$FL_L5"; do [ -n "$fl_x" ] && fl_j="$fl_j${fl_j:+ | }$fl_x"; done
	st_put log "$fl_j"
}
fl_end() { # ok|cancel|fail cause what-to-do
	[ "$FL_ON" = 1 ] || return 0
	fn=$(epoch); is_epoch "$fn" || fn=0
	case $1 in ok) fe_s=done ;; cancel) fe_s=stop ;; *) fe_s=fail ;; esac
	for fx in $FL_IDS; do eval "if [ \"\$FS_$fx\" = run ]; then FS_$fx=$fe_s; FD_$fx=\$((fn - FT_$fx)); fi"; done
	FL_ON=0
	rm -f "$S/flow.cur"
	st_put flow done result "$1" why "$(s_clean "$2")" todo "$(s_clean "$3")" left "" steps "$(fl_steps)"
}

# ---------------------------------------------------------------- progress window
WAIT_HIDDEN=1
W_ID=
W_WARNED=0
w_text() { # seconds left
	if [ "$1" -le 30 ]; then
		print -r - "Switching to Android in about ${1} s.\nSave your work now."
	elif [ "$1" -lt 90 ]; then
		print -r - "Preparing Android... about 1 min left.\nHide to keep using BB10 meanwhile."
	else
		print -r - "Preparing Android... about $(( ($1 + 30) / 60 )) min left.\nHide to keep using BB10 meanwhile."
	fi
}
# progress window: [Cancel] [Hide], the highlighted button is Hide (keeps waiting). Cancel stops this switch and stays on BB10
wait_show() {
	if app_fg; then say "progress shown in the app instead of a dialog (the app is in front)"; return 0; fi
	[ "$WAIT_HIDDEN" = 1 ] || dlg_cancel "$W_ID"
	dlg_newid chooser_wait; W_ID=$DLG_ID
	WAIT_HIDDEN=0
	dlg_show "$W_ID" AlertDialog "$(j_alert "Preparing Android" "$(w_text "$1")" "$(j_buttons "cancel=Cancel" "hide=Hide")" 1 "")"
}
wait_update() { [ "$WAIT_HIDDEN" = 1 ] && return 0; dlg_update "$W_ID" "{\"messageText\":\"$(w_text "$1")\"}"; }
wait_close() { [ "$WAIT_HIDDEN" = 1 ] || dlg_cancel "$W_ID"; WAIT_HIDDEN=1; }
# every second while waiting: 1 if cancelled. The reason goes to CANCEL_HOW
ui_tick() {
	CANCEL_HOW=
	if dlg_poll && { [ -z "$DR_ID" ] || [ "$DR_ID" = "$W_ID" ]; }; then
		case $DR_CTX in
		cancel) WAIT_HIDDEN=1; CANCEL_HOW=button; return 1 ;;
		hide) WAIT_HIDDEN=1; say "progress window hidden (button)" ;;
		"") [ "$DR_GONE" = 1 ] && [ "$WAIT_HIDDEN" = 0 ] && { WAIT_HIDDEN=1; say "progress window closed without a button (treated as hidden): $DR_ERR"; } ;;
		esac
	fi
	if key_held; then CANCEL_HOW=key; return 1; fi
	if [ -f "$S/cancel" ]; then rm -f "$S/cancel"; CANCEL_HOW=cancel-file; return 1; fi
	return 0
}
# Wait $1 seconds, updating the progress window. $2 = seconds still needed after that until the launch (display only). 1 if cancelled.
# The end is set by the clock (date -t), not by a loop count (each round adds tool calls and takes longer than 1 s).
wait_secs() {
	ws_extra=${2:-15}
	ws_now=$(epoch)
	case $ws_now in "" | *[!0-9]*) ws_now=0 ;; esac
	ws_end=$((ws_now + $1))
	ws_last=-1
	while :; do
		ws_now=$(epoch)
		case $ws_now in "" | *[!0-9]*) say "could not read date -t"; return 0 ;; esac
		ws_n=$((ws_end - ws_now))
		[ "$ws_n" -gt 0 ] || break
		ui_tick || return 1
		ws_rem=$((ws_n + ws_extra))
		if [ "$ws_rem" -le 30 ] && [ "$WAIT_HIDDEN" = 1 ] && [ "$W_WARNED" != 1 ]; then
			W_WARNED=1; wait_show "$ws_rem"
		elif [ $((ws_n / 5)) != "$ws_last" ]; then
			ws_last=$((ws_n / 5))
			wait_update "$ws_rem"
			fl_left "$ws_n"
		fi
		$SLEEP 1
	done
	return 0
}

# ---------------------------------------------------------------- Android path
abort_android() { # reason [keep]
	sd_stop
	wd_on
	rm -f "$BIDEF" "$BIDES"
	wait_close
	say "ANDROID-ABORT: $1"
	if [ "$2" = keep ]; then
		att_stage "risk:$3"
	else
		att_undo
	fi
	result "aborted: $1"
	ui_fail "$1"
	fl_log "Stopped: $1"
	case $1 in *ancel*) fl_end cancel "$UF_CAUSE" "$UF_DO" ;; *) fl_end fail "$UF_CAUSE" "$UF_DO" ;; esac
	end_info "$UF_CAUSE\n$UF_DO" "Stayed on BB10"
	finish $FIN_S "$INFO_ID"
}

reserve() { # name size expected-address
	run_tool 30 "reserve-$1" "$PMEM" -l "$S/pmem-object.log" reserve "$1" "$2"
	show_out
	rv_pa=$(awk -v n="name=$1" '$1 == "PMEM" && $2 == "reserve" && $3 == n && index($4, "pa=0x") == 1 { v = substr($4, 6) } END { print v }' "$OUTF")
	say "reserve $1 rc=$RC pa=0x$rv_pa (expected 0x$3)"
	[ "$RC" = 0 ] && [ "$rv_pa" = "$3" ]
}

bide_status() {
	run_tool 30 bide-status "$BIDE" status
	awk '$2 == "timer" || $2 == "RESULT" || $2 == "check" { print "    " $0 }' "$OUTF"
	BLEFT=$(awk '$1 == "TZWDT" && $2 == "timer" { for (i = 3; i <= NF; i++) if (index($i, "left_s=") == 1) v = substr($i, 8) } END { print v }' "$OUTF")
	BLEFT=${BLEFT%%.*}
	is_uint "$BLEFT" || BLEFT=
	BRES=$(last_line "$OUTF" "TZWDT RESULT")
	case $BRES in
	*token=MISMATCH*) BTOK=MISMATCH ;;
	*H-UNSTABLE*) BTOK=UNSTABLE ;;
	*token=MATCH*) BTOK=MATCH ;;
	*) BTOK=UNVERIFIED ;;
	esac
}
# export writes into the only folder tzwdt-state accepts (/var/rootdata/bb2droid, whose parent is mode 777). That folder is checked to be root-owned and write-protected,
# and the file is copied at once to the root-only state/tzwdt.txt, which is what handoff-loader gets (handoff-loader does not restrict the --tzwdt-state path).
# $1 = early (fork): an export before the pet. It takes VERIFIED-H as well as MATCH (with the H saved in VHF by an earlier
# MATCH export) and needs only MIN_LEFT_EXPORT_VH seconds to the next stock pet. XVH=1 when the export is VERIFIED-H.
bide_export() {
	rm -f "$BIDEF" "$BIDES"
	XVH=0
	if ! rundir_safe; then XRES="handoff folder: $SEC_WHY"; say "export stopped: $XRES"; return 1; fi
	be_min=$MIN_LEFT_EXPORT
	if [ "$1" = early ]; then
		be_min=$MIN_LEFT_EXPORT_VH
		if [ -s "$VHF" ] && sec_file "$VHF"; then
			run_tool 30 bide-export "$BIDE" --verified-h "$VHF" export "$BIDEF" 16
		else
			run_tool 30 bide-export "$BIDE" export "$BIDEF" 16
		fi
	else
		run_tool 30 bide-export "$BIDE" export "$BIDEF" 16
	fi
	awk '$2 == "export" || $2 == "export:" || $2 == "RESULT" || $2 == "WARN" || $2 == "warn" { print "    " $0 }' "$OUTF"
	be_line=$(awk '$1 == "TZWDT" && $2 == "export" { v = $0 } END { print v }' "$OUTF")
	XLEFT=$(field "$be_line" left_s=); XLEFT=${XLEFT%%.*}
	is_uint "$XLEFT" || XLEFT=0
	XRES=$(last_line "$OUTF" "TZWDT RESULT")
	say "export${1:+ ($1)} rc=$RC left_s=$XLEFT $XRES"
	case $XRES in
	*"rc=0 EXPORTED token=MATCH") ;;
	*"rc=0 EXPORTED token=VERIFIED-H") [ "$1" = early ] || { rm -f "$BIDEF"; return 1; }; XVH=1 ;;
	*) rm -f "$BIDEF"; return 1 ;;
	esac
	[ -s "$BIDEF" ] && [ "$XLEFT" -ge "$be_min" ] || { rm -f "$BIDEF"; XVH=0; return 1; }
	if ! rundir_safe || ! sec_file "$BIDEF"; then say "bad permissions after export: $SEC_WHY"; rm -f "$BIDEF"; return 1; fi
	be_h=$(sha_of "$BIDEF")
	cp "$BIDEF" "$BIDES.new" && chmod 600 "$BIDES.new" && mv -f "$BIDES.new" "$BIDES" || { rm -f "$BIDEF" "$BIDES.new"; return 1; }
	rm -f "$BIDEF"
	[ -n "$be_h" ] && [ "$(sha_of "$BIDES")" = "$be_h" ] || { say "the copy of the bide state differs"; rm -f "$BIDES"; XVH=0; return 1; }
	[ "$XVH" = 1 ] || save_vh
	return 0
}

# A MATCH export proves its H against the token the daemon really sent. H was the same in every BB10 boot on the phone
# (docs/boot-time.md), so it is kept (root-only, state/) for tzwdt-state --verified-h. Nothing else reads the file.
save_vh() {
	sv_h=$(awk -F= '$1 == "h" && length($2) == 64 && $2 ~ /^[0-9a-f]+$/ { print $2; exit }' "$BIDES" 2>/dev/null)
	[ -n "$sv_h" ] || return 0
	[ -f "$VHF" ] && [ "$(cat "$VHF" 2>/dev/null)" = "h=$sv_h" ] && return 0
	( umask 077; print -r - "h=$sv_h" > "$VHF.new" ) 2>/dev/null && mv -f "$VHF.new" "$VHF" 2>/dev/null &&
		say "verified H saved for exports between pets ($(print -r - "$sv_h" | cut -c1-16)..)"
}

# Wait for the first (or next) stock pet, then export. 0 = BIDES is ready, 1 = stopped (reason in TZ_WHY), 2 = cancelled
# $1 = next: do not use the current window even if time is left, wait for the next pet (when the launch was deferred because the screen was off)
PETS=0
# exports tried at each pet, one after the other (each takes a second or more: run_tool polls every second)
PET_TRIES=6
tz_ready() {
	TZ_WHY=
	tz_skip=0; [ "$1" = next ] && tz_skip=1
	TZ_EARLY=0; TZ_VHOPT=
	# Fork: before waiting, an export now. With the buffer still holding the last pet it is MATCH; after another TrustZone
	# command it is VERIFIED-H when the saved H is equal. Not after a refusal of such an export (TZ_NO_EARLY): then the pet.
	if [ $tz_skip = 0 ] && [ "$VERIFIED_H" = 1 ] && [ "${TZ_NO_EARLY:-0}" = 0 ]; then
		fl_step export
		if bide_export early; then
			TZ_EARLY=1
			[ "$XVH" = 1 ] && TZ_VHOPT=--accept-verified-h
			if [ "$XVH" = 1 ]; then fl_log "Watchdog state exported with the verified H (${XLEFT} s to the next pet)"
			else fl_log "Watchdog state exported without waiting (${XLEFT} s to the next pet)"; fi
			return 0
		fi
		case $XRES in "handoff folder:"*) TZ_WHY=$XRES; return 1 ;; esac
		say "no export before the pet (${XRES:-none}, left_s=$XLEFT) -> waiting for the pet"
		fl_step wait
	fi
	while :; do
		bide_status
		say "bide status left_s=${BLEFT:-?} token=$BTOK pets_waited=$PETS"
		case $BTOK in
		MISMATCH) TZ_WHY="TrustZone token check MISMATCH (tzwdt-state)"; return 1 ;;
		UNSTABLE) TZ_WHY="TrustZone H unstable (tzwdt-state)"; return 1 ;;
		esac
		[ -n "$BLEFT" ] || { TZ_WHY="TrustZone status failed (tzwdt-state rc=$RC)"; return 1; }
		if [ $tz_skip = 0 ] && [ "$BTOK" = MATCH ] && [ "$BLEFT" -ge "$MIN_LEFT_EXPORT" ]; then
			fl_step export
			bide_export && { fl_log "Watchdog state exported (${XLEFT} s left in the window)"; return 0; }
			case $XRES in "handoff folder:"*) TZ_WHY=$XRES; return 1 ;; esac
			say "export conditions not met (token, left_s) -> waiting for the next pet"
			fl_step wait
			fl_log "Export conditions not met: waiting for the next pet"
			rm -f "$BIDEF" "$BIDES"
			bide_status
			[ -n "$BLEFT" ] || { TZ_WHY="TrustZone status failed (tzwdt-state rc=$RC)"; return 1; }
		fi
		if [ "$PETS" -ge "$TZ_CYCLES" ]; then
			TZ_WHY="TrustZone window not met after ${PETS} watchdog pets"; return 1
		fi
		PETS=$((PETS + 1))
		tz_skip=0
		W_WARNED=0
		att_stage safe:wait-pet
		say "waiting ${BLEFT} s for the next stock watchdog pet, then exporting at once"
		fl_log "Waiting for the TrustZone watchdog pet (about ${BLEFT} s)"
		fl_left "$BLEFT"
		wait_secs "$BLEFT" 15 || return 2
		# At the pet: export at once, and again right after a failed try, PET_TRIES times in all. The pet's token is checked
		# against the buffer that TrustZone commands share, and the next TrustZone command of anyone reuses that buffer; a status
		# call first was too late once on a phone (token UNVERIFIED 3 s after the pet), and a whole period of 480 s was lost
		# waiting for the next one. An export before the pet fails its left_s check, one during it finds the counter moving;
		# both are tried again. What a failed export left is deleted by bide_export; the status below is the way the loop went
		# before. A try can take up to 30 s (run_tool's limit), so the button, the key and the cancel file are read between
		# tries as they are during the wait.
		pw_n=0
		while [ $pw_n -lt "$PET_TRIES" ]; do
			fl_step export
			bide_export && { fl_log "Watchdog state exported at the pet (${XLEFT} s left in the window)"; return 0; }
			case $XRES in "handoff folder:"*) TZ_WHY=$XRES; return 1 ;; esac
			pw_n=$((pw_n + 1))
			ui_tick || return 2
		done
		say "no export at the pet after $PET_TRIES tries (last: ${XRES:-none}) -> status"
		fl_step wait
	done
}

# dry run (wfe, bide, left 0). 0 passed, 1 stopped (DRY_WHY), 2 export again, 3 CPU1 lost, 4 cancelled
dry_run() {
	dr_try=1
	while :; do
		recheck dry || { DRY_WHY="$RECHECK_WHY"; return 1; }
		att_stage risk:dry
		cpu_step dry 60 --dry handoff --blob "$BUNDLE" --pmem-base "$PMEM_PA" --park-base "$PARK_PA" --park wfe --tzwdt-state "$BIDES" --min-left-s 0 $TZ_VHOPT $PRIO_ARGS
		dr_rc=$RC
		att_stage safe:dry-done
		[ "$dr_rc" = 0 ] && return 0
		case $RES in
		*HANDOFF-CPU1-LOST*) att_stage risk:cpu1-lost; DRY_WHY="self-test: CPU1 did not come back (HANDOFF-CPU1-LOST)"; return 3 ;;
		*REFUSED-TZ-COUNTER* | *REFUSED-TZ-BUFFER* | *EXPORT-TZBUF*) DRY_WHY="$RES"; return 2 ;;
		*HANDOFF-ABORTED-CPU1-NOT-IN-STUB* | *ABORTED-CPU1-NOT-PARKED* | *REFUSED-TABLE-UNSTABLE* | *HANDOFF-CPU1-LATE*) ;;
		*) DRY_WHY="self-test failed rc=$dr_rc ${RES:-}"; return 1 ;;
		esac
		[ "$dr_rc" = 137 ] && { DRY_WHY="self-test timed out"; return 1; }
		[ $dr_try -ge "$DRY_TRIES" ] && { DRY_WHY="self-test failed ${dr_try} times: $RES"; return 1; }
		dr_try=$((dr_try + 1))
		ui_tick || { DRY_WHY="cancelled ($CANCEL_HOW)"; return 4; }
	done
}

# just before the launch: wake the screen -> panel 0x3 -> watchdog -d 4 -> 0x46 -> USB controller on -> start reading the card (storage=sd only; with
# storage=emmc the recheck right before the launch makes and compares the map instead). 0 ready, 1 stopped, 2 deferred (next pet)
prelaunch() {
	PRE_WHY=
	wait_close
	toast "Switching to Android..."
	pl_i=1
	while [ $pl_i -le 3 ]; do
		wake
		$SLEEP 1
		panel_val
		say "wake $pl_i: brightness=$(bright) panel reset line=$PV"
		[ "$PV" = 0x00000003 ] && break
		pl_i=$((pl_i + 1))
	done
	[ "$PV" = 0x00000003 ] || { PRE_WHY="the screen did not turn on (panel 0x00801614=$PV)"; return 2; }
	if key_down || [ -f "$S/cancel" ]; then rm -f "$S/cancel"; PRE_WHY="cancelled (just before the switch)"; return 1; fi
	att_stage risk:watchdog-off
	wd_off || { PRE_WHY="watchdog did not pause (SSBI 0x2b1=$SV, expected 0x46)"; return 1; }
	usb_on
	if [ "$STORAGE" = sd ]; then
		card_ok || { PRE_WHY="$CARD_WHY"; return 1; }
		sd_start
		$SLEEP "$SD_PREFETCH_S"
		sd_alive || { PRE_WHY="SD card read stopped at once (card removed?)"; return 1; }
	fi
	panel_val
	[ "$PV" = 0x00000003 ] || { PRE_WHY="the screen turned off just before the switch (panel $PV)"; return 2; }
	return 0
}
# locked_ok=1 only: the lock screen can turn the screen off sooner than BB10's screen timeout, and the recheck after prelaunch
# (with storage=emmc a new map) takes several seconds. Right before the switch the panel is read again and, if it is off,
# the screen is woken (up to three times). 1 = still off: the switch is stopped (a handoff with the panel off leaves it dark)
screen_last() {
	[ "$LOCKED_OK" = 1 ] || return 0
	sl_i=0
	while :; do
		panel_val
		[ "$PV" = 0x00000003 ] && { say "screen right before the switch: panel $PV (wakes: $sl_i)"; return 0; }
		[ $sl_i -ge 3 ] && break
		sl_i=$((sl_i + 1))
		wake
		$SLEEP 1
	done
	say "screen right before the switch: panel $PV after $sl_i wakes"
	return 1
}

# The real launch. If it returns, the loader refused or failed (QNX is still alive); on success it never returns.
launch() {
	hook_ok "the boot chooser hands over to Android"
	ATT_LAUNCH=$(epoch)
	att_stage launch
	la_x=; [ "$STORAGE" = emmc ] && la_x=" storage=emmc map=$(kv "$SUMS" emmc.map)"
	result "launch bundle=$(kv "$SUMS" bundle) pmem=$PMEM_PA park=$PARK_PA$la_x"
	la_min=$LAUNCH_MIN_LEFT; [ "${TZ_EARLY:-0}" = 1 ] && la_min=$LAUNCH_MIN_LEFT_VH
	say "LAUNCH handoff-loader handoff --blob $BUNDLE --pmem-base $PMEM_PA --park-base $PARK_PA --park wfe --tzwdt-state $BIDES --min-left-s $la_min${TZ_VHOPT:+ $TZ_VHOPT}${PRIO_ARGS:+ $PRIO_ARGS} (attempt $((LR_N + 1)) of at most $((LAUNCH_RETRIES + 1)))"
	sync
	sync
	"$CPU" -l "$CPULOG" handoff --blob "$BUNDLE" --pmem-base "$PMEM_PA" --park-base "$PARK_PA" --park wfe --tzwdt-state "$BIDES" --min-left-s "$la_min" $TZ_VHOPT $PRIO_ARGS > "$S/handoff.out" 2>&1 < /dev/null 5<&- 6<&-
	LRC=$?
	LR_T0=$ATT_LAUNCH
	ATT_LAUNCH=
	att_stage safe:launch-returned
	awk '{ print "    " $0 }' "$S/handoff.out"
	LRES=$(last_line "$S/handoff.out" "LOADER RESULT")
	say "handoff returned rc=$LRC ${LRES:-(no RESULT line)}"
}

# A launch came back with HANDOFF-ABORTED-CPU1-NOT-PARKED: CPU0 was masked for its poll, the loader's thread on CPU1 did
# not park in that time, and the loader backed out. Nothing was switched, the loader has cleared its Q20Z block again and
# both threads are back in QNX: the phone is as it was before the launch (seen on a phone once, 2026-12-19).
# 0 = launch once more in the same watchdog window, with the same export and the dry run that passed with it. Everything
#     after the dry run runs again: the card marker (same nonce: it is the same attempt), the screen, the watchdog pause,
#     the card read, the sha256 recheck, and in the loader its last look at the TrustZone counter and the time left, the
#     park page and the Q20Z block. The failure count was raised once when the Android path began and stays as it is.
# 1 = no (LR_WHY): the launches are used up, or what is left of the window is below what a launch needs.
# The time left is the loader's own figure from its last look, less the seconds since the loader was started; the loader
# decides again at its next last look, and its refusal (REFUSED-TZ-LEFT) is handled as for a first launch.
LR_N=0
LR_T0=
launch_again() {
	# one thread list of the whole phone per launch that came back this way (name, priority, state of every thread): what
	# else wanted the cores. Overwritten each time, at most 3000 lines, root-only like everything in state/
	run_tool 10 pidin pidin
	awk 'NR <= 3000' "$OUTF" > "$S/pidin-not-parked.txt" 2>/dev/null
	rm -f "$OUTF"
	say "thread list saved: $S/pidin-not-parked.txt (pidin rc=$RC)"
	if [ "$LR_N" -ge "$LAUNCH_RETRIES" ]; then LR_WHY="CPU1 not parked in $((LR_N + 1)) launches"; return 1; fi
	la_ms=$(awk 'index($0, "LOADER handoff tz last look:") == 1 { for (i = 1; i + 2 <= NF; i++) if ($i == "pet" && $(i + 1) == "in") v = $(i + 2) } END { print v }' "$S/handoff.out" 2>/dev/null)
	la_now=$(epoch)
	la_left=
	if is_uint "$la_ms" && is_epoch "$la_now" && is_epoch "$LR_T0" && [ "$la_now" -ge "$LR_T0" ]; then la_left=$((la_ms / 1000 - (la_now - LR_T0))); fi
	# the steps before the loader's next last look take the card prefetch and a few seconds more
	la_need=$((${la_min:-$LAUNCH_MIN_LEFT} + SD_PREFETCH_S + 3))
	if [ -z "$la_left" ] || [ "$la_left" -lt "$la_need" ]; then
		LR_WHY="CPU1 not parked, and ${la_left:-an unknown number of} s are left of the watchdog window (another launch needs $la_need)"; return 1
	fi
	LR_N=$((LR_N + 1))
	say "LAUNCH-RETRY $LR_N of $LAUNCH_RETRIES: CPU1 did not park in time and nothing was switched. $la_left s are left of the watchdog window (needs $la_need): launching again with every check from the card marker on"
	result "launch-retry $LR_N of $LAUNCH_RETRIES left_s=$la_left (cpu1 not parked, nothing switched)"
	fl_log "CPU1 did not park in time: nothing was switched. Launching again ($LR_N of $LAUNCH_RETRIES)"
	return 0
}

android_path() {
	rm -f "$S/.sdpid" "$S/.wdpid"
	att_begin
	up_open && abort_android "an update of Android is not finished ($UP_ST)"
	say "Android path begin: fails $ATT_FB -> $((ATT_FB + 1)), armed=$ARMED"
	if [ "$FL_ON" != 1 ]; then
		fl_begin boot; fl_step check
		if [ "$STORAGE" = emmc ]; then fl_log "Tools, kernel bundle and the map of the internal storage verified"; else fl_log "Tools and kernel bundle verified (sha256)"; fi
	fi
	wait_show 300
	cpu_step info 30 info || abort_android "self-test: handoff-loader info failed ($RES)"
	fl_log "handoff-loader info OK"
	ui_tick || abort_android "cancelled ($CANCEL_HOW)"
	if [ "$SELFTEST" = once ] && st_passed mmucycle5 && st_passed mmucycle1; then
		say "self-tests: this handoff-loader ($CPUSUM) has passed mmucycle1 and mmucycle5 before, skipping (selftest=once)"
		fl_log "Self-tests skipped (passed before with this handoff-loader)"
	else
		fl_log "Running the self-tests (mmucycle 1-5)"
		cpu_step mmucycle1 30 mmucycle --stage 1 || abort_android "self-test: mmucycle1 failed ($RES)"
		for s in 2 3 4 5 5s; do
			if [ "$s" = 5s ]; then
				cpu_step dry-mmucycle.$s 30 --dry mmucycle --stage 5 --solo || abort_android "self-test: dry-mmucycle 5 solo failed ($RES)"
			else
				cpu_step dry-mmucycle.$s 30 --dry mmucycle --stage "$s" || abort_android "self-test: dry-mmucycle $s failed ($RES)"
			fi
		done
		att_stage risk:mmucycle5
		cpu_step mmucycle5 30 mmucycle --stage 5 || abort_android "self-test: mmucycle5 failed ($RES)" keep mmucycle5-failed
		att_stage safe:selftest-done
		fl_log "Self-tests passed"
	fi
	ui_tick || abort_android "cancelled ($CANCEL_HOW)"
	fl_step reserve
	reserve bb2droid_trace 80000 "$PMEM_PA" || abort_android "memory reservation bb2droid_trace is 0x$rv_pa, expected 0x$PMEM_PA"
	reserve bb2droid_park 1000 "$PARK_PA" || abort_android "memory reservation bb2droid_park is 0x$rv_pa, expected 0x$PARK_PA"
	fl_log "Memory reserved: bb2droid_trace at 0x$PMEM_PA, bb2droid_park at 0x$PARK_PA"
	fl_step verify
	recheck check || abort_android "$RECHECK_WHY"
	cpu_step check 90 --check handoff --blob "$BUNDLE" --pmem-base "$PMEM_PA" --park-base "$PARK_PA" --park wfe || abort_android "self-test: handoff check failed ($RES)"
	fl_log "Bundle re-verified (sha256), loader check passed"
	PETS=0
	TZ_NEXT=
	TZ_NO_EARLY=0
	LR_N=0
	LR_AGAIN=0
	while :; do
		# LR_AGAIN=1: launch_again said yes. The window, the export and the passed dry run are those of the launch before
		if [ $LR_AGAIN = 0 ]; then
			fl_step wait
			tz_ready $TZ_NEXT
			tz_rc=$?
			TZ_NEXT=
			case $tz_rc in
			0) ;;
			2) abort_android "cancelled ($CANCEL_HOW)" ;;
			*) abort_android "$TZ_WHY" ;;
			esac
			fl_step dry
			dry_run
			case $? in
			0) fl_log "Dry run passed" ;;
			2) say "the dry run did not accept the TrustZone state ($DRY_WHY) -> next pet"; fl_log "Dry run: TrustZone state not accepted, next pet"; rm -f "$BIDEF" "$BIDES"; TZ_NO_EARLY=1; continue ;;
			3) wait_close; result "cpu1-lost"; say "ANDROID-ABORT: $DRY_WHY"; fl_log "$DRY_WHY"; fl_end fail "CPU1 did not come back to BB10." "Hold the power key for 15 s to restart."; dlg_info "CPU1 did not come back to BB10.\nHold the power key for 15 s to restart." "Restart needed"; finish 1800 "$INFO_ID" ;;
			4) abort_android "$DRY_WHY" ;;
			*) abort_android "$DRY_WHY" ;;
			esac
		fi
		LR_AGAIN=0
		ui_tick || abort_android "cancelled ($CANCEL_HOW)"
		try_marker
		fl_step wake
		prelaunch
		case $? in
		0) if [ "$STORAGE" = sd ]; then fl_log "Screen on, watchdog paused, SD card reading"; else fl_log "Screen on, watchdog paused"; fi ;;
		2)
			sd_stop; wd_on; rm -f "$BIDEF" "$BIDES"
			if [ "$PETS" -ge "$TZ_CYCLES" ]; then abort_android "$PRE_WHY"; fi
			say "launch deferred: $PRE_WHY -> next pet"
			fl_log "Deferred: $PRE_WHY. Waiting for the next window"
			toast "The screen is off, so the switch waits about 8 min. Keep the screen on."
			wait_show 480
			TZ_NEXT=next
			continue
			;;
		*) abort_android "$PRE_WHY" ;;
		esac
		if [ "$ARMED" != 1 ]; then
			recheck rehearsal-launch || abort_android "$RECHECK_WHY"
			screen_last || abort_android "the screen turned off just before the switch (panel $PV)"
			say "armed=0: rehearsal finished. handoff-loader handoff would have been called here (the loader checks the time left)"
			sd_stop; wd_on; rm -f "$BIDEF" "$BIDES"
			att_undo
			result "rehearsal-ok bundle=$(kv "$SUMS" bundle)"
			fl_step handover
			fl_log "Rehearsal: stopped before the handover"
			fl_end ok "Rehearsal finished: every step passed." "Nothing was handed over. BB10 stays on."
			end_info "Every step up to the switch passed (not armed).\nBB10 stays on." "Rehearsal finished"
			finish $FIN_S "$INFO_ID"
		fi
		recheck launch || abort_android "$RECHECK_WHY"
		screen_last || abort_android "the screen turned off just before the switch (panel $PV)"
		fl_step handover
		fl_log "Handing over to Linux"
		launch
		fl_log "The loader returned: $(s_clean "${LRES:-rc=$LRC}")"
		sd_stop; wd_on
		case $LRES in
		*REFUSED-TZ-LEFT* | *REFUSED-TZ-COUNTER*)
			rm -f "$BIDEF" "$BIDES"; TZ_NO_EARLY=1
			[ "$PETS" -ge "$TZ_CYCLES" ] && abort_android "loader refused: $LRES"
			say "launch refused (TrustZone time or counter) -> next pet"
			wait_show 480
			continue
			;;
		*HANDOFF-ABORTED-CPU1-NOT-PARKED*)
			if launch_again; then LR_AGAIN=1; continue; fi
			say "no further launch: $LR_WHY"
			abort_android "loader refused or failed: rc=$LRC ${LRES:-}"
			;;
		*) abort_android "loader refused or failed: rc=$LRC ${LRES:-}" ;;
		esac
	done
}

# ---------------------------------------------------------------- autostart hook failsafe
# The autostart hook (bb10/autostart-hook) raises HOOKC before each start of the root boot chain and starts nothing once
# it holds 3. A start was healthy when BB10 was still running HOOK_OK_S after the chain reached this add-on
# (hook-confirm, started by start.sh, also when the chooser is turned off), or when the chooser hands over to Android
# (launch): then the count is deleted. The file is in the mode-777 /var/rootdata and belongs to the stock app's user:
# here it is only deleted (rm removes a link, not what it points to) and never opened on the way, since another app could
# put something there whose reading blocks (the launch runs with the PMIC watchdog paused). Only `status`, run by hand,
# reads the value to show it.
hook_count() {
	hc_v=
	[ -f "$HOOKC" ] && [ ! -L "$HOOKC" ] && hc_v=$(awk 'NR == 1 { print; exit }' "$HOOKC" 2>/dev/null)
	is_uint "$hc_v" || hc_v=
	print -r - "$hc_v"
}
hook_ok() { # reason
	if [ -e "$HOOKC" ] || [ -L "$HOOKC" ] || [ -e "$HOOKC.new" ] || [ -L "$HOOKC.new" ]; then
		rm -f "$HOOKC" "$HOOKC.new"
		sync
		say "autostart hook: start count deleted: $1"
	fi
	return 0
}
do_hook_confirm() {
	base_ok || { say "hook-confirm: security check failed: $SEC_WHY - the autostart hook's start count stays"; exit 1; }
	$SLEEP "$HOOK_OK_S"
	hook_ok "BB10 has run ${HOOK_OK_S} s since the boot chain started"
}

# ---------------------------------------------------------------- Development Mode (devmode_on=1, test phones)
# BB10 switches Development Mode off at every restart. coreServices2's devmode service (/base/lib/dll/csdevmode.so) serves the
# server object system/development/control (owner root, 0660 plus ACLs); its command enable takes no parameters, and it sets
# dev_mode_enabled in system/development/devmode. Settings asks for the device password before it sends that command; the
# service itself does not. Then qconnDoor opens SSH on the USB network as when the switch is used in Settings, with the
# service's own 10-day timer. blackberry-connect on the computer still needs the device password to send its key.
# Never stops the boot flow: a failure is only logged.
devmode_up() {
	[ "$DEVMODE_ON" = 1 ] || return 0
	if [ "$(pps_get "$DEVMODE" dev_mode_enabled)" = true ]; then say "devmode_on=1: Development Mode is already on"; return 0; fi
	[ -e "$DEVC" ] || { say "devmode_on=1: $DEVC is missing, Development Mode stays off"; return 0; }
	print -r - "msg::enable${NL}id::bb2droid_devmode" >> "$DEVC" 2>/dev/null || { say "devmode_on=1: could not write to $DEVC"; return 0; }
	dm_n=0
	while [ $dm_n -lt 5 ]; do
		[ "$(pps_get "$DEVMODE" dev_mode_enabled)" = true ] && { say "devmode_on=1: Development Mode switched on"; return 0; }
		$SLEEP 1
		dm_n=$((dm_n + 1))
	done
	say "devmode_on=1: enable sent, but dev_mode_enabled is not true after ${dm_n} s ($(pps_get "$DEVMODE" dev_mode_enabled))"
	return 0
}

# start.sh, after an installation that was cut short: the off file is there and nothing else of the chooser runs, but the
# computer has to come in once more to finish it
do_devmode() {
	base_ok || { say "devmode: security check failed: $SEC_WHY"; exit 1; }
	load_cfg
	[ "$DEVMODE_ON" = 1 ] && say "devmode_on=1: an installation is not finished, Development Mode for the installer"
	devmode_up
}

# ---------------------------------------------------------------- restart
# A clean BB10 restart: coreServices2's shutdown service serves the server object services/power/shutdown/control (owner
# root, 0660 plus ACLs). Its command shutdown takes reason (text, required), initiator, shutdownType (0 = reboot, 1 = power
# off, 2 = warm restart; read from coreServices2), showDialog and fast; it runs /base/scripts/shutdown.sh like the power menu.
shut_send() { # shutdownType id reason
	sync
	print -r - "msg::shutdown${NL}id::$2${NL}dat:json:{\"reason\":\"$3\",\"initiator\":\"bb2droid\",\"shutdownType\":$1}" >> "$SHUTC" 2>/dev/null
}
# Refused while an Android flow runs (the PMIC watchdog may be paused, the attempt record half written).
do_restart() {
	if alive "$S/run.pid"; then say "restart refused: an Android flow is running (pid $(pid_of "$S/run.pid")); cancel it first"; return 1; fi
	[ -e "$SHUTC" ] || { say "restart: $SHUTC is missing"; return 1; }
	say "restart: asking BB10 for a clean restart (coreServices2 shutdown, shutdownType 0 = reboot)"
	shut_send 0 bb2droid_restart "bb2droid restart" || { say "restart: could not write to $SHUTC"; return 1; }
	return 0
}

# ---------------------------------------------------------------- power off asked in Android
# Android was turned off (by its power menu, an empty battery or a high temperature) and the kernel's reset brought BB10 up:
#   BB10 turns the phone off, whatever boot_dialog and auto say and without waiting for the unlock.
# shutdownType 1 on a phone (2026-12-24): BB10 is down in about 20 s. Without a cable the phone then stays off; with a USB cable
#   plugged in it starts again by itself after a few seconds. A phone that is off starts when a cable is plugged in.
# The autostart hook's start count stays as it is (launch deletes it): should a phone turn itself off at every start after all,
#   the hook stops starting this chain after the third
POWER_OFF_S=10
POWER_OFF_UNPLUGGED_S=3
POWER_OFF_WAIT_S=120
# A cable that gives power is plugged in: ChargerInfo of the battery object. Read on a phone: PLUGGED with a cable (battery full)
#   and NONE without; CHARGING and BAD (a weak charger) are from bps/battery.h. Anything else counts as no cable
charger_on() { CHG=$(pps_get "$BATT" ChargerInfo); case $CHG in PLUGGED | CHARGING | BAD) return 0 ;; esac; return 1; }
# The dialog, for whoever has the phone in hand. 0 = turn it off (time over, the button, or no dialog possible), 1 = it stays on.
#   PO_HOW = how. "Keep it on" is the highlighted (Enter) button.
# With a cable plugged in the phone would start again as soon as it is off, and go on to Android with auto=1. So the countdown
#   starts only when the cable has been out for POWER_OFF_UNPLUGGED_S, however long that takes. The dialog that says so is not
#   updated: nothing in it changes, and the wait can last a night.
# A dialog that goes away while the phone is unlocked was closed by the user, and the phone stays on. When the phone got locked
#   it was not the user: the wait goes on, and the dialog is shown again after the unlock (at most 20 dialogs in all).
#   The back key gives no answer of its own: it is noticed by the updates of the countdown, and not in the dialog about the cable
power_off_ask() {
	PO_HOW=timeout
	po_left=$POWER_OFF_S; po_on=0; po_fb=0; po_plug=0; po_out=0; po_back=0; po_n=0
	po_key=; [ "$SKIPKEY" = bid_minus ] && po_key="\nHold Volume Down to keep it on."
	[ "$SKIPKEY" = bid_plus ] && po_key="\nHold Volume Up to keep it on."
	po_text() {
		if [ $po_plug = 1 ]; then
			print -r - "Android was turned off. With the cable plugged in the phone would start again, so it turns off when you unplug it.$po_key"
		else
			print -r - "Android was turned off. The phone turns off in ${po_left} s.$po_key"
		fi
	}
	po_show() {
		if [ $po_plug = 1 ]; then po_btn=$(j_buttons "stay=Keep it on"); else po_btn=$(j_buttons "stay=Keep it on" "off=Turn off now"); fi
		po_on=0; po_back=0; po_n=$((po_n + 1))
		dlg_newid chooser_off; po_id=$DLG_ID
		dlg_show "$po_id" AlertDialog "$(j_alert "Turning off" "$(po_text)" "$po_btn" 0 "")" && po_on=1
	}
	po_turn() { # the cable was plugged in or unplugged: the other dialog
		say "power off: $1"
		[ $po_on = 1 ] && dlg_cancel "$po_id"
		po_left=$POWER_OFF_S; po_show
	}
	if charger_on; then po_plug=1; say "power off: a cable is plugged in ($CHG), waiting until it is unplugged"; fi
	po_show
	while [ "$po_left" -gt 0 ]; do
		if [ $po_on = 1 ] && dlg_poll; then
			# this button counts from the dialog before the last change of the cable too
			if [ "$DR_CTX" = stay ]; then PO_HOW=button; return 1; fi
			# "not found" names the dialog only in its text, and may be about the one cancelled at the last change of the cable
			po_re=$DR_ID; case $DR_ERR in *"with id: "*) [ -n "$po_re" ] || po_re=${DR_ERR##*: } ;; esac
			if [ -z "$po_re" ] || [ "$po_re" = "$po_id" ]; then
				if [ "$DR_CTX" = off ]; then
					PO_HOW=button; return 0
				elif [ "$DR_GONE" = 1 ]; then
					# the lock state may change just after the dialog has gone
					$SLEEP 2; lock_now
					case $LOCK in
					screenLocked | passwordLocked) po_on=0; po_back=1; say "power-off dialog gone with the phone locked ($LOCK), going on without it" ;;
					*) PO_HOW=closed; return 1 ;;
					esac
				elif [ -n "$DR_ERR" ] && [ "$DR_RES" = show ] && [ $po_fb = 0 ] && [ "$DLG_SHAPE" = full ]; then
					say "power-off dialog error reply -> showing again in the plain shape: $DR_ERR"
					DLG_SHAPE=plain; po_fb=1
					po_show
				fi
			fi
		fi
		if key_down; then PO_HOW=key; break; fi
		if [ -f "$S/cancel" ]; then rm -f "$S/cancel"; PO_HOW=cancel-file; break; fi
		if disabled; then PO_HOW=off-file; break; fi
		$SLEEP 1
		if charger_on; then
			po_out=0
			[ $po_plug = 1 ] || { po_plug=1; po_turn "a cable was plugged in ($CHG), waiting until it is unplugged"; }
		elif [ $po_plug = 1 ]; then
			po_out=$((po_out + 1))
			[ $po_out -lt $POWER_OFF_UNPLUGGED_S ] || { po_plug=0; po_out=0; po_turn "the cable was unplugged (${CHG:-no charger state})"; }
		else
			po_left=$((po_left - 1))
			[ $po_on = 1 ] && [ "$po_left" -gt 0 ] && dlg_update "$po_id" "{\"messageText\":\"$(po_text)\"}"
		fi
		if [ $po_back = 1 ] && [ $po_n -lt 20 ]; then lock_now; [ "$LOCK" = notLocked ] && po_show; fi
	done
	[ $po_on = 1 ] && dlg_cancel "$po_id"
	[ "$PO_HOW" = timeout ]
}
power_off() {
	say "power off asked in Android: reset cause codes (latest first): $(reset_codes)"
	if ! power_off_ask; then
		result "bbos: Android was turned off, the phone kept on ($PO_HOW)"
		toast "The phone stays on, with BB10."
		finish 6
	fi
	# written before the command: BB10 ends this process on its way down
	result "off: Android was turned off, BB10 turns the phone off ($PO_HOW)"
	say "power off: asking BB10 to turn the phone off (coreServices2 shutdown, shutdownType 1 = power off)"
	if [ -e "$SHUTC" ] && shut_send 1 bb2droid_poweroff "bb2droid power off"; then
		po_w=0
		while [ $po_w -lt $POWER_OFF_WAIT_S ]; do $SLEEP 1; po_w=$((po_w + 1)); done
		say "power off: BB10 still runs $POWER_OFF_WAIT_S s after the command"
	else
		say "power off: could not write to $SHUTC"
	fi
	result "bbos: BB10 did not turn the phone off"
	toast "BB10 did not turn the phone off. Hold the power key to do it."
	finish 6
}

# ---------------------------------------------------------------- an update left by Android (fork)
# docs/update-from-android.md. Android cannot replace the system it runs from, and need not: every start of the phone goes
#   through BB10. Android checks a release, puts what changes into its own user data, leaves the plan in marker.img and the
#   marker "update" with the plan's SHA-256, and restarts. This start of BB10 takes the plan with data/emmc-update and runs the
#   worker that comes with the new release (installer/phone/update.sh; it lists the states), then the new boot chooser goes on
#   with this start, to Android.
# update/ (0700 root) holds what is needed to go on after an update was cut short: its copies of the tools stay as they are
#   while the installed ones are replaced. No way leads to Android from a state in between (up_open).
UPD=$A/update
EUP=$DATA/emmc-update
UPF="plan common.sh update.sh emmc-update sha256-file emmc-map emmc.map"
UPDATE_MAX_S=3600
UPDATE_BATTERY=20
UPDATE_ASK_S=60
UP_GO=0
UP_AGAIN=0
UP_LOCK=
up_load() { UP_ST=; [ -f "$UPD/state" ] && sec_dir "$UPD" && UP_ST=$(kv "$UPD/state" state); return 0; }
up_open() { up_load; case $UP_ST in write | place | undo-write | undo-place) return 0 ;; esac; return 1; }
# a new request (MS_PLAN, MS_LEN of the marker): the plan, the worker and copies of the installed tools into update/. The images
#   and the installation are not touched. UP_WHY on failure
up_take() {
	UP_WHY=
	sum_ok || { UP_WHY=$SUM_WHY; return 1; }
	for ut_f in emmc-update emmc-map; do
		vf $ut_f "$DATA/$ut_f" || { UP_WHY="tool check failed: $VF_WHY"; return 1; }
		"$PT" -t "$DATA/$ut_f" > /dev/null 2>&1 || { UP_WHY="tool $ut_f is not trusted (pathtrust)"; return 1; }
	done
	vf emmc.map "$EMAPF" || { UP_WHY="installed map check failed: $VF_WHY"; return 1; }
	rm -rf "$UPD" "$A/stage"
	mkdir "$UPD" "$A/stage" && chmod 700 "$UPD" "$A/stage" && sec_dir "$UPD" && sec_dir "$A/stage" || { UP_WHY="could not make the folders of the update"; return 1; }
	run_tool 60 emmc-update "$EUP" plan "$MS_LEN" "$MS_PLAN" "$A/stage/plan"
	[ "$RC" = 0 ] || { show_out; UP_WHY="the plan could not be read (exit $RC)"; return 1; }
	for ut_f in common.sh update.sh; do
		run_tool 60 emmc-update "$EUP" extract "$A/stage/plan" $ut_f "$A/stage/$ut_f"
		[ "$RC" = 0 ] || { show_out; UP_WHY="$ut_f of the new release could not be read (exit $RC)"; return 1; }
	done
	mv -f "$A/stage/plan" "$A/stage/common.sh" "$A/stage/update.sh" "$UPD/" && cp "$EUP" "$SUM" "$EMAP" "$EMAPF" "$UPD/" \
		&& for ut_f in $UPF; do print -r - "$ut_f=$(sum_of "$UPD/$ut_f")"; done > "$UPD/sums" || { UP_WHY="no space for the update"; return 1; }
	rm -rf "$A/stage"
	awk '$1 == "from" { print "from=" $2 } $1 == "to" { print "to=" $2; exit } END { print "state=ready" }' "$UPD/plan" > "$UPD/state.new" \
		&& mv -f "$UPD/state.new" "$UPD/state" || { UP_WHY="no space for the update"; return 1; }
	sync
}
# the files up_take left, as it left them
up_files_ok() {
	for uf_f in $UPF; do [ -f "$UPD/$uf_f" ] && [ "$(sum_of "$UPD/$uf_f")" = "$(kv "$UPD/sums" "$uf_f")" ] || return 1; done
}
up_feed() { cat "$UPD/common.sh" "$UPD/update.sh" | sh -s "$1" $$; }

# The dialog while the worker runs: what it does and how far it is, from the last lines of its output. "Hide" and the back key
#   only close it. When it went away because the phone got locked it is shown again after the unlock.
up_text() {
	awk -v v="$UP_TO" -v u="$UP_OP" '
		$1 == "UPDATE" && $2 == "phase" { n = $3; m = $4; $1 = ""; $2 = ""; $3 = ""; $4 = ""; sub(/^ +/, ""); gsub(/[^A-Za-z0-9 ._-]/, ""); s = $0; d = "" }
		$1 == "EMMCUPDATE" && $2 == "progress" && $4 ~ /^[0-9]+$/ && $5 ~ /^[0-9]+$/ { d = ": " $4 " of " $5 " MB" }
		END {
			printf "%s", (u == "undo" ? "BB10 is putting Android " v " back." : "BB10 is updating Android to " v ".")
			if (s != "") printf "\\nStep %s of %s: %s%s", n, m, s, d
			printf "\\nDo not turn the phone off. Android starts afterwards."
		}' "$OUTF" 2>/dev/null
}
up_show() {
	UP_TXT=$(up_text); UP_SHOWS=$((UP_SHOWS + 1)); UP_AWAY=0; UP_ON=0
	dlg_newid chooser_update; UP_ID=$DLG_ID
	dlg_show "$UP_ID" AlertDialog "$(j_alert "Android update" "$UP_TXT" "$(j_buttons "hide=Hide")" 0 "")" && UP_ON=1
}
up_tick() {
	UP_TICKS=$((UP_TICKS + 1))
	if [ $UP_ON = 1 ] && dlg_poll && { [ -z "$DR_ID" ] || [ "$DR_ID" = "$UP_ID" ]; }; then
		if [ -n "$DR_CTX" ]; then UP_ON=0
		elif [ "$DR_GONE" = 1 ]; then UP_ON=0; UP_AWAY=1
		fi
	fi
	[ $((UP_TICKS % 3)) = 0 ] || return 0
	if [ $UP_AWAY != 0 ]; then
		lock_now
		case $UP_AWAY:$LOCK in
		1:screenLocked | 1:passwordLocked) UP_AWAY=2 ;;		# it was the lock
		1:*) UP_AWAY=0 ;;					# it was the user
		2:notLocked) [ $UP_SHOWS -lt 20 ] && up_show ;;
		esac
	fi
	# somebody follows it: the screen stays on (seen on a phone: with a wake every 28 s it was dark for 7 s of each)
	[ $UP_ON = 1 ] && wake
	ut_t=$(up_text)
	[ "$ut_t" = "$UP_TXT" ] && return 0
	UP_TXT=$ut_t
	[ $UP_ON = 1 ] && dlg_update "$UP_ID" "{\"messageText\":\"$UP_TXT\"}"
	return 0
}
# a low battery without a charger: wait for one. The phone may start with an almost empty battery when it is plugged in
up_battery() {
	ub_p=$(batt_pct)
	[ -n "$ub_p" ] && [ "$ub_p" -lt $UPDATE_BATTERY ] && ! charger_on || return 0
	say "update: battery at ${ub_p}% and no charger, waiting for one"
	dlg_newid chooser_update; ub_i=$DLG_ID
	dlg_show "$ub_i" AlertDialog "$(j_alert "Android update" "The battery is at ${ub_p}%. Connect the charger: BB10 then goes on with the update of Android." "$(j_buttons "hide=Hide")" 0 "")"
	while [ "$ub_p" -lt $UPDATE_BATTERY ] && ! charger_on; do
		$SLEEP 5
		ub_v=$(batt_pct); [ -n "$ub_v" ] && ub_p=$ub_v
	done
	dlg_cancel "$ub_i"
}
# The worker: run (also for an update that was cut short) or undo. Does not come back when something was changed: it either hands
#   over to the installed boot chooser, for the rest of this start, or stops on BB10. Comes back when nothing was changed (UP_WHY).
#   A run that says it cannot be done is followed by undo, so that there is an Android to start. One that was cut short or that
#   gave no answer in time is not: the worker may still be writing
up_work() {
	UP_OP=$1; up_load; UP_WHY=
	[ -n "$UP_LOCK" ] || { lock_now; UP_LOCK=$LOCK; }
	UP_TO=$(kv "$UPD/state" to); [ "$UP_OP" = undo ] && UP_TO=$(kv "$UPD/state" from)
	case $UP_TO in "" | *[!A-Za-z0-9._-]*) UP_TO="(unknown)" ;; esac
	say "==== update: $UP_OP, Android $(kv "$UPD/state" from) -> $(kv "$UPD/state" to), state $UP_ST"
	up_battery
	if up_files_ok; then
		OUTF=$S/out.update; : > "$OUTF"
		UP_TICKS=0; UP_SHOWS=0; up_show
		RT_TICK=up_tick; run_tool $UPDATE_MAX_S update up_feed "$UP_OP"; RT_TICK=
		[ $UP_ON = 1 ] && dlg_cancel "$UP_ID"
		show_out
		UP_WHY=$(awk '$1 == "UPDATE" && index($2, "result=") == 1 { v = $0 } END { print v }' "$OUTF" 2>/dev/null)
		UP_WHY=$(s_clean "${UP_WHY:-no answer, exit $RC}")
	else
		UP_WHY="the files in update/ are not as they were left"
	fi
	up_load
	case $UP_OP:$UP_ST in
	run:trial | undo:undone)
		say "update: done, the boot chooser of Android $UP_TO goes on with this start"
		put_fails 0; rm -f "$S/attempt" "$S/attempt.prev"
		result "update: Android $UP_TO is in place ($UP_OP)"
		[ "$UP_OP" = undo ] && rm -rf "$UPD"
		print -r - "$BOOT $UP_LOCK" > "$S/update.go"
		sync
		[ "$EBG" = 1 ] && emmc_bg_wait
		dlg_close
		rm -f "$S/run.pid"
		exec sh "$SELF" boot
		;;
	esac
	say "update: $UP_WHY (state ${UP_ST:-none})"
	up_open || return 0
	case $UP_OP:$UP_WHY in
	"run:UPDATE result=fail"*)
		if [ -f "$UPD/undo.plan" ] && [ -f "$UPD/old/sums" ]; then up_work undo; return 0; fi ;;
	esac
	result "bbos: the update of Android is not finished ($UP_WHY)"
	dlg_info "The update of Android to $UP_TO is not finished, so Android can't start.\nRestart BB10 to go on with it. If that does not help, run the installer on the computer." "Android update"
	finish 300 "$INFO_ID"
}
# Which release Android runs after an update is known only by its started-fine marker. When BB10 comes back from the first start
#   without one it starts Android once more by itself, whatever the settings say about failed starts: nobody may be there, and
#   the way back needs a second failure. That one can still be stopped like any start. After two starts without the marker the
#   release that was there before can be put back, as long as its parts are still in Android's user data
up_trial() {
	ua_to=$(kv "$UPD/state" to); ua_from=$(kv "$UPD/state" from)
	case $PREV_NOTE in android-ok*) say "update: Android $ua_to has started fine"; rm -rf "$UPD"; return 0 ;; esac
	say "update: Android $ua_to is on trial (fails=$FAILS)"
	if [ "$FAILS" = 1 ] && [ "$PREV_NOTE" != none ] && [ -z "$NEXT" ]; then
		UP_GO=1; UP_AGAIN=1; NEXT=android
		say "update: one start without the started-fine marker, once more"
		toast "Android $ua_to did not start. BB10 tries it once more."
		return 0
	fi
	[ "$FAILS" -ge 2 ] && [ ! -f "$UPD/no-way-back" ] || return 0
	# nobody can answer behind the lock screen: wait for the unlock, and go on without an answer after unlock_wait_s
	ua_w=0; lock_now
	case $LOCK in screenLocked | passwordLocked) say "update: locked ($LOCK), waiting for the unlock, ${UNLOCK_WAIT_S} s at most" ;; esac
	while [ $ua_w -lt "$UNLOCK_WAIT_S" ]; do
		case $LOCK in screenLocked | passwordLocked) ;; *) break ;; esac
		$SLEEP 3; ua_w=$((ua_w + 3)); lock_now
	done
	ASK_TMO=$UPDATE_ASK_S
	dlg_ask chooser_undo "Android $ua_to does not start" "Android was started twice after the update and did not come up. BB10 can put $ua_from back. Your apps and files stay.\nIf you don't choose, it does so in ${UPDATE_ASK_S} s." "$(j_buttons "undo=Put it back" "keep=Not now")" 0
	case $ASK_HOW:$ASK_CTX:$LOCK in button:keep:* | closed:*:notLocked) say "update: the way back was not wanted ($ASK_HOW)"; return 0 ;; esac
	up_work undo
	: > "$UPD/no-way-back"; sync
	dlg_info "Android $ua_from can't be put back here: its parts are gone.\nRun the installer on the computer." "Android update"
	dlg_hold 60 "$INFO_ID"
}
# in the boot flow: go on with an update that was cut short, judge one on trial, take a new one. UP_GO=1: on to Android in this
#   start (UP_AGAIN=1: for the second time).
#   update.go ("<BootTime> <lock state when the work began>") is what up_work leaves for the boot chooser it hands over to. When
#   the phone was unlocked at that moment, a lock screen that came up during the work does not stop this start (as with locked_ok=1)
update_boot() {
	if [ -f "$S/update.go" ]; then
		ub_b=; ub_l=
		read -r ub_b ub_l < "$S/update.go"
		rm -f "$S/update.go"
		if [ "$ub_b" = "$BOOT" ]; then
			UP_GO=1; NEXT=android
			[ "$ub_l" = notLocked ] && LOCKED_OK=1
			say "update: on to Android (the phone was $ub_l when the work began)"
		fi
	fi
	[ "$STORAGE" = emmc ] || return 0
	up_load
	case $UP_ST in
	write | place) up_work run ;;
	undo-write | undo-place) up_work undo ;;
	trial) [ "$NEXT" = update ] || up_trial ;;		# with a new request that Android was up
	undone) rm -rf "$UPD" ;;
	ready) [ "$NEXT" = update ] || up_work run ;;
	esac
	if [ "$NEXT" = update ]; then up_take && up_work run; elif [ "$UP_ST" != ready ]; then return 0; fi
	# nothing was changed: Android is as it was, and goes on
	say "update: not put in place: $UP_WHY"
	rm -rf "$UPD" "$A/stage"
	NEXT=android; UP_GO=1
	dlg_info "The update of Android was not put in place. Android stays as it is.\nDetails are in boot.log." "Android update"
	dlg_hold 15 "$INFO_ID"
}

# ---------------------------------------------------------------- off signal and run lock
disabled() { [ -f "$S/disable" ]; }
# the Android flow (Android from boot, go, the app's "Start Android") runs one at a time: state/run.pid
flow_lock() {
	if alive "$S/run.pid"; then FLOW_WHY="already running (pid $(pid_of "$S/run.pid"))"; return 1; fi
	print -r - "$$ $BOOT" > "$S/run.pid"
}

# ---------------------------------------------------------------- boot flow
do_boot() {
	base_ok || { say "security check failed: $SEC_WHY - doing nothing (reinstall)"; exit 1; }
	if disabled; then say "disable file present: doing nothing"; exit 0; fi
	flow_lock || { say "$FLOW_WHY"; exit 0; }
	say "==== boot-chooser boot begin pid=$$ boot=$BOOT"
	rm -f "$BIDEF" "$BIDES" "$S/cancel"
	for lg in "$CPULOG" "$S/pmem-object.log"; do
		[ -f "$lg" ] && [ "$(sum_of "$lg" | awk -F: '{print $2}')" -gt 1048576 ] && mv -f "$lg" "$lg.1"
	done
	load_cfg
	say "config: default=$DEFAULT auto=$AUTO_CFG boot_dialog=$BOOT_DIALOG countdown=$COUNTDOWN skip_key=$SKIPKEY armed=$ARMED pmem=$PMEM_PA park=$PARK_PA max_fails=$MAX_FAILS selftest=$SELFTEST storage=$STORAGE"
	[ "$LOCKED_OK" = 1 ] && say "config: locked_ok=1 (test phones: the lock screen does not stop the flow)"
	# the preflight's map of the internal storage is made meanwhile (emmc_bg_start); emmc-map only reads, it never writes to a device
	[ "$STORAGE" = emmc ] && [ "$BOOT_DIALOG" = 1 ] && emmc_bg_start
	devmode_up
	if [ "$SETTLE_S" -gt 0 ] && [ ! -f "$S/update.go" ]; then
		say "settle ${SETTLE_S} s (meanwhile 'sh .../boot-chooser.sh disable' turns it off)"
		$SLEEP "$SETTLE_S"
	fi
	if disabled; then say "disable file appeared: stopping"; finish 0; fi
	# the verdict comes after the settle pause, so a card FAT that mounts late does not make it miss the markers
	eval_prev
	say "fails=$FAILS quick=$QUICK prev=$PREV_NOTE"
	read_next
	[ "$NEXT" = off ] && power_off
	update_boot
	# boot_dialog=0 (the default): this boot is BB10 and ends here. Nothing below runs, so no setting (auto, default,
	# countdown, skip_key, unlock_wait_s, ask_timeout, boot_app) and no card marker can start Android at boot. Only an
	# update asked for in Android goes on to Android whatever it says: the user was there
	if [ "$BOOT_DIALOG" = 0 ] && [ "$UP_GO" = 0 ]; then
		result "bbos: no chooser at boot (boot_dialog=0)"
		say "boot_dialog=0: BB10 without the chooser (Android is started from the app or with go)"
		finish 0
	fi
	# lock: while locked, wait for the unlock (unlock_wait_s). If it stays locked, this boot is BB10. When unknown, never proceed automatically.
	# locked_ok=1 (test phones): no wait, the flow goes on behind the lock screen
	lock_now
	if [ "$LOCKED_OK" = 1 ] && { [ "$LOCK" = screenLocked ] || [ "$LOCK" = passwordLocked ]; }; then
		say "locked_ok=1: the phone is locked ($LOCK), going on without waiting for the unlock"
	elif [ "$LOCK" = screenLocked ] || [ "$LOCK" = passwordLocked ]; then
		say "locked ($LOCK): waiting up to ${UNLOCK_WAIT_S} s for the unlock"
		uw=0
		while [ $uw -lt "$UNLOCK_WAIT_S" ]; do
			disabled && { say "disable file appeared: stopping"; finish 0; }
			$SLEEP 3; uw=$((uw + 3))
			lock_now
			[ "$LOCK" = screenLocked ] || [ "$LOCK" = passwordLocked ] || break
		done
		say "waited ${uw} s for the unlock -> $LOCK"
		if [ "$LOCK" = screenLocked ] || [ "$LOCK" = passwordLocked ]; then
			result "bbos: still locked after ${UNLOCK_WAIT_S} s ($LOCK)"
			finish 0
		fi
	fi
	say "lock state: $LOCK${LOCK_RAW:+ (isDeviceLocked=$LOCK_RAW)}"
	# preflight (storage: the card, or with storage=emmc the image files and their map)
	PRE_OK=1; PRE_WHY=; PRE_SOFT=0
	if ! tools_ok; then PRE_OK=0; PRE_WHY=$TOOLS_WHY
	elif ! bundle_ok; then PRE_OK=0; PRE_WHY=$BUNDLE_WHY
	elif [ "$EBG" = 1 ] && ! emmc_bg_done; then EMMC_LATE=1; PRE_WHY="(the map of the internal storage is not done yet: its verdict comes before any step towards Android)"
	elif ! storage_ok; then PRE_OK=0; PRE_WHY=$STORE_WHY; PRE_SOFT=$STORE_SOFT
	fi
	say "preflight: ok=$PRE_OK ${PRE_WHY}"
	[ $PRE_OK = 0 ] && pre_fail "$PRE_WHY" "$PRE_SOFT"
	AUTO=$AUTO_CFG; WHY=
	[ "$AUTO" = 0 ] && WHY="auto start is off in Settings"
	[ -n "$DEFAULT_BAD" ] && WHY="the default in the settings file is not valid"
	[ "$NEXT" = android ] && { DEFAULT=android; AUTO=1; WHY=; }
	if [ "$FAILS" -ge "$MAX_FAILS" ]; then AUTO=0; WHY="the last ${FAILS} Android attempts were not confirmed"; fi
	[ "$QUICK" = 1 ] && [ $UP_AGAIN = 0 ] && { AUTO=0; WHY="the last Android attempt came back to BB10 early"; }
	bpct=$(batt_pct)
	[ -n "$bpct" ] || say "battery level unreadable ($BATT): the battery check is skipped"
	if [ -n "$bpct" ] && [ "$bpct" -lt "$MIN_BATTERY" ]; then AUTO=0; WHY="battery is at ${bpct}%"; fi
	[ "$LOCK" = unknown ] && { AUTO=0; WHY="the lock state is unknown"; }
	if [ "$NEXT" = bbos ]; then
		result "bbos: chosen in Android ($NEXT_SRC)"
		toast "Staying on BB10, as chosen in Android."
		finish 6
	fi
	if key_down; then
		say "the skip key is held down -> BB10"
		result "bbos: skip key"
		toast "Skipped with the volume key. Staying on BB10."
		finish 6
	fi
	choose "$AUTO" "$WHY"
	if [ "$SAVE" = 1 ]; then
		cfg_set default "$CHOICE" && say "saved $CHOICE as the default"
	fi
	if [ "$CHOICE" != android ]; then
		result "bbos: chosen ($HOW)"
		if [ "$HOW" = key ]; then toast "Skipped with the volume key. Staying on BB10."; finish 6; fi
		finish 0
	fi
	if [ "$EMMC_LATE" = 1 ]; then
		if ! emmc_bg_done; then
			say "waiting for the map of the internal storage before Android"
			toast "Checking Android's files on the internal storage."
		fi
		storage_ok || { say "preflight (map): ok=0 $STORE_WHY"; pre_fail "$STORE_WHY" "$STORE_SOFT"; }
		say "preflight (map): ok=1"
	fi
	android_path
}
# a failed preflight of the boot flow: reason soft(0|1). A notice (a toast when only the card is missing), then BB10
pre_fail() {
	result "bbos: not ready: $1"
	ui_fail "$1"
	if [ "$2" = 1 ]; then toast "$UF_CAUSE Staying on BB10."; finish 6; fi
	dlg_info "$UF_CAUSE\n$UF_DO" "Android is not available"
	finish 300 "$INFO_ID"
}

# ---------------------------------------------------------------- commands used by hand
# go: take the Android path now, without the chooser (a rehearsal when armed=0). Used to test right after installing, within the same boot.
do_go() { # $1 = app: after Start Android on the app screen (a process detached from serve). Lock and battery are checked again, and a stop is reported to the app
	go_from=${1:-ssh}
	case $go_from in ssh | app) ;; *) go_from=ssh ;; esac
	base_ok || { say "go stopped: $SEC_WHY"; exit 1; }
	flow_lock || { say "$FLOW_WHY"; [ "$go_from" = app ] && st_notice "A switch is already in progress."; exit 1; }
	say "==== boot-chooser go($go_from) pid=$$ boot=$BOOT"
	rm -f "$BIDEF" "$BIDES" "$S/cancel"
	load_cfg
	fl_begin "$go_from"
	fl_step check
	say "config: armed=$ARMED pmem=$PMEM_PA park=$PARK_PA selftest=$SELFTEST go_confirm=$GO_CONFIRM"
	eval_prev
	say "fails=$FAILS prev=$PREV_NOTE (go ignores the conditions for automatic start)"
	if [ "$go_from" = app ]; then
		lock_now
		# a request from the app is honoured only when the phone is definitely unlocked (unknown is refused too)
		[ "$LOCK" = notLocked ] || go_fail "the phone is locked or its lock state is unknown ($LOCK)"
		bpct=$(batt_pct)
		[ -n "$bpct" ] || say "battery level unreadable ($BATT): the battery check is skipped"
		[ -n "$bpct" ] && [ "$bpct" -lt "$MIN_BATTERY" ] && go_fail "battery ${bpct}% is below ${MIN_BATTERY}%"
		fl_log "Phone unlocked, battery ${bpct:-?}%"
	fi
	up_open && go_fail "an update of Android is not finished ($UP_ST)"
	tools_ok || go_fail "$TOOLS_WHY"
	fl_log "Switch tools verified (sha256, trusted)"
	bundle_ok || go_fail "$BUNDLE_WHY"
	fl_log "Kernel bundle verified (sha256)"
	storage_ok || go_fail "$STORE_WHY"
	fl_log "$STORE_LOG"
	if [ "$go_from" = app ] && [ "$GO_CONFIRM" = system ]; then
		if [ "$ARMED" = 1 ]; then gc_t="Start Android now?"; gc_b="go=Start Android"; gc_m="Boot Chooser asked to start Android. BB10 will close and Android starts in about 5-8 min.\nYou can cancel in the app."
		else gc_t="Run a rehearsal?"; gc_b="go=Start rehearsal"; gc_m="Boot Chooser asked for a rehearsal: every step up to the switch, then BB10 stays on."; fi
		ASK_TMO=$CONFIRM_TIMEOUT
		if ! dlg_ask chooser_confirm "$gc_t" "$gc_m" "$(j_buttons "cancel=Cancel" "$gc_b")" 0 || [ "$ASK_CTX" != go ]; then
			say "go(app): not confirmed on the system dialog ($ASK_HOW $ASK_CTX)"
			result "bbos: not confirmed (system dialog)"
			fl_end cancel "The switch was not confirmed." "BB10 stays on."
			finish 2
		fi
		fl_log "Confirmed on the system dialog"
	fi
	android_path
}
go_fail() {
	say "go stopped: $1"
	ui_fail "$1"
	fl_log "Stopped: $1"
	fl_end fail "$UF_CAUSE" "$UF_DO"
	if [ "$go_from" = app ]; then
		result "aborted (app): $1"
		end_info "$UF_CAUSE\n$UF_DO" "Can't start Android"
		finish $FIN_S "$INFO_ID"
	fi
	rm -f "$S/run.pid"
	exit 1
}
do_status() {
	BOOT=$(boot_of)
	load_cfg
	say "boot-chooser status boot=$BOOT"
	if base_ok; then say "folder permissions: OK ($A, data, init, state = drwx------ root)"; else say "folder permissions: $SEC_WHY"; fi
	say "addon: $( [ -f "$A/init/start.sh" ] && print start.sh || print 'start.sh missing' ), disable: $( disabled && print yes || print no )"
	say "config: default=$DEFAULT auto=$AUTO_CFG boot_dialog=$BOOT_DIALOG countdown=$COUNTDOWN skip_key=$SKIPKEY armed=$ARMED pmem=$PMEM_PA park=$PARK_PA"
	say "config: max_fails=$MAX_FAILS quick_fail_s=$QUICK_FAIL_S selftest=$SELFTEST min_left_export=$MIN_LEFT_EXPORT launch_min_left=$LAUNCH_MIN_LEFT verified_h=$VERIFIED_H min_left_export_vh=$MIN_LEFT_EXPORT_VH launch_min_left_vh=$LAUNCH_MIN_LEFT_VH tz_cycles=$TZ_CYCLES settle_s=$SETTLE_S unlock_wait_s=$UNLOCK_WAIT_S countdown_update=$COUNTDOWN_UPDATE locked_ok=$LOCKED_OK devmode_on=$DEVMODE_ON launch_retries=$LAUNCH_RETRIES loader_prio=$LOADER_PRIO"
	say "fails=$(get_fails) last: $(cat "$S/last" 2>/dev/null)"
	ds_h=$(hook_count)
	say "autostart hook start count: ${ds_h:-none} (the hook starts nothing at 3; deleted after a healthy start)"
	[ -f "$S/attempt" ] && say "attempt (in progress or previous): $(awk 'index($0, "nonce=") != 1 { printf "%s ", $0 }' "$S/attempt")"
	[ -f "$S/attempt.prev" ] && say "attempt.prev: $(awk 'index($0, "nonce=") != 1 { printf "%s ", $0 }' "$S/attempt.prev")"
	if tools_ok; then say "tools: sha256 and trust OK (handoff-loader cksum $CPUSUM)"; else say "tools: $TOOLS_WHY"; fi
	if bundle_ok; then say "bundle: OK (sha256 $(kv "$SUMS" bundle))"; else say "bundle: $BUNDLE_WHY"; fi
	case $STORAGE in
	sd)
		say "storage: sd (Android on the microSD card)"
		if card_ok; then say "card: OK (A02Q)"; else say "card: $CARD_WHY"; fi
		;;
	emmc)
		say "storage: emmc (Android's image files in $EMMC_DIR, installed map state/emmc.map; no card, no card markers)"
		# the running flow uses the same output and control files of run_tool, and checks the map itself
		if alive "$S/run.pid"; then say "map: not compared now (a switch is running and compares it itself)"
		elif emmc_ok; then say "map: OK, unchanged (emmc.map sha256 $(kv "$SUMS" emmc.map))"
		else say "map: $EMMC_WHY"; fi
		;;
	*) say "storage: $STORAGE_WHY" ;;
	esac
	ds_b=$(batt_pct)
	if [ -n "$ds_b" ]; then say "battery: ${ds_b}% (min_battery=$MIN_BATTERY)"; else say "battery: unreadable ($BATT) - the battery check is skipped"; fi
	if em_marker_on; then
		if mk_key; then say "marker key: present (state/marker.key; markers on the internal storage)"; else say "marker key: missing (markers on the internal storage are not accepted)"; fi
		if [ ! -f "$EMARK" ]; then say "markers: marker.img is missing"
		else
			if em_head_ok; then ds_h=ok; else ds_h="differs from state/marker.key (Android's markers will be refused: run the installer again)"; fi
			em_ok_marker; ds_o=$MS_ST; [ "$MS_ST" = bad ] && ds_o="bad ($MS_WHY)"
			em_next_marker; ds_n=$MS_ST; [ "$MS_ST" = bad ] && ds_n="bad ($MS_WHY)"
			ds_w="next boot BB10"; [ "$MS_NEXT" = off ] && ds_w="power-off request"; [ "$MS_NEXT" = update ] && ds_w="update"
			say "markers: marker.img header $ds_h; started fine: $ds_o; $ds_w: $ds_n (new = not used yet)"
		fi
	elif [ "$STORAGE" != sd ]; then say "card marker key: not used (storage=$STORAGE)"
		[ "$STORAGE" = emmc ] && say "markers: none (the installed map has no marker.img; the installer makes it)"
	elif mk_key; then say "card marker key: present (state/marker.key)"; else say "card marker key: missing (token markers are not accepted)"; fi
	up_load
	[ -n "$UP_ST" ] && say "update from Android: $UP_ST (Android $(kv "$UPD/state" from) -> $(kv "$UPD/state" to))"
	if rundir_safe; then say "run folder (tzwdt state): OK"; else say "run folder (tzwdt state): $SEC_WHY - as it is, the Android path stops at the export"; fi
	MK=
	lock_now; say "lock: $LOCK (isDeviceLocked=${LOCK_RAW:-none})"
	if app_gid; then say "app: $APPDN gid=$APPGID"; else say "app: $APP_WHY"; fi
	say "app channel: $(perm_of "$CH") / request $(perm_of "$CH/request") / status $(perm_of "$CH/status"): $(cat "$CH/status" 2>/dev/null | awk 'NR > 1 { printf "%s ", $0 }')"
	alive "$S/serve.pid" && say "serve: pid $(pid_of "$S/serve.pid")" || say "serve: not running"
	alive "$S/run.pid" && say "running: pid $(pid_of "$S/run.pid")"
	return 0
}
do_probe() {
	BOOT=$(boot_of)
	load_cfg
	say "boot-chooser probe boot=$BOOT (read only, no dialog is shown)"
	say "buttons($BTN): $( [ -r "$BTN" ] && awk 'index($0, "bid_") == 1 { printf "%s ", $0 }' "$BTN" || print 'unreadable' )"
	say "brightness CurrentBrightness=$(bright)  pbrain DisplayIsActive=$(pps_get /pps/services/pbrain/state DisplayIsActive)"
	say "navigator/state backlightTimeoutSeconds=$(pps_get "$NAVST" backlightTimeoutSeconds)"
	lock_now
	say "lock isDeviceLocked: $LOCK (raw ${LOCK_RAW:-none}) - lock lines of navigator/state: $(cat "$NAVST" 2>/dev/null | awk 'index($0, "ock") { printf "%s | ", $0 }')"
	say "lock, legacy query isDeviceLockScreenUp raw: $(lock_auto_raw)"
	say "battery StateOfCharge=$(batt_pct)"
	if card_ok; then say "card: OK (A02Q)"; else say "card: $CARD_WHY"; fi
	say "card partition 1 mount: $(mount 2>/dev/null | awk '/emmc\/sd0/ { printf "%s ", $0 }')"
	say "card markers: B2DOK.TXT=$(card_marker B2DOK.TXT || print none) B2DNEXT.TXT=$(card_marker B2DNEXT.TXT || print none) B2DTRY.TXT=$(card_marker B2DTRY.TXT || print none)"
	say "run folder: $(perm_of "$RUNDIR")  /var/rootdata: $(perm_of /var/rootdata)  verdict: $(rundir_safe && print OK || print "$SEC_WHY")"
	if tools_ok; then
		say "tools OK (handoff-loader $CPUSUM). mmucycle1 passed=$(st_passed mmucycle1 && print yes || print no) mmucycle5 passed=$(st_passed mmucycle5 && print yes || print no)"
		bide_status
		say "TZ: left_s=${BLEFT:-?} token=$BTOK"
		panel_val
		say "panel reset line 0x00801614=$PV"
		ssbi_2b1
		say "SSBI 0x2b1=$SV (on 0xc6, off 0x46)"
	else
		say "tools: $TOOLS_WHY (TrustZone and panel reads skipped)"
	fi
	say "reset cause codes (latest first): $(reset_codes)"
	return 0
}
do_dialog_test() {
	load_cfg
	BOOT=$(boot_of)
	[ -n "$1" ] && in_rng "$1" 3 600 && COUNTDOWN=$1
	say "dialog-test: showing only the chooser (no handoff; settings and the failure count are not changed). countdown=$COUNTDOWN default=$DEFAULT"
	choose 1 ""
	say "dialog-test result: CHOICE=$CHOICE HOW=$HOW SAVE=$SAVE (not saved)"
	$SLEEP 1
	dlg_close
}
do_wait_test() {
	load_cfg
	wt=${1:-40}; in_rng "$wt" 5 600 || wt=40
	say "wait-test: progress window for ${wt} s (tests cancel, hide, the volume key, the cancel file). No handoff"
	W_WARNED=0
	wait_show $((wt + 15))
	if wait_secs "$wt" 15; then say "wait-test: waited to the end (no cancel)"; else say "wait-test: cancelled ($CANCEL_HOW)"; fi
	wait_close
	$SLEEP 1
	dlg_close
}
do_wake_test() {
	load_cfg
	panel_val; say "wake-test before: brightness=$(bright) panel=$PV"
	wake
	$SLEEP 1
	panel_val; say "wake-test after 1 s: brightness=$(bright) panel=$PV"
	$SLEEP 4
	panel_val; say "wake-test after 5 s: brightness=$(bright) panel=$PV"
}
SET_KEYS="default auto boot_dialog countdown skip_key armed pmem park max_fails quick_fail_s selftest min_left_export launch_min_left verified_h min_left_export_vh launch_min_left_vh tz_cycles settle_s ask_timeout min_battery sd_prefetch_s dry_tries launch_retries loader_prio countdown_update unlock_wait_s confirm_timeout dialog_icon go_confirm boot_app locked_ok devmode_on"
do_set() {
	[ $# = 2 ] || { say "usage: set <key> <value>"; return 1; }
	ds_ok=0
	for k in $SET_KEYS; do [ "$1" = "$k" ] && ds_ok=1; done
	[ $ds_ok = 1 ] || { say "unknown key: $1 (accepted keys: $SET_KEYS)"; return 1; }
	case $2 in "" | *[!A-Za-z0-9._:-]*) say "the value has characters that are not allowed: $2"; return 1 ;; esac
	cfg_set "$1" "$2" || { say "could not write the setting"; return 1; }
	load_cfg
	say "set $1=$2 -> values in effect after validation: default=$DEFAULT auto=$AUTO_CFG boot_dialog=$BOOT_DIALOG countdown=$COUNTDOWN skip_key=$SKIPKEY armed=$ARMED max_fails=$MAX_FAILS"
}
# turning off: stops the boot flow and serve, and keeps btool from registering the privileged and physical-memory tools as trusted at the next boot
do_disable() {
	: > "$S/disable"; : > "$S/cancel"
	[ -f "$DATA/trusted.full" ] || cp "$DATA/trusted" "$DATA/trusted.full" 2>/dev/null
	print -r - "boot-chooser.sh" > "$DATA/trusted.new" && chmod 600 "$DATA/trusted.new" && mv -f "$DATA/trusted.new" "$DATA/trusted"
	[ -w "$CH/status" ] && print -r - "state::down${NL}t::$(epoch)" >> "$CH/status" 2>/dev/null
	alive "$S/serve.pid" && kill "$(pid_of "$S/serve.pid")" 2>/dev/null
	rm -f "$S/serve.pid"
	sync
	say "disable: neither the boot flow nor the app service runs from the next boot on (only the autostart hook's ten-minute check does). The trust list holds only boot-chooser.sh (the four tools and sha256-file are not registered at the next boot). A flow in progress is cancelled too"
}
do_enable() {
	rm -f "$S/disable"
	if [ -f "$DATA/trusted.full" ]; then
		cp "$DATA/trusted.full" "$DATA/trusted.new" && chmod 600 "$DATA/trusted.new" && mv -f "$DATA/trusted.new" "$DATA/trusted"
	fi
	sync
	say "enable: trust list $(awk '{ printf "%s ", $0 }' "$DATA/trusted"). If the tools were not trusted in this boot, they work after a reboot"
}

# ---------------------------------------------------------------- app channel (serve)
# gid of the app: the group of the folder /apps/<dname> for the dname the installer wrote to state/app (a development-mode
#   BAR gets 900..999; the folder owner is 89). On the phone /apps/<dname> is 89:<gid> drwxrwxr-x and exists before the
#   first launch.
app_gid() {
	APPGID=; APPDN=; APP_WHY=
	[ -f "$APPF" ] || { APP_WHY="app not installed (no state/app)"; return 1; }
	APPDN=$(kv "$APPF" dname)
	case $APPDN in "$APPID".testDev_*) ;; *) APP_WHY="unexpected app dname: $APPDN"; return 1 ;; esac
	case $APPDN in *[!A-Za-z0-9._]*) APP_WHY="bad characters in the app dname"; return 1 ;; esac
	ag=$(ls -ldn "$APPS/$APPDN" 2>/dev/null | awk 'NR == 1 { print $3 " " $4 }')
	[ -n "$ag" ] || { APP_WHY="$APPS/$APPDN is missing (app not installed)"; return 1; }
	[ "${ag%% *}" = "$APPOWNER" ] || { APP_WHY="$APPS/$APPDN owner is ${ag%% *} (expected $APPOWNER)"; return 1; }
	in_rng "${ag#* }" 900 999 || { APP_WHY="app gid ${ag#* } is outside the dev-mode range 900..999"; return 1; }
	[ "$(kv "$APPF" gid)" = "${ag#* }" ] || { APP_WHY="app gid ${ag#* } differs from the installed record $(kv "$APPF" gid) (another BAR with the same id?) - reinstall the app (bb10/boot-chooser-app/install.sh)"; return 1; }
	APPGID=${ag#* }
	return 0
}
CH_ON=0
# /pps/services/bb2droid (0711 root), request (root:<gid> 0620: only the app writes, nobody reads), status (root:<gid> 0640).
#   chown and chmod on PPS objects work the way the stock installer scripts use them on the installer job object (chown 0:88, chmod 660).
#   ?nopersist: gone after a reboot (serve creates them anew at every boot).
ch_setup() {
	CH_ON=0; CH_WHY=
	if [ "$TEST" = 1 ]; then
		[ -p "$CH/request" ] || { CH_WHY="test FIFO $CH/request is missing"; return 1; }
		[ -f "$CH/status" ] || : > "$CH/status"
		CH_ON=1; return 0
	fi
	[ -d "$CH" ] || mkdir "$CH" 2>/dev/null
	chown 0:0 "$CH" 2>/dev/null; chmod 711 "$CH" 2>/dev/null
	case $(perm_of "$CH") in "drwx--x--x 0 0") ;; *) CH_WHY="permissions of $CH are $(perm_of "$CH") (must be drwx--x--x 0 0)"; return 1 ;; esac
	for co in request:620:-rw--w---- status:640:-rw-r-----; do
		co_n=${co%%:*}; co_r=${co#*:}; co_m=${co_r%%:*}; co_p=${co_r#*:}
		rm -f "$CH/$co_n" 2>/dev/null
		: > "$CH/$co_n$PPSNP" 2>/dev/null || { CH_WHY="could not create $co_n"; return 1; }
		chown "0:$APPGID" "$CH/$co_n" 2>/dev/null && chmod "$co_m" "$CH/$co_n" 2>/dev/null || { CH_WHY="chown/chmod of $co_n failed"; rm -f "$CH/$co_n"; return 1; }
		[ "$(perm_of "$CH/$co_n")" = "$co_p 0 $APPGID" ] || { CH_WHY="permissions of $co_n are $(perm_of "$CH/$co_n") (must be $co_p 0 $APPGID)"; rm -f "$CH/$co_n"; return 1; }
	done
	CH_ON=1
}
st_set() { # state [ack]
	[ "$CH_ON" = 1 ] || return 0
	print -r - "state::$1${2:+${NL}ack::$2}${NL}t::$(epoch)" >> "$CH/status" 2>/dev/null
	[ "$TEST" = 1 ] && print -r - "state::$1${2:+ ack::$2}" >> "$CH/status.log"
	return 0
}
# Validate one request (PPS delta text). Accepted: req::<verb> n::<number>.<epoch> [arg::<a-z0-9_=, up to 32 characters>]
#   verbs: hello refresh seen go cancel set reset choose
#   A delta omits attributes whose value did not change (writing the same req and arg again sends only n): the last req and arg are remembered
SERVE_LAST_N=
SERVE_DONE=0
SERVE_REQ=
SERVE_ARG=
REQ_VERBS="hello refresh seen go cancel set reset choose"
req_handle() {
	rq=$(print -r - "$1" | pps_attr req)
	rn=$(print -r - "$1" | pps_attr n)
	[ -n "$rq$rn" ] || return 0
	if [ -n "$rq" ]; then SERVE_REQ=$rq; else rq=$SERVE_REQ; fi
	if print -r - "$1" | awk 'BEGIN { f = 1 } { l = $0; if (substr(l, 1, 1) == "[") { b = index(l, "]"); if (b) l = substr(l, b + 1) } if (index(l, "arg:") == 1) f = 0 } END { exit f }'; then
		SERVE_ARG=$(print -r - "$1" | pps_attr arg)
	fi
	ra=$SERVE_ARG
	case " $REQ_VERBS " in *" $rq "*) ;; *) say "serve: dropped an unknown request (req length ${#rq})"; return 0 ;; esac
	rn_p=${rn%%.*}; rn_t=${rn#*.}
	case $rn in *.*) ;; *) rn_p=x ;; esac
	case $rn_p$rn_t in "" | *[!0-9]*) say "serve: dropped a request with a malformed nonce"; return 0 ;; esac
	{ [ ${#rn_p} -le 10 ] && [ ${#rn_t} -le 12 ]; } || { say "serve: the nonce is too long"; return 0; }
	[ "$rn" = "$SERVE_LAST_N" ] && return 0
	SERVE_LAST_N=$rn
	rq_now=$(epoch)
	if [ "$rn_t" -lt "$SERVE_DONE" ] || [ $((rq_now - rn_t)) -gt 120 ]; then say "serve: dropped a stale request ($rn)"; return 0; fi
	case $ra in *[!a-z0-9_=]*) say "serve: dropped a request whose arg has characters outside a-z0-9_="; st_notice "Request refused."; st_set idle "$rn"; return 0 ;; esac
	[ ${#ra} -le 32 ] || { say "serve: dropped a request whose arg is too long"; st_set idle "$rn"; return 0; }
	case $rq in
	hello | refresh) [ "$rq" = hello ] && say "serve: app hello n=$rn"; app_seen fg; st_info "$rn" ;;
	seen) case $ra in fg) app_seen fg ;; bg) rm -f "$S/app.fg" ;; esac; st_set idle "$rn" ;;
	go) req_go; st_set idle "$rn" ;;
	cancel) req_cancel; st_set idle "$rn" ;;
	set) req_set "$ra"; st_info "$rn" ;;
	reset) req_reset; st_info "$rn" ;;
	choose) req_choose "$ra"; st_set idle "$rn" ;;
	esac
}
app_seen() { print -r - "$(epoch)" > "$S/app.fg"; }
# the last result in one line (app screen and Details): "MM-DD HH:MM result"
last_short() { awk 'NR == 1 { t = substr($1, 3) " " $2; $1 = ""; $2 = ""; $3 = ""; s = $0; sub(/^ +/, "", s); print substr(t, 6, 11) " " substr(s, 1, 70) }' "$S/last" 2>/dev/null; }
# writes settings, readiness and the last result in one go (after the app's hello, refresh, set and reset; at serve start). $1 = ack (may be empty)
st_info() {
	load_cfg
	si_t=present; for t in sha256-file handoff-loader pmem-object tzwdt-state physmem-read; do [ -f "$DATA/$t" ] || si_t="missing ($t)"; done
	if [ -f "$BUNDLE" ] && [ -n "$(kv "$SUMS" bundle)" ]; then si_u=present; else si_u=missing; fi
	# storage. With storage=emmc nothing is run here (emmc_state: files there, and the last check's verdict for this map), card is
	#   none (no card is used; the app shows it as not found) and storage and map are added at the end; with sd the line is as before
	si_x=; si_m=
	case $STORAGE in
	sd) if card_ok; then si_c=ok; else si_c=missing; fi ;;
	emmc) si_c=none; emmc_state; si_m=$EMMC_STATE; si_x=";storage=emmc;map=$si_m" ;;
	*) si_c=none; si_x=";storage=unknown" ;;
	esac
	if rundir_safe; then si_f=ok; else si_f=unsafe; fi
	lock_now; case $LOCK in notLocked) si_l=unlocked ;; unknown) si_l=unknown ;; *) si_l=locked ;; esac
	si_b=$(batt_pct)
	si_r=1; si_w=
	if [ "$si_t" != present ]; then si_r=0; si_w="A switch tool is $si_t. Reinstall Boot Chooser from the computer."
	elif [ $si_u != present ]; then si_r=0; si_w="No Android kernel bundle. Install it from the computer."
	elif [ "$STORAGE" = sd ] && [ $si_c != ok ]; then si_r=0; si_w="The Android SD card was not found. Insert it."
	elif [ "$STORAGE" != sd ] && [ "$STORAGE" != emmc ]; then si_r=0; si_w="The storage setting is not valid. Run the installer again from the computer."
	elif [ "$si_m" = missing ]; then si_r=0; si_w="Android's files on the internal storage are missing. Run the installer again from the computer."
	elif [ "$si_m" = changed ]; then si_r=0; si_w="The map of Android's files on the internal storage changed. Run the installer again from the computer."
	elif up_open; then si_r=0; si_w="An update of Android is not finished. Restart BB10 to go on with it."
	elif [ $si_f != ok ]; then si_r=0; si_w="/var/rootdata is not protected. As root: chmod +t /var/rootdata"
	elif [ -n "$si_b" ] && [ "$si_b" -lt "$MIN_BATTERY" ]; then si_r=0; si_w="Battery is at ${si_b}%. Charge it to ${MIN_BATTERY}% or more."
	fi
	# a flow that ended without a mark (it died or was turned off): write its end to the app screen
	if [ -f "$S/flow.cur" ] && ! alive "$S/run.pid"; then
		rm -f "$S/flow.cur"
		st_put flow done result fail why "The switch stopped unexpectedly." todo "BB10 stays on. Details are in boot.log."
	fi
	st_put state idle ack "$1" t "$(epoch)" \
		cfg "default=$DEFAULT;auto=$AUTO_CFG;countdown=$COUNTDOWN;skip=$SKIPKEY;boot=$BOOT_DIALOG;armed=$ARMED;confirm=$GO_CONFIRM" \
		info "fails=$(get_fails);maxf=$MAX_FAILS;card=$si_c;bundle=$si_u;tools=$si_t;folder=$si_f;lock=$si_l;batt=$si_b;ready=$si_r$si_x" \
		readywhy "$si_w" last "$(s_clean "$(last_short)")"
	[ "$TEST" = 1 ] && print -r - "info${1:+ ack::$1}" >> "$CH/status.log"
	return 0
}
# go: here only "no flow is running" is checked, then "go app" is started detached. Lock, battery, sha256, card and (with go_confirm=system) the system confirmation dialog are handled there
req_go() {
	if alive "$S/run.pid"; then st_notice "A switch is already in progress."; return 0; fi
	say "serve: Start Android confirmed in the app -> starting detached go app"
	trap "" HUP
	( sh "$SELF" go app >> "$S/boot.log" 2>&1 < /dev/null 6<&- & )
}
req_cancel() {
	if alive "$S/run.pid"; then : > "$S/cancel"; sync; say "serve: the app asked to cancel"; st_notice "Cancelling. BB10 stays on."
	else st_notice "Nothing to cancel."; fi
}
# what the app screen may change: fixed values of five keys only (armed, pmem and the rest only from a root shell)
req_set() {
	rs_k=${1%%=*}; rs_v=${1#*=}
	case $1 in
	default=android | default=bbos | auto=0 | auto=1 | countdown=5 | countdown=10 | countdown=20 | \
	skip_key=bid_minus | skip_key=bid_plus | skip_key=none | boot_dialog=0 | boot_dialog=1) ;;
	*) say "serve: setting not accepted: $(s_clean "$1")"; st_notice "That setting can't be changed here."; return 0 ;;
	esac
	cfg_set "$rs_k" "$rs_v" || { st_notice "Not saved."; return 0; }
	say "setting (app screen): $rs_k=$rs_v"
}
req_reset() {
	if alive "$S/run.pid"; then st_notice "A switch is in progress. Try again later."; return 0; fi
	put_fails 0; rm -f "$S/attempt"; sync; result "fails-reset (app)"; say "setting (app screen): fails=0"; st_notice "Attempts reset."
}
# only while the boot chooser is up (choose puts the number of that choice into state/choose.on)
req_choose() {
	case $1 in android | bbos) ;; *) return 0 ;; esac
	[ -f "$S/choose.on" ] || { st_notice "There is no boot choice to make now."; return 0; }
	print -r - "$1 $(cat "$S/choose.on")" > "$S/choice"
	say "serve: boot choice from the app screen: $1"
}
do_serve() {
	# Fork: a shell of BB10 that ends by SIGTERM sends the signal on to its whole process group (seen on a phone): the flow and
	# the autostart hook's ten-minute check, started by start.sh as well. With a trap it just ends
	trap "exit 0" TERM
	base_ok || { say "serve: security check failed: $SEC_WHY"; exit 1; }
	disabled && { say "serve: disable file present, not starting"; exit 0; }
	alive "$S/serve.pid" && { say "serve: already running (pid $(pid_of "$S/serve.pid"))"; exit 0; }
	print -r - "$$ $BOOT" > "$S/serve.pid"
	app_gid || { say "serve: $APP_WHY -> the app channel is not opened"; rm -f "$S/serve.pid"; exit 0; }
	ch_setup || { say "serve: could not set up the app channel: $CH_WHY"; rm -f "$S/serve.pid"; exit 1; }
	exec 6<> "$CH/request$PPSW" || { say "serve: could not open $CH/request"; rm -f "$S/serve.pid"; exit 1; }
	SERVE_DONE=$(epoch)
	rm -f "$S/app.fg"
	st_info ""
	say "==== boot-chooser serve pid=$$ app=$APPDN gid=$APPGID ($CH)"
	sv_empty=0
	while :; do
		# ?wait,delta: a single read of dd blocks until something changes (no CPU use or wake-ups while idle). Up to 4 KiB at a time
		sv_chunk=$(dd bs=4096 count=1 <&6 2>/dev/null)
		if disabled; then st_set down; say "serve: disable -> exit"; rm -f "$S/serve.pid"; exit 0; fi
		if [ -z "$sv_chunk" ]; then
			sv_empty=$((sv_empty + 1))
			if [ $sv_empty -ge 3 ]; then
				say "serve: 3 empty reads -> reopening in 5 s"
				$SLEEP 5
				exec 6<&-
				exec 6<> "$CH/request$PPSW" || { say "serve: could not reopen -> exit"; st_set down; rm -f "$S/serve.pid"; exit 1; }
				sv_empty=0
			fi
			continue
		fi
		sv_empty=0
		req_handle "$sv_chunk"
	done
}

cmd=${1:-status}
[ $# -gt 0 ] && shift
[ "$TEST" = 1 ] || [ "$(ls -ldn /proc/$$/as 2>/dev/null | awk '{print $3}')" = 0 ] || { say "not a root shell"; exit 1; }
if [ ! -d "$S" ]; then mkdir -p "$S" && chmod 700 "$S"; fi
BOOT=$(boot_of); [ -n "$BOOT" ] || BOOT=unknown
case $cmd in
boot) do_boot ;;
serve) do_serve ;;
hook-confirm) do_hook_confirm ;;
devmode) do_devmode ;;
go) do_go "$@" ;;
status) do_status ;;
probe) do_probe ;;
dialog-test) do_dialog_test "$@" ;;
wait-test) do_wait_test "$@" ;;
toast-test) load_cfg; toast "Boot Chooser test toast"; dlg_hold 6 ;;
wake-test) do_wake_test ;;
set) do_set "$@" ;;
disable) do_disable ;;
enable) do_enable ;;
serve-restart)
	alive "$S/serve.pid" && kill "$(pid_of "$S/serve.pid")" 2>/dev/null
	rm -f "$S/serve.pid"
	trap "" HUP
	( sh "$SELF" serve >> "$S/boot.log" 2>&1 < /dev/null 6<&- & )
	say "serve restarted (look for the '==== boot-chooser serve' line in boot.log)" ;;
cancel)
	# only for a flow that is running (its waits and its final notice look at the file); otherwise nothing is left behind
	if alive "$S/run.pid"; then : > "$S/cancel"; sync; say "cancel request left (a wait in progress, or the final notice, sees it within 1 s)"
	else rm -f "$S/cancel"; say "nothing to cancel: no Android flow is running"; fi ;;
reset) put_fails 0; rm -f "$S/attempt"; sync; hook_ok "reset by hand"; say "fails=0, attempt deleted" ;;
ok) put_fails 0; rm -f "$S/attempt"; result "android-ok (manual)"; say "fails=0" ;;
restart) do_restart || exit 1 ;;
log) n=${1:-60}; is_uint "$n" || n=60; [ -f "$S/boot.log" ] && awk -v n="$n" '{ l[NR % n] = $0 } END { for (i = NR - n + 1; i <= NR; i++) if (i > 0) print l[i % n] }' "$S/boot.log" ;;
*) say "unknown command $cmd (status probe dialog-test wait-test toast-test wake-test set disable enable serve-restart cancel reset ok log go restart)"; exit 1 ;;
esac
exit 0
}

main "$@" < /dev/null
