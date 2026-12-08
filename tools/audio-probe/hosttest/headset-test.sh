#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of linux-headset-state.sh. Does not contact a phone. run.sh reads it in, so its
# checks count in run.sh's HOSTTEST line; run alone it prints its own:
#
#   sh tools/audio-probe/hosttest/headset-test.sh
#
#   1. Static checks: syntax (sh, dash where present), no tab characters, no write of any kind
#      (no i2cset, i2ctransfer, i2cdump or i2cdetect, i2cget in one place only and only for bus
#      9 address 0x40, no redirection into a file, no rm, mv, ...).
#   2. A copy with only its device paths changed, with a fake i2cget that answers from a map
#      and records every read: regs reads 0x0B first and never a status register; status reads
#      them once; a chip that is not Maxim stops after 0x0B; a jack inserted during watch gives
#      one change line; no i2cget, no bus device and bad arguments are refused before any read.
# Output goes to tools/audio-probe/out/work/hosttest/headset/.

if [ "${HEADSET_TEST_SOURCED:-}" != 1 ]; then
    set -u
    HERE=$(cd "$(dirname "$0")" && pwd)
    TOP=$(cd "$HERE/.." && pwd)
    fails=0
    passes=0
    ok() { echo "ok   $1"; passes=$((passes + 1)); }
    bad() { echo "FAIL $1"; fails=$((fails + 1)); }
    check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
    has() { grep -qF -- "$2" "$1"; }
fi
HSRUN=${BB2DROID_AUDIO_SH:-$(command -v sh)}

HS=$TOP/linux-headset-state.sh
HW=$TOP/out/work/hosttest/headset
[ -n "$HW" ] && rm -rf "$HW"
mkdir -p "$HW/bin" "$HW/dev" "$HW/proc" "$HW/nobin"

# ---------- 1. static checks ----------
check "headset: sh -n" "sh -n '$HS'"
if command -v dash > /dev/null 2>&1; then check "headset: dash -n" "dash -n '$HS'"; fi
check "headset: ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$HS' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"
HTAB=$(printf '\t')
check "headset: no tab characters" "! grep -q '$HTAB' '$HS'"
grep -v '^[[:space:]]*#' "$HS" > "$HW/body"
check "headset: no i2cset, i2ctransfer, i2cdump, i2cdetect" "! grep -nwE 'i2cset|i2ctransfer|i2cdump|i2cdetect' '$HW/body' | grep -q ."
check "headset: i2cget in one place, bus 9 address 0x40 only" \
    "[ \"\$(grep -c 'i2cget -y' '$HW/body')\" = 1 ] && grep -q 'i2cget -y 9 0x40 \"\$1\"' '$HW/body'"
hwrites=$(grep -nE '>' "$HW/body" | awk '{
    line = $0
    gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line); gsub(/>>/, "", line)
    if (line ~ />/) print $0 }')
check "headset: no redirection into a file" "[ -z \"\$hwrites\" ]"
[ -n "$hwrites" ] && echo "$hwrites"
check "headset: no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, reboot" \
    "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|reboot|shutdown' '$HW/body' | grep -q ."

# ---------- 2. runs with a fake i2cget ----------
sed -e "s#/dev/i2c-9#$HW/dev/i2c-9#g" -e "s#/proc/cmdline#$HW/proc/cmdline#g" "$HS" > "$HW/script.sh"
check "headset: the copy differs only in its device paths" \
    "[ \"\$(diff '$HS' '$HW/script.sh' | grep -c '^>')\" = \"\$(grep -cE '/dev/i2c-9|/proc/cmdline' '$HS')\" ]"
