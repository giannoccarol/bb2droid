#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only search for the switch of the speaker amplifier of a BlackBerry Classic running stock
# BB10: samples every TLMM pin, every PM GPIO and MPP, the codec and supply rails and the first
# words of the RPM status page, so that runs taken while the phone is quiet, while BB10 plays a
# sound through the speaker and after can be compared on the host with amp-finder-diff.py.
# Runs on the phone as root, fed on standard input:
#
#   ssh <phone> 'BB2DROID_AUDIO_PROBE_CKSUM=<sum> sh -s <stage> [args]' < tools/audio-probe/bb10-amp-finder.sh
#
# BB2DROID_AUDIO_PROBE_CKSUM is the checksum of the physmem-read binary you built and copied to
# the phone, as printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Nothing is executed unless the file on the phone has it.
#
# stage
#   check                                  physmem-read present, its checksum and trust state, awk
#                                          self-test. Reads no hardware
#   sample <label> [count=5] [pause=1]     count samples (1-60), pause seconds apart (0-10; 0 =
#                                          back to back). label is one word of a-z, 0-9 and '-'
#                                          (quiet, playing, after, ...); it starts every line.
#                                          Each sample is 11 physmem-read runs:
#                                            tlmm 0 151      GPIO_CFGn and GPIO_IN_OUTn of every
#                                                            TLMM pin
#                                            ssbi 150 44     PM GPIO 1-44 (0x150 + n - 1)
#                                            ssbi 050 12     MPP 1-12 (0x050 + n - 1)
#                                            ssbi <a> 1      seven regulator control registers,
#                                                            listed at REGS below
#                                            peek 00108000 32  RPM status page, words 0-31
#   lastlog                                last 8 lines of amp-finder.log on the phone (where a hung
#                                          run stopped)
#
# Rules
#   - Nothing is written to a register, to RAM or to the PMIC. Every read goes through the peek,
#     tlmm and ssbi subcommands of /var/rootdata/bb2droid/physmem-read (read-only mappings; for
#     the PMIC the single "read byte" devctl). Nothing outside the list above is read; the
#     SLIMbus block (0x28080000) is never read.
#   - A PM GPIO register shows the bank that the last writer selected, and selecting another bank
#     is a write. So only that bank is decoded: the output level of a PM GPIO is visible only in
#     the samples where its register shows bank 1.
#   - Regulator control registers are read, their test registers are not (a test register shows
#     the bank last selected too). So an LDO's voltage range, an SMPS's mode and pin control are
#     not known; the enable bit is decoded where the control register holds it.
#   - physmem-read is not executed unless it is registered with PathTrust. This script does not
#     register it: use the trust stage of tools/register-dump/device-regdump.sh once per boot.
#
# Output: one item per line, AMPFIND <label> sample=<i>/<n> <kind> key=value ..., kind one of
#   tlmm    gpio func dir pull drv oe in out   (physmem-read's own decoded line)
#   pmgpio  gpio raw bank, then the fields of that bank (pm8xxx-gpio.c)
#   mpp     mpp raw type level control and what the control means for that type (pm8xxx-mpp.c)
#   reg     name type raw and the decoded control byte (pm8xxx-regulator.c)
#   rpm     word name value   (word n of the status page is MSM_RPM_8960_STATUS_ID n, rpm-8960.h)
# Item lines carry pin numbers, names and values, no addresses. After the last sample:
# AMPFIND VERDICT sample ok. A failed read stops the run: the raw physmem-read lines of that run,
# AMPFIND <label> sample=<i>/<n> FAIL physmem-read rc=<rc>, AMPFIND VERDICT sample stopped.
# Left on the phone: /var/rootdata/bb2droid/amp-finder.log (the raw physmem-read lines, written
# with O_SYNC, some 35 KB per sample; after a hang its last line, ending in '=', names the
# address).
#
# Addresses, from the msm-3.4 base tree:
#   PM GPIO: SSBI_REG_ADDR_GPIO_BASE 0x150, drivers/gpio/pm8xxx-gpio.c; 44 pins, PM8921_NR_GPIOS
#     in include/linux/mfd/pm8xxx/pm8921.h
#   MPP: REG_MPP_BASE 0x050, drivers/mfd/pm8921-core.c; 12, PM8921_NR_MPPS
#   REGS: regulator_data of drivers/mfd/pm8921-core.c (a PM8922 uses it unchanged), consumers
#     from arch/arm/mach-msm/board-8960-regulator.c:
#       l25 0x0DE NLDO1200  codec digital and 1.2 V analogue supply (VDDD_CDC_D, CDC_VDDA_A_1P2V)
#       s4  0x1E8 SMPS      codec I/O, charge pump, RX and TX analogue (VDDIO_CDC, CDC_VDD_CP, ...)
#       l9  0x0BE PLDO      headset chip
#       l26 0x0E0 NLDO1200  DSP boot rail
#       ncp 0x090 NCP       negative charge pump
#       usb_otg 0x06E, hdmi_mvs 0x070 VS300: the two switches fed by the external 5 V supply
#     PM8921 has no boost regulator (BOOST 0x04B exists on PM8917 only); the external 5 V supply
#     itself is switched by MPP 7 on the reference board (ext_5v, board-8960-regulator.c), which
#     the MPP read covers.
#   RPM status page: MSM8960_RPM_PHYS 0x00108000 (msm_iomap-8960.h), page offset 0
#     (devices-8960.c), word n = id n (rpm.c msm_rpm_read()).

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/amp-finder.log
PT=/proc/boot/pathtrust
WANT_CKSUM=${BB2DROID_AUDIO_PROBE_CKSUM:-}
REGS="0de 1e8 0be 0e0 090 06e 070"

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

