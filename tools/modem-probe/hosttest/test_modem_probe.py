#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of the modem probe: decoder, allow-list, comparison, the phone-side script against
fake readers, and the serial runner against a shell on a pseudo-terminal. No phone, no network.

    python3 -I tools/modem-probe/hosttest/test_modem_probe.py [-v]

The phone-side script runs under ksh as on BB10 (fake physmem-read and PathTrust) and under
dash as on the Linux test shell (fake devmem); a missing shell skips its tests and says so.
Everything is written to out/work/hosttest/ beside modem-probe.sh.
"""

import contextlib
import importlib.util
import io
import json
import os
import pty
import shutil
import subprocess
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
WORK = os.path.join(TOOL, 'out', 'work', 'hosttest')
sys.path.insert(0, TOOL)
sys.path.insert(0, HERE)

import decode  # noqa: E402
import synth   # noqa: E402

KSH = shutil.which('ksh')
DASH = shutil.which('dash')
VOLATILE = {'label', 'host_time', 'words', 'notes', 'dropped_words', 'uptime_s', 'platform',
            'reader', 'locks_read', 'rc', 'complete', 'failed_reads', 'headers_read'}
LISTED_ITEMS = {6, 13, 85, 405, 407, 408, 419, 421, 423} | set(range(13, 80)) | set(range(338, 402))


def decode_lines(lines, label='t'):
    return [decode.decode(s, label) for s in decode.parse(lines)]


def stable(d):
    return {k: v for k, v in d.items() if k not in VOLATILE}


def leaks(text):
    low = text.lower()
    return [p for p in synth.plants() if p.lower() in low]


def output_of(d):
    return decode.render(d) + json.dumps(d, sort_keys=True)


class DecoderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = synth.standard()
        cls.full = decode_lines(cls.img.dump_lines())[0]

    def test_fields(self):
        d = self.full
        self.assertEqual(d['smem']['layout'], 'recognised')
        self.assertEqual(d['smem']['versions']['modem'], '0x000b0000')
        by_n = {c['n']: c for c in d['channels']}
        self.assertEqual(by_n[0]['name'], 'DS')
        self.assertEqual(by_n[0]['edge'], 'apps-modem')
        self.assertEqual(by_n[0]['halves'][1]['owner'], 'modem')
        self.assertEqual(by_n[0]['halves'][1]['unread'], 260)
        self.assertEqual(by_n[0]['halves'][0]['flags'], ['CTS', 'DSR'])
        self.assertEqual(by_n[2]['fifo'], 1024)
        self.assertEqual(by_n[8]['edge'], 'apps-rpm')
        self.assertEqual(by_n[8]['halves'][0]['state'], 'OPENED')
        self.assertEqual(by_n[11]['halves'][1]['owner'], 'modem-fw')
        self.assertNotIn('halves', by_n[9], 'a channel item of another size is not decoded')
        self.assertNotIn('halves', by_n[10], 'a channel without FIFO item is not decoded')
        modem = [s for s in d['smsm']['states'] if s['owner'] == 'modem'][0]
        self.assertEqual(modem['bits'], ['INIT', 'SMDINIT', 'RPCINIT', 'RUN'])
        self.assertEqual(d['errors']['failure_reason_modem'], {'allocated': True, 'size': 88, 'state': 'set',
                                                               'source': 'mcpm_utils.c:417'})
        self.assertEqual(d['errors']['failure_reason_lpass']['source'], None)
        self.assertEqual(d['errors']['err_crash_log']['state'], 'empty')
        self.assertEqual(d['errors']['diag_err_message']['state'], 'set')
        log = d['smem_log']['general']
        self.assertEqual((log['index'], log['entries']), (5, 2000))
        self.assertEqual(log['newest'][0], {'proc': 'modem', 'event': '0x00080004', 'tick': '0x00112233'})
        self.assertEqual(d['smem_log']['power']['newest'][0]['tick'], '0x00220000')
        self.assertEqual([r['register'] for r in d['mss'] if r.get('asserted')], [])
        self.assertEqual([g['irq'] for g in d['gic'] if g['pending']], [69])
        self.assertEqual(len(d['sfpb_locks']), 8)

    def test_names_off_the_list_are_not_printed(self):
        by_n = {c['n']: c for c in self.full['channels']}
        self.assertIsNone(by_n[5]['name'])
        self.assertIsNone(by_n[6]['name'])
        self.assertEqual(by_n[7]['name'], 'LOOPBACK')

    def test_no_planted_value_in_the_output(self):
        text = output_of(self.full)
        self.assertEqual(leaks(text), [])
        self.assertEqual(decode.guarded(text), text)

    def test_words_outside_the_list_are_dropped(self):
        lines = ['MODEMPROBE begin version=1 platform=linux reader=devmem uptime=1 locks=0',
                 'MODEMPROBE w 2a03f000 %08x' % synth.HEX_ID_WORD,
                 'MODEMPROBE w 80200000 %08x' % synth.HEX_ID_WORD,
                 'MODEMPROBE w 80000041 00000001',
                 'MODEMPROBE w zz 00000001', 'MODEMPROBE w 80000040 nothex', 'garbage',
                 'MODEMPROBE end rc=0']
        snap = list(decode.parse(lines))[0]
        self.assertEqual(snap.words, {})
        self.assertEqual(snap.dropped, 5)
        self.assertEqual(leaks(output_of(decode.decode(snap, 't'))), [])

    def test_unrecognised_layout_decodes_nothing(self):
        img = synth.standard()
        img.w32(0xC0, 0)
        d = decode_lines(img.dump_lines())[0]
        self.assertEqual(d['smem']['layout'], 'not recognised')
        self.assertNotIn('channels', d)
        self.assertEqual(leaks(output_of(d)), [])

    def test_insane_toc_entries_are_ignored(self):
        img = synth.standard()
        off, size = img.items[13]
        img.toc(13, 1, 0x1FFFF0, size)                      # past the end of SMEM
        img.toc(85, 1, img.items[85][0], 32, reserved=0x90000000)   # in another area
        d = decode_lines(img.dump_lines())[0]
        self.assertEqual(d['channels'], [])
        self.assertNotIn('states', d['smsm'])
        self.assertIsNone(d['items']['channel_alloc_tbl'])

    def test_guard_stops_on_long_digit_runs(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                decode.guarded('value ' + synth.DECIMAL_ID)

    def test_incomplete_snapshot(self):
        lines = list(self.img.dump_lines())[:-1]
        d = decode_lines(lines)[0]
        self.assertFalse(d['complete'])
        self.assertIn('INCOMPLETE', decode.render(d))

    def test_cli_writes_json(self):
        os.makedirs(WORK, exist_ok=True)
        path = os.path.join(WORK, 'cli.json')
        lines = list(self.img.dump_lines()) * 2
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            old = sys.stdin
            sys.stdin = io.StringIO('\n'.join(lines) + '\n')
            try:
                rc = decode.main(['--label', 'cli', '-o', path])
            finally:
                sys.stdin = old
        self.assertEqual(rc, 0)
        with open(path) as handle:
            data = json.load(handle)
        self.assertEqual([d['label'] for d in data], ['cli-1@12s', 'cli-2@12s'])
        with open(path) as handle:
            self.assertEqual(leaks(out.getvalue() + handle.read()), [])


def variant(**changes):
    """A decoded snapshot of the standard image with changes applied to the image first."""
    img = synth.standard(modem_word=changes.pop('modem_word', 0x129), mss_reset=changes.pop('mss_reset', 0),
                         locks=changes.pop('locks', None))
    for n, k, head in changes.pop('heads', []):
        img.set_half(n, k, head=head)
    for n, k, state in changes.pop('states', []):
        img.set_half(n, k, state=state)
    if 'log_index' in changes:
        off = img.items[78][0]
        index = changes.pop('log_index')
        img.w32(off, index)
        events = img.items[79][0]
        img.w32(events + 20 * ((index - 1) % 2000), changes.pop('log_proc', 0) << 30 | 0x80001)
        img.w32(events + 20 * ((index - 1) % 2000) + 4, 0x00300000 + index)
    platform = changes.pop('platform', 'linux')
    assert not changes, changes
    return decode_lines(img.dump_lines(platform=platform), label=platform)[0]


class CompareTest(unittest.TestCase):
    def verdict(self, baseline, run):
        result = decode.compare(baseline, run)
        text = decode.render_verdict(result)
        self.assertEqual(leaks(text), [])
        return result

    def test_alive_active(self):
        r = self.verdict([variant(platform='bb10')], [variant(), variant(heads=[(0, 1, 400)])])
        self.assertEqual(r['verdict'], 'ALIVE-ACTIVE')

    def test_alive_idle(self):
        r = self.verdict([variant(platform='bb10')], [variant(), variant(log_index=9, log_proc=0)])
        self.assertEqual(r['verdict'], 'ALIVE-IDLE')

    def test_log_moved_by_another_processor_is_not_life(self):
        bb10 = [variant(platform='bb10'), variant(platform='bb10', log_index=7, log_proc=0)]
        r = self.verdict(bb10, [variant(), variant(log_index=9, log_proc=1)])
        self.assertEqual(r['verdict'], 'SILENT')

    def test_crashed(self):
        r = self.verdict([variant(platform='bb10')], [variant(), variant(modem_word=0x169)])
        self.assertEqual(r['verdict'], 'CRASHED')

    def test_channel_reset_is_a_crash(self):
        r = self.verdict([variant(platform='bb10')], [variant(states=[(0, 1, 'RESET')])])
        self.assertEqual(r['verdict'], 'CRASHED')

    def test_stopped(self):
        r = self.verdict([variant(platform='bb10')], [variant(mss_reset=1), variant(mss_reset=1)])
        self.assertEqual(r['verdict'], 'STOPPED')

    def test_silent(self):
        bb10 = [variant(platform='bb10'), variant(platform='bb10', log_index=7, log_proc=0)]
        r = self.verdict(bb10, [variant(), variant()])
        self.assertEqual(r['verdict'], 'SILENT')

    def test_inconclusive(self):
        r = self.verdict([variant(platform='bb10'), variant(platform='bb10')], [variant(), variant()])
        self.assertEqual(r['verdict'], 'INCONCLUSIVE')
        r = self.verdict([], [variant()])
        self.assertEqual(r['verdict'], 'INCONCLUSIVE')

    def test_lock_held_by_apps_is_reported(self):
        r = self.verdict([], [variant(locks=[0, 0, 0, 1, 0, 0, 0, 0]), variant()])
        self.assertTrue(any('SFPB lock 3' in w for w in r['warnings']))


class HeaderTest(unittest.TestCase):
    """--headers: the framing of the packets the modem wrote and nobody read."""

    @classmethod
    def setUpClass(cls):
        cls.img = synth.talking()
        cls.d = decode_lines(cls.img.dump_lines(headers=True))[0]
        cls.by_n = {c['n']: c for c in cls.d['channels']}

    def test_qmux_packets_across_the_end_of_the_fifo(self):
        peek = self.by_n[2]['peek']
        self.assertEqual(peek['kind'], 'packet')
        self.assertEqual(peek['stop'], 'end of the unread bytes')
        got = [(p['format'], p['service_name'], p['type'], p['message'], p['client'], p['consistent'])
               for p in peek['packets']]
        self.assertEqual(got, [('qmux', 'NAS', 'indication', '0x0024', 2, True),
                               ('qmux', 'CTL', 'response', '0x0022', 1, True),
                               ('qmux', 'WMS', 'response', '0x0001', 3, True)])
        self.assertTrue(all(p['smd_header_zero'] for p in peek['packets']))

    def test_ipc_router_packets_and_the_packet_limit(self):
        peek = self.by_n[3]['peek']
        self.assertEqual(peek['stop'], 'packet limit')
        first, data, v2, hello = peek['packets']
        self.assertEqual((first['format'], first['type'], first['service_name'], first['service'],
                          first['instance'], first['consistent']),
                         ('router-v1', 'NEW_SERVER', 'RMTFS', 0x0E, 0x0101, True))
        self.assertEqual(data['qmi'], {'type': 'indication', 'message': '0x0021', 'consistent': True})
        self.assertEqual((v2['format'], v2['qmi']['type']), ('router-v2', 'response'))
        self.assertEqual(hello['type'], 'HELLO')
        self.assertNotIn('port', json.dumps(peek))

    def test_stream_text_shows_only_listed_result_codes(self):
        peek = self.by_n[0]['peek']
        self.assertEqual((peek['kind'], peek['format'], peek['at_tokens']), ('stream', 'text', ['+CREG', 'OK']))

    def test_unknown_framing(self):
        self.assertEqual([p['format'] for p in self.by_n[11]['peek']['packets']], ['unknown'])

    def test_no_planted_value_in_the_output(self):
        text = output_of(self.d)
        inv = decode.inventory([self.d])
        text += decode.render_inventory(inv) + json.dumps(inv, sort_keys=True)
        self.assertEqual(leaks(text), [])
        self.assertEqual(decode.guarded(text), text)

    def test_nothing_peeked_without_the_switch(self):
        d = decode_lines(self.img.dump_lines(headers=False))[0]
        self.assertFalse(any('peek' in c for c in d['channels']))

    def test_reader_stopped_inside_a_packet(self):
        img = synth.talking()
        off, size = img.items[14 + 2]
        tail = img.r32(off + 32)
        img.set_half(2, 1, tail=(tail + 24) % 1024)
        d = decode_lines(img.dump_lines(headers=True))[0]
        peek = [c for c in d['channels'] if c['n'] == 2][0]['peek']
        self.assertEqual(peek['packets'], [])
        self.assertTrue(peek['stop'].startswith('no packet header here'))

    def test_words_not_read_stop_the_walk(self):
        lines = [line for line in self.img.dump_lines(headers=True)
                 if not line.startswith('MODEMPROBE w 80%06x' % (self.img.items[338 + 3][0] + 8192 + 64 & ~31))]
        d = decode_lines(lines)[0]
        peek = [c for c in d['channels'] if c['n'] == 3][0]['peek']
        self.assertEqual(peek['stop'], 'not read')


class InventoryTest(unittest.TestCase):
    def snapshots(self):
        bb10 = [variant(platform='bb10'), variant(platform='bb10', heads=[(2, 1, 720), (2, 0, 9)])]
        linux = [variant(), variant(heads=[(0, 1, 500)])]
        return bb10 + linux

    def test_findings(self):
        inv = decode.inventory(self.snapshots())
        by_n = {c['n']: c for c in inv['channels']}
        self.assertIn('used on BB10 between the snapshots', by_n[2]['findings'])
        self.assertTrue(any('left OPENED by QNX' in f for f in by_n[0]['findings']))
        self.assertTrue(any('kept writing after the handoff (260 -> 460' in f for f in by_n[0]['findings']))
        self.assertTrue(any('modem wrote' in a and 'on BB10' in a for a in by_n[2]['activity']))
        self.assertTrue(any('apps wrote' in a for a in by_n[2]['activity']))
        self.assertEqual(by_n[2]['role'], 'qmi-control')
        self.assertEqual(by_n[3]['role'], 'ipc-router')
        self.assertIsNone(by_n[5]['role'])
        self.assertTrue(any(s.startswith('no framing evidence') for s in inv['summary']))
        self.assertEqual(leaks(decode.render_inventory(inv) + json.dumps(inv)), [])

    def test_cli(self):
        os.makedirs(WORK, exist_ok=True)
        snaps = self.snapshots() + [decode_lines(synth.talking().dump_lines(headers=True), label='peek')[0]]
        path = os.path.join(WORK, 'inventory-in.json')
        decode.write_json(path, snaps)
        target = os.path.join(WORK, 'inventory.json')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = decode.main(['inventory', '-o', target, path])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn('QMUX framing in channel(s) 2', text)
        self.assertIn('QMI services seen: CTL, NAS, RMTFS, WMS', text)
        with open(target) as handle:
            self.assertEqual(leaks(text + handle.read()), [])


# ---------- the phone-side script ----------

def allowed_reads(img, locks, headers=False):
    """Every address modem-probe.sh may read from this image."""
    base = synth.SMEM_BASE
    ok = {base + off for off in range(0x40, 0xD0, 4)}
    for item in LISTED_ITEMS:
        ok |= {base + synth.TOC + 16 * item + 4 * k for k in range(4)}

    def span(item, limit):
        if item in img.items:
            off, size = img.items[item]
            ok.update(base + off + 4 * k for k in range(min(size, limit) // 4))
    span(13, 2048)
    span(85, 64)
    span(419, 16)
    span(421, 80)
    span(423, 80)
    for item in (6, 408, 78, 405):
        span(item, 4)
    for n in range(64):
        if 14 + n in img.items and 338 + n in img.items and img.items[14 + n][1] in (40, 88):
            span(14 + n, 88)
    for item in (79, 407):
        off, size = img.items[item]
        for e in range(size // 20):
            ok |= {base + off + 20 * e, base + off + 20 * e + 4}
    ok |= {0x00902040, 0x00902044, 0x00902340, 0x00902C00, 0x00902C60, 0x00902C64, 0x00902C70,
           0x02000108, 0x02000208, 0x02000C10}
    if locks:
        ok |= {0x01200604 + 4 * n for n in range(8)}
    if headers:
        ok |= unread_words(img)
    return ok


def unread_words(img):
    """With --headers: the words that hold bytes between the read and write index of the modem
    half of an applications-modem channel, in the modem-to-applications half of its FIFO."""
    words = set()
    table = img.items[13][0]
    for n in range(64):
        entry = table + 32 * n
        edge = img.r32(entry + 24) & 0xFF
        if (img.mem[entry] == 0 or img.r32(entry + 28) == 0 or edge not in (0, 10)
                or 338 + n not in img.items or img.items.get(14 + n, (0, 0))[1] != 40):
            continue
        off, size = img.items[338 + n]
        fifo = size // 2
        info = img.items[14 + n][0]
        tail, head = img.r32(info + 32), img.r32(info + 36)
        if size & (size - 1) or size < 128 or tail >= fifo or head >= fifo:
            continue
        unread = (head - tail) % fifo
        words |= {synth.SMEM_BASE + off + fifo + k % fifo for k in range(tail - tail % 4, tail + unread, 4)}
    return words


def make_copy(path, platform, phone_dir, pathtrust, uptime, devmem='devmem'):
    """A copy of modem-probe.sh with only its system name and paths changed."""
    with open(os.path.join(TOOL, 'modem-probe.sh')) as handle:
        text = handle.read()
    swaps = [('$(uname -s 2>/dev/null)', 'QNX' if platform == 'bb10' else 'Linux', 1),
             ('D=/var/rootdata/bb2droid', 'D=' + phone_dir, 1),
             ('PT=/proc/boot/pathtrust', 'PT=' + pathtrust, 1),
             ('/proc/uptime', uptime, 3),
             ('-c /dev/mem', '-e /dev/null', 2),
             ('DEVMEM=devmem', 'DEVMEM=' + devmem, 1)]
    for old, new, count in swaps:
        assert text.count(old) == count, (old, text.count(old))
        text = text.replace(old, new)
    with open(path, 'w') as handle:
        handle.write(text)


class Phone:
    """A folder with a copy of modem-probe.sh whose paths point at the fakes."""

    def __init__(self, name, platform, img):
        self.dir = os.path.join(WORK, name)
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(os.path.join(self.dir, 'bin'))
        os.makedirs(os.path.join(self.dir, 'phone'))
        img.save(os.path.join(self.dir, 'image'))
        fake = os.path.join(HERE, 'fake-reader.py')
        for tool in ('devmem', 'pathtrust', 'md5sum'):
            self.wrapper(os.path.join(self.dir, 'bin', tool), fake, tool)
        if DASH:
            with open(os.path.join(self.dir, 'bin', 'sh'), 'w') as handle:
                handle.write('#!/bin/sh\nexec %s "$@"\n' % DASH)
            os.chmod(os.path.join(self.dir, 'bin', 'sh'), 0o755)
        self.physmem = os.path.join(self.dir, 'phone', 'physmem-read')
        self.wrapper(self.physmem, fake, 'physmem-read')
        with open(os.path.join(self.dir, 'uptime'), 'w') as handle:
            handle.write('100.25 80.00\n')
        self.script = os.path.join(self.dir, 'modem-probe.sh')
        make_copy(self.script, platform, os.path.join(self.dir, 'phone'),
                  os.path.join(self.dir, 'bin', 'pathtrust'), os.path.join(self.dir, 'uptime'))
        self.env = dict(os.environ, PATH=os.path.join(self.dir, 'bin') + ':' + os.environ['PATH'],
                        FAKE_IMAGE=os.path.join(self.dir, 'image'),
                        FAKE_ACCESS=os.path.join(self.dir, 'access.txt'),
                        FAKE_VIOLATION=os.path.join(self.dir, 'violation.txt'),
                        FAKE_TRUST=os.path.join(self.dir, 'trust.txt'))
        self.env.pop('BB2DROID_PHYSMEM_CKSUM', None)

    @staticmethod
    def wrapper(path, fake, tool):
        with open(path, 'w') as handle:
            handle.write('#!/bin/sh\nexec "%s" -I -S "%s" %s "$@"\n' % (sys.executable, fake, tool))
        os.chmod(path, 0o755)

    def cksum(self):
        with open(self.physmem, 'rb') as handle:
            out = subprocess.run(['cksum'], stdin=handle, capture_output=True, text=True).stdout
        return '%s:%s' % tuple(out.split()[:2])

    def run_stdin(self, shell, args, **env):
        """BB10 style: the script on standard input (sh -s <args>)."""
        with open(self.script) as handle:
            done = subprocess.run([shell, '-s'] + args, stdin=handle, capture_output=True, text=True,
                                  env=dict(self.env, **env), timeout=900)
        return done.returncode, done.stdout

    def run_file(self, shell, args, **env):
        done = subprocess.run([shell, self.script] + args, capture_output=True, text=True,
                              env=dict(self.env, **env), timeout=900)
        return done.returncode, done.stdout

    def lines(self, kind):
        path = self.env['FAKE_ACCESS' if kind == 'access' else 'FAKE_VIOLATION']
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return handle.read().split()

    def accessed(self):
        return {int(a, 16) for a in self.lines('access')}


class ScriptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = synth.standard()
        cls.full = decode_lines(cls.img.dump_lines())[0]

    def check_read(self, phone, rc, out, locks):
        self.assertEqual(rc, 0, out)
        self.assertEqual(phone.lines('violation'), [])
        self.assertIn('MODEMPROBE end rc=0', out)
        self.assertEqual(phone.accessed() & unread_words(self.img), set(), 'a FIFO read without --headers')
        extra = phone.accessed() - allowed_reads(self.img, locks)
        self.assertEqual(sorted('%08x' % a for a in extra), [], 'read outside the list')
        d = decode_lines(out.splitlines())[0]
        self.assertTrue(d['complete'])
        self.assertEqual(d['failed_reads'], 0)
        if locks:
            self.assertEqual(stable(d), stable(self.full))
        else:
            self.assertEqual(d['sfpb_locks'], [])
            self.assertEqual(stable(dict(d, sfpb_locks=None)), stable(dict(self.full, sfpb_locks=None)))
        self.assertEqual(leaks(output_of(d)), [])
        return d

    @unittest.skipUnless(KSH, 'needs ksh')
    def test_bb10(self):
        phone = Phone('bb10', 'bb10', self.img)
        rc, out = phone.run_stdin(KSH, ['check'])
        self.assertEqual(rc, 0, out)
        self.assertIn('MODEMPROBE check awk self-test ok', out)
        self.assertEqual(phone.lines('access'), [])
        rc, out = phone.run_stdin(KSH, ['read'], BB2DROID_PHYSMEM_CKSUM=phone.cksum())
        self.assertNotEqual(rc, 0)
        self.assertIn('MODEMPROBE FAIL physmem-read is not trusted', out)
        self.assertEqual(phone.lines('access'), [])
        rc, out = phone.run_stdin(KSH, ['trust'], BB2DROID_PHYSMEM_CKSUM=phone.cksum())
        self.assertEqual(rc, 0, out)
        rc, out = phone.run_stdin(KSH, ['read'], BB2DROID_PHYSMEM_CKSUM=phone.cksum())
        self.check_read(phone, rc, out, locks=False)
        os.remove(phone.env['FAKE_ACCESS'])
        rc, out = phone.run_stdin(KSH, ['read', '--locks'], BB2DROID_PHYSMEM_CKSUM=phone.cksum())
        self.check_read(phone, rc, out, locks=True)
        rc, out = phone.run_stdin(KSH, ['read', '--at', '5'], BB2DROID_PHYSMEM_CKSUM=phone.cksum())
        self.assertIn('MODEMPROBE FAIL --at is for the Linux test shell', out)

    @unittest.skipUnless(KSH, 'needs ksh')
    def test_bb10_refuses_without_the_right_binary(self):
        phone = Phone('bb10-refuse', 'bb10', self.img)
        rc, out = phone.run_stdin(KSH, ['trust'])
        self.assertIn('MODEMPROBE FAIL no checksum given', out)
        rc, out = phone.run_stdin(KSH, ['read'], BB2DROID_PHYSMEM_CKSUM='1:2')
        self.assertIn('MODEMPROBE FAIL physmem-read cksum=', out)
        self.assertEqual(phone.lines('access'), [])
        self.assertFalse(os.path.exists(phone.env['FAKE_TRUST']))

    @unittest.skipUnless(KSH, 'needs ksh')
    def test_bb10_read_fault(self):
        phone = Phone('bb10-fault', 'bb10', self.img)
        ck = phone.cksum()
        phone.run_stdin(KSH, ['trust'], BB2DROID_PHYSMEM_CKSUM=ck)
        fault = '%08x' % (synth.SMEM_BASE + self.img.items[85][0] + 4)
        rc, out = phone.run_stdin(KSH, ['read'], BB2DROID_PHYSMEM_CKSUM=ck, FAKE_FAULT=fault)
        self.assertEqual(rc, 2, out)
        self.assertIn('MODEMPROBE fail ' + fault, out)
        d = decode_lines(out.splitlines())[0]
        self.assertGreater(d['failed_reads'], 0)
        self.assertEqual(d['smem']['layout'], 'recognised')

    @unittest.skipUnless(DASH, 'needs dash')
    def test_linux(self):
        phone = Phone('linux', 'linux', self.img)
        rc, out = phone.run_file(DASH, ['check'])
        self.assertIn('MODEMPROBE check devmem present', out)
        rc, out = phone.run_file(DASH, ['read', '--at', '50', '--locks'])
        self.assertIn('uptime=100.25', out)
        self.check_read(phone, rc, out, locks=True)

    def check_headers(self, phone, rc, out):
        img = synth.talking()
        self.assertEqual(rc, 0, out)
        self.assertIn('headers=1', out)
        self.assertEqual(phone.lines('violation'), [])
        got = phone.accessed()
        extra = got - allowed_reads(img, False, headers=True)
        self.assertEqual(sorted('%08x' % a for a in extra), [], 'read outside the list or the unread bytes')
        self.assertTrue(got & unread_words(img), 'no unread byte was read')
        d = decode_lines(out.splitlines())[0]
        self.assertEqual(stable(dict(d, sfpb_locks=None)),
                         stable(dict(decode_lines(img.dump_lines(headers=True))[0], sfpb_locks=None)))
        self.assertEqual(leaks(output_of(d)), [])

    @unittest.skipUnless(DASH, 'needs dash')
    def test_linux_headers(self):
        phone = Phone('linux-headers', 'linux', synth.talking())
        rc, out = phone.run_file(DASH, ['read', '--headers'])
        self.check_headers(phone, rc, out)

    @unittest.skipUnless(KSH, 'needs ksh')
    def test_bb10_headers(self):
        phone = Phone('bb10-headers', 'bb10', synth.talking())
        ck = phone.cksum()
        phone.run_stdin(KSH, ['trust'], BB2DROID_PHYSMEM_CKSUM=ck)
        rc, out = phone.run_stdin(KSH, ['read', '--headers'], BB2DROID_PHYSMEM_CKSUM=ck)
        self.check_headers(phone, rc, out)

    @unittest.skipUnless(DASH, 'needs dash')
    def test_linux_refusals(self):
        img = synth.standard()
        off, size = img.items[13]
        img.toc(13, 1, 0x1FFFF0, size)                      # the table would end past SMEM
        img.toc(419, 1, img.items[419][0], 16, reserved=0x90000000)
        phone = Phone('linux-refuse', 'linux', img)
        rc, out = phone.run_file(DASH, ['read'])
        self.assertEqual(rc, 0, out)
        got = phone.accessed()
        self.assertFalse(any(0x801FFFF0 <= a < 0x80200000 for a in got))
        self.assertNotIn(synth.SMEM_BASE + img.items[419][0], got)
        self.assertNotIn(0x01200604, got)
        self.assertEqual(phone.lines('violation'), [])

    @unittest.skipUnless(DASH, 'needs dash')
    def test_linux_heap_not_initialised(self):
        img = synth.standard()
        img.w32(0xC0, 0)
        phone = Phone('linux-heap', 'linux', img)
        rc, out = phone.run_file(DASH, ['read'])
        self.assertIn('MODEMPROBE note smem heap not initialised, no item read', out)
        smem_items = {a for a in phone.accessed() if a >= synth.SMEM_BASE + 0x3000}
        self.assertEqual(smem_items, set())

    @unittest.skipUnless(DASH, 'needs dash')
    def test_bad_arguments(self):
        phone = Phone('linux-args', 'linux', self.img)
        for args in (['read', '--at'], ['read', '--at', '1x'], ['read', '--bogus'], ['nothing'], []):
            rc, out = phone.run_file(DASH, args)
            self.assertNotEqual(rc, 0, args)
            self.assertIn('usage:', out)
        self.assertEqual(phone.lines('access'), [])


class SerialRunTest(unittest.TestCase):
    @unittest.skipUnless(DASH, 'needs dash')
    def test_upload_and_read_over_a_pty(self):
        spec = importlib.util.spec_from_file_location('serial_run', os.path.join(TOOL, 'serial-run.py'))
        serial_run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serial_run)
        img = synth.standard()
        phone = Phone('serial', 'linux', img)
        serial_run.REMOTE = os.path.join(phone.dir, 'tmp-modem-probe.sh')
        master, slave = pty.openpty()
        shell = subprocess.Popen([DASH, '-i'], stdin=slave, stdout=slave, stderr=slave,
                                 env=dict(phone.env, PS1='q20# '), start_new_session=True)
        os.close(slave)
        port = serial_run.Port.__new__(serial_run.Port)
        port.fd = master
        port.buffer = b''
        with open(phone.script, 'rb') as handle:
            script = handle.read()
        out = io.StringIO()
        timer = threading.Timer(600, shell.kill)
        timer.start()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                serial_run.upload(port, script)
                serial_run.run_read(port, 0, False)
                serial_run.run_read(port, 1, True)
        finally:
            timer.cancel()
            shell.kill()
            shell.wait()
            os.close(master)
        with open(serial_run.REMOTE, 'rb') as handle:
            self.assertEqual(handle.read(), script)
        text = out.getvalue()
        self.assertTrue(all(line.startswith('MODEMPROBE ') for line in text.splitlines()), text[:400])
        snaps = decode_lines(text.splitlines())
        self.assertEqual(len(snaps), 2)
        self.assertEqual(snaps[0]['sfpb_locks'], [])
        self.assertEqual(stable(snaps[1]), stable(decode_lines(img.dump_lines())[0]))
        self.assertEqual(phone.lines('violation'), [])


# ---------- the busybox run (run.sh --busybox) ----------

def busybox_prepare(folder):
    """A chroot tree for the phone's busybox: image, fake devmem, test copy of the script."""
    root = os.path.join(folder, 'root')
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(os.path.join(root, 'bin'))
    img = synth.standard()
    with open(os.path.join(root, 'smem.bin'), 'wb') as handle:
        handle.write(img.mem)
    with open(os.path.join(root, 'regs.txt'), 'w') as handle:
        handle.writelines('%08x %08x\n' % kv for kv in sorted(img.regs.items()))
    with open(os.path.join(root, 'uptime'), 'w') as handle:
        handle.write('100.25 80.00\n')
    shutil.copy(os.path.join(HERE, 'fake-devmem.sh'), os.path.join(root, 'fake-devmem'))
    # busybox sh runs its own applets before looking at PATH, so the fake is called by path.
    make_copy(os.path.join(root, 'modem-probe.sh'), 'linux', '/nonexistent', '/nonexistent', '/uptime',
              devmem='/fake-devmem')
    return 0


