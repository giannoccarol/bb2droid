#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Lengthens the BB10 screen timeout so the screen stays on, and puts it back.
#
# Run it on the phone as root, with the script on standard input (through your own SSH helper,
# written here as <ssh>):
#   <ssh> 'sh -s status'      < tools/screen-timeout/keepon.sh
#   <ssh> 'sh -s on'          < tools/screen-timeout/keepon.sh   # default 2592000 s (30 days)
#   <ssh> 'sh -s on 86400'    < tools/screen-timeout/keepon.sh   # a value in seconds
#   <ssh> 'sh -s off'         < tools/screen-timeout/keepon.sh   # back to the value before "on"
#   <ssh> 'sh -s off 300'     < tools/screen-timeout/keepon.sh   # back to a given value
#
# What it changes: one line, BatPwr.StandbyTimeout (seconds), in the PPS object
#   /pps/services/pbrain/backlight/settings. It is the value the Settings app's "Screen Timeout"
#   writes, and the BB10 power manager (power_brain) arms its screen idle timer from it.
#   "on" stores the previous value in /var/rootdata/bb2droid-screen-timeout/prev ("off" reads and
#   removes it).
# 0 is never written: for the power manager 0 means "timer stopped" and, at the same time,
#   "screen idle already reached", so the screen may go off after about 5 seconds. Values up to
#   5 also switch it off at once. The script therefore refuses anything below 10
#   (allowed: 10..999999999).
# Why it exists: the panel only shows the Linux picture if the screen is on at the moment of
#   the handoff, and a long step-by-step run from a computer outlasts the normal timeout.
#
# Commands used: print, cat, awk, grep -E, pidin, slog2info, mkdir, rm, /usr/bin/sleep.
# Not used (absent on the phone): printf, head, tr, od, xargs, find, grep -o; sed is avoided too.
# Prints no device identifiers: the PPS objects it reads hold settings only, and from
#   navigator/state it prints two attributes.

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin
export PATH

OBJ=/pps/services/pbrain/backlight/settings
INT=/pps/services/pbrain/backlight/settings.internal
PST=/pps/services/pbrain/state
NAV=/pps/services/navigator/state
ILL=/pps/services/backlight/illumination
SYS=/pps/system/settings
KEY=BatPwr.StandbyTimeout
STATE=/var/rootdata/bb2droid-screen-timeout
PREV=$STATE/prev
DEFAULT_ON=2592000

emit() { print -r - "KEEPON $1 $2"; }

# Value of one attribute of a PPS object. $1 file, $2 attribute name. Empty if absent
pps_get() {
	[ -r "$1" ] || return 0
	cat "$1" 2>/dev/null | awk -v k="$2" '{
		l = $0
		if (substr(l, 1, 1) == "[") { b = index(l, "]"); if (b > 0) l = substr(l, b + 1) }
		i = index(l, ":"); if (i == 0) next
		if (substr(l, 1, i - 1) != k) next
		r = substr(l, i + 1); j = index(r, ":"); print substr(r, j + 1); exit
	}'
}

