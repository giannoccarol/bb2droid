#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Runs inside the bb2droid-bb10-build container (native Linux build of tzwdt-state against shim/shim.h).
# Logic test only: /proc is a model built from the stock binaries by mkfake.py, and the expected
# digests come from that script's hashlib model.
T=/t/tzwdt-state-linuxtest
F=/t/fake
. $F/expect.sh
rm -rf /tmp/bb2droid /tmp/out.txt; mkdir -p /tmp/bb2droid
pass=0; fail=0
# run <expected exit> <pattern that must appear> -- command...
run() {
    want=$1; pattern=$2; shift 3
    echo "### $*"
    "$@" > /tmp/out.txt 2>&1; got=$?
    cat /tmp/out.txt
    check "$want" "$pattern"
}
# again <expected exit> <pattern>: another pattern on the output of the last run
again() { check "$1" "$2"; }
check() {
    if [ "$got" = "$1" ] && grep -Eq -- "$2" /tmp/out.txt; then
        pass=$((pass + 1)); echo "### exit=$got PASS /$2/"
    else
        fail=$((fail + 1)); echo "### exit=$got FAIL (wanted exit=$1 and /$2/)"
    fi
}
absent() {
    if grep -Eq -- "$1" /tmp/out.txt; then
        fail=$((fail + 1)); echo "### FAIL (must not appear: /$1/)"
    else
        pass=$((pass + 1)); echo "### PASS (absent: /$1/)"
    fi
}

echo "===== SHA-256 ====="
run 0 'selftest sha256 len=3 ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad ok' -- $T selftest
again 0 'len=0 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 ok'
again 0 'len=56 248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1 ok'
again 0 'len=112 cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1 ok'
again 0 'len=1000000 cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0 ok'
again 0 'RESULT rc=0 SELFTEST-OK'
absent 'BAD'
run 1 'RESULT rc=1 USAGE' -- $T
run 1 'RESULT rc=1 USAGE' -- $T status extra
run 1 'RESULT rc=1 USAGE' -- $T watch 0
run 1 'RESULT rc=1 USAGE' -- $T pet

echo "===== status: the pet is still in the SCM buffer ====="
run 0 "bide-msm8x60 pid=$BIDE_PID base=0x78a40000 text==file compared=0x16080 skipped_not_present=0x0" -- env BB2DROID_FAKEROOT=$F/base $T status
again 0 'bide-msm8x60 file size=99874 sha256=3e5cf92eec8fda52 known-firmware=yes'
again 0 'trustzone-msm8x60 file size=49980 sha256=b36192c357938419 known-firmware=yes'
again 0 'trustzone-msm8x60 pid=[0-9]+ base=0x78b10000 text==file compared=0xa45c skipped_not_present=0x0'
again 0 "wdt path=\"/proc/$BIDE_PID/as\" path_ok=1 timer_id=2 wflag=0 counter=$COUNTER hashbuf=zero"
again 0 'wdt active=1'
again 0 "H entries=12 hashed=$HASHED seek_skipped=0 bytes=$BYTES H=$H8\$"
again 0 "H second=$H8 stable=1 counter_second=$COUNTER counter_moved=0"
again 0 "token c=counter   \($COUNTER\) $TOK0_8 "
again 0 "token c=counter\+1 \($COUNTER1\) $TOK1_8 "
again 0 "tzbuf va=0x28040000 pa=$TZ_PA w0=0x18 w1=0x10 w2=0x0 id=0x0003f840 arg1=0x9e510018 arg2=0x2c status=0x0 value=0x1234abcd hash=$TOK0_8 hlen=0x20"
again 0 "check tzbuf: MATCH c=counter\+0 \($COUNTER\) status=0x0"
again 0 'check hashbuf: ZERO'
again 0 'RESULT rc=0 WDT-ACTIVE token=MATCH'
absent "$HFULL"
run 0 "H entries=12 hashed=$HASHED seek_skipped=0 bytes=$BYTES H=$HFULL\$" -- env BB2DROID_FAKEROOT=$F/base $T --full status
run 0 'map sorted=0 vaddr=0x[0-9a-f]+ size=0x[0-9a-f]+ flags=0x00600[15]22 digest=' -- env BB2DROID_FAKEROOT=$F/base $T maps
again 0 'vaddr=0x78100000 size=0x4f37 flags=0x00600522'
again 0 'vaddr=0x78a57000 size=0x1000 flags=0x00600122'
again 0 'vaddr=0x80120000 size=0x2000'
absent 'vaddr=0x78105000'
absent 'vaddr=0x78a58000'
[ "$(grep -c 'map sorted=' /tmp/out.txt)" = "$HASHED" ] && { pass=$((pass + 1)); echo "### PASS map lines = $HASHED"; } || { fail=$((fail + 1)); echo "### FAIL map line count"; }

