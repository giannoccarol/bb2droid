# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Fake BCM4334 HCI controller on a pty, for the host test: exercises the H4 handling
# and the patch sequence of bt-hci.c without a phone.
# usage: python fake-bcm.py <file to write the pty slave path to> [expected .hcd]
#   Opens a pty master, writes the slave path to the file, then answers H4 commands
#   with Command Complete.  The records received after Download_Minidriver are
#   compared byte for byte with the given .hcd.  After Launch_RAM the local name
#   changes.  An Inquiry is answered with two RSSI results (made-up addresses) and
#   Complete.
# At the end (EOF on the master) a summary goes to stdout; exit status 0 when the
# records matched.
from __future__ import print_function
import os, sys, struct, time, select

path_file = sys.argv[1]
want = None
if len(sys.argv) > 2:
    want = open(sys.argv[2], 'rb').read()

m, s = os.openpty()
open(path_file, 'w').write(os.ttyname(s) + '\n')

state = {'mini': False, 'patched': False, 'got': bytearray(), 'cmds': 0}


def ev(code, params):
    return bytearray([0x04, code, len(params)]) + params


def cc(op, ret=b''):
    return ev(0x0e, bytearray([1, op & 0xff, op >> 8]) + bytearray(ret))


def name(n):
    b = bytearray(n.encode('ascii'))
    return bytearray([0]) + b + bytearray(248 - len(b))


def handle(op, par):
    state['cmds'] += 1
    if state['mini'] and (op >> 10) == 0x3f and op != 0xfc2e:
        state['got'] += bytearray([op & 0xff, op >> 8, len(par)]) + par
        if op == 0xfc4e:
            state['patched'] = True
            state['mini'] = False
        return cc(op, b'\x00')
    if op == 0x0c03:
        return cc(op, b'\x00')
    if op == 0x1001:  # HCI 6 (4.0), rev, LMP 6, manufacturer 15 (Broadcom), subversion
        sub = 0x4114 if state['patched'] else 0x4100
        return cc(op, bytearray([0, 6]) + bytearray(struct.pack('<H', 0x1234)) +
                  bytearray([6]) + bytearray(struct.pack('<HH', 15, sub)))
    if op == 0x0c14:
        return cc(op, name('BCM4334B0 37.4 MHz fake ' + ('patched' if state['patched'] else 'ROM')))
    if op == 0x1009:  # the BCM default pattern, LSB first
        return cc(op, bytearray([0, 0xac, 0x1f, 0x00, 0x1b, 0x34, 0x43]))
    if op == 0xfc2e:
        state['mini'] = True
        return cc(op, b'\x00')
    if op == 0xfc18:
        return cc(op, b'\x00')
    if op == 0x0c45:
        return cc(op, b'\x00')
    if op == 0x0401:  # Command Status, two results with RSSI, Complete
        r = ev(0x0f, bytearray([0, 1, 0x01, 0x04]))
        for rssi in (-61, -77):
            one = bytearray(6) + bytearray([1, 0]) + bytearray(3) + bytearray(2) + bytearray([rssi & 0xff])
            r += ev(0x22, bytearray([1]) + one)
        return r + ev(0x01, bytearray([0]))
    return cc(op, b'\x01')  # unknown command


buf = bytearray()
deadline = time.time() + 60
while time.time() < deadline:
    r, _, _ = select.select([m], [], [], 0.5)
    if not r:
        continue
    try:
        d = os.read(m, 4096)
    except OSError:
        break
    if not d:
        break
    buf += bytearray(d)
    while len(buf) >= 4 and buf[0] == 0x01 and len(buf) >= 4 + buf[3]:
        op = buf[1] | buf[2] << 8
        par = bytearray(buf[4:4 + buf[3]])
        del buf[:4 + buf[3]]
        os.write(m, bytes(handle(op, par)))
    if buf and buf[0] != 0x01:
        print('fake-bcm: byte 0x%02x outside H4 command framing' % buf[0])
        del buf[:1]

ok = want is None or bytes(state['got']) == want
print('fake-bcm: %d commands, patch bytes %d, %s' % (
    state['cmds'], len(state['got']),
    'no patch expected' if want is None else ('patch matches the file' if ok else 'PATCH DIFFERS')))
sys.exit(0 if ok else 1)
