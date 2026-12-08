#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of bb10-amp-finder.sh and amp-finder-diff.py. Does not contact a phone. run.sh reads
# it in last, so its checks count in run.sh's HOSTTEST line; run alone it prints its own:
#
#   sh tools/audio-probe/hosttest/amp-finder-test.sh
#
#   1. Static checks of bb10-amp-finder.sh: syntax (sh, ksh), no write of any kind (physmem-read
#      only peek/tlmm/ssbi with the log, no --risky, no redirection into a file), no command the
#      BB10 shell lacks, no awk extension, the SLIMbus block never named, and the read list. The
#      diff must parse and use the standard library only.
#   2. A copy of the finder with only its paths changed, under ksh with fake-physmem-read.py:
#      refusals (no checksum, wrong checksum, untrusted, bad label: nothing read), decoding of
#      planted values, the access record (only the listed registers, 11 physmem-read runs per
#      sample, in the listed order), a read fault, a reply short of a pin, lastlog.
#   3. End to end: quiet, playing and after runs against maps with planted followers (TLMM 57 in
#      GPIO function 0 driven 0, 1, 0; PM GPIO 24 in bank 1 with its value following; PM GPIO 30
#      changing bank; MPP 7; the NCP enable; RPM word 9) and planted noise (TLMM 33, an input
#      that toggles; RPM word 7, the sequence counter). The diff must list exactly the planted
#      followers, put the noise under noisy, and refuse input it does not know without a
#      traceback.
# Output goes to tools/audio-probe/out/work/hosttest/amp/.

if [ "${AMPFIND_TEST_SOURCED:-}" != 1 ]; then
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

# A shell may keep a variable set for one function call (VAR=x f) after the call returns.
unset BB2DROID_AUDIO_PROBE_CKSUM AUDIOPROBE_FAKE_FAULT
AF=$TOP/bb10-amp-finder.sh
DF=$TOP/amp-finder-diff.py
FW=$TOP/out/work/hosttest/amp
[ -n "$TOP" ] && rm -rf "$FW"
mkdir -p "$FW/phone/bin"

# ---------- 1. static checks ----------
check "amp: sh -n" "sh -n '$AF'"
check "amp: ksh -n" "ksh -n '$AF'"
check "amp: ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$AF' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"
FBODY=$FW/finder.body
grep -v '^[[:space:]]*#' "$AF" > "$FBODY"
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort' "$FBODY" | grep -v 'sprintf' || true)
check "amp: uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "amp: sleep only as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$FBODY' | grep -q ."
check "amp: no awk extension (strtonum, gensub, tolower, ...)" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$FBODY' | grep -q ."
writes=$(grep -nE '>' "$FBODY" | awk '{
    line = $0
    gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line); gsub(/>=/, "", line)
    if (line ~ />/) print $0 }')
check "amp: no redirection into a file" "[ -z \"\$writes\" ]"
[ -n "$writes" ] && echo "$writes"
check "amp: no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot" \
    "! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown' '$FBODY' | grep -q ."
calls=$(grep -c '"\$Q" -l "\$LOG"' "$FBODY")
good=$(grep -cE '\$\("\$Q" -l "\$LOG" (peek "\$1" "\$2"|tlmm "\$1" "\$2"|ssbi "\$1" "\$2") 2>&1\)' "$FBODY")
check "amp: physmem-read runs in 3 places, peek, tlmm and ssbi only, always with the log" "[ \"\$calls\" = 3 ] && [ \"\$good\" = 3 ]"
other=$(grep -n '"\$Q"' "$FBODY" | grep -vE '"\$Q" -l "\$LOG"|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"' || true)
check "amp: no other line executes physmem-read" "[ -z \"\$other\" ]"
check "amp: pathtrust is only queried" "[ \"\$(grep -c '\"\$PT\"' '$FBODY')\" = \"\$(grep -c '\"\$PT\" -t \"\$Q\"' '$FBODY')\" ]"
check "amp: no --risky" "! grep -n -- '--risky' '$FBODY' | grep -q ."
check "amp: the SLIMbus block 0x2808xxxx is not named" "! grep -niE '2808[0-9a-f]{4}' '$FBODY' | grep -q ."
reads=$(grep -E '^[[:space:]]+(tl|rs|rd) [0-9$]' "$FBODY" | awk '{ printf "%s %s %s;", $1, $2, $3 }')
check "amp: read list is tlmm 0-151, ssbi 150x44, 050x12, the REGS one by one, peek 00108000x32" \
    "[ \"\$reads\" = 'tl 0 151;rs 150 44;rs 050 12;rs \$a 1;rd 00108000 32;' ] && grep -qx 'REGS=\"0de 1e8 0be 0e0 090 06e 070\"' '$FBODY'"
