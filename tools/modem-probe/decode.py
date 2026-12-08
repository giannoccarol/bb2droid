#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Decodes the output of modem-probe.sh and compares snapshots.

    <modem-probe.sh output> | python3 -I tools/modem-probe/decode.py [--label NAME] [-o FILE.json]
    python3 -I tools/modem-probe/decode.py compare [--baseline FILE.json] FILE.json [FILE.json ...]
    python3 -I tools/modem-probe/decode.py inventory [-o FILE.json] FILE.json [FILE.json ...]

The first form reads one or more snapshots (MODEMPROBE begin ... end) from standard input and
prints each one as a table as soon as its end line arrives. With -o it also keeps the decoded
snapshots in FILE.json, rewritten after each one. The second form reads such files and prints a
verdict: is the modem alive, crashed, stopped or silent after the handoff. The third form reads
such files (BB10 snapshots first, then those after the handoff) and prints an inventory of all
shared-memory channels, on every edge: what each one is for, which side used it when, which ones QNX left open,
and what message framing the modem's unread packets have (docs/hardware/telephony.md).

What is printed is an allow-list of structure fields of the msm-3.4 kernel (file names below are
in arch/arm/mach-msm of that tree), and nothing else:
  - SMEM: the version words of the processors (smd_private.h VERSION_*) and the heap info;
    allocation-table entries (allocated, offset, size) of the items this tool knows
  - SMSM: sizes, and the state word of each processor with its bits named (msm_smsm.h)
  - SMD channel table: channel number, name if it is on the list of channel names used by the
    kernel's own drivers, edge, transfer type, reference count; both half-channel headers:
    state, flags, FIFO indexes, FIFO size and the bytes waiting in each direction (smd.c)
  - error items: whether the error message and crash log are empty; whether the subsystem
    failure reasons are empty, and of a reason only a leading "<file>.<c|h|...>:<line>"
  - smem log (smem_log.c): index, number of entries, and of the newest four entries the
    processor, the event number and the time tick; never the data words
  - only for a snapshot taken with --headers: of the bytes the modem wrote into an applications-
    modem channel and nobody read, the framing of the first four packets (SMD packet length;
    QMUX interface type, service, client, message type and identifier; IPC router version,
    message type, node numbers, QMI message type and identifier, the service and instance of a
    server announcement), and of a stream channel only whether the bytes are text and which AT
    result codes from a fixed list start its lines. Never a payload, a port number or free text
  - the modem's clock and reset words in the clock controller (pil-q6v4.c, devices-8960.c), the
    modem's interrupt lines in the interrupt distributor (irqs-8960.h), the SFPB mutex owners
    (remote_spinlock.c)
Words outside SMEM and the listed registers are dropped as they are read; of the SMEM words only
the fields above are decoded, and nothing else is printed or written. Channel names that are not
on the list, text after a failure reason's source location, and the contents of the error items
are never printed. Numbers are checked against their range before they are shown. Before
anything is printed or written, the text is searched for runs of nine or more decimal digits
(the shape of an IMEI, a serial or a phone number); if one is found the program stops instead.
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time

SMEM_BASE = 0x80000000
SMEM_SIZE = 0x200000
VERSION_OFFSET = 0x40            # struct smem_shared: proc_comm[4] (0x40 bytes), version[32]
HEAP_OFFSET = 0xC0               # heap_info: initialized, free_offset, heap_remaining, reserved
TOC_OFFSET = 0xD0                # heap_toc[]: allocated, offset, size, reserved (aux base)
SMEM_VERSION = 0x000B            # smd.c SMEM_VERSION, upper half of the version words

# Item numbers of the msm_smsm.h enum (SMEM_NUM_SMD_STREAM_CHANNELS = 64).
DIAG_ERR_MESSAGE = 6
CHANNEL_ALLOC_TBL = 13
SMD_BASE_ID = 14
SMEM_LOG_IDX = 78
SMEM_LOG_EVENTS = 79
SMSM_SHARED_STATE = 85
SMD_FIFO_BASE_ID = 338
SMEM_LOG_POWER_IDX = 405
SMEM_LOG_POWER_EVENTS = 407
ERR_CRASH_LOG = 408
SMSM_SIZE_INFO = 419
SSR_REASON_MSS0 = 421
SSR_REASON_LPASS0 = 423
CHANNELS = 64
NAMED_ITEMS = {
    DIAG_ERR_MESSAGE: 'diag_err_message', CHANNEL_ALLOC_TBL: 'channel_alloc_tbl',
    SMEM_LOG_IDX: 'smem_log_idx', SMEM_LOG_EVENTS: 'smem_log_events',
    SMSM_SHARED_STATE: 'smsm_shared_state', SMEM_LOG_POWER_IDX: 'smem_log_power_idx',
    SMEM_LOG_POWER_EVENTS: 'smem_log_power_events', ERR_CRASH_LOG: 'err_crash_log',
    SMSM_SIZE_INFO: 'smsm_size_info', SSR_REASON_MSS0: 'ssr_reason_mss0',
    SSR_REASON_LPASS0: 'ssr_reason_lpass0',
}
VERSION_NAMES = {4: 'qdsp6', 6: 'apps_sbl', 7: 'modem_sbl', 8: 'apps', 9: 'modem', 10: 'dsps'}

# smd.c edge_to_pids[] (local, remote) in the order of msm_smd.h. "lpass" is SMD_Q6, the audio
# DSP of the MSM8960; "modem-fw" is SMD_MODEM_Q6_FW, the modem's firmware core.
EDGES = [
    ('apps', 'modem'), ('apps', 'lpass'), ('modem', 'lpass'), ('apps', 'dsps'),
    ('modem', 'dsps'), ('lpass', 'dsps'), ('apps', 'wcnss'), ('modem', 'wcnss'),
    ('lpass', 'wcnss'), ('dsps', 'wcnss'), ('apps', 'modem-fw'), ('modem', 'modem-fw'),
    ('lpass', 'modem-fw'), ('dsps', 'modem-fw'), ('wcnss', 'modem-fw'), ('apps', 'rpm'),
    ('modem', 'rpm'), ('lpass', 'rpm'), ('wcnss', 'rpm'),
]
WORD_ACCESS_EDGES = {15, 16, 17, 18}            # smd_private.c is_word_access_ch()
MODEM_SIDES = {'modem', 'modem-fw'}
XFER = {0: 'unset', 1: 'stream', 2: 'packet'}
SMD_STATES = ['CLOSED', 'OPENING', 'OPENED', 'FLUSHING', 'CLOSING', 'RESET', 'RESET_OPENING']

# Channel names opened by the drivers of the msm-3.4 tree (smd_pkt.c, smd_tty.c, smd_nmea.c,
# ipc_router_smd_xprt.c, sysmon.c, qdsp6v2/apr_tal.c, diagfwd*.c, smd_rpcrouter.c, wcnss,
# rpm-smd.c). Others are not printed: the name field is free text in shared memory.
CHANNEL_NAMES = frozenset([
    'DS', 'DIAG', 'DIAG_2', 'DIAG_CNTL', 'GPSNMEA', 'LOOPBACK', 'local_loopback', 'MBALBRIDGE',
    'IPCRTR', 'RPCRPY_CNTL', 'RPCCALL', 'RPCCALL_QDSP', 'sys_mon', 'apr_audio_svc',
    'apr_voice_svc', 'apr_apps2', 'SENSOR', 'CONTROL', 'DAL00', 'APPS_FM', 'APPS_RIVA_CTRL',
    'APPS_RIVA_DATA', 'APPS_RIVA_BT_ACL', 'APPS_RIVA_BT_CMD', 'APPS_RIVA_ANT_CMD',
    'APPS_RIVA_ANT_DATA', 'WCNSS_CTRL', 'WLAN_CTRL', 'rpm_requests', 'CXM_QMI_PORT_8064',
])
DATA_CHANNEL = re.compile(r'DATA(?:[0-9]|[1-3][0-9]|40)(?:_CNTL)?')

