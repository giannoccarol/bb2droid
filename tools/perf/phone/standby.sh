# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# What each part of q20_standby= saves with the screen off. For a kernel with CONFIG_Q20_STANDBY (the
# release kernel since 0.3.12) started with q20_screenoff=on, q20_cpufreq=idle and any q20_standby=
# but off (or there is no /proc/q20_standby); the parts are then switched off and on by hand there,
# so one start of the phone is enough. At the end the parts that were on are on again.
#
# The current drawn drifts with what Android does, so the phases alternate: base, a part, base, the
# next part, ..., base. A part is compared with the bases on both sides of it (perf.py). The gauge
# counts charge in steps of 0.5 mAh: phases of 300 s give about 6 mA of rounding, which is why they are
# not shorter by default. A cable in the phone makes the gauge read the charger, so it must be out.
#   PERF_SB_MODE=start      leave the measurement running on the phone and return at once. It waits up
#                           to PERF_SB_WAIT seconds (180) for USB to go offline and stops when it does
#                           not, turns the screen off, runs the phases and puts everything back.
#   PERF_SB_MODE=collect    print what it recorded (and whether it is still running)
#   PERF_SB_MODE=now        the state of the parts and of the clocks now
# PERF_SB_PARTS (default "panel mmfab touch l2 volt all wifi"): the phases, in order. all: the parts that
# were on before the measurement together (none was: every part of the kernel); wifi: Wi-Fi switched off, no part of the kernel. PERF_SB_SECONDS (300): one phase;
# PERF_SB_SETTLE (20): the wait after each change, not counted.
# Its files are in /data/local/tmp/bb2droid-perf; "battery PERF_BATT_MODE=clean" removes them.

PERF_SB_MODE=${PERF_SB_MODE:-now}
PERF_SB_PARTS=${PERF_SB_PARTS:-panel mmfab touch l2 volt all wifi}
PERF_SB_SECONDS=${PERF_SB_SECONDS:-300}
PERF_SB_SETTLE=${PERF_SB_SETTLE:-20}
PERF_SB_INTERVAL=${PERF_SB_INTERVAL:-30}
PERF_SB_WAIT=${PERF_SB_WAIT:-180}
SB_KERNEL="panel mmfab touch l2 volt"
SF=$PERF_DIR/standby.txt
SP=$PERF_DIR/standby.pid
SN=$R/proc/q20_standby

sb_running() { [ -r "$SP" ] && kill -0 "$(cat "$SP")" 2>/dev/null; }

# One part of the kernel on or off; a refused command is recorded, the phase then shows it as awake.
sb_set() { echo "$1=$2" 2>/dev/null > "$SN" || emit sb_refused part="$1" to="$2"; }

# The parts that are on now, as the kernel lists them ("panel  on, awake; ...").
sb_are_on() {
	so_l=
	while IFS= read -r so_line; do
		for so_p in $SB_KERNEL; do
			case $so_line in "$so_p "*" on, "*) so_l="$so_l $so_p" ;; esac
		done
	done < "$SN"
	echo "${so_l# }"
}

sb_all_off() { for so_p in $SB_KERNEL; do sb_set "$so_p" off; done; }

# The gauge is read every 60 s while the screen is off: ask for a reading now.
sb_poll() { [ -w "$R/proc/q20_batt" ] && echo poll 2>/dev/null > "$R/proc/q20_batt"; nap 1; }

sb_sample() {
	b=$(batt_dir) || { emit note text=no_battery_node; return 0; }
	sb_poll
	emit sb phase="$1" n="$2" t="$(up)" uv="$(sp "$(rd "$b/voltage_now")")" \
		ua_avg="$(sp "$(rd "$b/current_avg")")" uah="$(sp "$(rd "$b/charge_counter")")" \
		usb="$(sp "$(usb_online)")"
}

# Whether each part really rests ("rested"), from the kernel's own report.
sb_state() {
	while IFS= read -r ss_l; do
		case $ss_l in
		"panel "* | "mmfab "* | "touch "* | "l2 "* | "volt "*)
			case $ss_l in *", rested;"*) ss_v=rested ;; *) ss_v=awake ;; esac
			emit sb_part phase="$1" n="$2" part="${ss_l%% *}" state="$ss_v" ;;
		"mmfab: "*) ss_v=${ss_l#*RPM said }; emit sb_fabric phase="$1" n="$2" khz="$(sp "${ss_v%% *}")" ;;
		esac
	done < "$SN"
	ss_l=$(rd "$R/proc/q20_screenoff")
	case $ss_l in *blanked*) ss_v=off ;; *) ss_v=on ;; esac
	emit sb_screen phase="$1" n="$2" screen="$ss_v"
}

