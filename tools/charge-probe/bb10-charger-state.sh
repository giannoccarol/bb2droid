#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only look at the PM8922 charger of a BlackBerry Classic running stock BB10: the registers
# board-q20-batt.c reads after the handoff, read here while BB10's battmgr is still in charge, so
# that the two can be compared ("charger-found" in /proc/q20_batt). Runs on the phone as root,
# fed on standard input:
#
#   ssh <phone> 'BB2DROID_CHARGE_PROBE_CKSUM=<sum> sh -s <stage> [args]' < tools/charge-probe/bb10-charger-state.sh
#
# BB2DROID_CHARGE_PROBE_CKSUM is the checksum of the physmem-read binary you built and copied to
# the phone, as printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Nothing is executed unless the file on the phone has it.
#
# stage
#   check                          physmem-read present, its checksum and trust state, awk
#                                  self-test. Reads no hardware
#   sample [count=3] [pause=10]    count samples (1-120), pause seconds apart (0-600). Each sample
#                                  reads 25 PM8922 registers through physmem-read ssbi:
#                                    0x0E8 (model), 0x004-0x007 (input path, USB current limit,
#                                    system configuration), 0x204 CHG_CNTRL, 0x205 IBAT_MAX,
#                                    0x20A COMPARATOR_OVERRIDE, 0x210-0x21D (IBAT_SAFE, trickle,
#                                    CHG_CNTRL_2, VBAT_DET, ITERM, CHG_CNTRL_3, VIN_MIN, TWDOG,
#                                    TTRKL, TEMP_THRESH, TCHG, OVP), 0x220 VDD_MAX, 0x221
#                                    VDD_SAFE, 0x222
#   lastlog                        last 8 lines of charge-probe.log on the phone
#
# Rules
#   - Nothing is written to a register, to RAM or to the PMIC. Every read goes through the ssbi
#     subcommand of /var/rootdata/bb2droid/physmem-read (the single "read byte" devctl of
#     /dev/pmic). The interrupt status blocks are not read: that takes a block select write.
#   - 0x20A is banked: a read shows the bank its last writer selected (bits 4:2; 6 = hot, 7 = cold
#     in pm8921-charger.c), and selecting another bank is a write. So only that bank is decoded.
#   - physmem-read is not executed unless it is registered with PathTrust. This script does not
#     register it: use the trust stage of tools/register-dump/device-regdump.sh once per boot.
#
# Output: one item per line, CHGPROBE <what> key=value ... Fields are decoded with the encodings
# of pm8921-charger.c; everything else is printed raw. The raw line has the format of the
# "charger-found:" line of /proc/q20_batt (without 0x20A, which the kernel does not read).
# Left on the phone: /var/rootdata/bb2droid/charge-probe.log (the raw physmem-read lines).

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/charge-probe.log
PT=/proc/boot/pathtrust
WANT_CKSUM=${BB2DROID_CHARGE_PROBE_CKSUM:-}

AWKLIB='
function hx(s,   i, v, c) {
	if (substr(s, 1, 2) != "0x" || length(s) < 3) return -1
	v = 0
	for (i = 3; i <= length(s); i++) {
		c = index("0123456789abcdef", substr(s, i, 1))
		if (c == 0) return -1
		v = v * 16 + c - 1
	}
	return v
}
function b(v, n) { return int(v / 2 ^ n) % 2 }
function f(v, lo, n) { return int(v / 2 ^ lo) % 2 ^ n }
'

say() { print -r - "$*"; }

