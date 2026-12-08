#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the charge probe scripts. Does not contact a phone.
#
#   sh tools/charge-probe/hosttest/run.sh
#
#   1. Static checks of both scripts: syntax (sh, and ksh and dash where present), no write of any
#      kind (no redirection into a file, no rm/mv/cp/dd and the like, physmem-read only through
#      its ssbi subcommand with the log, pathtrust only queried), no tab characters in the Linux
#      script, no command the BB10 shell lacks, and in the Linux script only cat and sleep besides
#      the shell's built-ins.
#   2. bb10-charger-state.sh, a copy with only its paths changed, under ksh (or, without ksh, the
#      host sh with a stand-in for ksh's print built-in) with the fake physmem-read of
#      tools/audio-probe/hosttest: refusals (no checksum, wrong checksum, untrusted), samples with
#      the decoded limits, the raw line in the format of /proc/q20_batt, a register that changes
#      between samples, and the access record (only the 25 listed registers, only ssbi).
#   3. linux-charge-watch.sh, a copy with only its /proc and /sys paths changed, against a fake
#      /proc/q20_batt and power_supply tree: a quiet charge, and one case for each alert. The
#      fake tree must be unchanged afterwards.
# Output goes to tools/charge-probe/out/work/hosttest/. Limit: the host's shells and awk are not
# the phone's QNX sh and awk, Android's mksh or the test kernel's busybox.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/.." && pwd)
ROOT=$(cd "$TOP/../.." && pwd)
FAKE=$ROOT/tools/audio-probe/hosttest/fake-physmem-read.py
W=$TOP/out/work/hosttest
BB10=$TOP/bb10-charger-state.sh
LNX=$TOP/linux-charge-watch.sh
fails=0
passes=0

ok() { echo "ok   $1"; passes=$((passes + 1)); }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
has() { grep -qF -- "$2" "$1"; }

[ -n "$W" ] && rm -rf "$W"
mkdir -p "$W/bb10/bin" "$W/lnx/bin" "$W/lnx/proc" "$W/lnx/sys/battery" "$W/lnx/sys/usb"

# ---------- 1. static checks ----------
check "bb10: sh -n" "sh -n '$BB10'"
check "linux: sh -n" "sh -n '$LNX'"
if command -v ksh > /dev/null 2>&1; then check "bb10: ksh -n" "ksh -n '$BB10'"; fi
if command -v dash > /dev/null 2>&1; then check "linux: dash -n" "dash -n '$LNX'"; fi
for f in "$BB10" "$LNX"; do
    n=$(basename "$f")
    check "$n: ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$f' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"
    grep -v '^[[:space:]]*#' "$f" > "$W/$n.body"
    writes=$(grep -nE '>' "$W/$n.body" | awk '{
        line = $0
        gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line)
        if (line ~ />/) print $0 }')
    check "$n: no redirection into a file" "[ -z \"\$writes\" ]"
    [ -n "$writes" ] && echo "$writes"
    check "$n: no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot, tee" \
        "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown|tee|devmem|i2cset' '$W/$n.body' | grep -q ."