: > "$HW/dev/i2c-9"
echo 'q20_bl=on q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18' > "$HW/proc/cmdline"
# Register values as the datasheet's power-on defaults, with the chip on in automatic mode.
cat > "$HW/map-out.txt" <<'EOF'
0x0b 0x92
0x04 0x8c
0x05 0x08
0x07 0xc0
0x08 0x40
0x09 0x00
0x12 0x00
0x13 0x00
0x14 0x00
0x15 0x13
0x16 0x63
0x18 0x04
0x19 0x20
0x1a 0x05
0x1d 0x80
0x1e 0x09
0x00 0x00
0x01 0x00
0x02 0x00
EOF
# A headset in: JKIN, DDONE, MIC_IN, JACKSW; HP_L and HP_R; common on SLEEVE.
sed -e 's/^0x00 .*/0x00 0xcc/' -e 's/^0x01 .*/0x01 0x30/' -e 's/^0x02 .*/0x02 0x02/' "$HW/map-out.txt" > "$HW/map-in.txt"
sed -e 's/^0x0b .*/0x0b 0x41/' "$HW/map-out.txt" > "$HW/map-other.txt"
# The fake answers from HEADSET_FAKE_MAP; after HEADSET_FAKE_AFTER reads of 0x00 it answers from
# HEADSET_FAKE_MAP2. Every read is recorded in HEADSET_FAKE_ACCESS.
cat > "$HW/bin/i2cget" <<'EOF'
#!/bin/sh
echo "I2CGET $*" >> "$HEADSET_FAKE_ACCESS"
[ "$1" = -y ] && [ "$2" = 9 ] && [ "$3" = 0x40 ] || { echo "Error: unexpected arguments" >&2; exit 1; }
map=$HEADSET_FAKE_MAP
if [ -n "${HEADSET_FAKE_MAP2:-}" ]; then
    n=$(grep -c ' 0x00$' "$HEADSET_FAKE_ACCESS")
    [ "$n" -gt "${HEADSET_FAKE_AFTER:-0}" ] && map=$HEADSET_FAKE_MAP2
fi
v=$(awk -v r="$4" '$1 == r { print $2 }' "$map")
[ -n "$v" ] || { echo "Error: Read failed" >&2; exit 1; }
echo "$v"
EOF
chmod +x "$HW/bin/i2cget"
for t in tr grep awk uname cat sleep; do
    p=$(command -v $t) && ln -s "$p" "$HW/nobin/$t"
done

runh() {    # runh <map> <access file> <output file> <PATH> [arguments]
    hm=$1; ha=$2; ho=$3; hp=$4
    shift 4
    : > "$ha"
    HEADSET_FAKE_MAP=$hm HEADSET_FAKE_ACCESS=$ha HEADSET_SLEEP=0 PATH=$hp $HSRUN "$HW/script.sh" "$@" > "$ho" 2>&1
}

runh "$HW/map-out.txt" "$HW/regs.acc" "$HW/regs.out" "$HW/bin:$PATH"
O=$HW/regs.out
check "headset regs: vendor ID read first" "[ \"\$(head -1 '$HW/regs.acc')\" = 'I2CGET -y 9 0x40 0x0b' ] && has '$O' 'HEADSET id reg=0x0b value=0x92 vendor=maxim'"
check "headset regs: no status register read" "! grep -qE ' 0x0[012]\$' '$HW/regs.acc'"
check "headset regs: enables decoded" "has '$O' 'HEADSET enable reg1=0x80 reg2=0x09 shdn=1 mic_bias=0 mic_amp=0 keyscan=0 hp_left=0 hp_right=0 fast_poll=1 auto=auto_after_shdn'"
check "headset regs: volume and microphone decoded" \
    "has '$O' 'l_eq_r=1 mute_l=1 mute_r=1 code_l=0 code_r=0' && has '$O' 'HEADSET mic reg=0x00 gain=12dB bias_resistor=2.2k bias_voltage=2.0V'"
