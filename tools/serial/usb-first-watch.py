#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Watch the first USB bring-up from a Mac (test kernel configuration q20_android_test_defconfig).

    python3 tools/serial/usb-first-watch.py [-t SECONDS] [-o LOGFILE]

Start it **before** starting the handoff. What it does:
  1. Records the /dev/cu.usbmodem* list and the USB device list (ioreg) at start as the baseline
     (the BB10 devices).
  2. Reads both again every 0.5 s and logs devices that went away and new devices, with the time.
  3. When a new /dev/cu.usbmodem* appears, opens it, sends Enter, then sends the command below after
     the prompt and logs the reply.
       uname -a; cat /proc/cmdline; cat /sys/class/android_usb/android0/state; dmesg | tail -n 8
  4. If the reply contains "Linux" and "3.4.113" it prints PASS and exits. If that does not happen in
     time it prints FAIL (with the last state seen).
  5. Logs the USB enumeration lines of the Mac kernel log (/usr/bin/log stream) alongside
     ("  mac| ..."). When macOS holds a new USB device behind the "Allow accessory to connect" prompt
     (`blocked by transport restrictions`), ioreg shows no VID/PID and the device is taken down about
     0.1 s later. On seeing that line the script tells you to **press Allow** and beeps. It has to be
     pressed while Linux is running.

This script only reads and writes device files on the Mac. It does not touch the phone's storage or
settings.
The log file holds only device names, VID/PID, shell output and the enumeration lines of the Mac
kernel log (the serial number lines of ioreg are not written).
In zsh `log` is a shell builtin, so /usr/bin/log is always called by its full path.
"""
import argparse
import glob
import os
import re
import select
import subprocess
import sys
import termios
import time

CMD = b'uname -a; cat /proc/cmdline; cat /sys/class/android_usb/android0/state; dmesg | tail -n 8\n'

# Lines to read from the Mac kernel log (enumeration and removal from IOUSBHostFamily, pending
# approval from IOAccessoryManager).
MACLOG = '/usr/bin/log'
PRED = ('process == "kernel" AND (senderImagePath CONTAINS "IOUSBHostFamily" OR '
        'senderImagePath CONTAINS "IOAccessoryManager") AND (eventMessage CONTAINS "enumerated" OR '
        'eventMessage CONTAINS "transport restrictions" OR eventMessage CONTAINS "terminateDevice" OR '
        'eventMessage CONTAINS "UserAuthorizationStatus")')
BLOCKED = 'blocked by transport restrictions'


class MacLog:
    """Starts `/usr/bin/log stream` and returns its new lines. Returns only empty lists if it cannot start."""

    def __init__(self):
        self.buf, self.p, self.err = b'', None, None
        try:
            self.p = subprocess.Popen([MACLOG, 'stream', '--style', 'compact', '--predicate', PRED],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)
            os.set_blocking(self.p.stdout.fileno(), False)
        except OSError as e:
            self.err = str(e)

    def lines(self):
        if not self.p:
            return []
        try:
            self.buf += self.p.stdout.read() or b''
        except OSError:
            return []
        parts = self.buf.split(b'\n')
        self.buf = parts.pop()                    # an unfinished line waits for the next call
        return [x.decode('utf-8', 'replace') for x in parts if x.strip()]

    def close(self):
        if self.p:
            self.p.terminate()
            try:
                self.p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.p.kill()


def usb_devices():
    """Returns the set of (name, idVendor, idProduct) from ioreg."""
    try:
        out = subprocess.run(['ioreg', '-p', 'IOUSB', '-l', '-w', '0'], capture_output=True, text=True,
                             timeout=5).stdout
    except Exception as e:                      # keep watching even if ioreg is slow
        return {('ioreg failed: %s' % e, 0, 0)}
    devs, name, vid = set(), None, None
    for line in out.splitlines():
        m = re.search(r'\+-o (.+?)(?:@[0-9a-fA-F]+)?\s+<class', line)
        if m:
            name, vid = m.group(1).strip(), None
            continue
        m = re.search(r'"idVendor" = (\d+)', line)
        if m:
            vid = int(m.group(1))
        m = re.search(r'"idProduct" = (\d+)', line)
        if m and name is not None:
            devs.add((name, vid or 0, int(m.group(1))))
    # Second pass for the case where idVendor comes after idProduct.
    fixed = set()
    for name, vid, pid in devs:
        if vid == 0:
            m = re.search(re.escape(name) + r'.*?"idVendor" = (\d+)', out, re.S)
            vid = int(m.group(1)) if m else 0
        fixed.add((name, vid, pid))
    return fixed


def talk(path, log, wait):
    """Sends the command to a new serial device and returns the reply."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0                              # raw
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSANOW, a)
        got = b''

        def pump(t):
            nonlocal got
            end = time.time() + t
            while time.time() < end:
                r, _, _ = select.select([fd], [], [], 0.1)
                if r:
                    try:
                        got += os.read(fd, 4096)
                    except OSError:
                        return
        os.write(fd, b'\n')
        pump(1.0)
        os.write(fd, CMD)
        pump(wait)
        return got.decode('utf-8', 'replace')
    finally:
        os.close(fd)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-t', '--timeout', type=float, default=90, help='how long to watch (seconds, default 90)')
    ap.add_argument('-o', '--output', help='log file (screen only when omitted)')
    args = ap.parse_args()
    out = open(args.output, 'a', encoding='utf-8') if args.output else None
    t0 = time.time()

    def log(msg):
        line = '%s +%6.1fs  %s' % (time.strftime('%H:%M:%S'), time.time() - t0, msg)
        print(line, flush=True)
        if out:
            out.write(line + '\n')
            out.flush()

    base_tty = set(glob.glob('/dev/cu.usbmodem*'))
    base_usb = usb_devices()
    log('baseline serial devices: %s' % (sorted(base_tty) or 'none'))
    for name, vid, pid in sorted(base_usb):
        log('baseline USB device: %s %04x:%04x' % (name, vid, pid))
    mac = MacLog()
    log('Mac kernel log: %s' % ('cannot be read (%s). A pending approval will not be reported' % mac.err if mac.err
                                else 'logging USB enumeration lines from %s stream' % MACLOG))
    log('watching for %d s. Start the handoff now. If the Mac shows the "Allow accessory to connect" prompt, '
        'press Allow right away.' % args.timeout)
    try:
        return watch(args, log, t0, mac, base_usb, base_tty)
    finally:
        mac.close()


