# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# Screen response while scrolling: an app is opened and its list is swiped up and down. Two
# sources are read afterwards:
#   flip_hist  the display driver's histogram of the gaps between two frames sent to the panel
#              (/sys/devices/platform/q20-fb/flip_hist, cleared before the swipes): how many
#              frames came 18 ms or more after the previous one, and the longest gap. It counts
#              every frame of every app.
#   gfxinfo    the app's own frame statistics (dumpsys gfxinfo; may stay at 0 frames on this
#              phone's graphics path, which is why flip_hist comes first)
# Settings:
#   PERF_UI_APP     package to scroll (default com.android.settings)
#   PERF_UI_SWIPES  swipe pairs, one up and one down (default 10)
#   PERF_UI_PAUSE   seconds after each swipe (default 1)

PERF_UI_APP=${PERF_UI_APP:-com.android.settings}
PERF_UI_SWIPES=${PERF_UI_SWIPES:-10}
PERF_UI_PAUSE=${PERF_UI_PAUSE:-1}
H=$R/sys/devices/platform/q20-fb/flip_hist

perf_env ui
screen_ready
comp=$(component "$PERF_UI_APP")
if [ -z "$comp" ]; then
	emit ui app="$(pkgname "$PERF_UI_APP")" status=missing
	exit 0
fi
pkg=${comp%%/*}
start_wait "$comp"
nap 3
[ -w "$H" ] && echo 0 > "$H"
dumpsys gfxinfo "$pkg" reset </dev/null > /dev/null 2>&1
t=$(up)
i=1
while [ "$i" -le "$PERF_UI_SWIPES" ]; do
	input swipe 360 560 360 200 300 </dev/null 2>/dev/null
	nap "$PERF_UI_PAUSE"
	input swipe 360 200 360 560 300 </dev/null 2>/dev/null
	nap "$PERF_UI_PAUSE"
	i=$((i + 1))
done
emit ui app="$(pkgname "$pkg")" swipes="$PERF_UI_SWIPES" start="$t" end="$(up)" status=ok

if [ -r "$H" ]; then
	while read -r fh_a fh_rest; do
		case $fh_a in
		count)
			# shellcheck disable=SC2086
			set -- $fh_rest
			emit fliphist g0="$1" g1="$2" g2="$3" g3="$4" g4="$5" g5="$6" g6="$7" g7="$8" g8="$9"
			;;
		moving=*)
			fh_o=
			for fh_w in $fh_a $fh_rest; do
				case $fh_w in moving=* | late=* | max_us=* | idle_gaps=*) fh_o="$fh_o ${fh_w%%=*}=$(sp "${fh_w#*=}")" ;; esac
			done
			# shellcheck disable=SC2086
			emit flipsum $fh_o
			;;
		esac
	done < "$H"
else
	emit note text=no_flip_hist
fi

dumpsys gfxinfo "$pkg" 2>/dev/null </dev/null |
grep -E '^(Total frames rendered|Janky frames|50th percentile|90th percentile|95th percentile|99th percentile|Number [A-Za-z ]*):' |
while IFS= read -r gl; do
	gk=${gl%%:*}
	gv=${gl#*: }
	# shellcheck disable=SC2086
	set -- $gv
	emit gfx key="$(sp "$gk")" value="$(sp "$1")"
done
home
