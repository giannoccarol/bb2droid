#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Step runner for handoff-loader, the handoff loader. This script runs ON THE PHONE (BB10, as root): feed it
# to a root shell there on standard input. One step per call.
#
#   $BB2DROID_SSH 'sh -s <step> [arguments]' < bb10/loader/loader-stage.sh
#
# where $BB2DROID_SSH is your own command that runs its argument in a root shell on the phone (see
# push.sh). Developer tool: the boot chooser does the handoff on the phone without it.
#
# Steps (top to bottom, lowest risk first):
#   list                 print the step names and their handoff-loader arguments (runs nothing)
#   prep <sum:size>      compare the cksum of the uploaded handoff-loader.up with the argument -> make a new
#                        copy handoff-loader.r<seconds> -> register it as trusted ('!file') BEFORE its first
#                        run -> query. Does not run handoff-loader. Needed again after every reboot
#   status               the current copy, its trust query, the step record (changes nothing)
#   info                 read-only: CP15 per core, timers, table summary, contiguous allocation. No masking
#   dry                  irqoff/rally/cache/flush/ttbr in turn with --dry (the copy in which every
#                        privileged write is a nop). Stops at the first failure. The mmucycle
#                        rehearsal is not here (dry-mmucycle)
#   irqoff0-1 irqoff1-1 irqoff0-10 irqoff1-10 irqoff0-100 irqoff1-100     interrupt mask round trips
#   rally-1 rally-10 rally-100                                           both cores masked together
#   cache0 cache1                                                        cache geometry (writes CSSELR)
#   flush0-clean flush1-clean flush0 flush1                              set/way clean, clean+invalidate
#   ttbr0 ttbr1                                                          TTBR0 to a copy and back
#   mmucycle1                                                              placement search, full table built and verified (no masking)
#   dry-mmucycle           mmucycle 2..5 and 5 --solo in turn with --dry. mmucycle1 must have passed.
#                        A refusal here does not block the irqoff..ttbr steps (only mmucycle2 and up)
#   mmucycle2 mmucycle3 mmucycle4 mmucycle5                                      stages 2..5 with CPU1 held
#   mmucycle2-solo mmucycle3-solo mmucycle4-solo mmucycle5-solo                  without CPU1 (when CPU1 cannot be used)
#   raw <handoff-loader arguments...>  combinations not in the table (--notimer, --nolock, --long,
#                        mmucycle --ballast <MiB>, ...). No prerequisite check. irqoff --long goes up
#                        to 3000 ms and needs a timer that agrees with clock_gettime
#   clean                remove old copies (handoff-loader.r*) other than the current one
#
# The handoff. The blob or boot bundle is /var/rootdata/bb2droid/payload.blob, uploaded with push-blob.sh
# (a boot bundle is the blob plus the bytes of its segments, same path). Arguments: the cksum
# (sum:size) push-blob.sh printed, the physical address (hex) this boot's
# `pmem-object reserve bb2droid_trace 80000` printed, and the one this boot's `pmem-object reserve bb2droid_park 1000`
# printed (CPU1's park page). The fourth argument is how the park stub waits: wfe (default) or poll.
# All three steps take a plain blob or a boot bundle. For a boot bundle the check and the rehearsal
# also load the segment sources and read their checksums back, compare the object addresses in the
# zImage and the ATAG list, and check that the park page is outside the ATAG memory banks (the
# payload copies the segments, so that does not happen in a rehearsal).
#   handoff-check <blob cksum> <pmem-base> <park-base> [wfe|poll]
#                        header, channel and placement checks and the copy only (nothing masked, the
#                        park page is not written). need: mmucycle1
#   handoff-dry   <blob cksum> <pmem-base> <park-base> [wfe|poll]
#                        rehearsal: runs the real masked section and comes back. CPU1 turns its MMU
#                        and cache off, reaches the park stub and returns through the release word;
#                        CPU0 switches the table and turns SCTLR.C and .M off and on again. The word
#                        page is not cleared. need: mmucycle5 handoff-check. **poll first, then wfe**
#                        (in a poll rehearsal the stub returns by itself after 3000 looks; a wfe
#                        rehearsal has no such cap). The verdict HANDOFF-CPU1-LOST means CPU1 stayed
#                        outside QNX: hold the power key for 15 seconds.
#   handoff       <blob cksum> <pmem-base> <park-base> [wfe|poll]
#                        **Does not come back.** need: mmucycle5 handoff-dry, and a record that
#                        handoff-dry passed in this boot with the same executable, blob, pmem-base,
#                        park-base and wait mode (force does not skip this one).
#                        Detached from the SSH connection, it starts 5 seconds later and this script
#                        returns at once (verdict LAUNCHED). Output goes to handoff.out, the log to
#                        handoff.log. After the start the phone does not return to QNX; a blob that boots
#                        no kernel ends in a watchdog reset once the payload stops petting (bark
#                        49.99 s, bite 54.99 s)
#   handoff-after         after a reset: the end of handoff.out, of handoff.log and of the step record
#                        (changes nothing)
#
# TrustZone watchdog state (blobs that pet TrustZone: make-payload.py presets t1 and t2, header
# version 2 with F_TZ_PET; and kernel boot bundles). Add these after [wfe|poll] in the three steps
# above (any order, force last):
#   bide:<name>          the state file written by `tzwdt-state export /var/rootdata/bb2droid/<name> 16`.
#                        Give the name only (same folder). Passed to handoff-loader as --tzwdt-state.
#                        Required for a blob that pets TrustZone. With a kernel boot bundle the
#                        loader writes the Q20Z block (this boot's state, which the kernel needs to
#                        pet) at park page + 0x400; without it the bundle boots as before and has no
#                        block. A plain blob without segments is refused with it
#   left:<seconds>       --min-left-s: the time that must remain until the next stock pet (default
#                        420; a real run needs at least 60). A check or rehearsal can run at any
#                        point of the period with left:0
#   example: sh -s handoff-dry <cksum> <pmem> <park> poll bide:tzwdt-state.txt left:0
#            sh -s handoff     <cksum> <pmem> <park> wfe  bide:tzwdt-state.txt
#   The state file holds the value H and every token. This script neither reads nor prints it and
#   passes only its path (handoff-loader logs the first 8 bytes of the first token only). Do not copy it
#   off the phone.
#   bide-rm [<name>]     delete the state file (default tzwdt-state.txt). Run it once the result
#                        after the reset has been read
# A last argument `force` skips the prerequisite checks (for example 'sh -s mmucycle2-solo force').
#
# Prerequisites: a step runs only when handoff-steps.log records that the earlier steps ended with rc=0
#   for the same executable (cksum). The record survives a reboot. After a reset run info and dry
#   again to confirm the state, then continue.
# Left behind under /var/rootdata/bb2droid/: handoff-loader.up (the upload), handoff-loader.r<seconds> (the copy that
#   runs), handoff-loader.current (path of the current copy), handoff.log (line log handoff-loader writes with O_SYNC),
#   handoff-steps.log (this script's begin/end records). The trust entry stays in procnto's memory until
#   the next reboot (there is no command to remove it). Only that one file is registered ('!' prefix).
# Success: the last line is "LOADER step VERDICT PASS <step>". Any other verdict carries a reason.
# When it hangs: "LOADER step begin" without "end" means it stopped in that step. A last
#   "LOADER ENTER ..." line in handoff.log without "BACK" means it is inside the masked section. With
#   both cores stopped the AP watchdog (bark 49.99 s and bite 54.99 s after the last pet; the stock
#   daemon pets every 40 s) resets the phone about 15 to 55 seconds later. With one core stopped the
#   daemon on the other keeps petting and no reset may come (if SSH still works, collect with
#   loader-logs.sh, then reboot with the power key).
# Time limit: TMO seconds per step (default 30). Past it the step gets SIGKILL and rc=137 is
#   recorded. A step that ends returns at once (at most 1 second later). When ttbr or mmucycle backs
#   out with REFUSED-TABLE-UNSTABLE it is run again automatically, up to two more times.

