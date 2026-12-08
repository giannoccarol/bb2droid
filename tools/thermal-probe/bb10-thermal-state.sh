#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the SoC temperature sensors of a BlackBerry Classic running stock BB10: the
# TSENS registers as BB10 runs them, the TSENS calibration bytes in the fuses (QFPROM), and the
# PMIC over-temperature alarm. The values to compare with what the Linux kernel reads after the
# handoff (docs/hardware/thermal.md). Runs on the phone as root, fed on standard input:
#
#   ssh <phone> 'BB2DROID_THERMAL_PROBE_CKSUM=<sum> sh -s <stage> [args]' < tools/thermal-probe/bb10-thermal-state.sh
#
# BB2DROID_THERMAL_PROBE_CKSUM is the checksum of the physmem-read binary you built and copied to
# the phone, as printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Nothing is executed unless the file on the phone has it.
#
# stage
#   check                            physmem-read present, its checksum and trust state, awk
#                                    self-test. Reads no hardware
#   fuses                            the ten TSENS calibration bytes, one byte at a time:
#                                    QFPROM 0x00700404-0x00700408 and spare 0x00700414-0x00700418
#                                    (the reads of tsens_calib_sensors8960() in msm8960_tsens.c),
#                                    the byte the kernel picks for each sensor (the spare one when
#                                    it is not 0) and the q20_tsens_cal= word they give
#   tsens [count=5] [pause=2] [cal]  count samples (1-60), pause seconds apart (0-10). Each reads
#                                    TSENS_CNTL 0x00903620, THRESHOLD 0x00903624, S0-S4_STATUS
#                                    0x00903628-0x00903638, INT_STATUS 0x0090363C, CONFIG
#                                    0x00903640, and PM8922 TEMP_ALARM_CTRL 0x01B over /dev/pmic.
#                                    cal is the five bytes of the fuses stage joined with commas
#                                    (decimal): then each code is also shown in degrees,
#                                    30 C + (code - cal) * 0.910 C
#   pps                              exploratory: the PPS objects under /pps/services and
#                                    /pps/system (two levels) whose name has therm, temp or batt
#                                    in it, first 40 lines each. Which object holds BB10's own
#                                    SoC temperature is not known
#   lastlog                          last 8 lines of thermal-probe.log on the phone (where a hung
#                                    run stopped)
#
# Rules
#   - Nothing is written to a register, to RAM, to the fuses or to the PMIC. Every read goes
#     through the peek and ssbi subcommands of /var/rootdata/bb2droid/physmem-read (read-only
#     mappings; for the PMIC the single "read byte" devctl).
#   - The fuse reads are the first reads of QFPROM on this phone from a BB10 process. They run
#     in user mode: on this SoC some blocks answer an unprivileged read with a constant instead
#     of their contents (the Krait ACC and SAW2 blocks do), so compare the bytes with what the
#     kernel reads in kernel mode ("echo fuse > /proc/q20_batt") before trusting either. A read
#     that a protection unit refuses may end in a fault (rc=4) or reset the phone into BB10.
#   - physmem-read is not executed unless it is registered with PathTrust. This script does not
#     register it: use the trust stage of tools/register-dump/device-regdump.sh once per boot.
#
# Output: one item per line, THERMALPROBE <what> key=value ...
# Left on the phone: /var/rootdata/bb2droid/thermal-probe.log (the raw physmem-read lines, written
# with O_SYNC; after a hang its last line, ending in '=', names the address).

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/thermal-probe.log
PT=/proc/boot/pathtrust
WANT_CKSUM=${BB2DROID_THERMAL_PROBE_CKSUM:-}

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
function degc(code, cal) { return sprintf("%.1f", 30 + (code - cal) * 0.91) }
'

say() { print -r - "$*"; }

