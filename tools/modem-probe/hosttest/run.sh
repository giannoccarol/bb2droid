#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of the modem probe. Does not contact a phone.
#
#   sh tools/modem-probe/hosttest/run.sh [--busybox]
#
# What it does
#   1. Syntax of modem-probe.sh under sh, ksh and dash (those that are installed) and static
#      checks: commands the BB10 shell lacks, writes to files, the only reader calls
#      ("$Q" peek and $DEVMEM <address> 32), no --risky, the register list.
#   2. Static checks of the host scripts: serial-run.py and decode.py open no file for
#      writing except the decoder's JSON output.
#   3. test_modem_probe.py: decoder, allow-list and planted identifiers, comparison verdicts,
#      the script under ksh with a fake physmem-read and PathTrust, under dash with a fake
#      devmem, and serial-run.py against dash on a pseudo-terminal (about two minutes).
#   4. --busybox: the script under the phone's own busybox 1.22 (sh, awk, cut) with a fake
#      devmem, in a chroot inside the kernel build image. Needs Docker, the image
#      bb2droid-kernel-build and the volume bb2droid-kernel-src after a test-configuration
#      kernel build (it holds the busybox package); BB2DROID_KERNEL_IMAGE and
#      BB2DROID_KERNEL_VOLUME name others.
# Everything it writes goes to out/work/hosttest/ beside modem-probe.sh.
# Limit: ksh93, dash and the host's awk are not the phone's QNX sh and awk. The script runs an
# awk self-test of its own before every read and stops if it fails.

