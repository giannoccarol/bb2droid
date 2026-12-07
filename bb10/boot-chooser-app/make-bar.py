#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Packages a native BB10 app as an unsigned development-mode BAR, the way the SDK's
"BlackBerry Elf BAR Packager 1.11" does with -devMode (com.qnx.bbt.nativepackager.BarNativePackager).

Why our own packager: the build then needs no BlackBerry SDK jar, and the format of a dev-mode BAR is small.
When given BAR packages made by the SDK packager, hosttest.sh checks that this script rebuilds each of them
byte for byte from that BAR's own descriptor and files.

Format (as the SDK packager writes it, reproduced here):
  - zip entries: META-INF/MANIFEST.MF, native/bar-descriptor.xml, then the assets in descriptor order;
    deflated, MS-DOS origin, version 2.0, no extra fields, no Unix mode bits.
  - manifest: LF line ends, blank line between groups, last line ends with LF.
  - Package-Author-Id / Package-Version-Id = "test" + base64url(text padded with spaces to 17 bytes), no '='.
  - Package-Id = Application-Id = "testDev_" + last 11 characters of the id ('.' -> '_') +
    8 hex digits of Java String.hashCode(id).
  - Archive-Asset-SHA-512-Digest = base64url(SHA-512), no '='. Qnx/Elf assets get "Archive-Asset-Type: Qnx/Elf".

usage: make-bar.py DESCRIPTOR STAGE_DIR OUT.bar [--date YYYY-MM-DD]
  DESCRIPTOR  bar-descriptor.xml (subset: id, name, description, versionNumber, buildId, author, platformArchitecture,
              icon/image, asset[@path,@entry,@type], permission[@system]); it is also packed as native/bar-descriptor.xml
  STAGE_DIR   holds every asset named by the descriptor (asset@path relative to it)
