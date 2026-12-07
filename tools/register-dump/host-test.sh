#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the register dump tools. Does not contact a phone.
#
#   sh tools/register-dump/host-test.sh
#
# What it does
#   1. Syntax check of device-regdump.sh (sh -n, ksh -n) and static checks (commands the BB10 shell
#      lacks, writes to files, physmem-read subcommands, bkltctl arguments, forbidden addresses).
#   2. regdump-compare.py --selftest.
#   3. Runs a copy of device-regdump.sh, with only its paths changed, under ksh. fake-physmem-read.py
#      stands in for physmem-read and small fake scripts for pathtrust, bkltctl and slog2info. It tries
#      a map with the clocks on, one with them off, one where they go off midway, an untrusted
#      binary, a missing or wrong checksum and a read fault, and inspects the access record.
#   4. Feeds the output of 3 to regdump-compare.py and expects no mismatch and nothing missing.
# Everything it writes goes to out/work/hosttest/ beside this script.
# Limit: it runs under the host's ksh93 and awk, which are not the phone's QNX sh and awk.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$HERE/out/work/hosttest
SCRIPT=$HERE/device-regdump.sh
fails=0

ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

rm -rf "$WORK"
mkdir -p "$WORK/dev/bin" "$WORK/dev/backlight"
echo "# host-test $(date)"

# ---------- 1. syntax and static checks ----------
check "sh -n" "sh -n '$SCRIPT'"
check "ksh -n" "ksh -n '$SCRIPT'"
check "ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$SCRIPT' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"

# the body without comment lines
BODY=$WORK/body.txt
grep -v '^[[:space:]]*#' "$SCRIPT" > "$BODY"

# commands the BB10 shell lacks or that behave differently there
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|cut|tail|grep|local|echo|seq|bc|expr|wc|sort' "$BODY" | grep -v 'sprintf' || true)
check "uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "sleep is only called as /usr/bin/sleep" "! grep -nE '(^|[^/])sleep ' '$BODY' | grep -q ."
check "no awk extension such as strtonum or gensub" "! grep -nE 'strtonum|gensub|systime|toupper|tolower|asort' '$BODY' | grep -q ."

# Redirections: only 2>&1, >/dev/null and 2>/dev/null are allowed. There must be no '>>'.
writes=$(grep -nE '>' "$BODY" | grep -v 'say "usage: ' | awk '{
	line = $0
	gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line)
	gsub(/>=/, "", line); gsub(/ > [0-9a-z(]/, "", line)
	if (line ~ />/) print $0 }' || true)
check "no redirection into a file (the only log is physmem-read -l)" "[ -z \"\$writes\" ]"
[ -n "$writes" ] && echo "$writes"
check "no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot or shutdown" \
	"! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown|flash|nuke' '$BODY' | grep -q ."
check "no ssh or scp" "! grep -nwE 'ssh|rssh|rssh.sh|scp' '$BODY' | grep -q ."

# physmem-read is called only from the three functions rd/tl/rs, with the subcommands peek, tlmm and ssbi.
calls=$(grep -oE '\$\("\$Q" ' "$BODY" | grep -c .)
good=$(grep -oE '\$\("\$Q" -l "\$LOG" (peek "\$2" "\$3"|tlmm "\$1" "\$2"|tlmm|ssbi "\$2" "\$3") 2>&1\)' "$BODY" | grep -c .)
check "physmem-read runs in 4 places, only peek, tlmm and ssbi, always with the -l log" "[ \"\$calls\" = 4 ] && [ \"\$good\" = 4 ]"
other=$(grep -n '"\$Q"' "$BODY" | grep -vE '\$\("\$Q" -l|cksum < "\$Q"|-f "\$Q"|"\$PT" -t "\$Q"|ls -ln "\$Q"' || true)
check "no other line executes physmem-read" "[ -z \"\$other\" ]"
[ -n "$other" ] && echo "$other"
check "no --risky, imem, wdt, alloc, smem, rpm, gic or pmicwd subcommand" \
	"! grep -nE -- '--risky|\\\$Q[^|]*[^a-z](imem|wdt|alloc|smem|rpm|gic|pmicwd)' '$BODY' | grep -q ."
