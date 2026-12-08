# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Synthetic shared-memory images for the host test, laid out as the msm-3.4 kernel expects
(smd_private.h, msm_smsm.h, smd.c, smem_log.c). Made-up values only; nothing here comes from a
phone.

Identifier-shaped values are planted where the decoder must not look (unknown items, FIFO
contents, log data words, bytes after a channel name, text after a failure reason's source
location, words outside the address list). They are built at run time so that this file does
not itself contain identifier shapes.
"""

import json
import os
import struct

SMEM_BASE = 0x80000000
SMEM_SIZE = 0x200000
TOC = 0xD0


def luhn_complete(prefix):
    """prefix + the Luhn check digit (the check an IMEI passes)."""
    total = 0
    for index, char in enumerate(reversed(prefix)):
        value = int(char)
        if index % 2 == 0:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return prefix + str((10 - total % 10) % 10)


# Fifteen digits with a valid check digit, an eight-digit hex word, a ten-digit number.
IMEI_LIKE = luhn_complete('35' + '9876' + '5432' + '1012')
HEX_ID = '7e' + 'a1' + 'c9' + '3d'
DECIMAL_ID = '40' + '9182' + '7364'
HEX_ID_WORD = int(HEX_ID, 16)


def plants():
    """Every form in which a planted value could leak into the decoder's output."""
    forms = {IMEI_LIKE, IMEI_LIKE[:9], DECIMAL_ID, HEX_ID, HEX_ID.upper(), str(HEX_ID_WORD),
             '%08x' % HEX_ID_WORD, 'SECRET', 'secret'}
    for text in (IMEI_LIKE, DECIMAL_ID):
        data = text.encode()
        for i in range(0, len(data) - 3, 4):
            forms.add('%08x' % struct.unpack_from('<I', data, i)[0])
    return sorted(forms)