def watch(args, log, t0, mac, base_usb, base_tty):
    seen_usb, seen_tty, tried = set(base_usb), set(base_tty), {}
    warned = enumerated = False
    while time.time() - t0 < args.timeout:
        for line in mac.lines():
            if line.startswith('Filtering the log data') or line.startswith('Timestamp'):
                continue
            log('  mac| ' + line[:220])
            if 'enumerated' in line and '0x0525/a4a7' in line:
                enumerated = True
                log('the Mac enumerated the test gadget (0525:a4a7). USB on the kernel side is alive.')
            if BLOCKED in line and not warned:
                warned = True
                log('*** press Allow in the "Allow accessory to connect" prompt on the Mac now (while Linux is running) ***')
                try:
                    subprocess.Popen(['/usr/bin/osascript', '-e', 'beep 3'],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    pass
        usb, tty = usb_devices(), set(glob.glob('/dev/cu.usbmodem*'))
        for name, vid, pid in sorted(seen_usb - usb):
            log('USB gone: %s %04x:%04x' % (name, vid, pid))
        for name, vid, pid in sorted(usb - seen_usb):
            log('USB new device: %s %04x:%04x%s' % (name, vid, pid, '  <- test gadget (0525:a4a7)' if (vid, pid) == (0x0525, 0xa4a7) else ''))
        for p in sorted(seen_tty - tty):
            log('serial gone: %s' % p)
        for p in sorted(tty - seen_tty):
            log('serial new device: %s' % p)
        seen_usb, seen_tty = usb, tty
        for p in sorted(tty - base_tty):
            if tried.get(p, 0) >= 3:
                continue
            tried[p] = tried.get(p, 0) + 1
            try:
                reply = talk(p, log, 3.0)
            except OSError as e:
                log('%s open failed (attempt %d): %s' % (p, tried[p], e))
                continue
            for line in reply.splitlines():
                log('  | ' + line)
            if 'Linux' in reply and '3.4.113' in reply:
                log('PASS: the Linux shell answered on %s' % p)
                return 0
            log('%s: no uname output in the reply (attempt %d)' % (p, tried[p]))
        time.sleep(0.5)
    if warned:
        why = ('macOS held the device behind the "Allow accessory to connect" prompt (not a gadget fault%s). '
               'Press Allow and try again' % (', it did enumerate' if enumerated else ''))
    elif enumerated:
        why = 'the Mac enumerated the gadget but the serial device did not answer (configuration or shell side)'
    elif mac.err:
        why = 'the Mac kernel log could not be read, so a pending approval is unknown (check with `/usr/bin/log show`)'
    else:
        why = 'no enumeration line in the Mac kernel log: the device never came onto the bus'
    log('FAIL: no reply from the Linux shell within %d s. New serial devices %s, %d USB devices now. %s'
        % (args.timeout, sorted(seen_tty - base_tty) or 'none', len(seen_usb), why))
    return 1


if __name__ == '__main__':
    sys.exit(main())
