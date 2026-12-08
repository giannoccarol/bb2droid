#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the LED probe script. Does not contact a phone.
#
#   sh tools/led-probe/hosttest/run.sh
#
#   1. Static checks of bb10-led-state.sh: syntax (sh, ksh), no write of any kind (physmem-read
#      only with ssbi and the log, no redirection into a file, no file commands), no command the
#      BB10 shell lacks, no awk extension.
#   2. A copy with only its paths changed, under ksh with fake-physmem-read.py: refusals (bad
#      label, no checksum, wrong checksum, untrusted), the check stage, samples of a dark LED and
#      of a blinking one (decoding and the summary of what changes), a failed read, and the
#      access record (5 runs per sample, only the listed registers).
# Output goes to tools/led-probe/out/work/hosttest/. Limit: the host's ksh and awk are not the
# phone's QNX sh and awk.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/.." && pwd)
W=$TOP/out/work/hosttest
BB10=$TOP/bb10-led-state.sh
fails=0
passes=0

ok() { echo "ok   $1"; passes=$((passes + 1)); }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
has() { grep -qF -- "$2" "$1"; }

if ! command -v ksh > /dev/null 2>&1; then
    echo "FAIL ksh is needed (the BB10 shell is a ksh)"
    echo "HOSTTEST pass=0 fail=1"
    exit 1
fi

[ -n "$W" ] && rm -rf "$W"
mkdir -p "$W/bb10/bin"

# ---------- 1. static checks ----------
check "sh -n" "sh -n '$BB10'"
check "ksh -n" "ksh -n '$BB10'"
check "ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$BB10' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"
BB=$W/body
grep -v '^[[:space:]]*#' "$BB10" > "$BB"
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort' "$BB" | grep -v 'sprintf' || true)
check "uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "sleep only as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$BB' | grep -q ."
check "no awk extension (strtonum, gensub, tolower, ...)" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$BB' | grep -q ."
writes=$(grep -nE '>' "$BB" | awk '{
    line = $0
    gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line)
    if (line ~ />/) print $0 }')
check "no redirection into a file" "[ -z \"\$writes\" ]"
[ -n "$writes" ] && echo "$writes"
check "no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot" \
    "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown' '$BB' | grep -q ."
calls=$(grep -c '"\$Q" -l "\$LOG"' "$BB")
good=$(grep -c '\$("\$Q" -l "\$LOG" ssbi "\$1" "\$2" 2>&1)' "$BB")
check "physmem-read runs in 1 place, ssbi only, always with the log" "[ \"\$calls\" = 1 ] && [ \"\$good\" = 1 ]"
other=$(grep -n '"\$Q"' "$BB" | grep -vE '"\$Q" -l "\$LOG"|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"' || true)
check "no other line executes physmem-read" "[ -z \"\$other\" ]"
check "pathtrust is only queried" "[ \"\$(grep -c '\"\$PT\"' '$BB')\" = \"\$(grep -c '\"\$PT\" -t \"\$Q\"' '$BB')\" ]"
check "no --risky" "! grep -n -- '--risky' '$BB' | grep -q ."
check "every rs call names an address of the list" \
    "[ \"\$(grep -cE '^[[:space:]]*rs (0e8 1|12d 2|130 4|13c 12|278 7) ' '$BB')\" = 5 ] && [ \"\$(grep -cE '^[[:space:]]*rs ' '$BB')\" = 5 ]"

# ---------- 2. the script against a fake physmem-read ----------
B=$W/bb10
sed -e "s#^D=/var/rootdata/bb2droid\$#D=$B#" -e "s#^PT=/proc/boot/pathtrust\$#PT=$B/bin/pathtrust#" \
    -e 's#/usr/bin/sleep#sleep#' "$BB10" > "$B/script.sh"
check "test copy differs in the paths only" \
    "[ \"\$(diff '$BB10' '$B/script.sh' | grep -c '^>')\" = \"\$(grep -cE '^D=|^PT=|/usr/bin/sleep' '$BB10')\" ]"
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