def busybox_check(folder):
    """Checks what the busybox run left in the chroot tree."""
    root = os.path.join(folder, 'root')
    img = synth.standard()
    problems = []
    with open(os.path.join(root, 'out.txt')) as handle:
        out = handle.read()
    if 'MODEMPROBE end rc=0' not in out:
        problems.append('no "end rc=0" line')
    if os.path.exists(os.path.join(root, 'violation.txt')):
        problems.append('a call that is not a plain read')
    with open(os.path.join(root, 'access.txt')) as handle:
        got = {int(a, 16) for a in handle.read().split()}
    if got - allowed_reads(img, True):
        problems.append('%d reads outside the list' % len(got - allowed_reads(img, True)))
    snaps = decode_lines(out.splitlines())
    if len(snaps) != 1 or stable(snaps[0]) != stable(decode_lines(img.dump_lines())[0]):
        problems.append('the decoded snapshot differs from the image')
    elif leaks(output_of(snaps[0])):
        problems.append('a planted value reached the output')
    for problem in problems:
        print('FAIL busybox run: %s' % problem)
    if not problems:
        print('ok   busybox run: %d words read, all on the list, decoded snapshot equals the image' % len(got))
    return 1 if problems else 0


if __name__ == '__main__':
    os.makedirs(WORK, exist_ok=True)
    if sys.argv[1:2] == ['--busybox-prepare']:
        sys.exit(busybox_prepare(sys.argv[2]))
    if sys.argv[1:2] == ['--busybox-check']:
        sys.exit(busybox_check(sys.argv[2]))
    unittest.main()