main() {
PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
export PATH
umask 022

D=/var/rootdata/bb2droid
UP=$D/handoff-loader.up
CUR=$D/handoff-loader.current
LOG=$D/handoff.log
STEPS=$D/handoff-steps.log
PT=/proc/boot/pathtrust
TMO=30

say() { print -r - "$*"; }
now() { date '+%Y-%m-%d %H:%M:%S'; }
sum_of() { cksum < "$1" 2>/dev/null | awk '{print $1 ":" $2}'; }
boot_of() { pidin info 2>/dev/null | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^BootTime:/) { s = $(i + 1); for (j = i + 2; j <= NF; j++) s = s "_" $j; print s; exit } }'; }

# Runs $@ for at most TMO seconds and leaves the exit code in RC. Past the limit: SIGKILL (RC=137).
# No timer child: on this shell a background sleep+kill with `wait <pid>` waited the whole TMO even
# when the process ended within a second. So a subshell waits for handoff-loader alone and writes its exit
# code to a file, and the outer shell looks for that file once a second (it returns at most one
# second after the end).
run_t() {
	rm -f "$D/.run.rc" "$D/.run.pid"
	(
		"$@" &
		cp=$!
		print -r - "$cp" > "$D/.run.pid"
		wait $cp
		print -r - "$?" > "$D/.run.rc"
	) &
	waited=0
	while [ ! -s "$D/.run.rc" ] && [ $waited -lt $TMO ]; do
		/usr/bin/sleep 1
		waited=$((waited + 1))
	done
	if [ -s "$D/.run.rc" ]; then
		RC=$(cat "$D/.run.rc")
		wait # the subshell ends right after it wrote the exit code
	else
		# A process that hangs with interrupts masked does not even get SIGKILL, so do not wait for it here.
		[ -s "$D/.run.pid" ] && kill -9 "$(cat "$D/.run.pid")" 2>/dev/null
		RC=137
	fi
	rm -f "$D/.run.rc" "$D/.run.pid"
}

