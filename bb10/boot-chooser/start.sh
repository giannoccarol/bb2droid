#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Start script of the boot chooser add-on = /var/addons/bb2droid/init/start.sh on the phone.
#
# Run by: AutoRoot's btool, at the end of the boot chain (roughly three minutes after QNX starts; later if the phone is
#   unlocked late), as uid 0, detached, as `/bin/sh <this file>`. Just before that it registers the files listed in
#   data/trusted (boot-chooser.sh, sha256-file, handoff-loader, pmem-object, tzwdt-state, physmem-read) and this file as trusted.
# What it does: checks the folder permissions (0700 root), rotates state/boot.log, starts the processes below detached
#   and exits at once.
#   data/boot-chooser.sh hook-confirm   the autostart hook's failsafe: if BB10 is still running ten minutes later, this
#                                       start was a healthy one and the hook's start count is deleted. Started also when
#                                       the chooser is turned off, because it is about BB10 and the boot chain, not
#                                       about Android (bb10/autostart-hook/README.md)
#   then, unless the off file is there:
#   data/boot-chooser.sh boot           the chooser at boot
#   data/boot-chooser.sh serve          resident loop waiting for requests from the boot chooser app (blocked in one PPS
#                                       read while idle)
#   Exiting at once keeps other add-ons from being held up, should btool wait for each add-on in turn.
# Off: /var/addons/bb2droid/state/disable (boot-chooser.sh disable). Removal: device-remove.sh.

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
export PATH
umask 077
# test hooks and path overrides are never passed on through the environment
for v in BB2DROID_CHOOSER_TEST BB2DROID_CHOOSER_PATH BB2DROID_CHOOSER_A BB2DROID_CHOOSER_S BB2DROID_CHOOSER_RUNDIR BB2DROID_CHOOSER_DLG BB2DROID_CHOOSER_NAVC BB2DROID_CHOOSER_NAVST \
	BB2DROID_CHOOSER_BTN BB2DROID_CHOOSER_BATT BB2DROID_CHOOSER_DISP BB2DROID_CHOOSER_AUTOC BB2DROID_CHOOSER_AUTOO BB2DROID_CHOOSER_CH BB2DROID_CHOOSER_APPS BB2DROID_CHOOSER_APPOWNER \
	BB2DROID_CHOOSER_SDDEV BB2DROID_CHOOSER_SDMNT BB2DROID_CHOOSER_PT BB2DROID_CHOOSER_NPA BB2DROID_CHOOSER_WDOG BB2DROID_CHOOSER_SLEEP BB2DROID_CHOOSER_RESETINFO BB2DROID_CHOOSER_URND BB2DROID_CHOOSER_DLGMOCK \
	BB2DROID_CHOOSER_HOOKC; do
	unset $v
done

A=/var/addons/bb2droid
S=$A/state

[ -f "$A/data/boot-chooser.sh" ] || exit 0
# root of trust: do nothing unless the add-on and state folders are root-only (drwx------)
for d in "$A" "$A/data" "$A/init" "$S"; do
	case $(ls -ldn "$d" 2>/dev/null | awk 'NR == 1 { print $1 " " $3 }') in "drwx------ 0") ;; *) exit 0 ;; esac
done
# pid files of the previous boot mean nothing (after a reboot the same number may be another process)
rm -f "$S/run.pid" "$S/serve.pid" "$S/.sdpid" "$S/.wdpid" "$S/.pid" "$S/.rc"
if [ -f "$S/boot.log" ]; then
	sz=$(ls -ln "$S/boot.log" 2>/dev/null | awk '{print $5}')
	case $sz in "" | *[!0-9]*) sz=0 ;; esac
	[ "$sz" -gt 262144 ] && mv -f "$S/boot.log" "$S/boot.log.1"
fi
trap "" HUP
( sh "$A/data/boot-chooser.sh" hook-confirm >> "$S/boot.log" 2>&1 < /dev/null & )
if [ -f "$S/disable" ]; then
	# An installation that was cut short keeps the chooser off until the installer has finished it. The installer comes in over
	# Development Mode, which BB10 switches off at every restart: on a test phone (devmode_on=1) it is switched on again, and
	# nothing else is done. A chooser that somebody turned off stays off as a whole
	case $(awk -F= '$1 == "state" { print $2; exit }' "$A/manifest" 2>/dev/null) in
	installing) ( sh "$A/data/boot-chooser.sh" devmode >> "$S/boot.log" 2>&1 < /dev/null & ) ;;
	esac
	exit 0
fi
( sh "$A/data/boot-chooser.sh" serve >> "$S/boot.log" 2>&1 < /dev/null & )
( sh "$A/data/boot-chooser.sh" boot >> "$S/boot.log" 2>&1 < /dev/null & )
exit 0
}

main "$@" < /dev/null > /dev/null 2>&1
exit 0