# rs <SSBI address, hex> <count>: PMIC bytes, raw lines appended to RAW.
rs() {
	OUT=$("$Q" -l "$LOG" ssbi "$1" "$2" 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

awk_selftest() {
	t=$(print -r - "0xb7 0x26 0x11" | awk "$AWKLIB"'
		{ print hx($1) ":" f(hx($1), 0, 7) * 20 + 3240 + b(hx($1), 7) * 10 ":" f(hx($2), 0, 7) * 20 + 3240 ":" f(hx($3), 0, 6) * 50 + 225 }')
	if [ "$t" != "183:4350:4000:1075" ]; then
		say "CHGPROBE FAIL awk self-test failed: '$t' (expected '183:4350:4000:1075'); stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "CHGPROBE FAIL $Q is missing. Copy physmem-read there first"
		return 1
	fi
	if [ -z "$WANT_CKSUM" ]; then
		say "CHGPROBE FAIL no checksum given. Pass BB2DROID_CHARGE_PROBE_CKSUM with the cksum of the physmem-read you built"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "CHGPROBE FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary you built; not executed"
		return 1
	fi
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "CHGPROBE FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run the trust stage of tools/register-dump/device-regdump.sh first"
		return 1
	fi
	return 0
}

failed() {
	print -r - "$OUT" | awk -v tag="$1" '{ print "CHGPROBE " tag " raw-output " $0 }'
	say "CHGPROBE $1 FAIL physmem-read rc=$RC (2 /dev/pmic failed, 6 refused)"
	return 1
}

sample_one() {
	RAW=""
	rs 0e8 1 || { failed "$1"; return 1; }
	rs 004 4 || { failed "$1"; return 1; }
	rs 204 2 || { failed "$1"; return 1; }
	rs 20a 1 || { failed "$1"; return 1; }
	rs 210 14 || { failed "$1"; return 1; }
	rs 220 3 || { failed "$1"; return 1; }
	print -r - "$RAW" | awk -v tag="$1" "$AWKLIB"'
		$1 == "PHYSMEM" && $2 == "ssbi" && substr($3, 1, 2) == "0x" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			if (v != "NOVALUE" && $NF != "status=0") v = "SERVER-ERROR"
			p[substr($3, 3)] = v
			next
		}
		function r(a) { return hx(p[a]) }
		END {
			n = split("004 005 006 007 204 205 210 211 212 213 214 215 216 217 218 219 21a 21b 21c 21d 220 221 222 20a 0e8", order, " ")
			raw = ""
			for (k = 1; k <= n; k++) {
				if (r(order[k]) < 0) { print "CHGPROBE " tag " FAIL register 0x" order[k] " not read (" p[order[k]] ")"; exit 1 }
				if (k <= 23) raw = raw " " order[k] "=" substr(p[order[k]], 3)
			}
			print "CHGPROBE " tag " raw" raw
			split("100 500 700 850 900 1100 1300 1500", iusb, " ")
			v = r("20a")
			print "CHGPROBE " tag " charger model=" p["0e8"] " (0x0a = PM8922)" \
				" usb_active=" b(r("004"), 5) " dc_active=" b(r("004"), 6) " iusb_ma=" iusb[f(r("005"), 2, 3) + 1] \
				" charge_dis=" b(r("204"), 1) " vref_therm_force_on=" b(r("204"), 7) \
				" chg_en=" b(r("216"), 7) " usb_suspend=" b(r("216"), 2)
			print "CHGPROBE " tag " limits vdd_max_mv=" f(r("220"), 0, 7) * 20 + 3240 + b(r("220"), 7) * 10 \
				" vdd_safe_mv=" f(r("221"), 0, 7) * 20 + 3240 " ibat_max_ma=" f(r("205"), 0, 6) * 50 + 225 \
				" ibat_safe_ma=" f(r("210"), 0, 6) * 50 + 225 " vbatdet_mv=" f(r("213"), 0, 7) * 20 + 3240 \
				" iterm_ma=" f(r("215"), 0, 4) * 10 + 50 " vin_min_mv=" f(r("217"), 0, 5) * 100 + 3800 \
				" tchg_min=" (f(r("21b"), 0, 7) + 1) * 4 " ttrkl_min=" f(r("219"), 0, 6) + 1 " twdog=" p["218"]
			print "CHGPROBE " tag " temperature cold_thr=" b(r("212"), 1) " hot_thr=" b(r("212"), 0) " (pm8921_chg_cold_thr, _hot_thr)" \
				" temp_thresh=" p["21a"] " comp_override=" p["20a"] " shown_bank=" f(v, 2, 3) " (6 hot, 7 cold)" \
				" override=" b(v, 1) " forced=" b(v, 0)
		}'
}

st_sample() {
	K=${1:-3}
	P=${2:-10}
	case $K in '' | *[!0-9]*) K=3 ;; esac
	case $P in '' | *[!0-9]*) P=10 ;; esac
	[ "$K" -ge 1 ] && [ "$K" -le 120 ] || K=3
	[ "$P" -le 600 ] || P=10
	say "CHGPROBE note $K samples, $P s apart. Say in the notes whether the cable was in and what BB10 showed"
	ACC=""
	i=1
	while [ $i -le $K ]; do
		LINES=$(sample_one "sample=$i/$K")
		r=$?
		[ -n "$LINES" ] && print -r - "$LINES"
		if [ $r != 0 ]; then
			say "CHGPROBE VERDICT sample stopped at sample $i"
			return 1
		fi
		ACC="$ACC
$LINES"
		[ $i -lt $K ] && [ "$P" -gt 0 ] && /usr/bin/sleep "$P"
		i=$((i + 1))
	done
	print -r - "$ACC" | awk -v k="$K" '
		$3 == "raw" { for (i = 4; i <= NF; i++) { split($i, kv, "="); if (kv[1] in seen && seen[kv[1]] != kv[2]) moved[kv[1]] = 1; seen[kv[1]] = kv[2] } }
		END {
			m = ""
			for (a in moved) m = m " " a
			print "CHGPROBE summary samples=" k " registers_that_changed=" (m == "" ? "none" : substr(m, 2))
		}'
	say "CHGPROBE VERDICT sample ok"
	return 0
}

st_check() {
	awk_selftest || return 1
	if [ -f "$Q" ]; then
		say "CHGPROBE check physmem-read present cksum=$(file_cksum) expected=${WANT_CKSUM:-none}"
		"$PT" -t "$Q" > /dev/null 2>&1
		say "CHGPROBE check trust query rc=$? (0 = trusted)"
	else
		say "CHGPROBE check physmem-read missing at $Q"
	fi
	say "CHGPROBE VERDICT check ok"
	return 0
}

st_lastlog() {
	if [ -f "$LOG" ]; then
		awk '{ l[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (0 < i) print "CHGPROBE lastlog " l[i % 8] }' "$LOG"
	else
		say "CHGPROBE lastlog no $LOG"
	fi
	return 0
}

main() {
	case ${1:-} in
	check) st_check ;;
	sample) pre && st_sample "${2:-}" "${3:-}" ;;
	lastlog) st_lastlog ;;
	*) say "usage: sh -s check|sample [count] [pause]|lastlog < bb10-charger-state.sh"; return 2 ;;
	esac
}

main "$@" < /dev/null
