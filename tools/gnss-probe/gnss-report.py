#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Which way does BB10 reach the modem's GNSS engine? Host-only reports for the GPS study
(docs/hardware/gps.md). Contacts no phone and reads no hardware.

    python3 -I tools/gnss-probe/gnss-report.py channels --off A.json [--off B.json ...] \\
        --on C.json [--on D.json ...] [--after E.json ...] [-o REPORT.json]
    python3 -I tools/gnss-probe/gnss-report.py markers FILE [FILE ...]

channels
    Reads snapshots that tools/modem-probe/decode.py already decoded (its -o JSON files) and
    compares the shared-memory channels on the modem's edges in two phases taken on BB10: with
    location off (--off) and while a GNSS fix is running (--on), each phase at least two
    snapshots, oldest first. A channel whose indexes move only while the fix runs carries the
    location traffic; its name (when decode.py prints it) says which protocol:
        GPSNMEA                     NMEA sentences from the modem (smd_tty.c, smd_nmea.c)
        IPCRTR                      the IPC router, over which QMI services such as QMI LOC run
        DATA<n>_CNTL                QMI control (QMUX) ports (smd_pkt.c, smd_qmi.c)
        DS                          the modem's AT command port
        a channel decode.py does not name: something else, probably BlackBerry's own
    --after takes snapshots taken under Linux after the handoff and says, for the channels
    that matter here, in which state BB10 left them and whether the modem still writes there.
    Only the decoded fields are used: channel number, listed name, edge, the states and the
    FIFO indexes of the two half-channel headers. FIFO contents are never in those files and
    are not needed: what moves is enough. An index that went once around the FIFO and back to
    the same value between two snapshots looks like no move, so keep the snapshots of a phase
    a few seconds apart.

markers
    Searches files on the computer, such as BB10 location programs copied from your own phone
    into local/stock/ (never into the repository), for a fixed list of marker strings: message
    and library names of Qualcomm's location and QMI interfaces, channel names, NMEA sentence
    heads, assistance-data names. It prints only which markers were found and how often,
    never the bytes around them, and of each file only its base name.