echo "===== status: other states of the two buffers ====="
run 0 'check tzbuf: MATCH c=counter-1' -- env BB2DROID_FAKEROOT=$F/prev $T status
run 0 'check tzbuf: UNAVAILABLE \(last SCM command in the buffer is id=0x0003f828' -- env BB2DROID_FAKEROOT=$F/other $T status
again 0 'RESULT rc=0 WDT-ACTIVE token=UNVERIFIED'
run 3 'check tzbuf: MISMATCH' -- env BB2DROID_FAKEROOT=$F/wrong $T status
again 3 'RESULT rc=3 WDT-ACTIVE token=MISMATCH'
run 0 'check tzbuf: EQUALS-H' -- env BB2DROID_FAKEROOT=$F/register $T status
run 0 'check hashbuf: MATCH c=counter\+0 \(a token left in place' -- env BB2DROID_FAKEROOT=$F/failed $T status
again 0 'RESULT rc=0 WDT-ACTIVE token=MATCH'
run 0 'check hashbuf: EQUALS-H' -- env BB2DROID_FAKEROOT=$F/midpet $T status
run 3 'check hashbuf: MISMATCH a5a5a5a5a5a5a5a5' -- env BB2DROID_FAKEROOT=$F/junk $T status
run 0 'check tzbuf: UNAVAILABLE \(buffer not read\)' -- env BB2DROID_FAKEROOT=$F/notz $T status
again 0 'trustzone-msm8x60: no such process'
again 0 "H entries=12 hashed=$HASHED seek_skipped=0 bytes=$BYTES H=$H8\$"

echo "===== status: what bide's own code would do with a failing 32-bit lseek ====="
run 3 "H entries=12 hashed=$HASHED_SEEKFAIL seek_skipped=1 bytes=$BYTES_SEEKFAIL H=$H8_SEEKFAIL\$" -- env BB2DROID_FAKEROOT=$F/base BB2DROID_FAKE_SEEK32FAIL=1 $T status
again 3 'check tzbuf: MISMATCH'