# What a channel of that name is for in the msm-3.4 tree (the driver that opens it). A name says
# what the channel is on a Qualcomm Linux system; on this phone BB10 opened the channels, so a
# role is a hint, not a proof.
ROLES = [
    # BB10 opens DATA5_CNTL-DATA9_CNTL and DATA12_CNTL-DATA16_CNTL as QMUX links (upstream ce4a40c).
    (re.compile(r'DATA[0-9]+_CNTL'), 'qmi-control', 'QMI control link: QMUX over SMD (smd_pkt.c /dev/smdcntlN)'),
    (re.compile(r'DATA(?:1|11|21)'), 'tty', 'serial-style data port (smd_tty.c)'),
    (re.compile(r'DATA[0-9]+'), 'data', 'packet data over SMD (msm_rmnet.c rmnet)'),
    (re.compile(r'DS'), 'at', 'AT command and data service port (smd_tty.c /dev/smd0)'),
    (re.compile(r'IPCRTR'), 'ipc-router', 'IPC router link: QMI services over IPC router (ipc_router_smd_xprt.c)'),
    (re.compile(r'RPCRPY_CNTL|RPCCALL(?:_QDSP)?|DAL00'), 'rpc', 'ONC RPC or DAL router of older Qualcomm stacks'),
    (re.compile(r'DIAG(?:_2|_CNTL)?'), 'diag', 'diagnostics; can read and write NV items: never to be used'),
    (re.compile(r'GPSNMEA'), 'gps', 'GPS NMEA sentences (smd_nmea.c)'),
    (re.compile(r'sys_mon'), 'sysmon', 'subsystem monitor: shutdown and restart notices (sysmon.c)'),
    (re.compile(r'apr_audio_svc|apr_apps2'), 'audio', 'APR to the audio DSP (qdsp6v2)'),
    (re.compile(r'apr_voice_svc'), 'voice', 'APR voice services (qdsp6v2)'),
    (re.compile(r'rpm_requests'), 'rpm', 'RPM requests (rpm-smd.c)'),
    (re.compile(r'LOOPBACK|local_loopback'), 'loopback', 'loopback test'),
    (re.compile(r'CXM_QMI_PORT_8064'), 'coex', 'coexistence QMI port'),
    (re.compile(r'APPS_.*|WCNSS_CTRL|WLAN_CTRL'), 'wcnss', 'WCNSS link (the Classic has no WCNSS radio)'),
    (re.compile(r'SENSOR'), 'sensors', 'sensors DSP'),
    (re.compile(r'MBALBRIDGE|CONTROL'), 'other', 'other'),
]
PEEK_EDGES = {0, 10}                     # apps-modem and apps-modem firmware core
PEEK_PACKETS = 4                         # packets walked per channel
PEEK_WINDOW = 80                         # bytes read at the start of each packet
PEEK_STREAM = 64                         # bytes read of a stream channel
PEEK_CHANNELS = 16                       # channels walked per snapshot
SMD_HEADER = 20                          # smd.c SMD_HEADER_SIZE: length word and four zero words
# Service numbers of QMI (libqmi's qmi-enums.h, QmiService), the same in QMUX and IPC router.
QMI_SERVICES = {
    0x00: 'CTL', 0x01: 'WDS', 0x02: 'DMS', 0x03: 'NAS', 0x04: 'QOS', 0x05: 'WMS', 0x06: 'PDS',
    0x07: 'AUTH', 0x08: 'AT', 0x09: 'VOICE', 0x0A: 'CAT2', 0x0B: 'UIM', 0x0C: 'PBM', 0x0D: 'QCHAT',
    0x0E: 'RMTFS', 0x0F: 'TEST', 0x10: 'LOC', 0x11: 'SAR', 0x12: 'IMS', 0x13: 'ADC', 0x14: 'CSD',
    0x15: 'MFS', 0x16: 'TIME', 0x17: 'TS', 0x18: 'TMD', 0x19: 'SAP', 0x1A: 'WDA', 0x1B: 'TSYNC',
    0x1C: 'RFSA', 0x1D: 'CSVT', 0x1E: 'QCMAP', 0x1F: 'IMSP', 0x20: 'IMSVT', 0x21: 'IMSA',
    0x22: 'COEX', 0x24: 'PDC', 0x26: 'STX', 0x27: 'BIT', 0x28: 'IMSRTP', 0x29: 'RFRPE', 0x2A: 'DSD',
    0x2B: 'SSCTL', 0xE0: 'CAT', 0xE1: 'RMS', 0xE2: 'OMA',
}
ROUTER_TYPES = {1: 'DATA', 2: 'HELLO', 3: 'BYE', 4: 'NEW_SERVER', 5: 'REMOVE_SERVER',
                6: 'REMOVE_CLIENT', 7: 'RESUME_TX', 8: 'EXIT', 9: 'PING'}   # ipc_router.h
QMI_TYPES = {0: 'request', 2: 'response', 4: 'indication'}
QMI_CTL_TYPES = {0: 'request', 1: 'response', 2: 'indication'}
# AT result codes and unsolicited result codes whose name alone is shown (3GPP TS 27.007, V.250).
AT_TOKENS = frozenset(['OK', 'ERROR', 'RING', 'NO CARRIER', 'BUSY', 'NO ANSWER', 'CONNECT',
                       'NO DIALTONE', '+CREG', '+CGREG', '+CEREG', '+CMTI', '+CMT', '+CDS',
                       '+CLIP', '+CRING', '+CME ERROR', '+CMS ERROR', '+CSQ', '+COPS', '+CPIN',
                       '+CUSD', '+CCWA', '+CGEV', '+CIEV'])

# msm_smsm.h, N-way SMSM (CONFIG_MSM_N_WAY_SMSM): entry index -> owner.
SMSM_ENTRIES = ['apps', 'modem', 'lpass', 'wcnss', 'dsps', 'q6_dem', 'power_master_dem',
                'time_master_dem']
SMSM_BITS = [
    (0x00000001, 'INIT'), (0x00000002, 'OSENTERED'), (0x00000004, 'SMDWAIT'),
    (0x00000008, 'SMDINIT'), (0x00000010, 'RPCWAIT'), (0x00000020, 'RPCINIT'),
    (0x00000040, 'RESET'), (0x00000080, 'RSA'), (0x00000100, 'RUN'), (0x00000200, 'PWRC'),
    (0x00000400, 'TIMEWAIT'), (0x00000800, 'TIMEINIT'), (0x00001000, 'PROC_AWAKE'),
    (0x00002000, 'WFPI'), (0x00004000, 'SLEEP'), (0x00008000, 'SLEEPEXIT'),
    (0x00010000, 'OEMSBL_RELEASE'), (0x00020000, 'APPS_REBOOT'),
    (0x00040000, 'SYSTEM_POWER_DOWN'), (0x00080000, 'SYSTEM_REBOOT'),
    (0x00100000, 'SYSTEM_DOWNLOAD'), (0x00200000, 'PWRC_SUSPEND'),
    (0x00400000, 'APPS_SHUTDOWN'), (0x00800000, 'SMD_LOOPBACK'), (0x01000000, 'RUN_QUIET'),
    (0x02000000, 'MODEM_WAIT'), (0x04000000, 'MODEM_BREAK'), (0x08000000, 'MODEM_CONTINUE'),
    (0x20000000, 'SYSTEM_REBOOT_USR'), (0x40000000, 'SYSTEM_PWRDWN_USR'),
    (0x80000000, 'UNKNOWN'),
]
SMSM_RESET = 0x40
LOG_PROCS = ['modem', 'lpass', 'apps', 'wcnss']     # smem_log.h SMEM_LOG_PROC_ID_*, bits 31:30

