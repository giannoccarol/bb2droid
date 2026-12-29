# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# Battery drain from the power supply nodes of the kernel's battery driver (capacity, voltage,
# current now and averaged, remaining charge, status, temperature) and whether USB is online.
# The development root shell runs over USB, and USB charges the phone, so a drain measurement
# runs detached from the shell while the cable is out:
#   PERF_BATT_MODE=start    leave a sampler running on the phone and return at once. It waits up to
#                           PERF_BATT_WAIT seconds (default 180) for USB to go offline, then turns
#                           the screen off (PERF_BATT_SCREEN=off, the default; keep leaves it),
#                           samples every PERF_BATT_INTERVAL seconds (default 10) for PERF_BATT_SECONDS
#                           (default 600), turns the screen back on and stops. Unplug the cable after
#                           it has started; plug it in again when the time is over.
#   PERF_BATT_MODE=collect  print what the sampler recorded (and whether it is still running)
#   PERF_BATT_MODE=now      one sample now
#   PERF_BATT_MODE=clean    remove the folder the sampler writes to
# The sampler also records the CPU state, the busiest processes and the temperatures at both ends
# of the window. Its files are in /data/local/tmp/bb2droid-perf.

PERF_BATT_MODE=${PERF_BATT_MODE:-now}
PERF_BATT_SECONDS=${PERF_BATT_SECONDS:-600}
PERF_BATT_INTERVAL=${PERF_BATT_INTERVAL:-10}
PERF_BATT_WAIT=${PERF_BATT_WAIT:-180}
PERF_BATT_SCREEN=${PERF_BATT_SCREEN:-off}
BF=$PERF_DIR/battery.txt
BP=$PERF_DIR/battery.pid

batt_sample() {
	b=$(batt_dir) || { emit note text=no_battery_node; return 0; }
	emit batt t="$(up)" cap="$(sp "$(rd "$b/capacity")")" uv="$(sp "$(rd "$b/voltage_now")")" \
		ua="$(sp "$(rd "$b/current_now")")" ua_avg="$(sp "$(rd "$b/current_avg")")" \
		uah="$(sp "$(rd "$b/charge_counter")")" full_uah="$(sp "$(rd "$b/charge_full")")" \
		status="$(sp "$(rd "$b/status")")" temp="$(sp "$(rd "$b/temp")")" usb="$(sp "$(usb_online)")"
}

batt_running() { [ -r "$BP" ] && kill -0 "$(cat "$BP")" 2>/dev/null; }

batt_sampler() {
	emit batt_state state=waiting t="$(up)"
	w=0
	u=$(usb_online)
	while [ "$u" = 1 ] && [ "$w" -lt "$PERF_BATT_WAIT" ]; do
		nap 2
		w=$((w + 2))
		u=$(usb_online)
	done
	case $u in
	1) emit batt_state state=usb_still_online t="$(up)" ;;
	"") emit batt_state state=usb_unknown t="$(up)" ;;
	esac
	nap 5
	if [ "$PERF_BATT_SCREEN" = off ]; then
		input keyevent KEYCODE_SLEEP </dev/null 2>/dev/null
		nap 3
	fi
	perf_env battery
	emit env key=battery.screen value="$(sp "$PERF_BATT_SCREEN")"
	emit env key=battery.seconds value="$(sp "$PERF_BATT_SECONDS")"
	procs_snap start "$PERF_TMP/bprocs.start"
	cpu_snap start
	thermal_snap start
	emit batt_state state=running t="$(up)"
	n=$((PERF_BATT_SECONDS / PERF_BATT_INTERVAL))
	i=0
	batt_sample
	while [ "$i" -lt "$n" ]; do
		nap "$PERF_BATT_INTERVAL"
		batt_sample
		i=$((i + 1))
	done
	cpu_snap end
	thermal_snap end
	procs_snap end "$PERF_TMP/bprocs.end"
	procs_top "$PERF_TMP/bprocs.start" "$PERF_TMP/bprocs.end" 10
	rm -f "$PERF_TMP/bprocs.start" "$PERF_TMP/bprocs.end"
	[ "$PERF_BATT_SCREEN" = off ] && input keyevent KEYCODE_WAKEUP </dev/null 2>/dev/null
	emit batt_state state=done t="$(up)"
}

case $PERF_BATT_MODE in
now)
	perf_env battery
	batt_sample
	thermal_snap now
	;;
start)
	if batt_running; then
		emit batt_state state=already_running
		exit 0
	fi
	rm -f "$BP" "$BF"
	# serial-cmd.sh deletes the script it ran as soon as it returns, so the sampler gets a copy.
	cp "$0" "$PERF_DIR/battery-run.sh" || { emit note text=copy_failed; exit 1; }
	if command -v setsid > /dev/null 2>&1; then
		PERF_BATT_MODE=sample setsid nohup sh "$PERF_DIR/battery-run.sh" > /dev/null 2>&1 < /dev/null &
	else
		PERF_BATT_MODE=sample nohup sh "$PERF_DIR/battery-run.sh" > /dev/null 2>&1 < /dev/null &
	fi
	# the copy writes its own number: setsid may fork, and $! is then a process that has ended
	k=0
	while [ ! -s "$BP" ] && [ "$k" -lt 5 ]; do nap 1; k=$((k + 1)); done
	emit batt_state state=started seconds="$PERF_BATT_SECONDS" interval="$PERF_BATT_INTERVAL" \
		wait_unplug="$PERF_BATT_WAIT" screen="$(sp "$PERF_BATT_SCREEN")"
	;;
sample)
	trap '' HUP
	echo $$ > "$BP"
	batt_sampler >> "$BF" 2>/dev/null
	rm -f "$BP" "$PERF_DIR/battery-run.sh"
	;;
collect)
	if [ -r "$BF" ]; then grep '^PERF ' "$BF"; else emit note text=nothing_recorded; fi
	if batt_running; then emit batt_state state=still_running; fi
	;;
clean)
	if batt_running; then kill "$(cat "$BP")" 2>/dev/null; fi
	rm -rf "$PERF_DIR"
	emit note text=cleaned
	;;
*)
	emit note text=unknown_mode
	;;
esac