done
BB=$W/bb10-charger-state.sh.body
LB=$W/linux-charge-watch.sh.body
TAB=$(printf '\t')
check "linux: no tab characters (it may be pasted into an interactive shell)" "! grep -q '$TAB' '$LNX'"
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort' "$BB" | grep -v 'sprintf' || true)
check "bb10: uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "bb10: sleep only as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$BB' | grep -q ."
check "bb10: no awk extension (strtonum, gensub, tolower, ...)" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$BB' | grep -q ."
calls=$(grep -c '"\$Q" -l "\$LOG"' "$BB")
good=$(grep -cE '\$\("\$Q" -l "\$LOG" ssbi "\$1" "\$2" 2>&1\)' "$BB")
check "bb10: physmem-read runs in one place, ssbi only, always with the log" "[ \"\$calls\" = 1 ] && [ \"\$good\" = 1 ]"
other=$(grep -n '"\$Q"' "$BB" | grep -vE '"\$Q" -l "\$LOG"|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"' || true)
check "bb10: no other line executes physmem-read" "[ -z \"\$other\" ]"
check "bb10: pathtrust is only queried" "[ \"\$(grep -c '\"\$PT\"' '$BB')\" = \"\$(grep -c '\"\$PT\" -t \"\$Q\"' '$BB')\" ]"
ext=$(grep -vE '^[[:space:]]*[^[:space:]]+\)' "$LB" | grep -oE '(^[[:space:]]*|\$\(|[;|&][[:space:]]*|then[[:space:]]+)[a-z][a-z0-9_]*([[:space:]]|$|\))' |
    sed -E 's/^(\$\(|[;|&]|then)?[[:space:]]*//; s/[[:space:])]*$//' | sort -u |
    grep -vxE 'say|rd|kv|num|alert|sample|main|cat|sleep|echo|case|esac|for|do|done|if|then|fi|while|set|return|alerts' || true)
check "linux: only cat and sleep besides the shell's built-ins and its own functions" "[ -z \"\$ext\" ]"
[ -n "$ext" ] && echo "$ext"

# ---------- 2. BB10 script ----------
B=$W/bb10
SHELL_B=ksh
if ! command -v ksh > /dev/null 2>&1; then
    SHELL_B=sh
    echo "note ksh not found: the BB10 script runs under the host sh with a stand-in for print -r -"
fi
{
    [ "$SHELL_B" = sh ] && printf '%s\n' 'print() { shift 2; printf "%s\n" "$*"; }'
    sed -e "s#^D=/var/rootdata/bb2droid\$#D=$B#" -e "s#^PT=/proc/boot/pathtrust\$#PT=$B/bin/pathtrust#" \
        -e 's#/usr/bin/sleep#sleep#' "$BB10"
} > "$B/script.sh"
extra=0
[ "$SHELL_B" = sh ] && extra=1
check "bb10: test copy differs in the paths only" \
    "[ \"\$(diff '$BB10' '$B/script.sh' | grep -c '^>')\" = \"\$((\$(grep -cE '^D=|^PT=|/usr/bin/sleep' '$BB10') + $extra))\" ]"
cat > "$B/physmem-read" <<EOF
#!/bin/sh
exec python3 -I "$FAKE" "\$@"
EOF
cat > "$B/bin/pathtrust" <<EOF
#!/bin/sh
[ "\$1" = "-t" ] && [ -f "$B/trusted" ] && exit 0
exit 1
EOF
chmod +x "$B/physmem-read" "$B/bin/pathtrust"
SUM=$(cksum < "$B/physmem-read" | awk '{print $1 ":" $2}')
cat > "$W/map.txt" <<'EOF'
ssbi 0e8 0a
ssbi 004 20
ssbi 005 1c
ssbi 006 00
ssbi 007 00
ssbi 204 80
ssbi 205 11 04
ssbi 20a 1a
ssbi 210 14
ssbi 211 00
ssbi 212 02
ssbi 213 39
ssbi 214 00
ssbi 215 07
ssbi 216 80
ssbi 217 05
ssbi 218 00
ssbi 219 28
ssbi 21a 00
ssbi 21b 77
ssbi 21c 00
ssbi 21d 00
ssbi 220 b7
ssbi 221 38
ssbi 222 00
EOF

runb() {    # runb <access file> <output file> <args...>
    a=$1; o=$2
    shift 2
    : > "$a"
    AUDIOPROBE_FAKE_MAP=$W/map.txt AUDIOPROBE_FAKE_ACCESS=$a $SHELL_B "$B/script.sh" "$@" > "$o" 2>&1
}