check "headset regs: detection settings listed" "has '$O' 'HEADSET detect_settings 0x12=0x00 0x13=0x00 0x14=0x00 0x15=0x13 0x16=0x63 0x18=0x04 0x19=0x20 0x1a=0x05'"
check "headset regs: command line words and verdict" "has '$O' 'q20_bl=on q20_audio=play' && has '$O' 'HEADSET VERDICT done (status registers not read'"
check "headset regs: only listed registers" \
    "! grep -vE '^I2CGET -y 9 0x40 0x(0b|04|05|07|08|09|12|13|14|15|16|18|19|1a|1d|1e)\$' '$HW/regs.acc' | grep -q ."

runh "$HW/map-in.txt" "$HW/status.acc" "$HW/status.out" "$HW/bin:$PATH" status
O=$HW/status.out
check "headset status: each status register read once" \
    "[ \"\$(grep -cE ' 0x0[012]\$' '$HW/status.acc')\" = 3 ] && [ \"\$(grep -c ' 0x00\$' '$HW/status.acc')\" = 1 ]"
check "headset status: a headset decoded" \
    "has '$O' 'kind=headset jkin=1 jacksw=1 mic_in=1 line_l=0 line_r=0 hp_l=1 hp_r=1 common=sleeve ddone=1' && has '$O' 'HEADSET VERDICT done'"

runh "$HW/map-other.txt" "$HW/other.acc" "$HW/other.out" "$HW/bin:$PATH" status
check "headset: another vendor ID stops after one read" \
    "has '$HW/other.out' 'not the Maxim vendor ID' && has '$HW/other.out' 'VERDICT stopped' && [ \"\$(wc -l < '$HW/other.acc' | tr -d ' ')\" = 1 ]"

: > "$HW/watch.acc"
HEADSET_FAKE_MAP2=$HW/map-in.txt HEADSET_FAKE_AFTER=2 HEADSET_FAKE_MAP=$HW/map-out.txt HEADSET_FAKE_ACCESS=$HW/watch.acc HEADSET_SLEEP=0 \
    PATH="$HW/bin:$PATH" $HSRUN "$HW/script.sh" watch 4 > "$HW/watch.out" 2>&1
unset HEADSET_FAKE_MAP2 HEADSET_FAKE_AFTER
O=$HW/watch.out
check "headset watch: one change when the jack goes in" \
    "[ \"\$(grep -c '^HEADSET change' '$O')\" = 1 ] && has '$O' 'HEADSET change t=2s kind=headset' && has '$O' 'HEADSET VERDICT done watch 4s changes=1'"
check "headset watch: five status rounds" "[ \"\$(grep -c ' 0x00\$' '$HW/watch.acc')\" = 5 ]"

runh "$HW/map-out.txt" "$HW/noi2c.acc" "$HW/noi2c.out" "$HW/nobin" status
check "headset: refuses without i2cget" "has '$HW/noi2c.out' 'HEADSET FAIL no i2cget' && [ ! -s '$HW/noi2c.acc' ]"
mv "$HW/dev/i2c-9" "$HW/dev/off"
runh "$HW/map-out.txt" "$HW/nodev.acc" "$HW/nodev.out" "$HW/bin:$PATH"
check "headset: refuses without the bus device" "has '$HW/nodev.out' 'q20_bl=on' && has '$HW/nodev.out' 'HEADSET FAIL no ' && [ ! -s '$HW/nodev.acc' ]"
mv "$HW/dev/off" "$HW/dev/i2c-9"
for a in "watch" "watch 0" "watch 121" "watch x" "dump"; do
    # shellcheck disable=SC2086
    runh "$HW/map-out.txt" "$HW/arg.acc" "$HW/arg.out" "$HW/bin:$PATH" $a
    check "headset: '$a' refused before any read" "has '$HW/arg.out' 'HEADSET FAIL' && [ ! -s '$HW/arg.acc' ]"
done

if [ "${HEADSET_TEST_SOURCED:-}" != 1 ]; then
    echo "HOSTTEST pass=$passes fail=$fails"
    [ "$fails" = 0 ]
fi
