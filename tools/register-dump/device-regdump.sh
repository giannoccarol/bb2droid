#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Read-only register dump for a BlackBerry Classic running stock BB10. Runs on the phone as root,
# fed on standard input:
#
#   ssh <phone> 'BB2DROID_REGDUMP_CKSUM=<sum> sh -s <stage> [arg]' < tools/register-dump/device-regdump.sh
#
# BB2DROID_REGDUMP_CKSUM is the checksum of the physmem-read binary you built and copied to the phone, in the form
# printed by:   cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}'
# Every stage that would execute physmem-read compares the file on the phone with it first and refuses
# to run anything else. The check stage needs no checksum and prints the one it finds.
#
# stage                  what it reads                                                  screen
#   check                tool present, cksum, trust query, awk self-test; no hardware   any
#   trust                registers physmem-read with PathTrust as '!file' (once per boot,    any
#                        before its first execution)
#   clk [samples=5]      TLMM 97 and 0, MMCC clock gates and status, PM8922 L2, L10,    keep on
#                        GPIO 22
#   tlmm                 GPIO_CFG/IN_OUT/INTR_CFG 0-151, SDC pads, PS_HOLD, chip id     any
#   pmic                 PM8922 SSBI: regulators, MPP, GPIO, keypad, LED, vibrator      any
#   gsbi [samples=5]     the GCC clock registers of the GSBI blocks only (not the       any
#                        blocks themselves)
#   gsbi-ctrl [samples=5] one GSBIn_CTRL word each, only for a GSBI whose HCLK was on   any
#                        in every sample
#   dsi [samples=5]      DSI1 controller configuration registers and PHY, only while    must be on
#                        the gate is on
#   mdp [samples=5]      MDP4 configuration registers, pipes, DMA_P, only while the     must be on
#                        gate is on
#   smmu [samples=5]     SCTLR and TTBR0 of contexts 0 and 1 of the mdp0/mdp1 SMMUs,    must be on
#                        after the gate check
#   lm3585               never reads the LM3585 over I2C; collects what the stock       keep on
#                        backlight service reports (/dev/backlight, PPS, the bkltctl
#                        get functions, slog2info)
#   slog                 panel, touch, trackpad and board-revision lines from the       any
#                        stock log
#   lastlog              last 8 lines of regdump.log left on the phone (after a hang    any
#                        and a restart, to see where it stopped)
#
# Rules
#   - Nothing is written to a register, to RAM or to I2C. Every physical read goes through the
#     peek/tlmm/ssbi subcommands of /var/rootdata/bb2droid/physmem-read (read-only mappings; for the PMIC
#     the single "read byte" devctl). IMEM 0x2A03F000 is never read.
#   - Reading a block whose clock is off stalls the bus and hangs the phone. dsi/mdp/smmu re-read
#     the MMCC clock enable bits and halt bits immediately before every group of reads and read
#     only while they are on. If one is off, the stage stops there.
#     Remaining risk: the check and the read are separate physmem-read runs, so a clock that goes off
#     between them (one run's length) is not caught. That is why several samples one second apart
#     must all be on before a stage starts. Leave the screen alone while it runs and set a long
#     screen timeout.
#   - If physmem-read ends with a non-zero code the stage stops there (FAULT, mapping failure, PMIC
#     error).
#   - physmem-read is not executed before it is registered (trust). A file that was once executed while
#     untrusted stays refused for that boot even after registration, so every stage queries the
#     trust state before running it.
#
# Output (one item per line, read by regdump-compare.py on the host)
#   REGDUMP mmio <address> <value> <label>    one physical register word
#   REGDUMP ssbi <address> <value> <label>    one PM8922 SSBI byte
#   REGDUMP GATE <name> ...                   clock gate verdict (ok / off / bad)
#   REGDUMP REFUSED|FAIL|VERDICT ...          why a stage stopped, and its result
#   REGDUMP text <source>: <line>             text output of the lm3585 and slog stages
#   FAULT in place of a value means the read ended with a signal, NOVALUE that the output broke
#   off before the value was printed, SERVER-ERROR or DEVCTL-FAILED that the PMIC server refused.
# Left on the phone: /var/rootdata/bb2droid/regdump.log (the raw lines physmem-read writes with O_SYNC; if
#   the phone hangs, the last line ending in '=' names the address). No other file is created or
#   changed.

D=/var/rootdata/bb2droid
Q=$D/physmem-read
LOG=$D/regdump.log
PT=/proc/boot/pathtrust
BK=/proc/boot/bkltctl
WANT_CKSUM=${BB2DROID_REGDUMP_CKSUM:-}

