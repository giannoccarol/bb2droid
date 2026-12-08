#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Runs modem-probe.sh on the Linux test shell over the USB serial port, keeping its output
in memory and passing only the MODEMPROBE lines to standard output, for decode.py.

    python3 -I tools/modem-probe/serial-run.py [--port DEV] [--at 10,300,1800] [--locks-first]
        [--headers] [--wait-port S] [--then-reboot] | python3 -I tools/modem-probe/decode.py --label linux -o FILE.json

The test shell is the root shell that the test initramfs (kernel q20_android_test_defconfig,
booted without an Android ramdisk) opens on the USB serial gadget. This script waits for the
port, copies modem-probe.sh into /tmp on the phone (RAM; checked with md5sum), and runs
"sh /tmp/modem-probe.sh read --at <s>" once for every value of --at, in order: each read waits
on the phone until the Linux uptime has reached that many seconds, or starts at once when it
has passed. --locks-first adds --locks to the first read only. --headers adds --headers to every
read (the framing of the packets the modem wrote and nobody read; see README.md). --then-reboot sends "reboot -f"
at the end, which restarts the phone into BB10 through a watchdog bite.

Nothing is written to a file: the raw words exist only in this process and in the pipe to
decode.py. Progress goes to standard error without them. Do not run a serial watcher
(tools/serial, tools/host-run/watch.sh) on the same port at the same time: it would take part of
the output and write it to its log.
"""

import argparse
import hashlib
import os
import select
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'modem-probe.sh')
REMOTE = '/tmp/modem-probe.sh'


def say(text):
    sys.stderr.write('[%s] %s\n' % (time.strftime('%H:%M:%S'), text))
    sys.stderr.flush()


class Port:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[3] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        self.buffer = b''

    def send(self, data):
        if isinstance(data, str):
            data = data.encode('ascii')
        end = time.time() + 30
        while data:
            try:
                done = os.write(self.fd, data[:256])
            except BlockingIOError:
                done = 0
            if time.time() > end:
                raise OSError('the serial port takes no more input')
            data = data[done:]
            time.sleep(0.02)

    def lines(self, timeout):
        """Yields the lines the phone prints (carriage returns removed) until the timeout."""
        end = time.time() + timeout
        while time.time() < end:
            ready, _, _ = select.select([self.fd], [], [], 0.5)
            if not ready:
                continue
            data = os.read(self.fd, 65536)
            if not data:
                raise OSError('the serial port closed')
            self.buffer += data
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                yield line.decode('ascii', 'replace').replace('\r', '')

    def wait_for(self, wanted, timeout):
        for line in self.lines(timeout):
            if line.strip() == wanted:
                return True
        return False


def wait_port(path, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.5)
    return False


def upload(port, script):
    port.send('\n')
    port.send('echo MP-HELLO\n')
    if not port.wait_for('MP-HELLO', 20):
        raise RuntimeError('the shell does not answer')
    # The shell has handed the terminal back in canonical mode once it prints MP-UPLOAD, so the
    # script is taken line by line by cat; ^D at the start of a line ends it.
    port.send('stty -echo; echo MP-UPLOAD; cat > %s; stty echo; echo MP-UPLOADED\n' % REMOTE)
    if not port.wait_for('MP-UPLOAD', 20):
        raise RuntimeError('the shell did not start the copy')
    port.send(script)
    port.send(b'\x04')
    if not port.wait_for('MP-UPLOADED', 60):
        raise RuntimeError('the copy did not finish')
    want = hashlib.md5(script).hexdigest()
    port.send('md5sum %s\n' % REMOTE)
    for line in port.lines(20):
        words = line.split()
        if len(words) == 2 and words[1] == REMOTE:
            if words[0] != want:
                raise RuntimeError('the copy on the phone differs (md5 %s, expected %s)' % (words[0], want))
            return
    raise RuntimeError('md5sum gave no answer')


def run_read(port, at, locks, headers=False):
    options = (' --locks' if locks else '') + (' --headers' if headers else '')
    command = 'sh %s read --at %d%s\n' % (REMOTE, at, options)
    port.send(command)
    say('read --at %d%s sent' % (at, options))
    inside = False
    count = 0
    for line in port.lines(at + 900):
        if line.startswith('MODEMPROBE FAIL'):
            sys.stdout.write(line + '\n')
            sys.stdout.flush()
            raise RuntimeError('the phone refused the read (see the FAIL line)')
        if line.startswith('MODEMPROBE begin'):
            inside = True
        if inside and line.startswith('MODEMPROBE '):
            sys.stdout.write(line + '\n')
            count += 1
            if line.startswith('MODEMPROBE end'):
                sys.stdout.flush()
                say('read --at %d done, %d lines passed on' % (at, count))
                return
    raise RuntimeError('no end line within %d s' % (at + 900))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--port', default='/dev/cu.usbmodemQ20TEST1')
    ap.add_argument('--at', default='10,300,1800',
                    help='uptimes in seconds at which to read, comma-separated, ascending')
    ap.add_argument('--locks-first', action='store_true',
                    help='also read the SFPB mutex words in the first read')
    ap.add_argument('--headers', action='store_true',
                    help='also read the framing of unread packets from the modem in every read')
    ap.add_argument('--wait-port', type=int, default=600, help='seconds to wait for the port')
    ap.add_argument('--then-reboot', action='store_true', help='send "reboot -f" at the end')
    args = ap.parse_args()
    try:
        times = [int(t) for t in args.at.split(',')]
    except ValueError:
        ap.error('--at: comma-separated whole seconds')
    if times != sorted(times) or any(t < 0 for t in times):
        ap.error('--at: ascending, not negative')
    with open(SCRIPT, 'rb') as handle:
        script = handle.read()
    if b'\x04' in script or not script.endswith(b'\n'):
        sys.exit('modem-probe.sh must end with a newline and contain no ^D')
    say('waiting for %s' % args.port)
    if not wait_port(args.port, args.wait_port):
        sys.exit('no port %s after %d s' % (args.port, args.wait_port))
    time.sleep(1)
    port = Port(args.port)
    say('port open')
    try:
        upload(port, script)
        say('modem-probe.sh copied to %s, md5 checked' % REMOTE)
        for index, at in enumerate(times):
            run_read(port, at, args.locks_first and index == 0, args.headers)
        if args.then_reboot:
            port.send('reboot -f\n')
            say('reboot -f sent')
    except (RuntimeError, OSError) as error:
        sys.stdout.flush()
        sys.exit('serial-run.py: %s' % error)
    return 0


if __name__ == '__main__':
    sys.exit(main())