# rs <SSBI address, hex> <count>: PMIC bytes.
rs() {
	OUT=$("$Q" -l "$LOG" ssbi "$1" "$2" 2>&1)
	RC=$?
	RAW="$RAW
$OUT"
	return $RC
}

awk_selftest() {
	t=$(print -r - "PHYSMEM ssbi 0x161 reg = 0xb4 status=0" | awk "$AWKLIB"'
		{ v = $6; print okhex(v) bits(v, 4, 3) bits(v, 2, 2) bit(v, 0) ":" bit("0x80000000", 31) bits("0x0001b000", 12, 8) }')
	if [ "$t" != "1310:127" ]; then
		say "AMPFIND FAIL awk self-test failed: '$t' (expected '1310:127'); stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "AMPFIND FAIL $Q is missing. Copy physmem-read there first"
		return 1
	fi
	if [ -z "$WANT_CKSUM" ]; then
		say "AMPFIND FAIL no checksum given. Pass BB2DROID_AUDIO_PROBE_CKSUM with the cksum of the physmem-read you built"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "AMPFIND FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary you built; not executed"
		return 1
	fi
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "AMPFIND FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run the trust stage of tools/register-dump/device-regdump.sh first"
		return 1
	fi
	return 0
}

# The label starts every line: one word, so that the host can tell the runs apart.
oklabel() {
	case $1 in
	'' | *[!a-z0-9-]*)
		say "AMPFIND FAIL label '$1' refused: one word of a-z, 0-9 and '-', such as quiet, playing or after"
		return 1 ;;
	esac
	if [ ${#1} -gt 32 ]; then
		say "AMPFIND FAIL label '$1' refused: 32 characters at most"
		return 1
	fi
	return 0
}

# The output of the physmem-read run that failed, and why the sample stops.
failed() {
	print -r - "$OUT" | awk -v tag="$1" '{ print "AMPFIND " tag " raw " $0 }'
	say "AMPFIND $1 FAIL physmem-read rc=$RC (4 read fault, 2 mapping or /dev/pmic failed, 6 refused)"
	return 1
}

# One sample: every read, then one awk run that prints the decoded lines. Runs in a subshell.
sample_one() {
	RAW=""
	tl 0 151 || { failed "$1"; return 1; }
	rs 150 44 || { failed "$1"; return 1; }
	rs 050 12 || { failed "$1"; return 1; }
	for a in $REGS; do
		rs $a 1 || { failed "$1"; return 1; }
	done
	rd 00108000 32 || { failed "$1"; return 1; }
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
		function pmgpio(n, v,   b, s, w) {
			b = bits(v, 4, 3)
			if (b == 0) { split("vph bb s4 l15 l4 l3 l17 7", w, " "); s = "vin=" w[bits(v, 1, 3) + 1] " mode_enable=" bit(v, 0) }
			else if (b == 1) { split("in in/out out off", w, " "); s = "mode=" w[bits(v, 2, 2) + 1] " buffer=" (bit(v, 1) ? "open-drain" : "cmos") " value=" bit(v, 0) }
			else if (b == 2) { split("up-30uA up-1.5uA up-31.5uA up-1.5uA-30uA down none 6 7", w, " "); s = "pull=" w[bits(v, 1, 3) + 1] }
			else if (b == 3) { split("none high medium low", w, " "); s = "strength=" w[bits(v, 2, 2) + 1] " pin=" (bit(v, 0) ? "disabled" : "enabled") }
			else if (b == 4) { split("normal paired func1 func2 dtest1 dtest2 dtest3 dtest4", w, " "); s = "function=" w[bits(v, 1, 3) + 1] }
			else if (b == 5) s = "int_polarity_not_inverted=" bit(v, 3)
			else s = "fields=undefined"
			print "AMPFIND " tag " pmgpio gpio=" n " raw=" v " bank=" b " " s
		}
		function mpp(n, v,   ty, lv, ct, s, w) {
			ty = bits(v, 5, 3); lv = bits(v, 2, 3); ct = bits(v, 0, 2)
			split("d_input d_output d_bidir a_input a_output sink dtest_sink dtest_output", w, " ")
			s = "type=" w[ty + 1] " level=" lv
			if (ty <= 2 || ty == 7) { split("0 s4 2 l15 l17 5 6 vph", w, " "); s = s " supply=" w[lv + 1] }
			s = s " control=" ct
			if (ty == 0) { split("int dbus1 dbus2 dbus3", w, " "); s = s " input_to=" w[ct + 1] }
			else if (ty == 1) { split("low high mpp inverted-mpp", w, " "); s = s " output=" w[ct + 1] }
			else if (ty == 2) { split("1k open 10k 30k", w, " "); s = s " pullup=" w[ct + 1] }
			else if (ty == 4 || ty == 5) { split("off on mpp-high mpp-low", w, " "); s = s " switch=" w[ct + 1] }
			print "AMPFIND " tag " mpp mpp=" n " raw=" v " " s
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
		function reg(name, type, v,   s) {
			if (type == "pldo") s = "enable=" bit(v, 7) " pull_down=" bit(v, 6) " lpm=" bit(v, 5) " vprog=" bits(v, 0, 5)
			else if (type == "nldo1200") s = "enable=" bit(v, 7) " range=" (bit(v, 6) ? "low" : "high") " vprog=" bits(v, 0, 6) \
				" uv_if_advanced=" (bit(v, 6) ? 375000 + bits(v, 0, 6) * 6250 : 750000 + bits(v, 0, 6) * 12500)
			else if (type == "smps") s = "enable_if_advanced=" (bits(v, 6, 2) != 0) " enable_if_legacy=" bit(v, 7) \
				" uv_if_advanced=" smps_adv(v) " uv_if_legacy=" smps_leg(v)
			else if (type == "ncp") s = "enable=" bit(v, 7) " vprog=" bits(v, 0, 5) " uv=" (1500000 + bits(v, 0, 5) * 50000)
			else if (type == "vs300") s = "enable=" (bits(v, 6, 2) != 0) " pull_down=" bit(v, 5) " mode=" bits(v, 3, 2)
			print "AMPFIND " tag " reg name=" name " type=" type " raw=" v " " s
		}
		END {
			split("0x0de 0x1e8 0x0be 0x0e0 0x090 0x06e 0x070", ra, " ")
			split("l25 s4 l9 l26 ncp usb_otg hdmi_mvs", rn, " ")
			split("nldo1200 smps pldo nldo1200 ncp vs300 vs300", rt, " ")
			split("version_major version_minor version_build supported_resources_0 supported_resources_1 " \
				"supported_resources_2 reserved_supported_resources_0 sequence rpm_ctl cxo_clk pxo_clk " \
				"apps_fabric_clk system_fabric_clk mm_fabric_clk daytona_fabric_clk sfpb_clk cfpb_clk " \
				"mmfpb_clk ebi1_clk apps_fabric_cfg_halt apps_fabric_cfg_clkmod apps_fabric_cfg_ioctl " \
				"apps_fabric_arb sys_fabric_cfg_halt sys_fabric_cfg_clkmod sys_fabric_cfg_ioctl " \
				"system_fabric_arb mmss_fabric_cfg_halt mmss_fabric_cfg_clkmod mmss_fabric_cfg_ioctl " \
				"mm_fabric_arb pm8921_s1_0", wn, " ")
			miss = ""
			if (nt != 152) miss = miss " tlmm=" nt "/152"
			for (n = 1; n <= 44; n++) if (!okhex(p[sprintf("0x%03x", 335 + n)])) miss = miss " pmgpio=" n
			for (n = 1; n <= 12; n++) if (!okhex(p[sprintf("0x%03x", 79 + n)])) miss = miss " mpp=" n
			for (k = 1; k <= 7; k++) if (!okhex(p[ra[k]])) miss = miss " reg=" rn[k]
			for (w = 0; w < 32; w++) if (!okhex(r[sprintf("0x%08x", 1081344 + 4 * w)])) miss = miss " rpm=" w
			if (miss != "") { print "AMPFIND " tag " FAIL not read or not understood:" miss; exit 1 }
			for (k = 1; k <= nt; k++) { x = t[k]; sub(/^PHYSMEM tlmm /, "", x); print "AMPFIND " tag " tlmm " x }
			for (n = 1; n <= 44; n++) pmgpio(n, p[sprintf("0x%03x", 335 + n)])
			for (n = 1; n <= 12; n++) mpp(n, p[sprintf("0x%03x", 79 + n)])
			for (k = 1; k <= 7; k++) reg(rn[k], rt[k], p[ra[k]])
			for (w = 0; w < 32; w++) print "AMPFIND " tag " rpm word=" w " name=" wn[w + 1] " value=" r[sprintf("0x%08x", 1081344 + 4 * w)]
		}'
}

st_sample() {
	L=$1
	K=${2:-5}
	P=${3:-1}
	case $K in '' | *[!0-9]*) K=5 ;; esac
	case $P in '' | *[!0-9]*) P=1 ;; esac
	[ "$K" -ge 1 ] && [ "$K" -le 60 ] || K=5
	[ "$P" -le 10 ] || P=1
	say "AMPFIND note label=$L samples=$K pause=$P: keep the speaker playing for a 'playing' run and the phone quiet otherwise"
	i=1
	while [ $i -le $K ]; do
		LINES=$(sample_one "$L sample=$i/$K")
		r=$?
		[ -n "$LINES" ] && print -r - "$LINES"
		if [ $r != 0 ]; then
			say "AMPFIND VERDICT sample stopped at sample $i"
			return 1
		fi
		[ $i -lt $K ] && [ "$P" -gt 0 ] && /usr/bin/sleep "$P"
		i=$((i + 1))
	done
	say "AMPFIND VERDICT sample ok"
	return 0
}

st_check() {
	awk_selftest || return 1
	if [ -f "$Q" ]; then
		say "AMPFIND check physmem-read present cksum=$(file_cksum) expected=${WANT_CKSUM:-none}"
		"$PT" -t "$Q" > /dev/null 2>&1
		say "AMPFIND check trust query rc=$? (0 = trusted)"
	else
		say "AMPFIND check physmem-read missing at $Q"
	fi
	say "AMPFIND VERDICT check ok"
	return 0
}

st_lastlog() {
	if [ -f "$LOG" ]; then
		awk '{ l[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (0 < i) print "AMPFIND lastlog " l[i % 8] }' "$LOG"
	else
		say "AMPFIND lastlog no $LOG"
	fi
	return 0
}

main() {
	case ${1:-} in
	check) st_check ;;
	sample) oklabel "${2:-}" && pre && st_sample "$2" "${3:-}" "${4:-}" ;;
	lastlog) st_lastlog ;;
	*) say "usage: sh -s check|sample LABEL [count] [pause]|lastlog < bb10-amp-finder.sh"; return 2 ;;
	esac
}

main "$@" < /dev/null
