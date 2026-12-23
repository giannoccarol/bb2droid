#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host tests of gralloc.q20ion.
#   test_yuv.c      the layouts of q20_yuv.h alone; needs only a C compiler
#   test_gralloc.c  the unchanged gralloc.cpp: which format and use gets which buffer, and the planes lock_ycbcr()
#                   gives. ionmock.c stands in for /dev/ion (--wrap at link time), stubs.c and shim/ for the property
#                   and log libraries. Needs g++ and the headers of a LineageOS 18.1 tree (BB2DROID_LOS18_TREE);
#                   skipped with a notice without one.
# -D__i386__ satisfies the "32-bit ABI only" guard of q20_ion.h; every file of the test gets it, so that the ioctl
# numbers agree.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/bb2droid-gralloc-test.XXXXXX")
trap 'rm -rf "$work"' EXIT
${CC:-cc} -O0 -Wall -Wextra "-I$here/.." -o "$work/test_yuv" "$here/test_yuv.c"
"$work/test_yuv"
tree=${BB2DROID_LOS18_TREE:-}
if [ ! -f "$tree/hardware/libhardware/include/hardware/gralloc.h" ]; then
	echo "skip test_gralloc.c (BB2DROID_LOS18_TREE is not a LineageOS 18.1 tree)"
	exit 0
fi
set -- -D__i386__ -O0 -g -Wall "-I$here/.." "-I$here/shim" "-I$tree/hardware/libhardware/include" \
	"-I$tree/system/core/include" "-I$tree/system/core/libcutils/include" "-I$tree/system/core/libsystem/include"
${CXX:-c++} "$@" -std=gnu++17 -x c++ -c "$here/test_gralloc.c" -o "$work/test_gralloc.o"
${CC:-cc} "$@" -c "$here/stubs.c" -o "$work/stubs.o"
${CC:-cc} "$@" -c "$here/ionmock.c" -o "$work/ionmock.o"
${CXX:-c++} -o "$work/test_gralloc" "$work/test_gralloc.o" "$work/stubs.o" "$work/ionmock.o" \
	-Wl,--wrap=open -Wl,--wrap=ioctl -Wl,--wrap=mmap -ldl -lpthread
"$work/test_gralloc"
