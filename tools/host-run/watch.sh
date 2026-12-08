#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Start the serial watcher for the Android root shell (USB serial port
# /dev/cu.usbmodemQ20LINEAGE1) and a keepalive that sends ":" every 20 s. Both run in the
# background and wait for the port, so you can start this before the handoff (also for
# handoffs started from the boot chooser app).
#
# usage: watch.sh <log> [lifetime s, default 10900]   (a relative <log> is taken from the repository root)
# Commands: write one line to $HOST/cmd.txt (serial-cmd.sh does it and waits for the answer).
# Output:   $HOST/watch.out (live, raw) and a raw capture in $HOST. When the watcher ends, the
#           capture is filtered (common.sh filter_log) into <log> and the raw file is removed.
# Stop:     pkill -f usb-long-watch.py   (the filtered log is still written)
. "$(dirname "$0")/common.sh"
LOG=$1; T=${2:-10900}
[ -n "$LOG" ] || { sed -n '5,14p' "$SELF"; exit 2; }
RAW=$(raw_for "$LOG")
rm -f "$HOST/cmd.txt"
nohup sh -c 'i=0; while [ $i -lt 3600 ]; do P=$(ls /dev/cu.usbmodem* /dev/ttyACM* 2>/dev/null | head -n 1); [ -n "$P" ] && break; i=$((i+1)); python3 -c "import time; time.sleep(1)"; done; python3 '"'$REPO/$S'"' --port "$P" -o '"'$RAW'"' -c '"'$HOST'"'/cmd.txt -t '"$T"' -p 300; '"$(finish_capture "$RAW" "$LOG")" > "$HOST/watch.out" 2>&1 &
nohup sh -c 'i=0; while [ $i -lt '"$((T / 20))"' ]; do ls /dev/cu.usbmodem* /dev/ttyACM* 2>/dev/null | grep -q . && { [ -e '"'$HOST'"'/cmd.txt ] || echo ":" > '"'$HOST'"'/cmd.txt; }; python3 -c "import time; time.sleep(20)"; i=$((i+1)); done' >/dev/null 2>&1 &
echo "watcher: $HOST/watch.out, log $LOG (written when the watcher ends)"