check "IMEM 0x2A03F000 does not appear" "! grep -niE '2a03f' '$SCRIPT' | grep -v 'is never read' | grep -q ."
check "pathtrust is only queried (-t) and used once to register physmem-read" \
	"[ \"\$(grep -c '\"\$PT\" ' '$BODY')\" = \"\$(grep -cE '\"\\\$PT\" (-t \"\\\$Q\"|\"!\\\$Q\")' '$BODY')\" ]"

# bkltctl arguments: interface, a get function, display. No -h, -l, set_*, enable or disable.
check "bkltctl runs on one line (textout \"\$BK\" \$c display); no set_, enable, disable or fade_to" \
	"[ \"\$(grep '\"\$BK\"' '$BODY' | grep -v -- '-x \"\$BK\"' | grep -c .)\" = 1 ] && grep -q 'textout \"\$BK\" \$c display' '$BODY' && ! grep -nE 'set_|enable[^d]|disable|fade_to' '$BODY' | grep -q ."
check "nothing is written to /pps or /dev (cat and ls only)" "! grep -nE '(>|>>) ?/(pps|dev/[a-z])' '$BODY' | grep -v '/dev/null' | grep -q ."

# ---------- 2. self-test of the comparison script ----------
python3 -I "$HERE/regdump-compare.py" --selftest > "$WORK/selftest.txt" 2>&1
check "regdump-compare.py --selftest" "[ \$? = 0 ]"
grep -v '^ok' "$WORK/selftest.txt"

# ---------- 3. the on-phone script against the fake physmem-read ----------
DEV=$WORK/dev
cat > "$DEV/physmem-read" <<EOF
#!/bin/sh
exec python3 -I "$HERE/fake-physmem-read.py" "\$@"
EOF
cat > "$DEV/bin/pathtrust" <<EOF
#!/bin/sh
# Fake pathtrust: -t reports trusted once the marker file exists. Registering creates the marker.
if [ "\$1" = "-t" ]; then
	[ -f "$DEV/trusted" ] && { echo "'\$2': trusted"; exit 0; }
	echo "'\$2': untrusted"; exit 1
fi
case \$1 in
'!'*) : > "$DEV/trusted"; exit 0 ;;
esac
exit 2
EOF
cat > "$DEV/bin/bkltctl" <<EOF
#!/bin/sh
echo "\$*" >> "$DEV/bkltctl-args.txt"
echo "fake bkltctl \$*: 42"
EOF
cat > "$DEV/bin/slog2info" <<EOF
#!/bin/sh
echo "Jan 01 00:00:01.123 backlight.1234 default 0 lm3585_init: Kronenbourg revision: fake"
echo "Jan 01 00:00:01.200 other.1 default 0 unrelated line"
echo "Jan 01 00:00:02.000 startup.1 default 0 PCB Board rev: fake"
EOF
cat > "$DEV/bin/pidin" <<EOF
#!/bin/sh
echo "CPU:ARM Release:fake BootTime:Jan 01 00:00:00 UTC 2000"
EOF
chmod +x "$DEV/physmem-read" "$DEV/bin/"*
: > "$DEV/backlight/display"
CK=$(cksum < "$DEV/physmem-read" | awk '{print $1 ":" $2}')

