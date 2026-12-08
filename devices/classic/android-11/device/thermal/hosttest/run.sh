#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the Thermal HAL android.hardware.thermal@2.0-service.classic (../q20_thermal.c,
# ../Thermal.cpp, ../service.cpp): zone discovery by type, degrees and millidegrees, the calibration
# word of the kernel, thresholds and hysteresis, the HAL methods and the notifications of the poll
# thread against a fake sysfs (test_thermal.cpp says how), and that the HAL's shutdown thresholds stay
# below the kernel's critical ones (taken from the patch series). Thermal.cpp and service.cpp are
# compiled against the stand-in HIDL headers of stub/, not the generated ones: a pass says the logic
# works, not that the Android build compiles it. No phone, no Android source tree.
#
#   devices/classic/android-11/device/thermal/hosttest/run.sh
#
# Needs Linux, a C and a C++ compiler (CC, default cc; CXX, default c++). Output: one line per case and
# "THERMAL-HAL-HOSTTEST pass=N fail=M"; the exit status is 0 when every case passed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
hal=$(dirname "$here")
top=$(cd "$hal/../../../../.." && pwd)

work=$(mktemp -d /tmp/b2d-thermal-XXXXXX)
trap 'rm -rf "$work"' EXIT INT TERM
root=$work/root
mkdir -p "$root"
defs="-DQ20TH_THERMAL_DIR=\"$root/thermal\" -DQ20TH_CAL_FILE=\"$root/cal\" -DQ20TH_POLL_MS=50"
# shellcheck disable=SC2086
"${CC:-cc}" -std=gnu11 -O1 -Wall -Wextra -Werror $defs -c -o "$work/q20_thermal.o" "$hal/q20_thermal.c"
# shellcheck disable=SC2086
"${CXX:-c++}" -std=gnu++17 -O1 -Wall -Werror -pthread -I"$here/stub" -I"$hal" $defs \
    -o "$work/test_thermal" "$here/test_thermal.cpp" "$hal/Thermal.cpp" "$work/q20_thermal.o"
"${CXX:-c++}" -std=gnu++17 -Wall -Werror -fsyntax-only -I"$here/stub" -I"$hal" "$hal/service.cpp"

# The kernel's levels (board-q20-batt.c as the series leaves it) against the HAL's shutdown thresholds.
fails=0
kthr() { cat "$top"/kernel/msm8960/patches/*.patch | sed -n "s/^+static const int $1\[Q20T_NLVL\] = { \(.*\) };/\1/p" | tail -1; }
soc=$(kthr q20t_soc_thr)
batt=$(kthr q20t_batt_thr)
crit_soc=$(echo "$soc" | awk -F', *' '{ print $4 }')
crit_batt=$(echo "$batt" | awk -F', *' '{ print $4 }')
margin=$(cat "$top"/kernel/msm8960/patches/*.patch | sed -n 's/^+#define Q20T_EST_MARGIN[[:space:]]*\([0-9]*\).*/\1/p' | tail -1)
if [ "$crit_soc" = 100000 ] && [ "$crit_batt" = 70000 ] && [ "$margin" = 10000 ]; then
    echo "ok   kernel: SoC critical 100 C, battery critical 70 C, estimate 10 C lower (patch series)"
else
    echo "FAIL kernel: thresholds in the series are '$soc' / '$batt' / margin '$margin': check q20th_thresholds()"
    fails=1
fi
# q20th_thresholds() itself: SoC shutdown 97000 (< 100000, and 87000 < 90000 with the estimate), battery 67000 (< 68 C of
# BatteryService, < 70000). test_thermal.cpp checks those values; here only that they are below the kernel's.
if [ 97000 -lt "${crit_soc:-0}" ] && [ 67000 -lt "${crit_batt:-0}" ]; then
    echo "ok   kernel: the HAL shuts Android down before the kernel's critical level (97 < 100 C, 67 < 70 C)"
else
    echo "FAIL kernel: the HAL's shutdown thresholds are not below the kernel's critical ones"
    fails=1
fi
"$work/test_thermal" "$root" || fails=1
exit $fails
