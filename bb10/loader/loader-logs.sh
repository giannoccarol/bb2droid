#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Collects the logs of handoff-loader (the handoff loader). This script runs ON THE PHONE (BB10, as root):
# feed it to a root shell there on standard input. Changes nothing. Developer tool.
#
# Use it after a step of loader-stage.sh hung, after the phone reset, or at the end of a series
# ($BB2DROID_SSH: see push.sh):
#   $BB2DROID_SSH 'sh -s' < bb10/loader/loader-logs.sh
#   $BB2DROID_SSH 'sh -s 200' < bb10/loader/loader-logs.sh   (only the last 200 lines of handoff.log; default: all)
# Output: boot time, the work folder, the current copy and its trust query, all of handoff-steps.log,
#         handoff.log (all or the last N lines), and a verdict on unfinished steps.
# Verdict: "LOADER collect VERDICT CLEAN"          every step has an end record
#          "LOADER collect VERDICT UNFINISHED ..." a step has begin but no end (it hung there, or the phone reset)
#          "LOADER collect VERDICT NOLOG"          there is no record

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
export PATH

D=/var/rootdata/bb2droid
CUR=$D/handoff-loader.current
LOG=$D/handoff.log
STEPS=$D/handoff-steps.log
PT=/proc/boot/pathtrust
lines=${1:-all}

say() { print -r - "$*"; }

say "LOADER collect begin $(date '+%Y-%m-%d %H:%M:%S')"
say "LOADER collect boot: $(pidin info 2>/dev/null | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^BootTime:/) { s = $i; for (j = i + 1; j <= NF; j++) s = s " " $j; print s; exit } }')"
say "LOADER collect tree:"
ls -ln "$D" 2>&1
if [ -f "$CUR" ]; then
	BIN=$(cat "$CUR")
	say "LOADER collect current=$BIN cksum=$(cksum < "$BIN" 2>/dev/null | awk '{print $1 ":" $2}')"
	$PT -t "$BIN" 2>&1
	say "LOADER collect trust query rc=$? (0 trusted, 1 untrusted, 2 failure; 1 is normal after a reboot)"
else
	say "LOADER collect current=(none)"
fi

say "LOADER collect ---- $STEPS ----"
if [ -f "$STEPS" ]; then cat "$STEPS"; else say "(none)"; fi
say "LOADER collect ---- end of steps ----"

say "LOADER collect ---- $LOG ($lines) ----"
if [ ! -f "$LOG" ]; then
	say "(none)"
elif [ "$lines" = all ]; then
	cat "$LOG"
else
	tail -"$lines" "$LOG"
fi
say "LOADER collect ---- end of log ----"

if [ ! -f "$STEPS" ]; then
	say "LOADER collect VERDICT NOLOG there is no step record"
	exit 0
fi
# Find the steps that have a begin without a following end of the same name.
open=$(awk '$1 == "LOADER" && $2 == "step" && $3 == "begin" { if (cur != "") bad = bad " " cur; cur = $4 " " $6 " " $7 "_" $8 }
	$1 == "LOADER" && $2 == "step" && $3 == "end" { cur = "" }
	END { if (cur != "") bad = bad " " cur; print bad }' "$STEPS")
if [ -z "$open" ]; then
	say "LOADER collect VERDICT CLEAN every step has an end record"
else
	say "LOADER collect VERDICT UNFINISHED steps without an end record:$open"
	say "LOADER collect last ENTER/BACK/RESULT lines of handoff.log:"
	grep -E "^LOADER (ENTER|BACK|RESULT)" "$LOG" 2>/dev/null | tail -4
fi
}

main "$@" < /dev/null
