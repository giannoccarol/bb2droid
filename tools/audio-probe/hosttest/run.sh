#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the audio probe scripts. Does not contact a phone.
#
#   sh tools/audio-probe/hosttest/run.sh
#
#   1. Static checks of both scripts: syntax (sh, ksh, dash where present), no write of any
#      kind (devmem only with an address, no i2cset, physmem-read only peek/tlmm/ssbi, no
#      redirection into a file), no tab characters in the Linux script, and for the BB10 script
#      no command the BB10 shell lacks.
#   2. bb10-audio-state.sh, a copy with only its paths changed, under ksh with
#      fake-physmem-read.py: refusals (no checksum, wrong checksum, untrusted), samples with the
#      clocks on and off, a read fault, and the access record (only the listed addresses, never
#      the SLIMbus block).
#   3. linux-audio-state.sh, a copy with only its device paths changed, with fake devmem, dmesg
#      and i2cget: clock on (the manager is read and decoded), clock off (the manager must not be
#      read), no devmem, no i2cget.
#   4. linux-headset-state.sh: headset-test.sh, read in after the Linux script.
#   5. bb10-amp-finder.sh and amp-finder-diff.py: amp-finder-test.sh, read in at the end.
# Output goes to tools/audio-probe/out/work/hosttest/. Limit: the host's shells and awk are not
# the phone's QNX sh and awk or the test kernel's busybox. BB2DROID_AUDIO_SH names the shell
# that runs the Linux script (default sh), for example a busybox: see ../README.md.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(cd "$HERE/.." && pwd)
W=$TOP/out/work/hosttest
BB10=$TOP/bb10-audio-state.sh
LNX=$TOP/linux-audio-state.sh
RUNSH=${BB2DROID_AUDIO_SH:-$(command -v sh)}
fails=0
passes=0

ok() { echo "ok   $1"; passes=$((passes + 1)); }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
has() { grep -qF -- "$2" "$1"; }

[ -n "$W" ] && rm -rf "$W"
mkdir -p "$W/bb10/bin" "$W/lnx/bin" "$W/lnx/dev" "$W/lnx/proc" "$W/lnx/nobin"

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
BB=$W/bb10-audio-state.sh.body
LB=$W/linux-audio-state.sh.body
TAB=$(printf '\t')
check "linux: no tab characters (it may be pasted into an interactive shell)" "! grep -q '$TAB' '$LNX'"

missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort' "$BB" | grep -v 'sprintf' || true)
check "bb10: uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "bb10: sleep only as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$BB' | grep -q ."
check "bb10: no awk extension (strtonum, gensub, tolower, ...)" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$BB' | grep -q ."
for f in "$BB" "$LB"; do
    n=$(basename "$f" .body)
    writes=$(grep -nE '>' "$f" | awk '{
        line = $0
        gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line)
        if (line ~ />/) print $0 }')
    check "$n: no redirection into a file" "[ -z \"\$writes\" ]"
    [ -n "$writes" ] && echo "$writes"
    check "$n: no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot" \
        "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown' '$f' | grep -q ."
done
calls=$(grep -c '"\$Q" -l "\$LOG"' "$BB")
good=$(grep -cE '\$\("\$Q" -l "\$LOG" (peek "\$1" "\$2"|tlmm "\$1" "\$2"|ssbi "\$1" 1) 2>&1\)' "$BB")
check "bb10: physmem-read runs in 3 places, peek, tlmm and ssbi only, always with the log" "[ \"\$calls\" = 3 ] && [ \"\$good\" = 3 ]"
other=$(grep -n '"\$Q"' "$BB" | grep -vE '"\$Q" -l "\$LOG"|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"' || true)
check "bb10: no other line executes physmem-read" "[ -z \"\$other\" ]"
check "bb10: pathtrust is only queried" "[ \"\$(grep -c '\"\$PT\"' '$BB')\" = \"\$(grep -c '\"\$PT\" -t \"\$Q\"' '$BB')\" ]"
check "bb10: no --risky" "! grep -n -- '--risky' '$BB' | grep -q ."
check "bb10: the SLIMbus block 0x2808xxxx is not read" "! grep -niE '2808[0-9a-f]{4}' '$BB' | grep -q ."
check "linux: devmem is run in one place, with one address" \
    "[ \"\$(grep -cE '(\\$\\(|^[[:space:]]*|[;|&][[:space:]]*)devmem ' '$LB')\" = 1 ] && grep -q 'v=\$(devmem \"\$1\" 2>/dev/null)' '$LB'"