echo "===== refusals and negative results ====="
run 3 'H FAILED code=2 ' -- env BB2DROID_FAKEROOT=$F/wx $T status
again 3 'RESULT rc=3 H-FAILED'
run 3 'wdt path="" path_ok=0 timer_id=-1 wflag=0 counter=0x00000000 hashbuf=zero' -- env BB2DROID_FAKEROOT=$F/off $T status
again 3 'RESULT rc=3 WDT-OFF'
run 6 'bide-msm8x60 file size=99874 sha256=[0-9a-f]+ REFUSED: not the profiled firmware' -- env BB2DROID_FAKEROOT=$F/badfile $T status
again 6 'RESULT rc=6 REFUSED'
absent 'wdt path'
run 6 'text differs from the file near base\+0xb000 REFUSED' -- env BB2DROID_FAKEROOT=$F/patched $T status
absent 'wdt path'
run 0 'bide-msm8x60 base corrected 0x78a42000 -> 0x78a40000' -- env BB2DROID_FAKEROOT=$F/wrongbase $T status
again 0 'RESULT rc=0 WDT-ACTIVE token=MATCH'
run 0 'bide-msm8x60 base corrected 0x10000000 -> 0x78a40000' -- env BB2DROID_FAKEROOT=$F/lostbase $T status
again 0 "H entries=12 hashed=$HASHED seek_skipped=0 bytes=$BYTES H=$H8\$"
run 0 'bide-msm8x60 pid=[0-9]+ base=0x78a40000 text==file compared=0x10000 skipped_not_present=0x6080' -- env BB2DROID_FAKEROOT=$F/partial $T status
again 0 "H entries=13 hashed=$HASHED_PARTIAL seek_skipped=0 bytes=0x1af37 H=$H8_PARTIAL\$"
again 0 'RESULT rc=0 WDT-ACTIVE token=MATCH'
run 3 'bide-msm8x60: the data page that holds the watchdog state is not present: nothing read' -- env BB2DROID_FAKEROOT=$F/nostate $T status
absent 'wdt path'
run 6 '2 processes with this name, refusing to pick one' -- env BB2DROID_FAKEROOT=$F/twobide $T status
run 3 'bide-msm8x60: no such process' -- env BB2DROID_FAKEROOT=$F/nobide $T status
run 2 'opendir /proc: errno=2' -- env BB2DROID_FAKEROOT=/nonexistent $T status
run 2 'error: bide-msm8x60 address-space list: code=-1 errno=1 ' -- env BB2DROID_FAKEROOT=$F/base BB2DROID_FAKE_PAGEDATAFAIL=1 $T status
run 6 'log file /tmp/elsewhere.log REFUSED' -- env BB2DROID_FAKEROOT=$F/base $T -l /tmp/elsewhere.log status

echo "===== export ====="
run 6 'export: REFUSED /tmp/state.txt' -- env BB2DROID_FAKEROOT=$F/base $T export /tmp/state.txt
run 6 'export: REFUSED /tmp/bb2droid/../state.txt' -- env BB2DROID_FAKEROOT=$F/base $T export /tmp/bb2droid/../state.txt
run 6 'export: REFUSED /dev/null' -- env BB2DROID_FAKEROOT=$F/base $T export /dev/null
run 1 'usage' -- env BB2DROID_FAKEROOT=$F/base $T export /tmp/bb2droid/state.txt 0
run 0 "export file=/tmp/bb2droid/state.txt counter=$COUNTER H=$H8 tokens=16 first=$COUNTER1 last=0x5a17c417 left_s=123.456" -- env BB2DROID_FAKEROOT=$F/base $T -l /tmp/bb2droid/tzwdt-state.log export /tmp/bb2droid/state.txt
again 0 'RESULT rc=0 EXPORTED token=MATCH'
absent 'WARNING'
echo "--- /tmp/bb2droid/state.txt"; cat /tmp/bb2droid/state.txt
cp /tmp/bb2droid/state.txt /tmp/out.txt; got=0
again 0 "^counter=$COUNTER\$"
again 0 '^counter_va=0x78a58f74$'
again 0 "^h=$HFULL\$"
again 0 "^token.$COUNTER1=$TOK1_FULL\$"
again 0 "^token.0x5a17c409=$TOK2_FULL\$"
again 0 "^token.0x5a17c417=$TOK16_FULL\$"
again 0 '^timer_period_ns=480000000000$'
again 0 '^timer_left_ns=123456000000$'
again 0 "^tzbuf_pa=$TZ_PA\$"
again 0 '^tzbuf_check=MATCH$'
again 0 '^end=1$'
[ "$(grep -c '^token\.' /tmp/bb2droid/state.txt)" = 16 ] && { pass=$((pass + 1)); echo "### PASS 16 tokens"; } || { fail=$((fail + 1)); echo "### FAIL token count"; }
cp /tmp/bb2droid/tzwdt-state.log /tmp/out.txt; got=0
again 0 'TZWDT RESULT rc=0 EXPORTED token=MATCH'
run 0 'export WARNING: the next stock pet is 30.000 s away' -- env BB2DROID_FAKEROOT=$F/soon $T export /tmp/bb2droid/soon.txt 2
run 3 'RESULT rc=3 EXPORTED token=MISMATCH \(do not use\)' -- env BB2DROID_FAKEROOT=$F/wrong $T export /tmp/bb2droid/wrong.txt 1
run 3 'RESULT rc=3 WDT-OFF nothing-exported' -- env BB2DROID_FAKEROOT=$F/off $T export /tmp/bb2droid/off.txt
[ ! -e /tmp/bb2droid/off.txt ] && { pass=$((pass + 1)); echo "### PASS no file when the watchdog is off"; } || { fail=$((fail + 1)); echo "### FAIL file written"; }