# Clock controller (MSM8960_CLK_CTL_PHYS 0x00900000): the modem's clocks and reset.
MSS_REGISTERS = [
    (0x00902040, 'SFAB_MSS_Q6_SW_ACLK_CTL', 'clock'), (0x00902044, 'SFAB_MSS_Q6_FW_ACLK_CTL', 'clock'),
    (0x00902340, 'SFAB_MSS_M_ACLK_CTL', 'clock'), (0x00902C00, 'SFAB_MSS_S_HCLK_CTL', 'clock'),
    (0x00902C60, 'MSS_SLP_CLK_CTL', 'clock'), (0x00902C64, 'MSS_RESET', 'reset'),
    (0x00902C70, 'MSS_S_HCLK_CTL', 'clock'),
]
CLOCK_ENABLE = 0x10                                  # branch enable, as pil-q6v4.c writes it
GIC_ISENABLER2, GIC_ISPENDR2, GIC_ICFGR4 = 0x02000108, 0x02000208, 0x02000C10
GIC_LINES = [(67, 'modem firmware watchdog (SPI 35)'), (68, 'modem software watchdog (SPI 36)'),
             (69, 'modem SMD interrupt (SPI 37)'), (70, 'modem SMSM interrupt (SPI 38)')]
SFPB_FIRST = 0x01200604                              # lock n at SFPB_FIRST + 4 n, n = 0..7
SFPB_LOCK_NAMES = {2: 'smem log', 3: 'smem allocation', 5: 'static smem log'}
SPINLOCK_PID_APPS = 1

ALLOWED_REGISTERS = {a for a, _, _ in MSS_REGISTERS} | {GIC_ISENABLER2, GIC_ISPENDR2, GIC_ICFGR4} \
    | {SFPB_FIRST + 4 * n for n in range(8)}
META_KEYS = {'version', 'platform', 'reader', 'uptime', 'locks', 'headers'}
LONG_DIGITS = re.compile(r'[0-9]{9,}')
SOURCE = re.compile(r'\s*([A-Za-z_][A-Za-z0-9_]{0,39}\.(?:c|cc|cpp|h|s|S)):([0-9]{1,6})(?=$|[:\s])')


class Snapshot:
    def __init__(self, meta, host_time):
        self.meta = meta
        self.host_time = host_time
        self.words = {}
        self.failed = 0
        self.notes = 0
        self.dropped = 0
        self.complete = False
        self.rc = None


def accepted(addr):
    if addr % 4:
        return False
    return SMEM_BASE <= addr < SMEM_BASE + SMEM_SIZE or addr in ALLOWED_REGISTERS


def hexword(text):
    if not re.fullmatch(r'[0-9a-fA-F]{1,8}', text or ''):
        return None
    return int(text, 16)


def parse_meta(fields):
    meta = {}
    for field in fields:
        key, _, value = field.partition('=')
        if key not in META_KEYS:
            continue
        if key == 'platform' and value in ('bb10', 'linux'):
            meta[key] = value
        elif key == 'reader' and value in ('physmem-read', 'devmem'):
            meta[key] = value
        elif key == 'uptime' and re.fullmatch(r'[0-9]{1,7}(\.[0-9]{1,2})?', value):
            meta[key] = float(value)
        elif key in ('version', 'locks', 'headers') and re.fullmatch(r'[0-9]{1,2}', value):
            meta[key] = int(value)
    return meta


def parse(lines, clock=time.time):
    """Yields a Snapshot for every begin line, when its end line (or the input's end) arrives."""
    snap = None
    for raw in lines:
        parts = raw.strip().split()
        if len(parts) < 2 or parts[0] != 'MODEMPROBE':
            continue
        kind = parts[1]
        if kind == 'begin':
            if snap is not None:
                yield snap
            snap = Snapshot(parse_meta(parts[2:]), time.strftime('%Y-%m-%dT%H:%M:%S',
                                                                 time.localtime(clock())))
        elif snap is None:
            continue
        elif kind == 'w' and len(parts) >= 4:
            addr = hexword(parts[2])
            if addr is None:
                snap.dropped += 1
                continue
            for index, text in enumerate(parts[3:]):
                value = hexword(text)
                at = addr + 4 * index
                if value is None or not accepted(at):
                    snap.dropped += 1
                else:
                    snap.words[at] = value
        elif kind == 'fail':
            snap.failed += 1
        elif kind == 'note':
            snap.notes += 1
        elif kind == 'end':
            snap.complete = True
            match = re.fullmatch(r'rc=([0-9]{1,3})', parts[2]) if len(parts) > 2 else None
            snap.rc = int(match.group(1)) if match else None
            yield snap
            snap = None
    if snap is not None:
        yield snap


# ---------- decoding ----------

class View:
    def __init__(self, snap):
        self.words = snap.words

    def smem(self, offset):
        return self.words.get(SMEM_BASE + offset)

    def smem_words(self, offset, count):
        values = [self.smem(offset + 4 * i) for i in range(count)]
        return None if None in values else values

    def toc(self, item):
        """(allocated, offset, size) of a sane entry in the main area, or None."""
        entry = self.smem_words(TOC_OFFSET + 16 * item, 4)
        if entry is None:
            return None
        allocated, offset, size, reserved = entry
        if allocated not in (0, 1) or reserved & 0xFFFFFFFC:
            return None
        if allocated == 0:
            return (0, 0, 0)
        if offset % 4 or size == 0 or offset + size > SMEM_SIZE:
            return None
        return (1, offset, size)

    def item(self, item):
        entry = self.toc(item)
        return entry if entry and entry[0] == 1 else None


def as_hex(value):
    return None if value is None else '0x%08x' % value


def decode_header(view):
    versions = view.smem_words(VERSION_OFFSET, 32)
    heap = view.smem_words(HEAP_OFFSET, 4)
    out = {'layout': 'not read'}
    if versions is not None:
        out['versions'] = {name: as_hex(versions[i]) for i, name in sorted(VERSION_NAMES.items())}
    if heap is not None:
        out['heap'] = {'initialized': heap[0] if heap[0] in (0, 1) else None,
                       'free_offset': as_hex(heap[1]) if heap[1] <= SMEM_SIZE else None,
                       'heap_remaining': as_hex(heap[2]) if heap[2] <= SMEM_SIZE else None}
    if versions is not None and heap is not None:
        known = heap[0] == 1 and SMEM_VERSION in (versions[8] >> 16, versions[9] >> 16)
        out['layout'] = 'recognised' if known else 'not recognised'
    return out


def text_state(view, item):
    """Whether a text item is allocated, and 'empty' or 'set' from its first byte when read."""
    entry = view.item(item)
    if entry is None:
        return {'allocated': False}
    first = view.smem(entry[1])
    if first is None:
        return {'allocated': True, 'size': entry[2]}
    return {'allocated': True, 'size': entry[2], 'state': 'empty' if first & 0xFF == 0 else 'set'}


