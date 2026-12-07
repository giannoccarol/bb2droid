# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# Cold and warm launch times of apps ("am start -W": TotalTime and WaitTime in ms, LaunchState).
#   cold  the app's process is stopped first (am force-stop); the page cache stays unless
#         PERF_DROP_CACHES=1, which also drops it, so that the code is read from the card again
#   warm  the app was started before and sent to the background with the Home key
# "home" stands for the launcher: it is measured from Settings in front.
# Settings:
#   PERF_APPS         packages, or home (default: Settings, the launcher, Calculator, Contacts,
#                     Clock). One that is not installed gives a "missing" record.
#   PERF_RUNS         launches per app and mode (default 5)
#   PERF_MODES        cold, warm or both (default "cold warm")
#   PERF_DROP_CACHES  1 = sync and drop the page cache before every cold launch (default 0)
#   PERF_SETTLE       seconds of rest before every launch (default 4)

PERF_APPS=${PERF_APPS:-com.android.settings home com.android.calculator2 com.android.contacts com.android.deskclock}
PERF_RUNS=${PERF_RUNS:-5}
PERF_MODES=${PERF_MODES:-cold warm}
PERF_DROP_CACHES=${PERF_DROP_CACHES:-0}
PERF_SETTLE=${PERF_SETTLE:-4}

perf_env launch
emit env key=launch.drop_caches value="$(sp "$PERF_DROP_CACHES")"
emit env key=launch.settle_s value="$(sp "$PERF_SETTLE")"
screen_ready
front=$(component com.android.settings)
cpu_snap start
thermal_snap start

for app in $PERF_APPS; do
	comp=$(component "$app")
	if [ "$app" = home ]; then name=home; else name=$(pkgname "$app"); fi
	if [ -z "$comp" ]; then
		emit launch app="$name" status=missing
		continue
	fi
	pkg=${comp%%/*}
	# How the app's code is compiled (speed, speed-profile, verify, ...): it decides much of a
	# cold launch. Recorded as a setting, so that a comparison shows when it changed.
	f=$(dumpsys package dexopt "$pkg" 2>/dev/null </dev/null | grep -m 1 -o 'status=[a-z-]*')
	emit env key=dexopt."$name" value="$(sp "${f#status=}")"
	for mode in $PERF_MODES; do
		case $mode in cold | warm) ;; *) emit note text=unknown_mode_"$(sp "$mode")"; continue ;; esac
		if [ "$mode" = warm ]; then
			# One launch that is not counted, so that the process exists.
			start_wait "$comp"
			home
			nap "$PERF_SETTLE"
		fi
		i=1
		while [ "$i" -le "$PERF_RUNS" ]; do
			if [ "$app" = home ] && [ -n "$front" ]; then
				start_wait "$front"
				nap 2
			fi
			if [ "$mode" = cold ]; then
				am force-stop "$pkg" </dev/null 2>/dev/null
				if [ "$PERF_DROP_CACHES" = 1 ]; then
					sync
					echo 3 > "$R/proc/sys/vm/drop_caches"
				fi
			fi
			nap "$PERF_SETTLE"
			t=$(up)
			start_wait "$comp"
			emit launch app="$name" mode="$mode" run="$i" t="$t" state="$L_STATE" total_ms="$L_TOTAL" \
				wait_ms="$L_WAIT" status="$L_STATUS"
			[ "$app" = home ] || home
			i=$((i + 1))
		done
	done
	home
	nap 1
done

cpu_snap end
thermal_snap end
