# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# The GPU's core clock rates in one boot: for each rate, "rate <MHz>" is written to /proc/q20_gpu
# (the test kernel's CONFIG_Q20_GPU_RATE, kernel patches 0146 and 0147), the file is read back, and
# two gestures are drawn and timed with gfxinfo:
#   shade   the notification shade pulled down and pushed up (com.android.systemui)
#   drawer  the launcher's app list opened by a swipe and closed with HOME; with Mora 10, whose apps lie on
#           pages, one page to the side and back (PERF_GPU_LAUNCHER)
# At each rate: kgsl's busy time during the gestures, the SoC temperatures of /proc/q20_batt, and the number of
# kernel log lines that speak of a kgsl fault. The sweep stops at the first rate the kernel
# refuses, the first such log line, or a temperature at or above the limit; the clock then goes
# back to PERF_GPU_BASE, as it does at the end and when the script is stopped by a signal.
# A kernel without the switch gives "gpusweep status=unsupported" and nothing is written.
#
# What it writes: "rate <MHz>" to /proc/q20_gpu, and "reset" to gfxinfo. With PERF_GPU_KEEP also the
# property persist.vendor.q20.gpu_mhz. Nothing else.
# Settings:
#   PERF_GPU_RATES   rates to try, in this order (default "192 200 228 266 320 400")
#   PERF_GPU_BASE    rate to return to (default 192)
#   PERF_GPU_TEMP_C  stop at this SoC temperature (default 75: where the kernel's thermal policy
#                    calls the SoC "warm"; 10 less when its TSENS readings are estimates, as the
#                    kernel does)
#   PERF_GPU_SHADE   shade pulls per rate (default 8)
#   PERF_GPU_DRAWER  app list openings per rate (default 6)
#   PERF_GPU_LAUNCHER  package of the launcher (default com.android.launcher3)
#   PERF_GPU_PAUSE   seconds after each swipe (default 1)
#   PERF_GPU_SETTLE  seconds after a rate change before drawing (default 2)
#   PERF_GPU_KEEP    a rate to keep across boots (default none). When the sweep drew at that rate
#                    without a fault line and without reaching the temperature limit, the script
#                    ends with "setprop persist.vendor.q20.gpu_mhz <MHz>": the dev flavour's helper
#                    (q20-boot.sh gpu-rate) then writes the rate now and after every boot, and drops
#                    the request when the phone does not run two minutes at it. Without the
#                    setting the "gpukeep" line names the property, to set by hand.

PERF_GPU_RATES=${PERF_GPU_RATES:-192 200 228 266 320 400}
PERF_GPU_BASE=${PERF_GPU_BASE:-192}
PERF_GPU_TEMP_C=${PERF_GPU_TEMP_C:-75}
PERF_GPU_SHADE=${PERF_GPU_SHADE:-8}
PERF_GPU_DRAWER=${PERF_GPU_DRAWER:-6}
PERF_GPU_LAUNCHER=${PERF_GPU_LAUNCHER:-com.android.launcher3}
PERF_GPU_PAUSE=${PERF_GPU_PAUSE:-1}
PERF_GPU_SETTLE=${PERF_GPU_SETTLE:-2}
PERF_GPU_KEEP=${PERF_GPU_KEEP:-}
G=$R/proc/q20_gpu
B=$R/proc/q20_batt
K=$R/sys/class/kgsl/kgsl-3d0

# The value of key= in a line of words, empty without it.
gr_field() {
	gf_v=
	for gf_w in $2; do
		case $gf_w in "$1"=*) gf_v=${gf_w#*=} ;; esac
	done
	printf '%s' "$gf_v"
}

# The "switch:", "bus:" and "steps:" lines of /proc/q20_gpu into GR_*.
gr_read() {
	GR_SW=
	GR_BUS=
	GR_STATE=
	while IFS= read -r gr_l; do
		case $gr_l in
		"switch: "*) GR_SW=${gr_l%% last: *} ;;
		"bus: "*) GR_BUS=${gr_l%%" ("*} ;;
		"steps: "*) GR_STATE=$gr_l ;;
		esac
	done < "$G"
	GR_HZ=$(gr_field hz "$GR_SW")
	GR_BANK=$(gr_field bank "$GR_SW")
	GR_LAST_MHZ=$(gr_field last_mhz "$GR_SW")
	GR_LAST_RC=$(gr_field last_rc "$GR_SW")
}