class Image:
    def __init__(self):
        self.mem = bytearray(SMEM_SIZE)
        self.regs = {}
        self.extra = {}            # words outside the address list, only in the full dump
        self.next = 0x3000
        self.items = {}

    def w32(self, off, value):
        struct.pack_into('<I', self.mem, off, value & 0xFFFFFFFF)

    def r32(self, off):
        return struct.unpack_from('<I', self.mem, off)[0]

    def put(self, off, data):
        self.mem[off:off + len(data)] = data

    def toc(self, item, allocated, offset, size, reserved=0):
        base = TOC + 16 * item
        for k, value in enumerate((allocated, offset, size, reserved)):
            self.w32(base + 4 * k, value)

    def alloc(self, item, size):
        size = (size + 7) & ~7
        off = self.next
        self.next += size
        self.toc(item, 1, off, size)
        self.items[item] = (off, size)
        return off

    def header(self, initialized=1):
        for i in range(4):
            self.w32(4 * i, HEX_ID_WORD)                     # proc_comm: not decoded
        for i in range(32):
            self.w32(0x40 + 4 * i, HEX_ID_WORD if i in (0, 31) else 0)
        for i in (4, 6, 7, 8, 9, 10):
            self.w32(0x40 + 4 * i, 0x000B0000)
        self.w32(0xC0, initialized)
        self.w32(0xC4, 0x00100000)
        self.w32(0xC8, 0x00080000)

    def channel(self, n, name, edge, xfer=1, refs=1, fifo=8192, halves=None, info_size=None,
                after_name=b''):
        table = self.items[13][0]
        raw = (name.encode() + b'\0' + after_name)[:20].ljust(20, b'\0')
        self.put(table + 32 * n, raw)
        self.w32(table + 32 * n + 20, n)
        self.w32(table + 32 * n + 24, edge | xfer << 8)
        self.w32(table + 32 * n + 28, refs)
        word_access = edge in (15, 16, 17, 18)
        if fifo:
            off = self.alloc(338 + n, 2 * fifo)
            self.put(off, (b'SECRET' + IMEI_LIKE.encode() + HEX_ID.encode()) * 4)
        halves = halves or [('OPENED', 0, 0), ('OPENED', 0, 0)]
        states = ['CLOSED', 'OPENING', 'OPENED', 'FLUSHING', 'CLOSING', 'RESET', 'RESET_OPENING']
        size = info_size or (88 if word_access else 40)
        off = self.alloc(14 + n, size)
        if info_size:                                       # some other layout: fill with plants
            self.put(off, (IMEI_LIKE.encode() + b'SECRET') * (size // 21))
            return
        for k, (state, head, tail) in enumerate(halves):
            if word_access:
                base = off + 44 * k
                self.w32(base, states.index(state))
                self.w32(base + 4, 1)
                self.w32(base + 8, 1)
                self.w32(base + 36, tail)
                self.w32(base + 40, head)
            else:
                base = off + 20 * k
                self.w32(base, states.index(state))
                self.w32(base + 4, 0x00000101)              # DSR and CTS
                self.w32(base + 8, 0)
                self.w32(base + 12, tail)
                self.w32(base + 16, head)

    def smsm(self, words, hosts=3, entries=8):
        off = self.alloc(419, 16)
        self.w32(off, hosts)
        self.w32(off + 4, entries)
        off = self.alloc(85, 4 * entries)
        for i, value in enumerate(words):
            self.w32(off + 4 * i, value)

    def text_item(self, item, text, size=None):
        data = text.encode() if isinstance(text, str) else text
        off = self.alloc(item, size or max(len(data) + 1, 8))
        self.put(off, data)

    def log(self, idx_item, events_item, entries, index, newest):
        off = self.alloc(idx_item, 4)
        self.w32(off, index)
        events = self.alloc(events_item, 20 * entries)
        for e in range(entries):                            # data words of every entry: plants
            self.w32(events + 20 * e + 8, HEX_ID_WORD)
            self.put(events + 20 * e + 12, IMEI_LIKE.encode()[:8])
        for k, (proc, event, tick) in enumerate(newest, 1):
            e = (index - k) % entries
            self.w32(events + 20 * e, ['modem', 'lpass', 'apps', 'wcnss'].index(proc) << 30 | event)
            self.w32(events + 20 * e + 4, tick)

    def set_half(self, n, k, head=None, tail=None, state=None):
        off, size = self.items[14 + n]
        base = off + (44 if size == 88 else 20) * k
        states = ['CLOSED', 'OPENING', 'OPENED', 'FLUSHING', 'CLOSING', 'RESET', 'RESET_OPENING']
        if state is not None:
            self.w32(base, states.index(state))
        if tail is not None:
            self.w32(base + (36 if size == 88 else 12), tail)
        if head is not None:
            self.w32(base + (40 if size == 88 else 16), head)

    def modem_sends(self, n, data, tail):
        """Puts data into the modem-to-applications half of channel n's FIFO from byte tail on
        (wrapping) and sets the modem half's read index to tail and write index after the data,
        as if the modem had written it and nobody had read it."""
        off, size = self.items[338 + n]
        fifo = size // 2
        for k, byte in enumerate(data):
            self.mem[off + fifo + (tail + k) % fifo] = byte
        self.set_half(n, 1, head=(tail + len(data)) % fifo, tail=tail)

    def word(self, addr):
        if SMEM_BASE <= addr < SMEM_BASE + SMEM_SIZE:
            return self.r32(addr - SMEM_BASE)
        return self.regs.get(addr)

    def save(self, folder):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'smem.bin'), 'wb') as handle:
            handle.write(self.mem)
        with open(os.path.join(folder, 'regs.json'), 'w') as handle:
            json.dump({'%08x' % a: v for a, v in self.regs.items()}, handle)

    def dump_lines(self, platform='linux', uptime='12.50', headers=False):
        """Every word of the image as decoder input, as if everything had been read."""
        yield 'MODEMPROBE begin version=1 platform=%s reader=devmem uptime=%s locks=1 headers=%d' % (
            platform, uptime, 1 if headers else 0)
        for off in range(0, SMEM_SIZE, 32):
            words = struct.unpack_from('<8I', self.mem, off)
            yield 'MODEMPROBE w %08x %s' % (SMEM_BASE + off, ' '.join('%08x' % w for w in words))
        for addr, value in sorted(list(self.regs.items()) + list(self.extra.items())):
            yield 'MODEMPROBE w %08x %08x' % (addr, value)
        yield 'MODEMPROBE end rc=0'


def standard(modem_word=0x00000129, mss_reset=0, locks=None):
    """A healthy phone: modem and audio DSP running, channels open, logs in use."""
    img = Image()
    img.header()
    img.alloc(13, 2048)
    img.channel(0, 'DS', 0, halves=[('OPENED', 120, 120), ('OPENED', 300, 40)])
    img.channel(1, 'DIAG', 0, xfer=2, halves=[('OPENED', 10, 10), ('OPENED', 20, 20)])
    img.channel(2, 'DATA5_CNTL', 0, xfer=2, fifo=1024, halves=[('OPENED', 5, 5), ('OPENED', 700, 600)])
    img.channel(3, 'IPCRTR', 0, xfer=2)
    img.channel(4, 'apr_audio_svc', 1, xfer=2)
    img.channel(5, IMEI_LIKE[:15], 0)                       # identifier in the name field
    img.channel(6, HEX_ID.upper(), 0)
    img.channel(7, 'LOOPBACK', 0, after_name=IMEI_LIKE.encode())
    img.channel(8, 'rpm_requests', 15, xfer=2, fifo=1024)
    img.channel(9, 'GPSNMEA', 0, info_size=16424)           # not the v2 header: never read
    img.channel(10, 'DATA40', 0, fifo=0)                    # no FIFO item: never read
    img.channel(11, 'DATA12_CNTL', 10, xfer=2)              # apps - modem firmware core
    img.smsm([0x00000129, modem_word, 0x00000109, 0, 0, 0, 0, 0])
    img.text_item(421, 'mcpm_utils.c:417:SECRET ' + IMEI_LIKE, size=88)
    img.text_item(423, IMEI_LIKE + ' SECRET', size=88)
    img.text_item(6, 'SECRET ' + DECIMAL_ID, size=200)
    img.text_item(408, b'', size=64)
    img.log(78, 79, 2000, 5, [('modem', 0x00080004, 0x00112233), ('apps', 0x00010001, 0x00112200),
                              ('lpass', 0x00080005, 0x00112100), ('modem', 0x00080006, 0x00112000)])
    img.log(405, 407, 2000, 0, [('modem', 0x00080007, 0x00220000), ('modem', 0x00080001, 0x0021ff00),
                                ('lpass', 0x00080002, 0x0021fe00), ('modem', 0x00080003, 0x0021fd00)])
    for item in (134, 135, 136, 137, 402, 416):             # unknown items: never read
        img.text_item(item, 'SECRET ' + IMEI_LIKE + ' ' + HEX_ID, size=64)
    img.regs.update({0x00902040: 0x10, 0x00902044: 0x10, 0x00902340: 0x10, 0x00902C00: 0x10,
                     0x00902C60: 0x10, 0x00902C64: mss_reset, 0x00902C70: 0x10,
                     0x02000108: 0, 0x02000208: 1 << 5, 0x02000C10: 0x2AA0})
    for n, value in enumerate(locks or [0] * 8):
        img.regs[0x01200604 + 4 * n] = value
    img.extra.update({0x2A03F000: HEX_ID_WORD, 0x00902C68: HEX_ID_WORD, 0x01200600: HEX_ID_WORD})
    return img