cat > "$W/map-dark.txt" <<'EOF'
ssbi 0e8 0a
ssbi 12d 00
ssbi 12e 00
ssbi 130 00
ssbi 131 00
ssbi 132 00
ssbi 133 00
ssbi 13c 00
ssbi 13d 00
ssbi 13e 00
ssbi 13f 00
ssbi 140 00
ssbi 141 00
ssbi 142 00
ssbi 143 05
ssbi 144 00
ssbi 145 00
ssbi 146 00
ssbi 147 00
ssbi 278 00
ssbi 279 00
ssbi 27a 00
ssbi 27b 00
ssbi 27c 30
ssbi 27d 00
ssbi 27e 04
EOF
# A blinking LED: every second sample shows red on, LPG channel 5 running.
sed -e 's/^ssbi 12d .*/ssbi 12d 00 04/' -e 's/^ssbi 12e .*/ssbi 12e 00 04/' -e 's/^ssbi 130 .*/ssbi 130 00 20/' \
    -e 's/^ssbi 144 .*/ssbi 144 00 20/' -e 's/^ssbi 13c .*/ssbi 13c 00 0c/' -e 's/^ssbi 13f .*/ssbi 13f 00 ff/' \
    -e 's/^ssbi 140 .*/ssbi 140 00 e0/' -e 's/^ssbi 141 .*/ssbi 141 00 01/' "$W/map-dark.txt" > "$W/map-blink.txt"

runb() {    # runb <map> <access file> <output file> <args...>
    m=$1; a=$2; o=$3
    shift 3
    : > "$a"
    LEDPROBE_FAKE_MAP=$m LEDPROBE_FAKE_ACCESS=$a ksh "$B/script.sh" "$@" > "$o" 2>&1
}

runb "$W/map-dark.txt" "$W/label.acc" "$W/label.out" sample 'Dark!' 2 0
check "refuses a label that is not one word of a-z, 0-9, - and runs nothing" "has '$W/label.out' 'FAIL label' && [ ! -s '$W/label.acc' ]"
runb "$W/map-dark.txt" "$W/nosum.acc" "$W/nosum.out" sample dark 2 0
check "refuses without a checksum and runs nothing" "has '$W/nosum.out' 'FAIL no checksum given' && [ ! -s '$W/nosum.acc' ]"
BB2DROID_LED_PROBE_CKSUM=1:2 runb "$W/map-dark.txt" "$W/badsum.acc" "$W/badsum.out" sample dark 2 0
check "refuses a wrong checksum and runs nothing" "has '$W/badsum.out' 'Not the binary you built' && [ ! -s '$W/badsum.acc' ]"
BB2DROID_LED_PROBE_CKSUM=$SUM runb "$W/map-dark.txt" "$W/untrusted.acc" "$W/untrusted.out" sample dark 2 0
check "refuses an untrusted physmem-read and runs nothing" "has '$W/untrusted.out' 'is not trusted' && [ ! -s '$W/untrusted.acc' ]"
: > "$B/trusted"
BB2DROID_LED_PROBE_CKSUM=$SUM runb "$W/map-dark.txt" "$W/check.acc" "$W/check.out" check
check "check stage reads no hardware" "has '$W/check.out' 'VERDICT check ok' && [ ! -s '$W/check.acc' ]"

