#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Copy a file to the phone over the Android serial root shell (for when adb is not available).
# usage: serial-push.sh <local file> <device path>   e.g. an APK, then: serial-cmd.sh -c 'pm install -r -g <path>'
# About 1 KB/s (900 base64 characters a line). A 74 KB APK takes about 2 minutes. md5 is checked.
. "$(dirname "$0")/common.sh"
F=$1; DST=$2
[ -f "$F" ] && [ -n "$DST" ] || { sed -n '5,7p' "$SELF"; exit 2; }
send() {
	while [ -e "$HOST/cmd.txt" ]; do nap 0.15; done
	printf '%s\n' "$1" > "$HOST/cmd.txt"; nap 0.9
}
B64=$(base64 < "$F" | tr -d '\n')
send "rm -f $DST.b64 $DST"
i=0
while [ $i -lt ${#B64} ]; do
	send "echo -n '$(printf '%s' "$B64" | cut -c$((i + 1))-$((i + 900)))' >> $DST.b64"
	i=$((i + 900))
done
want=$(md5 -q "$F" 2>/dev/null || md5sum "$F" | cut -d" " -f1)  # macOS md5, Linux md5sum
got=$(BB2DROID_SERIAL_RAW=1 sh "$HERE/serial-cmd.sh" -c "base64 -d $DST.b64 > $DST && rm -f $DST.b64 && md5sum $DST" 60 | awk 'NF==2{print $1}' | tail -n 1)
[ "$want" = "$got" ] && echo "serial-push OK $DST md5 $got" || { echo "serial-push FAIL want $want got $got"; exit 1; }
