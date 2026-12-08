#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only watch of charging under Linux, for the supervised test in docs/hardware/charging.md.
# Runs in the root shell of the phone (the Android root shell of the development configuration,
# or the busybox shell of the test kernel), sent with tools/host-run/serial-cmd.sh or pasted:
#
#   sh linux-charge-watch.sh [count=60] [interval=10]
#
# Every interval seconds (2-600), count times (1-8640), it reads /proc/q20_batt and
# /sys/class/power_supply/{battery,usb} and prints one CHGWATCH sample line. It prints a
# CHGWATCH ALERT line, and the operator unplugs the cable or writes chg=stop, when:
#   - the battery is at 45 C or more (the kernel's own stop is at 53 C; this leaves room)
#   - the cell is above 4360 mV
#   - more than 100 mA goes into the cell above the ceiling of q20_chg=limit (or above 1075 mA)
#   - current goes into the cell with charge_dis=1, or outside 6-53 C
#   - IBAT_MAX or VDD_MAX reads above the ceiling of q20_chg=limit
#   - /proc/q20_batt or the battery node cannot be read
# It ends with a CHGWATCH VERDICT line. It writes nothing: no file, no /proc or /sys node.
# Only sh built-ins, cat and sleep are used, so the same script runs under mksh, busybox and dash.

PQ=/proc/q20_batt
PS=/sys/class/power_supply
UP=/proc/uptime
OIFS=$IFS
NL='
'

say() { echo "$*"; }

rd() { cat "$1" 2>/dev/null; }

# kv <line> <key>: the value of key=value in a line of words ("" when absent); units stripped.
kv() {
    for w in $1; do
        case $w in
        "$2"=*) v=${w#*=}; v=${v%mV}; v=${v%mA}; v=${v%min}; echo "$v"; return 0 ;;
        esac
    done
    echo ""
}

num() {
    case $1 in '' | *[!0-9-]* | -) return 1 ;; esac
    return 0
}

ALERTS=0
alert() {
    ALERTS=$((ALERTS + 1))
    say "CHGWATCH ALERT sample=$1 $2: unplug the cable, or write chg=stop to $PQ"
}

sample() {
    i=$1
    up=$(rd "$UP")
    up=${up%% *}
    b=$PS/battery
    st=$(rd "$b/status"); cap=$(rd "$b/capacity"); uv=$(rd "$b/voltage_now")
    ua=$(rd "$b/current_now"); td=$(rd "$b/temp"); hl=$(rd "$b/health"); usb=$(rd "$PS/usb/online")
    q=$(rd "$PQ")
    mode= dec= lim= chg= sim=
    set -f
    IFS=$NL
    set -- $q
    IFS=$OIFS
    for line in "$@"; do
        case $line in
        q20_batt:*) mode=$(kv "$line" q20_chg) ;;
        charger-decoded:*) dec=$line ;;
        chg-limit:*) lim=$line ;;
        chg:*) chg=$line ;;
        chg-sim:*) sim=$line ;;
        esac
    done
    dis=$(kv "$dec" charge_dis); ibat=$(kv "$dec" ibat_max); vdd=$(kv "$dec" vdd_max)
    cma=$(kv "$lim" ceiling_ma); cmv=$(kv "$lim" ceiling_mv); band=$(kv "$lim" band)
    held=$(kv "$chg" held); sdc=$(kv "$sim" temp_dc); last=${chg#*last_stop=}
    [ "$last" = "$chg" ] && last=-
    set +f
    cell_mv= cell_ma= tc=
    num "$uv" && cell_mv=$((uv / 1000))
    num "$ua" && cell_ma=$((ua / 1000))
    num "$td" && tc="$((td / 10)).$(((td < 0 ? -td : td) % 10))"
    say "CHGWATCH sample=$i up_s=${up:-?} status=${st:-?} cap=${cap:-?} cell_mv=${cell_mv:-?} cell_ma=${cell_ma:-?} temp_c=${tc:-?}" \
        "health=${hl:-?} usb=${usb:-?} q20_chg=${mode:-?} charge_dis=${dis:-?} ibat_max_ma=${ibat:-?}" \
        "vdd_max_mv=${vdd:-?} band=${band:--} ceiling_ma=${cma:--} ceiling_mv=${cmv:--} held=${held:--} sim_dc=${sdc:--} last_stop=\"$last\""
    if [ -z "$q" ]; then alert "$i" "$PQ unreadable"; fi
    if ! num "$uv" || ! num "$td"; then alert "$i" "battery node unreadable"; fi
    if num "$td" && [ "$td" -ge 450 ]; then alert "$i" "battery at $tc C (45 C)"; fi
    if [ -n "$cell_mv" ] && [ "$cell_mv" -gt 4360 ]; then alert "$i" "cell at $cell_mv mV (above 4360 mV)"; fi
    lim_ma=1075
    num "$cma" && lim_ma=$cma
    if [ -n "$cell_ma" ] && [ "$cell_ma" -gt $((lim_ma + 100)) ]; then alert "$i" "$cell_ma mA into the cell (ceiling $lim_ma mA)"; fi
    if [ -n "$cell_ma" ] && [ "$cell_ma" -gt 50 ] && [ "$dis" = 1 ]; then alert "$i" "$cell_ma mA into the cell with charge_dis=1"; fi
    if [ -n "$cell_ma" ] && [ "$cell_ma" -gt 50 ] && num "$td" && { [ "$td" -lt 60 ] || [ "$td" -ge 530 ]; }; then
        alert "$i" "$cell_ma mA into the cell at $tc C (outside 6-53 C)"
    fi
    if num "$cma" && num "$ibat" && [ "$ibat" -gt "$cma" ]; then alert "$i" "IBAT_MAX $ibat mA above the ceiling $cma mA"; fi
    if num "$cmv" && num "$vdd" && [ "$vdd" -gt "$cmv" ]; then alert "$i" "VDD_MAX $vdd mV above the ceiling $cmv mV"; fi
}

main() {
    n=${1:-60}
    p=${2:-10}
    case $n in '' | *[!0-9]*) n=60 ;; esac
    case $p in '' | *[!0-9]*) p=10 ;; esac
    { [ "$n" -ge 1 ] && [ "$n" -le 8640 ]; } || n=60
    { [ "$p" -ge 2 ] && [ "$p" -le 600 ]; } || p=10
    say "CHGWATCH note $n samples, $p s apart, nothing is written"
    k=1
    while [ "$k" -le "$n" ]; do
        sample "$k"
        [ "$k" -lt "$n" ] && sleep "$p"
        k=$((k + 1))
    done
    say "CHGWATCH VERDICT samples=$n alerts=$ALERTS"
    [ "$ALERTS" = 0 ]
}

main "$@" < /dev/null