# Write one rate and say what the kernel made of it. Status 0 when it runs at that rate.
gr_set() {
	gs_rc=0
	echo "rate $1" > "$G" 2>/dev/null || gs_rc=$?
	gr_read
	gs_mhz=0
	case $GR_HZ in "" | *[!0-9]*) ;; *) gs_mhz=$((GR_HZ / 1000000)) ;; esac
	gs_st=refused
	[ "$gs_rc" = 0 ] && [ "$GR_LAST_MHZ" = "$1" ] && [ "$GR_LAST_RC" = 0 ] && [ "$gs_mhz" = "$1" ] && gs_st=ok
	emit gpurate mhz="$1" phase="$2" status="$gs_st" write_rc="$gs_rc" hz="$(sp "$GR_HZ")" bank="$(sp "$GR_BANK")" \
		last_rc="$(sp "$GR_LAST_RC")" done="$(sp "$(gr_field done "$GR_SW")")" \
		refused="$(sp "$(gr_field refused "$GR_SW")")" failed="$(sp "$(gr_field failed "$GR_SW")")" \
		stock_khz="$(sp "$(gr_field stock_khz "$GR_BUS")")" fabric_khz="$(sp "$(gr_field fabric_khz "$GR_BUS")")"
	[ "$gs_st" = ok ]
}

# Kernel log lines that speak of a GPU fault, counted. No line is printed.
gr_faults() {
	dmesg 2>/dev/null </dev/null |
	grep -c -E 'kgsl.*([Ff]ault|[Hh]ang|[Tt]imeout|[Rr]ecover|[Ff]ailed|snapshot|postmortem)|q20: gpu: rate:.*FAILED'
}

# gfxinfo of one package after a gesture.
gr_gfx() {
	dumpsys gfxinfo "$3" 2>/dev/null </dev/null |
	grep -E '^(Total frames rendered|Janky frames|50th percentile|90th percentile|50th gpu percentile|90th gpu percentile):' |
	while IFS= read -r gg_l; do
		gg_k=${gg_l%%:*}
		gg_v=${gg_l#*: }
		# shellcheck disable=SC2086
		set -- "$1" "$2" $gg_v
		emit gpugfx mhz="$1" gesture="$2" key="$(sp "$gg_k")" value="$(sp "$3")"
		case $gg_k in
		"Janky frames")
			gg_p=${4:-}
			gg_p=${gg_p#\(}
			gg_p=${gg_p%\)}
			[ -n "$gg_p" ] && emit gpugfx mhz="$1" gesture="$2" key=Janky_pct value="$(sp "${gg_p%\%}")"
			;;
		esac
	done
}

# kgsl's busy time in its last window of about a second: "busy total" in microseconds. Read while
# a gesture still draws (right after a swipe), not after the pause that follows it.
gr_busy() {
	if [ -r "$K/gpubusy" ]; then
		read -r gb_on gb_all gb_rest < "$K/gpubusy"
		emit gpubusy mhz="$1" gesture="$2" busy_us="$(sp "$gb_on")" total_us="$(sp "$gb_all")"
	fi
}

# The TSENS lines of /proc/q20_batt. Sets GR_HOT=1 at or above the limit, or when the kernel's own
# thermal level of the SoC is no longer "normal".
gr_temps() {
	GR_HOT=0
	gt_lim=$PERF_GPU_TEMP_C
	gt_max=
	[ -r "$B" ] || { emit note text=no_q20_batt; return 0; }
	while IFS= read -r gt_l; do
		case $gt_l in
		"tsens: "*)
			case $gt_l in *ESTIMATE*) gt_lim=$((PERF_GPU_TEMP_C - 10)) ;; esac
			;;
		tsens[0-9]:*)
			case $gt_l in *INVALID*) continue ;; esac
			gt_n=${gt_l%%:*}
			gt_c=
			for gt_w in $gt_l; do
				case $gt_w in *[0-9]C) gt_c=${gt_w%C} ;; esac
			done
			[ -n "$gt_c" ] || continue
			emit gputemp mhz="$1" sensor="$(sp "$gt_n")" c="$(sp "$gt_c")"
			gt_i=${gt_c%%.*}
			case $gt_i in "" | *[!0-9-]*) continue ;; esac
			if [ -z "$gt_max" ] || [ "$gt_i" -gt "$gt_max" ]; then gt_max=$gt_i; fi
			;;
		"thermal: "*)
			gt_s=$(gr_field soc "$gt_l")
			emit gputemp mhz="$1" sensor=level c="$(sp "$gt_s")"
			case $gt_s in normal | "") ;; *) GR_HOT=1 ;; esac
			;;
		esac
	done < "$B"
	[ -n "$gt_max" ] && [ "$gt_max" -ge "$gt_lim" ] && GR_HOT=1
	emit gputemp mhz="$1" sensor=max c="$(sp "${gt_max:-unknown}")" limit="$gt_lim" hot="$GR_HOT"
}

