#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the SoC temperature after the handoff, from a root shell on Linux: the busybox
# shell of the test kernel (q20_android_test_defconfig, USB serial) or the Android root shell of a
# development boot. It shows what the battery and thermal board code (q20_thermal=) made of TSENS
# and its calibration, to compare with BB10's values (bb10-thermal-state.sh) and with the steps of
# docs/hardware/thermal.md.
#
#   sh linux-thermal-state.sh [state]       the kernel's view: files only
#   sh linux-thermal-state.sh fuse          state, after "echo fuse > /proc/q20_batt": the kernel
#                                           reads the ten QFPROM calibration bytes in kernel mode
#                                           and shows what they would give, without using them
#   sh linux-thermal-state.sh devmem [cal]  state, then TSENS and the QFPROM bytes read from user
#                                           mode through devmem (test kernel only: /dev/mem).
#                                           cal: five decimal bytes joined with commas; without
#                                           it the QFPROM bytes read here are used
#
# What "state" prints, each item as one line "THERMALPROBE <what> ...":
#   - the q20_thermal=, q20_tsens_cal= and q20_batt= words of the command line;
#   - the kernel's "q20: thermal" lines (TSENS as found, the QFPROM bytes, the check's verdict);
#   - /sys/devices/platform/q20-batt/tsens_calibration (patch 0085): fuse, cmdline or estimate;
#   - the tsens, thermal and tsens-cal lines of /proc/q20_batt (root);
#   - every thermal zone: type and temp (degrees C on this kernel, as msm8960_tsens.c reports).
#
# Nothing is written to hardware. The one write is the word "fuse" into /proc/q20_batt in the
# fuse stage, which makes the kernel read (only read) QFPROM; devmem is only called with an
# address and a width. The first QFPROM read of a stage may abort: in the fuse stage that is an
# oops of this shell (under Android, where panic_on_oops is set, a panic and the watchdog brings
# BB10 back); in the devmem stage a fault of devmem.
# The file contains no tab characters, so it can be pasted into an interactive shell.

P=/proc
S=/sys
CAL=$S/devices/platform/q20-batt/tsens_calibration

say() { echo "THERMALPROBE $*"; }

# rd <address> <width>: one devmem read, printed as it comes; "error" when devmem fails.
rd() {
    v=$(devmem "$1" "$2" 2>/dev/null) || { echo error; return 1; }
    echo "$v"
}

state() {
    say "kernel $(uname -r)"
    for w in $(cat $P/cmdline); do
        case $w in
        q20_thermal=* | q20_tsens_cal=* | q20_batt=*) say "cmdline $w" ;;
        esac
    done
    dmesg 2>/dev/null | grep 'q20: thermal' | sed 's/^/THERMALPROBE kernel /'
    if [ -r "$CAL" ]; then
        say "calibration $(cat "$CAL")"
    else
        say "calibration unknown: no $CAL (q20_thermal off, or a kernel without patch 0085)"
    fi
    if [ -r $P/q20_batt ]; then
        grep -E '^(tsens|thermal:|tsens-cal:|tsens-fuse-now:)' $P/q20_batt | sed 's/^/THERMALPROBE proc /'
    else
        say "proc no $P/q20_batt (q20_batt and q20_thermal off, or not root)"
    fi
    n=0
    for z in $S/class/thermal/thermal_zone*; do
        [ -r "$z/type" ] || continue
        n=$((n + 1))
        say "zone $(basename "$z") type=$(cat "$z/type") temp=$(cat "$z/temp" 2>/dev/null || echo unreadable)"
    done
    say "zones $n"
}

fuse() {
    if [ ! -w $P/q20_batt ]; then
        say "FAIL no writable $P/q20_batt (q20_thermal off, or not root)"
        return 1
    fi
    say "note asking the kernel to read QFPROM now (kernel mode)"
    if ! echo fuse > $P/q20_batt; then
        say "FAIL the kernel refused (q20_thermal off?)"
        return 1
    fi
    grep '^tsens-fuse-now:' $P/q20_batt | sed 's/^/THERMALPROBE proc /'
    dmesg 2>/dev/null | grep 'QFPROM read at run time' | tail -1 | sed 's/^/THERMALPROBE kernel /'
}