# rd <physical address, hex without 0x> <count> [width 4|1]: one physmem-read peek, raw lines appended to RAW.
rd() {
	OUT=$("$Q" -l "$LOG" peek "$1" "$2" "${3:-4}" 2>&1)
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
	t=$(print -r - "PHYSMEM rd 0x00903628 peek = 0x00000a6f" | awk "$AWKLIB"'
		{ v = $NF; print okhex(v) bits(v, 0, 8) ":" degc(bits(v, 0, 8), 100) ":" bits("0x5a", 0, 8) }')
	if [ "$t" != "1111:40.0:90" ]; then
		say "THERMALPROBE FAIL awk self-test failed: '$t' (expected '1111:40.0:90'); stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "THERMALPROBE FAIL $Q is missing. Copy physmem-read there first"
		return 1
	fi
	if [ -z "$WANT_CKSUM" ]; then
		say "THERMALPROBE FAIL no checksum given. Pass BB2DROID_THERMAL_PROBE_CKSUM with the cksum of the physmem-read you built"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "THERMALPROBE FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary you built; not executed"
		return 1
	fi
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "THERMALPROBE FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run the trust stage of tools/register-dump/device-regdump.sh first"
		return 1
	fi
	return 0
}

failed() {
	print -r - "$OUT" | awk -v tag="$1" '{ print "THERMALPROBE " tag " raw " $0 }'
	say "THERMALPROBE $1 FAIL physmem-read rc=$RC (4 read fault, 2 mapping or /dev/pmic failed, 6 refused)"
	return 1
}

# The values of the "PHYSMEM rd" and "PHYSMEM ssbi" lines of RAW, as r[address] and p[address].
PARSE='
$1 == "PHYSMEM" && $2 == "rd" {
	v = "NOVALUE"
	for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
	r[$3] = v
	next
}
$1 == "PHYSMEM" && $2 == "ssbi" && substr($3, 1, 2) == "0x" {
	v = "NOVALUE"
	for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
	if (v != "NOVALUE" && $NF != "status=0") v = "SERVER-ERROR"
	p[$3] = v
	next
}
'

st_fuses() {
	RAW=""
	rd 00700404 5 1 || { failed fuses; return 1; }
	rd 00700414 5 1 || { failed fuses; return 1; }
	print -r - "$RAW" | awk "$AWKLIB$PARSE"'
		END {
			split("0x00700404 0x00700405 0x00700406 0x00700407 0x00700408", ma, " ")
			split("0x00700414 0x00700415 0x00700416 0x00700417 0x00700418", sa, " ")
			bad = 0; same = 1
			for (i = 1; i <= 5; i++) {
				m = r[ma[i]]; s = r[sa[i]]
				if (!okhex(m) || !okhex(s)) { print "THERMALPROBE fuses FAIL byte " i - 1 " not read"; exit 1 }
				c = bits(s, 0, 8) ? bits(s, 0, 8) : bits(m, 0, 8)
				if (c == 0 || c == 255) bad++
				if (1 < i && c != first) same = 0
				if (i == 1) first = c
				mains = mains (1 < i ? "," : "") m; spares = spares (1 < i ? "," : "") s
				cal = cal (1 < i ? "," : "") c
				print "THERMALPROBE fuses sensor=" i - 1 " main=" m " spare=" s " used=" c " (" (bits(s, 0, 8) ? "spare" : "main") ")"
			}
			print "THERMALPROBE fuses main=" mains " spare=" spares " cal=" cal
			if (bad) print "THERMALPROBE fuses VERDICT " bad " byte(s) 0 or 0xff: not usable as calibration"
			else if (same) print "THERMALPROBE fuses VERDICT five equal bytes: possible, but also what a read that returns a constant gives; compare with the kernel read"
			else print "THERMALPROBE fuses VERDICT usable-looking; kernel word q20_tsens_cal=" cal
		}'
}

# One TSENS sample: every read, then one awk run that prints the decoded lines.
sample_one() {
	RAW=""
	rd 00903620 2 || { failed "$1"; return 1; }
	rd 00903628 5 || { failed "$1"; return 1; }
	rd 0090363c 2 || { failed "$1"; return 1; }
	rs 01b || { failed "$1"; return 1; }
	print -r - "$RAW" | awk -v tag="$1" -v cal="$2" "$AWKLIB$PARSE"'
		END {
			c = r["0x00903620"]; it = r["0x0090363c"]
			if (!okhex(c) || !okhex(it)) { print "THERMALPROBE " tag " FAIL TSENS not read"; exit 1 }
			print "THERMALPROBE " tag " tsens cntl=" c " enable=" bit(c, 0) " sw_rst=" bit(c, 1) " sensors_en=" bits(c, 3, 5) \
				" threshold=" r["0x00903624"] " int_status=" it " trdy=" bit(it, 7) " config=" r["0x00903640"]
			nc = split(cal, cb, ",")
			split("0x00903628 0x0090362c 0x00903630 0x00903634 0x00903638", sa, " ")
			line = ""
			for (i = 1; i <= 5; i++) {
				v = r[sa[i]]
				code = okhex(v) ? bits(v, 0, 8) : -1
				s = "code" i - 1 "=" code
				if (nc == 5 && 0 < code) s = s "/" degc(code, cb[i]) "C"
				line = line " " s
			}
			print "THERMALPROBE " tag " tsens" line (nc == 5 ? " (cal " cal ")" : " (no cal given: codes only)")
			t = p["0x01b"]
			if (okhex(t)) {
				th = 105 + 5 * bits(t, 2, 2)
				print "THERMALPROBE " tag " pmic temp_alarm_ctrl=" t " stage=" bits(t, 4, 2) " (0 = below " th " C; 1, 2, 3 = above " th ", " th + 20 ", " th + 40 " C)" \
					" st2_shutdown=" bit(t, 6) " st3_shutdown=" bit(t, 7)
			} else print "THERMALPROBE " tag " pmic temp_alarm_ctrl=" t
		}'
}

st_tsens() {
	K=${1:-5}
	P=${2:-2}
	C=${3:-}
	case $K in '' | *[!0-9]*) K=5 ;; esac
	case $P in '' | *[!0-9]*) P=2 ;; esac
	case $C in cal=*) C=${C#cal=} ;; esac
	case $C in *[!0-9,]*) say "THERMALPROBE note cal '$C' ignored: five decimal bytes joined with commas"; C="" ;; esac
	[ "$K" -ge 1 ] && [ "$K" -le 60 ] || K=5
	[ "$P" -le 10 ] || P=2
	say "THERMALPROBE note $K samples, $P s apart"
	i=1
	while [ $i -le $K ]; do
		sample_one "sample=$i/$K" "$C" || { say "THERMALPROBE VERDICT tsens stopped at sample $i"; return 1; }
		[ $i -lt $K ] && [ "$P" -gt 0 ] && /usr/bin/sleep "$P"
		i=$((i + 1))
	done
	say "THERMALPROBE VERDICT tsens ok"
	return 0
}

