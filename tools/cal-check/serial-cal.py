#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Runs cal-check.sh in the phone's root shell over the USB serial port and passes only its
CALCHECK lines to standard output.

    python3 -I tools/cal-check/serial-cal.py [--port DEV] [--dir DIR] [--wait-port S] check|save|compare|forget

The root shell is either the test kernel's initramfs shell (kernel q20_android_test_defconfig
booted without an Android ramdisk) or the ACM root shell of a dev Android image
(androidboot.q20.usb=acm). This script waits for the port, copies cal-check.sh into DIR on the
phone (default /tmp; Android has no /tmp, use /data/local/tmp there), checks the copy with md5sum,
and runs "sh DIR/cal-check.sh <step>". The script itself keeps its hashes in RAM on the phone and
prints none. Do not run a serial watcher on the same port at the same time.
"""

import argparse
import hashlib
import os
import re
import select
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'cal-check.sh')
STEPS = ('check', 'save', 'compare', 'forget')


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


def upload(port, script, remote):
    port.send('\n')
    port.send('echo CC-HELLO\n')
    if not port.wait_for('CC-HELLO', 20):
        raise RuntimeError('the shell does not answer')
    # cat takes the script line by line in canonical mode; ^D at the start of a line ends it.
    port.send('stty -echo; echo CC-UPLOAD; cat > %s; stty echo; echo CC-UPLOADED\n' % remote)
    if not port.wait_for('CC-UPLOAD', 20):
        raise RuntimeError('the shell did not start the copy')
    port.send(script)
    port.send(b'\x04')
    if not port.wait_for('CC-UPLOADED', 60):
        raise RuntimeError('the copy did not finish')
    want = hashlib.md5(script).hexdigest()
    port.send('md5sum %s\n' % remote)
    for line in port.lines(20):
        words = line.split()
        if len(words) == 2 and words[1] == remote and words[0] != 'md5sum':
            if words[0] != want:
                raise RuntimeError('the copy on the phone differs (md5 %s, expected %s)' % (words[0], want))
            return
    raise RuntimeError('md5sum gave no answer')


def run_step(port, remote, step):
    port.send('sh %s %s; echo CC-RC $?\n' % (remote, step))
    say('cal-check.sh %s sent' % step)
    for line in port.lines(1800):
        if line.startswith('CALCHECK '):
            sys.stdout.write(line + '\n')
            sys.stdout.flush()
        elif line.startswith('CC-RC '):
            say('cal-check.sh %s finished, %s' % (step, line))
            return line == 'CC-RC 0'
    raise RuntimeError('no end of cal-check.sh %s within 1800 s' % step)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--port', default='/dev/cu.usbmodemQ20TEST1')
    ap.add_argument('--dir', default='/tmp', help='folder on the phone for the script')
    ap.add_argument('--wait-port', type=int, default=600, help='seconds to wait for the port')
    ap.add_argument('step', choices=STEPS)
    args = ap.parse_args()
    if not re.fullmatch(r'/[A-Za-z0-9._/-]{0,100}', args.dir) or '..' in args.dir:
        ap.error('--dir: an absolute path of letters, digits and . _ / - only')
    remote = args.dir.rstrip('/') + '/cal-check.sh'
    with open(SCRIPT, 'rb') as handle:
        script = handle.read()
    if b'\x04' in script or not script.endswith(b'\n'):
        sys.exit('cal-check.sh must end with a newline and contain no ^D')
    say('waiting for %s' % args.port)
    end = time.time() + args.wait_port
    while not os.path.exists(args.port):
        if time.time() > end:
            sys.exit('no port %s after %d s' % (args.port, args.wait_port))
        time.sleep(0.5)
    time.sleep(1)
    port = Port(args.port)
    say('port open')
    try:
        upload(port, script, remote)
        say('cal-check.sh copied to %s, md5 checked' % remote)
        ok = run_step(port, remote, args.step)
    except (RuntimeError, OSError) as error:
        sys.stdout.flush()
        sys.exit('serial-cal.py: %s' % error)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