check "diff: parses as Python 3" "python3 -I -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' '$DF'"
imports=$(grep -E '^(import|from) ' "$DF" | awk '{ print $2 }' | sort -u | awk '{ printf "%s ", $0 }')
check "diff: standard library only (argparse collections json re sys)" "[ \"\$imports\" = 'argparse collections json re sys ' ]"

# ---------- 2. the finder against the fake ----------
FB=$FW/phone
sed -e "s#^D=/var/rootdata/bb2droid\$#D=$FB#" -e "s#^PT=/proc/boot/pathtrust\$#PT=$FB/bin/pathtrust#" \
    -e 's#/usr/bin/sleep#sleep#' "$AF" > "$FB/script.sh"
check "amp: test copy differs in the paths only" \
    "[ \"\$(diff '$AF' '$FB/script.sh' | grep -c '^>')\" = \"\$(grep -cE '^D=|^PT=|/usr/bin/sleep' '$AF')\" ]"
cat > "$FB/physmem-read" <<EOF
#!/bin/sh
exec python3 -I "$HERE/fake-physmem-read.py" "\$@"
EOF
cat > "$FB/bin/pathtrust" <<EOF
#!/bin/sh
[ "\$1" = "-t" ] && [ -f "$FB/trusted" ] && exit 0
exit 1
EOF
chmod +x "$FB/physmem-read" "$FB/bin/pathtrust"
FSUM=$(cksum < "$FB/physmem-read" | awk '{print $1 ":" $2}')

# genmap <quiet|playing|after>: every register the finder reads. Planted followers: TLMM 57
# (function 0, output enabled) drives 0, 1, 0; PM GPIO 24 shows bank 1 with value 0, 1, 0; PM
# GPIO 30 shows bank 3 when quiet and bank 1 from then on; MPP 7 output low, high, low; the NCP
# is off, on, then on and off by turns; RPM word 9 is 0, 1, 1. Noise: TLMM 33 reads 0 and 1 by
# turns, RPM word 7 counts. Fixed values for decoding: TLMM 59, PM GPIO 1-3 (banks 0, 2, 4),
# 18 (bank 3), 34 (bank 1), MPP 4 (current sink), the rails.
genmap() {
    awk -v role="$1" 'BEGIN {
        for (n = 0; n < 152; n++) {
            cfg = "00000001"; io = "00000000"
            if (n == 59) cfg = "00000284"
            if (n == 57) { cfg = "00000200"; if (role == "playing") io = "00000003" }
            if (n == 33) io = "00000000 00000001"
            printf "mmio %08x %s\nmmio %08x %s\n", 8392704 + 16 * n, cfg, 8392708 + 16 * n, io
        }
        for (n = 1; n <= 44; n++) {
            v = "b4"
            if (n == 1) v = "05"
            if (n == 2) v = "28"
            if (n == 3) v = "42"
            if (n == 24) v = (role == "playing") ? "19" : "18"
            if (n == 30) v = (role == "quiet") ? "b4" : "19"
            if (n == 34) v = "19"
            printf "ssbi %03x %s\n", 335 + n, v
        }
        for (n = 1; n <= 12; n++) {
            v = "00"
            if (n == 4) v = "a1"
            if (n == 7) v = (role == "playing") ? "25" : "24"
            printf "ssbi %03x %s\n", 79 + n, v
        }
        printf "ssbi 0de a8\nssbi 1e8 c6\nssbi 0be d8\nssbi 0e0 9e\nssbi 06e 40\nssbi 070 00\n"
        printf "ssbi 090 %s\n", (role == "quiet") ? "06" : (role == "playing") ? "86" : "86 06"
        for (w = 0; w < 32; w++) {
            v = sprintf("%08x", 4096 + w)
            if (w == 7) v = "00000010 00000012 00000014"
            if (w == 9) v = (role == "quiet") ? "00000000" : "00000001"
            printf "mmio %08x %s\n", 1081344 + 4 * w, v
        }
    }'
}
for role in quiet playing after; do genmap $role > "$FW/map-$role.txt"; done