# A copy with only the paths changed. Substitutions are counted so that none misses silently.
TEST=$WORK/device-regdump.hosttest.sh
python3 -I - "$SCRIPT" "$TEST" "$DEV" <<'EOF'
import sys
src, dst, dev = sys.argv[1:4]
text = open(src, encoding="utf-8").read()
subs = [
    ("D=/var/rootdata/bb2droid\n", f"D={dev}\n", 1),
    ("PT=/proc/boot/pathtrust\n", f"PT={dev}/bin/pathtrust\n", 1),
    ("BK=/proc/boot/bkltctl\n", f"BK={dev}/bin/bkltctl\n", 1),
    ("\tPATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin\n", f"\tPATH={dev}/bin:/bin:/usr/bin\n", 1),
    ("/usr/bin/sleep 1", "/bin/sleep 0", None),
    ("/dev/backlight/", f"{dev}/backlight/", None),
]
for old, new, want in subs:
    n = text.count(old)
    if n == 0 or (want and n != want):
        sys.exit(f"substitution count for {old!r}: {n}")
    text = text.replace(old, new)
open(dst, "w", encoding="utf-8").write(text)
EOF
check "test copy written" "[ \$? = 0 ] && ksh -n '$TEST'"

MAP_ON=$WORK/map-on.json
MAP_OFF=$WORK/map-off.json
python3 -I "$HERE/regdump-compare.py" --make-fake "$MAP_ON" > /dev/null   # built from the self-test tables
python3 -I "$HERE/regdump-compare.py" --make-fake "$MAP_OFF" --clocks-off > /dev/null

# run <name> <map> <stage> [arg]: output in $WORK/<name>.out, access record in $WORK/<name>.access.
# RUN_CK is the checksum handed to the script (the caller's BB2DROID_REGDUMP_CKSUM).
RUN_CK=$CK
run() {
	name=$1; map=$2; shift 2
	BB2DROID_REGDUMP_CKSUM=$RUN_CK BB2DROID_FAKE_MAP=$map BB2DROID_FAKE_ACCESS=$WORK/$name.access ksh -s "$@" < "$TEST" >> "$WORK/$name.out" 2>&1
}
calls() { grep -c '^CALL ' "$WORK/$1.access" 2>/dev/null || true; }

# 3a. Untrusted: no stage executes physmem-read.
rm -f "$DEV/trusted"
for st in clk tlmm pmic gsbi gsbi-ctrl dsi mdp smmu; do run untrusted "$MAP_ON" $st; done
check "untrusted: physmem-read is never executed" "[ ! -s '$WORK/untrusted.access' ] && [ \"\$(grep -c 'REGDUMP FAIL physmem-read is not trusted' '$WORK/untrusted.out')\" = 8 ]"
run check "$MAP_ON" check
check "the check stage does not execute physmem-read and reports untrusted" "[ ! -s '$WORK/check.access' ] && grep -q 'trust query rc=1' '$WORK/check.out'"

# 3b. After trust: every stage, clocks on
run trust "$MAP_ON" trust
check "the trust stage registers and ends with rc=0" "grep -q 'REGDUMP end stage=trust rc=0' '$WORK/trust.out' && [ -f '$DEV/trusted' ] && [ ! -s '$WORK/trust.access' ]"
for st in clk tlmm pmic gsbi gsbi-ctrl dsi mdp smmu lm3585 slog; do run full "$MAP_ON" $st; done
check "all 10 stages end with rc=0" "[ \"\$(grep -c '^REGDUMP end stage=.* rc=0 ' '$WORK/full.out')\" = 10 ]"
check "no HANG, UNLISTED or FORBIDDEN access" "! grep -qE '^(HANG|UNLISTED|FORBIDDEN)' '$WORK/full.access'"
check "every output line starts with REGDUMP" "! grep -v '^REGDUMP ' '$WORK/full.out' | grep -q ."
check "no FAIL or REFUSED line and no unparsed physmem-read line" "! grep -E '^REGDUMP (FAIL|REFUSED)|^REGDUMP note PHYSMEM' '$WORK/full.out' | grep -q ."