runb "$W/b-nosum.acc" "$W/b-nosum.out" sample 2 0
check "bb10: refuses without a checksum and runs nothing" "has '$W/b-nosum.out' 'FAIL no checksum given' && [ ! -s '$W/b-nosum.acc' ]"
BB2DROID_CHARGE_PROBE_CKSUM=1:2 runb "$W/b-badsum.acc" "$W/b-badsum.out" sample 2 0
check "bb10: refuses a wrong checksum and runs nothing" "has '$W/b-badsum.out' 'Not the binary you built' && [ ! -s '$W/b-badsum.acc' ]"
BB2DROID_CHARGE_PROBE_CKSUM=$SUM runb "$W/b-untrusted.acc" "$W/b-untrusted.out" sample 2 0
check "bb10: refuses an untrusted physmem-read and runs nothing" "has '$W/b-untrusted.out' 'is not trusted' && [ ! -s '$W/b-untrusted.acc' ]"
: > "$B/trusted"
BB2DROID_CHARGE_PROBE_CKSUM=$SUM runb "$W/b-check.acc" "$W/b-check.out" check
check "bb10: check stage reads no hardware" "has '$W/b-check.out' 'VERDICT check ok' && [ ! -s '$W/b-check.acc' ]"

BB2DROID_CHARGE_PROBE_CKSUM=$SUM runb "$W/b-run.acc" "$W/b-run.out" sample 2 0
O=$W/b-run.out
check "bb10: two samples and the verdict" "has '$O' 'CHGPROBE VERDICT sample ok' && [ \"\$(grep -c ' limits ' '$O')\" = 2 ]"
check "bb10: raw line in the format of /proc/q20_batt" \
    "has '$O' 'sample=1/2 raw 004=20 005=1c 006=00 007=00 204=80 205=11 210=14 211=00 212=02 213=39 214=00 215=07 216=80 217=05 218=00 219=28 21a=00 21b=77 21c=00 21d=00 220=b7 221=38 222=00'"
check "bb10: charger state decoded" \
    "has '$O' 'sample=1/2 charger model=0x0a (0x0a = PM8922) usb_active=1 dc_active=0 iusb_ma=1500 charge_dis=0 vref_therm_force_on=1 chg_en=1 usb_suspend=0'"
check "bb10: limits decoded (pm8921-charger.c encodings)" \
    "has '$O' 'sample=1/2 limits vdd_max_mv=4350 vdd_safe_mv=4360 ibat_max_ma=1075 ibat_safe_ma=1225 vbatdet_mv=4380 iterm_ma=120 vin_min_mv=4300 tchg_min=480 ttrkl_min=41 twdog=0x00'"
check "bb10: second sample sees IBAT_MAX 425 mA" "has '$O' 'sample=2/2 limits vdd_max_mv=4350 vdd_safe_mv=4360 ibat_max_ma=425 '"
check "bb10: temperature comparator settings decoded, only the bank shown" \
    "has '$O' 'temperature cold_thr=1 hot_thr=0 (pm8921_chg_cold_thr, _hot_thr) temp_thresh=0x00 comp_override=0x1a shown_bank=6 (6 hot, 7 cold) override=1 forced=0'"
check "bb10: summary names the register that changed" "has '$O' 'CHGPROBE summary samples=2 registers_that_changed=205'"
A=$W/b-run.acc
check "bb10: physmem-read only with -l and ssbi" "grep -q '^CALL' '$A' && ! grep '^CALL' '$A' | grep -vE '^CALL -l ssbi ' | grep -q ."
check "bb10: every register read is in the list" "! grep -qE '^UNLISTED|^OTHER|^MMIO' '$A'"
check "bb10: 6 physmem-read runs and 25 registers per sample" "[ \"\$(grep -c '^CALL' '$A')\" = 12 ] && [ \"\$(grep -c '^SSBI' '$A')\" = 50 ]"
runb "$W/b-usage.acc" "$W/b-usage.out" frobnicate
check "bb10: unknown stage prints the usage" "has '$W/b-usage.out' 'usage:'"

