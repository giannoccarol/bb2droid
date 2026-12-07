#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Long-run watcher for the phone's Linux USB serial shell (ACM gadget).

Waits for /dev/cu.usbmodemQ20TEST1, keeps it open, sends a status command
every PERIOD seconds and appends everything the shell prints to a log with
Mac wall-clock stamps.  Extra commands: write them to the file given with -c;
the watcher sends the file's content once and removes it.

  tools/serial/usb-long-watch.py -o LOG [-c CMDFILE] [-t TOTAL_S] [-p PERIOD_S]

The status command reads only sysfs and dmesg.  It never touches /dev/mem.
"""
import argparse, glob, os, select, sys, termios, time

STATUS = ("echo ==ST $(cut -d' ' -f1 /proc/uptime); "
          "cat /sys/devices/platform/q20-tz-wdt/stats 2>&1; "
          "dmesg | grep -E 'tz: pet|NOT ACCEPTED|tft|wdt' | tail -n 4\n")

def stamp():
    return time.strftime("%H:%M:%S")

def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = 0; a[1] = 0; a[3] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[6][termios.VMIN] = 0; a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", required=True)
    ap.add_argument("-c", default=None)
    ap.add_argument("-t", type=int, default=1600)
    ap.add_argument("-p", type=int, default=30)
    ap.add_argument("--port", default="/dev/cu.usbmodemQ20TEST1")
    a = ap.parse_args()
    log = open(a.o, "a", buffering=1)
    def out(s):
        log.write(s); sys.stdout.write(s); sys.stdout.flush()
    t0 = time.time(); fd = None; seen = None; gone = None; nxt = 0; buf = b""
    out("[%s] watch start, waiting for %s\n" % (stamp(), a.port))
    while time.time() - t0 < a.t:
        if fd is None:
            if os.path.exists(a.port):
                try:
                    fd = open_port(a.port)
                except OSError as e:
                    out("[%s] open failed: %s\n" % (stamp(), e)); time.sleep(1); continue
                if seen is None:
                    seen = time.time()
                out("[%s] PORT OPEN (+%.0f s after watch start)\n" % (stamp(), time.time() - t0))
                gone = None; nxt = time.time() + 3
            else:
                if seen is not None:
                    if gone is None:
                        gone = time.time(); out("[%s] PORT GONE %.0f s after first open\n" % (stamp(), gone - seen))
                    elif time.time() - gone > 45:
                        out("[%s] port did not come back, stop\n" % stamp()); break
                time.sleep(0.5); continue
        try:
            r, _, _ = select.select([fd], [], [], 1.0)
            if r:
                d = os.read(fd, 65536)
                if d:
                    buf += d
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        out("[%s] %s\n" % (stamp(), line.decode("utf-8", "replace").rstrip("\r")))
            now = time.time()
            if a.c and os.path.exists(a.c):
                with open(a.c) as f:
                    cmd = f.read()
                os.remove(a.c)
                out("[%s] >>> %s\n" % (stamp(), cmd.strip()))
                os.write(fd, cmd.encode() if cmd.endswith("\n") else (cmd + "\n").encode())
            elif now >= nxt:
                os.write(fd, STATUS.encode()); nxt = now + a.p
        except OSError as e:
            out("[%s] port error: %s\n" % (stamp(), e))
            try: os.close(fd)
            except OSError: pass
            fd = None; time.sleep(0.5)
    out("[%s] watch end; first open %s\n" % (stamp(), "never" if seen is None else "%.0f s after start" % (seen - t0)))

if __name__ == "__main__":
    main()
