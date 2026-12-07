#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the audio hardware of a BlackBerry Classic running stock BB10: the audio
# clocks, the codec's pins and rails, and PM GPIO 18 and 34. Run it once while the phone is
# quiet and once while BB10 plays a sound through the speaker, to see which of them follow the
# sound. Runs on the phone as root, fed on standard input:
#
#   ssh <phone> 'BB2DROID_AUDIO_PROBE_CKSUM=<sum> sh -s <stage> [args]' < tools/audio-probe/bb10-audio-state.sh
#
# BB2DROID_AUDIO_PROBE_CKSUM is the checksum of the physmem-read binary you built and copied to
# the phone, as printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Nothing is executed unless the file on the phone has it.
#
# stage
#   check                          physmem-read present, its checksum and trust state, awk
#                                  self-test. Reads no hardware
#   sample [count=10] [pause=1]    count samples (1-120), pause seconds apart (0-10; 0 = back to
#                                  back). Each sample reads, through physmem-read:
#                                    LPASS clock controller 0x28000000: PLL4 MODE, L, M, N,
#                                      CONFIG, STATUS; the codec microphone and speaker clocks
#                                      (NS, MD, STATUS at 0x60 and 0x6C); the SLIMbus core clock
#                                      (NS, MD, STATUS at 0xCC); AHBEX (0xE4)
#                                    global clock controller: BB_PLL_ENA_SC0 0x009034C0 (bit 4 =
#                                      the applications vote for PLL4), SLIMBUS_XO_SRC_CLK_CTL
#                                      0x00902628
#                                    TLMM 59-62 (codec clock, SLIMbus clock and data, codec
#                                      interrupt)
#                                    PM8922 over /dev/pmic: model 0x0E8, L25 0x0DE, S4 0x1E8,
#                                      PM GPIO 18 0x161, PM GPIO 34 0x171
#   lastlog                        last 8 lines of audio-probe.log on the phone (where a hung run
#                                  stopped)
#
# Rules
#   - Nothing is written to a register, to RAM or to the PMIC. Every read goes through the peek,
#     tlmm and ssbi subcommands of /var/rootdata/bb2droid/physmem-read (read-only mappings; for
#     the PMIC the single "read byte" devctl).
#   - The SLIMbus block itself (0x28080000) is not read: its clock may stop between a check and
#     a read, and an unclocked block stalls the bus. The LPASS clock controller is always
#     clocked (clock-8960.c reads it at start-up before anything is switched on).
#   - A PM GPIO register shows the bank that the last writer selected, and selecting another
#     bank is a write. So only that bank is decoded; the output level of PM GPIO 18 is known
#     only in samples where it shows bank 1.
#   - physmem-read is not executed unless it is registered with PathTrust. This script does not
#     register it: use the trust stage of tools/register-dump/device-regdump.sh once per boot.
#
# Output: one item per line, AUDIOPROBE <what> key=value ... Only fields whose meaning is known
# from the msm-3.4 drivers (clock-8960.c, clock-local.h, pm8xxx-gpio.c, pm8xxx-regulator.c,
# gpio-msm-v2.c) are decoded; everything else is printed raw.
# Left on the phone: /var/rootdata/bb2droid/audio-probe.log (the raw physmem-read lines, written
# with O_SYNC; after a hang its last line, ending in '=', names the address).

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/audio-probe.log
PT=/proc/boot/pathtrust
WANT_CKSUM=${BB2DROID_AUDIO_PROBE_CKSUM:-}

# Hex strings are taken apart digit by digit (a 32-bit awk overflows in int()).
AWKLIB='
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

say() { print -r - "$*"; }

