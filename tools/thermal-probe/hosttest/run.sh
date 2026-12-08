#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the thermal probe scripts. Does not contact a phone.
#
#   sh tools/thermal-probe/hosttest/run.sh
#
#   1. Static checks of both scripts: syntax (sh, ksh, dash where present), no write of any kind
#      but the word "fuse" into /proc/q20_batt (devmem only with an address and a width,
#      physmem-read only peek and ssbi, at the listed addresses), no tab characters in the Linux
#      script, and for the BB10 script no command the BB10 shell lacks.
#   2. bb10-thermal-state.sh, a copy with only its paths changed, under ksh with
#      fake-physmem-read.py: refusals (no checksum, wrong checksum, untrusted), the fuses stage
#      (the byte the kernel picks), TSENS samples with and without calibration bytes, a read fault,
#      the PPS stage, and the access record (only the listed addresses).
#   3. linux-thermal-state.sh, a copy with only its paths changed, with fake devmem and dmesg and a
#      fake /proc and /sys: the state, the fuse stage (one write, the word "fuse"), the devmem stage
#      (degrees from the QFPROM bytes read through devmem), no /dev/mem, a kernel without the
#      thermal switches.
# Output goes to tools/thermal-probe/out/work/hosttest/. Limit: the host's shells and awk are not
# the phone's QNX sh and awk or the test kernel's busybox.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/.." && pwd)
W=$TOP/out/work/hosttest
BB10=$TOP/bb10-thermal-state.sh
LNX=$TOP/linux-thermal-state.sh
fails=0
passes=0

ok() { echo "ok   $1"; passes=$((passes + 1)); }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
has() { grep -qF -- "$2" "$1"; }

if ! command -v ksh > /dev/null 2>&1; then
    echo "thermal probe host test: needs ksh (the BB10 shell is a Korn shell)" >&2
    exit 2
fi
[ -n "$W" ] && rm -rf "$W"
mkdir -p "$W/bb10/bin" "$W/bb10/pps/services/thermal" "$W/bb10/pps/system" \
    "$W/lnx/bin" "$W/lnx/dev" "$W/lnx/proc" "$W/lnx/sys/devices/platform/q20-batt" \
    "$W/lnx/sys/class/thermal/thermal_zone0" "$W/lnx/sys/class/thermal/thermal_zone1"

# ---------- 1. static checks ----------
check "bb10: sh -n" "sh -n '$BB10'"
check "bb10: ksh -n" "ksh -n '$BB10'"
check "linux: sh -n" "sh -n '$LNX'"
if command -v dash > /dev/null 2>&1; then check "linux: dash -n" "dash -n '$LNX'"; fi
for f in "$BB10" "$LNX"; do
    n=$(basename "$f")
    check "$n: ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$f' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"
    grep -v '^[[:space:]]*#' "$f" > "$W/$n.body"
done
BB=$W/bb10-thermal-state.sh.body
LB=$W/linux-thermal-state.sh.body
TAB=$(printf '\t')
check "linux: no tab characters (it may be pasted into an interactive shell)" "! grep -q '$TAB' '$LNX'"
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort|cat' "$BB" | grep -v 'sprintf' || true)
check "bb10: uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "bb10: sleep only as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$BB' | grep -q ."
check "bb10: no awk extension (strtonum, gensub, tolower, ...)" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$BB' | grep -q ."
for f in "$BB" "$LB"; do
    n=$(basename "$f" .body)
    writes=$(grep -nE '>' "$f" | awk '{
        line = $0
        gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line)
        gsub(/echo fuse > \$P\/q20_batt/, "", line)
        if (line ~ />/) print $0 }')
    check "$n: no redirection into a file (but the fuse word)" "[ -z \"\$writes\" ]"
    [ -n "$writes" ] && echo "$writes"
    check "$n: no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot" \
        "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown' '$f' | grep -q ."
done
check "bb10: nothing is redirected into a file at all" "! grep -n 'echo fuse' '$BB' | grep -q ."
check "linux: the one write is the word fuse into /proc/q20_batt" \
    "[ \"\$(grep -cE '[^2]>[[:space:]]*[^&/[:space:]]' '$LB')\" = 1 ] && grep -q 'echo fuse > \$P/q20_batt' '$LB'"