st_pps() {
	n=0
	for f in /pps/services/* /pps/services/*/* /pps/system/* /pps/system/*/*; do
		[ -f "$f" ] || continue
		case ${f#*/pps/} in
		*therm* | *temp* | *batt* | *Therm* | *Temp* | *Batt*) ;;
		*) continue ;;
		esac
		n=$((n + 1))
		say "THERMALPROBE pps object=$f"
		awk -v f="$f" 'NR <= 40 { print "THERMALPROBE pps " f " " $0 }' "$f" < /dev/null
	done
	say "THERMALPROBE VERDICT pps $n object(s)"
	return 0
}

st_check() {
	awk_selftest || return 1
	if [ -f "$Q" ]; then
		say "THERMALPROBE check physmem-read present cksum=$(file_cksum) expected=${WANT_CKSUM:-none}"
		"$PT" -t "$Q" > /dev/null 2>&1
		say "THERMALPROBE check trust query rc=$? (0 = trusted)"
	else
		say "THERMALPROBE check physmem-read missing at $Q"
	fi
	say "THERMALPROBE VERDICT check ok"
	return 0
}

st_lastlog() {
	if [ -f "$LOG" ]; then
		awk '{ l[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (0 < i) print "THERMALPROBE lastlog " l[i % 8] }' "$LOG"
	else
		say "THERMALPROBE lastlog no $LOG"
	fi
	return 0
}

main() {
	case ${1:-} in
	check) st_check ;;
	fuses) pre && st_fuses ;;
	tsens) pre && st_tsens "${2:-}" "${3:-}" "${4:-}" ;;
	pps) st_pps ;;
	lastlog) st_lastlog ;;
	*) say "usage: sh -s check|fuses|tsens [count] [pause] [cal]|pps|lastlog < bb10-thermal-state.sh"; return 2 ;;
	esac
}

main "$@" < /dev/null
