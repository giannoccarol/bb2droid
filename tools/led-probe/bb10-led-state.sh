#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the notification LED controls of a BlackBerry Classic running stock BB10:
# the PM8922's RGB driver, its light pulse generator (LPG) and, for comparison, the PM8921 LED
# sinks and the keypad backlight block. Run it once while the LED is dark and once while BB10
# lights or blinks it, and compare the summaries: the registers that follow the LED are its
# controls. Runs on the phone as root, fed on standard input:
#
#   ssh <phone> 'BB2DROID_LED_PROBE_CKSUM=<sum> sh -s <stage> [args]' < tools/led-probe/bb10-led-state.sh
#
# BB2DROID_LED_PROBE_CKSUM is the checksum of the physmem-read binary you built and copied to the
# phone, as printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Nothing is executed unless the file on the phone has it.
#
# stage
#   check                                 physmem-read present, its checksum and trust state, awk
#                                         self-test. Reads no hardware
#   sample <label> [count=10] [pause=1]   count samples (1-120), pause seconds apart (0-10; 0 =
#                                         back to back, to catch both phases of a blink). label is
#                                         one word of a-z, 0-9 and '-' (dark, lit, blink, ...); it
#                                         starts every line. Each sample is 5 physmem-read runs:
#                                           ssbi 0e8 1    PMIC model (0x0a = PM8922)
#                                           ssbi 12d 2    RGB_CNTL1, RGB_CNTL2
#                                           ssbi 130 4    LPG bank low enable; 0x131-0x133, the
#                                                         LED_CTRL sinks of a PM8921
#                                           ssbi 13c 12   LPG control 0-6 of the selected bank,
#                                                         bank select, bank high enable, LUT
#                                                         configuration 0 and 1, test
#                                           ssbi 278 7    keypad backlight: current, 0x279,
#                                                         0x27A, bank select, scan, 0x27D, block
#   lastlog                               last 8 lines of led-probe.log on the phone (where a hung
#                                         run stopped)
#
# Rules
#   - Nothing is written to a register, to RAM or to the PMIC. Every read goes through the ssbi
#     subcommand of /var/rootdata/bb2droid/physmem-read (the single "read byte" devctl).
#     Nothing outside the list above is read.
#   - The LPG control registers 0x13C-0x142 show the bank that 0x143 selects, and selecting
#     another bank is a write. So only the bank BB10 left selected is seen; which colour hangs
#     off which LPG channel shows in the enable bits of 0x130 and 0x144 (bit n = channel n).
#   - physmem-read is not executed unless it is registered with PathTrust. This script does not
#     register it: use the trust stage of tools/register-dump/device-regdump.sh once per boot.
#
# Output: one item per line, LEDPROBE <label> sample=<i>/<n> <kind> key=value ..., kind one of
#   raw     every register read, as <address>=<value>
#   rgb     RGB_CNTL1 and RGB_CNTL2 and their colour bits (bit 2 red, 1 green, 0 blue)
#   lpg     bank enables, bank select and the decoded control registers of that bank
#   kpdbl   keypad backlight block (0x278 current, 0x27B bank select, 0x27C scan, 0x27E block)
# After the last sample one line per register, LEDPROBE <label> summary reg=<address>
# values=<value>:<count>,..., then LEDPROBE VERDICT sample ok. A failed read stops the run: the
# raw physmem-read lines of that run, LEDPROBE <label> sample=<i>/<n> FAIL physmem-read rc=<rc>,
# LEDPROBE VERDICT sample stopped at sample <i>.
# Left on the phone: /var/rootdata/bb2droid/led-probe.log (the raw physmem-read lines, written
# with O_SYNC; after a hang its last line, ending in '=', names the address).
#
# Addresses, from the msm-3.4 base tree: RGB_CNTL1 0x12D, RGB_CNTL2 0x12E and the colour bits,
# drivers/leds/leds-pm8xxx.c (on a PM8922 or PM8038); LED_CTRL 0x131 + n, the same file (on a
# PM8921); LPG 0x130 and 0x13C-0x147, drivers/mfd/pm8xxx-pwm.c; keypad backlight 0x270-0x27F,
# arch/arm/mach-msm/board-q20-input.c of the series.

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/led-probe.log
PT=/proc/boot/pathtrust
WANT_CKSUM=${BB2DROID_LED_PROBE_CKSUM:-}
# The registers of one sample, in the order they are read.
REGS="0x0e8 0x12d 0x12e 0x130 0x131 0x132 0x133 0x13c 0x13d 0x13e 0x13f 0x140 0x141 0x142 0x143 0x144 0x145 0x146 0x147 0x278 0x279 0x27a 0x27b 0x27c 0x27d 0x27e"