runa() {    # runa <map> <access file> <output file> <args...>
    m=$1; a=$2; o=$3
    shift 3
    : > "$a"
    AUDIOPROBE_FAKE_MAP=$m AUDIOPROBE_FAKE_ACCESS=$a ksh "$FB/script.sh" "$@" > "$o" 2>&1
}
MQ=$FW/map-quiet.txt

runa "$MQ" "$FW/nosum.acc" "$FW/nosum.out" sample quiet 2 0
check "amp: refuses without a checksum and runs nothing" "has '$FW/nosum.out' 'AMPFIND FAIL no checksum given' && [ ! -s '$FW/nosum.acc' ]"
BB2DROID_AUDIO_PROBE_CKSUM=1:2 runa "$MQ" "$FW/badsum.acc" "$FW/badsum.out" sample quiet 2 0
check "amp: refuses a wrong checksum and runs nothing" "has '$FW/badsum.out' 'Not the binary you built' && [ ! -s '$FW/badsum.acc' ]"
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/untrusted.acc" "$FW/untrusted.out" sample quiet 2 0
check "amp: refuses an untrusted physmem-read and runs nothing" "has '$FW/untrusted.out' 'is not trusted' && [ ! -s '$FW/untrusted.acc' ]"
: > "$FB/trusted"
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/label.acc" "$FW/label.out" sample 'Quiet;x' 2 0
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/nolabel.acc" "$FW/nolabel.out" sample
check "amp: refuses a bad or missing label and runs nothing" \
    "has '$FW/label.out' \"label 'Quiet;x' refused\" && [ ! -s '$FW/label.acc' ] && has '$FW/nolabel.out' \"label '' refused\" && [ ! -s '$FW/nolabel.acc' ]"
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/check.acc" "$FW/check.out" check
check "amp: check stage reads no hardware" "has '$FW/check.out' 'AMPFIND VERDICT check ok' && has '$FW/check.out' 'trust query rc=0' && [ ! -s '$FW/check.acc' ]"
runa "$MQ" "$FW/usage.acc" "$FW/usage.out" frobnicate
check "amp: unknown stage prints the usage" "has '$FW/usage.out' 'usage:' && [ ! -s '$FW/usage.acc' ]"

BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/quiet.acc" "$FW/quiet.txt" sample quiet 5 0
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$FW/map-playing.txt" "$FW/playing.acc" "$FW/playing.txt" sample playing 5 0
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$FW/map-after.txt" "$FW/after.acc" "$FW/after.txt" sample after 3 0
O=$FW/quiet.txt
check "amp: five samples and the verdict" "has '$O' 'AMPFIND VERDICT sample ok' && has '$O' 'AMPFIND note label=quiet samples=5 pause=0' && [ \"\$(grep -c ' rpm word=31 ' '$O')\" = 5 ]"
per=$(awk '$3 == "sample=2/5" { n[$4]++ } END { printf "tlmm=%d pmgpio=%d mpp=%d reg=%d rpm=%d", n["tlmm"], n["pmgpio"], n["mpp"], n["reg"], n["rpm"] }' "$O")
check "amp: per sample 152 TLMM, 44 PM GPIO, 12 MPP, 7 regulator, 32 RPM lines" "[ \"\$per\" = 'tlmm=152 pmgpio=44 mpp=12 reg=7 rpm=32' ]"
check "amp: every line is AMPFIND" "! grep -v '^AMPFIND ' '$O' | grep -q ."
hexes=$(grep ' sample=' "$O" | awk '{ for (i = 4; i <= NF; i++) if (index($i, "0x") && $i !~ /^(raw|value)=0x[0-9a-f]+$/) print $i }')
check "amp: no address in the item lines (hex only as raw= or value=)" "[ -z \"\$hexes\" ]"
check "amp: TLMM lines passed on" \
    "has '$O' 'AMPFIND quiet sample=1/5 tlmm gpio=57 func=0 dir=out pull=none drv=2mA oe=1 in=0 out=0' && has '$O' 'AMPFIND quiet sample=3/5 tlmm gpio=59 func=1 dir=out pull=none drv=6mA oe=1 in=0 out=0'"
check "amp: PM GPIO banks 0-4 decoded" \
    "has '$O' 'sample=1/5 pmgpio gpio=1 raw=0x05 bank=0 vin=s4 mode_enable=1' && has '$O' 'sample=1/5 pmgpio gpio=2 raw=0x28 bank=2 pull=down' && has '$O' 'sample=1/5 pmgpio gpio=3 raw=0x42 bank=4 function=paired' && has '$O' 'sample=1/5 pmgpio gpio=18 raw=0xb4 bank=3 strength=high pin=enabled' && has '$O' 'sample=1/5 pmgpio gpio=24 raw=0x18 bank=1 mode=out buffer=cmos value=0'"
check "amp: MPP decoded" \
    "has '$O' 'sample=1/5 mpp mpp=7 raw=0x24 type=d_output level=1 supply=s4 control=0 output=low' && has '$O' 'sample=1/5 mpp mpp=4 raw=0xa1 type=sink level=0 control=1 switch=on'"
check "amp: codec rails decoded" \
    "has '$O' 'sample=1/5 reg name=l25 type=nldo1200 raw=0xa8 enable=1 range=high vprog=40 uv_if_advanced=1250000' && has '$O' 'sample=1/5 reg name=s4 type=smps raw=0xc6 enable_if_advanced=1 enable_if_legacy=1 uv_if_advanced=1650000 uv_if_legacy=1800000'"
check "amp: other rails decoded" \
    "has '$O' 'sample=1/5 reg name=l9 type=pldo raw=0xd8 enable=1 pull_down=1 lpm=0 vprog=24' && has '$O' 'sample=1/5 reg name=l26 type=nldo1200 raw=0x9e enable=1 range=high vprog=30 uv_if_advanced=1125000' && has '$O' 'sample=1/5 reg name=ncp type=ncp raw=0x06 enable=0 vprog=6 uv=1800000' && has '$O' 'sample=1/5 reg name=usb_otg type=vs300 raw=0x40 enable=1 pull_down=0 mode=0' && has '$O' 'sample=1/5 reg name=hdmi_mvs type=vs300 raw=0x00 enable=0'"
check "amp: RPM words named" \
    "has '$O' 'sample=1/5 rpm word=0 name=version_major value=0x00001000' && has '$O' 'sample=1/5 rpm word=9 name=cxo_clk value=0x00000000' && has '$O' 'sample=1/5 rpm word=31 name=pm8921_s1_0 value=0x0000101f' && has '$O' 'sample=2/5 rpm word=7 name=sequence value=0x00000012'"