# rd <physical address, hex without 0x> <word count>: one physmem-read peek, raw lines appended to RAW.
rd() {
	OUT=$("$Q" -l "$LOG" peek "$1" "$2" 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

# tl <first> <last>: physmem-read tlmm.
tl() {
	OUT=$("$Q" -l "$LOG" tlmm "$1" "$2" 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

# rs <SSBI address, hex>: one PMIC byte.
rs() {
	OUT=$("$Q" -l "$LOG" ssbi "$1" 1 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

awk_selftest() {
	t=$(print -r - "PHYSMEM rd 0x280000cc peek = 0xfb00075a" | awk "$AWKLIB"'
		{ v = $NF; print okhex(v) bit(v, 10) bit(v, 9) bit(v, 8) bits(v, 0, 3) bits(v, 24, 8) ":" khz(v, "0x000001fa", 491520) }')
	if [ "$t" != "11112251:24576" ]; then
		say "AUDIOPROBE FAIL awk self-test failed: '$t' (expected '11112251:24576'); stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "AUDIOPROBE FAIL $Q is missing. Copy physmem-read there first"
		return 1
	fi
	if [ -z "$WANT_CKSUM" ]; then
		say "AUDIOPROBE FAIL no checksum given. Pass BB2DROID_AUDIO_PROBE_CKSUM with the cksum of the physmem-read you built"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "AUDIOPROBE FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary you built; not executed"
		return 1
	fi
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "AUDIOPROBE FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run the trust stage of tools/register-dump/device-regdump.sh first"
		return 1
	fi
	return 0
}

# The output of the physmem-read run that failed, and why the sample stops.
failed() {
	print -r - "$OUT" | awk -v tag="$1" '{ print "AUDIOPROBE " tag " raw " $0 }'
	say "AUDIOPROBE $1 FAIL physmem-read rc=$RC (4 read fault, 2 mapping or /dev/pmic failed, 6 refused)"
	return 1
}

# One sample: every read, then one awk run that prints the decoded lines. Runs in a subshell.
sample_one() {
	RAW=""
	rd 28000000 4 || { failed "$1"; return 1; }
	rd 28000014 2 || { failed "$1"; return 1; }
	rd 28000060 6 || { failed "$1"; return 1; }
	rd 280000cc 3 || { failed "$1"; return 1; }
	rd 280000e4 1 || { failed "$1"; return 1; }
	rd 009034c0 1 || { failed "$1"; return 1; }
	rd 00902628 1 || { failed "$1"; return 1; }
	tl 59 62 || { failed "$1"; return 1; }
	for a in 0e8 0de 1e8 161 171; do
		rs $a || { failed "$1"; return 1; }
	done
	print -r - "$RAW" | awk -v tag="$1" "$AWKLIB"'
		$1 == "PHYSMEM" && $2 == "rd" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			r[$3] = v
			next
		}
		$1 == "PHYSMEM" && $2 == "tlmm" { t[++nt] = $0; next }
		$1 == "PHYSMEM" && $2 == "ssbi" && substr($3, 1, 2) == "0x" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			if (v != "NOVALUE" && $NF != "status=0") v = "SERVER-ERROR"
			p[$3] = v
			next
		}
		function word(a) { return okhex(r[a]) ? r[a] : "" }
		function gpio(n, v,   b, mode) {
			if (!okhex(v)) { print "AUDIOPROBE " tag " pm gpio=" n " raw=" v " bank=unknown"; return }
			b = bits(v, 4, 3)
			split("in in/out out off", mode, " ")
			if (b == 0) s = "vin_select=" bits(v, 1, 3) " mode_enable=" bit(v, 0)
			else if (b == 1) s = "mode=" mode[bits(v, 2, 2) + 1] " buffer=" (bit(v, 1) ? "open-drain" : "cmos") " value=" bit(v, 0)
			else if (b == 2) s = "pull=" bits(v, 1, 3) " (0-3 up, 4 down, 5 none)"
			else if (b == 3) s = "strength=" bits(v, 2, 2) " (0 none, 1 high, 2 med, 3 low) pin=" (bit(v, 0) ? "disabled" : "enabled")
			else if (b == 4) s = "function=" bits(v, 1, 3) " (0 normal, 1 paired)"
			else if (b == 5) s = "int_polarity_not_inverted=" bit(v, 3)
			else s = "not-defined-by-pm8xxx-gpio"
			print "AUDIOPROBE " tag " pm gpio=" n " raw=" v " bank=" b " " s
		}
		function smps_adv(v,   p, b) {
			p = bits(v, 0, 6); b = bits(v, 6, 2)
			if (b == 1) return 375000 + p * 12500
			if (b == 2) return 750000 + p * 12500
			if (b == 3) return 1500000 + p * 25000
			return 0
		}
		function smps_leg(v,   p) {
			if (!bit(v, 7)) return 0
			p = bits(v, 0, 5)
			return bit(v, 5) ? 750000 + p * 25000 : 1500000 + p * 50000
		}
		END {
			l = word("0x28000004"); st = word("0x28000018"); ena = word("0x009034c0")
			if (l == "" || st == "" || ena == "") { print "AUDIOPROBE " tag " FAIL a clock register was not read"; exit 1 }
			pll = (bits(l, 0, 10) == 18) ? 491520 : 393216
			print "AUDIOPROBE " tag " pll4 mode=" word("0x28000000") " l=" l " m=" word("0x28000008") " n=" word("0x2800000c") \
				" config=" word("0x28000014") " status=" st " active=" bit(st, 16) " plan_khz=" pll " apps_vote=" bit(ena, 4) " bb_pll_ena_sc0=" ena
			ns = word("0x280000cc"); md = word("0x280000d0"); s = word("0x280000d4")
			print "AUDIOPROBE " tag " slimbus_clk ns=" ns " md=" md " status=" s " branch=" bit(ns, 10) " root=" bit(ns, 9) " mnd=" bit(ns, 8) \
				" core_runs=" bit(s, 0) " bam_runs=" bit(s, 1) " khz_if_on=" khz(ns, md, pll)
			split("0x28000060 0x2800006c", base, " "); split("mic spkr", name, " ")
			for (k = 1; k <= 2; k++) {
				a = base[k]
				ns = word(a)
				if (k == 1) { md = word("0x28000064"); s = word("0x28000068") } else { md = word("0x28000070"); s = word("0x28000074") }
				print "AUDIOPROBE " tag " codec_" name[k] "_clk ns=" ns " md=" md " status=" s " osr_branch=" bit(ns, 21) " root=" bit(ns, 9) \
					" osr_runs=" bit(s, 1) " bit_branch=" bit(ns, 19) " khz_if_on=" khz(ns, md, pll)
			}
			print "AUDIOPROBE " tag " lcc ahbex=" word("0x280000e4") " slimbus_xo_src_clk_ctl=" word("0x00902628")
			for (k = 1; k <= nt; k++) { x = t[k]; sub(/^PHYSMEM tlmm /, "", x); print "AUDIOPROBE " tag " tlmm " x }
			print "AUDIOPROBE " tag " pm model=" p["0x0e8"] " (0x0a = PM8922)"
			v = p["0x0de"]
			if (okhex(v)) print "AUDIOPROBE " tag " pm l25=" v " enable=" bit(v, 7) " uv_if_advanced=" (bit(v, 6) ? 375000 + bits(v, 0, 6) * 6250 : 750000 + bits(v, 0, 6) * 12500)
			else print "AUDIOPROBE " tag " pm l25=" v
			v = p["0x1e8"]
			if (okhex(v)) print "AUDIOPROBE " tag " pm s4=" v " uv_if_advanced=" smps_adv(v) " uv_if_legacy=" smps_leg(v)
			else print "AUDIOPROBE " tag " pm s4=" v
			gpio(18, p["0x161"])
			gpio(34, p["0x171"])
		}'
}

st_sample() {
	K=${1:-10}
	P=${2:-1}
	case $K in '' | *[!0-9]*) K=10 ;; esac
	case $P in '' | *[!0-9]*) P=1 ;; esac
	[ "$K" -ge 1 ] && [ "$K" -le 120 ] || K=10
	[ "$P" -le 10 ] || P=1
	say "AUDIOPROBE note $K samples, $P s apart. Speaker sound for the 'playing' run; quiet phone for the 'quiet' run"
	ACC=""
	i=1
	while [ $i -le $K ]; do
		LINES=$(sample_one "sample=$i/$K")
		r=$?
		[ -n "$LINES" ] && print -r - "$LINES"
		if [ $r != 0 ]; then
			say "AUDIOPROBE VERDICT sample stopped at sample $i"
			return 1
		fi
		ACC="$ACC
$LINES"
		[ $i -lt $K ] && [ "$P" -gt 0 ] && /usr/bin/sleep "$P"
		i=$((i + 1))
	done
	print -r - "$ACC" | awk -v k="$K" '
		function val(key,   i, n, kv) { for (i = 1; i <= NF; i++) { n = split($i, kv, "="); if (n == 2 && kv[1] == key) return kv[2] } return "" }
		$3 == "slimbus_clk" && val("core_runs") == 1 { slim++ }
		$3 == "codec_spkr_clk" && val("osr_runs") == 1 { spkr++ }
		$3 == "codec_mic_clk" && val("osr_runs") == 1 { mic++ }
		$3 == "pll4" && val("active") == 1 { pll++ }
		$3 == "pm" && $4 == "gpio=18" && val("bank") == 1 { g18b++; if (val("value") == 1) g18v++ }
		$3 == "pm" && $4 == "gpio=34" && val("bank") == 1 { g34b++; if (val("value") == 1) g34v++ }
		END {
			print "AUDIOPROBE summary samples=" k " pll4_active=" pll+0 " slimbus_core_runs=" slim+0 " spkr_osr_runs=" spkr+0 " mic_osr_runs=" mic+0 \
				" gpio18_bank1=" g18b+0 " gpio18_high=" g18v+0 " gpio34_bank1=" g34b+0 " gpio34_high=" g34v+0
		}'
	say "AUDIOPROBE VERDICT sample ok"
	return 0
}

st_check() {
	awk_selftest || return 1
	if [ -f "$Q" ]; then
		say "AUDIOPROBE check physmem-read present cksum=$(file_cksum) expected=${WANT_CKSUM:-none}"
		"$PT" -t "$Q" > /dev/null 2>&1
		say "AUDIOPROBE check trust query rc=$? (0 = trusted)"
	else
		say "AUDIOPROBE check physmem-read missing at $Q"
	fi
	say "AUDIOPROBE VERDICT check ok"
	return 0
}

st_lastlog() {
	if [ -f "$LOG" ]; then
		awk '{ l[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (0 < i) print "AUDIOPROBE lastlog " l[i % 8] }' "$LOG"
	else
		say "AUDIOPROBE lastlog no $LOG"
	fi
	return 0
}

main() {
	case ${1:-} in
	check) st_check ;;
	sample) pre && st_sample "${2:-}" "${3:-}" ;;
	lastlog) st_lastlog ;;
	*) say "usage: sh -s check|sample [count] [pause]|lastlog < bb10-audio-state.sh"; return 2 ;;
	esac
}

main "$@" < /dev/null