is_uint() { case "$1" in ''|*[!0-9]*) return 1 ;; esac; return 0; }
# Allowed range 10..999999999 s. The digit count is checked first so the shell's 32-bit integer
# comparison cannot overflow
in_range() { is_uint "$1" || return 1; [ ${#1} -le 9 ] || return 1; [ "$1" -ge 10 ] || return 1; return 0; }

# The last few power_brain log lines about the timeout
brain_log() {
	slog2info 2>/dev/null | awk -v cap="${1:-6}" '
		index($0, "power_brain") == 0 { next }
		index($0, "timeout = ") || index($0, "timeout_override = ") || index($0, "adaptive_timeout_enabled = ") || index($0, "set timer to expire") || index($0, "infinite timeout") { a[n % cap] = $0; n++ }
		END {
			if (n == 0) { print "KEEPON log (none)"; exit }
			s = (n > cap) ? n - cap : 0
			for (i = s; i < n; i++) print "KEEPON log " a[i % cap]
		}'
}

do_status() {
	if [ -e "$OBJ" ]; then emit object "present $OBJ"; else emit object "absent $OBJ"; fi
	emit standby_timeout "$(pps_get "$OBJ" "$KEY")"
	emit ext_standby_timeout "$(pps_get "$OBJ" ExtPwr.StandbyTimeout)"
	emit adaptive_enabled "$(pps_get "$INT" AdaptiveTimeoutEnabled)"
	emit manual_mode "$(pps_get "$INT" ManualMode)"
	emit nav_override "$(pps_get "$NAV" backlightTimeoutSeconds)"
	emit nav_bedside "$(pps_get "$NAV" bedsideMode)"
	emit okay_to_sleep "$(pps_get "$ILL" OkayToSleep)"
	emit display_active "$(pps_get "$PST" DisplayIsActive)"
	emit lock_timeout "$(pps_get "$SYS" lockScreenTimeout)"
	if [ -r "$PREV" ]; then emit saved_prev "$(cat "$PREV" 2>/dev/null)"; else emit saved_prev "(none)"; fi
	emit power_brain "$(pidin 2>/dev/null | grep -c power_brain)"
	brain_log 6
}

# Write the value and read it back. $1 = seconds
write_timeout() {
	print -r - "$KEY:n:$1" >> "$OBJ" || { emit result "FAIL write"; return 1; }
	/usr/bin/sleep 1
	now=$(pps_get "$OBJ" "$KEY")
	if [ "$now" = "$1" ]; then emit result "OK $KEY=$now"; else emit result "FAIL readback=$now want=$1"; return 1; fi
	return 0
}

precheck() {
	if [ ! -w "$OBJ" ]; then emit result "FAIL not-writable $OBJ"; return 1; fi
	cur=$(pps_get "$OBJ" "$KEY")
	if ! is_uint "$cur"; then emit result "FAIL current-value-unreadable '$cur'"; return 1; fi
	return 0
}

warn_overrides() {
	a=$(pps_get "$INT" AdaptiveTimeoutEnabled)
	[ "$a" = "true" ] && emit warn "AdaptiveTimeoutEnabled=true: power_brain uses its adaptive estimate instead of the setting"
	o=$(pps_get "$NAV" backlightTimeoutSeconds)
	if is_uint "$o" && [ "$o" != "0" ]; then emit warn "navigator backlightTimeoutSeconds=$o: this value takes precedence over the setting"; fi
	return 0
}

do_on() {
	n=${1:-$DEFAULT_ON}
	if ! in_range "$n"; then emit result "FAIL bad-seconds '$n' (10..999999999)"; return 2; fi
	precheck || return 1
	emit before "$KEY=$cur"
	if [ -r "$PREV" ]; then
		emit saved_prev "kept $(cat "$PREV" 2>/dev/null)"
	elif [ "$cur" != "$n" ]; then
		mkdir -p "$STATE" 2>/dev/null
		if print -r - "$cur" > "$PREV" 2>/dev/null; then emit saved_prev "$cur"; else emit warn "could not store the previous value ($PREV). To restore, give it: 'off $cur'"; fi
	fi
	write_timeout "$n" || return 1
	warn_overrides
	brain_log 4
}

do_off() {
	n=$1
	if [ -z "$n" ] && [ -r "$PREV" ]; then n=$(cat "$PREV" 2>/dev/null); fi
	if [ -z "$n" ]; then emit result "FAIL no-saved-value: give one with 'off <seconds>' (the Settings app offers 10 20 30 60 90 120 180 300)"; return 2; fi
	if ! in_range "$n"; then emit result "FAIL bad-seconds '$n' (10..999999999)"; return 2; fi
	precheck || return 1
	emit before "$KEY=$cur"
	write_timeout "$n" || return 1
	rm -f "$PREV" 2>/dev/null
	brain_log 4
}

cmd=$1
[ $# -gt 0 ] && shift
case "$cmd" in
status) do_status ;;
on)     do_on "$@" ;;
off)    do_off "$@" ;;
*) print "usage: sh -s {status|on [seconds]|off [seconds]} < keepon.sh"; exit 2 ;;
esac
}

# The script arrives on standard input, so keep the commands in the body from reading it.
main "$@" < /dev/null