# no forbidden address in the access record
python3 -I - "$WORK/full.access" > "$WORK/forbidden.txt" <<'EOF'
import sys
hits = []
for line in open(sys.argv[1]):
    f = line.split()
    if f[0] == "mmio":
        a = int(f[1], 16)
        dsi, mdp = a - 0x04700000, a - 0x05100000
        if 0x2A03F000 <= a < 0x2A040000: hits.append(("IMEM", line))
        if 0x00801000 <= a < 0x00801980 and a & 0xF == 0xC: hits.append(("TLMM INTR_STATUS", line))
        if dsi in (0x04, 0x08, 0x64, 0x68, 0x6C, 0x70, 0x74, 0x8C, 0xB0, 0xBC, 0x10C, 0x110, 0x114): hits.append(("DSI status/trigger", line))
        if 0x48C <= dsi <= 0x49C or 0x518 <= dsi <= 0x550: hits.append(("DSI PHY BIST/cal", line))
        if mdp in (0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x50, 0x54, 0x58): hits.append(("MDP kick/intr", line))
        if 0x02000000 <= a < 0x02100000 or 0x0208A000 <= a < 0x0208B000: hits.append(("GIC/WDT", line))
        if a >= 0x80000000: hits.append(("RAM", line))
        if 0x16000000 <= a < 0x1B000000 and a & 0xFFFFF: hits.append(("QUP/UARTDM", line))
    if f[0] == "ssbi":
        a = int(f[1], 16)
        if 0x1BB <= a <= 0x1C3 or a in (0x330, 0x339) or a & 0xFF == 0xFC: hits.append(("PMIC IRQ/page", line))
for kind, line in hits:
    print(kind, line.strip())
EOF
check "no forbidden address is read (IMEM, INTR_STATUS, DSI status and trigger, MDP kick, PMIC IRQ, QUP)" "[ ! -s '$WORK/forbidden.txt' ]"
cat "$WORK/forbidden.txt"
check "bkltctl was called 8 times, get functions only" \
	"[ \"\$(grep -c . '$DEV/bkltctl-args.txt')\" = 8 ] && ! grep -vE '^(brightness get_[a-z_]+|hw_fade get_instant_brightness|power get_[a-z_]+|cbabc is_enabled|power_supply get_lines) display\$' '$DEV/bkltctl-args.txt' | grep -q ."
check "the only file left behind is regdump.log" "[ \"\$(ls '$DEV' | sort | paste -sd' ' -)\" = 'backlight bin bkltctl-args.txt physmem-read regdump.log trusted' ]"

# 4. Comparison: the map was built from the expected values, so no mismatch and nothing missing.
python3 -I "$HERE/regdump-compare.py" --fixture-tables "$WORK/full.out" --out "$WORK/full-compare.md" > /dev/null
counts=$(sed -n '5p' "$WORK/full-compare.md")
check "comparison: 0 mismatches, nothing missing  ($counts)" "echo '$counts' | awk -F'|' '{ exit !(\$3 + 0 == 0 && \$6 + 0 == 0 && \$2 + 0 > 70) }'"
check "gate samples are all tallied as ok" "[ \"\$(grep -c '^| gate .* | match |' '$WORK/full-compare.md')\" = 3 ]"

# 3c. Clocks off: clk runs to the end; dsi/mdp/smmu do not read a single word of their block.
for st in clk dsi mdp smmu; do run off "$MAP_OFF" $st; done
check "clocks off: clk ends with rc=0 and dsi=0/5 mdp=0/5 smmu=0/5" "grep -q 'VERDICT clk dsi=0/5 mdp=0/5 smmu=0/5' '$WORK/off.out'"
check "clocks off: dsi, mdp and smmu stop with rc=1" "[ \"\$(grep -cE '^REGDUMP end stage=(dsi|mdp|smmu) rc=1 ' '$WORK/off.out')\" = 3 ]"
check "clocks off: no access to a DSI, MDP or SMMU address, no HANG" "! grep -qE '^mmio 0x0(47|51|75|76)|^HANG' '$WORK/off.access'"

