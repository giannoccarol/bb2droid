#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the headset chip after the handoff, from the root shell of a test kernel or a
# development boot (busybox or toybox i2cget, /dev/i2c-9: the bus is registered with q20_bl=on).
#
#   sh linux-headset-state.sh [regs]          configuration registers only (default)
#   sh linux-headset-state.sh status          the same, then the three status registers once
#   sh linux-headset-state.sh watch <s>       status once a second for <s> seconds (1-120),
#                                             a line each time the jack state changes
#
# The chip: I2C bus 9, address 0x40, interrupt SoC GPIO 43, reset SoC GPIO 2, clock SoC GPIO 52
# (BB10's names SPARK_INT_N, SPARK_RST_N, SPARK_CLOCK). Register 0x0B reads 0x9x on a Maxim
# MAX97236 (audio amplifier with jack detection: a headphone amplifier fed by the codec, a
# microphone bias and amplifier, jack and button detection). The register map below is that
# part's datasheet (Maxim 19-5810); that the Classic carries this part is a guess from the
# address and the vendor ID, so the script reads nothing else unless 0x0B says 0x9x.
#
# What it reads, all with "i2cget -y 9 0x40 <register>", one byte at a time:
#   regs    0x0B (vendor ID) first; then 0x04 0x05 (interrupt masks), 0x07 0x08 (headphone
#           volume), 0x09 (microphone bias and gain), 0x12-0x16 (keyscan clock, debounce,
#           delay), 0x18 0x19 0x1A (detection settings), 0x1D 0x1E (block enables). Reading
#           these changes nothing.
#   status  0x00 0x01 0x02 as well. Reading them clears their event bits (DDONE, VOL, MCSW,
#           MBH, KEY) and releases the chip's interrupt line, which nothing services after
#           the handoff; the state bits (JKIN, MIC_IN, JACKSW, LINE_x, HP_x, GND) stay.
# Nothing is written: no i2cset, no other bus or address. Output lines are
# "HEADSET <what> key=value ...", ending in "HEADSET VERDICT ...".
# The file contains no tab characters, so it can be pasted into an interactive shell.

BUS=9
ADDR=0x40
DEV=/dev/i2c-9
SLEEP=${HEADSET_SLEEP:-1}

say() { echo "HEADSET $*"; }

# rd <register>: one byte from the chip, printed as 0x and two digits; empty when the read fails.
rd() {
    v=$(i2cget -y 9 0x40 "$1" 2>/dev/null)
    case $v in
    0x[0-9a-fA-F][0-9a-fA-F]) echo "$v" ;;
    *) echo "" ;;
    esac
}

bit() { echo $(( ($1 >> $2) & 1 )); }

regs() {
    id=$(rd 0x0b)
    if [ -z "$id" ]; then
        say "FAIL no answer at bus=$BUS addr=$ADDR reg=0x0b"
        return 1
    fi
    case $id in
    0x9?) say "id reg=0x0b value=$id vendor=maxim (MAX97236 register map assumed from here on)" ;;
    *) say "FAIL reg=0x0b value=$id: not the Maxim vendor ID 0x9x; nothing else read"
       return 1 ;;
    esac
    m1=$(rd 0x04); m2=$(rd 0x05); lv=$(rd 0x07); rv=$(rd 0x08); mic=$(rd 0x09)
    e1=$(rd 0x1d); e2=$(rd 0x1e)
    for v in "$m1" "$m2" "$lv" "$rv" "$mic" "$e1" "$e2"; do
        if [ -z "$v" ]; then
            say "FAIL a configuration register did not answer"
            return 1
        fi
    done
    say "irq_mask reg1=$m1 reg2=$m2 jkin=$(bit $m1 7) ddone=$(bit $m1 6) mic=$(bit $m1 3) jacksw=$(bit $m1 2) mcsw=$(bit $m1 1) mbh=$(bit $m1 0) key=$(bit $m2 2)"
    say "volume left=$lv right=$rv l_eq_r=$(bit $lv 7) mute_l=$(bit $lv 6) mute_r=$(bit $rv 6) code_l=$(( lv & 63 )) code_r=$(( rv & 63 )) (code 0x39 = 0 dB, 0x00 = -60 dB)"
    micr=$(( (mic >> 3) & 7 ))
    case $micr in
    0) rs=2.2k ;; 1) rs=2.6k ;; 2) rs=3.0k ;; 3) rs=bypassed ;; *) rs=sleep ;;
    esac
    if [ "$(bit $mic 2)" = 1 ]; then bv=2.6V; else bv=2.0V; fi
    if [ "$(bit $mic 6)" = 1 ]; then gn=24dB; else gn=12dB; fi
    say "mic reg=$mic gain=$gn bias_resistor=$rs bias_voltage=$bv"
    auto=$(( e2 & 3 ))
    case $auto in
    0) am=user ;; 1) am=auto_after_shdn ;; 2) am=auto_always ;; *) am=reserved ;;
    esac
    say "enable reg1=$e1 reg2=$e2 shdn=$(bit $e1 7) mic_bias=$(bit $e1 4) mic_amp=$(bit $e1 3) keyscan=$(bit $e1 2) hp_left=$(bit $e2 7) hp_right=$(bit $e2 6) fast_poll=$(bit $e2 3) auto=$am"
    line=""
    for r in 0x12 0x13 0x14 0x15 0x16 0x18 0x19 0x1a; do
        v=$(rd $r)
        line="$line $r=${v:-none}"
    done
    say "detect_settings$line"
    if [ "$(bit $e1 7)" = 1 ]; then
        say "note shdn=1: the chip is on; jack configuration detection runs after a load is sensed"
    else
        say "note shdn=0: the chip is in its low-power state with only jack insertion sensing (or not powered); playback through it needs SHDN set"
    fi
    return 0
}