# Step name -> ARGS (handoff-loader arguments), NEED (steps that must have passed). 1 for an unknown name.
step_def() {
	ARGS=; NEED=
	case $1 in
	info) ARGS="info" ;;
	irqoff0-1) ARGS="irqoff 0 1"; NEED="info dry" ;;
	irqoff1-1) ARGS="irqoff 1 1"; NEED="irqoff0-1" ;;
	irqoff0-10) ARGS="irqoff 0 10"; NEED="irqoff0-1" ;;
	irqoff1-10) ARGS="irqoff 1 10"; NEED="irqoff1-1" ;;
	irqoff0-100) ARGS="irqoff 0 100"; NEED="irqoff0-10" ;;
	irqoff1-100) ARGS="irqoff 1 100"; NEED="irqoff1-10" ;;
	rally-1) ARGS="rally 1"; NEED="irqoff0-100 irqoff1-100" ;;
	rally-10) ARGS="rally 10"; NEED="rally-1" ;;
	rally-100) ARGS="rally 100"; NEED="rally-10" ;;
	cache0) ARGS="cache 0"; NEED="irqoff0-100" ;;
	cache1) ARGS="cache 1"; NEED="irqoff1-100" ;;
	flush0-clean) ARGS="flush 0 --clean-only"; NEED="cache0" ;;
	flush1-clean) ARGS="flush 1 --clean-only"; NEED="cache1" ;;
	flush0) ARGS="flush 0"; NEED="flush0-clean" ;;
	flush1) ARGS="flush 1"; NEED="flush1-clean" ;;
	ttbr0) ARGS="ttbr 0"; NEED="flush0" ;;
	ttbr1) ARGS="ttbr 1"; NEED="ttbr0 flush1" ;;
	mmucycle1) ARGS="mmucycle --stage 1"; NEED="info" ;;
	mmucycle2) ARGS="mmucycle --stage 2"; NEED="mmucycle1 dry-mmucycle ttbr0 rally-100" ;;
	mmucycle3) ARGS="mmucycle --stage 3"; NEED="mmucycle2" ;;
	mmucycle4) ARGS="mmucycle --stage 4"; NEED="mmucycle3" ;;
	mmucycle5) ARGS="mmucycle --stage 5"; NEED="mmucycle4 flush0-clean" ;;
	mmucycle2-solo) ARGS="mmucycle --stage 2 --solo"; NEED="mmucycle1 dry-mmucycle ttbr0" ;;
	mmucycle3-solo) ARGS="mmucycle --stage 3 --solo"; NEED="mmucycle2-solo" ;;
	mmucycle4-solo) ARGS="mmucycle --stage 4 --solo"; NEED="mmucycle3-solo" ;;
	mmucycle5-solo) ARGS="mmucycle --stage 5 --solo"; NEED="mmucycle4-solo flush0-clean" ;;
	*) return 1 ;;
	esac
	return 0
}

ALL="info dry irqoff0-1 irqoff1-1 irqoff0-10 irqoff1-10 irqoff0-100 irqoff1-100 rally-1 rally-10 rally-100 cache0 cache1 flush0-clean flush1-clean flush0 flush1 ttbr0 ttbr1 mmucycle1 dry-mmucycle mmucycle2 mmucycle3 mmucycle4 mmucycle5 mmucycle2-solo mmucycle3-solo mmucycle4-solo mmucycle5-solo"

# Is there a record that step $1 ended with rc=0 for the same executable?
passed() {
	[ -f "$STEPS" ] || return 1
	awk -v n="name=$1" -v b="bin=$BSUM" '$1 == "LOADER" && $2 == "step" && $3 == "end" && $4 == n && $5 == "rc=0" && $6 == b { f = 1 } END { exit f ? 0 : 1 }' "$STEPS"
}