def smd_packet(payload):
    """smd.c packet: a 20-byte header (length, four zero words) and the payload."""
    return struct.pack('<5I', len(payload), 0, 0, 0, 0) + payload


def qmux(service, client, flags, txn, message, tlvs):
    """A QMUX message (libqmi's framing): interface type 1, length, control flags, service,
    client, then the service message header and the TLVs."""
    if service == 0:
        sdu = struct.pack('<BBHH', flags, txn & 0xFF, message, len(tlvs)) + tlvs
    else:
        sdu = struct.pack('<BHHH', flags, txn, message, len(tlvs)) + tlvs
    body = struct.pack('<BBB', 0x80, service, client) + sdu
    return struct.pack('<BH', 1, len(body) + 2) + body


def router_v1(kind, payload, src_node=0, dst_node=1, src_port=HEX_ID_WORD, dst_port=HEX_ID_WORD):
    """An IPC router version 1 message (ipc_router.h struct rr_header_v1)."""
    return struct.pack('<8I', 1, kind, src_node, src_port, 0, len(payload), dst_node, dst_port) + payload


def router_v2(kind, payload, src_node=0, dst_node=1):
    """An IPC router version 2 message (struct rr_header_v2); the ports carry planted halves."""
    return struct.pack('<BBHIHHHH', 3, kind, 0, len(payload), src_node, HEX_ID_WORD >> 16, dst_node,
                       HEX_ID_WORD & 0xFFFF) + payload


def qmi(flags, txn, message, tlvs):
    """A QMI message as carried in an IPC router DATA message (qmi_encdec.h struct qmi_header)."""
    return struct.pack('<BHHH', flags, txn, message, len(tlvs)) + tlvs


def talking(**kwargs):
    """The standard image with unread messages from the modem: QMUX packets in DATA5_CNTL that
    wrap around the end of its FIFO, IPC router packets in IPCRTR, AT text in DS, a packet of
    an unknown framing in DATA12_CNTL. Every payload carries planted identifiers."""
    img = standard(**kwargs)
    secret = (b'SECRET' + IMEI_LIKE.encode() + HEX_ID.encode())
    tlv = struct.pack('<BH', 0x10, len(secret)) + secret
    data = (smd_packet(qmux(3, 2, 0x04, 0, 0x0024, tlv * 2))
            + smd_packet(qmux(0, 1, 0x01, 7, 0x0022, tlv))
            + smd_packet(qmux(5, 3, 0x02, 9, 0x0001, tlv)))
    img.modem_sends(2, data, tail=1000)                 # FIFO of 1024 bytes: wraps
    data = (smd_packet(router_v1(4, struct.pack('<5I', 4, 0x0E, 0x0101, 0, HEX_ID_WORD)))
            + smd_packet(router_v1(1, qmi(0x04, 3, 0x0021, tlv)))
            + smd_packet(router_v2(1, qmi(0x02, 4, 0x0020, tlv)))
            + smd_packet(router_v1(2, struct.pack('<3I', 2, HEX_ID_WORD, 0)))
            + smd_packet(router_v1(1, qmi(0x04, 5, 0x0022, tlv))))       # beyond the packet limit
    img.modem_sends(3, data, tail=8)
    text = b'\r\n+CREG: 2,1\r\n\r\nOK\r\n+CGSN: ' + IMEI_LIKE.encode() + b'\r\nSECRET\r\n'
    img.modem_sends(0, text, tail=8100)                 # FIFO of 8192 bytes: wraps
    img.modem_sends(11, smd_packet(b'SECRET' + IMEI_LIKE.encode() + HEX_ID.encode() * 3), tail=40)
    return img