A=$FW/quiet.acc
check "amp: physmem-read only with -l and peek, tlmm or ssbi" "! grep '^CALL' '$A' | grep -vE '^CALL -l (peek|tlmm|ssbi) ' | grep -q ."
check "amp: 11 physmem-read runs per sample" "[ \"\$(grep -c '^CALL' '$A')\" = 55 ]"
order=$(grep '^CALL' "$A" | awk 'NR <= 11 { sub(/^CALL -l /, ""); printf "%s;", $0 }')
check "amp: one sample reads tlmm, PM GPIO, MPP, the seven rails, the RPM page in that order" \
    "[ \"\$order\" = 'tlmm 0 151;ssbi 150 44;ssbi 050 12;ssbi 0de 1;ssbi 1e8 1;ssbi 0be 1;ssbi 0e0 1;ssbi 090 1;ssbi 06e 1;ssbi 070 1;peek 00108000 32;' ]"
check "amp: nothing outside the map, nothing in 0x2808xxxx" "! grep -qE '^UNLISTED|^OTHER|^MMIO 0x2808' '$A'"
awk 'BEGIN { for (n = 0; n < 152; n++) printf "0x%08x\n0x%08x\n", 8392704 + 16 * n, 8392708 + 16 * n
    for (w = 0; w < 32; w++) printf "0x%08x\n", 1081344 + 4 * w }' | sort > "$FW/want-mmio.txt"
awk 'BEGIN { for (n = 0; n < 44; n++) printf "0x%03x\n", 336 + n; for (n = 0; n < 12; n++) printf "0x%03x\n", 80 + n
    print "0x0de"; print "0x1e8"; print "0x0be"; print "0x0e0"; print "0x090"; print "0x06e"; print "0x070" }' | sort > "$FW/want-ssbi.txt"
awk '$1 == "MMIO" { print $2 }' "$A" | sort -u > "$FW/got-mmio.txt"
awk '$1 == "SSBI" { print $2 }' "$A" | sort -u > "$FW/got-ssbi.txt"
check "amp: memory read is exactly TLMM 0-151 and RPM status words 0-31" "cmp -s '$FW/want-mmio.txt' '$FW/got-mmio.txt'"
check "amp: PMIC read is exactly PM GPIO 1-44, MPP 1-12 and the seven rails" "cmp -s '$FW/want-ssbi.txt' '$FW/got-ssbi.txt'"

AUDIOPROBE_FAKE_FAULT=00801390 BB2DROID_AUDIO_PROBE_CKSUM=$FSUM runa "$MQ" "$FW/fault.acc" "$FW/fault.txt" sample after 3 0
check "amp: a read fault stops the run at sample 1 with the raw lines" \
    "has '$FW/fault.txt' 'AMPFIND after sample=1/3 FAIL physmem-read rc=4' && has '$FW/fault.txt' 'AMPFIND after sample=1/3 raw PHYSMEM FAULT' && has '$FW/fault.txt' 'AMPFIND VERDICT sample stopped at sample 1' && ! has '$FW/fault.txt' 'sample=2/3' && ! has '$FW/fault.txt' 'sample=1/3 tlmm '"
check "amp: a fault in the first read runs nothing more" "[ \"\$(grep -c '^CALL' '$FW/fault.acc')\" = 1 ]"
unset AUDIOPROBE_FAKE_FAULT
runa "$MQ" "$FW/lastlog.acc" "$FW/lastlog.out" lastlog
check "amp: lastlog shows the end of the log" \
    "[ \"\$(grep -c '^AMPFIND lastlog ' '$FW/lastlog.out')\" = 8 ] && [ \"\$(tail -1 '$FW/lastlog.out')\" = 'AMPFIND lastlog PHYSMEM RESULT rc=4 READ-FAULT' ] && [ ! -s '$FW/lastlog.acc' ]"