# Puts the current copy into BIN and BSUM. Missing or no longer trusted: prints why and returns 1.
load_bin() {
	BIN=; BSUM=
	[ -f "$CUR" ] && BIN=$(cat "$CUR" 2>/dev/null)
	if [ -z "$BIN" ] || [ ! -f "$BIN" ]; then
		say "LOADER step VERDICT NO-BINARY there is no copy to run. Run push.sh, then 'prep <sum:size>' first"
		return 1
	fi
	BSUM=$(sum_of "$BIN")
	$PT -t "$BIN" > /dev/null 2>&1
	q=$?
	if [ "$q" != 0 ]; then
		say "LOADER step VERDICT NOT-TRUSTED the trust query of $BIN returned $q (0 trusted, 1 untrusted, 2 failure). Nothing was run. After a reboot run prep again (it makes and registers a new copy)"
		return 1
	fi
	return 0
}

# Runs handoff-loader once. $1 = name for the record, the rest = handoff-loader arguments. Exit code in RC.
run_one() {
	name=$1
	shift
	print -r - "LOADER step begin name=$name bin=$BSUM boot=$BOOT t=$(now) args=$*" >> "$STEPS"
	sync
	say "LOADER step begin name=$name $(now) cmd=$BIN -l $LOG $*"
	run_t "$BIN" -l "$LOG" "$@" 2>&1
	print -r - "LOADER step end name=$name rc=$RC bin=$BSUM boot=$BOOT t=$(now)" >> "$STEPS"
	sync
	say "LOADER step end name=$name rc=$RC $(now)"
}

# Like run_one, but runs again (up to two more times) when handoff-loader ends with REFUSED-TABLE-UNSTABLE
# (rc 3). That verdict means the kernel changed the table while it was being copied (procnto writes
# the entries of the 0xff000000 window of each core's kernel L1 during message passing); handoff-loader
# backed out before the masked section, so running it again is safe.
run_retry() {
	try=1
	while :; do
		run_one "$@"
		[ "$RC" = 3 ] || break
		v=$(awk '/^LOADER RESULT/ { v = $0 } END { print v }' "$LOG" 2>/dev/null)
		case $v in
		*REFUSED-TABLE-UNSTABLE*) ;;
		*) break ;;
		esac
		[ $try -ge 3 ] && break
		say "LOADER step retry name=$1: REFUSED-TABLE-UNSTABLE (try $try of 3, the section was not entered). Running it again"
		try=$((try + 1))
	done
}

explain() {
	case $1 in
	0) say "LOADER step VERDICT PASS $2" ;;
	1) say "LOADER step VERDICT USAGE $2: handoff-loader did not accept the arguments (nothing was started)" ;;
	2) say "LOADER step VERDICT PREPARE-FAILED $2: the preparation failed (before masking). See the errno in the LOADER lines above" ;;
	3) say "LOADER step VERDICT REFUSED $2: refused by a check (no privileged register was written, or it backed out before writing). See the reason in the LOADER lines above" ;;
	4) say "LOADER step VERDICT WRONG-RESULT $2: the section came back but a value read differs from the expected one. Do not go on to the next step" ;;
	5) say "LOADER step VERDICT SIGNAL $2: fatal signal (SIGSEGV/SIGBUS/SIGILL). See the fault address in the LOADER lines above" ;;
	137) say "LOADER step VERDICT TIMEOUT $2: not finished within ${TMO} s, SIGKILL sent. The last ENTER/BACK line of handoff.log shows where it is. Reboot and continue" ;;
	*) say "LOADER step VERDICT RC-$1 $2: unexpected exit code" ;;
	esac
}

# The last $2 lines of a file (with awk, in case the QNX shell has no tail).
last_lines() {
	[ -f "$1" ] || { say "  ($1: no such file)"; return; }
	awk -v n="$2" '{ l[NR % n] = $0 } END { for (i = NR - n + 1; i <= NR; i++) if (i > 0) print "  " l[i % n] }' "$1"
}

