#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Removes the boot chooser (add-on and app) from the phone. A phone script: it is fed on standard input to a BB10 root shell.
#
# Modes:
#   sh -s      deletes the executables (data, init), the app and the channel; state (settings, logs, bundle, key) is kept
#   sh -s all  deletes all of /var/addons/bb2droid
# By hand in a root shell on the phone: rm -r /var/addons/bb2droid /pps/services/bb2droid; rm -f /var/rootdata/bb2droid/chooser-tzwdt.txt
#   (the app is deleted from the BB10 home screen by holding the 'Boot Chooser' icon)
# What it does: leaves a cancel for a running flow and ends it -> ends serve -> runs the app uninstall job (continues on
#   failure and prints how to delete the app by hand) -> deletes /pps/services/bb2droid -> turns the PMIC watchdog back on
#   if it is still off -> deletes the state files and the add-on.
#   Trust registrations (made by btool and the installer) stay in procnto memory until the reboot (there is no command
#   to revoke them). With the files gone, nothing is left to execute. No stock file is ever modified, so deleting
#   restores the original state.
# Success: last line "CHOOSER remove OK ...".

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
export PATH

A=/var/addons/bb2droid
S=$A/state
CH=/pps/services/bb2droid
say() { print -r - "CHOOSER $*"; }
# pid file = "<pid> <BootTime>" (boot-chooser.sh). Only one from this boot counts
pid1() { awk 'NR == 1 { print $1 }' "$1" 2>/dev/null; }
BOOT=$(pidin info 2>/dev/null | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^BootTime:/) { s = $(i + 1); for (j = i + 2; j <= NF; j++) s = s "_" $j; print s; exit } }')
alive() { [ -s "$1" ] && [ "$(awk 'NR == 1 { print $2 }' "$1" 2>/dev/null)" = "${BOOT:-unknown}" ] && kill -0 "$(pid1 "$1")" 2>/dev/null; }

[ "$(ls -ldn /proc/$$/as 2>/dev/null | awk '{print $3}')" = 0 ] || { say "remove FAIL not a root shell"; exit 1; }

if [ -d "$S" ]; then : > "$S/cancel"; : > "$S/disable"; fi
sync
if alive "$S/run.pid"; then
	# a boot-chooser that sees the cancel undoes the card read, the watchdog and the state files by itself (about 5 s). Then it is ended
	/usr/bin/sleep 8
	alive "$S/run.pid" && kill "$(pid1 "$S/run.pid")" 2>/dev/null && say "remove ended the running boot-chooser (pid $(pid1 "$S/run.pid"))"
fi
alive "$S/serve.pid" && kill "$(pid1 "$S/serve.pid")" 2>/dev/null && say "remove ended serve"
# app: the same job as app-remove of device-install.sh (the format the stock installer scripts use). On failure the rest is still deleted
if [ -f "$S/app" ]; then
	pkg=$(awk -F= '$1 == "pkgid" { print $2 }' "$S/app"); dn=$(awk -F= '$1 == "dname" { print $2 }' "$S/app")
	case $pkg$dn in *[!A-Za-z0-9._]* | "") say "remove the app record looks wrong: app uninstall skipped" ;;
	*)
		J=/pps/system/installer/upd/current/job.boot-chooser.bar
		print -r - "msg::terminateApp
dat::$dn
id::bb2droid" >> /pps/system/navigator/control 2>/dev/null
		# same way as the installation: the whole job in one write, mode 666 from the moment it exists (umask 000;
		# device-install.sh, job_run, says why)
		rm -f "$J"
		( umask 000; print -r - "action::uninstall
package_id::$pkg" > "$J" ); chmod 666 "$J"
		n=0; res=
		while [ $n -lt 60 ] && [ -z "$res" ]; do
			/usr/bin/sleep 1
			res=$(cat "$J" 2>/dev/null | awk 'index($0, "result:") == 1 { i = index(substr($0, 8), ":"); print substr($0, 8 + i) }')
			n=$((n + 1))
		done
		rm -f "$J"
		if [ "$res" = success ] && [ ! -d "/apps/$dn" ]; then say "remove deleted the app $dn"
		else say "remove app uninstall result=${res:-none}: delete it from the BB10 home screen by holding the 'Boot Chooser' icon"; fi
		;;
	esac
fi
rm -rf "$CH"
# if the PMIC watchdog is still off (SSBI 0x2b1 = 0x46), turn it on (-e never returns, so it is started detached and ended after 3 s)
if [ -f "$A/data/physmem-read" ]; then
	v=$("$A/data/physmem-read" ssbi 2b1 2>/dev/null < /dev/null | awk '$1 == "PHYSMEM" && $2 == "ssbi" && $3 == "0x2b1" { print $6 }')
	say "remove SSBI 0x2b1=${v:-?}"
	if [ "$v" = 0x46 ]; then
		( /proc/boot/watchdog -e 4 > /dev/null 2>&1 < /dev/null & /usr/bin/sleep 3; kill $! 2>/dev/null )
		say "remove watchdog -e 4 (PMIC watchdog turned back on)"
	fi
fi
rm -f /var/rootdata/bb2droid/chooser-tzwdt.txt
if [ "${1:-}" = all ]; then
	rm -rf "$A"
	[ -d "$A" ] && { say "remove FAIL could not delete $A"; exit 1; }
	say "remove deleted all of $A"
else
	rm -rf "$A/data" "$A/init" "$A/stage" "$A/update"
	[ -d "$A/data" ] || [ -d "$A/init" ] && { say "remove FAIL could not delete $A/data or init"; exit 1; }
	rm -f "$S/cancel" "$S/run.pid" "$S/serve.pid" "$S/tzwdt.txt" "$S/app"
	say "remove kept $S (config, boot.log, bundle, marker.key, the disable file). After a reinstall it is still off: sh .../boot-chooser.sh enable"
fi
sync
say "remove OK $(date '+%Y-%m-%d %H:%M:%S') - add-ons left: $(ls /var/addons 2>/dev/null | awk '{ printf "%s ", $0 }')"
exit 0
}

main "$@" < /dev/null
