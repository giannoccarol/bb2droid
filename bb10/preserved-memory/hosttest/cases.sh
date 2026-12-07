#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Runs inside the container started by build-and-run.sh (native Linux build of pmem-object against
# shim/shim.h). Logic test only: the daemon is the model in shim.h, not the real one.
T=/t/pmem-object-linuxtest
export BB2DROID_FAKEPHYS=/tmp/fakephys BB2DROID_FAKESTATE=/tmp/pmem.state BB2DROID_FAKESHM=/tmp/fakeshm
rm -rf $BB2DROID_FAKEPHYS $BB2DROID_FAKESTATE $BB2DROID_FAKESHM /tmp/pmem.log /tmp/out.txt
pass=0; fail=0
# run <expected exit> <pattern that must appear> -- command...
run() {
    want=$1; pattern=$2; shift 3
    echo "### $*"
    "$@" > /tmp/out.txt 2>&1; got=$?
    cat /tmp/out.txt
    if [ "$got" = "$want" ] && grep -Eq -- "$pattern" /tmp/out.txt; then
        pass=$((pass + 1)); echo "### exit=$got PASS"
    else
        fail=$((fail + 1)); echo "### exit=$got FAIL (wanted exit=$want and /$pattern/)"
    fi
}
crc_of() { grep -Eo 'crc32=0x[0-9a-f]+' /tmp/out.txt | tail -1; }

echo "===== boot 1: stock objects as on the device ====="
run 1 'usage' -- $T
run 0 'free pa=0xbfefb000 size=0xfc000 \(1008 KiB\) entries=5/32' -- env BB2DROID_FAKE_BOOT=1 BB2DROID_FAKE_STOCK=1 $T list
run 0 'object n=1 name=slogger2_preserved pa=0xbf1f8000 size=0x901000' -- $T list
run 0 'object n=5 name=core_dump pa=0xbfcfb000 size=0x200000 next=0xbfefb000' -- $T list
run 0 'toc entries=5' -- $T toc
run 0 'name=sanity_reset sum stored=0x[0-9a-f]+ computed=0x[0-9a-f]+ ok' -- $T toc

echo "===== reserve ====="
run 6 'REFUSED' -- $T reserve slogger 1000
run 6 'REFUSED' -- $T reserve bb2droid_ 1000
run 6 'REFUSED' -- $T reserve bb2droid_/x 1000
run 6 'REFUSED' -- $T reserve BB2DROID_TRACE 1000
run 6 'REFUSED' -- $T reserve bb2droid_name_that_is_far_too_long 1000
run 6 'REFUSED' -- $T reserve bb2droid_trace 0
run 6 'REFUSED' -- $T reserve bb2droid_trace 100001
run 6 'REFUSED' -- $T reserve bb2droid_trace zz
run 3 'NO-SPACE' -- $T reserve bb2droid_big fd000
run 0 'PMEM reserve name=bb2droid_trace pa=0xbfefb000 size=0x80000 existing=0' -- $T -l /tmp/pmem.log reserve bb2droid_trace 80000
run 0 'PMEM reserve name=bb2droid_trace pa=0xbfefb000 size=0x80000 existing=1' -- $T reserve bb2droid_trace 80000
run 0 'existing=1' -- $T reserve bb2droid_trace 1000
run 3 'EXISTS-SMALLER' -- $T reserve bb2droid_trace 80001
run 3 'NO-SPACE' -- $T reserve bb2droid_more 7d000
run 0 'PMEM reserve name=bb2droid_more pa=0xbff7b000 size=0x7c000 existing=0' -- $T reserve bb2droid_more 7c000
run 0 'free pa=0xbfff7000 size=0x0 \(0 KiB\) entries=7/32' -- $T list
run 0 'i=5 offset=0x0000000000d04000 size=0x0000000000080000 name=bb2droid_trace .* ok' -- $T toc

echo "===== write / read / info ====="
run 6 'REFUSED' -- $T write slogger 0 hello
run 3 'not found' -- $T write bb2droid_nope 0 hello
run 6 'outside the 0x80000 bytes' -- $T write bb2droid_trace 7fffe abc
run 6 'outside the 0x80000 bytes' -- $T write bb2droid_trace 80000 a
run 0 'WRITTEN' -- $T write bb2droid_trace 0 'TRACE marker one'
run 0 'pa=0xbff7affd offset=0x7fffd length=0x3 .* read-back matches' -- $T write bb2droid_trace 7fffd end
run 0 'pa=0xbfefbffe offset=0xffe length=0x4' -- $T write bb2droid_trace ffe span
run 0 '54 52 41 43 45 20 6d 61 72 6b 65 72 20 6f 6e 65 \|TRACE marker one\|' -- $T read bb2droid_trace 0 10
run 0 '\|span\|' -- $T read bb2droid_trace ffe 4
run 6 'REFUSED' -- $T read bb2droid_trace 7fff0 20
run 1 'usage' -- $T read bb2droid_trace 0 1001
run 0 'pa=0xbfefb000 size=0x80000 offset=0x0 length=0x80000 crc32=0x[0-9a-f]+ nonzero=23' -- $T info bb2droid_trace
before=$(crc_of)
run 0 'offset=0x7fffd length=0x3 crc32=' -- $T info bb2droid_trace 7fffd 3
run 0 'INFO-OK' -- $T info pa:bfefb000:80000
[ "$(crc_of)" = "$before" ] && { pass=$((pass + 1)); echo "### pa: crc equals the object crc PASS"; } || { fail=$((fail + 1)); echo "### pa: crc differs FAIL"; }
run 6 'TrustZone' -- $T info pa:8f700000:1000
run 6 'REFUSED' -- $T info pa:bfefb000
run 3 'failed errno=2' -- $T info shm:bb2droid_trace
run 0 'RESULT rc=0 RESERVED' -- cat /tmp/pmem.log

