#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host tests of q20-update (fork; docs/update-from-android.md).

The phone is a folder (platform_host.cpp): the image files are ordinary files, and the stage is copied to made-up places of
userdata.img. What the program leaves is read by the real tool of the other side, bb10/emmc-update, built for this
computer: it takes the plan out of marker.img, checks every part, writes the images, and goes back with the plan for that.

    python3 -I test_update.py [test ...]        (run.sh does it)

Needs a C++ compiler and zlib. Not shown here: FIEMAP and O_DIRECT, which are the phone's (platform.cpp).
"""
import hashlib
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
UPDATE = os.path.dirname(HERE)
ROOT = os.path.normpath(os.path.join(HERE, *['..'] * 6))
EMMC_UPDATE = os.path.join(ROOT, 'bb10', 'emmc-update')
MIB = 1 << 20
PAGE = 4096
CERT = hashlib.sha256(b'the platform certificate').hexdigest()
OLD, NEW = '0.3.7-test', '0.3.8-test'
TOP = 'bb2droid-%s-standard-test-keys' % NEW
W = {}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def setUpModule():
    W['work'] = tempfile.mkdtemp(prefix='bb2droid-q20-update-')
    W['program'] = os.path.join(W['work'], 'q20-update')
    build = [os.environ.get('CXX', 'c++'), '-std=c++17', '-g', '-O1', '-Wall', '-Wextra', '-Werror', '-D_FILE_OFFSET_BITS=64',
             '-I' + os.path.join(HERE, 'shim'), '-I' + UPDATE, '-o', W['program'], os.path.join(UPDATE, 'q20-update.cpp'),
             os.path.join(UPDATE, 'zip.cpp'), os.path.join(HERE, 'platform_host.cpp'), '-lz', '-lpthread']
    # the program reads a file from the network as root: with the sanitizers where the compiler has them
    if subprocess.run(build + ['-fsanitize=address,undefined', '-fno-sanitize-recover=all'], stderr=subprocess.DEVNULL).returncode:
        print('(without the sanitizers)', file=sys.stderr)
        subprocess.run(build, check=True)
    # the parts of the images: random, so that nothing matches by chance
    maker = random.Random(20261224)
    W['system'], W['vendor'] = maker.randbytes(6 * MIB), maker.randbytes(2 * MIB)
    W['fresh'] = maker.randbytes(8 * MIB)


def tearDownModule():
    shutil.rmtree(W['work'])


def changed(data, *spans):
    """The image with other bytes in [from, to) of each span."""
    data = bytearray(data)
    for start, end in spans:
        data[start:end] = W['fresh'][start:end]
    return bytes(data)


class Phone:
    """A fake phone: the folder that $Q20_HOST names."""
    # four places in userdata.img, not in order; the last one takes the rest
    LAYOUT = [(40 * MIB, 300 * PAGE), (PAGE, 77 * PAGE), (90 * MIB, 1000 * PAGE), (20 * MIB, 64 * MIB)]

    def __init__(self, name, have='release=%s flavour=standard update=1 last=none' % OLD, system=None, vendor=None):
        self.root = tempfile.mkdtemp(prefix=name + '-', dir=W['work'])
        self.old = [system or W['system'], vendor or W['vendor']]
        os.makedirs(self.path('data/app'))
        self.write('emmc/system.img', self.old[0])
        self.write('emmc/vendor.img', self.old[1])
        self.write('emmc/marker.img', bytes(MIB))
        with open(self.path('emmc/userdata.img'), 'wb') as data:
            data.truncate(128 * MIB)
        self.layout(self.LAYOUT)
        self.have(have)
        self.write('ask', ('#!/bin/sh\necho "$@" >> %s/asked\n' % self.root).encode())
        os.chmod(self.path('ask'), 0o755)

    def path(self, name):
        return os.path.join(self.root, name)

    def write(self, name, data):
        os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
        with open(self.path(name), 'wb') as target:
            target.write(data)

    def read(self, name):
        with open(self.path(name), 'rb') as source:
            return source.read()

    def layout(self, pieces, name='layout'):
        self.write(name, ''.join('%d %d\n' % piece for piece in pieces).encode())

    def have(self, line):
        """Sector 3 of marker.img, as BB10 writes it."""
        with open(self.path('emmc/marker.img'), 'r+b') as marker:
            marker.seek(3 * 512)
            marker.write((('b2dhave v1 ' + line + '\n') if line else '').encode().ljust(512, b'\0'))

    def run(self, what, status=0):
        done = subprocess.run([W['program'], what], env=dict(os.environ, Q20_HOST=self.root), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        output = done.stdout.decode('utf-8', 'replace')
        if status is not None and done.returncode != status:
            raise AssertionError('q20-update %s: exit %d\n%s' % (what, done.returncode, output))
        return output

    def request(self, text, status=0):
        self.number = getattr(self, 'number', 0) + 1
        self.write('data/app/request', ('%d %s\n' % (self.number, text)).encode())
        output = self.run('serve', status)
        assert not os.path.exists(self.path('data/app/request'))
        return output

    def status(self):
        return dict(line.split(' ', 1) for line in self.read('data/status').decode().splitlines())

    def left(self):
        """What lies in the folder, without what is always there."""
        return sorted(set(os.listdir(self.path('data'))) - {'app', 'lock', 'status'})

    # ---- the package

    def package(self, system=None, vendor=None, small=None, listed=None, **more):
        """app/package.zip: the images, the small files, and the list. more: see zip_of()."""
        self.new = [system or W['system'], vendor or W['vendor']]
        self.small = small or {'common.sh': b'# common\n' * 40, 'update.sh': b'# the worker\n' * 900,
                               'boot-emmc.bundle': W['fresh'][:3 * MIB + 77]}
        files = {'release/system.img': self.new[0], 'release/vendor-emmc.img': self.new[1]}
        files.update(('parts/' + name, data) for name, data in self.small.items())
        files['android-update.txt'] = listed if listed is not None else self.listing()
        self.zip_of(files, **more)

    def listing(self, release=NEW, flavour='standard', device='classic', cert=CERT, change=None):
        lines = ['BB2DROID-PACKAGE 1', 'release %s %s' % (release, flavour), 'device ' + device, 'cert ' + cert,
                 'image system release/system.img %d %s' % (len(self.new[0]), sha256(self.new[0])),
                 'image vendor release/vendor-emmc.img %d %s' % (len(self.new[1]), sha256(self.new[1]))]
        lines += ['file %s parts/%s %d %s' % (name, name, len(data), sha256(data)) for name, data in self.small.items()]
        if change:
            lines = change(lines)
        return ('\n'.join(lines + ['end %d' % len(lines)]) + '\n').encode()

    def zip_of(self, files, top=TOP, method=zipfile.ZIP_DEFLATED, change=None):
        with zipfile.ZipFile(self.path('data/app/package.zip'), 'w', method, compresslevel=1) as archive:
            for name, data in sorted(files.items()):
                archive.writestr(top + '/' + name, data)
        if change:
            self.write('data/app/package.zip', change(self.read('data/app/package.zip')))

    # ---- BB10's side

    def bb10(self, *arguments, status=0):
        """bb10/emmc-update, built for this phone's folder."""
        if not os.path.exists(self.path('emmc-update')):
            os.makedirs(self.path('stage'))
            shim = os.path.join(EMMC_UPDATE, 'hosttest', 'shim')
            subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-Wno-unused-function',
                            '-DEMMC_DIR="%s"' % self.path('emmc'), '-DSTAGE_DIR="%s"' % self.path('stage'), '-I', shim, '-I',
                            os.path.join(ROOT, 'devices', 'classic', 'bb10'), '-include', os.path.join(shim, 'shim.h'),
                            os.path.join(EMMC_UPDATE, 'emmc-update.c'), '-o', self.path('emmc-update')], check=True)
        done = subprocess.run([self.path('emmc-update')] + list(arguments), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = done.stdout.decode('utf-8', 'replace')
        if done.returncode != status:
            raise AssertionError('emmc-update %s: exit %d\n%s' % (' '.join(arguments), done.returncode, output[-3000:]))
        return output

    def images(self):
        return [self.read('emmc/system.img'), self.read('emmc/vendor.img')]


class Case(unittest.TestCase):
    def ready(self, phone, *spans, **more):
        """A phone with a prepared update that changes these spans of the system image."""
        phone.package(system=changed(W['system'], *spans or [(0, 10)]), **more)
        phone.request('prepare ' + CERT)
        self.assertEqual(phone.status()['state'], 'ready')
        return phone

    def refused(self, phone, why, request='prepare ' + CERT, **more):
        """Prepare is refused: this reason, nothing left behind, nothing touched outside the folder."""
        before = phone.images(), phone.read('emmc/marker.img')
        output = phone.request(request, status=1)
        status = phone.status()
        self.assertEqual((status['state'], status['why']), ('failed', why), output)
        for word, value in more.items():
            self.assertEqual(status.get(word), value, output)
        self.assertEqual(phone.left(), [], output)
        # the package stays only when the same one may do another time
        self.assertEqual(os.path.lexists(phone.path('data/app/package.zip')),
                         why not in ('package', 'device', 'flavour', 'cert', 'same', 'size', 'damaged'), output)
        self.assertEqual((phone.images(), phone.read('emmc/marker.img')), before)
        self.assertFalse(os.path.exists(phone.path('asked')))
        return status


class Whole(Case):
    def test_from_the_package_to_the_new_images_and_back(self):
        """The other side is BB10's own tool: the plan is taken from marker.img, all parts are checked, both images
        written, and the way back brings the old ones."""
        spans = [(0, 5), (3 * PAGE, 3 * PAGE + 1), (MIB - 1, MIB + 1), (2 * MIB, 4 * MIB + 100), (6 * MIB - 1, 6 * MIB)]
        phone = Phone('whole')
        phone.package(system=changed(W['system'], *spans), vendor=changed(W['vendor'], (700000, 700001)))
        output = phone.request('prepare ' + CERT)
        status = phone.status()
        self.assertEqual({name: status.get(name) for name in ('state', 'from', 'to', 'flavour', 'request', 'why', 'step')},
                         {'state': 'ready', 'from': OLD, 'to': NEW, 'flavour': 'standard', 'request': '1', 'why': None,
                          'step': None}, output)
        self.assertEqual(phone.left(), ['plan', 'stage.img'])
        self.assertEqual(phone.images(), phone.old, 'nothing but the folder was touched')
        self.assertEqual(phone.read('emmc/marker.img')[64 * 512:], bytes(MIB - 64 * 512))
        self.assertFalse(os.path.exists(phone.path('asked')))
        self.assertTrue(os.path.exists(phone.path('data/app/package.zip')))
        # only what changed is in the stage, twice, with the small files and the place for the plan of the way back
        self.assertLess(len(phone.read('data/stage.img')), 2 * 2.2 * MIB + 3.2 * MIB + MIB)

        header = phone.read('emmc/marker.img')[:64 * 512]
        phone.request('install')
        self.assertEqual(phone.status()['state'], 'asked')
        plan = phone.read('data/plan')
        self.assertEqual(phone.read('asked').decode(), 'update %s %d\n' % (sha256(plan), len(plan)))
        marker = phone.read('emmc/marker.img')
        self.assertEqual(marker[:64 * 512], header, 'the request itself is q20-boot.sh\'s')
        self.assertEqual(marker[64 * 512:], plan.ljust(MIB - 64 * 512, b'\0'))

        there, back = phone.path('stage/plan'), phone.path('stage/undo.plan')
        phone.bb10('plan', str(len(plan)), sha256(plan), there)
        phone.bb10('check', there)
        for name, data in phone.small.items():
            phone.bb10('extract', there, name, phone.path('stage/' + name))
            self.assertEqual(phone.read('stage/' + name), data, name)
        phone.bb10('extract', there, 'undo.plan', back)
        phone.bb10('apply', there)
        self.assertEqual(phone.images(), phone.new)
        phone.bb10('check', back)
        phone.bb10('apply', back)
        self.assertEqual(phone.images(), phone.old)
        lines = phone.read('stage/undo.plan').decode().splitlines()
        self.assertEqual(lines[1:3], ['from ' + NEW, 'to %s standard' % OLD])

    def test_changes_everywhere(self):
        """More places than a plan may name: close ones go together, and it still ends in the same images."""
        # every tenth page differs: with single pages that would be 26 runs a MiB
        spans = [(at, at + 3) for at in range(0, 6 * MIB, 10 * PAGE)]
        phone = self.ready(Phone('everywhere'), *spans)
        runs = [line for line in phone.read('data/plan').decode().splitlines() if line.startswith('run ')]
        self.assertGreater(len(runs), 100)
        self.assertLessEqual(len(runs), 4096)
        phone.bb10('check', phone.path('data/plan'))
        phone.bb10('apply', phone.path('data/plan'))
        self.assertEqual(phone.images(), phone.new)

    def test_the_limit_of_a_plan(self):
        """The whole system is 1328 MiB on the phone: three parts for each MiB, whatever changes."""
        with open(os.path.join(UPDATE, 'q20-update.cpp'), encoding='utf-8') as source:
            text = source.read()
        self.assertIn('std::max<size_t>(1, kMaxRuns / chunks)', text)
        self.assertLessEqual(4096 // 1328 * 1328, 4096)
        with open(os.path.join(EMMC_UPDATE, 'emmc-update.c'), encoding='utf-8') as source:
            other = source.read()
        for ours, theirs in (('kMaxRuns = 4096', 'MAX_RUNS 4096'), ('kMaxPieces = 4096', 'MAX_PIECES 4096'),
                             ('kMaxFiles = 32', 'MAX_SMALL 32'), ('kMaxName = 47', 'NAME_LEN 48'),
                             ('kMaxFile = 16 << 20', 'SMALL_MAX (16u * 1024u * 1024u)'), ('kChunk = 1 << 20', 'CHUNK (1024u * 1024u)'),
                             ('kPlanAt = 64 * kSector', 'PLAN_AT (64u * SECTOR)')):
            self.assertIn(ours, text)
            self.assertIn('#define ' + theirs, other)

    def test_stored_and_small(self):
        """A zip that does not pack, files of one byte and of exactly one page, an image that does not change."""
        phone = Phone('stored')
        phone.package(system=changed(W['system'], (5 * MIB, 5 * MIB + 1)), method=zipfile.ZIP_STORED,
                      small={'one': b'1', 'page': W['fresh'][:PAGE], 'page-and-one': W['fresh'][:PAGE + 1]})
        phone.request('prepare ' + CERT)
        plan = phone.path('data/plan')
        self.assertNotIn('\nrun vendor ', phone.read('data/plan').decode())
        phone.bb10('check', plan)
        for name, data in phone.small.items():
            phone.bb10('extract', plan, name, phone.path('stage/' + name))
            self.assertEqual(phone.read('stage/' + name), data, name)
        phone.bb10('apply', plan)
        self.assertEqual(phone.images(), phone.new)

    def test_the_same_images(self):
        """A release that brings only another kernel or another boot chooser: no part of an image, and both plans hold."""
        phone = Phone('same-images')
        phone.package()
        phone.request('prepare ' + CERT)
        self.assertEqual(phone.status()['state'], 'ready')
        there, back = phone.path('data/plan'), phone.path('stage/undo.plan')
        self.assertNotIn('\nrun ', phone.read('data/plan').decode())
        phone.bb10('check', there)
        phone.bb10('extract', there, 'undo.plan', back)
        for plan in (there, back):
            phone.bb10('check', plan)
            phone.bb10('apply', plan)
        self.assertEqual(phone.images(), phone.old)

    def test_a_second_preparation_starts_anew(self):
        phone = self.ready(Phone('again'), (0, 5))
        first = phone.read('data/plan')
        self.ready(phone, (MIB, 2 * MIB))
        self.assertNotEqual(phone.read('data/plan'), first)
        phone.bb10('check', phone.path('data/plan'))


class Refusals(Case):
    def test_nothing_asked(self):
        """The property that starts the program can be set by anyone; without the app's request nothing happens."""
        phone = Phone('nothing')
        phone.package()
        phone.run('serve', status=1)
        for text in (b'', b'prepare\n', b'x prepare ' + CERT.encode() + b'\n', b'-1 clear\n', b'7\n'):
            phone.write('data/app/request', text)
            phone.run('serve', status=1)
        self.assertFalse(os.path.exists(phone.path('data/status')))
        os.symlink(phone.path('elsewhere'), phone.path('data/app/request'))
        phone.write('elsewhere', b'1 clear\n')
        phone.run('serve', status=1)
        self.assertFalse(os.path.exists(phone.path('data/status')))
        self.assertEqual(subprocess.run([W['program']], stderr=subprocess.DEVNULL).returncode, 64)
        self.assertEqual(subprocess.run([W['program'], 'prepare'], stderr=subprocess.DEVNULL).returncode, 64)

    def test_not_for_this_phone(self):
        for why, listing, more in (
                ('flavour', {'flavour': 'dev'}, {}), ('device', {'device': 'passport'}, {}),
                ('cert', {'cert': sha256(b'other keys')}, {'to': NEW}), ('same', {'release': OLD}, {'from': OLD, 'to': OLD})):
            phone = Phone('not-for-' + why)
            phone.package()
            phone.package(listed=phone.listing(**listing))
            self.refused(phone, why, **more)
        phone.package()
        self.refused(phone, 'cert', request='prepare')
        self.refused(phone, 'cert', request='prepare ' + CERT[:63])

    def test_the_installed_release(self):
        """Without BB10's line, or with one that says it cannot do it."""
        for why, have in (('have', ''), ('have', 'release= flavour=standard update=1 last=none'),
                          ('have', 'release=../x flavour=standard update=1 last=none'),
                          ('old', 'release=%s flavour=standard update=0 last=none' % OLD)):
            phone = Phone('have', have=have)
            phone.package()
            self.refused(phone, why)
        os.unlink(phone.path('emmc/marker.img'))
        phone.request('prepare ' + CERT, status=1)
        self.assertEqual(phone.status()['why'], 'have')

    def test_images_of_another_size(self):
        phone = Phone('size')
        phone.package(system=W['system'] + bytes(MIB))
        self.refused(phone, 'size')
        phone.package(vendor=W['vendor'][:MIB])
        self.refused(phone, 'size')

    def test_malformed_lists(self):
        phone = Phone('lists')
        phone.package()

        def of(i, line):
            return lambda lines: lines[:i] + ([line] if line is not None else []) + lines[i + 1:]
        name = 'file %s parts/common.sh 360 ' + sha256(phone.small['common.sh'])
        cases = [of(0, 'BB2DROID-PACKAGE 2'), of(1, None), of(3, None), of(4, None), of(5, None),
                 of(1, 'release ../../etc standard'), of(1, 'release %s' % NEW), of(3, 'cert ' + CERT.upper()),
                 lambda lines: lines[:4] + [lines[5], lines[4]] + lines[6:], lambda lines: lines[:6],
                 lambda lines: lines + [lines[6]], lambda lines: lines + ['extra 1'], lambda lines: lines + [''],
                 of(6, name % 'undo.plan'), of(6, name % '.hidden'), of(6, name % 'a/b'), of(6, name % ('x' * 48)),
                 of(6, (name % 'common.sh').replace(' 360 ', ' 361 ')), of(6, (name % 'common.sh').replace(' 360 ', ' 0360 ')),
                 of(6, (name % 'common.sh').replace('parts/', '../')), of(6, name % 'common.sh' + ' x'),
                 lambda lines: lines + [('file f%d ' % i) + lines[6].split(' ', 2)[2] for i in range(29)]]
        for case in cases:
            phone.package(listed=phone.listing(change=case))
            self.refused(phone, 'package')
        for text in (b'', b'\n', phone.listing()[:-1], phone.listing() + b'\n', phone.listing().replace(b'end 9', b'end 8'),
                     b'x' * 70000):
            phone.package(listed=text)
            self.refused(phone, 'package')
        # one file more than the ones it has, up to the last place, which the way back needs
        phone.package(listed=phone.listing(change=lambda lines: lines + [
            ('file f%d ' % i) + lines[6].split(' ', 2)[2] for i in range(28)]))
        phone.request('prepare ' + CERT)
        phone.bb10('check', phone.path('data/plan'))

    def test_damaged_packages(self):
        phone = Phone('damaged')
        phone.package()
        good = phone.listing()
        listed = {'image': good.replace(sha256(phone.new[0]).encode(), sha256(b'').encode()),
                  'small': good.replace(sha256(phone.small['update.sh']).encode(), sha256(b'').encode())}
        for text in listed.values():
            phone.package(listed=text)
            self.refused(phone, 'damaged')
        phone.package()
        whole = phone.read('data/app/package.zip')
        # a bit in the middle of the packed system image, which does not pack: inflate may go on, the sum does not
        for at in (len(whole) // 2, len(whole) // 3):
            phone.write('data/app/package.zip', whole[:at] + bytes([whole[at] ^ 16]) + whole[at + 1:])
            self.refused(phone, 'damaged')

    def test_other_zips(self):
        """What is no zip of a release is refused before anything is written."""
        phone = Phone('zips')
        phone.package()
        whole = phone.read('data/app/package.zip')
        end = whole.rindex(b'PK\5\6')
        start = struct.unpack('<L', whole[end + 16:end + 20])[0]
        assert whole[start:start + 4] == b'PK\1\2'

        def patched(at, how, *values):
            size = struct.calcsize(how)
            return whole[:at] + struct.pack(how, *values) + whole[at + size:]
        second = whole.index(b'PK\1\2', start + 4)
        cases = {
            'empty': b'', 'short': whole[:21], 'cut': whole[:-1], 'half': whole[:len(whole) // 2], 'text': b'x' * 1000,
            'longer': whole + b'x', 'disk': patched(end + 4, '<H', 1), 'entries on other disks': patched(end + 8, '<H', 1),
            'fewer entries': patched(end + 8, '<HH', 2, 2), 'more entries': patched(end + 8, '<HH', 90, 90),
            'zip64': patched(end + 8, '<HHLL', 0xffff, 0xffff, 0xffffffff, 0xffffffff), 'far directory': patched(end + 16, '<L', end),
            'long directory': patched(end + 12, '<L', end), 'encrypted': patched(start + 8, '<H', 1),
            'other method': patched(start + 10, '<H', 12), 'zip64 size': patched(start + 24, '<L', 0xffffffff),
            'long name': patched(start + 28, '<H', 0xffff), 'header behind the directory': patched(start + 42, '<L', end),
            'other signature': patched(second, '<L', 0), 'zero in the name': patched(second + 60, '<B', 0),
        }
        for name, data in cases.items():
            phone.write('data/app/package.zip', data)
            self.refused(phone, 'package')
        for name, files in {'two folders': {'a': b'1'}, 'no list': None}.items():
            phone.package()
            with zipfile.ZipFile(phone.path('data/app/package.zip'), 'a') as archive:
                if files:
                    archive.writestr('elsewhere/a', b'1')
            if not files:
                phone.zip_of({'release/system.img': phone.new[0]})
            self.refused(phone, 'package')
        phone.package()
        os.rename(phone.path('data/app/package.zip'), phone.path('package.zip'))
        self.refused(phone, 'package')
        os.symlink(phone.path('package.zip'), phone.path('data/app/package.zip'))
        self.refused(phone, 'package')

    def test_an_entry_that_lies_about_itself(self):
        """Sizes and headers of an entry that do not agree with its data."""
        phone = Phone('lies')
        for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            phone.package(method=method)
            whole = phone.read('data/app/package.zip')
            with zipfile.ZipFile(phone.path('data/app/package.zip')) as archive:
                info = archive.getinfo(TOP + '/release/system.img')
            entry = whole.index(b'PK\1\2', whole.rindex(b'PK\5\6') - 2000)
            while whole[entry + 46:entry + 46 + len(info.filename)] != info.filename.encode():
                entry = whole.index(b'PK\1\2', entry + 4)
            for at, value in ((entry + 20, info.compress_size - 1000), (entry + 20, info.compress_size + 1),
                              (info.header_offset, 0), (info.header_offset + 30, 0x41414141),
                              (entry + 42, info.header_offset + 1)):
                phone.write('data/app/package.zip', whole[:at] + struct.pack('<L', value) + whole[at + 4:])
                self.refused(phone, 'damaged')

    def test_space(self):
        """Not enough: it says how much more, and with exactly that much it goes."""
        phone = Phone('space')
        phone.package(system=changed(W['system'], (0, 3 * MIB)))
        spare = 128 * MIB
        phone.write('space', b'%d' % (spare + 2 * MIB))
        need = int(self.refused(phone, 'space')['need'])
        self.assertGreater(need, 6)
        phone.write('space', b'%d' % (spare + (2 + need - 2) * MIB))
        self.assertEqual(self.refused(phone, 'space')['need'], '2')
        phone.write('space', b'%d' % (spare + (2 + need) * MIB))
        phone.request('prepare ' + CERT)
        self.assertEqual(phone.status()['state'], 'ready')
        phone.write('space', b'1000')
        self.refused(phone, 'space')

    def test_places(self):
        """A stage with holes, in too many pieces, that moves, or that does not read back."""
        phone = Phone('places')
        phone.package()
        phone.layout([(0, MIB)])
        self.refused(phone, 'scattered')
        phone.layout([(at * 2 * PAGE, PAGE) for at in range(5000)])
        phone.package(system=W['fresh'][:6 * MIB])
        self.refused(phone, 'scattered')
        phone.layout(Phone.LAYOUT)
        phone.layout(Phone.LAYOUT[::-1], 'layout.next')
        self.refused(phone, 'moved')
        os.unlink(phone.path('layout.next'))
        phone.write('rot', b'%d' % (40 * MIB + 5000))
        self.refused(phone, 'read')
        os.unlink(phone.path('rot'))
        phone.request('prepare ' + CERT)
        # between the preparation and the restart
        phone.layout(Phone.LAYOUT[::-1])
        phone.request('install', status=1)
        self.assertEqual((phone.status()['state'], phone.status()['why']), ('ready', 'moved'))
        self.assertFalse(os.path.exists(phone.path('asked')))
        self.assertEqual(phone.read('emmc/marker.img')[64 * 512:], bytes(MIB - 64 * 512))

    def test_the_app_stops_it(self):
        phone = Phone('stop')
        phone.package(system=W['fresh'][:6 * MIB])
        phone.write('data/app/stop', b'')
        self.refused(phone, 'stopped')

    def test_one_at_a_time(self):
        phone = Phone('lock')
        phone.package()
        holder = subprocess.Popen(['python3', '-I', '-c', 'import fcntl, sys, time\n'
                                   'lock = open(sys.argv[1], "w")\nfcntl.flock(lock, fcntl.LOCK_EX)\n'
                                   'print("ok", flush=True)\ntime.sleep(60)', phone.path('data/lock')], stdout=subprocess.PIPE)
        holder.stdout.readline()
        try:
            phone.write('data/app/request', b'1 prepare ' + CERT.encode())
            phone.run('serve', status=1)
            self.assertTrue(os.path.exists(phone.path('data/app/request')))
        finally:
            holder.kill()
            holder.communicate()
        phone.run('serve')


class Life(Case):
    """The states between two starts of Android."""

    def asked(self, name):
        phone = self.ready(Phone(name), (0, 5))
        phone.request('install')
        return phone

    def test_installed_and_confirmed(self):
        phone = self.asked('confirmed')
        phone.have('release=%s flavour=standard update=1 last=ok' % NEW)
        phone.run('boot')
        self.assertEqual(phone.status()['state'], 'installed')
        self.assertEqual(phone.left(), ['plan', 'stage.img'], 'the way back is still there')
        # until this start is confirmed nothing takes it away
        for request in ('prepare ' + CERT, 'clear'):
            phone.request(request, status=1)
            self.assertEqual((phone.status()['state'], phone.status()['why']), ('installed', 'trial'))
            self.assertEqual(phone.left(), ['plan', 'stage.img'])
        # a start that is not confirmed, and the next one
        phone.run('boot')
        self.assertEqual(phone.status()['state'], 'installed')
        phone.run('confirm')
        status = phone.status()
        self.assertEqual((status['state'], status['from'], status['to']), ('done', OLD, NEW))
        self.assertEqual(phone.left(), [])
        self.assertFalse(os.path.exists(phone.path('data/app/package.zip')))
        for what in ('boot', 'confirm'):
            phone.run(what)
            self.assertEqual(phone.status()['state'], 'done')
        phone.request('clear')
        self.assertEqual(phone.status(), {'state': 'none', 'request': str(phone.number)})

    def test_undone(self):
        phone = self.asked('undone')
        phone.have('release=%s flavour=standard update=1 last=undone' % OLD)
        phone.run('boot')
        self.assertEqual((phone.status()['state'], phone.status()['to']), ('undone', NEW))
        self.assertEqual(phone.left(), [])
        self.assertFalse(os.path.exists(phone.path('data/app/package.zip')))
        phone.run('confirm')
        self.assertEqual(phone.status()['state'], 'undone')

    def test_refused_by_bb10(self):
        """BB10 did not put it in place: the prepared update is still good for another try."""
        phone = self.asked('refused')
        phone.run('boot')
        self.assertEqual((phone.status()['state'], phone.status()['note']), ('ready', 'refused'))
        phone.run('confirm')
        self.assertEqual(phone.left(), ['plan', 'stage.img'])
        phone.request('install')
        self.assertEqual(phone.status()['state'], 'asked')
        self.assertNotIn('note', phone.status())
        self.assertEqual(len(phone.read('asked').splitlines()), 2)

    def test_the_computer_was_here(self):
        phone = self.asked('computer')
        phone.have('release=0.3.9-test flavour=standard update=1 last=none')
        phone.run('boot')
        self.assertEqual(phone.status(), {'state': 'none'})
        self.assertEqual(phone.left(), [])
        # or it was here before the user went on
        phone = self.ready(Phone('computer-ready'), (0, 5))
        phone.have('release=0.3.9-test flavour=standard update=1 last=none')
        phone.request('install', status=1)
        self.assertEqual((phone.status()['state'], phone.status()['why']), ('ready', 'have'))

    def test_given_up(self):
        phone = self.ready(Phone('given-up'), (0, 5))
        phone.request('clear')
        self.assertEqual(phone.left(), [])
        self.assertEqual(os.listdir(phone.path('data/app')), [])
        self.assertFalse(os.path.exists(phone.path('asked')))
        phone.request('install', status=1)
        self.assertEqual((phone.status()['state'], phone.status()['why']), ('none', 'nothing'))
        # after BB10 was asked the request goes as well
        phone = self.asked('given-up-later')
        phone.request('clear')
        self.assertEqual(phone.read('asked').decode().splitlines()[-1], 'check')
        self.assertEqual(phone.status()['state'], 'none')

    def test_marker_trouble(self):
        """Without the plan or the request in marker.img the update stays prepared, and the app is told."""
        phone = self.ready(Phone('marker'), (0, 5))
        phone.write('ask', b'#!/bin/sh\nexit 1\n')
        phone.request('install', status=1)
        self.assertEqual((phone.status()['state'], phone.status()['why']), ('ready', 'marker'))
        self.assertEqual(phone.left(), ['plan', 'stage.img'])

    def test_android_goes_down_meanwhile(self):
        """Killed in the middle: the next start finds it and says so."""
        phone = Phone('killed')
        phone.package(system=W['fresh'][:6 * MIB])
        phone.write('data/app/request', b'1 prepare ' + CERT.encode())
        # the first look at the places waits for a reader of this pipe, so the stage is there and the plan is not
        os.unlink(phone.path('layout'))
        os.mkfifo(phone.path('layout'))
        run = subprocess.Popen([W['program'], 'serve'], env=dict(os.environ, Q20_HOST=phone.root), stderr=subprocess.DEVNULL)
        for _ in range(600):
            if os.path.exists(phone.path('data/stage.img')) and len(phone.read('data/stage.img')) > 15 * MIB:
                break
            time.sleep(0.05)
        run.kill()
        run.wait()
        self.assertEqual(phone.status()['state'], 'working')
        self.assertTrue(re.match(r'(compare|check) \d+ 8\Z', phone.status()['step']), phone.status())
        phone.run('boot')
        self.assertEqual((phone.status()['state'], phone.status()['why']), ('failed', 'stopped'))
        self.assertEqual(phone.left(), [])
        self.assertTrue(os.path.exists(phone.path('data/app/package.zip')), 'the download is not lost')
        phone.run('boot')
        self.assertEqual(phone.status()['state'], 'failed')
        self.assertFalse(os.path.exists(phone.path('data/app/package.zip')), 'but it does not stay for ever')

    def test_a_status_from_elsewhere(self):
        """The file is root's own; a damaged one is no request."""
        phone = Phone('status')
        for text in (b'', b'\n\n', b'state', b'state \n', b'nonsense nonsense\n', b'\0' * 100, b'x' * 5000):
            phone.write('data/status', text)
            phone.run('boot')
            phone.run('confirm')
        phone.package()
        phone.request('prepare ' + CERT)


if __name__ == '__main__':
    unittest.main(verbosity=1)
