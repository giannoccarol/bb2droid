#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the audio hardware right after the handoff, from the root shell of the
# test kernel (q20_android_test_defconfig: busybox shell on the USB serial port, or the Android
# root shell of a development boot). Needs devmem and /dev/mem, which only the test kernel has.
#
#   sh linux-audio-state.sh
#
# What it prints, each item as one line "AUDIOPROBE <what> key=value ...":
#   - the q20_audio= word of the command line and the kernel's own lines about the codec probe
#     (q20: audio, the SLIMbus controller and framework, wcd9xxx). The PMIC state (codec rails,
#     PM GPIO 18 and 34) is only there: the PMIC cannot be read from user space;
#   - the LPASS clock controller 0x28000000: PLL4, the SLIMbus core clock, the codec speaker
#     and microphone clocks; BB_PLL_ENA_SC0 (PLL4 vote) and SLIMBUS_XO_SRC_CLK_CTL;
#   - TLMM 59-62 and the SLIMbus pad slew register;
#   - the SLIMbus manager's configuration and status words at 0x28080000, only when the
#     SLIMbus core clock status bit says it runs, checked right before (an unclocked block
#     stalls the bus and the watchdog then returns the phone to BB10);
#   - register 0x0B of the headset chip (I2C bus 9, address 0x40) with i2cget, when i2cget and
#     /dev/i2c-9 exist (q20_bl=on registers bus 9). Only this register is read: the chip's
#     status registers clear when read.
# Only fields whose meaning is known from the msm-3.4 drivers are decoded; the rest is raw.
#
# Nothing is written: devmem is only called with an address, i2cget only reads.
# The file contains no tab characters, so it can be pasted into an interactive shell.

AWKLIB='
function hex(s) { s = tolower(s); sub(/^0x/, "", s); while (length(s) < 8) s = "0" s; return "0x" s }
function okhex(s,   i, c) {
    if (substr(s, 1, 2) != "0x" || length(s) < 3) return 0
    for (i = 3; i <= length(s); i++) { c = substr(s, i, 1); if (index("0123456789abcdef", c) == 0) return 0 }
    return 1
}
function nib(s, k,   c) {
    s = substr(s, 3)
    if (k >= length(s)) return 0
    c = substr(s, length(s) - k, 1)
    return index("0123456789abcdef", c) - 1
}
function bit(s, b,   d, m) {
    d = nib(s, int(b / 4)); m = b % 4
    if (m == 1) d = int(d / 2)
    if (m == 2) d = int(d / 4)
    if (m == 3) d = int(d / 8)
    return d % 2
}
function bits(s, lo, n,   v, i) {
    v = 0
    for (i = n - 1; i >= 0; i--) v = v * 2 + bit(s, lo + i)
    return v
}
function khz(ns, md, pll,   src, v, m, n) {
    src = bits(ns, 0, 3)
    if (src == 0) v = 27000
    else if (src == 1) v = 19200
    else if (src == 2) v = pll
    else return "unknown"
    v = v / (bits(ns, 3, 2) + 1)
    if (bits(ns, 5, 2) != 0) {
        m = bits(md, 8, 8); n = 255 - bits(ns, 24, 8) + m
        if (n == 0) return "unknown"
        v = v * m / n
    }
    return sprintf("%d", v + 0.5)
}
'

say() { echo "AUDIOPROBE $*"; }

# rd <address>: one 32-bit read, printed as "0x" and eight lower-case digits; "error" when devmem fails.
rd() {
    v=$(devmem "$1" 2>/dev/null) || { echo error; return 1; }
    echo "$v" | awk "$AWKLIB"'{ print hex($1) }'
}

# words <address>...: reads each address; WORDS holds the "address=value" pairs.
words() {
    WORDS=""
    for a in "$@"; do
        WORDS="$WORDS $a=$(rd "$a")"
    done
}

clocks() {
    words 0x28000000 0x28000004 0x28000008 0x2800000C 0x28000014 0x28000018 \
        0x28000060 0x28000064 0x28000068 0x2800006C 0x28000070 0x28000074 \
        0x280000CC 0x280000D0 0x280000D4 0x280000E4 0x009034C0 0x00902628
    echo "$WORDS" | awk "$AWKLIB"'
    {
        for (i = 1; i <= NF; i++) { split($i, kv, "="); r[tolower(kv[1])] = kv[2] }
        l = r["0x28000004"]; st = r["0x28000018"]; ena = r["0x009034c0"]
        if (!okhex(l) || !okhex(st) || !okhex(ena)) { print "AUDIOPROBE FAIL clock registers not read (devmem missing, or no /dev/mem?)"; exit 1 }
        pll = (bits(l, 0, 10) == 18) ? 491520 : 393216
        print "AUDIOPROBE pll4 mode=" r["0x28000000"] " l=" l " m=" r["0x28000008"] " n=" r["0x2800000c"] " config=" r["0x28000014"] \
            " status=" st " active=" bit(st, 16) " plan_khz=" pll " apps_vote=" bit(ena, 4) " bb_pll_ena_sc0=" ena
        ns = r["0x280000cc"]; md = r["0x280000d0"]; s = r["0x280000d4"]
        print "AUDIOPROBE slimbus_clk ns=" ns " md=" md " status=" s " branch=" bit(ns, 10) " root=" bit(ns, 9) " mnd=" bit(ns, 8) \
            " core_runs=" bit(s, 0) " bam_runs=" bit(s, 1) " khz_if_on=" khz(ns, md, pll)
        ns = r["0x28000060"]; md = r["0x28000064"]; s = r["0x28000068"]
        print "AUDIOPROBE codec_mic_clk ns=" ns " md=" md " status=" s " osr_branch=" bit(ns, 21) " root=" bit(ns, 9) " osr_runs=" bit(s, 1) \
            " bit_branch=" bit(ns, 19) " khz_if_on=" khz(ns, md, pll)
        ns = r["0x2800006c"]; md = r["0x28000070"]; s = r["0x28000074"]
        print "AUDIOPROBE codec_spkr_clk ns=" ns " md=" md " status=" s " osr_branch=" bit(ns, 21) " root=" bit(ns, 9) " osr_runs=" bit(s, 1) \
            " bit_branch=" bit(ns, 19) " khz_if_on=" khz(ns, md, pll)
        print "AUDIOPROBE lcc ahbex=" r["0x280000e4"] " slimbus_xo_src_clk_ctl=" r["0x00902628"]
    }'
}