echo "===== failure injection ====="
run 2 'CALL-FAILED' -- env BB2DROID_FAKE_NODEV=1 $T list
run 2 'CALL-FAILED' -- env BB2DROID_FAKE_NODEV=1 $T reserve bb2droid_x 1000
run 2 'devctl 0xc0980502 name=bb2droid_x failed result=1' -- env BB2DROID_FAKE_DEVCTLFAIL=1 $T reserve bb2droid_x 1000
run 2 'MAP-FAILED' -- env BB2DROID_FAKE_MAPFAIL=1 $T write bb2droid_trace 0 x
run 2 'map-ro failed' -- env BB2DROID_FAKE_MAPFAIL=1 $T read bb2droid_trace 0 10
run 6 'differs from the expected' -- env BB2DROID_FAKE_BASE=bf000000 $T list
run 6 'is outside 0xbf1f8000-0xbfff6fff: refusing' -- env BB2DROID_FAKE_BADREPLY=1 $T info bb2droid_trace
run 6 'is outside' -- env BB2DROID_FAKE_BADREPLY=1 $T write bb2droid_trace 0 x
run 6 'is outside' -- env BB2DROID_FAKE_BADREPLY=1 $T reserve bb2droid_trace 1000
run 1 'usage' -- $T --risky list

echo "===== boot 2: reset with RAM kept; the daemon exports the old table, stock reserves again ====="
dd if=$BB2DROID_FAKEPHYS of=/tmp/region.bin bs=4096 skip=$((0xBF1F7)) count=$((0xE00)) 2>/dev/null
run 0 'free pa=0xbfefb000 size=0xfc000 \(1008 KiB\) entries=5/32' -- env BB2DROID_FAKE_BOOT=1 BB2DROID_FAKE_STOCK=1 $T list
run 3 'not found' -- $T read bb2droid_trace 0 10
run 0 '\|TRACE marker one\|' -- $T read shm:bb2droid_trace 0 10
run 0 'src=shm:bb2droid_trace size=0x80000 offset=0x0 length=0x80000 crc32=0x[0-9a-f]+ nonzero=23' -- $T info shm:bb2droid_trace
[ "$(crc_of)" = "$before" ] && { pass=$((pass + 1)); echo "### shm crc equals the crc before the reset PASS"; } || { fail=$((fail + 1)); echo "### shm crc differs FAIL"; }
run 0 'INFO-OK' -- $T info pa:bfefb000:80000
[ "$(crc_of)" = "$before" ] && { pass=$((pass + 1)); echo "### physical crc equals the crc before the reset PASS"; } || { fail=$((fail + 1)); echo "### physical crc differs FAIL"; }
run 0 'INFO-OK' -- $T info file:/tmp/region.bin d04000 80000
[ "$(crc_of)" = "$before" ] && { pass=$((pass + 1)); echo "### file window crc equals the crc before the reset PASS"; } || { fail=$((fail + 1)); echo "### file window crc differs FAIL"; }
run 6 'REFUSED' -- $T info file:/tmp/region.bin d04000 e00000
run 0 'PMEM reserve name=bb2droid_trace pa=0xbfefb000 size=0x80000 existing=0' -- $T reserve bb2droid_trace 80000
run 0 'INFO-OK' -- $T info bb2droid_trace
[ "$(crc_of)" = "$before" ] && { pass=$((pass + 1)); echo "### reserving again kept the contents PASS"; } || { fail=$((fail + 1)); echo "### reserving again changed the contents FAIL"; }

echo "===== boot 3: an event-time stock object is reserved before ours: the address moves ====="
run 0 'free pa=0xbff0b000 size=0xec000' -- env BB2DROID_FAKE_BOOT=1 BB2DROID_FAKE_STOCK=1 BB2DROID_FAKE_EXTRA=proc_thread $T list
run 0 'PMEM reserve name=bb2droid_trace pa=0xbff0b000 size=0x80000 existing=0' -- $T reserve bb2droid_trace 80000

echo "===== boot 4: RAM lost (empty table) ====="
rm -f $BB2DROID_FAKEPHYS; rm -rf $BB2DROID_FAKESHM
run 0 'free pa=0xbf1f8000 size=0xdff000 .* entries=0/32' -- env BB2DROID_FAKE_BOOT=1 $T list
run 3 'failed errno=2' -- $T read shm:bb2droid_trace 0 10
run 0 'toc entries=0' -- $T toc

echo "HOSTTEST pass=$pass fail=$fail"
[ "$fail" = 0 ]
