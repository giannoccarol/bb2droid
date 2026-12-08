#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of gnss-report.py. No phone, no network.

    python3 -I tools/gnss-probe/hosttest/test_gnss_report.py [-v]

The decoded snapshots are made the way they are made for real: synthetic shared-memory images
of tools/modem-probe/hosttest/synth.py (made-up values laid out as the msm-3.4 kernel expects),
decoded by tools/modem-probe/decode.py. So a change of decode.py's output that this report
depends on fails here. Nothing in them comes from a phone. Output goes to out/work/hosttest/
beside gnss-report.py.
"""

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(TOOL))
MODEM_PROBE = os.path.join(REPO, 'tools', 'modem-probe')
WORK = os.path.join(TOOL, 'out', 'work', 'hosttest')
sys.path.insert(0, MODEM_PROBE)
sys.path.insert(0, os.path.join(MODEM_PROBE, 'hosttest'))
import decode  # noqa: E402
import synth   # noqa: E402

spec = importlib.util.spec_from_file_location('gnss_report', os.path.join(TOOL, 'gnss-report.py'))
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

# Channel numbers of the synthetic image.
DS, QMUX, IPCRTR, AUDIO, UNLISTED, NMEA, FW_QMUX, PLANTED = 0, 2, 3, 4, 5, 9, 11, 12


def image():
    img = synth.Image()
    img.header()
    img.alloc(13, 2048)
    img.channel(DS, 'DS', 0)
    img.channel(QMUX, 'DATA5_CNTL', 0, xfer=2, fifo=1024)
    img.channel(IPCRTR, 'IPCRTR', 0, xfer=2)
    img.channel(AUDIO, 'apr_audio_svc', 1, xfer=2)               # applications - audio DSP
    img.channel(UNLISTED, 'LOCATION_X', 0)                      # a name decode.py does not print
    img.channel(NMEA, 'GPSNMEA', 0)
    img.channel(FW_QMUX, 'DATA12_CNTL', 10, xfer=2)             # applications - modem firmware
    img.channel(PLANTED, synth.IMEI_LIKE[:15], 0)               # identifier in the name field
    img.smsm([0x00000129, 0x00000129, 0x00000109, 0, 0, 0, 0, 0])
    return img


def snap(img, platform='bb10', label='s'):
    return decode.decode(next(decode.parse(img.dump_lines(platform=platform))), label)


def run_phase(img, steps, platform='bb10', label='s'):
    """One decoded snapshot, then one more after each step; a step is a list of
    (channel, half, field, delta): half 0 = applications processor, 1 = modem."""
    out = [snap(img, platform, label + '0')]
    for k, step in enumerate(steps, 1):
        for n, half, field, delta in step:
            off, size = img.items[14 + n]
            base = off + (44 if size == 88 else 20) * half
            at = base + {'tail': 12, 'head': 16}[field] if size != 88 else base + {'tail': 36, 'head': 40}[field]
            fifo = img.items[338 + n][1] // 2
            img.w32(at, (img.r32(at) + delta) % fifo)
        out.append(snap(img, platform, '%s%d' % (label, k)))
    return out


def modem_writes(n, count=300):
    """The modem writes count bytes and the applications processor reads them."""
    return [(n, 1, 'head', count), (n, 1, 'tail', count)]


def ap_writes(n, count=64):
    return [(n, 0, 'head', count), (n, 0, 'tail', count)]


def leaks(text):
    low = text.lower()
    return [p for p in synth.plants() if p.lower() in low]


def main_output(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = report.main(argv)
        except SystemExit as stop:
            rc = stop.code
    return rc, out.getvalue(), err.getvalue()


def save(name, snapshots):
    os.makedirs(WORK, exist_ok=True)
    path = os.path.join(WORK, name)
    with open(path, 'w') as handle:
        json.dump(snapshots, handle)
    return path


class ChannelsTest(unittest.TestCase):
    def phases(self, off_steps, on_steps):
        img = image()
        off = run_phase(img, off_steps, label='off')
        on = run_phase(img, on_steps, label='on')
        return off, on, img

    def test_roles(self):
        table = report.modem_channels(snap(image()))
        self.assertEqual({n: c['role'] for n, c in table.items()},
                         {DS: 'at', QMUX: 'qmux', IPCRTR: 'ipc-router', UNLISTED: 'unlisted',
                          NMEA: 'nmea', FW_QMUX: 'qmux', PLANTED: 'unlisted'})
        self.assertNotIn(AUDIO, table)                           # not a modem edge
        self.assertTrue(all(c['decoded'] for c in table.values()))
        self.assertIsNone(table[PLANTED]['name'])

    def test_nmea(self):
        off, on, _ = self.phases([ap_writes(IPCRTR)] * 2, [ap_writes(IPCRTR) + modem_writes(NMEA)] * 2)
        r = report.channels_report(off, on, [])
        self.assertEqual(r['verdicts'], ['NMEA-OVER-SMD'])
        row = [c for c in r['channels'] if c['n'] == NMEA][0]
        self.assertEqual(row['class'], 'moves only with the fix')
        self.assertIn('modem wrote 600+ bytes', row['on'])
        self.assertEqual([c for c in r['channels'] if c['n'] == IPCRTR][0]['class'], 'moves in both phases')

    def test_qmi_over_ipc_router(self):
        off, on, _ = self.phases([[]] * 2, [ap_writes(IPCRTR) + modem_writes(IPCRTR)] * 2)
        r = report.channels_report(off, on, [])
        self.assertEqual(r['verdicts'], ['QMI-OVER-IPC-ROUTER'])

    def test_qmux_and_unlisted(self):
        off, on, _ = self.phases([[]], [modem_writes(QMUX, 40) + modem_writes(UNLISTED, 100)])
        r = report.channels_report(off, on, [])
        self.assertEqual(sorted(r['verdicts']), ['QMI-OVER-QMUX', 'UNLISTED-CHANNEL'])

    def test_wrap_counts_bytes_modulo_fifo(self):
        off, on, _ = self.phases([[]], [modem_writes(NMEA, 8000), modem_writes(NMEA, 8000)])
        r = report.channels_report(off, on, [])
        row = [c for c in r['channels'] if c['n'] == NMEA][0]
        self.assertIn('modem wrote 16000+ bytes', row['on'])

    def test_not_attributable_and_nothing(self):
        off, on, _ = self.phases([ap_writes(IPCRTR)], [ap_writes(IPCRTR)])
        self.assertEqual(report.channels_report(off, on, [])['verdicts'], ['NOT-ATTRIBUTABLE'])
        off, on, _ = self.phases([[]], [[]])
        self.assertEqual(report.channels_report(off, on, [])['verdicts'], ['NO-LOCATION-TRAFFIC'])

    def test_inconclusive(self):
        img = image()
        r = report.channels_report([snap(img)], [snap(img), snap(img)], [])
        self.assertEqual(r['verdicts'], ['INCONCLUSIVE'])
        r = report.channels_report([{'channels': []}] * 2, [{}] * 2, [])
        self.assertEqual(r['verdicts'], ['INCONCLUSIVE'])

    def test_after_the_handoff(self):
        off, on, img = self.phases([[]], [modem_writes(NMEA)])
        img.w32(img.items[14 + NMEA][0], 0)                      # BB10's half CLOSED: no reader
        after = run_phase(img, [[(NMEA, 1, 'head', 500)], [(NMEA, 1, 'head', 7650)]],
                          platform='linux', label='linux')
        r = report.channels_report(off, on, after)
        rows = {row['n']: row for row in r['after']}
        self.assertEqual(sorted(rows), [IPCRTR, NMEA])
        self.assertIn('other side CLOSED', rows[NMEA]['state'])
        self.assertTrue(any('still writes after the handoff' in w for w in r['warnings']))
        self.assertTrue(any('(nearly) full' in w for w in r['warnings']))

    def test_old_layout_is_named_but_not_decoded(self):
        img = image()
        img.channel(20, 'GPSNMEA', 0, info_size=16424)
        table = report.modem_channels(snap(img))
        self.assertFalse(table[20]['decoded'])

    def test_hostile_input(self):
        bad = [{'channels': [{'n': 1, 'edge': 'apps-modem', 'name': synth.IMEI_LIKE[:15],
                              'halves': [{'owner': 'apps', 'state': 'OPENED', 'head': -1, 'tail': 'x'},
                                         {'owner': 'modem', 'state': synth.DECIMAL_ID, 'head': 5,
                                          'tail': 1 << 40}]},
                             {'n': 99, 'edge': 'apps-modem'}, 'junk', None]}] * 2
        r = report.channels_report(bad, bad, bad)
        text = report.render_channels(r) + json.dumps(r)
        self.assertEqual(leaks(text), [])
        report.guarded(text)

    def test_command_line_and_no_leak(self):
        off, on, img = self.phases([ap_writes(IPCRTR)] * 2, [modem_writes(NMEA)] * 2)
        after = run_phase(img, [[(NMEA, 1, 'head', 10)]], platform='linux', label='linux')
        out_json = os.path.join(WORK, 'report.json')
        rc, out, err = main_output(['channels', '--off', save('off.json', off), '--on', save('on.json', on),
                                    '--after', save('after.json', after), '-o', out_json])
        self.assertEqual(rc, 0, err)
        self.assertIn('verdict: NMEA-OVER-SMD', out)
        with open(out_json) as handle:
            written = handle.read()
        self.assertEqual(leaks(out + written), [])
        rc, out, err = main_output(['channels', '--off', save('one.json', off[:1]), '--on', save('on.json', on)])
        self.assertEqual(rc, 1)
        rc, _, err = main_output(['channels', '--off', os.path.join(WORK, 'missing.json'), '--on', out_json])
        self.assertEqual(rc, 2)
        self.assertNotIn(WORK, err)

    def test_guard_stops(self):
        rc, out, err = main_output(['nothing'])
        self.assertEqual(rc, 2)
        with self.assertRaises(SystemExit) as stop:
            with contextlib.redirect_stderr(io.StringIO()):
                report.guarded('value ' + synth.DECIMAL_ID)
        self.assertEqual(stop.exception.code, 3)


class MarkersTest(unittest.TestCase):
    def write(self, name, data):
        os.makedirs(WORK, exist_ok=True)
        path = os.path.join(WORK, name)
        with open(path, 'wb') as handle:
            handle.write(data)
        return path

    def test_markers_only(self):
        secret = ('SECRET ' + synth.IMEI_LIKE + ' ' + synth.HEX_ID).encode()
        a = self.write('loc-daemon', secret + b'\0QMI_LOC_START_REQ\0' + secret + b'IPCRTR\0IPCRTR\0'
                       + b'xtra2.bin\0/pps/services/geolocation/control\0' + secret)
        b = self.write('plain', secret * 10)
        c = self.write('name-' + synth.DECIMAL_ID, b'$GPGGA,' + secret)
        rc, out, err = main_output(['markers', a, b, c, os.path.join(WORK, 'missing')])
        self.assertEqual(rc, 0, err)
        self.assertEqual(leaks(out), [])
        self.assertNotIn(WORK, out)
        self.assertIn('loc-daemon: qmi-loc, ipc-router, xtra, bb10-location', out)
        self.assertIn('IPCRTR x2', out)
        self.assertIn('plain: no marker', out)
        self.assertIn('file 3: nmea', out)
        self.assertIn('missing: FileNotFoundError', out)
        rc, out, _ = main_output(['markers', b])
        self.assertEqual(rc, 1)


if __name__ == '__main__':
    unittest.main()