check "linux: no i2cset, i2ctransfer or i2cdump; i2cget only for 9 0x40 0x0b" \
    "! grep -nwE 'i2cset|i2ctransfer|i2cdump|i2cdetect' '$LB' | grep -q . && [ \"\$(grep -c 'i2cget -y' '$LB')\" = 1 ] && grep -q 'i2cget -y 9 0x40 0x0b' '$LB'"

# ---------- 2. BB10 script ----------
B=$W/bb10
sed -e "s#^D=/var/rootdata/bb2droid\$#D=$B#" -e "s#^PT=/proc/boot/pathtrust\$#PT=$B/bin/pathtrust#" \
    -e 's#/usr/bin/sleep#sleep#' "$BB10" > "$B/script.sh"
check "bb10: test copy differs in the paths only" \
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
map_on() {
    cat <<'EOF'
mmio 28000000 00000007
mmio 28000004 00000012
mmio 28000008 00000011
mmio 2800000c 00000055
mmio 28000014 00000000
mmio 28000018 00010000
mmio 28000060 f600005a
mmio 28000064 000001f5
mmio 28000068 00000000
mmio 2800006c f620035a
mmio 28000070 000001f5
mmio 28000074 00000002
mmio 280000cc fb00075a
mmio 280000d0 000001fa
mmio 280000d4 00000003
mmio 280000e4 00000000
mmio 009034c0 00000110
mmio 00902628 00000003
mmio 008013b0 00000284
mmio 008013b4 00000000
mmio 008013c0 00000006
mmio 008013c4 00000000
mmio 008013d0 00000006
mmio 008013d4 00000001
mmio 008013e0 00000001
mmio 008013e4 00000000
mmio 0080207c 00000001
mmio 28080000 00000001
mmio 28080014 00000480
mmio 28080200 00000003
mmio 28080204 0000001c
mmio 28080210 87000000
mmio 28080400 000d0d03
mmio 28080404 00000000
mmio 28080600 00000001
mmio 28080604 00000000
ssbi 0e8 0a
ssbi 0de a8
ssbi 1e8 86
ssbi 161 19
ssbi 171 19
EOF
}
map_on > "$W/map-on.txt"
map_on | sed -e 's/^mmio 280000cc .*/mmio 280000cc fb00005a/' -e 's/^mmio 280000d4 .*/mmio 280000d4 00000000/' \
    -e 's/^mmio 2800006c .*/mmio 2800006c f600005a/' -e 's/^mmio 28000074 .*/mmio 28000074 00000000/' \
    -e 's/^ssbi 161 .*/ssbi 161 18/' > "$W/map-off.txt"

runb() {    # runb <map> <access file> <output file> <args...>
    m=$1; a=$2; o=$3
    shift 3
    : > "$a"
    AUDIOPROBE_FAKE_MAP=$m AUDIOPROBE_FAKE_ACCESS=$a ksh "$B/script.sh" "$@" > "$o" 2>&1
}