step=${1:-list}
[ $# -gt 0 ] && shift
force=no
last=
for a in "$@"; do last=$a; done
[ "$last" = force ] && force=yes
BOOT=$(boot_of)
[ -n "$BOOT" ] || BOOT=unknown

case $step in
list)
	for s in $ALL; do
		if [ "$s" = dry ]; then
			say "dry            (irqoff/rally/cache/flush/ttbr in turn with --dry)   need: info"
		elif [ "$s" = dry-mmucycle ]; then
			say "dry-mmucycle     (mmucycle 2..5 and 5 --solo in turn with --dry)   need: info mmucycle1"
		else
			step_def "$s"
			say "$s   handoff-loader $ARGS   need: ${NEED:--}"
		fi
	done
	say "handoff-check <blob cksum> <pmem-base> <park-base> [wfe|poll]   handoff-loader --check handoff --blob $D/payload.blob --pmem-base <pmem-base> --park-base <park-base> --park <mode>   need: mmucycle1"
	say "handoff-dry <blob cksum> <pmem-base> <park-base> [wfe|poll]   handoff-loader --dry handoff ...   need: mmucycle5 handoff-check   (poll first, then wfe)"
	say "handoff <blob cksum> <pmem-base> <park-base> [wfe|poll]   handoff-loader handoff ...   need: mmucycle5 handoff-dry + a record that handoff-dry passed in this boot with the same park-base and mode   (does not come back)"
	say "handoff-after   (after a reset: the end of handoff.out, of handoff.log and of the step record)"
	say "  blobs that pet TrustZone, kernel boot bundles (Q20Z block): add bide:<name> [left:<seconds>] to the three steps above -> handoff-loader ... --tzwdt-state $D/<name> [--min-left-s <seconds>]"
	say "bide-rm [<name>]   (deletes the state file $D/<name>; default tzwdt-state.txt)"
	exit 0
	;;

handoff-after)
	say "LOADER handoff-after $(now) boot=$BOOT"
	say "LOADER handoff-after ---- $D/handoff.out ----"
	last_lines "$D/handoff.out" 60
	say "LOADER handoff-after ---- $LOG (last 12 lines) ----"
	last_lines "$LOG" 12
	say "LOADER handoff-after ---- $STEPS (last 6 lines) ----"
	last_lines "$STEPS" 6
	say "LOADER handoff-after ---- end ---- (read the trace in preserved memory with pmem-object)"
	exit 0
	;;

prep)
	want=${1:-}
	say "LOADER prep begin $(now) boot=$BOOT"
	if [ ! -f "$UP" ]; then
		say "LOADER step VERDICT NO-UPLOAD $UP does not exist. Run push.sh on the host first"
		exit 1
	fi
	have=$(sum_of "$UP")
	say "LOADER prep upload cksum=$have want=${want:-(no argument)}"
	case $want in
	*:*) ;;
	*)
		say "LOADER step VERDICT USAGE prep takes the cksum (sum:size) push.sh printed: sh -s prep <sum:size>"
		exit 1
		;;
	esac
	if [ "$have" != "$want" ]; then
		say "LOADER step VERDICT CKSUM-MISMATCH the upload is $have, the argument is $want. Run push.sh again. Nothing was registered"
		exit 1
	fi
	stamp=$(date -t 2>/dev/null)
	[ -n "$stamp" ] || stamp=$$
	NEW=$D/handoff-loader.r$stamp
	if [ -e "$NEW" ]; then
		say "LOADER step VERDICT EXISTS $NEW already exists. Run it again a second later"
		exit 1
	fi
	if ! cp "$UP" "$NEW" 2>&1 || ! chmod 755 "$NEW" 2>&1; then
		say "LOADER step VERDICT COPY-FAILED could not make the new copy"
		exit 1
	fi
	chown 0:0 "$NEW" 2>&1
	got=$(sum_of "$NEW")
	say "LOADER prep copy $NEW cksum=$got $(ls -ln "$NEW" 2>&1 | awk '{print $1 " " $3 ":" $4}')"
	if [ "$got" != "$want" ]; then
		say "LOADER step VERDICT CKSUM-MISMATCH the new copy is $got, expected $want. Not registered"
		exit 1
	fi
	# Register before the first run. This script does not run handoff-loader here.
	$PT "!$NEW" 2>&1
	say "LOADER prep register rc=$? ($NEW)"
	$PT -t "$NEW" 2>&1
	q=$?
	say "LOADER prep query rc=$q (0 trusted, 1 untrusted, 2 failure)"
	if [ "$q" != 0 ]; then
		say "LOADER step VERDICT NOT-TRUSTED the trust query still returns $q after registering. Nothing will be run (check whether PathTrust is locked on this phone)"
		exit 1
	fi
	print -r - "$NEW" > "$CUR"
	print -r - "LOADER step prep bin=$got boot=$BOOT t=$(now) file=$NEW" >> "$STEPS"
	sync
	say "LOADER step VERDICT PASS prep: $NEW is registered. Next: 'sh -s info'"
	exit 0
	;;