BB2DROID_LED_PROBE_CKSUM=$SUM runb "$W/map-dark.txt" "$W/dark.acc" "$W/dark.out" sample dark 3 0
O=$W/dark.out
check "dark: three samples and the verdict" "has '$O' 'LEDPROBE VERDICT sample ok' && [ \"\$(grep -c ' rgb ' '$O')\" = 3 ]"
check "dark: model decoded" "has '$O' 'LEDPROBE dark sample=1/3 model value=0x0a pm8922=1'"
check "dark: RGB driver decoded" "has '$O' 'LEDPROBE dark sample=2/3 rgb cntl1=0x00 r=0 g=0 b=0 cntl2=0x00 r=0 g=0 b=0'"
check "dark: LPG bank decoded" "has '$O' 'lpg low_en=0x00 high_en=0x00 bank_sel=0x05 bank=5 ctl0=0x00'"
check "dark: keypad backlight decoded" "has '$O' 'kpdbl current=0x00 select=0x00 bank=0 scan=0x30 module=0x04 block_on=0'"
check "dark: raw line holds every register" "has '$O' 'LEDPROBE dark sample=3/3 raw 0x0e8=0x0a 0x12d=0x00 0x12e=0x00 0x130=0x00' && has '$O' '0x27d=0x00 0x27e=0x04'"
check "dark: summary, nothing changes" "has '$O' 'LEDPROBE dark summary reg=0x12d values=0x00:3' && ! has '$O' 'CHANGES'"
check "dark: one summary line per register (26)" "[ \"\$(grep -c ' summary reg=' '$O')\" = 26 ]"
A=$W/dark.acc
check "dark: physmem-read only with -l and ssbi" "! grep '^CALL' '$A' | grep -vE '^CALL -l ssbi ' | grep -q ."
check "dark: 5 physmem-read runs per sample" "[ \"\$(grep -c '^CALL' '$A')\" = 15 ]"
check "dark: every register read is in the map, nothing else asked for" "! grep -qE '^UNLISTED|^OTHER' '$A' && [ \"\$(grep -c '^SSBI' '$A')\" = 78 ]"

BB2DROID_LED_PROBE_CKSUM=$SUM runb "$W/map-blink.txt" "$W/blink.acc" "$W/blink.out" sample blink 3 0
O=$W/blink.out
check "blink: red in sample 2 decoded" "has '$O' 'LEDPROBE blink sample=2/3 rgb cntl1=0x04 r=1 g=0 b=0 cntl2=0x04 r=1 g=0 b=0'"
check "blink: LPG channel 5 running, 9-bit PWM 511" \
    "has '$O' 'LEDPROBE blink sample=2/3 lpg low_en=0x20 high_en=0x20 bank_sel=0x05 bank=5' && has '$O' 'output_en=1 pwm_en=1 ramp_en=0' && has '$O' 'clk=3 prediv=0 exp=0 size=9 pwm_value=511'"
check "blink: summary marks what follows the LED" \
    "has '$O' 'LEDPROBE blink summary reg=0x12d values=0x00:2,0x04:1 CHANGES' && has '$O' 'summary reg=0x144 values=0x00:2,0x20:1 CHANGES' && has '$O' 'summary reg=0x0e8 values=0x0a:3'"
check "blink: registers that stay are not marked" "! grep ' summary reg=0x27e ' '$O' | grep -q CHANGES"

LEDPROBE_FAKE_FAIL=13f BB2DROID_LED_PROBE_CKSUM=$SUM runb "$W/map-dark.txt" "$W/fail.acc" "$W/fail.out" sample dark 3 0
check "failed read: stops at the first sample with the raw lines" \
    "has '$W/fail.out' 'LEDPROBE dark sample=1/3 FAIL physmem-read rc=2' && has '$W/fail.out' 'raw-fail PHYSMEM ssbi 0x13f reg = DEVCTL-FAILED' && has '$W/fail.out' 'VERDICT sample stopped at sample 1' && ! has '$W/fail.out' 'sample=2/3'"
runb "$W/map-dark.txt" "$W/usage.acc" "$W/usage.out" frobnicate
check "unknown stage prints the usage" "has '$W/usage.out' 'usage:'"
check "the phone log is written by physmem-read only" "[ -f '$B/led-probe.log' ] && has '$B/led-probe.log' 'PHYSMEM ssbi 0x12d reg ='"

echo "HOSTTEST pass=$passes fail=$fails"
[ "$fails" = 0 ]