What is printed is checked before it is printed: no run of nine or more decimal digits (the
shape of an IMEI, a serial or a phone number), ASCII only. Exit status: 0 when the report was
made, 1 when it is inconclusive (channels) or nothing was found (markers), 2 on bad input.
"""

import argparse
import json
import os
import re
import sys
import tempfile

LONG_DIGITS = re.compile(r'[0-9]{9,}')
NAME = re.compile(r'[A-Za-z0-9_]{1,20}')
FILE_NAME = re.compile(r'[A-Za-z0-9._+-]{1,64}')
MODEM_SIDES = {'modem', 'modem-fw'}
OWNERS = {'apps'} | MODEM_SIDES
APPS_MODEM_EDGES = ('apps-modem', 'apps-modem-fw')    # decode.py EDGES 0 and 10
STATES = {'CLOSED', 'OPENING', 'OPENED', 'FLUSHING', 'CLOSING', 'RESET', 'RESET_OPENING', 'invalid'}
DATA_CNTL = re.compile(r'DATA(?:[0-9]|[1-3][0-9]|40)_CNTL')
DATA = re.compile(r'DATA(?:[0-9]|[1-3][0-9]|40)')
MAX_MARKER_FILE = 64 * 1024 * 1024

# role, what a move there would mean, verdict when only the fix moves it
ROLES = {
    'nmea': ('NMEA sentences from the modem', 'NMEA-OVER-SMD'),
    'ipc-router': ('IPC router: QMI services, QMI LOC among them', 'QMI-OVER-IPC-ROUTER'),
    'qmux': ('QMI control port (QMUX)', 'QMI-OVER-QMUX'),
    'at': ('AT command port', 'AT-PORT'),
    'data': ('packet data port, not location', 'DATA-PORT'),
    'other': ('a channel of another known driver, not location', 'OTHER-KNOWN-CHANNEL'),
    'unlisted': ('a channel decode.py does not name (BlackBerry\'s own?)', 'UNLISTED-CHANNEL'),
}
WATCHED = ('nmea', 'ipc-router', 'qmux', 'at', 'unlisted')

MARKERS = [
    ('qmi-loc', 'the message and client names of QMI LOC, Qualcomm\'s location service',
     [b'QMI_LOC_', b'qmiLoc', b'locClient', b'loc_api_v02', b'LocApiV02']),
    ('qmi-pds', 'QMI PDS and the older gpsOne position API (PDSM)',
     [b'QMI_PDS', b'PDSM_', b'pdsm_', b'pdapi']),
    ('qmi-common', 'a QMI client library (QCCI, IDL encoding)',
     [b'qmi_client', b'qmi_cci', b'qmi_idl', b'QMI_IDL', b'qmi_csi']),
    ('ipc-router', 'the IPC router transport',
     [b'IPCRTR', b'ipc_router', b'IPC_ROUTER', b'msm_ipc']),
    ('qmux', 'QMI control ports over shared memory',
     [b'DATA5_CNTL', b'DATA6_CNTL', b'DATA7_CNTL', b'smdcntl', b'QMUX', b'qmux']),
    ('nmea', 'NMEA from the modem or NMEA parsing',
     [b'GPSNMEA', b'$GPGGA', b'$GPRMC', b'$GPGSV', b'$GLGSV', b'$GNGSA', b'NMEA']),
    ('smd', 'shared-memory channels opened directly',
     [b'/dev/smd', b'smd_open', b'smd_read', b'smd_write']),
    ('xtra', 'Qualcomm\'s predicted-orbit assistance data (XTRA)',
     [b'xtra', b'XTRA', b'gpsonextra', b'izatcloud']),
    ('supl', 'SUPL / gpsOne network assistance',
     [b'SUPL', b'supl', b'slp_url', b'pde_url']),
    ('bb10-location', 'BB10\'s own location interface (PPS)',
     [b'/pps/services/geolocation', b'lm_loc_', b'location_manager']),
]


class BadInput(Exception):
    pass


def guarded(text):
    if LONG_DIGITS.search(text) or any(ord(ch) > 126 for ch in text):
        sys.stderr.write('gnss-report.py: refusing to print, the output has the shape of an '
                         'identifier; this is a bug, please report it without the input\n')
        sys.exit(3)
    return text


# ---------- channels ----------

def role_of(name):
    if name is None:
        return 'unlisted'
    if name == 'GPSNMEA':
        return 'nmea'
    if name == 'IPCRTR':
        return 'ipc-router'
    if DATA_CNTL.fullmatch(name):
        return 'qmux'
    if name == 'DS':
        return 'at'
    if DATA.fullmatch(name):
        return 'data'
    return 'other'


def small_int(value, limit):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < limit else None


def clean_half(h):
    if not isinstance(h, dict):
        return None
    return {'owner': h.get('owner') if h.get('owner') in OWNERS else None,
            'state': h.get('state') if h.get('state') in STATES else None,
            'head': small_int(h.get('head'), 1 << 20), 'tail': small_int(h.get('tail'), 1 << 20),
            'unread': small_int(h.get('unread'), 1 << 20)}


def modem_channels(snapshot):
    """{channel number: channel} for the channels between the applications processor and the
    modem in one decoded snapshot. A channel has: n, name, role, edge, fifo, modem (the modem's
    half-channel header), ap (the applications processor's), decoded."""
    out = {}
    channels = snapshot.get('channels') if isinstance(snapshot, dict) else None
    for c in channels if isinstance(channels, list) else []:
        if not isinstance(c, dict) or c.get('edge') not in APPS_MODEM_EDGES:
            continue
        n = small_int(c.get('n'), 64)
        if n is None:
            continue
        name = c.get('name') if isinstance(c.get('name'), str) and NAME.fullmatch(c['name']) \
            and not re.search(r'[0-9]{3}', c['name']) else None
        halves = c.get('halves')
        halves = [clean_half(h) for h in halves] if isinstance(halves, list) and len(halves) == 2 else None
        modem = ap = None
        if halves and None not in halves and halves[0]['owner'] == 'apps' \
                and halves[1]['owner'] in MODEM_SIDES:
            ap, modem = halves
        out[n] = {'n': n, 'name': name, 'role': role_of(name), 'edge': c['edge'],
                  'fifo': small_int(c.get('fifo'), 1 << 20), 'modem': modem, 'ap': ap,
                  'decoded': modem is not None}
    return out


def moves(a, b):
    """Directions in which channel indexes moved between two decoded copies of one channel,
    with the bytes each moved at least (mod the FIFO size)."""
    found = {}
    if not a['decoded'] or not b['decoded']:
        return found
    fifo = b['fifo']
    for key, half, field in (('modem wrote', 'modem', 'head'), ('modem read', 'ap', 'tail'),
                             ('BB10/Linux wrote', 'ap', 'head'), ('BB10/Linux read', 'modem', 'tail')):
        x, y = a[half][field], b[half][field]
        if x is not None and y is not None and x != y:
            found[key] = (y - x) % fifo if fifo else None
    return found


def phase_moves(snaps):
    """{channel number: {direction: bytes}} summed over consecutive snapshots of one phase."""
    total = {}
    for a, b in zip(snaps, snaps[1:]):
        ca, cb = modem_channels(a), modem_channels(b)
        for n in sorted(set(ca) & set(cb)):
            for key, count in moves(ca[n], cb[n]).items():
                slot = total.setdefault(n, {})
                if count is None or slot.get(key, 0) is None:
                    slot[key] = None
                else:
                    slot[key] = slot.get(key, 0) + count
    return total


def describe_moves(m):
    if not m:
        return 'no move'
    return ', '.join('%s %s' % (k, 'yes' if v is None else '%d+ bytes' % v) for k, v in sorted(m.items()))


def state_text(c):
    if not c['decoded']:
        return 'headers not decoded'
    return 'modem %s, other side %s' % (c['modem']['state'] or '?', c['ap']['state'] or '?')


def channels_report(off, on, after):
    report = {'verdicts': [], 'reasons': [], 'warnings': [], 'channels': [], 'after': []}
    phases = (('off', off), ('on', on))
    for label, snaps in phases:
        if len(snaps) < 2:
            report['verdicts'].append('INCONCLUSIVE')
            report['reasons'].append('phase "%s" has %d snapshot(s); it needs two or more' % (label, len(snaps)))
    tables = [modem_channels(s) for s in off + on]
    if not any(tables):
        report['verdicts'].append('INCONCLUSIVE')
        report['reasons'].append('no channel on a modem edge was decoded in the BB10 snapshots')
    if report['verdicts']:
        return report
    latest = {}
    for table in tables:
        latest.update(table)
    m_off, m_on = phase_moves(off), phase_moves(on)
    linked = []
    busy = []
    for n in sorted(latest):
        c = latest[n]
        row = {'n': n, 'name': c['name'], 'role': c['role'], 'edge': c['edge'], 'fifo': c['fifo'],
               'state': state_text(c), 'off': describe_moves(m_off.get(n)), 'on': describe_moves(m_on.get(n))}
        if not c['decoded']:
            row['class'] = 'not decoded'
        elif m_on.get(n) and not m_off.get(n):
            row['class'] = 'moves only with the fix'
            linked.append(c)
        elif m_on.get(n) and m_off.get(n):
            row['class'] = 'moves in both phases'
            busy.append(c)
        elif m_off.get(n):
            row['class'] = 'moves only with location off'
        else:
            row['class'] = 'quiet'
        report['channels'].append(row)
    names = {c['name'] for c in latest.values()}
    for want in ('GPSNMEA', 'IPCRTR'):
        if want not in names:
            report['reasons'].append('there is no %s channel in the table' % want)
    for c in latest.values():
        if c['role'] in ('nmea', 'ipc-router') and not c['decoded']:
            report['warnings'].append('channel %d (%s): its headers are not decoded (older layout or no FIFO '
                                      'item), so its moves cannot be seen' % (c['n'], c['name']))
    for c in linked:
        verdict = ROLES[c['role']][1]
        if verdict not in report['verdicts']:
            report['verdicts'].append(verdict)
        report['reasons'].append('channel %d (%s, %s) moves only while the fix runs: %s'
                                 % (c['n'], c['name'] or 'not listed', ROLES[c['role']][0],
                                    describe_moves(m_on.get(c['n']))))
    if not linked:
        watched_busy = [c for c in busy if c['role'] in WATCHED]
        if watched_busy:
            report['verdicts'].append('NOT-ATTRIBUTABLE')
            report['reasons'].append('nothing moves only with the fix; these move in both phases, so the '
                                     'location traffic may be among them: %s'
                                     % ', '.join('%d (%s)' % (c['n'], c['name'] or 'not listed') for c in watched_busy))
        else:
            report['verdicts'].append('NO-LOCATION-TRAFFIC')
            report['reasons'].append('no channel on a modem edge moves only while the fix runs; check that '
                                     'the fix really ran (satellites seen in the BB10 app) and repeat')
    report['after'] = after_rows(after, {c['n'] for c in linked}, latest, report['warnings'])
    return report


def after_rows(after, linked, bb10, warnings):
    rows = []
    if not after:
        return rows
    last = modem_channels(after[-1])
    m_after = phase_moves(after)
    for n in sorted(last):
        c = last[n]
        if n not in linked and c['role'] not in ('nmea', 'ipc-router'):
            continue
        row = {'n': n, 'name': c['name'], 'role': c['role'], 'state': state_text(c),
               'moves': describe_moves(m_after.get(n))}
        before = bb10.get(n)
        if before and before['decoded'] and c['decoded'] and before['modem']['state'] != c['modem']['state']:
            row['change'] = 'modem side %s on BB10, %s now' % (before['modem']['state'], c['modem']['state'])
        rows.append(row)
        if 'modem wrote' in (m_after.get(n) or {}):
            warnings.append('channel %d (%s): the modem still writes after the handoff; a fix BB10 started '
                            'may still be running, and nobody reads that FIFO' % (n, c['name'] or 'not listed'))
        if c['decoded'] and c['modem']['unread'] is not None and c['fifo'] and c['modem']['unread'] >= c['fifo'] - 64:
            warnings.append('channel %d (%s): the modem-to-AP FIFO is (nearly) full' % (n, c['name'] or 'not listed'))
    return rows


def render_channels(report):
    lines = ['verdict: %s' % ' '.join(report['verdicts'])]
    lines += ['  reason: %s' % r for r in report['reasons']]
    lines += ['  warning: %s' % w for w in report['warnings']]
    if report['channels']:
        lines.append('channels on a modem edge (location off -> fix running)')
        for r in report['channels']:
            lines.append('  %2d %-13s %-11s %-28s %s' % (r['n'], r['name'] or '(not listed)', r['role'],
                                                         r['class'], r['state']))
            lines.append('       off: %s; on: %s' % (r['off'], r['on']))
    if report['after']:
        lines.append('after the handoff')
        for r in report['after']:
            lines.append('  %2d %-13s %s; %s%s' % (r['n'], r['name'] or '(not listed)', r['state'], r['moves'],
                                                  '; ' + r['change'] if 'change' in r else ''))
    return '\n'.join(lines) + '\n'


def load(path):
    try:
        with open(path) as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise BadInput('%s: %s' % (os.path.basename(path), error.__class__.__name__))
    data = data if isinstance(data, list) else [data]
    if not all(isinstance(s, dict) for s in data):
        raise BadInput('%s: not a decoded modem-probe file' % os.path.basename(path))
    return data


def write_json(path, report):
    text = guarded(json.dumps(report, indent=1, sort_keys=True) + '\n')
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix='.gnss-report-')
    with os.fdopen(fd, 'w') as handle:
        handle.write(text)
    os.replace(tmp, path)