AUDIOPROBE_FAKE_MAP=$W/map-on.txt AUDIOPROBE_FAKE_ACCESS=$W/b-none.acc
export AUDIOPROBE_FAKE_MAP AUDIOPROBE_FAKE_ACCESS
runb "$W/map-on.txt" "$W/b-nosum.acc" "$W/b-nosum.out" sample 2 0
check "bb10: refuses without a checksum and runs nothing" "has '$W/b-nosum.out' 'FAIL no checksum given' && [ ! -s '$W/b-nosum.acc' ]"
BB2DROID_AUDIO_PROBE_CKSUM=1:2 runb "$W/map-on.txt" "$W/b-badsum.acc" "$W/b-badsum.out" sample 2 0
check "bb10: refuses a wrong checksum and runs nothing" "has '$W/b-badsum.out' 'Not the binary you built' && [ ! -s '$W/b-badsum.acc' ]"
BB2DROID_AUDIO_PROBE_CKSUM=$SUM runb "$W/map-on.txt" "$W/b-untrusted.acc" "$W/b-untrusted.out" sample 2 0
check "bb10: refuses an untrusted physmem-read and runs nothing" "has '$W/b-untrusted.out' 'is not trusted' && [ ! -s '$W/b-untrusted.acc' ]"
: > "$B/trusted"
BB2DROID_AUDIO_PROBE_CKSUM=$SUM runb "$W/map-on.txt" "$W/b-check.acc" "$W/b-check.out" check
check "bb10: check stage reads no hardware" "has '$W/b-check.out' 'VERDICT check ok' && [ ! -s '$W/b-check.acc' ]"

BB2DROID_AUDIO_PROBE_CKSUM=$SUM runb "$W/map-on.txt" "$W/b-on.acc" "$W/b-on.out" sample 3 0
O=$W/b-on.out
check "bb10 on: three samples and the verdict" "has '$O' 'AUDIOPROBE VERDICT sample ok' && [ \"\$(grep -c ' slimbus_clk ' '$O')\" = 3 ]"
check "bb10 on: PLL4 decoded" "has '$O' 'sample=1/3 pll4 mode=0x00000007 l=0x00000012' && has '$O' 'active=1 plan_khz=491520 apps_vote=1'"
check "bb10 on: SLIMbus core clock decoded (24.576 MHz)" "has '$O' 'branch=1 root=1 mnd=1 core_runs=1 bam_runs=1 khz_if_on=24576'"
check "bb10 on: speaker clock decoded (12.288 MHz)" "has '$O' 'codec_spkr_clk ns=0xf620035a md=0x000001f5 status=0x00000002 osr_branch=1 root=1 osr_runs=1 bit_branch=0 khz_if_on=12288'"
check "bb10 on: TLMM line of physmem-read passed on" "has '$O' 'sample=2/3 tlmm gpio=60 func=1 dir=in pull=keeper'"
check "bb10 on: rails decoded" "has '$O' 'pm l25=0xa8 enable=1 uv_if_advanced=1250000' && has '$O' 'pm s4=0x86 uv_if_advanced=825000 uv_if_legacy=1800000'"
check "bb10 on: PM GPIO 18 bank 1 decoded" "has '$O' 'pm gpio=18 raw=0x19 bank=1 mode=out buffer=cmos value=1'"
check "bb10 on: summary" "has '$O' 'summary samples=3 pll4_active=3 slimbus_core_runs=3 spkr_osr_runs=3 mic_osr_runs=0 gpio18_bank1=3 gpio18_high=3 gpio34_bank1=3 gpio34_high=3'"
A=$W/b-on.acc
check "bb10 on: physmem-read only with -l and peek, tlmm or ssbi" "! grep '^CALL' '$A' | grep -vE '^CALL -l (peek|tlmm|ssbi) ' | grep -q ."
check "bb10 on: every address read is in the map, none in 0x2808xxxx" "! grep -qE '^UNLISTED|^OTHER|^MMIO 0x2808' '$A'"
check "bb10 on: 13 physmem-read runs per sample" "[ \"\$(grep -c '^CALL' '$A')\" = 39 ]"

