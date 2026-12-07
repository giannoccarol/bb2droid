#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Run a shell script on the Android root shell through the watcher and print its output.
#
# usage: serial-cmd.sh <local script file> [timeout s, default 120]
#        serial-cmd.sh -c '<one short command>' [timeout]
#
# The phone's shell (mksh) truncates long input lines: 2000-character lines broke, 900 work.
# So the script is sent as base64 in 900-character pieces, decoded on the phone and run.
# Output between markers is printed without the prompt/echo noise and through filter_log
# (common.sh), because it is usually saved. BB2DROID_SERIAL_RAW=1 prints it unfiltered; use that
# only for output that is consumed at once and not stored (serial-push.sh does, for a checksum).
. "$(dirname "$0")/common.sh"
if [ "$1" = "-c" ]; then
	F=$(mktemp); printf '%s\n' "$2" > "$F"; T=${3:-120}
else
	F=$1; T=${2:-120}
fi
[ -f "$F" ] || { sed -n '5,14p' "$SELF"; exit 2; }
send() {
	while [ -e "$HOST/cmd.txt" ]; do nap 0.15; done
	printf '%s\n' "$1" > "$HOST/cmd.txt"; nap 0.9
}
TAG=Q$(date +%s)
B64=$(base64 < "$F" | tr -d '\n')
send "rm -f /data/local/tmp/$TAG.b64"
i=0
while [ $i -lt ${#B64} ]; do
	send "echo -n '$(printf '%s' "$B64" | cut -c$((i + 1))-$((i + 900)))' >> /data/local/tmp/$TAG.b64"
	i=$((i + 900))
done
send "echo ==$TAG; base64 -d /data/local/tmp/$TAG.b64 > /data/local/tmp/$TAG.sh; sh /data/local/tmp/$TAG.sh; rm -f /data/local/tmp/$TAG.b64 /data/local/tmp/$TAG.sh; echo ==${TAG}END"
n=0
while [ $n -lt "$T" ]; do
	grep -qE "^.{11}==${TAG}END" "$HOST/watch.out" && break
	nap 2; n=$((n + 2))
done
awk "/^.{11}==$TAG\$/{f=1} f" "$HOST/watch.out" | cut -c12- | grep -vE '^q20:/ #|^>>>|^:$' |
	if [ -n "$BB2DROID_SERIAL_RAW" ]; then cat; else filter_log; fi