# Shared awk functions. Hex strings are handled digit by digit to avoid large-number arithmetic (a 32-bit awk overflows in int()).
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
'

say() { print -r - "$*"; }

# rd <label> <physical address, hex without 0x> <word count>: one physmem-read peek. Sets RC, RAW, NORM (show prints).
rd() {
	RAW=$("$Q" -l "$LOG" peek "$2" "$3" 2>&1)
	RC=$?
	norm "$1"
	return $RC
}

# tl [first last]: physmem-read tlmm. GPIO_CFGn, GPIO_IN_OUTn.
tl() {
	if [ $# = 2 ]; then RAW=$("$Q" -l "$LOG" tlmm "$1" "$2" 2>&1); else RAW=$("$Q" -l "$LOG" tlmm 2>&1); fi
	RC=$?
	norm TLMM
	return $RC
}

# rs <label> <SSBI address, hex> <count>: one physmem-read ssbi.
rs() {
	RAW=$("$Q" -l "$LOG" ssbi "$2" "$3" 2>&1)
	RC=$?
	norm "$1"
	return $RC
}

# Turns raw physmem-read output (RAW) into "REGDUMP <kind> <address> <value> <label>" lines in NORM.
norm() {
	NORM=$(print -r - "$RAW" | awk -v tag="$1" '
		$1 == "PHYSMEM" && $2 == "rd" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			name = tag
			if (substr($4, 1, 5) == "GPIO_") name = $4
			print "REGDUMP mmio " $3 " " v " " name
			next
		}
		$1 == "PHYSMEM" && $2 == "ssbi" && substr($3, 1, 2) == "0x" && $4 != "refused:" {
			v = "NOVALUE"
			for (i = 4; i < NF; i++) if ($i == "=") { v = $(i + 1); break }
			if (v != "NOVALUE" && $NF != "status=0") v = "SERVER-ERROR"
			print "REGDUMP ssbi " $3 " " v " " tag
			next
		}
		$1 == "PHYSMEM" && ($2 == "begin" || $2 == "RESULT" || $2 == "tlmm") { next }
		$1 == "PHYSMEM" && $2 == "map-ro" && $NF == "calling" { next }
		$1 == "PHYSMEM" && $2 == "ssbi" && ($3 == "open" || substr($3, 1, 5) == "read=") { next }
		length($0) > 0 { print "REGDUMP note " $0 }')
}

show() { [ -n "$NORM" ] && print -r - "$NORM"; }

# Reads and prints at once. On failure prints the reason and returns non-zero.
rdp() {
	rd "$1" "$2" "$3"
	r=$?
	show
	[ $r = 0 ] || say "REGDUMP FAIL $1 pa=0x$2 count=$3 rc=$r (4 read fault, 2 mapping failed, 6 refused by the guard)"
	return $r
}

rsp() {
	rs "$1" "$2" "$3"
	r=$?
	show
	[ $r = 0 ] || say "REGDUMP FAIL $1 ssbi=0x$2 count=$3 rc=$r (2 /dev/pmic or devctl failed, 6 forbidden address)"
	return $r
}

awk_selftest() {
	t=$(print -r - "PHYSMEM rd 0x04000008 peek = 0x81000600" | awk -v tag=T.7 "$AWKLIB"'
		{ v = $NF; print okhex(v) bit(v, 9) bit(v, 10) bit(v, 18) bit(v, 24) bit(v, 31) okhex("0xzz") ":" sprintf("%08x", 8392712 + 16 * 97) ":" tag }')
	if [ "$t" != "1110110:00801618:T.7" ]; then
		say "REGDUMP FAIL awk self-test failed: '$t' (expected '1110110:00801618:T.7'). The gate verdict cannot be trusted with this awk; stopping"
		return 1
	fi
	return 0
}

file_cksum() { cksum < "$Q" 2>/dev/null | awk '{print $1 ":" $2}'; }

# The binary on the phone must be the one the caller built: its checksum arrives in BB2DROID_REGDUMP_CKSUM.
# Without it, or when it differs, nothing is executed or registered.
cksum_ok() {
	if [ -z "$WANT_CKSUM" ]; then
		say "REGDUMP FAIL no checksum given. Pass BB2DROID_REGDUMP_CKSUM with the cksum of the physmem-read you built (see the top of this script)"
		return 1
	fi
	ck=$(file_cksum)
	if [ "$ck" != "$WANT_CKSUM" ]; then
		say "REGDUMP FAIL physmem-read cksum=$ck (expected $WANT_CKSUM). Not the binary the caller built; not executed, not registered"
		return 1
	fi
	return 0
}

# Preconditions shared by every stage that reads hardware: awk test, file, cksum, trust state. Does not execute physmem-read.
pre() {
	awk_selftest || return 1
	if [ ! -f "$Q" ]; then
		say "REGDUMP FAIL $Q is missing. Copy physmem-read there and run the trust stage first"
		return 1
	fi
	cksum_ok || return 1
	"$PT" -t "$Q" > /dev/null 2>&1
	tr_rc=$?
	if [ $tr_rc != 0 ]; then
		say "REGDUMP FAIL physmem-read is not trusted (query rc=$tr_rc). Not executed. Run 'sh -s trust' first"
		return 1
	fi
	return 0
}

# ---------- clock gate verdict (MMCC 0x04000000, a block that is always clocked) ----------
# Bit positions as in the msm-3.4 clock-8960.c driver:
#   AHB_EN 0x04000008: b9 dsi1_m_p_clk, b10 mdp_p_clk, b15 smmu_p_clk, b18 dsi1_s_p_clk, b24 amp_p_clk
#   gate dsi  = dsi1_m_p, dsi1_s_p and amp_p all enabled and all their halt bits 0
#   gate mdp  = mdp_p enabled and halt 0, mdp_clk branch and root enabled and halt 0
#   gate smmu = smmu_p enabled and halt 0, mdp_axi enabled and halt 0
#   MAXI_EN 0x04000018: b23 mdp_axi_clk      MDP_CC 0x040000C0: b0 branch, b2 root
#   halt (1 = stopped): DBG_BUS_VEC_C 0x040001D0 b10 mdp_clk, _E 0x040001D8 b8 mdp_axi_clk,
#                   _F 0x040001DC b11 mdp_p, b18 amp_p, b19 dsi1_m_p, b21 dsi1_s_p, b22 smmu_p
# gate_sample <dsi|mdp|smmu>: reads once and sets GATE (1/0) and GDETAIL. Returns 1 if a read failed.
gate_sample() {
	GATE=0
	GDETAIL="bad not read"
	rd gate 04000008 1 || return 1
	ACC=$NORM
	rd gate 040001c8 9 || return 1
	ACC="$ACC
$NORM"
	if [ "$1" = mdp ]; then
		rd gate 040000c0 1 || return 1
		ACC="$ACC
$NORM"
	fi
	if [ "$1" = smmu ]; then
		rd gate 04000018 1 || return 1
		ACC="$ACC
$NORM"
	fi
	GDETAIL=$(print -r - "$ACC" | awk -v which="$1" "$AWKLIB"'
		$1 == "REGDUMP" && $2 == "mmio" { r[$3] = $4 }
		END {
			a = r["0x04000008"]; f = r["0x040001dc"]; c = r["0x040000c0"]; vc = r["0x040001d0"]
			m = r["0x04000018"]; e = r["0x040001d8"]
			if (!okhex(a) || !okhex(f) || !okhex(vc) || !okhex(e)) { print "bad not-hex AHB_EN=" a " VEC_F=" f; exit }
			if (which == "dsi") {
				ok = bit(a, 9) && bit(a, 18) && bit(a, 24) && !bit(f, 19) && !bit(f, 21) && !bit(f, 18)
				st = ok ? "ok" : "off"
				print st " AHB_EN=" a " dsi1_m_p(b9)=" bit(a, 9) " dsi1_s_p(b18)=" bit(a, 18) " amp_p(b24)=" bit(a, 24) " VEC_F=" f " halt m_p(b19)=" bit(f, 19) " s_p(b21)=" bit(f, 21) " amp_p(b18)=" bit(f, 18)
			} else if (which == "mdp") {
				if (!okhex(c)) { print "bad MDP_CC=" c; exit }
				ok = bit(a, 10) && !bit(f, 11) && bit(c, 0) && bit(c, 2) && !bit(vc, 10)
				st = ok ? "ok" : "off"
				print st " AHB_EN=" a " mdp_p(b10)=" bit(a, 10) " VEC_F=" f " halt mdp_p(b11)=" bit(f, 11) " MDP_CC=" c " branch(b0)=" bit(c, 0) " root(b2)=" bit(c, 2) " VEC_C=" vc " halt mdp(b10)=" bit(vc, 10)
			} else if (which == "smmu") {
				if (!okhex(m)) { print "bad MAXI_EN=" m; exit }
				ok = bit(a, 15) && !bit(f, 22) && bit(m, 23) && !bit(e, 8)
				st = ok ? "ok" : "off"
				print st " AHB_EN=" a " smmu_p(b15)=" bit(a, 15) " hwcg(b26)=" bit(a, 26) " VEC_F=" f " halt smmu_p(b22)=" bit(f, 22) " MAXI_EN=" m " mdp_axi(b23)=" bit(m, 23) " hwcg(b16)=" bit(m, 16) " VEC_E=" e " halt mdp_axi(b8)=" bit(e, 8)
			} else print "bad unknown-gate"
		}')
	case $GDETAIL in
	"ok "*) GATE=1 ;;
	esac
	return 0
}

# gate_stable <name> <samples>: 0 only if every sample, one second apart, is on.
gate_stable() {
	i=1
	while [ $i -le "$2" ]; do
		if ! gate_sample "$1"; then
			say "REGDUMP GATE $1 sample=$i/$2 bad clock register read failed rc=$RC"
			return 1
		fi
		say "REGDUMP GATE $1 sample=$i/$2 $GDETAIL"
		[ "$GATE" = 1 ] || return 1
		[ $i -lt "$2" ] && /usr/bin/sleep 1
		i=$((i + 1))
	done
	return 0
}

# grd <gate> <label> <address> <word count>: re-checks the gate immediately before and reads only while it is on.
grd() {
	if ! gate_sample "$1"; then
		say "REGDUMP REFUSED $2 pa=0x$3: could not read the clock registers rc=$RC"
		return 1
	fi
	if [ "$GATE" != 1 ]; then
		say "REGDUMP REFUSED $2 pa=0x$3: gate $1 is off: $GDETAIL"
		return 1
	fi
	rdp "$2" "$3" "$4"
}

samples() {
	K=${1:-$2}
	case $K in
	'' | *[!0-9]*) K=$2 ;;
	esac
	[ "$K" -ge 1 ] && [ "$K" -le 60 ] || K=$2
}

# ---------- clk ----------
st_clk() {
	samples "$1" 5
	say "REGDUMP note clk: keep the screen on while this runs. $K samples, one second apart"
	# A block that is always clocked.
	tl 97 97; show; [ $RC = 0 ] || return 1
	tl 0 0; show; [ $RC = 0 ] || return 1
	# First MMCC word. If the read fails the stage stops here.
	rdp MMCC.AHB_EN 04000008 1 || return 1
	rdp MMCC.MAXI_EN 04000018 1 || return 1
	rdp MMCC.AHB_EN2 04000038 1 || return 1
	rdp MMCC.MISC_CC 04000058 2 || return 1
	rdp MMCC.DSI1_BYTE_CC 04000090 1 || return 1
	rdp MMCC.DSI1_BYTE_NS 040000b0 1 || return 1
	rdp MMCC.MDP_CC 040000c0 4 || return 1
	rdp MMCC.MDP_NS 040000d0 1 || return 1
	rdp MMCC.DSI1_ESC_NS 0400011c 1 || return 1
	rdp MMCC.DSI_PIXEL_CC 04000130 1 || return 1
	rdp MMCC.MDP_LUT_CC 0400016c 1 || return 1
	rdp MMCC.MDP_GFS_CTL 04000190 1 || return 1
	rdp MMCC.DBG_BUS_VEC 040001c8 9 || return 1
	rdp MMCC.DBG_BUS_VEC_J 04000240 1 || return 1
	rdp MMCC.MM_PLL1 0400031c 4 || return 1
	rdp MMCC.MM_PLL1_STATUS 04000334 1 || return 1
	n_dsi=0; n_mdp=0; n_smmu=0
	i=1
	while [ $i -le $K ]; do
		for g in dsi mdp smmu; do
			if ! gate_sample $g; then
				say "REGDUMP GATE $g sample=$i/$K bad clock register read failed rc=$RC"
				return 1
			fi
			say "REGDUMP GATE $g sample=$i/$K $GDETAIL"
			if [ "$GATE" = 1 ]; then
				case $g in
				dsi) n_dsi=$((n_dsi + 1)) ;;
				mdp) n_mdp=$((n_mdp + 1)) ;;
				smmu) n_smmu=$((n_smmu + 1)) ;;
				esac
			fi
		done
		[ $i -lt $K ] && /usr/bin/sleep 1
		i=$((i + 1))
	done
	# Panel supply side: L2 (DSI 1.2 V) 0x0B0, L10 (panel 2.2 V) 0x0C0, GPIO22 (LMU_VDD_PWR_EN) 0x165
	rsp PM.L2_CTRL 0b0 1 || return 1
	rsp PM.L10_CTRL 0c0 1 || return 1
	rsp PM.GPIO22 165 1 || return 1
	say "REGDUMP VERDICT clk dsi=$n_dsi/$K mdp=$n_mdp/$K smmu=$n_smmu/$K (a later stage reads a block only if all its samples were on; partly on means the driver gates the clock at will, so that block is not read)"
	return 0
}

