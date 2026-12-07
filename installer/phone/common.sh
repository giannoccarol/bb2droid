# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# First part of every phone-side script of the installer (installer/bb2droid). It is not run by itself: the installer
# sends this file followed by one of probe.sh, step.sh, card.sh or bb10/autostart-hook/device-hook.sh to a BB10 root
# shell. It only sets variables and defines functions.
#
# Answers: a phone-side script answers in record lines and nothing else that matters:
#	B2D <step> <key>=<value> ...
# The installer keeps a line only when the step and every key are on its allow-list and every value has the form
# that key must have (installer/lib/b2dlog.py). So a value here is a number, a hash, a mode string or one of a fixed
# set of words; never a name, a path or any text read from the phone.
#
# The manifest /var/addons/bb2droid/manifest (0600 root, inside the 0700 root add-on folder) lists what the installer
# placed, so that removal takes away exactly that:
#	manifest=1
#	release=<id>  flavour=standard|dev  state=installing|installed|removing  cert=<sha256>     (one per line)
#	file <path> sha256=<hash or -> mode=<octal> done=0|1      a file inside the add-on folder
#	dir <path> created=0|1                                    a folder outside it; 1 = it did not exist before
#	sticky /var/rootdata before=<mode> set=0|1                1 = the installer set the sticky bit
#	disable - placed=0|1                                      1 = the installer made the off file (during an installation)
#	hook <path or -> state=placing|placed|external|none|removed sha256=<hash or -> libdir=created|existing|na
#	app <dname> pkgid=<Package-Id> bar=<sha256:size>
#	card - state=writing|written mbr=<hash> system=<hash> vendor=<hash>
#	firmware - state=writing|written header=<hash> area=<hash>  the card's firmware area holds (or is being given) the
#	                                                          image of that hash, made for the header of that hash
# A record is written before the action it describes, so after an interruption the manifest lists everything that
# may exist. `step.sh manifest-check` is the only definition of what a valid manifest is.
#
# Dialect: the phone's sh is a ksh without printf, head, tr, od, xargs, find, grep -o and sed -E. Its arithmetic is
# 32 bits wide, so sizes are counted in MiB. Functions use no local variables (prefixes keep them apart).

PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
export PATH
umask 077

A=/var/addons/bb2droid
DATA=$A/data
S=$A/state
STG=$A/stage
MAN=$A/manifest
LOCK=$A/lock
# BB10 has no rmdir (seen on a phone). Remove a folder only when it is empty.
rm_empty_dir() {
	[ -d "$1" ] || return 0
	[ "$(ls -a "$1" 2> /dev/null | awk '$0 != "." && $0 != ".." { n++ } END { print n + 0 }')" = 0 ] || return 1
	rm -r "$1"
}
RD=/var/rootdata
PT=/proc/boot/pathtrust
SUMT=$DATA/sha256-file
CARD=/dev/emmc/sd0
# The card's firmware area (installer/sdcard/sdcard.py): FA_MIB MiB from MiB FA_AT, outside every partition. Its image
# is made in the stage folder by firmware.sh and written by card.sh.
FA_AT=1
FA_MIB=3
FA_IMG=$STG/firmware.area
STEP=step

rec() { print -r - "B2D $*"; }
fail() { rec "$STEP result=fail why=$1"; exit 1; }
perm_of() { ls -ldn "$1" 2>/dev/null | awk 'NR == 1 { print $1 " " $3 " " $4 }'; }
is_uint() { case $1 in "" | *[!0-9]*) return 1 ;; esac; return 0; }
is_hex64() { case $1 in "" | *[!0-9a-f]*) return 1 ;; esac; [ ${#1} = 64 ]; }
need_root() { [ "$(ls -ldn /proc/$$/as 2>/dev/null | awk '{print $3}')" = 0 ] || fail not-root; }
root_dir_ok() { case $(perm_of "$1") in "drwx------ 0 "*) return 0 ;; esac; return 1; }
kv() { [ -r "$1" ] || return 0; awk -v k="$2" '{ i = index($0, "="); if (i > 1 && substr($0, 1, i - 1) == k) v = substr($0, i + 1) } END { print v }' "$1"; }
# sha256-file runs only when it is there and registered as trusted (a file whose execution was tried while untrusted
# stays refused until the next boot)
tool_ok() { [ -x "$SUMT" ] && $PT -t "$SUMT" > /dev/null 2>&1 < /dev/null; }
sha_of() { "$SUMT" "$1" 2>/dev/null < /dev/null | awk '$1 == "SHA256FILE" && index($2, "sha256=") == 1 { print substr($2, 8) }'; }
size_of() { ls -ln "$1" 2>/dev/null | awk 'NR == 1 { print $5 }'; }

# ---- manifest ----
man_write() { chmod 600 "$MAN.new" && mv -f "$MAN.new" "$MAN"; }
# header line key=value: replaced, or added
man_head() {
	awk -v k="$1" -v v="$2" '{ i = index($0, "="); if (i > 1 && index($0, " ") == 0 && substr($0, 1, i - 1) == k) { if (!d) print k "=" v; d = 1 } else print } END { if (!d) print k "=" v }' "$MAN" > "$MAN.new" && man_write
}
man_headget() { awk -v k="$1" '{ i = index($0, "="); if (i > 1 && index($0, " ") == 0 && substr($0, 1, i - 1) == k) v = substr($0, i + 1) } END { print v }' "$MAN" 2>/dev/null; }
# record "<kind> <id> <fields>": replaces the record of that kind and id, or is added
man_put() {
	mp_k=$1; mp_i=$2; shift 2
	awk -v k="$mp_k" -v i="$mp_i" -v r="$*" '$1 == k && $2 == i { if (!d) print k " " i " " r; d = 1; next } { print } END { if (!d) print k " " i " " r }' "$MAN" > "$MAN.new" && man_write
}
# every record of a kind is taken out
man_drop() { awk -v k="$1" '$1 != k { print }' "$MAN" > "$MAN.new" && man_write; }
# the first record of a kind (and id, when given)
man_rec() { awk -v k="$1" -v i="${2:-}" '$1 == k && (i == "" || $2 == i) { print; exit }' "$MAN" 2>/dev/null; }
# a field of a record line: man_field "<line>" <key>
man_field() { print -r - "$1" | awk -v k="$2" '{ for (n = 3; n <= NF; n++) { j = index($n, "="); if (j > 1 && substr($n, 1, j - 1) == k) { print substr($n, j + 1); exit } } }'; }
man_id() { print -r - "$1" | awk '{ print $2 }'; }