# ---------- markers ----------

def markers_report(paths):
    files = []
    for index, path in enumerate(paths, 1):
        base = os.path.basename(path)
        label = base if FILE_NAME.fullmatch(base) and not LONG_DIGITS.search(base) else 'file %d' % index
        try:
            size = os.path.getsize(path)
            if size > MAX_MARKER_FILE:
                files.append({'file': label, 'error': 'larger than 64 MiB, not read'})
                continue
            with open(path, 'rb') as handle:
                data = handle.read()
        except OSError as error:
            files.append({'file': label, 'error': error.__class__.__name__})
            continue
        groups = []
        for group, meaning, words in MARKERS:
            found = {w.decode('ascii'): data.count(w) for w in words if w in data}
            if found:
                groups.append({'group': group, 'meaning': meaning, 'found': found})
        files.append({'file': label, 'groups': groups})
    return files


def render_markers(files):
    lines = []
    for f in files:
        if 'error' in f:
            lines.append('%s: %s' % (f['file'], f['error']))
            continue
        lines.append('%s: %s' % (f['file'], ', '.join(g['group'] for g in f['groups']) or 'no marker'))
        for g in f['groups']:
            lines.append('  %-13s %s: %s' % (g['group'], g['meaning'],
                                             ' '.join('%s x%d' % kv for kv in sorted(g['found'].items()))))
    return '\n'.join(lines) + '\n'


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == 'markers':
        ap = argparse.ArgumentParser(prog='gnss-report.py markers')
        ap.add_argument('files', nargs='+', help='files to search (BB10 programs kept in local/)')
        args = ap.parse_args(argv[1:])
        files = markers_report(args.files)
        sys.stdout.write(guarded(render_markers(files)))
        return 0 if any(f.get('groups') for f in files) else 1
    if argv and argv[0] == 'channels':
        ap = argparse.ArgumentParser(prog='gnss-report.py channels')
        ap.add_argument('--off', action='append', default=[], help='decoded BB10 snapshots, location off')
        ap.add_argument('--on', action='append', default=[], help='decoded BB10 snapshots, a GNSS fix running')
        ap.add_argument('--after', action='append', default=[], help='decoded Linux snapshots after the handoff')
        ap.add_argument('-o', dest='output', help='also write the report to this JSON file')
        args = ap.parse_args(argv[1:])
        try:
            off = [s for p in args.off for s in load(p)]
            on = [s for p in args.on for s in load(p)]
            after = [s for p in args.after for s in load(p)]
        except BadInput as error:
            sys.stderr.write('gnss-report.py: %s\n' % error)
            return 2
        report = channels_report(off, on, after)
        sys.stdout.write(guarded(render_channels(report)))
        if args.output:
            write_json(args.output, report)
        return 1 if 'INCONCLUSIVE' in report['verdicts'] else 0
    sys.stderr.write(__doc__.split('\n\n', 2)[1] + '\n')
    return 2


if __name__ == '__main__':
    sys.exit(main())