# ---------- tlmm ----------
st_tlmm() {
	tl; show; [ $RC = 0 ] || { say "REGDUMP FAIL tlmm rc=$RC"; return 1; }
	# GPIO_INTR_CFGn = 0x00801008 + 0x10*n. GPIO_INTR_STATUSn (+0xC) is not read.
	for a in $(awk 'BEGIN { for (n = 0; n < 152; n++) print sprintf("%08x", 8392712 + 16 * n) }'); do
		rdp TLMM.INTR_CFG $a 1 || return 1
	done
	rdp TLMM.SDC1_HDRV_PULL_CTL 008020a0 1 || return 1
	rdp TLMM.SDC3_HDRV_PULL_CTL 008020a4 1 || return 1
	rdp TLMM.PS_HOLD 00800820 1 || return 1
	rdp TLMM.HW_REVISION_NUMBER 00802054 1 || return 1
	say "REGDUMP VERDICT tlmm ok"
	return 0
}

# ---------- pmic ----------
# 0x330, 0x339 and 0x..FC are left out: the stock server writes a page-select register before reading them (physmem-read refuses them too).
st_pmic() {
	rsp PM.REV 002 1 || return 1
	rsp PM.REV2 0e8 1 || return 1
	rsp PM.PON_CNTRL_1 01c 1 || return 1
	rsp PM.FTSMPS 025 35 || return 1
	rsp PM.DRV_KEYPAD 048 1 || return 1
	rsp PM.VIB_DRV 04a 1 || return 1
	rsp PM.MPP 050 12 || return 1
	rsp PM.VS 060 18 || return 1
	rsp PM.NCP 090 1 || return 1
	rsp PM.LDO 0ae 58 || return 1
	rsp PM.RGB_CNTL 12d 2 || return 1
	rsp PM.LED_CTRL 131 3 || return 1
	rsp PM.KEYPAD 148 2 || return 1
	rsp PM.GPIO 150 44 || return 1
	rsp PM.SMPS 1d0 44 || return 1
	rsp PM.WLED 25a 13 || return 1
	say "REGDUMP VERDICT pmic ok"
	return 0
}

