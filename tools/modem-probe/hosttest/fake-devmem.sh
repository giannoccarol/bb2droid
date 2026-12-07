#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Stands in for busybox devmem in the busybox run of the host test (run.sh --busybox), inside a
# chroot that holds the synthetic image, as /fake-devmem (the test copy of modem-probe.sh calls
# it by that path). Never copied to a phone. Reads /smem.bin (shared memory from 0x80000000)
# and /regs.txt ("<address> <value>" lines), records every address in /access.txt and refuses
# anything but "devmem <address> 32" (recorded in /violation.txt).

if [ $# != 2 ] || [ "$2" != 32 ]; then
	echo "devmem $*" >> /violation.txt
	exit 1
fi
a=$1
echo "${a#0x}" >> /access.txt
case $a in
0x800* | 0x801*)
	off=$((0x${a#0x8}))
	dd if=/smem.bin bs=4 skip=$((off / 4)) count=1 2> /dev/null | od -A n -t x4 | awk '{ print "0x" toupper($1) }'
	;;
*)
	v=$(awk -v a="${a#0x}" '$1 == a { print $2 }' /regs.txt)
	if [ -z "$v" ]; then
		echo "read outside the image $a" >> /violation.txt
		v=00000000
	fi
	echo "0x$v"
	;;
esac