BB2DROID_AUDIO_PROBE_CKSUM=$SUM runb "$W/map-off.txt" "$W/b-off.acc" "$W/b-off.out" sample 2 0
check "bb10 off: clocks off and PM GPIO 18 low counted" "has '$W/b-off.out' 'summary samples=2 pll4_active=2 slimbus_core_runs=0 spkr_osr_runs=0 mic_osr_runs=0 gpio18_bank1=2 gpio18_high=0'"
AUDIOPROBE_FAKE_FAULT=280000cc BB2DROID_AUDIO_PROBE_CKSUM=$SUM runb "$W/map-on.txt" "$W/b-fault.acc" "$W/b-fault.out" sample 3 0
check "bb10 fault: stops at the first sample with the raw fault line" \
    "has '$W/b-fault.out' 'sample=1/3 FAIL physmem-read rc=4' && has '$W/b-fault.out' 'raw PHYSMEM FAULT' && has '$W/b-fault.out' 'VERDICT sample stopped at sample 1' && ! has '$W/b-fault.out' 'sample=2/3'"
runb "$W/map-on.txt" "$W/b-usage.acc" "$W/b-usage.out" frobnicate
check "bb10: unknown stage prints the usage" "has '$W/b-usage.out' 'usage:'"

# ---------- 3. Linux script ----------
L=$W/lnx
sed -e "s#/dev/mem#$L/dev/mem#g" -e "s#/dev/i2c-9#$L/dev/i2c-9#g" -e "s#/proc/cmdline#$L/proc/cmdline#g" "$LNX" > "$L/script.sh"
check "linux: test copy differs in the device paths only" \
    "[ \"\$(diff '$LNX' '$L/script.sh' | grep -c '^>')\" = \"\$(grep -cE '/dev/mem|/dev/i2c-9|/proc/cmdline' '$LNX')\" ]"