def failure_reason(view, item):
    entry = view.item(item)
    if entry is None:
        return {'allocated': False}
    count = min(entry[2], 80) // 4
    words = view.smem_words(entry[1], count)
    if not words:
        return {'allocated': True, 'size': entry[2]}
    data = b''.join(w.to_bytes(4, 'little') for w in words).split(b'\0', 1)[0]
    out = {'allocated': True, 'size': entry[2], 'state': 'set' if data else 'empty'}
    if data:
        match = SOURCE.match(data.decode('ascii', 'replace'))
        if match and not re.search(r'[0-9]{4}', match.group(1)):
            out['source'] = '%s:%s' % (match.group(1), match.group(2))
        else:
            out['source'] = None
    return out


def decode_smsm(view):
    out = {}
    entries = None
    size = view.item(SMSM_SIZE_INFO)
    if size and size[2] >= 8:
        hosts_entries = view.smem_words(size[1], 2)
        if hosts_entries and 1 <= hosts_entries[0] <= 16 and 1 <= hosts_entries[1] <= 32:
            out['hosts'], out['entries'] = hosts_entries
            entries = hosts_entries[1]
    state = view.item(SMSM_SHARED_STATE)
    if state:
        count = min(state[2] // 4, entries or 8, 16)
        states = []
        for index in range(count):
            value = view.smem(state[1] + 4 * index)
            if value is None:
                continue
            states.append({'entry': index,
                           'owner': SMSM_ENTRIES[index] if index < len(SMSM_ENTRIES) else 'entry%d' % index,
                           'value': as_hex(value),
                           'bits': [name for bit, name in SMSM_BITS if value & bit]})
        out['states'] = states
    return out


def decode_half(words, word_access, fifo):
    if word_access:
        state, dsr, cts, cd, ri, fhead, ftail, fstate, fblock, tail, head = words
    else:
        state, b1, b2, tail, head = words
        dsr, cts, cd, ri = (b1 >> s & 0xFF for s in (0, 8, 16, 24))
        fhead, ftail, fstate, fblock = (b2 >> s & 0xFF for s in (0, 8, 16, 24))
    flags = {'DSR': dsr, 'CTS': cts, 'CD': cd, 'RI': ri, 'HEAD': fhead, 'TAIL': ftail,
             'STATE': fstate, 'BLOCKREADINTR': fblock}
    out = {'state': SMD_STATES[state] if state < len(SMD_STATES) else 'invalid',
           'flags': sorted(k for k, v in flags.items() if v == 1),
           'flags_valid': all(v in (0, 1) for v in flags.values())}
    if fifo and head < fifo and tail < fifo:
        out['head'], out['tail'] = head, tail
        out['unread'] = (head - tail) % fifo
    else:
        out['head'] = out['tail'] = out['unread'] = None
    return out


def role_of(name):
    for pattern, key, _ in ROLES:
        if name and pattern.fullmatch(name):
            return key
    return None


def le16(data, at):
    return data[at] | data[at + 1] << 8


def le32(data, at):
    return data[at] | data[at + 1] << 8 | data[at + 2] << 16 | data[at + 3] << 24


def small(value):
    return value if value < 0x10000 else None


def fifo_bytes(view, base, fifo, pos, count):
    """count bytes of the FIFO half at SMEM offset base from byte pos on, wrapping; None when a
    word was not read."""
    out = bytearray()
    for k in range(pos, pos + count):
        word = view.smem(base + (k % fifo) - k % 4)
        if word is None:
            return None
        out.append(word >> 8 * (k % 4) & 0xFF)
    return bytes(out)


def qmi_payload(body, size):
    """The QMI header (qmi_encdec.h struct qmi_header) at the start of an IPC router DATA body."""
    if len(body) < 7:
        return None
    return {'type': QMI_TYPES.get(body[0], 'other'), 'message': '0x%04x' % le16(body, 3),
            'consistent': le16(body, 5) + 7 == size}


def classify_packet(payload, length):
    """The framing of one packet's first bytes. Only framing fields are kept."""
    p = payload
    if len(p) >= 12 and p[0] == 0x01 and le16(p, 1) == length - 1:
        service, client = p[4], p[5]
        if service == 0:
            kind, message, mlen, hdr = QMI_CTL_TYPES.get(p[6] & 0x03, 'other'), le16(p, 8), le16(p, 10), 6
        elif len(p) >= 13:
            kind, message, mlen, hdr = QMI_TYPES.get(p[6] & 0x06, 'other'), le16(p, 9), le16(p, 11), 7
        else:
            return {'format': 'qmux', 'service': service, 'service_name': QMI_SERVICES.get(service)}
        return {'format': 'qmux', 'service': service, 'service_name': QMI_SERVICES.get(service),
                'client': client, 'from_service': bool(p[3] & 0x80), 'type': kind,
                'message': '0x%04x' % message, 'consistent': 6 + hdr + mlen == length}
    out = None
    if len(p) >= 32 and le32(p, 0) == 1 and le32(p, 4) in ROUTER_TYPES:
        kind, size, hdr = le32(p, 4), le32(p, 20), 32
        out = {'format': 'router-v1', 'src_node': small(le32(p, 8)), 'dst_node': small(le32(p, 24))}
    elif len(p) >= 16 and p[0] == 3 and p[1] in ROUTER_TYPES:
        kind, size, hdr = p[1], le32(p, 4), 16
        out = {'format': 'router-v2', 'src_node': le16(p, 8), 'dst_node': le16(p, 12)}
    if out is None:
        return {'format': 'unknown'}
    out['type'] = ROUTER_TYPES[kind]
    out['consistent'] = size + hdr == length
    body = p[hdr:]
    if kind == 1:
        qmi = qmi_payload(body, size)
        if qmi:
            out['qmi'] = qmi
    elif kind in (4, 5) and len(body) >= 12 and le32(body, 0) == kind:
        service = small(le32(body, 4))
        out['service'] = service
        out['service_name'] = QMI_SERVICES.get(service) if service is not None else None
        out['instance'] = small(le32(body, 8))
    return out


def classify_stream(data):
    if not data:
        return {'format': 'empty'}
    if not all(b in (9, 10, 13) or 32 <= b < 127 for b in data):
        return {'format': 'binary'}
    tokens = []
    for line in data.decode('ascii').replace('\r', '\n').split('\n'):
        token = line.split(':', 1)[0].strip()
        if token in AT_TOKENS and token not in tokens:
            tokens.append(token)
    return {'format': 'text', 'at_tokens': tokens}


def peek_channel(view, base, fifo, tail, unread, packet):
    """Walks the bytes the modem wrote and nobody read, as modem-probe.sh plans its reads."""
    out = {'unread': unread, 'kind': 'packet' if packet else 'stream'}
    if not packet:
        data = fifo_bytes(view, base, fifo, tail, min(PEEK_STREAM, unread))
        out.update(classify_stream(data) if data is not None else {'format': 'not read'})
        return out
    packets, pos, stop = [], 0, 'end of the unread bytes'
    while len(packets) < PEEK_PACKETS and pos + SMD_HEADER <= unread:
        start = (tail + pos) % fifo
        window = fifo_bytes(view, base, fifo, start, min(PEEK_WINDOW, unread - pos))
        if window is None:
            stop = 'not read'
            break
        length = le32(window, 0)
        if length < 1 or SMD_HEADER + length > unread - pos:
            stop = 'no packet header here (a reader stopped inside a packet, or another framing)'
            break
        entry = {'length': length, 'smd_header_zero': window[4:SMD_HEADER] == bytes(SMD_HEADER - 4)}
        entry.update(classify_packet(window[SMD_HEADER:SMD_HEADER + length], length))
        packets.append(entry)
        pos += SMD_HEADER + length
    else:
        if len(packets) == PEEK_PACKETS and pos + SMD_HEADER <= unread:
            stop = 'packet limit'
    out['packets'] = packets
    out['stop'] = stop
    return out


def decode_channels(view, headers=False):
    table = view.item(CHANNEL_ALLOC_TBL)
    if table is None:
        return []
    channels = []
    peeked = 0
    for n in range(min(table[2] // 32, CHANNELS)):
        entry = view.smem_words(table[1] + 32 * n, 8)
        if entry is None:
            continue
        raw_name = b''.join(w.to_bytes(4, 'little') for w in entry[:5])
        cid, ctype, refs = entry[5], entry[6], entry[7]
        if raw_name[0] == 0 and refs == 0:
            continue
        edge = ctype & 0xFF
        name = raw_name.split(b'\0', 1)[0].decode('ascii', 'replace')
        listed = name in CHANNEL_NAMES or DATA_CHANNEL.fullmatch(name) is not None
        channel = {'n': n, 'name': name if listed else None,
                   'cid': cid if cid < CHANNELS else None,
                   'edge': '%s-%s' % EDGES[edge] if edge < len(EDGES) else None,
                   'xfer': XFER.get(ctype >> 8 & 0xF, 'unknown'),
                   'refs': refs if refs < 0x10000 else None}
        fifo_entry = view.item(SMD_FIFO_BASE_ID + n)
        fifo = None
        if fifo_entry and fifo_entry[2] & (fifo_entry[2] - 1) == 0:
            fifo = fifo_entry[2] // 2
        channel['fifo'] = fifo
        # Only the two-header layout (smd_shared_v2), which goes with a separate FIFO item, is
        # decoded; the older layout keeps the FIFO data inside the channel item.
        info = view.item(SMD_BASE_ID + n) if fifo_entry else None
        word_access = edge in WORD_ACCESS_EDGES
        half_words = 11 if word_access else 5
        words = view.smem_words(info[1], 2 * half_words) if info and info[2] == 8 * half_words else None
        if words is not None and edge < len(EDGES):
            local, remote = EDGES[edge]
            channel['halves'] = [
                dict(owner=local, **decode_half(words[:half_words], word_access, fifo)),
                dict(owner=remote, **decode_half(words[half_words:], word_access, fifo)),
            ]
            modem = channel['halves'][1]
            xfer = ctype >> 8 & 0xF
            if (headers and edge in PEEK_EDGES and raw_name[0] != 0 and refs != 0 and fifo
                    and fifo_entry[2] >= 128 and modem['head'] is not None and modem['unread']
                    and peeked < PEEK_CHANNELS):
                peeked += 1
                packet = xfer == 2 or (xfer == 0 and (cid == 1 or cid > 4))   # smd.c smd_is_packet()
                channel['peek'] = peek_channel(view, fifo_entry[1] + fifo, fifo, modem['tail'],
                                               modem['unread'], packet)
        channels.append(channel)
    return channels


def decode_log(view, idx_item, events_item):
    idx_entry, events_entry = view.item(idx_item), view.item(events_item)
    if idx_entry is None or events_entry is None or events_entry[2] % 20:
        return None
    index = view.smem(idx_entry[1])
    count = events_entry[2] // 20
    if index is None or index >= count:
        return {'entries': count, 'index': None}
    newest = []
    for k in range(1, min(4, count) + 1):
        e = (index - k) % count
        ident = view.smem(events_entry[1] + 20 * e)
        tick = view.smem(events_entry[1] + 20 * e + 4)
        if ident is None or tick is None or (ident == 0 and tick == 0):
            continue                                   # not read, or never written
        newest.append({'proc': LOG_PROCS[ident >> 30], 'event': as_hex(ident & 0x3FFFFFFF),
                       'tick': as_hex(tick)})
    return {'entries': count, 'index': index, 'newest': newest}


def decode_registers(words):
    mss = []
    for addr, name, kind in MSS_REGISTERS:
        value = words.get(addr)
        if value is None:
            continue
        row = {'register': name, 'value': as_hex(value)}
        if kind == 'clock':
            row['enabled'] = bool(value & CLOCK_ENABLE)
        else:
            row['asserted'] = bool(value & 1)
        mss.append(row)
    gic = []
    enable, pending, config = (words.get(a) for a in (GIC_ISENABLER2, GIC_ISPENDR2, GIC_ICFGR4))
    for irq, name in GIC_LINES:
        bit = irq - 64
        gic.append({'irq': irq, 'line': name,
                    'enabled': None if enable is None else bool(enable >> bit & 1),
                    'pending': None if pending is None else bool(pending >> bit & 1),
                    'edge': None if config is None else bool(config >> (2 * bit + 1) & 1)})
    locks = []
    for n in range(8):
        value = words.get(SFPB_FIRST + 4 * n)
        if value is None:
            continue
        locks.append({'lock': n, 'use': SFPB_LOCK_NAMES.get(n, 'unnamed'),
                      'owner': value if value < 0x100 else None,
                      'held_by_apps': value == SPINLOCK_PID_APPS})
    return mss, gic, locks


def decode(snap, label):
    view = View(snap)
    out = {'label': label, 'host_time': snap.host_time,
           'platform': snap.meta.get('platform'), 'reader': snap.meta.get('reader'),
           'uptime_s': snap.meta.get('uptime'), 'locks_read': snap.meta.get('locks') == 1,
           'complete': snap.complete, 'rc': snap.rc, 'words': len(snap.words),
           'failed_reads': snap.failed, 'notes': snap.notes, 'dropped_words': snap.dropped,
           'headers_read': snap.meta.get('headers') == 1}
    out['smem'] = decode_header(view)
    if out['smem']['layout'] == 'recognised':
        items = {}
        for item, name in sorted(NAMED_ITEMS.items()):
            entry = view.toc(item)
            items[name] = None if entry is None else {'allocated': bool(entry[0]),
                                                      'offset': as_hex(entry[1]), 'size': entry[2]}
        out['items'] = items
        out['smsm'] = decode_smsm(view)
        out['errors'] = {'diag_err_message': text_state(view, DIAG_ERR_MESSAGE),
                         'err_crash_log': text_state(view, ERR_CRASH_LOG),
                         'failure_reason_modem': failure_reason(view, SSR_REASON_MSS0),
                         'failure_reason_lpass': failure_reason(view, SSR_REASON_LPASS0)}
        out['channels'] = decode_channels(view, headers=out['headers_read'])
        out['smem_log'] = {'general': decode_log(view, SMEM_LOG_IDX, SMEM_LOG_EVENTS),
                           'power': decode_log(view, SMEM_LOG_POWER_IDX, SMEM_LOG_POWER_EVENTS)}
    out['mss'], out['gic'], out['sfpb_locks'] = decode_registers(snap.words)
    return out


# ---------- text ----------

def yesno(value):
    return '-' if value is None else ('yes' if value else 'no')


def render(d):
    lines = ['== snapshot %s: %s, uptime %s s, %s; %d words, %d failed reads, %d notes%s'
             % (d['label'], d['platform'] or '?', '-' if d['uptime_s'] is None else d['uptime_s'],
                d['host_time'], d['words'], d['failed_reads'], d['notes'],
                '' if d['complete'] else ', INCOMPLETE (no end line)')]
    smem = d['smem']
    heap = smem.get('heap') or {}
    lines.append('SMEM layout %s; heap initialized=%s free_offset=%s remaining=%s'
                 % (smem['layout'], heap.get('initialized', '-'), heap.get('free_offset', '-'),
                    heap.get('heap_remaining', '-')))
    lines.append('versions %s' % (' '.join('%s=%s' % kv for kv in (smem.get('versions') or {}).items()) or '-'))
    if smem['layout'] == 'recognised':
        smsm = d['smsm']
        lines.append('SMSM hosts=%s entries=%s' % (smsm.get('hosts', '-'), smsm.get('entries', '-')))
        for s in smsm.get('states', []):
            lines.append('  %-17s %s %s' % (s['owner'], s['value'], ' '.join(s['bits']) or '-'))
        errors = d['errors']
        for key in ('diag_err_message', 'err_crash_log'):
            e = errors[key]
            lines.append('%-22s %s' % (key, e.get('state', 'allocated' if e['allocated'] else 'not allocated')))
        for key in ('failure_reason_modem', 'failure_reason_lpass'):
            e = errors[key]
            text = e.get('state', 'allocated' if e['allocated'] else 'not allocated')
            if e.get('state') == 'set':
                text += ', source %s' % (e['source'] or 'not shown')
            lines.append('%-22s %s' % (key, text))
        lines.append('SMD channels (unread = bytes the owner wrote that the other side has not read)')
        lines.append('  %2s %-15s %-15s %-6s %5s  %-28s %-28s' % ('n', 'name', 'edge', 'xfer', 'fifo',
                                                                 'first half: state unread', 'second half: state unread'))
        for c in d['channels']:
            halves = []
            for h in c.get('halves', []):
                halves.append('%s %s %s' % (h['owner'], h['state'],
                                            '-' if h['unread'] is None else h['unread']))
            lines.append('  %2d %-15s %-15s %-6s %5s  %-28s %-28s'
                         % (c['n'], c['name'] or '(not listed)', c['edge'] or '?', c['xfer'],
                            c['fifo'] if c['fifo'] is not None else '-',
                            halves[0] if halves else 'not read', halves[1] if halves else ''))
            if 'peek' in c:
                lines.append('     unread from the modem: %s' % peek_text(c['peek']))
        for key, log in d['smem_log'].items():
            if log is None:
                lines.append('smem log %-8s not available' % key)
                continue
            newest = ', '.join('%s %s tick %s' % (e['proc'], e['event'], e['tick']) for e in log.get('newest', []))
            lines.append('smem log %-8s index %s of %d; newest: %s'
                         % (key, '-' if log['index'] is None else log['index'], log['entries'], newest or '-'))
    for row in d['mss']:
        state = ('enabled' if row['enabled'] else 'off') if 'enabled' in row else \
            ('asserted' if row['asserted'] else 'released')
        lines.append('clock controller %-24s %s %s' % (row['register'], row['value'], state))
    for g in d['gic']:
        lines.append('interrupt %3d %-34s enabled %s pending %s edge %s'
                     % (g['irq'], g['line'], yesno(g['enabled']), yesno(g['pending']), yesno(g['edge'])))
    for lock in d['sfpb_locks']:
        lines.append('SFPB lock %d (%s) owner %s' % (lock['lock'], lock['use'],
                                                      '?' if lock['owner'] is None else lock['owner']))
    return '\n'.join(lines) + '\n'


def packet_text(p):
    if p['format'] == 'qmux':
        text = 'qmux %s(0x%02x)' % (p.get('service_name') or 'service', p['service'])
        if 'message' in p:
            text += ' %s %s client %d%s' % (p['type'], p['message'], p['client'],
                                            '' if p['consistent'] else ' (lengths disagree)')
        return text
    if p['format'].startswith('router'):
        text = '%s %s' % (p['format'], p['type'])
        if 'qmi' in p:
            text += ' qmi %s %s' % (p['qmi']['type'], p['qmi']['message'])
        if 'service' in p:
            text += ' service %s(%s) instance %s' % (p.get('service_name') or '?',
                                                     '-' if p['service'] is None else '0x%x' % p['service'],
                                                     '-' if p['instance'] is None else '0x%x' % p['instance'])
        return text + ('' if p['consistent'] else ' (lengths disagree)')
    return p['format']


def peek_text(peek):
    if peek['kind'] == 'stream':
        text = '%d bytes, stream: %s' % (peek['unread'], peek['format'])
        if peek.get('at_tokens'):
            text += ' (AT result codes: %s)' % ', '.join(peek['at_tokens'])
        return text
    parts = ['%d bytes' % p['length'] + ' ' + packet_text(p) for p in peek['packets']]
    return '%d bytes, %d packet(s): %s; stopped: %s' % (peek['unread'], len(peek['packets']),
                                                        '; '.join(parts) or '-', peek['stop'])


def guarded(text):
    """Stops when the text has the shape of an identifier (long decimal runs) or is not ASCII."""
    if LONG_DIGITS.search(text) or any(ord(ch) > 126 for ch in text):
        sys.stderr.write('decode.py: refusing to print, the output has the shape of an identifier; '
                         'this is a bug in the decoder, please report it without the input\n')
        sys.exit(3)
    return text


def write_json(path, snapshots):
    text = guarded(json.dumps(snapshots, indent=1, sort_keys=True) + '\n')
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.modem-probe-')
    with os.fdopen(fd, 'w') as handle:
        handle.write(text)
    os.replace(tmp, path)


# ---------- comparison ----------

def modem_halves(snapshot):
    """{channel number: (modem half, other half, channel)} for channels on a modem edge."""
    out = {}
    for c in snapshot.get('channels') or []:
        halves = c.get('halves')
        if not halves:
            continue
        for mine, other in ((0, 1), (1, 0)):
            if halves[mine]['owner'] in MODEM_SIDES and halves[other]['owner'] not in MODEM_SIDES:
                out[c['n']] = (halves[mine], halves[other], c)
    return out


def smsm_word(snapshot, owner):
    for s in (snapshot.get('smsm') or {}).get('states', []):
        if s['owner'] == owner:
            return int(s['value'], 16)
    return None


def channel_label(c):
    return 'channel %d (%s)' % (c['n'], c['name'] or 'not listed')


def activity(a, b):
    """What changed between two snapshots: (channel traffic of the modem, other signs of life
    of the modem, changes that do not come from the modem)."""
    traffic, signs, other = [], [], []
    ha, hb = modem_halves(a), modem_halves(b)
    for n in sorted(set(ha) & set(hb)):
        mine_a, other_a, c = ha[n]
        mine_b, other_b, _ = hb[n]
        if mine_a['head'] is not None and mine_b['head'] is not None and mine_a['head'] != mine_b['head']:
            traffic.append('%s: the modem wrote (index %d -> %d)' % (channel_label(c), mine_a['head'], mine_b['head']))
        if other_a['tail'] is not None and other_b['tail'] is not None and other_a['tail'] != other_b['tail']:
            traffic.append('%s: the modem read (index %d -> %d)' % (channel_label(c), other_a['tail'], other_b['tail']))
    wa, wb = smsm_word(a, 'modem'), smsm_word(b, 'modem')
    if wa is not None and wb is not None and wa != wb:
        signs.append('SMSM modem word changed 0x%08x -> 0x%08x' % (wa, wb))
    for key in ('general', 'power'):
        la = (a.get('smem_log') or {}).get(key)
        lb = (b.get('smem_log') or {}).get(key)
        if not la or not lb or la.get('index') is None or lb.get('index') is None:
            continue
        before = {(e['proc'], e['event'], e['tick']) for e in la.get('newest', [])}
        fresh = [e for e in lb.get('newest', []) if (e['proc'], e['event'], e['tick']) not in before]
        if la['index'] != lb['index'] and any(e['proc'] == 'modem' for e in fresh):
            signs.append('smem log %s: new entries from the modem (index %d -> %d)' % (key, la['index'], lb['index']))
        elif la['index'] != lb['index']:
            other.append('smem log %s moved (index %d -> %d), newest entries not from the modem'
                         % (key, la['index'], lb['index']))
    return traffic, signs, other


def crash_markers(snap, reference):
    found = []
    word = smsm_word(snap, 'modem')
    if word is not None and word & SMSM_RESET:
        found.append('SMSM modem word has RESET (0x%08x): the modem reported a fatal error' % word)
    errors = snap.get('errors') or {}
    ref_errors = (reference or {}).get('errors') or {}
    reason = errors.get('failure_reason_modem') or {}
    ref_reason = ref_errors.get('failure_reason_modem') or {}
    if reason.get('state') == 'set' and (ref_reason.get('state') != 'set'
                                         or ref_reason.get('source') != reason.get('source')):
        found.append('modem failure reason written (source %s)' % (reason.get('source') or 'not shown'))
    for key in ('diag_err_message', 'err_crash_log'):
        if (errors.get(key) or {}).get('state') == 'set' and (ref_errors.get(key) or {}).get('state') != 'set':
            found.append('%s became non-empty' % key)
    if snap.get('platform') == 'linux':
        for g in snap.get('gic') or []:
            if g['irq'] in (67, 68) and g['pending']:
                found.append('%s is pending' % g['line'])
    if reference:
        ref = modem_halves(reference)
        for n, (mine, _, c) in sorted(modem_halves(snap).items()):
            if n in ref and ref[n][0]['state'] == 'OPENED' and mine['state'] in ('CLOSED', 'RESET', 'RESET_OPENING'):
                found.append('%s: modem side went from OPENED to %s' % (channel_label(c), mine['state']))
    return found


def stop_markers(snap, reference):
    found = []
    ref = {r['register']: r for r in (reference or {}).get('mss') or []}
    for row in snap.get('mss') or []:
        if row.get('asserted'):
            found.append('%s asserted: the modem is held in reset' % row['register'])
        if row.get('enabled') is False and ref.get(row['register'], {}).get('enabled'):
            found.append('%s turned off (it was on in the reference)' % row['register'])
    return found


def warnings(snap):
    found = []
    for lock in snap.get('sfpb_locks') or []:
        if lock['held_by_apps'] and snap.get('platform') == 'linux':
            found.append('SFPB lock %d (%s) is still held by the application processor: QNX stopped '
                         'while holding it, the modem stalls when it next takes it' % (lock['lock'], lock['use']))
    for n, (mine, _, c) in sorted(modem_halves(snap).items()):
        if mine['unread'] is not None and c['fifo'] and mine['unread'] >= c['fifo'] - 64:
            found.append('%s: the modem-to-AP FIFO is (nearly) full, the modem cannot write more there'
                         % channel_label(c))
    if not snap.get('complete'):
        found.append('snapshot %s is incomplete' % snap['label'])
    if snap.get('smem', {}).get('layout') != 'recognised':
        found.append('snapshot %s: SMEM layout not recognised, nothing decoded' % snap['label'])
    return found


def compare(baseline, run):
    result = {'verdict': None, 'reasons': [], 'warnings': [], 'baseline_heartbeats': []}
    if not run:
        result['verdict'] = 'INCONCLUSIVE'
        result['reasons'].append('no snapshot after the handoff')
        return result
    reference = baseline[-1] if baseline else run[0]
    for a, b in zip(baseline, baseline[1:]):
        traffic, signs, _ = activity(a, b)
        result['baseline_heartbeats'].extend(traffic + signs)
    for snap in run:
        result['warnings'].extend(warnings(snap))
    crashes, stops, traffic, signs, other = [], [], [], [], []
    for snap in run:
        crashes.extend('%s: %s' % (snap['label'], m) for m in crash_markers(snap, reference))
        stops.extend('%s: %s' % (snap['label'], m) for m in stop_markers(snap, reference))
    for a, b in zip(run, run[1:]):
        t, s, o = activity(a, b)
        traffic.extend('%s -> %s: %s' % (a['label'], b['label'], m) for m in t)
        signs.extend('%s -> %s: %s' % (a['label'], b['label'], m) for m in s)
        other.extend('%s -> %s: %s' % (a['label'], b['label'], m) for m in o)
    if crashes:
        result['verdict'], result['reasons'] = 'CRASHED', crashes
    elif stops:
        result['verdict'], result['reasons'] = 'STOPPED', stops
    elif traffic:
        result['verdict'], result['reasons'] = 'ALIVE-ACTIVE', traffic + signs + other
    elif signs:
        result['verdict'], result['reasons'] = 'ALIVE-IDLE', signs + other
    elif len(run) < 2:
        result['verdict'] = 'INCONCLUSIVE'
        result['reasons'].append('no crash or stop marker, but one snapshot cannot show activity')
    elif result['baseline_heartbeats']:
        result['verdict'] = 'SILENT'
        result['reasons'] = ['no crash marker and no activity after the handoff, although BB10 showed: '
                             + '; '.join(result['baseline_heartbeats']),
                             'the modem has probably halted'] + other
    else:
        result['verdict'] = 'INCONCLUSIVE'
        result['reasons'] = ['no crash marker and no activity, and the BB10 snapshots showed no '
                             'heartbeat either: idle and halted look the same here'] + other
    return result


def render_verdict(result):
    lines = ['verdict: %s' % result['verdict']]
    lines += ['  reason: %s' % r for r in result['reasons']]
    lines += ['  warning: %s' % w for w in result['warnings']]
    if result['baseline_heartbeats']:
        lines += ['  on BB10: %s' % h for h in result['baseline_heartbeats']]
    return '\n'.join(lines) + '\n'


# ---------- channel inventory ----------

SEGMENTS = {('bb10', 'bb10'): 'on BB10', ('linux', 'linux'): 'after the handoff',
            ('bb10', 'linux'): 'across the handoff'}
OPEN_STATES = ('OPENING', 'OPENED', 'FLUSHING')


def channel_moves(a, b):
    """[(side, 'wrote' | 'read')] between two decodings of one channel."""
    moves = []
    ha, hb = a.get('halves'), b.get('halves')
    if not ha or not hb:
        return moves
    for k in (0, 1):
        owner, other = hb[k]['owner'], hb[1 - k]['owner']
        if None not in (ha[k]['head'], hb[k]['head']) and ha[k]['head'] != hb[k]['head']:
            moves.append((owner, 'wrote'))
        if None not in (ha[k]['tail'], hb[k]['tail']) and ha[k]['tail'] != hb[k]['tail']:
            moves.append((other, 'read'))
    return moves


def inventory(snapshots):
    rows = {}
    for snap in snapshots:
        for c in snap.get('channels') or []:
            rows.setdefault(c['n'], []).append((snap, c))
    channels, evidence = [], {'qmux': [], 'router': [], 'at_text': [], 'unknown': [], 'services': []}
    left_open = []
    for n in sorted(rows):
        seq = rows[n]
        last = seq[-1][1]
        role = role_of(last['name'])
        entry = {'n': n, 'name': last['name'], 'edge': last['edge'], 'xfer': last['xfer'],
                 'fifo': last['fifo'], 'role': role,
                 'role_text': next((t for _, k, t in ROLES if k == role), 'unknown (name not on the list, or no role)'),
                 'states': [], 'activity': [], 'findings': [], 'peeks': []}
        previous = None
        for snap, c in seq:
            halves = c.get('halves') or []
            state = ' / '.join('%s %s' % (h['owner'], h['state']) for h in halves) or 'not read'
            if state != previous:
                entry['states'].append('%s: %s' % (snap['label'], state))
                previous = state
            if 'peek' in c:
                entry['peeks'].append({'label': snap['label'], 'peek': c['peek']})
        used_on_bb10 = False
        for (sa, ca), (sb, cb) in zip(seq, seq[1:]):
            segment = SEGMENTS.get((sa.get('platform'), sb.get('platform')))
            moves = channel_moves(ca, cb)
            used_on_bb10 = used_on_bb10 or (segment == 'on BB10' and bool(moves))
            for side, what in moves:
                entry['activity'].append('%s -> %s (%s): %s %s' % (sa['label'], sb['label'], segment or 'other',
                                                                   side, what))
        linux = [(s, c) for s, c in seq if s.get('platform') == 'linux' and c.get('halves')]
        if linux and linux[-1][1]['halves'][0]['owner'] == 'apps' and linux[-1][1]['halves'][0]['state'] in OPEN_STATES:
            entry['findings'].append('left %s by QNX: the applications side has had no reader since the handoff'
                                     % linux[-1][1]['halves'][0]['state'])
            left_open.append(n)
        if linux:
            remote = linux[-1][1]['halves'][1]
            first = linux[0][1]['halves'][1]
            if remote['unread'] and first['unread'] is not None and remote['unread'] > first['unread']:
                entry['findings'].append('the %s kept writing after the handoff (%d -> %d bytes unread)'
                                         % (remote['owner'], first['unread'], remote['unread']))
            elif remote['unread']:
                entry['findings'].append('%d bytes from the %s wait unread' % (remote['unread'], remote['owner']))
        if used_on_bb10:
            entry['findings'].append('used on BB10 between the snapshots')
        for p in entry['peeks']:
            peek = p['peek']
            if peek['kind'] == 'stream' and peek['format'] == 'text':
                evidence['at_text'].append(n)
            for pk in peek.get('packets', []):
                if pk['format'] == 'qmux':
                    evidence['qmux'].append(n)
                    evidence['services'].append(pk.get('service_name') or 'service 0x%02x' % pk['service'])
                elif pk['format'].startswith('router'):
                    evidence['router'].append(n)
                    if pk.get('service') is not None:
                        evidence['services'].append(pk.get('service_name') or 'service 0x%x' % pk['service'])
                elif pk['format'] == 'unknown':
                    evidence['unknown'].append(n)
        channels.append(entry)
    evidence = {k: sorted(set(v)) for k, v in evidence.items()}
    summary = []
    if evidence['qmux']:
        summary.append('QMUX framing in channel(s) %s: QMI messages from the modem, with the 0x01 interface '
                       'byte and a QMUX length that matches the SMD packet length'
                       % ', '.join(map(str, evidence['qmux'])))
    if evidence['router']:
        summary.append('IPC router framing in channel(s) %s' % ', '.join(map(str, evidence['router'])))
    if evidence['services']:
        summary.append('QMI services seen: %s' % ', '.join(evidence['services']))
    if evidence['at_text']:
        summary.append('text in stream channel(s) %s (an AT command port answers there)'
                       % ', '.join(map(str, evidence['at_text'])))
    if evidence['unknown']:
        summary.append('packets of a framing this decoder does not know in channel(s) %s '
                       '(a protocol of BlackBerry\'s own, or a reader stopped inside a packet)'
                       % ', '.join(map(str, evidence['unknown'])))
    if not any(evidence[k] for k in ('qmux', 'router', 'at_text', 'unknown')):
        summary.append('no framing evidence: no snapshot with --headers found unread bytes from the modem')
    if left_open:
        summary.append('channel(s) %s left open by QNX on the applications side' % ', '.join(map(str, left_open)))
    roles = sorted({c['role'] for c in channels if c['role']})
    summary.append('roles present by name: %s' % (', '.join(roles) or 'none'))
    return {'snapshots': [s['label'] for s in snapshots], 'channels': channels, 'evidence': evidence,
            'summary': summary}


def render_inventory(inv):
    lines = ['channel inventory over %d snapshot(s): %s' % (len(inv['snapshots']), ', '.join(inv['snapshots']))]
    for c in inv['channels']:
        lines.append('channel %d %s, %s, %s, FIFO %s: %s' % (c['n'], c['name'] or '(name not listed)', c['edge'] or '?',
                                                           c['xfer'], '-' if c['fifo'] is None else c['fifo'],
                                                           c['role_text']))
        lines += ['  state   %s' % s for s in c['states']]
        lines += ['  moved   %s' % a for a in c['activity']] or ['  moved   never between the snapshots']
        lines += ['  finding %s' % f for f in c['findings']]
        lines += ['  unread  %s: %s' % (p['label'], peek_text(p['peek'])) for p in c['peeks']]
    lines.append('summary')
    lines += ['  %s' % s for s in inv['summary']]
    return '\n'.join(lines) + '\n'


def load(path):
    with open(path) as handle:
        data = json.load(handle)
    return data if isinstance(data, list) else [data]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == 'compare':
        ap = argparse.ArgumentParser(prog='decode.py compare')
        ap.add_argument('--baseline', action='append', default=[],
                        help='decoded BB10 snapshots (JSON), oldest first')
        ap.add_argument('files', nargs='+', help='decoded snapshots after the handoff (JSON), oldest first')
        args = ap.parse_args(argv[1:])
        baseline = [s for path in args.baseline for s in load(path)]
        run = [s for path in args.files for s in load(path)]
        result = compare(baseline, run)
        sys.stdout.write(guarded(render_verdict(result)))
        return 0 if result['verdict'] in ('ALIVE-ACTIVE', 'ALIVE-IDLE') else 1
    if argv and argv[0] == 'inventory':
        ap = argparse.ArgumentParser(prog='decode.py inventory')
        ap.add_argument('-o', dest='output', help='also write the inventory to this JSON file')
        ap.add_argument('files', nargs='+', help='decoded snapshots (JSON), BB10 ones first, oldest first')
        args = ap.parse_args(argv[1:])
        inv = inventory([s for path in args.files for s in load(path)])
        sys.stdout.write(guarded(render_inventory(inv)))
        if args.output:
            write_json(args.output, inv)
        return 0
    ap = argparse.ArgumentParser(prog='decode.py')
    ap.add_argument('--label', default='snapshot', help='name for the snapshots (a number is added)')
    ap.add_argument('-o', dest='output', help='write the decoded snapshots to this JSON file')
    args = ap.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z0-9_.+-]{1,40}', args.label):
        ap.error('--label: letters, digits and _.+- only')
    decoded = []
    for snap in parse(sys.stdin):
        uptime = snap.meta.get('uptime')
        label = '%s-%d' % (args.label, len(decoded) + 1)
        if uptime is not None:
            label += '@%ds' % int(uptime)
        d = decode(snap, label)
        decoded.append(d)
        sys.stdout.write(guarded(render(d)))
        sys.stdout.flush()
        if args.output:
            write_json(args.output, decoded)
    if not decoded:
        sys.stderr.write('decode.py: no snapshot in the input (no "MODEMPROBE begin" line)\n')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