calls=$(grep -c '"\$Q" -l "\$LOG"' "$BB")
good=$(grep -cE '\$\("\$Q" -l "\$LOG" (peek "\$1" "\$2" "\$\{3:-4\}"|ssbi "\$1" 1) 2>&1\)' "$BB")
check "bb10: physmem-read runs in 2 places, peek and ssbi only, always with the log" "[ \"\$calls\" = 2 ] && [ \"\$good\" = 2 ]"
other=$(grep -n '"\$Q"' "$BB" | grep -vE '"\$Q" -l "\$LOG"|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"' || true)
check "bb10: no other line executes physmem-read" "[ -z \"\$other\" ]"
reads=$(grep -oE '(^|[[:space:]])(rd|rs) [0-9a-f]+( [0-9]+)*([[:space:]]|$)' "$BB" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | sort -u | tr '\n' ';')
check "bb10: reads only TSENS 0x00903620-0x00903640, QFPROM 0x00700404-8 and 0x00700414-8 bytewise, PMIC 0x01b" \
    "[ '$reads' = 'rd 00700404 5 1;rd 00700414 5 1;rd 00903620 2;rd 00903628 5;rd 0090363c 2;rs 01b;' ]"
check "bb10: pathtrust is only queried" "[ \"\$(grep -c '\"\$PT\"' '$BB')\" = \"\$(grep -c '\"\$PT\" -t \"\$Q\"' '$BB')\" ]"
check "bb10: no --risky" "! grep -n -- '--risky' '$BB' | grep -q ."
check "linux: devmem is run in one place, with an address and a width" \
    "[ \"\$(grep -cE '(\\$\\(|^[[:space:]]*|[;|&][[:space:]]*)devmem ' '$LB')\" = 1 ] && grep -q 'v=\$(devmem \"\$1\" \"\$2\" 2>/dev/null)' '$LB'"

# ---------- 2. BB10 script ----------
B=$W/bb10
sed -e "s#^D=/var/rootdata/bb2droid\$#D=$B#" -e "s#^PT=/proc/boot/pathtrust\$#PT=$B/bin/pathtrust#" \
    -e 's#/usr/bin/sleep#sleep#' -e "s# /pps/# $B/pps/#g" "$BB10" > "$B/script.sh"
check "bb10: test copy differs in the paths only" \
    "[ \"\$(diff '$BB10' '$B/script.sh' | grep -c '^>')\" = \"\$(grep -cE '^D=|^PT=|/usr/bin/sleep| /pps/' '$BB10')\" ]"
cat > "$B/physmem-read" <<EOF
#!/bin/sh
exec python3 -I "$HERE/fake-physmem-read.py" "\$@"
EOF
cat > "$B/bin/pathtrust" <<EOF
#!/bin/sh
[ "\$1" = "-t" ] && [ -f "$B/trusted" ] && exit 0
exit 1
EOF
chmod +x "$B/physmem-read" "$B/bin/pathtrust"
SUM=$(cksum < "$B/physmem-read" | awk '{print $1 ":" $2}')
cat > "$W/map.txt" <<'EOF'
mmio 00903620 000000f9
mmio 00903624 ffdf5000
mmio 00903628 0000006f 00000070
mmio 0090362c 00000070
mmio 00903630 0000006e
mmio 00903634 00000071
mmio 00903638 0000006d
mmio 0090363c 00000080
mmio 00903640 0000009b
byte 00700404 64
byte 00700405 65
byte 00700406 63
byte 00700407 66
byte 00700408 62
byte 00700414 00
byte 00700415 00
byte 00700416 61
byte 00700417 00
byte 00700418 00
ssbi 01b 00
EOF
sed -e 's/^byte 0070040\(.\) .*/byte 0070040\1 00/' -e 's/^byte 0070041\(.\) .*/byte 0070041\1 00/' "$W/map.txt" > "$W/map-blank.txt"
printf 'BatteryTemperature::31\nSocTemperature::44\n' > "$B/pps/services/thermal/status"
printf 'x::1\n' > "$B/pps/system/clock"

runb() {    # runb <map> <access file> <output file> <args...>
    m=$1; a=$2; o=$3
    shift 3
    : > "$a"
    THERMALPROBE_FAKE_MAP=$m THERMALPROBE_FAKE_ACCESS=$a ksh "$B/script.sh" "$@" > "$o" 2>&1
}