Prints the manifest's Package-Name, Package-Id and the dname (<Package-Name>.<Package-Id>).
"""
import base64
import hashlib
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

NS = '{http://www.qnx.com/schemas/application/1.0}'


def die(msg):
    sys.exit('make-bar: ' + msg)


def test_id(text):
    if len(text) > 17:
        die('%r is longer than 17 characters (the dev-mode id rule is only known up to 17)' % text)
    return 'test' + base64.urlsafe_b64encode(text.ljust(17).encode('ascii')).decode().rstrip('=')


def java_hash(s):
    h = 0
    for ch in s:
        h = (31 * h + ord(ch)) & 0xffffffff
    return h


def package_id(pid):
    if len(pid) < 11:
        die('id %r is shorter than 11 characters' % pid)
    return 'testDev_' + pid[-11:].replace('.', '_') + '%08x' % java_hash(pid)


def digest(data):
    return base64.urlsafe_b64encode(hashlib.sha512(data).digest()).decode().rstrip('=')


def zip_bytes(entries, date):
    """Zip laid out like java.util.zip.ZipOutputStream (the SDK packager): every entry deflated with a data
    descriptor, general purpose flags 0x808 (UTF-8 names + descriptor), 'made by' 2.0 FAT, external attributes 0,
    no extra fields. Local headers carry crc/sizes 0; the descriptor and the central directory carry them."""
    y, mo, d, h, mi, s = date
    dos_time = (h << 11) | (mi << 5) | (s // 2)
    dos_date = ((y - 1980) << 9) | (mo << 5) | d
    body, central = bytearray(), bytearray()
    for name, data in entries:
        bname = name.encode('utf-8')
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        comp = c.compress(data) + c.flush()
        crc = zlib.crc32(data) & 0xffffffff
        off = len(body)
        body += struct.pack('<IHHHHHIIIHH', 0x04034b50, 20, 0x808, 8, dos_time, dos_date, 0, 0, 0, len(bname), 0)
        body += bname + comp
        body += struct.pack('<IIII', 0x08074b50, crc, len(comp), len(data))
        central += struct.pack('<IHHHHHHIIIHHHHHII', 0x02014b50, 20, 20, 0x808, 8, dos_time, dos_date,
                               crc, len(comp), len(data), len(bname), 0, 0, 0, 0, 0, off)
        central += bname
    end = struct.pack('<IHHHHIIH', 0x06054b50, 0, 0, len(entries), len(entries), len(central), len(body), 0)
    return bytes(body + central + end)


def text(root, tag, required=True):
    el = root.find(NS + tag)
    if el is None or el.text is None or not el.text.strip():
        if required:
            die('descriptor has no <%s>' % tag)
        return None
    return el.text.strip()


def main(argv):
    args = list(argv)
    date = (2026, 12, 6, 0, 0, 0)
    if '--date' in args:
        i = args.index('--date')
        m = re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d):(\d\d))?', args[i + 1] if i + 1 < len(args) else '')
        if not m:
            die('--date YYYY-MM-DD[THH:MM:SS]')
        date = tuple(int(x or 0) for x in m.groups())
        y, mo, d, h, mi, sec = date
        if not (1980 <= y <= 2107 and 1 <= mo <= 12 and 1 <= d <= 31 and h <= 23 and mi <= 59 and sec <= 59):
            die('--date out of the zip (DOS) date range')
        del args[i:i + 2]
    if len(args) != 3:
        die('usage: make-bar.py DESCRIPTOR STAGE_DIR OUT.bar [--date YYYY-MM-DD[THH:MM:SS]]')
    desc_path, stage, out = args
    desc_bytes = open(desc_path, 'rb').read()
    root = ET.fromstring(desc_bytes)
    if root.tag != NS + 'qnx':
        die('not a BAR descriptor (root %s)' % root.tag)
    # Elements this packager understands. Anything else would be packed in the descriptor but have no effect on the
    # manifest, unlike the SDK packager: refuse instead of silently producing a different app.
    known = {'id', 'name', 'description', 'versionNumber', 'buildId', 'author', 'platformArchitecture', 'icon', 'asset',
             'permission', 'initialWindow'}
    for el in root:
        if el.tag[len(NS):] not in known or not el.tag.startswith(NS):
            die('descriptor element %s is not supported by make-bar.py' % el.tag)

    pid = text(root, 'id')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+', pid) or len(pid) > 50:
        die('bad id %r' % pid)
    name = text(root, 'name')
    if not re.fullmatch(r'[ -~]{1,30}', name):
        die('name must be 1..30 printable ASCII characters (a non-ASCII name is untested on the device)')
    description = text(root, 'description', required=False)
    if description is not None and not re.fullmatch(r'[ -~]{1,100}', description):
        die('description must be 1..100 printable ASCII characters')
    author = text(root, 'author')
    if not re.fullmatch(r'[ -~]{1,17}', author):
        die('author must be 1..17 printable ASCII characters')
    vnum = text(root, 'versionNumber')
    build = text(root, 'buildId')
    if not re.fullmatch(r'\d+\.\d+\.\d+', vnum) or not re.fullmatch(r'\d+', build):
        die('versionNumber must be a.b.c and buildId a number')
    version = vnum + '.' + build
    arch = text(root, 'platformArchitecture')
    if arch != 'armle-v7':
        die('platformArchitecture must be armle-v7')
    icon = None
    icon_el = root.find(NS + 'icon')
    if icon_el is not None:
        img = icon_el.find(NS + 'image')
        if img is None or not img.text:
            die('<icon> without <image>')
        icon = img.text.strip()

    assets = []
    entry = None
    for a in root.findall(NS + 'asset'):
        path = a.get('path')
        dest = (a.text or '').strip()
        if not path or dest != path or not re.fullmatch(r'[A-Za-z0-9_.-]+', path) or path == 'bar-descriptor.xml':
            die('asset must be a plain file name packed under its own name: %r -> %r' % (path, dest))
        if path in [p for p, _, _ in assets]:
            die('asset %s is listed twice' % path)
        typ = a.get('type')
        if typ not in (None, 'Qnx/Elf'):
            die('asset type %r not supported' % typ)
        if a.get('entry') == 'true':
            if entry or typ != 'Qnx/Elf':
                die('exactly one entry asset of type Qnx/Elf is needed')
            entry = path
        data = open(os.path.join(stage, path), 'rb').read()
        if typ == 'Qnx/Elf' and (data[:4] != b'\x7fELF' or b'/usr/lib/ldqnx.so.2' not in data[:4096]):
            die('%s is not a QNX ELF (no ldqnx.so.2 interpreter)' % path)
        assets.append((path, data, typ))
    if not entry:
        die('no entry asset')
    if icon and icon not in [p for p, _, _ in assets]:
        die('icon %s is not an asset' % icon)

    user_actions, system_actions = [], []
    for p in root.findall(NS + 'permission'):
        v = (p.text or '').strip()
        if not re.fullmatch(r'[a-z_]+', v):
            die('bad permission %r' % v)
        (system_actions if p.get('system') == 'true' else user_actions).append(v)
    if 'run_native' not in system_actions:
        die('a native entry point needs <permission system="true">run_native</permission>')

    pkg = package_id(pid)
    lines = [
        'Archive-Manifest-Version: 1.5',
        'Archive-Created-By: BlackBerry Elf BAR Packager 1.11',
        '',
        'Package-Type: application',
        'Package-Author: ' + author,
        'Package-Author-Id: ' + test_id(author),
        'Package-Name: ' + pid,
        'Package-Id: ' + pkg,
        'Package-Version: ' + version,
        'Package-Version-Id: ' + test_id(version),
        'Package-Architecture: ' + arch,
        '',
        'Application-Name: ' + name,
        'Application-Id: ' + pkg,
        # Without <description> the SDK packager repeats the name (checked against the four SDK BARs); with one it
        # writes the description. The installer shows it in the app details only.
        'Application-Description: ' + (description or name),
        'Application-Version: ' + version,
        'Application-Version-Id: ' + test_id(version),
        'Application-Requires-System: BlackBerry 10/10.0.9.0',
        'Application-Development-Mode: true',
        '',
        'Entry-Point-Name: ' + name,
        'Entry-Point-Key: e1',
        'Entry-Point: app/native/' + entry,
        'Entry-Point-Type: Qnx/Elf',
    ]
    if icon:
        lines.append('Entry-Point-Icon: native/' + icon)
    if user_actions:
        lines.append('Entry-Point-User-Actions: ' + ','.join(user_actions))
    lines.append('Entry-Point-System-Actions: ' + ','.join(system_actions))
    files = [('native/bar-descriptor.xml', desc_bytes, None)] + [('native/' + p, d, t) for p, d, t in assets]
    for zname, data, typ in files:
        lines.append('')
        lines.append('Archive-Asset-Name: ' + zname)
        lines.append('Archive-Asset-SHA-512-Digest: ' + digest(data))
        if typ == 'Qnx/Elf':
            lines.append('Archive-Asset-Type: Qnx/Elf')
    manifest = ('\n'.join(lines) + '\n').encode('ascii')

    tmp = out + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(zip_bytes([('META-INF/MANIFEST.MF', manifest)] + [(n, d) for n, d, _ in files], date))
    with zipfile.ZipFile(tmp) as z:
        bad = z.testzip()
        if bad:
            die('zip self-check failed at %s' % bad)
    os.replace(tmp, out)
    print('Package-Name: %s' % pid)
    print('Package-Id: %s' % pkg)
    print('dname: %s.%s' % (pid, pkg))


if __name__ == '__main__':
    main(sys.argv[1:])