# A reader that succeeds but leaves out a pin: the sample must stop instead of printing a gap.
mv "$FB/physmem-read" "$FW/physmem-read.good"
cat > "$FB/physmem-read" <<EOF
#!/bin/sh
python3 -I "$HERE/fake-physmem-read.py" "\$@" | awk '!/^PHYSMEM tlmm gpio=151 /'
EOF
chmod +x "$FB/physmem-read"
FSUM2=$(cksum < "$FB/physmem-read" | awk '{print $1 ":" $2}')
BB2DROID_AUDIO_PROBE_CKSUM=$FSUM2 runa "$MQ" "$FW/short.acc" "$FW/short.txt" sample quiet 2 0
mv "$FW/physmem-read.good" "$FB/physmem-read"
check "amp: a reply short of a pin stops the run without item lines" \
    "has '$FW/short.txt' 'AMPFIND quiet sample=1/2 FAIL not read or not understood: tlmm=151/152' && has '$FW/short.txt' 'AMPFIND VERDICT sample stopped at sample 1' && ! grep -q 'sample=1/2 tlmm ' '$FW/short.txt'"

# ---------- 3. the diff, end to end ----------
jget() {    # jget <json file> <Python expression over d>
    python3 -I -c 'import json, sys; d = json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"d": d}))' "$1" "$2"
}
items() { jget "$1" "';'.join(e['item'] for e in $2)"; }
J=$FW/diff.json
python3 -I "$DF" "$FW/quiet.txt" "$FW/playing.txt" "$FW/after.txt" --json "$J" > "$FW/diff.txt" 2> "$FW/diff.err"
rc=$?
check "diff: runs, exit 0, nothing on stderr" "[ $rc = 0 ] && [ ! -s '$FW/diff.err' ] && [ -s '$J' ]"
check "diff: inputs counted" "[ \"\$(jget '$J' \"[d['inputs'][r]['samples'] for r in ('quiet', 'playing', 'after')]\")\" = '[5, 5, 3]' ]"
check "diff: lists exactly the planted followers" \
    "[ \"\$(items '$J' \"d['follows']\")\" = 'tlmm gpio=57;pmgpio gpio=24;pmgpio gpio=30;mpp mpp=7;reg name=ncp;rpm word=9 name=cxo_clk' ]"
check "diff: puts the toggling input and the counter under noisy, nothing else" \
    "[ \"\$(items '$J' \"d['noisy']\")\" = 'tlmm gpio=33;rpm word=7 name=sequence' ]"
check "diff: TLMM 57 follows with in and out, back to quiet after" \
    "[ \"\$(jget '$J' \"[(m['field'], m['quiet'], m['playing']) for m in d['follows'][0]['fields']] + [d['follows'][0]['after']]\")\" = \"[('in', '0', '1'), ('out', '0', '1'), 'back to quiet']\" ]"
check "diff: after: PM GPIO 30 and RPM word 9 stay, the NCP is mixed" \
    "[ \"\$(jget '$J' \"[e['after'] for e in d['follows']]\")\" = \"['back to quiet', 'back to quiet', 'stays', 'back to quiet', 'mixed', 'stays']\" ]"
check "diff: noisy counts" "[ \"\$(jget '$J' \"dict(d['noisy'][0]['fields'][0]['quiet'])\")\" = \"{'0': 3, '1': 2}\" ]"
check "diff: candidates, one of each planted kind" \
    "[ \"\$(jget '$J' \"';'.join(k + '=' + ','.join(e['item'] for e in v) for k, v in d['candidates'].items() if k != 'pmgpio_never_bank1')\")\" = 'tlmm=tlmm gpio=57;pmgpio_bank1=pmgpio gpio=24;pmgpio_bank_follows=pmgpio gpio=30;mpp=mpp mpp=7;regulator_enable=reg name=ncp;rpm=rpm word=9 name=cxo_clk' ]"
check "diff: PM GPIO never in bank 1: all but 24, 30 and 34" \
    "[ \"\$(jget '$J' \"d['candidates']['pmgpio_never_bank1'] == [n for n in range(1, 45) if n not in (24, 30, 34)]\")\" = True ]"