# The clocks and bus votes once per run, for the parts nobody has looked at yet.
sb_dump() {
	for sd_f in q20_clk q20_cpufreq q20_idle; do
		[ -r "$R/proc/$sd_f" ] || continue
		while IFS= read -r sd_l; do
			[ -n "$sd_l" ] && emit sb_text file="$sd_f" line="$(sp "$sd_l")"
		done < "$R/proc/$sd_f"
	done
}

sb_phase() {
	nap "$PERF_SB_SETTLE"
	sb_sample "$1" "$2"
	sb_state "$1" "$2"
	sh_t=0
	while [ "$sh_t" -lt "$PERF_SB_SECONDS" ]; do
		nap "$PERF_SB_INTERVAL"
		sh_t=$((sh_t + PERF_SB_INTERVAL))
		sb_sample "$1" "$2"
	done
}

sb_run() {
	emit sb_run state=waiting t="$(up)"
	w=0
	while [ "$(usb_online)" = 1 ]; do
		[ "$w" -ge "$PERF_SB_WAIT" ] && { emit sb_run state=usb_still_online t="$(up)"; return 1; }
		nap 2
		w=$((w + 2))
	done
	input keyevent KEYCODE_SLEEP </dev/null 2>/dev/null
	nap 5
	perf_env standby
	emit env key=standby.seconds value="$(sp "$PERF_SB_SECONDS")"
	wifi=$(cmd settings get global wifi_on 2>/dev/null </dev/null)
	emit env key=standby.wifi value="$(sp "${wifi:-unknown}")"
	sb_was=$(sb_are_on)
	sb_all=${sb_was:-$SB_KERNEL}
	for p in $sb_all; do emit sb_all part="$p"; done
	sb_all_off
	sb_dump
	emit sb_run state=running t="$(up)"
	n=0
	sb_phase base "$n"
	for part in $PERF_SB_PARTS; do
		n=$((n + 1))
		case $part in
		all) for p in $sb_all; do sb_set "$p" on; done ;;
		wifi)
			case $wifi in 0 | null | "") emit note text=wifi_was_off_phase_skipped; n=$((n - 1)); continue ;; esac
			svc wifi disable </dev/null > /dev/null 2>&1 ;;
		*) sb_set "$part" on ;;
		esac
		sb_phase "$part" "$n"
		if [ "$part" = wifi ]; then svc wifi enable </dev/null > /dev/null 2>&1; else sb_all_off; fi
		n=$((n + 1))
		sb_phase base "$n"
	done
	for p in $sb_was; do sb_set "$p" on; done
	input keyevent KEYCODE_WAKEUP </dev/null 2>/dev/null
	emit sb_run state=done t="$(up)"
}

case $PERF_SB_MODE in
now | start)
	if [ ! -w "$SN" ]; then
		emit note text=no_proc_q20_standby_this_is_not_the_test_kernel
		exit 1
	fi
	;;
esac
for p in $PERF_SB_PARTS; do
	case " $SB_KERNEL all wifi " in *" $p "*) ;; *) emit note text=unknown_part_"$(sp "$p")"; exit 1 ;; esac
done
case $PERF_SB_MODE in
now)
	perf_env standby
	sb_state now 0
	sb_dump
	;;
start)
	if sb_running; then
		emit sb_run state=already_running
		exit 0
	fi
	rm -f "$SP" "$SF"
	# serial-cmd.sh deletes the script it ran as soon as it returns, so the measurement gets a copy.
	cp "$0" "$PERF_DIR/standby-run.sh" || { emit note text=copy_failed; exit 1; }
	if command -v setsid > /dev/null 2>&1; then
		PERF_SB_MODE=run setsid nohup sh "$PERF_DIR/standby-run.sh" > /dev/null 2>&1 < /dev/null &
	else
		PERF_SB_MODE=run nohup sh "$PERF_DIR/standby-run.sh" > /dev/null 2>&1 < /dev/null &
	fi
	# the copy writes its own number: setsid may fork, and $! is then a process that has ended
	k=0
	while [ ! -s "$SP" ] && [ "$k" -lt 5 ]; do nap 1; k=$((k + 1)); done
	k=0
	for p in $PERF_SB_PARTS; do k=$((k + 1)); done
	emit sb_run state=started minutes="$(((2 * k + 1) * (PERF_SB_SECONDS + PERF_SB_SETTLE) / 60))" \
		wait_unplug="$PERF_SB_WAIT"
	;;
run)
	trap '' HUP
	echo $$ > "$SP"
	sb_run >> "$SF" 2>/dev/null
	rm -f "$SP" "$PERF_DIR/standby-run.sh"
	;;
collect)
	if [ -r "$SF" ]; then grep '^PERF ' "$SF"; else emit note text=nothing_recorded; fi
	if sb_running; then emit sb_run state=still_running; fi
	;;
*)
	emit note text=unknown_mode
	;;
esac
