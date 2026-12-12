#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Prints the SELinux denials of a running Android, deduplicated: what an enforcing policy would refuse
# (docs/security.md, "Moving to enforcing"). Read-only: it reads the kernel log, logcat and the process
# list, and changes nothing. Runs on the phone, as root:
#
#   tools/host-run/serial-cmd.sh tools/selinux/denials.sh 300      # the dev flavour's serial root shell
#   adb shell su root sh -s < tools/selinux/denials.sh             # or adb, in a userdebug image
#
# Sections
#   == mode       getenforce, androidboot.selinux, uptime
#   == denials    one line per source domain, target type, class and permission set, with its count, from
#                 the kernel log and from logcat (init's own "set property" denials are in both)
#   == detail     for targets too wide to act on (sysfs, proc, unlabelled properties, vendor_file) and for
#                 sources that should not appear (init, su, kernel): the command, file name, path or
#                 property of the denial, without pid and inode
#   == domains    the number of processes per domain; then the processes in the su and init domains
#
# Collect after a full boot and soon after it: the kernel log is a ring and logcat rotates, so the denials
# of the first seconds go first. Run each feature once before collecting (Wi-Fi, Bluetooth, a call, the
# camera, each special key): a denial is logged only when the access happens.
#
# The output has no key or touch events. The detail section has file paths and command names; read it
# before you store or publish it (an app's package name can appear in a path).
#
# For the host test: Q20_DENIALS_DMESG and Q20_DENIALS_LOGCAT name files to read instead of the two logs,
# and the mode and domains sections are left out.

kernel_log() {
	if [ -n "${Q20_DENIALS_DMESG:-}" ]; then cat "$Q20_DENIALS_DMESG"; else dmesg; fi
}
android_log() {
	if [ -n "${Q20_DENIALS_LOGCAT:-}" ]; then cat "$Q20_DENIALS_LOGCAT"; else logcat -b all -d 2>/dev/null; fi
}
# avc lines -> "source target class permissions", counted
summary() {
	grep 'avc: ' | grep ' denied ' |
		sed -e 's/.*avc: *denied *{ \([^}]*\)}.*scontext=u:r:\([^:]*\):.*tcontext=u:[a-z_]*:\([^:]*\):.* tclass=\([a-z_0-9]*\).*/\2 \3 \4 \1/' |
		sort | uniq -c | sort -rn | head -n 300
}
WIDE='tcontext=u:object_r:(sysfs|proc|default_prop|vendor_default_prop|vendor_file|system_file|device|unlabeled):'
ODD='scontext=u:r:(init|su|kernel):'
# avc lines -> "source target class {permissions} comm=... name/path/property", counted
detail() {
	grep 'avc: ' | grep ' denied ' | grep -E "$WIDE|$ODD" |
		sed -e 's/.*avc: *denied *{ \([^}]*\)} for \(.*\) scontext=u:r:\([^:]*\):.*tcontext=u:[a-z_]*:\([^:]*\):.* tclass=\([a-z_0-9]*\).*/\3 \4 \5 {\1} \2/' \
			-e 's/ pid=[0-9]*//' -e 's/ uid=[0-9]*//' -e 's/ gid=[0-9]*//' -e 's/ ino=[0-9]*//' \
			-e 's/ ioctlcmd=[0-9a-fx]*//' -e 's/ dev="[^"]*"//' -e 's/  */ /g' |
		sort | uniq -c | sort -rn | head -n 200
}

if [ -z "${Q20_DENIALS_DMESG:-}${Q20_DENIALS_LOGCAT:-}" ]; then
	echo "== mode"
	getenforce
	echo "androidboot.selinux=$(getprop ro.boot.selinux)"
	uptime
fi
echo "== denials, kernel log"
kernel_log | summary
echo "== denials, logcat"
android_log | summary
echo "== detail, kernel log"
kernel_log | detail
echo "== detail, logcat"
android_log | detail
echo "== counts"
echo "kernel log: $(kernel_log | grep 'avc: ' | grep -c ' denied ')"
echo "logcat: $(android_log | grep 'avc: ' | grep -c ' denied ')"
if [ -z "${Q20_DENIALS_DMESG:-}${Q20_DENIALS_LOGCAT:-}" ]; then
	echo "== domains"
	ps -AZ -o LABEL | grep -v '^LABEL' | sort | uniq -c | sort -rn | head -n 100
	echo "== processes in the su and init domains"
	ps -AZ -o LABEL,NAME | grep -E ':(su|init):' | head -n 60
fi
echo "== end"