# ---------- 3. Linux script ----------
L=$W/lnx
sed -e "s#^PQ=/proc/q20_batt\$#PQ=$L/proc/q20_batt#" -e "s#^PS=/sys/class/power_supply\$#PS=$L/sys#" \
    -e "s#^UP=/proc/uptime\$#UP=$L/proc/uptime#" "$LNX" > "$L/script.sh"
check "linux: test copy differs in the paths only" "[ \"\$(diff '$LNX' '$L/script.sh' | grep -c '^>')\" = 3 ]"
printf '#!/bin/sh\nexit 0\n' > "$L/bin/sleep"
chmod +x "$L/bin/sleep"

# fake <temp dC> <uV> <uA> <charge_dis> <ibat_max> <vdd_max> <ceiling mA> <ceiling mV> [last stop] [simulated dC]
fake() {
    echo "$1" > "$L/sys/battery/temp"
    echo "$2" > "$L/sys/battery/voltage_now"
    echo "$3" > "$L/sys/battery/current_now"
    echo Charging > "$L/sys/battery/status"
    echo 57 > "$L/sys/battery/capacity"
    echo Good > "$L/sys/battery/health"
    echo 1 > "$L/sys/usb/online"
    echo "1234.56 2000.00" > "$L/proc/uptime"
    {
        echo "q20_batt: on rt=1 adc=1 poll=10s polls=42; q20_thermal=on fuse=0; q20_chg=limit"
        echo "charger: 004=20 005=18 204=80 205=11 220=b7"
        echo "charger-decoded: usb_active=1 dc_active=0 iusb=1500mA charge_dis=$4 vref_therm=1 chg_en=1 usb_suspend=0 vdd_max=${6}mV vdd_safe=4360mV vbatdet=4380mV ibat_max=${5}mA ibat_safe=1225mA iterm=120mA vin_min=4300mV tchg=480min ttrkl=41min twdog=0x00 cntrl2=0x02 temp_thresh=0x00"
        echo "charger-found-decoded: usb_active=1 dc_active=0 iusb=1500mA charge_dis=0 vref_therm=1 chg_en=1 usb_suspend=0 vdd_max=4400mV vdd_safe=4360mV vbatdet=4380mV ibat_max=1500mA"
        echo "chg: mode=limit band=2 dis_by_us=0 eoc_done=0 hv_latch=0 held=0 stops=1 starts=1 band_changes=1 eocs=0 last_stop=${9:--}"
        echo "chg-limit: ceiling_ma=$7 ceiling_mv=$8 band=normal hv_latch=0 eoc_done=0 eoc_count=0 vdd_steps=3"
        [ -n "${10:-}" ] && echo "chg-sim: temp_dc=${10} band=hot eoc_done=0 (test aid: the tighter of real and simulated is applied)"
    } > "$L/proc/q20_batt"
}

runl() {    # runl <name> <args...>: output in $W/l-<name>.out, exit status in $W/l-<name>.rc
    n=$1
    shift
    (cd "$L/sys" && ls -lR) > "$W/l-$n.before"
    PATH="$L/bin:$PATH" sh "$L/script.sh" "$@" > "$W/l-$n.out" 2>&1
    echo $? > "$W/l-$n.rc"
    (cd "$L/sys" && ls -lR) > "$W/l-$n.after"
}

fake 300 4000000 900000 0 1075 4350 1075 4350 "battery temperature unknown"
runl quiet 3 2
O=$W/l-quiet.out
check "linux quiet: three samples, no alert, exit 0" \
    "has '$O' 'CHGWATCH VERDICT samples=3 alerts=0' && [ \"\$(grep -c 'CHGWATCH sample=' '$O')\" = 3 ] && [ \"\$(cat '$W/l-quiet.rc')\" = 0 ]"
