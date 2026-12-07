#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Optional tightening for a rooted BB10 phone that runs the bb2droid boot chooser. Nothing in
# bb2droid needs it. Read tools/hardening/README.md first.
#
# Run on the phone as root, with the script on standard input, one step at a time (<ssh> is your
# own way of running a root shell command on the phone):
#   <ssh> 'sh -s status'          < tools/hardening/harden.sh
#   <ssh> 'sh -s <step>'          < tools/hardening/harden.sh
#
# Steps (each runs alone; the undo step is in brackets)
#   status              print the current state; changes nothing
#   lock-addons         make /var/addons owned by root and not writable by others (undo-addons).
#                       Scripts in /var/addons/*/init/start.sh run as root at every boot, the
#                       boot chooser among them; anyone who can write there is root.
#
# Not touched: boot areas, modem calibration, the read-only system file systems, sshd and its
# configuration.

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin
export PATH
umask 022

STATE=/var/rootdata/bb2droid-hardening
LOG=$STATE/harden.log
CONF=/var/etc/ssh/sshd_config

step=${1:-status}
[ $# -gt 0 ] && shift

say() {
	print -r - "$(date '+%H:%M:%S') $*"
	[ -d "$STATE" ] && print -r - "$(date '+%Y-%m-%d %H:%M:%S') [$step] $*" >> "$LOG"
}
die() { say "error: $*"; exit 1; }
sum() { cksum < "$1" 2>/dev/null | awk '{print $1 ":" $2}'; }
mode() { ls -ldn "$1" 2>/dev/null | awk '{print $1 " " $3 ":" $4}'; }
is_root() { [ "$(ls -ldn /proc/$$/as 2>/dev/null | awk '{print $3}')" = 0 ]; }
state_dir() {
	is_root || die "not a root shell"
	mkdir -p "$STATE" || die "cannot create $STATE"
	chown 0:0 "$STATE"; chmod 700 "$STATE"
}
# Keep one listing of the permissions before a change (for reference when undoing). $1 name, $2... paths
snapshot() {
	n=$1; shift
	[ -f "$STATE/$n.before" ] && return 0
	ls -lnR "$@" > "$STATE/$n.before" 2>&1
	say "permissions before the change: $STATE/$n.before"
}

do_status() {
	print "== clock: $(date '+%Y-%m-%d %H:%M:%S')"
	print "== permissions"
	for p in /var /var/addons /var/addons/*/init/start.sh "$CONF" "$STATE" /var/rootdata; do
		[ -e "$p" ] && print -r - "  $(mode "$p") $p"
	done
	print "== sshd configuration (authentication and address lines):"
	grep -E -i '^[ 	]*(Port|ListenAddress|PermitRootLogin|PasswordAuthentication|ChallengeResponseAuthentication|PermitEmptyPasswords|AuthorizedKeysFile)' "$CONF" 2>&1 | awk '{print "  " $0}'
	print "== listening TCP ports:"
	netstat -an 2>/dev/null | awk '$1 ~ /^tcp/ && /LISTEN/ {print "  " $1 " " $4}' | awk '!s[$0]++'
	print "== records of earlier steps: $(ls "$STATE" 2>/dev/null | awk '{printf "%s ", $0}')"
}

# ---------------------------------------------------------------- boot add-ons

do_lock_addons() {
	state_dir
	[ -d /var/addons ] || die "/var/addons does not exist"
	snapshot addons /var/addons
	chown -R 0:0 /var/addons && chmod -R go-w /var/addons || die "change failed"
	say "locked the add-on tree: $(mode /var/addons) /var/addons"
	for s in /var/addons/*/init/start.sh; do [ -f "$s" ] && say "runs as root at every boot: $s cksum=$(sum "$s") (compare with your copy on the computer)"; done
	say "parent: $(mode /var) /var (if anyone can write there, the whole addons folder can be replaced)"
}
do_undo_addons() { state_dir; chmod -R a+rwX /var/addons && say "/var/addons is writable by everyone again (earlier state: $STATE/addons.before); the owner stays root"; }

case $step in
status)             do_status ;;
lock-addons)        do_lock_addons ;;
undo-addons)        do_undo_addons ;;
*) print "usage: sh -s {status|lock-addons|undo-addons} < harden.sh"; exit 2 ;;
esac
}

# The script arrives on standard input, so keep the commands in the body from reading it.
main "$@" < /dev/null