runb "$W/map.txt" "$W/b-nosum.acc" "$W/b-nosum.out" fuses
check "bb10: refuses without a checksum and runs nothing" "has '$W/b-nosum.out' 'FAIL no checksum given' && [ ! -s '$W/b-nosum.acc' ]"
BB2DROID_THERMAL_PROBE_CKSUM=1:2 runb "$W/map.txt" "$W/b-badsum.acc" "$W/b-badsum.out" tsens 2 0
check "bb10: refuses a wrong checksum and runs nothing" "has '$W/b-badsum.out' 'Not the binary you built' && [ ! -s '$W/b-badsum.acc' ]"
BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-untrusted.acc" "$W/b-untrusted.out" fuses
check "bb10: refuses an untrusted physmem-read and runs nothing" "has '$W/b-untrusted.out' 'is not trusted' && [ ! -s '$W/b-untrusted.acc' ]"
: > "$B/trusted"
BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-check.acc" "$W/b-check.out" check
check "bb10: check stage reads no hardware" "has '$W/b-check.out' 'VERDICT check ok' && [ ! -s '$W/b-check.acc' ]"

BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-fuses.acc" "$W/b-fuses.out" fuses
O=$W/b-fuses.out
check "bb10 fuses: spare byte wins where it is not 0" "has '$O' 'fuses sensor=2 main=0x63 spare=0x61 used=97 (spare)' && has '$O' 'fuses sensor=0 main=0x64 spare=0x00 used=100 (main)'"
check "bb10 fuses: the q20_tsens_cal= word" "has '$O' 'fuses VERDICT usable-looking; kernel word q20_tsens_cal=100,101,97,102,98'"
check "bb10 fuses: ten byte reads, nothing else" \
    "[ \"\$(grep -c '^BYTE' '$W/b-fuses.acc')\" = 10 ] && ! grep -qE '^(MMIO|SSBI|UNLISTED|OTHER)' '$W/b-fuses.acc' && ! grep '^CALL' '$W/b-fuses.acc' | grep -vqE '^CALL -l peek 00700(40|41)4 5 1\$'"
BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map-blank.txt" "$W/b-blank.acc" "$W/b-blank.out" fuses
check "bb10 fuses: unblown bytes are not usable" "has '$W/b-blank.out' 'fuses VERDICT 5 byte(s) 0 or 0xff: not usable as calibration'"

BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-tsens.acc" "$W/b-tsens.out" tsens 2 0 cal=100,101,97,102,98
O=$W/b-tsens.out
check "bb10 tsens: control decoded" "has '$O' 'sample=1/2 tsens cntl=0x000000f9 enable=1 sw_rst=0 sensors_en=31 threshold=0xffdf5000 int_status=0x00000080 trdy=1 config=0x0000009b'"
check "bb10 tsens: codes in degrees with the bytes" "has '$O' 'sample=1/2 tsens code0=111/40.0C code1=112/40.0C code2=110/41.8C code3=113/40.0C code4=109/40.0C (cal 100,101,97,102,98)'"
check "bb10 tsens: a code that changed between samples" "has '$O' 'sample=2/2 tsens code0=112/40.9C'"
check "bb10 tsens: PMIC alarm decoded" "has '$O' 'pmic temp_alarm_ctrl=0x00 stage=0 (0 = below 105 C; 1, 2, 3 = above 105, 125, 145 C) st2_shutdown=0 st3_shutdown=0'"
check "bb10 tsens: verdict" "has '$O' 'THERMALPROBE VERDICT tsens ok'"
A=$W/b-tsens.acc
check "bb10 tsens: physmem-read only with -l and peek or ssbi" "! grep '^CALL' '$A' | grep -vE '^CALL -l (peek|ssbi) ' | grep -q ."
check "bb10 tsens: every address read is in the map, no QFPROM read" "! grep -qE '^UNLISTED|^OTHER|^BYTE|0x0070' '$A'"
check "bb10 tsens: 4 physmem-read runs per sample" "[ \"\$(grep -c '^CALL' '$A')\" = 8 ]"
BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-raw.acc" "$W/b-raw.out" tsens 1 0
check "bb10 tsens: codes only without bytes" "has '$W/b-raw.out' 'tsens code0=111 code1=112 code2=110 code3=113 code4=109 (no cal given: codes only)'"
BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-badcal.acc" "$W/b-badcal.out" tsens 1 0 cal=1x,2
check "bb10 tsens: a malformed cal is ignored" "has '$W/b-badcal.out' 'ignored: five decimal bytes' && has '$W/b-badcal.out' '(no cal given: codes only)'"
THERMALPROBE_FAKE_FAULT=00700406 BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-fault.acc" "$W/b-fault.out" fuses
check "bb10 fault: the fuses stage stops with the raw fault line" \
    "has '$W/b-fault.out' 'fuses FAIL physmem-read rc=4' && has '$W/b-fault.out' 'raw PHYSMEM FAULT' && ! grep -q '^CALL -l peek 00700414' '$W/b-fault.acc'"