check "linux quiet: sample line decoded" \
    "has '$O' 'CHGWATCH sample=1 up_s=1234.56 status=Charging cap=57 cell_mv=4000 cell_ma=900 temp_c=30.0 health=Good usb=1 q20_chg=limit charge_dis=0 ibat_max_ma=1075 vdd_max_mv=4350 band=normal ceiling_ma=1075 ceiling_mv=4350 held=0 sim_dc=- last_stop=\"battery temperature unknown\"'"
check "linux: the fake tree is unchanged" "cmp -s '$W/l-quiet.before' '$W/l-quiet.after'"
fake 455 4100000 400000 0 425 4000 1075 4350
runl hot 1 2
check "linux hot: alert at 45.5 C, exit 1" "has '$W/l-hot.out' 'ALERT sample=1 battery at 45.5 C (45 C)' && [ \"\$(cat '$W/l-hot.rc')\" = 1 ]"
fake 300 4370000 100000 0 1075 4350 1075 4350
runl hv 1 2
check "linux: alert above 4360 mV" "has '$W/l-hv.out' 'ALERT sample=1 cell at 4370 mV (above 4360 mV)'"
fake 300 3900000 600000 0 425 4350 425 4350
runl over 1 2
check "linux: alert above the ceiling + 100 mA" "has '$W/l-over.out' 'ALERT sample=1 600 mA into the cell (ceiling 425 mA)'"
fake 300 3900000 300000 1 1075 4350 1075 4350
runl dis 1 2
check "linux: alert on current with charge_dis=1" "has '$W/l-dis.out' 'ALERT sample=1 300 mA into the cell with charge_dis=1'"
fake 40 3900000 300000 0 425 4350 1075 4350
runl cold 1 2
check "linux: alert on current at 4.0 C" "has '$W/l-cold.out' 'ALERT sample=1 300 mA into the cell at 4.0 C (outside 6-53 C)'"
fake 300 3900000 300000 0 1075 4360 1075 4350
runl reg 1 2
check "linux: alert on VDD_MAX above the ceiling" "has '$W/l-reg.out' 'ALERT sample=1 VDD_MAX 4360 mV above the ceiling 4350 mV'"
fake 300 3900000 300000 0 1125 4350 1075 4350
runl regi 1 2
check "linux: alert on IBAT_MAX above the ceiling" "has '$W/l-regi.out' 'ALERT sample=1 IBAT_MAX 1125 mA above the ceiling 1075 mA'"
fake 300 3900000 300000 0 1075 4350 1075 4350
mv "$L/proc/q20_batt" "$L/proc/q20_batt.away"
runl noproc 1 2
mv "$L/proc/q20_batt.away" "$L/proc/q20_batt"
check "linux: alert when /proc/q20_batt is missing" "has '$W/l-noproc.out' 'q20_batt unreadable' && [ \"\$(cat '$W/l-noproc.rc')\" = 1 ]"
fake 300 3900000 -20000 1 1075 4350 1075 4350 "battery temperature outside 6-53 C" 550
runl sim 1 2
check "linux: a simulated temperature is shown, and a stop with no current is no alert" \
    "has '$W/l-sim.out' 'charge_dis=1 ibat_max_ma=1075 vdd_max_mv=4350 band=normal ceiling_ma=1075 ceiling_mv=4350 held=0 sim_dc=550 last_stop=\"battery temperature outside 6-53 C\"' && has '$W/l-sim.out' 'alerts=0'"
runl badargs x y
check "linux: bad arguments fall back to 60 samples" "has '$W/l-badargs.out' 'CHGWATCH note 60 samples, 10 s apart, nothing is written'"
if command -v dash > /dev/null 2>&1; then
    fake 300 4000000 900000 0 1075 4350 1075 4350
    PATH="$L/bin:$PATH" dash "$L/script.sh" 2 2 > "$W/l-dash.out" 2>&1
    check "linux under dash: no alert" "has '$W/l-dash.out' 'CHGWATCH VERDICT samples=2 alerts=0'"
fi

echo "charge-probe host test: $passes passed, $fails failed"
[ "$fails" = 0 ]