# status: one read of 0x00-0x02, decoded into one line; JACK holds the state part for watch.
status() {
    s1=$(rd 0x00); s2=$(rd 0x01); s3=$(rd 0x02)
    if [ -z "$s1" ] || [ -z "$s2" ] || [ -z "$s3" ]; then
        say "FAIL a status register did not answer"
        return 1
    fi
    g=$(( s3 & 3 ))
    case $g in
    0) gs=none ;; 1) gs=ring2 ;; 2) gs=sleeve ;; *) gs=both ;;
    esac
    JACK="jkin=$(bit $s1 7) jacksw=$(bit $s1 2) mic_in=$(bit $s1 3) line_l=$(bit $s2 7) line_r=$(bit $s2 6) hp_l=$(bit $s2 5) hp_r=$(bit $s2 4) common=$gs"
    EVENTS="ddone=$(bit $s1 6) vol=$(bit $s1 5) mcsw=$(bit $s1 1) mbh=$(bit $s1 0) key=$(bit $s2 2) jackswinc=$(bit $s2 3)"
    if [ "$(bit $s1 7)" = 1 ] && [ "$(bit $s1 3)" = 1 ]; then
        kind=headset
    elif [ "$(bit $s1 7)" = 1 ]; then
        kind=headphones
    elif [ "$(bit $s1 2)" = 1 ]; then
        kind=switch_only
    else
        kind=none
    fi
    return 0
}

main() {
    mode=${1:-regs}
    case $mode in
    regs|status) ;;
    watch)
        secs=${2:-}
        case $secs in
        ''|*[!0-9]*) say "FAIL watch needs a number of seconds (1-120)"; return 2 ;;
        esac
        if [ "$secs" -lt 1 ] || [ "$secs" -gt 120 ]; then
            say "FAIL watch needs a number of seconds (1-120)"
            return 2
        fi ;;
    *) say "FAIL usage: linux-headset-state.sh [regs|status|watch SECONDS]"; return 2 ;;
    esac
    if ! command -v i2cget > /dev/null 2>&1; then
        say "FAIL no i2cget in this shell"
        return 1
    fi
    if [ ! -e "$DEV" ]; then
        say "FAIL no $DEV (the bus is registered with q20_bl=on)"
        return 1
    fi
    say "kernel $(uname -r) $(tr ' ' '\n' < /proc/cmdline | grep -E '^q20_(bl|audio)=' | tr '\n' ' ')"
    if ! regs; then
        say "VERDICT stopped"
        return 1
    fi
    if [ "$mode" = regs ]; then
        say "VERDICT done (status registers not read; use status or watch)"
        return 0
    fi
    if ! status; then
        say "VERDICT stopped"
        return 1
    fi
    say "status s1=$s1 s2=$s2 s3=$s3 kind=$kind $JACK $EVENTS"
    if [ "$mode" = watch ]; then
        last=$JACK
        n=0
        changes=0
        while [ "$n" -lt "$secs" ]; do
            sleep "$SLEEP"
            n=$((n + 1))
            if ! status; then
                say "VERDICT stopped"
                return 1
            fi
            if [ "$JACK" != "$last" ]; then
                changes=$((changes + 1))
                say "change t=${n}s kind=$kind $JACK $EVENTS"
                last=$JACK
            fi
        done
        say "VERDICT done watch ${secs}s changes=$changes"
        return 0
    fi
    say "VERDICT done"
    return 0
}

main "$@" < /dev/null