status)
	say "LOADER status $(now) boot=$BOOT"
	ls -ln "$D" 2>&1
	if [ -f "$CUR" ]; then
		BIN=$(cat "$CUR")
		say "LOADER status current=$BIN cksum=$(sum_of "$BIN")"
		$PT -t "$BIN" 2>&1
		say "LOADER status trust query rc=$? (0 trusted, 1 untrusted, 2 failure)"
	else
		say "LOADER status current=(none)"
	fi
	say "LOADER status watchdog/mpdpow processes:"
	pidin -F "%a %N" 2>/dev/null | awk '/watchdog|mpdpow|MPDPOW/ { print "  " $0 }'
	say "LOADER status ---- $STEPS ----"
	[ -f "$STEPS" ] && cat "$STEPS"
	say "LOADER status ---- end ----"
	exit 0
	;;

bide-rm)
	name=${1:-tzwdt-state.txt}
	case $name in
	"" | *[!A-Za-z0-9._-]* | .*) say "LOADER step VERDICT USAGE bide-rm [<name>]: give the name only (letters, digits, dot, minus, underscore)"; exit 1 ;;
	esac
	if [ -f "$D/$name" ]; then
		rm -f "$D/$name" && sync
		[ -f "$D/$name" ] && { say "LOADER step VERDICT FAILED bide-rm: could not delete $D/$name"; exit 1; }
		say "LOADER step VERDICT PASS bide-rm ($D/$name deleted)"
	else
		say "LOADER step VERDICT PASS bide-rm ($D/$name does not exist)"
	fi
	exit 0
	;;

clean)
	keep=
	[ -f "$CUR" ] && keep=$(cat "$CUR")
	for f in "$D"/handoff-loader.r[0-9]*; do
		[ -f "$f" ] || continue
		[ "$f" = "$keep" ] && continue
		rm -f "$f" && say "LOADER clean removed $f"
	done
	say "LOADER step VERDICT PASS clean (kept: ${keep:-none})"
	exit 0
	;;
esac

load_bin || exit 1
say "LOADER step $step $(now) boot=$BOOT bin=$BIN cksum=$BSUM force=$force"

case $step in
dry | dry-mmucycle)
	# dry: rehearsal of irqoff..ttbr. dry-mmucycle: rehearsal of mmucycle. They are recorded apart, so a
	# refused mmucycle rehearsal still leaves the prerequisite of the irqoff..ttbr steps (info dry) met.
	if [ "$step" = dry ]; then
		need="info"
		set -- "irqoff 0 10" "irqoff 1 10" "rally 10" "cache 0" "cache 1" "flush 0 --clean-only" "flush 0" "flush 1" "ttbr 0" "ttbr 1"
	else
		need="info mmucycle1"
		set -- "mmucycle --stage 2" "mmucycle --stage 3" "mmucycle --stage 4" "mmucycle --stage 5" "mmucycle --stage 5 --solo"
	fi
	if [ "$force" != yes ]; then
		for n in $need; do
			if ! passed "$n"; then
				say "LOADER step VERDICT NEED $step: no rc=0 record of the prerequisite step $n for this executable ($BSUM) (a last argument force skips this)"
				exit 1
			fi
		done
	fi
	n=0
	for c in "$@"; do
		n=$((n + 1))
		run_retry "${step}.$n" --dry $c
		if [ "$RC" != 0 ]; then
			explain "$RC" "${step}.$n(--dry $c)"
			exit 1
		fi
	done
	print -r - "LOADER step end name=$step rc=0 bin=$BSUM boot=$BOOT t=$(now)" >> "$STEPS"
	sync
	say "LOADER step VERDICT PASS $step ($n commands)"
	exit 0
	;;