THERMALPROBE_FAKE_FAULT=0090362c BB2DROID_THERMAL_PROBE_CKSUM=$SUM runb "$W/map.txt" "$W/b-tfault.acc" "$W/b-tfault.out" tsens 3 0
check "bb10 fault: the tsens stage stops at the first sample" \
    "has '$W/b-tfault.out' 'VERDICT tsens stopped at sample 1' && ! has '$W/b-tfault.out' 'sample=2/3'"
runb "$W/map.txt" "$W/b-pps.acc" "$W/b-pps.out" pps
check "bb10 pps: the thermal object is shown, the clock is not, no hardware read" \
    "has '$W/b-pps.out' 'status SocTemperature::44' && ! has '$W/b-pps.out' 'clock' && has '$W/b-pps.out' 'VERDICT pps 1 object(s)' && [ ! -s '$W/b-pps.acc' ]"
runb "$W/map.txt" "$W/b-usage.acc" "$W/b-usage.out" frobnicate
check "bb10: unknown stage prints the usage" "has '$W/b-usage.out' 'usage:'"

# ---------- 3. Linux script ----------
L=$W/lnx
sed -e "s#^P=/proc\$#P=$L/proc#" -e "s#^S=/sys\$#S=$L/sys#" -e "s#/dev/mem#$L/dev/mem#g" "$LNX" > "$L/script.sh"
check "linux: test copy differs in the paths only" \
    "[ \"\$(diff '$LNX' '$L/script.sh' | grep -c '^>')\" = \"\$(grep -cE '^P=/proc\$|^S=/sys\$|/dev/mem' '$LNX')\" ]"
cat > "$L/bin/devmem" <<EOF
#!/bin/sh
a=\$(echo "\$1" | tr 'A-F' 'a-f' | sed 's/^0x//')
w=\${2:-32}
echo "\$1 \$w" >> "$L/devmem.log"
v=\$(awk -v a="\$a" '\$2 == a { print \$3; exit }' "$L/devmem.map")
[ -n "\$v" ] || { echo "devmem: no such address" >&2; exit 1; }
if [ "\$w" = 8 ]; then printf '0x%02X\n' "0x\$v"; else printf '0x%08X\n' "0x\$v"; fi
EOF
cat > "$L/bin/dmesg" <<'EOF'
#!/bin/sh
echo "<6>[    5.1] q20: thermal: TSENS codes as found: 111 112 110 113 109 (valid 11111)"
echo "<6>[    5.1] q20: thermal: fuse calibration 100 101 97 102 98 checked (ok): sensors 40010..41830 mC now, battery 31000 mC"
echo "<6>[   40.0] q20: thermal: QFPROM read at run time: 0x700404: 64 65 63 66 62, spare 0x700414: 00 00 61 00 00; check ok (sensor -1, 0); not used"
echo "<6>[   41.0] q20: batt: unrelated"
EOF
chmod +x "$L/bin/devmem" "$L/bin/dmesg"
awk '$1 == "mmio" || $1 == "byte" { print $1, $2, $3 }' "$W/map.txt" > "$L/devmem.map"
echo "q20_smp=boot q20_batt=on,rt q20_thermal=on,fuse androidboot.hardware=classic" > "$L/proc/cmdline"
cat > "$L/proc/q20_batt" <<'EOF'
q20_batt: on rt=1 adc=0 poll=10s polls=3; q20_thermal=on fuse=1; q20_chg=leave
tsens: ok cntl=000000f9 threshold=ffdf5000 int=00000080 config=0000009b cal=fuse reads=20 bad=0 jumps=0 max=41.830C
tsens0: code=111 boot_code=111 cal=100 valid 40.010C fuse=64 spare=00
thermal: soc=normal (changes 0) battery=normal (changes 0) shutdown_asked=0
tsens-cal: used=fuse check=ok sensor=-1 value=0 min=40010 max=41830 battery_ref=31000 refused=-
EOF
echo "fuse ok" > "$L/sys/devices/platform/q20-batt/tsens_calibration"
echo tsens_tz_sensor0 > "$L/sys/class/thermal/thermal_zone0/type"
echo 40 > "$L/sys/class/thermal/thermal_zone0/temp"
echo q20_battery > "$L/sys/class/thermal/thermal_zone1/type"
echo 31 > "$L/sys/class/thermal/thermal_zone1/temp"
: > "$L/dev/mem"