: > "$L/dev/mem"
: > "$L/dev/i2c-9"
echo "console=ttyGS0 q20_audio=probe q20_bl=on" > "$L/proc/cmdline"
cat > "$L/bin/devmem" <<'EOF'
#!/bin/sh
echo "DEVMEM $*" >> "$AUDIOPROBE_FAKE_ACCESS"
if [ $# -ne 1 ]; then echo "WRITE-OR-WIDTH $*" >> "$AUDIOPROBE_FAKE_ACCESS"; exit 1; fi
awk -v a="$1" -v acc="$AUDIOPROBE_FAKE_ACCESS" '
function norm(s) { s = tolower(s); sub(/^0x/, "", s); while (length(s) < 8) s = "0" s; return s }
$1 == "mmio" { m[$2] = $3 }
END {
    k = norm(a)
    if (substr(k, 1, 4) == "2808" && index("02468ace", substr(m["280000d4"], 8, 1)) > 0) print "HANG " k >> acc
    if (!(k in m)) { print "UNLISTED " k >> acc; print "0x00000000"; exit }
    print "0x" toupper(m[k])
}' "$AUDIOPROBE_FAKE_MAP"
EOF
cat > "$L/bin/dmesg" <<'EOF'
#!/bin/sh
cat <<'LOG'
[    1.000000] unrelated: line
[    9.100000] q20: audio: clocks as found: SLIMbus NS 0xfb00075a MD 0x000001fa status 0x00000003: branch 1 root 1 mnd 1, core runs 1
[    9.300000] msm_slim_ctrl msm_slim_ctrl.1: Q20: no BAM: received messages are read from the manager registers
[    9.400000] slimbus:1 laddr:0x3, EAPC:0x1:0x60
[    9.500000] wcd9xxx_check_codec_type: Read codec idbytes & version
[    9.500001] byte_0[00000002] byte_1[00000000] byte_2[00000000]
[    9.500002]  byte_3[00000001] version = 1
[    9.600000] q20: audio: codec: tabla2x-slim bound: logical address 3, interface logical address 4, ID bytes 02 00 00 01, version 1
[    9.700000] another: unrelated line
LOG
EOF
cat > "$L/bin/i2cget" <<'EOF'
#!/bin/sh
echo "I2CGET $*" >> "$AUDIOPROBE_FAKE_ACCESS"
echo 0x92
EOF
chmod +x "$L/bin/devmem" "$L/bin/dmesg" "$L/bin/i2cget"
for t in tr grep sed head awk uname cat; do
    p=$(command -v $t) && ln -s "$p" "$L/nobin/$t"
done

runl() {    # runl <map> <access file> <output file> <PATH>
    : > "$2"
    AUDIOPROBE_FAKE_MAP=$1 AUDIOPROBE_FAKE_ACCESS=$2 PATH=$4 $RUNSH "$L/script.sh" > "$3" 2>&1
}
runl "$W/map-on.txt" "$W/l-on.acc" "$W/l-on.out" "$L/bin:$PATH"
O=$W/l-on.out
check "linux on: q20_audio word and the verdict" "has '$O' 'AUDIOPROBE kernel ' && has '$O' 'q20_audio=probe' && has '$O' 'AUDIOPROBE VERDICT done'"
check "linux on: kernel lines kept, others dropped" \
    "has '$O' 'AUDIOPROBE kernel [    9.600000] q20: audio: codec: tabla2x-slim bound' && has '$O' 'byte_3[00000001] version = 1' && ! has '$O' 'unrelated'"
check "linux on: PLL4 and SLIMbus core clock decoded" "has '$O' 'active=1 plan_khz=491520 apps_vote=1' && has '$O' 'branch=1 root=1 mnd=1 core_runs=1 bam_runs=1 khz_if_on=24576'"
check "linux on: speaker clock decoded" "has '$O' 'AUDIOPROBE codec_spkr_clk ns=0xf620035a md=0x000001f5 status=0x00000002 osr_branch=1 root=1 osr_runs=1 bit_branch=0 khz_if_on=12288'"
check "linux on: TLMM decoded" "has '$O' 'AUDIOPROBE tlmm gpio=59 cfg=0x00000284 func=1 pull=none drv_ma=6 oe=1 in=0 out=0' && has '$O' 'AUDIOPROBE tlmm slimbus_slew_reg=0x00000001'"
check "linux on: manager read and decoded" \
    "has '$O' 'frm_cfg=0x000d0d03 enable=1 active=1 clk_gear=10 root_freq=1 ref_clk_gear=10 intr_wake=1' && has '$O' 'mgr_cfg=0x00000003 enable=1 rx_msgq=1 mgr_status=0x0000001c msgq_pipe=7'"
check "linux on: headset chip register read once" "has '$O' 'value=0x92 (0x9x: the Maxim MAX97236 vendor ID)' && [ \"\$(grep -c '^I2CGET -y 9 0x40 0x0b\$' '$W/l-on.acc')\" = 1 ]"
check "linux on: devmem only with one address, every address in the map" "! grep -qE '^WRITE|^UNLISTED|^HANG' '$W/l-on.acc'"
runl "$W/map-off.txt" "$W/l-off.acc" "$W/l-off.out" "$L/bin:$PATH"
check "linux off: manager not read" "has '$W/l-off.out' 'slimbus_manager not read: core clock status=0x00000000' && ! grep -q '2808' '$W/l-off.acc'"
check "linux off: no stalled read" "! grep -qE '^HANG|^WRITE' '$W/l-off.acc'"
runl "$W/map-on.txt" "$W/l-nodev.acc" "$W/l-nodev.out" "$L/nobin"
check "linux: refuses without devmem" "has '$W/l-nodev.out' 'FAIL needs devmem and ' && [ ! -s '$W/l-nodev.acc' ]"
mv "$L/bin/i2cget" "$L/i2cget.off"
runl "$W/map-on.txt" "$W/l-noi2c.acc" "$W/l-noi2c.out" "$L/bin:$L/nobin"
check "linux: without i2cget says so" "has '$W/l-noi2c.out' 'headset_chip not read: no i2cget in this shell'"
mv "$L/i2cget.off" "$L/bin/i2cget"

# ---------- 4. headset chip script (headset-test.sh, read in with these counters) ----------
HEADSET_TEST_SOURCED=1
. "$HERE/headset-test.sh"

# ---------- 5. amplifier finder and its diff (amp-finder-test.sh, read in with these counters) ----------
AMPFIND_TEST_SOURCED=1
. "$HERE/amp-finder-test.sh"

echo "HOSTTEST pass=$passes fail=$fails"
[ "$fails" = 0 ]