set -u
HERE=$(cd "$(dirname "$0")" && pwd)
TOOL=$(dirname "$HERE")
SCRIPT=$TOOL/modem-probe.sh
WORK=$TOOL/out/work/hosttest
fails=0

ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fails=$((fails + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

mkdir -p "$WORK"
echo "# modem-probe host test $(date)"

# ---------- 1. the phone-side script ----------
check "sh -n" "sh -n '$SCRIPT'"
for shell in ksh dash; do
	if command -v $shell > /dev/null 2>&1; then
		check "$shell -n" "$shell -n '$SCRIPT'"
	else
		echo "skip $shell -n ($shell not installed)"
	fi
done
check "ends with main \"\$@\" < /dev/null" "[ \"\$(grep -v '^[[:space:]]*\$' '$SCRIPT' | tail -1)\" = 'main \"\$@\" < /dev/null' ]"

BODY=$WORK/body.txt
grep -v '^[[:space:]]*#' "$SCRIPT" > "$BODY"
# The awk program is a single-quoted string: its words are checked with the rest.
missing=$(grep -nwE 'printf|head|tr|uniq|paste|id|strings|xargs|find|od|tee|diff|sed|tail|grep|local|seq|bc|expr|wc|sort' "$BODY" | grep -v 'sprintf' || true)
check "uses no command the BB10 shell lacks" "[ -z \"\$missing\" ]"
[ -n "$missing" ] && echo "$missing"
check "cut only on the uptime file (Linux only)" \
	"[ \"\$(grep -cw cut '$BODY')\" = \"\$(grep -cE 'cut -d(\\.|'\"'\"' '\"'\"') -f1 /proc/uptime' '$BODY')\" ]"
check "sleep only in the wait for the uptime" "[ \"\$(grep -cw sleep '$BODY')\" = 1 ] && grep -q '^		sleep \"\$s\"\$' '$BODY'"
check "no awk extension such as strtonum or gensub" "! grep -nE 'strtonum|gensub|systime|tolower|asort' '$BODY' | grep -q ."
writes=$(grep -nE '>' "$BODY" | grep -v 'say "usage: ' | awk '{
	line = $0
	gsub(/2>&1/, "", line); gsub(/2> ?\/dev\/null/, "", line); gsub(/> ?\/dev\/null/, "", line)
	gsub(/>=/, "", line); gsub(/ > [0-9a-zA-Z(]/, "", line); gsub(/->/, "", line)
	if (line ~ />/) print $0 }' || true)
check "no redirection into a file" "[ -z \"\$writes\" ]"
[ -n "$writes" ] && echo "$writes"
check "no rm, mv, cp, dd, chmod, mkdir, touch, mount, kill, slay, reboot or shutdown" \
	"! grep -nwE 'rm|mv|cp|dd|chmod|chown|mkdir|touch|mount|kill|slay|reboot|shutdown|flash|nuke' '$BODY' | grep -q ."
check "physmem-read runs in one place, peek only" \
	"[ \"\$(grep -c '\$(\"\$Q\" ' '$BODY')\" = 1 ] && grep -q 'OUT=\$(\"\$Q\" peek \"\$a\" \"\$n\" < /dev/null 2>&1)' '$BODY'"
check "\$Q appears only in that call, the checksum, the file test and PathTrust" \
	"[ -z \"\$(grep -n '\"\$Q\"\\|!\$Q' '$BODY' | grep -vE 'OUT=\\\$\\(\"\\\$Q\" peek|cksum < \"\\\$Q\"|-f \"\\\$Q\"|\"\\\$PT\" -t \"\\\$Q\"|\"\\\$PT\" \"!\\\$Q\"')\" ]"
check "devmem runs in one place, address and width only" \
	"[ \"\$(grep -c '\\\$DEVMEM ' '$BODY')\" = 1 ] && grep -q 'v=\$(\$DEVMEM \"0x\$a\" 32 2>/dev/null) || v=FAIL' '$BODY'"
check "no --risky, and no physmem-read subcommand but peek" \
	"! grep -nE -- '--risky|\"\\\$Q\" (alloc|wdt|smem|imem|rpm|gic|tlmm|ssbi|pmicwd)' '$BODY' | grep -q ."
regs=$(grep -oE 'REG\["[0-9a-f]{8}"\] = [0-9]' "$BODY" | sort | tr '\n' ' ')
check "the register list is the documented one" \
	"[ \"\$regs\" = 'REG[\"00902040\"] = 2 REG[\"00902340\"] = 1 REG[\"00902c00\"] = 1 REG[\"00902c60\"] = 2 REG[\"00902c70\"] = 1 REG[\"01200604\"] = 8 REG[\"02000108\"] = 1 REG[\"02000208\"] = 1 REG[\"02000c10\"] = 1 ' ]"
check "the SFPB words are on the list only with --locks" "grep -q 'if (locks == 1) REG\\[\"01200604\"\\] = 8' '$BODY'"
check "SMEM window is 0x80000000 + 2 MiB" "grep -q 'SMEM = 2147483648; SMEMSZ = 2097152;' '$BODY'"

# ---------- 2. the host scripts ----------
check "serial-run.py opens one file, modem-probe.sh, for reading" \
	"[ \"\$(grep -cE '(^|[^.a-z_])open\\(' '$TOOL/serial-run.py')\" = 1 ] && grep -q \"with open(SCRIPT, 'rb') as handle:\" '$TOOL/serial-run.py'"
check "serial-run.py sends only the fixed commands" \
	"[ -z \"\$(grep -n 'port.send(' '$TOOL/serial-run.py' | grep -vE \"send\\\\('\\\\\\\\n'\\\\)|send\\\\('echo MP-HELLO|send\\\\('stty -echo; echo MP-UPLOAD; cat > %s|send\\\\(script\\\\)|send\\\\(b'\\\\\\\\x04'\\\\)|send\\\\('md5sum %s|send\\\\(command\\\\)|send\\\\('reboot -f\")\" ]"
check "decode.py writes only its JSON output" \
	"[ \"\$(grep -cE \"open\\\\(|fdopen\\\\(\" '$TOOL/decode.py')\" = 2 ] && grep -q \"with os.fdopen(fd, 'w') as handle:\" '$TOOL/decode.py' && grep -q 'with open(path) as handle:' '$TOOL/decode.py'"

# ---------- 3. unit and end-to-end tests ----------
python3 -I "$HERE/test_modem_probe.py" > "$WORK/unittest.txt" 2>&1
rc=$?
check "test_modem_probe.py ($(grep -E '^Ran [0-9]+ tests' "$WORK/unittest.txt" | cut -d' ' -f2) tests$(grep -oE 'skipped=[0-9]+' "$WORK/unittest.txt" | sed 's/^/, /'))" "[ $rc = 0 ]"
[ $rc = 0 ] || tail -40 "$WORK/unittest.txt"

# ---------- 4. the phone's busybox ----------
if [ "${1:-}" = --busybox ]; then
	command -v docker > /dev/null 2>&1 || PATH=$PATH:/Applications/Docker.app/Contents/Resources/bin
	IMAGE=${BB2DROID_KERNEL_IMAGE:-bb2droid-kernel-build}
	VOLUME=${BB2DROID_KERNEL_VOLUME:-bb2droid-kernel-src}
	BB=$WORK/busybox
	python3 -I "$HERE/test_modem_probe.py" --busybox-prepare "$BB"
	docker run --rm -v "$VOLUME":/src:ro -v "$BB":/t "$IMAGE" sh -c '
		set -e
		deb=$(ls /src/dl/busybox-static_*_armhf.deb | head -1)
		mkdir /x /r && dpkg-deb -x "$deb" /x && cp -R /t/root/. /r/
		cp /x/bin/busybox /r/bin/busybox
		mkdir -p /r/dev /r/tmp && mknod -m 666 /r/dev/null c 1 3
		chroot /r /bin/busybox --install -s /bin
		chmod 755 /r/fake-devmem
		chroot /r /bin/sh /modem-probe.sh read --at 50 --locks > /t/root/out.txt
		cp /r/access.txt /t/root/
		if [ -f /r/violation.txt ]; then cp /r/violation.txt /t/root/; fi' > "$WORK/busybox-docker.txt" 2>&1
	rc=$?
	check "busybox run in Docker" "[ $rc = 0 ]"
	[ $rc = 0 ] || tail -20 "$WORK/busybox-docker.txt"
	if [ $rc = 0 ]; then
		if python3 -I "$HERE/test_modem_probe.py" --busybox-check "$BB"; then ok "busybox output"; else bad "busybox output"; fi
	fi
fi

echo "HOSTTEST fail=$fails"
[ "$fails" = 0 ]