# ---------- gsbi ----------
# GCC 0x00900000, as in clock-8960.c. GSBIn_HCLK_CTL = 0x009029C0 + 0x20*(n-1) (b4 enable, b6 hwcg),
# +0x08 QUP_APPS_MD, +0x0C QUP_APPS_NS, +0x10 UART_APPS_MD, +0x14 UART_APPS_NS.
# halt (1 = stopped): CLK_HALT_CFPB_STATEA 0x00902FCC, _STATEB 0x00902FD0, _STATEC 0x00902FD4.
gsbi_common() {
	samples "$1" 5
	rdp GCC.CLK_HALT_CFPB_STATEA 00902fcc 1 || return 1
	for a in $(awk 'BEGIN { for (n = 1; n <= 12; n++) print n ":" sprintf("%08x", 9447872 + 32 * (n - 1)) ":" sprintf("%08x", 9447880 + 32 * (n - 1)) }'); do
		n=${a%%:*}; rest=${a#*:}
		rdp GCC.GSBI${n}_HCLK_CTL ${rest%%:*} 1 || return 1
		HCLK="$HCLK
$NORM"
		rdp GCC.GSBI${n}_QUP_UART_MD_NS ${rest#*:} 4 || return 1
	done
	i=1
	while [ $i -le $K ]; do
		rd GCC.CLK_HALT_CFPB 00902fcc 3
		r=$?
		show
		[ $r = 0 ] || { say "REGDUMP FAIL gsbi halt sample rc=$r"; return 1; }
		HALT="$HALT
$NORM
REGDUMP sample-end"
		[ $i -lt $K ] && /usr/bin/sleep 1
		i=$((i + 1))
	done
	# The GSBIs whose pclk ran in every sample and whose enable bit is set.
	ALLON=$(print -r - "$HCLK
$HALT" | awk "$AWKLIB"'
		BEGIN { split("a11 a7 a3 b27 b23 b19 b15 b11 b7 b3 c18 c14", hb, " "); ns = 0 }
		$1 == "REGDUMP" && $2 == "mmio" && substr($5, 1, 8) == "GCC.GSBI" { nn = substr($5, 9); sub(/_HCLK_CTL/, "", nn); en[nn + 0] = bit($4, 4); next }
		$1 == "REGDUMP" && $2 == "mmio" && $3 == "0x00902fcc" { s["a"] = $4 }
		$1 == "REGDUMP" && $2 == "mmio" && $3 == "0x00902fd0" { s["b"] = $4 }
		$1 == "REGDUMP" && $2 == "mmio" && $3 == "0x00902fd4" { s["c"] = $4 }
		$1 == "REGDUMP" && $2 == "sample-end" {
			ns++
			for (n = 1; n <= 12; n++) {
				reg = substr(hb[n], 1, 1); b = substr(hb[n], 2) + 0
				if (okhex(s[reg]) && !bit(s[reg], b)) on[n]++
			}
		}
		END { out = ""; for (n = 1; n <= 12; n++) if (ns > 0 && on[n] == ns && en[n] == 1) out = out " " n; print out }')
	say "REGDUMP VERDICT gsbi GSBIs with HCLK on in all $K samples:${ALLON:- none}"
	return 0
}

st_gsbi() {
	HCLK=; HALT=
	gsbi_common "$1"
}

# One GSBIn_CTRL word (base + 0). It is in the HCLK domain. QUP and UARTDM registers are not read.
st_gsbi_ctrl() {
	HCLK=; HALT=
	gsbi_common "$1" || return 1
	for n in $ALLON; do
		case $n in
		2) base=16100000 ;; 3) base=16200000 ;; 4) base=16300000 ;; 6) base=16500000 ;;
		8) base=1a000000 ;; 9) base=1a100000 ;; 10) base=1a200000 ;; 11) base=12440000 ;;
		12) base=12480000 ;;
		*) say "REGDUMP note gsbi-ctrl GSBI$n is not used on this board; not read"; continue ;;
		esac
		# Re-check immediately before: the pclk halt bit of this GSBI.
		rd GCC.CLK_HALT_CFPB 00902fcc 3 || { say "REGDUMP FAIL gsbi-ctrl halt re-check rc=$RC"; return 1; }
		now=$(print -r - "$NORM" | awk -v n=$n "$AWKLIB"'
			BEGIN { split("a11 a7 a3 b27 b23 b19 b15 b11 b7 b3 c18 c14", hb, " ") }
			$3 == "0x00902fcc" { s["a"] = $4 }
			$3 == "0x00902fd0" { s["b"] = $4 }
			$3 == "0x00902fd4" { s["c"] = $4 }
			END {
				reg = substr(hb[n], 1, 1); b = substr(hb[n], 2) + 0
				st = "off"
				if (okhex(s[reg]) && !bit(s[reg], b)) st = "on"
				print st
			}')
		if [ "$now" != on ]; then
			say "REGDUMP REFUSED GSBI${n}_CTRL pa=0x$base: pclk was halted at the re-check"
			continue
		fi
		rdp GSBI${n}.CTRL $base 1 || return 1
	done
	say "REGDUMP VERDICT gsbi-ctrl ok"
	return 0
}