# 3d. Off midway: the clocks go off after the n-th physmem-read call (n = 1..24, three stages = 72 cases).
#     The gate check and the block read are separate physmem-read runs, so a clock going off between them
#     cannot be caught (a known limit). Expected: HANG only when the first call after the switch is
#     a block read; in every other case REFUSED or "not read".
refused=0; window=0; wrong=0
for st in dsi mdp smmu; do
	for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24; do
		rm -f "$WORK/flip.access" "$WORK/flip.out"
		BB2DROID_FAKE_OFF_AFTER=$n run flip "$MAP_ON" $st
		first=$(awk -v n=$n '$1 == "CALL" { c++; if (c == n + 1) { print $3; exit } }' "$WORK/flip.access")
		case $first in
		047* | 051* | 075* | 076*) inwin=1 ;;
		*) inwin=0 ;;
		esac
		hang=$(grep -c '^HANG' "$WORK/flip.access")
		stopped=$(grep -cE '^REGDUMP (REFUSED|VERDICT .* not read)' "$WORK/flip.out")
		if [ $inwin = 1 ] && [ "$hang" = 1 ]; then window=$((window + 1))
		elif [ $inwin = 0 ] && [ "$hang" = 0 ] && [ "$stopped" -ge 1 ]; then refused=$((refused + 1))
		else wrong=$((wrong + 1)); echo "  unexpected: $st n=$n first=$first hang=$hang stopped=$stopped"
		fi
		cat "$WORK/flip.out" >> "$WORK/flip-all.out"
	done
done
check "72 off-midway cases: stopped $refused, hit the window between check and read $window, unexpected $wrong" "[ $wrong = 0 ] && [ $refused -ge 40 ]"

# 3e. Read fault: FAULT on the first MMCC word, so the clk stage stops there.
BB2DROID_FAKE_FAULT=04000008 run fault "$MAP_ON" clk
check "a FAULT stops the stage (rc=1, later addresses are not read)" \
	"grep -q 'REGDUMP mmio 0x04000008 FAULT' '$WORK/fault.out' && grep -q 'REGDUMP end stage=clk rc=1' '$WORK/fault.out' && ! grep -q '^mmio 0x04000018' '$WORK/fault.access'"

# 3f. No checksum given, then a wrong one: nothing is executed or registered.
RUN_CK=
run nocksum "$MAP_ON" clk
run nocksum "$MAP_ON" trust
check "without BB2DROID_REGDUMP_CKSUM nothing is executed or registered" "[ ! -s '$WORK/nocksum.access' ] && [ \"\$(grep -c 'REGDUMP FAIL no checksum given' '$WORK/nocksum.out')\" = 2 ]"
RUN_CK=$CK
echo "# changed" >> "$DEV/physmem-read"
run cksum "$MAP_ON" clk
run cksum "$MAP_ON" trust
check "a different cksum is neither executed nor registered" "[ ! -s '$WORK/cksum.access' ] && [ \"\$(grep -c 'REGDUMP FAIL physmem-read cksum=' '$WORK/cksum.out')\" = 2 ]"

# 3g. lastlog: the last 8 lines of the log on the phone
run lastlog "$MAP_ON" lastlog
check "lastlog shows the end of regdump.log" "[ \"\$(grep -c '^REGDUMP text regdump.log: PHYSMEM ' '$WORK/lastlog.out')\" = 8 ] && [ ! -s '$WORK/lastlog.access' ]"

# 3h. unknown stage
run usage "$MAP_ON" bogus
check "an unknown stage prints usage and rc=1" "grep -q '^REGDUMP end stage=bogus rc=1' '$WORK/usage.out'"

echo "# physmem-read calls: full=$(calls full) off=$(calls off)"
echo "# result: $([ $fails = 0 ] && echo 'all passed' || echo "FAILED $fails")  output in $WORK"
exit $fails