pins() {
    for g in 59 60 61 62; do
        c=$(awk -v g=$g 'BEGIN { printf "0x%08X", 8392704 + 16 * g }')
        o=$(awk -v g=$g 'BEGIN { printf "0x%08X", 8392708 + 16 * g }')
        words "$c" "$o"
        echo "$WORDS" | awk -v g=$g "$AWKLIB"'
        {
            split($1, a, "="); split($2, b, "="); c = a[2]; o = b[2]
            if (!okhex(c) || !okhex(o)) { print "AUDIOPROBE tlmm gpio=" g " cfg=" c " in_out=" o; next }
            split("none down keeper up", pull, " ")
            print "AUDIOPROBE tlmm gpio=" g " cfg=" c " func=" bits(c, 2, 4) " pull=" pull[bits(c, 0, 2) + 1] " drv_ma=" (bits(c, 6, 3) + 1) * 2 \
                " oe=" bit(c, 9) " in=" bit(o, 0) " out=" bit(o, 1)
        }'
    done
    say "tlmm slimbus_slew_reg=$(rd 0x0080207C)"
}

manager() {
    s=$(rd 0x280000D4)
    case $s in
    0x*) ;;
    *) say "slimbus_manager not read: clock status not readable"; return ;;
    esac
    runs=$(echo "$s" | awk "$AWKLIB"'{ print bit($1, 0) }')
    if [ "$runs" != 1 ]; then
        say "slimbus_manager not read: core clock status=$s (bit 0 clear)"
        return
    fi
    words 0x28080000 0x28080014 0x28080200 0x28080204 0x28080210 0x28080400 0x28080404 0x28080600 0x28080604
    echo "$WORDS" | awk "$AWKLIB"'
    {
        for (i = 1; i <= NF; i++) { split($i, kv, "="); r[tolower(kv[1])] = kv[2] }
        c = r["0x28080000"]; m = r["0x28080200"]; ms = r["0x28080204"]; f = r["0x28080400"]; it = r["0x28080600"]
        print "AUDIOPROBE slimbus_manager word0=" c " enable=" bit(c, 0) " version_field=" bits(c, 16, 16) " (0 = first register layout) trust_cfg=" r["0x28080014"]
        print "AUDIOPROBE slimbus_manager mgr_cfg=" m " enable=" bit(m, 0) " rx_msgq=" bit(m, 1) " mgr_status=" ms " msgq_pipe=" bits(ms, 2, 6) " mgr_int_en=" r["0x28080210"]
        print "AUDIOPROBE slimbus_manager frm_cfg=" f " enable=" bit(f, 0) " active=" bit(f, 1) " clk_gear=" bits(f, 7, 4) " root_freq=" bits(f, 11, 4) \
            " ref_clk_gear=" bits(f, 15, 4) " intr_wake=" bit(f, 19) " frm_stat=" r["0x28080404"]
        print "AUDIOPROBE slimbus_manager intf_cfg=" it " enable=" bit(it, 0) " intf_stat=" r["0x28080604"]
    }'
}

headset() {
    if ! command -v i2cget > /dev/null 2>&1; then
        say "headset_chip not read: no i2cget in this shell"
        return
    fi
    if [ ! -e /dev/i2c-9 ]; then
        say "headset_chip not read: no /dev/i2c-9 (the bus is registered with q20_bl=on)"
        return
    fi
    v=$(i2cget -y 9 0x40 0x0b 2>&1)
    case $v in
    0x9?) say "headset_chip bus=9 addr=0x40 reg=0x0b value=$v (0x9x: the Maxim MAX97236 vendor ID)" ;;
    0x??) say "headset_chip bus=9 addr=0x40 reg=0x0b value=$v (not 0x9x: not a MAX97236; the TI part is not known to answer so)" ;;
    *) say "headset_chip bus=9 addr=0x40 reg=0x0b no answer: $(echo "$v" | head -1)" ;;
    esac
}

main() {
    if ! command -v devmem > /dev/null 2>&1 || [ ! -e /dev/mem ]; then
        say "FAIL needs devmem and /dev/mem (the test kernel, q20_android_test_defconfig)"
        return 1
    fi
    say "kernel $(uname -r) $(tr ' ' '\n' < /proc/cmdline | grep '^q20_audio=' || echo 'q20_audio absent (off)')"
    dmesg | grep -E 'q20: audio|msm_slim_ctrl|slimbus:|wcd9xxx|tabla|byte_[0-3]\[' | sed 's/^/AUDIOPROBE kernel /'
    clocks
    pins
    manager
    headset
    say "VERDICT done"
}

main "$@" < /dev/null