gr_shade() {
	dumpsys gfxinfo com.android.systemui reset </dev/null > /dev/null 2>&1
	gh_i=1
	while [ "$gh_i" -le "$PERF_GPU_SHADE" ]; do
		input swipe 360 5 360 600 200 </dev/null 2>/dev/null
		gr_busy "$1" shade
		nap "$PERF_GPU_PAUSE"
		input swipe 360 650 360 50 200 </dev/null 2>/dev/null
		nap "$PERF_GPU_PAUSE"
		gh_i=$((gh_i + 1))
	done
	gr_gfx "$1" shade com.android.systemui
}

gr_drawer() {
	home
	nap "$PERF_GPU_PAUSE"
	dumpsys gfxinfo "$PERF_GPU_LAUNCHER" reset </dev/null > /dev/null 2>&1
	gd_i=1
	while [ "$gd_i" -le "$PERF_GPU_DRAWER" ]; do
		case $PERF_GPU_LAUNCHER in
		*.mora10*)
			input swipe 620 360 100 360 200 </dev/null 2>/dev/null
			gr_busy "$1" drawer
			nap "$PERF_GPU_PAUSE"
			input swipe 100 360 620 360 200 </dev/null 2>/dev/null
			;;
		*)
			input swipe 360 600 360 150 200 </dev/null 2>/dev/null
			gr_busy "$1" drawer
			nap "$PERF_GPU_PAUSE"
			home
			;;
		esac
		nap "$PERF_GPU_PAUSE"
		gd_i=$((gd_i + 1))
	done
	gr_gfx "$1" drawer "$PERF_GPU_LAUNCHER"
}

GR_BACK=0
gr_back() {
	[ "$GR_BACK" = 1 ] && return 0
	GR_BACK=1
	gr_set "$PERF_GPU_BASE" back || emit note text=base_rate_not_restored
}

perf_env gpu-rates
GR_SW=
[ -r "$G" ] && gr_read
if [ -z "$GR_SW" ] || [ ! -w "$G" ]; then
	emit gpusweep status=unsupported reason=no_rate_switch_in_proc_q20_gpu
	exit 0
fi
case $GR_STATE in
*"register=ok"*) ;;
*) emit note text=kgsl_not_registered ;;
esac
emit gpusweep status=start hz="$(sp "$GR_HZ")" bank="$(sp "$GR_BANK")" rates="$(sp "$PERF_GPU_RATES")" \
	base="$PERF_GPU_BASE" limit_c="$PERF_GPU_TEMP_C"
screen_ready
home
gr_base_faults=$(gr_faults)
case $gr_base_faults in "" | *[!0-9]*) gr_base_faults=0 ;; esac
trap 'gr_back; exit 1' HUP INT TERM
gr_temps start
gr_reason=done
gr_last=none
gr_good=
if [ "$GR_HOT" = 1 ]; then
	gr_reason=temperature
else
	for gr_r in $PERF_GPU_RATES; do
		case $gr_r in "" | *[!0-9]*) gr_reason=bad_rate; break ;; esac
		if ! gr_set "$gr_r" set; then
			gr_reason=refused
			break
		fi
		gr_last=$gr_r
		nap "$PERF_GPU_SETTLE"
		gr_shade "$gr_r"
		gr_drawer "$gr_r"
		gr_temps "$gr_r"
		gr_f=$(gr_faults)
		case $gr_f in "" | *[!0-9]*) gr_f=0 ;; esac
		# the log is a ring: a count that went down starts again from there
		[ "$gr_f" -lt "$gr_base_faults" ] && gr_base_faults=$gr_f
		emit gpufault mhz="$gr_r" lines="$((gr_f - gr_base_faults))"
		if [ "$gr_f" -gt "$gr_base_faults" ]; then
			gr_reason=fault
			break
		fi
		if [ "$GR_HOT" = 1 ]; then
			gr_reason=temperature
			break
		fi
		gr_good="$gr_good $gr_r"
	done
fi
gr_back
trap - HUP INT TERM
emit gpusweep status=end reason="$gr_reason" last_mhz="$gr_last" back_mhz="$PERF_GPU_BASE" back_hz="$(sp "$GR_HZ")"
# Keeping a rate across boots is the helper's work: it writes the rate with its own guard.
gr_keep=off
if [ -n "$PERF_GPU_KEEP" ]; then
	case " $gr_good " in
	*" $PERF_GPU_KEEP "*)
		gr_keep=failed
		setprop persist.vendor.q20.gpu_mhz "$PERF_GPU_KEEP" </dev/null 2>/dev/null && gr_keep=asked
		;;
	*) gr_keep=not_drawn_clean ;;
	esac
fi
emit gpukeep status="$gr_keep" mhz="$(sp "${PERF_GPU_KEEP:-none}")" prop=persist.vendor.q20.gpu_mhz
home