T=$FW/diff.txt
check "diff: text report" \
    "has '$T' '(a) follows playback' && has '$T' 'in 0 to 1; out 0 to 1 | after: back to quiet' && has '$T' 'never shown in bank 1 in any sample (its level cannot be seen read-only): 1-23, 25-29, 31-33, 35-44' && grep -q 'tlmm gpio=33 .* in: quiet 0 (3), 1 (2); playing 0 (3), 1 (2); after 0 (2), 1 (1)' '$T'"
python3 -I "$DF" "$FW/quiet.txt" "$FW/playing.txt" > "$FW/diff2.txt" 2>&1
rc=$?
check "diff: without after says not sampled" "[ $rc = 0 ] && has '$FW/diff2.txt' 'after: not sampled' && ! has '$FW/diff2.txt' 'warning:'"
python3 -I "$DF" "$FW/playing.txt" "$FW/quiet.txt" > "$FW/diff3.txt" 2>&1
check "diff: warns when the labels do not match the order" "has '$FW/diff3.txt' 'given as the quiet run but its lines say playing'"
python3 -I "$DF" "$FW/quiet.txt" "$FW/playing.txt" "$FW/fault.txt" > "$FW/diff4.txt" 2>&1
rc=$?
check "diff: a failed after run is reported and left out" \
    "[ $rc = 0 ] && has '$FW/diff4.txt' 'after sample=1/3 failed: physmem-read rc=4' && has '$FW/diff4.txt' 'no complete sample: after is left out'"

{ echo "Warning: Permanently added 'phone' to the list of known hosts."; cat "$FW/quiet.txt"; } > "$FW/junk.txt"
python3 -I "$DF" "$FW/junk.txt" "$FW/playing.txt" > "$FW/junk.out" 2> "$FW/junk.err"
rc=$?
check "diff: refuses a line it does not know, naming file and line" \
    "[ $rc = 2 ] && has '$FW/junk.err' 'junk.txt:1: not a line of bb10-amp-finder.sh: Warning:' && [ ! -s '$FW/junk.out' ]"
{ cat "$FW/quiet.txt"; echo "AMPFIND quiet sample=5/5 tlmm func=0 oe=1"; } > "$FW/noid.txt"
python3 -I "$DF" "$FW/noid.txt" "$FW/playing.txt" > /dev/null 2> "$FW/noid.err"
rc=$?
check "diff: refuses an item without its pin" "[ $rc = 2 ] && has '$FW/noid.err' 'tlmm item without gpio='"
{ cat "$FW/quiet.txt"; echo "AMPFIND quiet sample=5/5 rpm word=3 junk"; } > "$FW/nokv.txt"
python3 -I "$DF" "$FW/nokv.txt" "$FW/playing.txt" > /dev/null 2> "$FW/nokv.err"
rc=$?
check "diff: refuses a token that is not key=value" "[ $rc = 2 ] && has '$FW/nokv.err' \"'junk' is not key=value\""
python3 -I "$DF" "$FW/no-such-file.txt" "$FW/playing.txt" > /dev/null 2> "$FW/nofile.err"
rc=$?
check "diff: a missing file is a message" "[ $rc = 2 ] && has '$FW/nofile.err' 'no-such-file.txt: cannot read'"
python3 -I "$DF" "$FW/quiet.txt" > /dev/null 2> "$FW/one.err"
rc=$?
check "diff: one file is a usage error" "[ $rc = 2 ] && has '$FW/one.err' 'usage:'"
python3 -I "$DF" "$FW/quiet.txt" "$FW/playing.txt" --json "$FW/no-such-dir/x.json" > /dev/null 2> "$FW/nojson.err"
rc=$?
check "diff: an unwritable JSON file is a message" "[ $rc = 1 ] && has '$FW/nojson.err' 'cannot write'"
check "diff: no traceback anywhere" "! cat '$FW'/*.err '$FW'/diff*.txt | grep -q Traceback"

if [ "${AMPFIND_TEST_SOURCED:-}" != 1 ]; then
    echo "HOSTTEST pass=$passes fail=$fails"
    [ "$fails" = 0 ]
fi
