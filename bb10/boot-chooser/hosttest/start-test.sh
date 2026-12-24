#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of start.sh - runs inside the container (called by host-test.sh), with the phone's paths (/var/addons/bb2droid)
# as they are inside the container, and with a stand-in boot-chooser.sh that only reports how it was called.
# start.sh starts its processes detached and exits at once. To know when they have all run without waiting for a time, the
# test gives start.sh one more file descriptor, 7, the write end of a pipe: every process start.sh starts inherits it, the
# stand-in writes its line to it, and the test reads the pipe until the last holder has exited (end of file).
# Checked: which commands start.sh starts with the chooser on, turned off, with folders that are not root-only and without
# boot-chooser.sh; that the test variables of boot-chooser.sh are not passed on; where their output goes.
set -u
SH=${1:-ksh}
P=0; F=0
ok() { P=$((P + 1)); echo "  PASS $*"; }
bad() { F=$((F + 1)); echo "  FAIL $*"; }
eqv() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (expected '$2', got '${3:-nothing}')"; fi; }
A=/var/addons/bb2droid
S=$A/state

setup() {
	rm -rf /var/addons
	mkdir -p $A/data $A/init $S
	chmod 700 $A $A/data $A/init $S
	cp /w/start.sh $A/init/start.sh
	cat > $A/data/boot-chooser.sh <<'EOF'
echo "$1 test=${BB2DROID_CHOOSER_TEST:-unset} hookc=${BB2DROID_CHOOSER_HOOKC:-unset}" >&7
echo "stand-in $1 ran"
EOF
	chmod 700 $A/data/boot-chooser.sh
}
# start.sh as btool runs it, plus the pipe on 7; prints the commands it started, sorted (the order of detached processes
# is not fixed)
run_start() {
	BB2DROID_CHOOSER_TEST=1 BB2DROID_CHOOSER_HOOKC=/tmp/elsewhere $SH $A/init/start.sh 7>&1 > /dev/null 2>&1 | awk '{ print $1 "," $2 "," $3 }' | sort | awk '{ printf "%s ", $0 }'
}

echo "== start-test $SH: chooser on"
setup
eqv "hook-confirm, boot and serve, no test variable passed on" \
	"boot,test=unset,hookc=unset hook-confirm,test=unset,hookc=unset serve,test=unset,hookc=unset " "$(run_start)"
eqv "their output goes to state/boot.log" 3 "$(grep -c '^stand-in .* ran$' $S/boot.log)"

echo "== start-test $SH: chooser turned off (state/disable): only hook-confirm"
setup
: > $S/disable
eqv "only hook-confirm" "hook-confirm,test=unset,hookc=unset " "$(run_start)"

echo "== start-test $SH: an installation that was cut short: Development Mode as well, so that the installer can come in"
setup
: > $S/disable
printf 'manifest=1\nrelease=x\nflavour=standard\nstate=installing\n' > $A/manifest
eqv "hook-confirm and devmode" "devmode,test=unset,hookc=unset hook-confirm,test=unset,hookc=unset " "$(run_start)"

echo "== start-test $SH: turned off, and the installation is finished: only hook-confirm"
setup
: > $S/disable
printf 'manifest=1\nrelease=x\nflavour=standard\nstate=installed\n' > $A/manifest
eqv "only hook-confirm" "hook-confirm,test=unset,hookc=unset " "$(run_start)"

echo "== start-test $SH: a folder that is not root-only: nothing at all"
for d in $A $A/data $A/init $S; do
	setup
	chmod 755 $d
	eqv "nothing started ($d: 0755)" "" "$(run_start)"
done

echo "== start-test $SH: no boot-chooser.sh: nothing at all"
setup
rm -f $A/data/boot-chooser.sh
eqv "nothing started" "" "$(run_start)"

echo "== start-test $SH: the pid files of the previous boot are deleted, a large boot.log is rotated"
setup
for f in run.pid serve.pid .sdpid .wdpid .pid .rc; do echo 1 > $S/$f; done
dd if=/dev/zero of=$S/boot.log bs=1024 count=300 2>/dev/null
run_start > /dev/null
left=0; for f in run.pid serve.pid .sdpid .wdpid .pid .rc; do [ -e $S/$f ] && left=1; done
eqv "pid files deleted" 0 $left
eqv "rotated to boot.log.1" 307200 "$(wc -c < $S/boot.log.1 | awk '{print $1}')"

rm -rf /var/addons
echo "== start-test $SH: PASS=$P FAIL=$F"
[ "$F" = 0 ]
