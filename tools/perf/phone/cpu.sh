# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# CPU over a window: busy and idle time per core (/proc/stat), time at each frequency and in each
# idle state when the kernel has a cpufreq or cpuidle driver, the processes that used the most CPU,
# load average and temperatures at both ends.
# Note: with the idle loop spinning (the kernel's CONFIG_Q20_NO_WFI without "hlt" on the command
# line) /proc/stat still counts idle time as idle; the core draws power all the same.
# Settings:
#   PERF_WINDOW   seconds (default 60)
#   PERF_TOP      how many processes to list (default 10)
#   PERF_SCREEN   keep (default) or off: screen off during the window, back on afterwards
#   PERF_Q20CLK   cpu = afterwards, read the Krait and L2 clock rates and core voltages through the
#                 kernel's /proc/q20_clk (echo cpu, then read). It maps and reads clock-control
#                 registers and programs the debug clock mux, which it puts back. Off by default.

PERF_WINDOW=${PERF_WINDOW:-60}
PERF_TOP=${PERF_TOP:-10}
PERF_SCREEN=${PERF_SCREEN:-keep}
PERF_Q20CLK=${PERF_Q20CLK:-0}

perf_env cpu
emit env key=cpu.window_s value="$(sp "$PERF_WINDOW")"
emit env key=cpu.screen value="$(sp "$PERF_SCREEN")"
if [ "$PERF_SCREEN" = off ]; then
	input keyevent KEYCODE_SLEEP </dev/null 2>/dev/null
	nap 3
fi
procs_snap start "$PERF_TMP/procs.start"
cpu_snap start
thermal_snap start
nap "$PERF_WINDOW"
cpu_snap end
thermal_snap end
procs_snap end "$PERF_TMP/procs.end"
procs_top "$PERF_TMP/procs.start" "$PERF_TMP/procs.end" "$PERF_TOP"
rm -f "$PERF_TMP/procs.start" "$PERF_TMP/procs.end"
[ "$PERF_SCREEN" = off ] && input keyevent KEYCODE_WAKEUP </dev/null 2>/dev/null

if [ "$PERF_Q20CLK" = cpu ] && [ -w "$R/proc/q20_clk" ]; then
	echo cpu > "$R/proc/q20_clk"
	cat "$R/proc/q20_clk" > "$PERF_TMP/q20clk" 2>/dev/null
	sed -n 's/^cpu \([a-z0-9]*\) *by the registers \([0-9]*\) kHz; measured \([^ ]*\) \([0-9]*\) Hz.*/\1 \2 \3 \4/p' \
		"$PERF_TMP/q20clk" | while read -r qc_c qc_reg qc_how qc_hz; do
		emit q20clk core="$(sp "$qc_c")" reg_khz="$qc_reg" measured="$(sp "$qc_how")" hz="$qc_hz"
	done
	sed -n 's/^cpu \([a-z0-9]*\) *SAW2 .* set to \([0-9]*\) uV, now \([0-9]*\) uV.*/\1 \2 \3/p' \
		"$PERF_TMP/q20clk" | while read -r qc_c qc_set qc_now; do
		emit q20volt core="$(sp "$qc_c")" set_uv="$qc_set" now_uv="$qc_now"
	done
	rm -f "$PERF_TMP/q20clk"
fi
