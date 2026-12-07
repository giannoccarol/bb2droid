#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of sha256-file.c (no phone involved): builds the same source for the host and compares it with shasum -a 256.
# Covers block boundaries (55, 56, 63, 64, 65, 119, 120 bytes), read-buffer boundaries (65535, 65536, 65537), an empty file, 1 MiB, standard input,
# -n (first N bytes), -m (a range in MiB), -z (size only) and errors (missing file, short read, bad -n, bad -m). Called by host-test.sh. Success: last line "sum-test PASS=<n> FAIL=0".
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
W=$(mktemp -d "${TMPDIR:-/tmp}/sha256-file-test.XXXXXX")
trap 'rm -rf "$W"' EXIT
P=0; F=0
ok() { P=$((P + 1)); }
bad() { F=$((F + 1)); echo "  FAIL $*"; }
cc -std=c17 -O2 -Wall -Wextra -Werror -o "$W/sha256-file" "$HERE/sha256-file.c" || { echo "sum-test build failed"; exit 1; }
for n in 0 1 55 56 63 64 65 119 120 1000 65535 65536 65537 1048576; do
	dd if=/dev/urandom of="$W/f" bs=1 count=0 2>/dev/null
	[ $n -gt 0 ] && dd if=/dev/urandom of="$W/f" bs=$n count=1 2>/dev/null
	want="SHA256FILE sha256=$(shasum -a 256 "$W/f" | awk '{print $1}') size=$n"
	[ "$("$W/sha256-file" "$W/f")" = "$want" ] && ok || bad "size $n"
	[ "$("$W/sha256-file" - < "$W/f")" = "$want" ] && ok || bad "standard input $n"
done
dd if=/dev/urandom of="$W/f" bs=1000 count=1 2>/dev/null
dd if="$W/f" of="$W/g" bs=32 count=1 2>/dev/null
[ "$("$W/sha256-file" -n 32 "$W/f")" = "SHA256FILE sha256=$(shasum -a 256 "$W/g" | awk '{print $1}') size=32" ] && ok || bad "-n 32"
printf 'abc' > "$W/abc"
[ "$("$W/sha256-file" "$W/abc")" = "SHA256FILE sha256=ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad size=3" ] && ok || bad "FIPS 180-2 abc"
printf '%s' 'key:ok:nonce' | "$W/sha256-file" - | grep -q "sha256=$(printf '%s' 'key:ok:nonce' | shasum -a 256 | awk '{print $1}')" && ok || bad "token-format input"
"$W/sha256-file" "$W/none" > "$W/o" 2>&1; [ $? = 1 ] && grep -q '^SHA256FILE error open' "$W/o" && ok || bad "missing file"
"$W/sha256-file" -n 32 "$W/abc" > "$W/o" 2>&1; [ $? = 1 ] && grep -q 'short-read size=3' "$W/o" && ok || bad "short read"
"$W/sha256-file" -n 0 "$W/abc" > /dev/null 2>&1; [ $? = 2 ] && ok || bad "-n 0 refused"
"$W/sha256-file" > /dev/null 2>&1; [ $? = 2 ] && ok || bad "no argument refused"
# -m OFF LEN: LEN MiB starting OFF MiB into a 5 MiB file; -z: the size alone
dd if=/dev/urandom of="$W/big" bs=1048576 count=5 2>/dev/null
dd if="$W/big" of="$W/part" bs=1048576 skip=1 count=3 2>/dev/null
[ "$("$W/sha256-file" -m 1 3 "$W/big")" = "SHA256FILE sha256=$(shasum -a 256 "$W/part" | awk '{print $1}') size=3145728" ] && ok || bad "-m 1 3"
dd if="$W/big" of="$W/part" bs=1048576 count=1 2>/dev/null
[ "$("$W/sha256-file" -m 0 1 "$W/big")" = "SHA256FILE sha256=$(shasum -a 256 "$W/part" | awk '{print $1}') size=1048576" ] && ok || bad "-m 0 1"
"$W/sha256-file" -m 4 2 "$W/big" > "$W/o" 2>&1; [ $? = 1 ] && grep -q 'short-read size=1048576' "$W/o" && ok || bad "-m past the end"
"$W/sha256-file" -m 1 0 "$W/big" > /dev/null 2>&1; [ $? = 2 ] && ok || bad "-m length 0 refused"
"$W/sha256-file" -m x 1 "$W/big" > /dev/null 2>&1; [ $? = 2 ] && ok || bad "-m bad offset refused"
"$W/sha256-file" -m 0 1 - < "$W/big" > /dev/null 2>&1; [ $? = 2 ] && ok || bad "-m on standard input refused"
[ "$("$W/sha256-file" -z "$W/big")" = "SHA256FILE size=5242880 mib=5" ] && ok || bad "-z"
[ "$("$W/sha256-file" -z "$W/abc")" = "SHA256FILE size=3 mib=0" ] && ok || bad "-z small file"
"$W/sha256-file" -z "$W/none" > "$W/o" 2>&1; [ $? = 1 ] && grep -q '^SHA256FILE error open' "$W/o" && ok || bad "-z missing file"
echo "sum-test PASS=$P FAIL=$F"
[ "$F" = 0 ]