# Hex strings are taken apart digit by digit.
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
'

say() { print -r - "$*"; }

# rs <first SSBI address, hex without 0x> <count>: one physmem-read ssbi run, raw lines appended to RAW.
rs() {
	OUT=$("$Q" -l "$LOG" ssbi "$1" "$2" 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

awk_selftest() {
	t=$(print -r - "PHYSMEM ssbi 0x12d reg = 0xa5 status=0" | awk "$AWKLIB"'
		{ v = $(NF - 1); print okhex(v) bit(v, 2) bit(v, 1) bit(v, 0) bits(v, 5, 3) ":" bits(v, 0, 8) }')
	if [ "$t" != "11015:165" ]; then
		say "LEDPROBE FAIL awk self-test failed: '$t' (expected '11015:165'); stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "LEDPROBE FAIL $Q is missing. Copy physmem-read there first"
		return 1
	fi
	if [ -z "$WANT_CKSUM" ]; then
		say "LEDPROBE FAIL no checksum given. Pass BB2DROID_LED_PROBE_CKSUM with the cksum of the physmem-read you built"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "LEDPROBE FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary you built; not executed"
		return 1
	fi
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "LEDPROBE FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run the trust stage of tools/register-dump/device-regdump.sh first"
		return 1
	fi
	return 0
}

# The label starts every line: one word, so that the runs can be told apart.
oklabel() {
	case $1 in
	'' | *[!a-z0-9-]*)
		say "LEDPROBE FAIL label '$1' refused: one word of a-z, 0-9 and '-', such as dark, lit or blink"
		return 1 ;;
	esac
	if [ ${#1} -gt 32 ]; then
		say "LEDPROBE FAIL label '$1' refused: 32 characters at most"
		return 1
	fi
	return 0
}

# The output of the physmem-read run that failed, and why the sample stops.
failed() {
	print -r - "$OUT" | awk -v tag="$1" '{ print "LEDPROBE " tag " raw-fail " $0 }'
	say "LEDPROBE $1 FAIL physmem-read rc=$RC (2 /dev/pmic failed, 6 refused)"
	return 1
}

# One sample: five reads, then one awk run that prints the decoded lines. Runs in a subshell.
sample_one() {
	RAW=""
	rs 0e8 1 || { failed "$1"; return 1; }
	rs 12d 2 || { failed "$1"; return 1; }
	rs 130 4 || { failed "$1"; return 1; }
	rs 13c 12 || { failed "$1"; return 1; }
	rs 278 7 || { failed "$1"; return 1; }
	print -r - "$RAW" | awk -v tag="$1" -v regs="$REGS" "$AWKLIB"'
		$1 == "PHYSMEM" && $2 == "ssbi" && substr($3, 1, 2) == "0x" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			if (v != "NOVALUE" && $NF != "status=0") v = "SERVER-ERROR"
			p[$3] = v
			next
		}
		function r(a) { return (a in p) ? p[a] : "NOVALUE" }
		function rgb(v) { return okhex(v) ? "r=" bit(v, 2) " g=" bit(v, 1) " b=" bit(v, 0) : "r=? g=? b=?" }
		END {
			n = split(regs, a, " ")
			line = ""
			for (k = 1; k <= n; k++) {
				line = line " " a[k] "=" r(a[k])
				if (!okhex(r(a[k]))) bad = bad " " a[k]
			}
			print "LEDPROBE " tag " raw" line
			if (bad != "") { print "LEDPROBE " tag " FAIL no value for" bad; exit 1 }
			print "LEDPROBE " tag " model value=" r("0x0e8") " pm8922=" (r("0x0e8") == "0x0a" ? 1 : 0)
			print "LEDPROBE " tag " rgb cntl1=" r("0x12d") " " rgb(r("0x12d")) " cntl2=" r("0x12e") " " rgb(r("0x12e"))
			c0 = r("0x13c"); c1 = r("0x13d"); c2 = r("0x13e"); c3 = r("0x13f"); c4 = r("0x140"); c5 = r("0x141"); c6 = r("0x142")
			size9 = bit(c5, 0)
			pwm = size9 ? bit(c4, 7) * 256 + bits(c3, 0, 8) : bits(c3, 0, 6)
			print "LEDPROBE " tag " lpg low_en=" r("0x130") " high_en=" r("0x144") " bank_sel=" r("0x143") " bank=" bits(r("0x143"), 0, 3) \
				" ctl0=" c0 " ctl1=" c1 " ctl2=" c2 " ctl3=" c3 " ctl4=" c4 " ctl5=" c5 " ctl6=" c6 \
				" output_en=" bit(c0, 3) " pwm_en=" bit(c0, 2) " ramp_en=" bit(c0, 1) " ramp_start=" bit(c0, 0) \
				" bypass_lut=" bit(c1, 6) " lut_hi=" bits(c1, 0, 6) " loop=" bit(c2, 7) " lut_lo=" bits(c2, 0, 6) \
				" clk=" bits(c4, 5, 2) " prediv=" bits(c4, 3, 2) " exp=" bits(c4, 0, 3) " size=" (size9 ? 9 : 6) " pwm_value=" pwm \
				" lut_cfg0=" r("0x145") " lut_cfg1=" r("0x146") " test=" r("0x147")
			print "LEDPROBE " tag " pm8921_sinks led0=" r("0x131") " led1=" r("0x132") " led2=" r("0x133") " (no such sinks on a PM8922)"
			print "LEDPROBE " tag " kpdbl current=" r("0x278") " select=" r("0x27b") " bank=" bits(r("0x27b"), 0, 2) " scan=" r("0x27c") \
				" module=" r("0x27e") " block_on=" bit(r("0x27e"), 7)
		}'
}

st_sample() {
	L=$1
	K=${2:-10}
	P=${3:-1}
	case $K in '' | *[!0-9]*) K=10 ;; esac
	case $P in '' | *[!0-9]*) P=1 ;; esac
	[ "$K" -ge 1 ] && [ "$K" -le 120 ] || K=10
	[ "$P" -le 10 ] || P=1
	say "LEDPROBE note label=$L samples=$K pause=$P: keep the LED as it should be for this run (dark, lit or blinking) until the verdict"
	ACC=""
	i=1
	while [ $i -le $K ]; do
		OUTS=$(sample_one "$L sample=$i/$K")
		src=$?
		[ -n "$OUTS" ] && print -r - "$OUTS"
		if [ $src != 0 ]; then
			say "LEDPROBE VERDICT sample stopped at sample $i"
			return 1
		fi
		ACC="$ACC
$OUTS"
		[ $i -lt $K ] && [ "$P" -gt 0 ] && /usr/bin/sleep "$P"
		i=$((i + 1))
	done
	print -r - "$ACC" | awk -v tag="$L" -v regs="$REGS" '
		$4 == "raw" {
			for (i = 5; i <= NF; i++) {
				split($i, kv, "=")
				key = kv[1] SUBSEP kv[2]
				if (!(key in c)) order[kv[1]] = order[kv[1]] "," kv[2]
				c[key]++
			}
		}
		END {
			n = split(regs, a, " ")
			for (k = 1; k <= n; k++) {
				m = split(substr(order[a[k]], 2), v, ",")
				s = ""
				for (j = 1; j <= m; j++) s = s (j == 1 ? "" : ",") v[j] ":" c[a[k] SUBSEP v[j]]
				print "LEDPROBE " tag " summary reg=" a[k] " values=" s (m == 1 ? "" : " CHANGES")
			}
		}'
	say "LEDPROBE VERDICT sample ok"
	return 0
}

st_check() {
	awk_selftest || return 1
	if [ -f "$Q" ]; then
		say "LEDPROBE check physmem-read present cksum=$(file_cksum) expected=${WANT_CKSUM:-none}"
		"$PT" -t "$Q" > /dev/null 2>&1
		say "LEDPROBE check trust query rc=$? (0 = trusted)"
	else
		say "LEDPROBE check physmem-read missing at $Q"
	fi
	say "LEDPROBE VERDICT check ok"
	return 0
}

st_lastlog() {
	if [ -f "$LOG" ]; then
		awk '{ l[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (0 < i) print "LEDPROBE lastlog " l[i % 8] }' "$LOG"
	else
		say "LEDPROBE lastlog no $LOG"
	fi
	return 0
}

main() {
	case ${1:-} in
	check) st_check ;;
	sample) oklabel "${2:-}" && pre && st_sample "$2" "${3:-}" "${4:-}" ;;
	lastlog) st_lastlog ;;
	*) say "usage: sh -s check|sample LABEL [count] [pause]|lastlog, script on standard input"; return 2 ;;
	esac
}

main "$@" < /dev/null