user_mode() {
    if ! command -v devmem > /dev/null 2>&1 || [ ! -e /dev/mem ]; then
        say "FAIL needs devmem and /dev/mem (the test kernel, q20_android_test_defconfig)"
        return 1
    fi
    words=""
    for a in 0x00903620 0x00903624 0x00903628 0x0090362C 0x00903630 0x00903634 0x00903638 0x0090363C 0x00903640; do
        words="$words $a=$(rd $a 32)"
    done
    bytes=""
    for a in 0x00700404 0x00700405 0x00700406 0x00700407 0x00700408 0x00700414 0x00700415 0x00700416 0x00700417 0x00700418; do
        bytes="$bytes $a=$(rd $a 8)"
    done
    echo "$words |$bytes" | awk -v cal="$1" '
    function num(s,   i, c, v) {
        s = tolower(s); if (substr(s, 1, 2) != "0x") return -1
        v = 0
        for (i = 3; i <= length(s); i++) { c = index("0123456789abcdef", substr(s, i, 1)); if (c == 0) return -1; v = v * 16 + c - 1 }
        return v
    }
    {
        side = 0
        for (i = 1; i <= NF; i++) {
            if ($i == "|") { side = 1; continue }
            split($i, kv, "="); k = tolower(kv[1])
            if (side) b[k] = kv[2]; else r[k] = kv[2]
        }
        c = num(r["0x00903620"]); it = num(r["0x0090363c"])
        if (c < 0 || it < 0) { print "THERMALPROBE FAIL TSENS not read through devmem"; exit 1 }
        print "THERMALPROBE devmem tsens cntl=" r["0x00903620"] " enable=" c % 2 " sw_rst=" int(c / 2) % 2 " sensors_en=" int(c / 8) % 32 \
            " threshold=" r["0x00903624"] " int_status=" r["0x0090363c"] " trdy=" int(it / 128) % 2 " config=" r["0x00903640"]
        split("0x00700404 0x00700405 0x00700406 0x00700407 0x00700408", ma, " ")
        split("0x00700414 0x00700415 0x00700416 0x00700417 0x00700418", sa, " ")
        fuse = ""; ok = 1
        for (i = 1; i <= 5; i++) {
            m = num(b[ma[i]]); s = num(b[sa[i]])
            if (m < 0 || s < 0) ok = 0
            u = 0 < s ? s : m
            fuse = fuse (1 < i ? "," : "") u
            mains = mains (1 < i ? "," : "") b[ma[i]]; spares = spares (1 < i ? "," : "") b[sa[i]]
        }
        print "THERMALPROBE devmem qfprom main=" mains " spare=" spares (ok ? " cal=" fuse : " (not all read)")
        src = "given"
        if (cal == "") { cal = ok ? fuse : ""; src = "devmem" }
        nc = split(cal, cb, ",")
        split("0x00903628 0x0090362c 0x00903630 0x00903634 0x00903638", st, " ")
        line = ""
        for (i = 1; i <= 5; i++) {
            v = num(r[st[i]])
            code = v < 0 ? -1 : v % 256
            x = "code" i - 1 "=" code
            if (nc == 5 && 0 < code && 0 < cb[i]) x = x "/" sprintf("%.1f", 30 + (code - cb[i]) * 0.91) "C"
            line = line " " x
        }
        print "THERMALPROBE devmem tsens" line (nc == 5 ? " (cal " cal ", " src ")" : " (no usable cal: codes only)")
    }'
}

main() {
    case ${1:-state} in
    state) state ;;
    fuse) state && fuse ;;
    devmem)
        case ${2:-} in *[!0-9,]*) say "FAIL cal: five decimal bytes joined with commas"; return 2 ;; esac
        state && user_mode "${2:-}" ;;
    *) say "usage: sh linux-thermal-state.sh with no word, state, fuse, or devmem and an optional cal"; return 2 ;;
    esac
    say "VERDICT done"
}

main "$@" < /dev/null