# ---------- dsi / mdp / smmu ----------
# Only configuration registers are read. Status, FIFO, readback, interrupt and trigger registers are not on the list (see the README).
st_dsi() {
	samples "$1" 5
	gate_stable dsi $K || { say "REGDUMP VERDICT dsi not read: the gate was not on in every sample"; return 1; }
	grd dsi DSI.CTRL 04700000 1 || return 1
	grd dsi DSI.CMD_MODE_DMA_MDP_DCS 04700038 3 || return 1
	grd dsi DSI.MDP_STREAM0 04700054 2 || return 1
	grd dsi DSI.TRIG_CTRL 04700080 1 || return 1
	grd dsi DSI.LANE_CTRL_SWAP 047000a8 2 || return 1
	grd dsi DSI.CLKOUT_TIMING_CTRL 047000c0 1 || return 1
	grd dsi DSI.EOT_PACKET_CTRL 047000c8 1 || return 1
	grd dsi DSI.CLK_CTRL 04700118 1 || return 1
	grd dsi DSIPHY.PLL_CTRL 04700200 20 || return 1
	grd dsi DSIPHY.PLL_STATUS 04700280 1 || return 1
	for b in 04700300 04700340 04700380 047003c0 04700400; do
		grd dsi DSIPHY.LN_CFG $b 4 || return 1
	done
	for b in 04700314 04700354 04700394 047003d4 04700414; do
		grd dsi DSIPHY.LN_TEST_STR $b 2 || return 1
	done
	grd dsi DSIPHY.TIMING_CTRL 04700440 12 || return 1
	grd dsi DSIPHY.CTRL 04700470 4 || return 1
	grd dsi DSIPHY.STRENGTH_CTRL 04700480 3 || return 1
	grd dsi DSIPHY.REGULATOR_CTRL 04700500 5 || return 1
	gate_sample dsi
	say "REGDUMP GATE dsi after $GDETAIL"
	say "REGDUMP VERDICT dsi ok"
	return 0
}