runl() {    # runl <output file> <args...>
    o=$1
    shift
    : > "$L/devmem.log"
    PATH=$L/bin:$PATH sh "$L/script.sh" "$@" > "$o" 2>&1
}

runl "$W/l-state.out"
O=$W/l-state.out
check "linux state: command-line words" "has '$O' 'THERMALPROBE cmdline q20_batt=on,rt' && has '$O' 'THERMALPROBE cmdline q20_thermal=on,fuse' && ! has '$O' 'q20_smp'"
check "linux state: the kernel's thermal lines only" "has '$O' 'THERMALPROBE kernel <6>[    5.1] q20: thermal: fuse calibration' && ! has '$O' 'unrelated'"
check "linux state: the calibration in use" "has '$O' 'THERMALPROBE calibration fuse ok'"
check "linux state: /proc/q20_batt thermal lines" "has '$O' 'THERMALPROBE proc tsens-cal: used=fuse check=ok' && has '$O' 'THERMALPROBE proc tsens0: code=111' && ! has '$O' 'proc q20_batt:'"
check "linux state: the zones" "has '$O' 'zone thermal_zone0 type=tsens_tz_sensor0 temp=40' && has '$O' 'zone thermal_zone1 type=q20_battery temp=31' && has '$O' 'THERMALPROBE zones 2'"
check "linux state: no devmem, nothing written" "[ ! -s '$L/devmem.log' ] && has '$L/proc/q20_batt' 'tsens-cal:'"
check "linux state: verdict" "has '$O' 'THERMALPROBE VERDICT done'"

cp "$L/proc/q20_batt" "$W/q20_batt.saved"
runl "$W/l-fuse.out" fuse
check "linux fuse: the word fuse written once into /proc/q20_batt" "[ \"\$(cat '$L/proc/q20_batt')\" = fuse ]"
check "linux fuse: the kernel's run-time read is shown" "has '$W/l-fuse.out' 'THERMALPROBE kernel <6>[   40.0] q20: thermal: QFPROM read at run time'"
cp "$W/q20_batt.saved" "$L/proc/q20_batt"

runl "$W/l-devmem.out" devmem
O=$W/l-devmem.out
check "linux devmem: TSENS control decoded" "has '$O' 'devmem tsens cntl=0x000000F9 enable=1 sw_rst=0 sensors_en=31 threshold=0xFFDF5000 int_status=0x00000080 trdy=1 config=0x0000009B'"
check "linux devmem: QFPROM bytes and the picked calibration" "has '$O' 'devmem qfprom main=0x64,0x65,0x63,0x66,0x62 spare=0x00,0x00,0x61,0x00,0x00 cal=100,101,97,102,98'"
check "linux devmem: degrees from the devmem bytes" "has '$O' 'devmem tsens code0=111/40.0C code1=112/40.0C code2=110/41.8C code3=113/40.0C code4=109/40.0C (cal 100,101,97,102,98, devmem)'"
check "linux devmem: 9 word and 10 byte reads, nothing else" \
    "[ \"\$(grep -c ' 32\$' '$L/devmem.log')\" = 9 ] && [ \"\$(grep -c ' 8\$' '$L/devmem.log')\" = 10 ] && [ \"\$(wc -l < '$L/devmem.log')\" = 19 ]"
runl "$W/l-devmem2.out" devmem 90,90,90,90,90
check "linux devmem: given bytes win" "has '$W/l-devmem2.out' 'code0=111/49.1C' && has '$W/l-devmem2.out' '(cal 90,90,90,90,90, given)'"
runl "$W/l-devmem3.out" devmem 'x;y'
check "linux devmem: a malformed cal is refused" "has '$W/l-devmem3.out' 'FAIL cal: five decimal bytes' && [ ! -s '$L/devmem.log' ]"
rm -f "$L/dev/mem"
runl "$W/l-nomem.out" devmem
check "linux devmem: refuses without /dev/mem" "has '$W/l-nomem.out' 'FAIL needs devmem and ' && [ ! -s '$L/devmem.log' ]"
rm -f "$L/proc/q20_batt" "$L/sys/devices/platform/q20-batt/tsens_calibration"
runl "$W/l-off.out"
check "linux state: a kernel without the switches" "has '$W/l-off.out' 'calibration unknown: no' && has '$W/l-off.out' 'proc no '"
runl "$W/l-usage.out" frobnicate
check "linux: unknown stage prints the usage" "has '$W/l-usage.out' 'usage:'"

echo "THERMALPROBE-HOSTTEST pass=$passes fail=$fails"
[ "$fails" = 0 ]