echo "===== export with a verified H (fork: --verified-h) ====="
# The tool reads these through ro_open, which the host build maps into the fake root. Copies of the
# fake roots inside the container take them, so that nothing is left in the mounted work folder.
for r in other base wrong; do
    rm -rf /tmp/fvh-$r; cp -a $F/$r /tmp/fvh-$r; mkdir -p /tmp/fvh-$r/tmp
    printf 'h=%s\n' "$HFULL" > /tmp/fvh-$r/tmp/vh.ok
    printf 'h=%064d\n' 0 > /tmp/fvh-$r/tmp/vh.other
    printf 'h=nothex\n' > /tmp/fvh-$r/tmp/vh.bad
done
# the buffer holds another SCM command: the verified H completes the export
run 0 'export: verified H file /tmp/vh.ok: H equal' -- env BB2DROID_FAKEROOT=/tmp/fvh-other $T --verified-h /tmp/vh.ok export /tmp/bb2droid/vh.txt 4
again 0 'RESULT rc=0 EXPORTED token=VERIFIED-H'
cp /tmp/bb2droid/vh.txt /tmp/out.txt; got=0
again 0 '^tzbuf_check=VERIFIED-H$'
again 0 "^h=$HFULL\$"
# an H that differs, and a file that is not in the form: the export stays unverified
run 0 'export: verified H file /tmp/vh.other: H differs' -- env BB2DROID_FAKEROOT=/tmp/fvh-other $T --verified-h /tmp/vh.other export /tmp/bb2droid/vh2.txt 4
again 0 'RESULT rc=0 EXPORTED token=UNVERIFIED'
cp /tmp/bb2droid/vh2.txt /tmp/out.txt; got=0
again 0 '^tzbuf_check=UNAVAILABLE$'
run 0 'export: verified H file /tmp/vh.bad: not a 66-byte regular file' -- env BB2DROID_FAKEROOT=/tmp/fvh-other $T --verified-h /tmp/vh.bad export /tmp/bb2droid/vh3.txt 4
again 0 'RESULT rc=0 EXPORTED token=UNVERIFIED'
run 0 'export: verified H file /tmp/vh.none: missing or not readable' -- env BB2DROID_FAKEROOT=/tmp/fvh-other $T --verified-h /tmp/vh.none export /tmp/bb2droid/vh4.txt 4
again 0 'RESULT rc=0 EXPORTED token=UNVERIFIED'
# a MATCH stays a MATCH, and a MISMATCH is never completed
run 0 'RESULT rc=0 EXPORTED token=MATCH' -- env BB2DROID_FAKEROOT=/tmp/fvh-base $T --verified-h /tmp/vh.ok export /tmp/bb2droid/vh5.txt 4
absent 'verified H file'
run 3 'RESULT rc=3 EXPORTED token=MISMATCH \(do not use\)' -- env BB2DROID_FAKEROOT=/tmp/fvh-wrong $T --verified-h /tmp/vh.ok export /tmp/bb2droid/vh6.txt 1
absent 'verified H file'
cp /tmp/bb2droid/vh6.txt /tmp/out.txt; got=3
again 3 '^tzbuf_check=MISMATCH$'
# the option takes an absolute path only
run 1 'usage' -- env BB2DROID_FAKEROOT=/tmp/fvh-other $T --verified-h vh.ok export /tmp/bb2droid/vh7.txt 4

echo "===== watch: no pet during the run ====="
run 0 'RESULT rc=0 WATCH no-pet-seen' -- env BB2DROID_FAKEROOT=$F/base $T watch 1 2

echo "===== $pass passed, $fail failed ====="
[ "$fail" = 0 ]