st_mdp() {
	samples "$1" 5
	gate_stable mdp $K || { say "REGDUMP VERDICT mdp not read: the gate was not on in every sample"; return 1; }
	grd mdp MDP.VERSION 05100000 1 || return 1
	grd mdp MDP.DISP_INTF_SEL 05100038 1 || return 1
	grd mdp MDP.DSI_CMD_MODE_ID_MAP_TRIGGER_EN 051000a0 2 || return 1
	grd mdp MDP.SYNC_CONFIG_0 05100100 1 || return 1
	grd mdp MDP.PRIM_VSYNC_OUT_CTRL 05100118 1 || return 1
	grd mdp MDP.PRIM_VSYNC_INIT_VAL 05100128 1 || return 1
	grd mdp MDP.SYNC_THRESH_0 05100200 1 || return 1
	grd mdp MDP.TEAR_CHECK_EN_START_POS 0510020c 2 || return 1
	grd mdp MDP.PRIM_RDPTR_IRQ 0510021c 1 || return 1
	grd mdp MDP.OVERLAY0_CFG 05110004 1 || return 1
	grd mdp MDP.LAYERMIXER_IN_CFG 05110100 1 || return 1
	for p in VG1:0512 VG2:0513 RGB1:0514 RGB2:0515; do
		grd mdp MDP.${p%%:*}.SRC_DST ${p#*:}0000 5 || return 1
		grd mdp MDP.${p%%:*}.YSTRIDE1 ${p#*:}0040 1 || return 1
		grd mdp MDP.${p%%:*}.FORMAT_OP ${p#*:}0050 3 || return 1
	done
	grd mdp MDP.DMA_P 05190000 4 || return 1
	gate_sample mdp
	say "REGDUMP GATE mdp after $GDETAIL"
	say "REGDUMP VERDICT mdp ok"
	return 0
}

st_smmu() {
	samples "$1" 5
	gate_stable smmu $K || { say "REGDUMP VERDICT smmu not read: the gate was not on in every sample"; return 1; }
	for b in 07500000 07501000 07600000 07601000; do
		grd smmu SMMU.SCTLR $b 1 || return 1
	done
	for b in 07500010 07501010 07600010 07601010; do
		grd smmu SMMU.TTBR0 $b 1 || return 1
	done
	gate_sample smmu
	say "REGDUMP GATE smmu after $GDETAIL"
	say "REGDUMP VERDICT smmu ok"
	return 0
}

# ---------- lm3585: no direct I2C read ----------
# The stock backlight resource manager (/dev/backlight/*) owns the LM3585. Without -h or -l, bkltctl
# does not load the HAL itself and only sends a devctl to that resource manager.
# Only the get functions are called here. -h, -l and set_* are never used.
textout() {
	"$@" 2>&1 | awk -v src="$TEXTSRC" 'length($0) > 0 { print "REGDUMP text " src ": " $0 }'
}

st_lm3585() {
	TEXTSRC="ls /dev/backlight"; textout ls -l /dev/backlight/
	TEXTSRC="ls /pps/services/backlight"; textout ls -lR /pps/services/backlight
	for f in /pps/services/backlight/setting /pps/services/backlight/display0/state /pps/services/backlight/display/state; do
		if [ -r "$f" ]; then TEXTSRC="pps $f"; textout cat "$f"; fi
	done
	if [ -x "$BK" ] && [ -e /dev/backlight/display ]; then
		for c in "brightness get_brightness" "brightness get_max_current" "brightness get_num_steps" \
			"hw_fade get_instant_brightness" "power get_state" "power get_supported_states" \
			"cbabc is_enabled" "power_supply get_lines"; do
			TEXTSRC="bkltctl $c display"
			textout "$BK" $c display
		done
	else
		say "REGDUMP note lm3585: $BK or /dev/backlight/display is missing; bkltctl queries skipped"
	fi
	TEXTSRC="slog2info"
	slog2info 2>/dev/null | awk -v src="$TEXTSRC" '
		(index($0, "Kronenbourg") || index($0, "lm3585") || index($0, "LM3585")) && n++ < 100 { print "REGDUMP text " src ": " $0 }'
	say "REGDUMP VERDICT lm3585 ok (no direct I2C read)"
	return 0
}

# ---------- slog: panel, touch, trackpad and board-revision log lines ----------
# Device identifiers may be mixed in. Review the output before sharing it.
st_slog() {
	slog2info 2>/dev/null | awk '
		(index($0, "PCB Board rev") || index($0, "RDDPM") || index($0, "anel ID") ||
		index($0, "ynaptics") || index($0, "RMI4") || index($0, "rmi4") || index($0, "Thistle") ||
		index($0, "rackpad")) && n++ < 300 {
			print "REGDUMP text slog2info: " $0 }'
	say "REGDUMP VERDICT slog ok"
	return 0
}

# After a hang and a restart: shows the end of the raw O_SYNC log. The line ending in '=' names the address.
st_lastlog() {
	if [ ! -f "$LOG" ]; then
		say "REGDUMP note $LOG is missing"
		return 0
	fi
	awk '{ a[NR % 8] = $0 } END { for (i = NR - 7; i <= NR; i++) if (i > 0) print "REGDUMP text regdump.log: " a[i % 8] }' "$LOG"
	return 0
}

st_check() {
	awk_selftest && say "REGDUMP note awk self-test passed"
	if [ -f "$Q" ]; then
		say "REGDUMP note physmem-read cksum=$(file_cksum) (expected ${WANT_CKSUM:-not given}) $(ls -ln "$Q" 2>&1 | awk '{print $1 " " $3 ":" $4}')"
		"$PT" -t "$Q" 2>&1 | awk '{ print "REGDUMP note pathtrust: " $0 }'
		"$PT" -t "$Q" > /dev/null 2>&1
		say "REGDUMP note trust query rc=$? (0 trusted, 1 untrusted, 2 failed). physmem-read was not executed"
	else
		say "REGDUMP note $Q is missing"
	fi
	say "REGDUMP note bkltctl=$([ -x "$BK" ] && print yes || print no) /dev/backlight/display=$([ -e /dev/backlight/display ] && print yes || print no) /dev/pmic=$([ -e /dev/pmic ] && print yes || print no)"
	say "REGDUMP note boot: $(pidin info 2>/dev/null | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^BootTime:/) { s = $i; for (j = i + 1; j <= NF; j++) s = s " " $j; print s; exit } }')"
	return 0
}

st_trust() {
	awk_selftest || return 1
	[ -f "$Q" ] || { say "REGDUMP FAIL $Q is missing"; return 1; }
	cksum_ok || return 1
	"$PT" -t "$Q" > /dev/null 2>&1
	if [ $? = 0 ]; then
		say "REGDUMP note already trusted. Nothing done"
		return 0
	fi
	"$PT" "!$Q" 2>&1 | awk '{ print "REGDUMP note pathtrust: " $0 }'
	"$PT" -t "$Q" > /dev/null 2>&1
	r=$?
	say "REGDUMP note trust query after registering rc=$r (must be 0)"
	return $r
}

usage() {
	say "usage: sh -s <check|trust|clk|tlmm|pmic|gsbi|gsbi-ctrl|dsi|mdp|smmu|lm3585|slog|lastlog> [samples]"
}

main() {
	PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin
	export PATH
	umask 022
	stage=${1:-}
	say "REGDUMP begin stage=${stage:-none} arg=${2:-} $(date '+%Y-%m-%d %H:%M:%S') pid=$$"
	case $stage in
	check) st_check; rc=$? ;;
	trust) st_trust; rc=$? ;;
	clk) pre && st_clk "$2"; rc=$? ;;
	tlmm) pre && st_tlmm; rc=$? ;;
	pmic) pre && st_pmic; rc=$? ;;
	gsbi) pre && st_gsbi "$2"; rc=$? ;;
	gsbi-ctrl) pre && st_gsbi_ctrl "$2"; rc=$? ;;
	dsi) pre && st_dsi "$2"; rc=$? ;;
	mdp) pre && st_mdp "$2"; rc=$? ;;
	smmu) pre && st_smmu "$2"; rc=$? ;;
	lm3585) awk_selftest && st_lm3585; rc=$? ;;
	slog) st_slog; rc=$? ;;
	lastlog) st_lastlog; rc=$? ;;
	*) usage; rc=1 ;;
	esac
	say "REGDUMP end stage=${stage:-none} rc=$rc $(date '+%Y-%m-%d %H:%M:%S')"
	return $rc
}

main "$@" < /dev/null