handoff-check | handoff-dry | handoff)
	BLOB=$D/payload.blob
	OUT1=$D/handoff.out
	want=${1:-}
	pm=${2:-}
	pk=${3:-}
	# From the fourth argument on: wait mode, the state file (bide:<name>) and the minimum time left (left:<seconds>) for blobs that pet TrustZone and kernel boot bundles, force
	pmode=wfe
	bide=
	left=
	extra_bad=
	i=0
	for a in "$@"; do
		i=$((i + 1))
		[ $i -le 3 ] && continue
		case $a in
		wfe | poll) pmode=$a ;;
		force) ;;
		bide: | left:) extra_bad=$a ;;
		bide:*) bide=${a#bide:} ;;
		left:*) left=${a#left:} ;;
		*) extra_bad=$a ;;
		esac
	done
	case $bide in
	*[!A-Za-z0-9._-]* | .*) extra_bad="bide:$bide" ;;
	esac
	case $left in
	*[!0-9]*) extra_bad="left:$left" ;;
	esac
	[ -n "$left" ] && [ -z "$bide" ] && extra_bad="left:$left(without bide:<name>)"
	[ -n "$extra_bad" ] && pmode=
	case $want in
	*:*) ;;
	*) want= ;;
	esac
	case $pm in
	"" | force | *[!0-9a-fA-FxX]*) pm= ;;
	esac
	case $pk in
	"" | force | wfe | poll | *[!0-9a-fA-FxX]*) pk= ;;
	esac
	case $pmode in
	wfe | poll) ;;
	*) pmode= ;;
	esac
	if [ -z "$want" ] || [ -z "$pm" ] || [ -z "$pk" ] || [ -z "$pmode" ]; then
		say "LOADER step VERDICT USAGE $step <blob cksum sum:size> <pmem-base hex> <park-base hex> [wfe|poll] [bide:<state file name>] [left:<seconds>] [force]${extra_bad:+ (argument not accepted: $extra_bad)}. push-blob.sh prints the cksum, this boot's 'pmem-object reserve bb2droid_trace 80000' the pmem-base and 'pmem-object reserve bb2droid_park 1000' the park-base"
		exit 1
	fi
	if [ ! -f "$BLOB" ]; then
		say "LOADER step VERDICT NO-BLOB $BLOB does not exist. Run push-blob.sh on the host first"
		exit 1
	fi
	TZARGS=
	if [ -n "$bide" ]; then
		if [ ! -f "$D/$bide" ]; then
			say "LOADER step VERDICT NO-BIDE-STATE $D/$bide does not exist. Run 'tzwdt-state export $D/$bide 16' first. Nothing was run"
			exit 1
		fi
		TZARGS="--tzwdt-state $D/$bide"
		[ -n "$left" ] && TZARGS="$TZARGS --min-left-s $left"
	fi
	have=$(sum_of "$BLOB")
	if [ "$have" != "$want" ]; then
		say "LOADER step VERDICT BLOB-MISMATCH the blob on the phone is $have, the argument is $want. Run push-blob.sh again. Nothing was run"
		exit 1
	fi
	case $step in
	handoff-check) need="mmucycle1" ;;
	handoff-dry) need="mmucycle5 handoff-check" ;;
	*) need="mmucycle5 handoff-dry" ;;
	esac
	if [ "$force" != yes ]; then
		for n in $need; do
			if ! passed "$n"; then
				say "LOADER step VERDICT NEED $step: no rc=0 record of the prerequisite step $n for this executable ($BSUM) (a last argument force skips this)"
				exit 1
			fi
		done
	fi
	# force does not skip this check: a real run happens only after a rehearsal passed in the same boot with the same files.
	if [ "$step" = handoff ]; then
		if ! awk -v b="bin=$BSUM" -v o="boot=$BOOT" -v l="blob=$want" -v p="pmem=$pm" -v k="park=$pk" -v m="mode=$pmode" '$1 == "LOADER" && $2 == "step" && $3 == "handoff-dry-ok" && $4 == b && $5 == o && $6 == l && $7 == p && $8 == k && $9 == m { f = 1 } END { exit f ? 0 : 1 }' "$STEPS"; then
			say "LOADER step VERDICT NEED handoff: no record that handoff-dry passed in this boot ($BOOT) with the same executable, blob ($want), pmem-base ($pm), park-base ($pk) and wait mode ($pmode). Run handoff-dry first (force does not skip this condition)"
			exit 1
		fi
	fi
	# If this boot has a record that CPU1 did not come back from the park path, run nothing more (that core is outside QNX).
	if awk -v o="boot=$BOOT" '$1 == "LOADER" && $2 == "step" && $3 == "cpu1-lost" && $4 == o { f = 1 } END { exit f ? 0 : 1 }' "$STEPS" 2>/dev/null; then
		say "LOADER step VERDICT CPU1-LOST $step: this boot ($BOOT) has an HANDOFF-CPU1-LOST record. CPU1 is still outside QNX (in the park stub), so nothing was run. Hold the power key for 15 seconds to reboot"
		exit 1
	fi
	if [ "$step" != handoff ]; then
		mode=--check
		[ "$step" = handoff-dry ] && mode=--dry
		run_retry "$step" $mode handoff --blob "$BLOB" --pmem-base "$pm" --park-base "$pk" --park "$pmode" $TZARGS
		if [ "$RC" = 0 ] && [ "$step" = handoff-dry ]; then
			print -r - "LOADER step handoff-dry-ok bin=$BSUM boot=$BOOT blob=$want pmem=$pm park=$pk mode=$pmode t=$(now)" >> "$STEPS"
			sync
		fi
		explain "$RC" "$step"
		v=$(awk '/^LOADER RESULT/ { v = $0 } END { print v }' "$LOG" 2>/dev/null)
		case $v in
		*HANDOFF-CPU1-LOST*)
			print -r - "LOADER step cpu1-lost boot=$BOOT bin=$BSUM park=$pk mode=$pmode t=$(now)" >> "$STEPS"
			sync
			say "LOADER step NOTE HANDOFF-CPU1-LOST: CPU1 did not come back from the park stub. That core is outside QNX with interrupts masked, so the phone may soon slow down or hang. Run nothing more; hold the power key for 15 seconds to reboot, then read the park page with 'pmem-object read pa:$pk:1000 200 40'"
			;;
		*HANDOFF-ABORTED-CPU1-NOT-IN-STUB*)
			say "LOADER step NOTE HANDOFF-ABORTED-CPU1-NOT-IN-STUB: CPU1's marker did not appear in the park page in time, so CPU0 restored the table and backed out before COMMIT. CPU1 is back in QNX too (the 't1 state=' line above says DONE or BADTT). Had it not come back, the verdict would be HANDOFF-CPU1-LOST"
			;;
		*REFUSED-TZ-LEFT*)
			say "LOADER step NOTE REFUSED-TZ-LEFT: less time than the minimum is left until the next stock pet (or it has passed). Nothing was masked. For a rehearsal or check run it again with left:0; for a real run wait for the next KICK with 'tzwdt-state watch 5 600', export at once and start within a minute"
			;;
		*REFUSED-TZ-COUNTER*)
			say "LOADER step NOTE REFUSED-TZ-COUNTER: bide's counter differs from the state file or could not be read (a stock pet happened after the export, or bide changed). Nothing was masked. Run 'tzwdt-state export' again, then this step"
			;;
		*REFUSED-TZ-NO-STATE*)
			say "LOADER step NOTE REFUSED-TZ-NO-STATE: this blob pets TrustZone. Add the argument bide:<state file name>"
			;;
		*HANDOFF-CPU1-LATE*)
			say "LOADER step NOTE HANDOFF-CPU1-LATE: CPU1 came back from the stub, but later than CPU0's wait cap. Both cores are back in QNX. Keep the values of the 'came back LATE' and 'cpu1 stub:' lines above (the cap needs raising). It may be run again in this boot"
			;;
		esac
		[ "$RC" = 0 ]
		exit $?
	fi
	# The real run. handoff-loader does not come back and SSH dies at that moment. So it is detached from the
	# SSH connection (HUP ignored, standard streams to files), starts after DELAY seconds, and this
	# script ends at once.
	DELAY=5
	print -r - "LOADER step begin name=handoff bin=$BSUM boot=$BOOT t=$(now) args=handoff --blob $BLOB --pmem-base $pm --park-base $pk --park $pmode $TZARGS blob=$want delay=$DELAY" >> "$STEPS"
	rm -f "$OUT1"
	sync
	sync
	(
		trap "" HUP INT TERM
		/usr/bin/sleep $DELAY
		exec "$BIN" -l "$LOG" handoff --blob "$BLOB" --pmem-base "$pm" --park-base "$pk" --park "$pmode" $TZARGS
	) > "$OUT1" 2>&1 < /dev/null &
	say "LOADER step VERDICT LAUNCHED handoff: '$BIN -l $LOG handoff --blob $BLOB --pmem-base $pm --park-base $pk --park $pmode${TZARGS:+ $TZARGS}' starts in ${DELAY} s (pid $!). Output: $OUT1. Once it starts the phone does not return to QNX. If it resets (a blob that boots no kernel: after one to two minutes), read the trace with 'sh -s handoff-after' and pmem-object. If it ended within 5 seconds with a refusal or failure the phone is still up: 'sh -s handoff-after' shows why"
	exit 0
	;;

raw)
	if [ "$force" = yes ]; then
		say "LOADER step VERDICT USAGE raw takes no force (it has no prerequisite check)"
		exit 1
	fi
	if [ $# = 0 ]; then
		say "LOADER step VERDICT USAGE raw <handoff-loader arguments...>"
		exit 1
	fi
	run_one "raw" "$@"
	explain "$RC" "raw($*)"
	[ "$RC" = 0 ]
	exit $?
	;;

*)
	if ! step_def "$step"; then
		say "LOADER step VERDICT USAGE unknown step '$step'. 'sh -s list' prints the names"
		exit 1
	fi
	if [ "$force" != yes ]; then
		for n in $NEED; do
			if ! passed "$n"; then
				say "LOADER step VERDICT NEED $step: no rc=0 record of the prerequisite step $n for this executable ($BSUM) (a last argument force skips this)"
				exit 1
			fi
		done
	fi
	run_retry "$step" $ARGS
	explain "$RC" "$step"
	[ "$RC" = 0 ]
	exit $?
	;;
esac
}

main "$@" < /dev/null
