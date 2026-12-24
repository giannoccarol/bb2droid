#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of emmc-update: cases.py <the tool built against shim/shim.h>.

A fake phone under /t/phone: userdata.img holds a stage scattered over it, system.img and vendor.img are old. The boot
bundles are made here, and `fill` is compared with the installer's own fill_slot() (installer/lib/emmc.py).
"""
import hashlib
import importlib.util
import os
import random
import shutil
import struct
import subprocess
import sys
import unittest

TOOL = sys.argv.pop(1)
PHONE = '/t/phone'
EMMC = PHONE + '/emmc'
STAGE = PHONE + '/stage'
MIB = 1 << 20
SYSTEM = 6 * MIB
VENDOR = 2 * MIB
USERDATA = 40 * MIB

spec = importlib.util.spec_from_file_location('emmc', '/installer/lib/emmc.py')
emmclib = importlib.util.module_from_spec(spec)
spec.loader.exec_module(emmclib)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    with open(path, 'wb') as fh:
        fh.write(data)


def read(path):
    with open(path, 'rb') as fh:
        return fh.read()


class Case(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(PHONE, ignore_errors=True)
        os.makedirs(EMMC)
        os.makedirs(STAGE)
        rng = random.Random(7)
        self.old = {'system': rng.randbytes(SYSTEM), 'vendor': rng.randbytes(VENDOR)}
        self.new = {name: bytearray(data) for name, data in self.old.items()}
        # what the update changes: (image, offset, length)
        self.changes = [('system', 0, MIB), ('system', 2 * MIB + 512, 5120), ('system', 5 * MIB, MIB),
                        ('vendor', MIB - 512, 1024)]
        for name, at, size in self.changes:
            self.new[name][at:at + size] = rng.randbytes(size)
        self.new = {name: bytes(data) for name, data in self.new.items()}
        self.small = [('boot.bundle', rng.randbytes(3 * MIB + 77)), ('step.sh', b'echo hello\n')]
        self.build(rng)

    def build(self, rng):
        """The stage, its place in userdata.img (pieces out of order, foreign bytes around them) and the plan."""
        stage = bytearray()
        self.runs = []
        for name, at, size in self.changes:
            data = self.new[name][at:at + size]
            self.runs.append([name, at, size, len(stage), sha(data)])
            stage += data
        self.files = []
        for name, data in self.small:
            self.files.append([name, len(data), len(stage), sha(data)])
            stage += data + bytes(-len(data) % 512)
        self.stage = bytes(stage)
        userdata = bytearray(rng.randbytes(USERDATA))
        self.pieces = []
        at, place = 0, [30 * MIB, 4096, 20 * MIB, 12 * MIB + 512]
        sizes = [MIB + 512, 700 * 1024, 2 * MIB]
        for index, start in enumerate(place):
            size = sizes[index] if index < len(sizes) else len(stage) - at
            self.pieces.append([at, start, size])
            userdata[start:start + size] = stage[at:at + size]
            at += size
        assert at == len(stage)
        write(EMMC + '/userdata.img', userdata)
        for name, data in self.old.items():
            write(EMMC + '/%s.img' % name, data)
        self.images = [[name, len(self.new[name]), sha(self.new[name])] for name in ('system', 'vendor')]
        self.plan()

    def text(self):
        lines = ['BB2DROID-UPDATE 1', 'from 0.3.6-testkeys', 'to 0.3.7-testkeys standard', 'stage %d' % len(self.stage)]
        lines += ['piece %d %d %d' % tuple(p) for p in self.pieces]
        lines += ['image %s %d %s' % tuple(i) for i in self.images]
        lines += ['run %s %d %d %d %s' % tuple(r) for r in self.runs]
        lines += ['file %s %d %d %s' % tuple(f) for f in self.files]
        lines.append('end %d' % len(lines))
        return ''.join(line + '\n' for line in lines)

    def plan(self, text=None):
        write(PHONE + '/plan', (text if text is not None else self.text()).encode('ascii'))

    def run_tool(self, *args, **env):
        done = subprocess.run([TOOL] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=dict(os.environ, **env), universal_newlines=True)
        self.assertGreaterEqual(done.returncode, 0, 'ended by a signal:\n' + done.stdout)
        if done.returncode != 99:
            self.assertIn('EMMCUPDATE RESULT rc=%d ' % done.returncode, done.stdout.splitlines()[-1])
        return done.returncode, done.stdout

    def tool(self, command, *args, **env):
        return self.run_tool(command, PHONE + '/plan', *args, **env)

    def image(self, name):
        return read(EMMC + '/%s.img' % name)

    def assertUntouched(self):
        for name, data in self.old.items():
            self.assertTrue(self.image(name) == data, name + ' was written')

    def assertUpdated(self):
        for name, data in self.new.items():
            self.assertTrue(self.image(name) == data, name + ' is not the new one')


class Update(Case):
    def test_the_plan_out_of_the_marker_file(self):
        text = read(PHONE + '/plan')
        marker = bytearray(random.Random(3).randbytes(MIB))
        marker[32768:32768 + len(text)] = text
        write(EMMC + '/marker.img', marker)
        code, output = self.run_tool('plan', str(len(text)), sha(text), STAGE + '/plan')
        self.assertEqual(code, 0, output)
        self.assertTrue(read(STAGE + '/plan') == text)
        self.assertTrue(read(EMMC + '/marker.img') == marker, 'marker.img is only read')
        os.remove(STAGE + '/plan')
        for size, digest, status in ((len(text), sha(b''), 3), (len(text) - 1, sha(text), 3), (0, sha(b''), 6),
                                     (MIB - 32768 + 1, sha(text), 6), (MIB, sha(text), 6), ('x', sha(text), 6),
                                     (len(text), sha(text)[:-1], 6), (len(text), sha(text).upper(), 6)):
            code, output = self.run_tool('plan', str(size), digest, STAGE + '/plan')
            self.assertEqual(code, status, (size, output))
            self.assertEqual(os.listdir(STAGE), [])
        self.assertEqual(self.run_tool('plan', str(len(text)), sha(text), PHONE + '/plan2')[0], 6)
        self.assertEqual(self.run_tool('plan', str(MIB - 32768), sha(bytes(marker[32768:])), STAGE + '/plan')[0], 0)
        os.remove(EMMC + '/marker.img')
        self.assertEqual(self.run_tool('plan', str(len(text)), sha(text), STAGE + '/plan3')[0], 6)

    def test_show(self):
        code, output = self.tool('show')
        self.assertEqual(code, 0, output)
        self.assertIn('plan from=0.3.6-testkeys to=0.3.7-testkeys flavour=standard stage=%d pieces=4 runs=4 files=2'
                      % len(self.stage), output)
        self.assertIn('image system bytes=%d changed=%d' % (SYSTEM, 2 * MIB + 5120), output)
        self.assertIn('image vendor bytes=%d changed=1024' % VENDOR, output)
        self.assertIn('file boot.bundle bytes=%d' % (3 * MIB + 77), output)

    def test_check_apply_verify(self):
        userdata = read(EMMC + '/userdata.img')
        code, output = self.tool('check')
        self.assertEqual(code, 0, output)
        self.assertIn('RESULT rc=0 stage checked', output)
        self.assertRegex(output, r'progress check (\d+) \1\n')
        self.assertUntouched()
        code, output = self.tool('verify')
        self.assertEqual(code, 3, output)
        self.assertIn('differs: system is not what the plan says', output)
        self.assertIn('differs: vendor is not what the plan says', output)
        code, output = self.tool('apply')
        self.assertEqual(code, 0, output)
        self.assertIn('RESULT rc=0 images verified', output)
        self.assertIn('written %d of %d bytes' % (2 * MIB + 6144, 2 * MIB + 6144), output)
        self.assertRegex(output, r'progress write (\d+) \1\n')
        self.assertUpdated()
        self.assertEqual(self.tool('verify')[0], 0)
        # again: everything is there, nothing is written
        code, output = self.tool('apply', BB2DROID_FAKE_NOWRITE='1')
        self.assertEqual(code, 0, output)
        self.assertIn('written 0 of %d bytes, the rest was there already' % (2 * MIB + 6144), output)
        self.assertTrue(read(EMMC + '/userdata.img') == userdata, 'the user data is only read')
        self.assertEqual(os.listdir(STAGE), [])

    def test_cut_short_and_applied_again(self):
        for limit in (0, 4096, MIB, MIB + 4096 + 5120, 2 * MIB + 5120):
            self.setUp()
            code, output = self.tool('apply', BB2DROID_FAKE_DIE_AFTER=str(limit))
            self.assertEqual(code, 99, output)
            code, output = self.tool('apply')
            self.assertEqual(code, 0, output)
            self.assertUpdated()

    def test_a_write_error_is_said(self):
        code, output = self.tool('apply', BB2DROID_FAKE_NOWRITE='1')
        self.assertEqual(code, 2, output)
        self.assertIn('write at 0 failed', output)
        self.assertUntouched()

    def test_a_stage_that_went_bad(self):
        # the last run: check finds it, and apply writes none of its bytes
        with open(EMMC + '/userdata.img', 'r+b') as fh:
            at = self.runs[3][3]
            piece = [p for p in self.pieces if p[0] <= at < p[0] + p[2]][0]
            fh.seek(piece[1] + at - piece[0])
            fh.write(b'\0\0\0\0')
        code, output = self.tool('check')
        self.assertEqual(code, 3, output)
        self.assertIn('differs: run 3 (vendor at %d)' % (MIB - 512), output)
        self.assertUntouched()
        code, output = self.tool('apply')
        self.assertEqual(code, 3, output)
        self.assertIn('not written', output)
        self.assertTrue(self.image('vendor') == self.old['vendor'])

    def test_a_small_file_that_went_bad(self):
        with open(EMMC + '/userdata.img', 'r+b') as fh:
            at = self.files[1][2]
            piece = [p for p in self.pieces if p[0] <= at < p[0] + p[2]][0]
            fh.seek(piece[1] + at - piece[0])
            fh.write(b'E')
        code, output = self.tool('check')
        self.assertEqual(code, 3, output)
        self.assertIn('differs: file step.sh', output)
        code, output = self.tool('extract', 'step.sh', STAGE + '/step.sh')
        self.assertEqual(code, 3, output)
        self.assertEqual(os.listdir(STAGE), [], 'nothing half-made stays')

    def test_extract(self):
        for name, data in self.small:
            code, output = self.tool('extract', name, STAGE + '/' + name)
            self.assertEqual(code, 0, output)
            self.assertTrue(read(STAGE + '/' + name) == data)
            self.assertEqual(os.stat(STAGE + '/' + name).st_mode & 0o777, 0o600)
        self.assertUntouched()
        self.assertEqual(self.tool('extract', 'step.sh', STAGE + '/step.sh')[0], 6, 'never over a file that exists')
        self.assertEqual(self.tool('extract', 'none', STAGE + '/none')[0], 6)
        for path in ('/t/phone/x', STAGE + '/../x', STAGE + '/a/b', STAGE + '/.x', STAGE + '/', EMMC + '/system.img'):
            code, output = self.tool('extract', 'step.sh', path)
            self.assertEqual(code, 6, output)
            self.assertIn('is not a new file in', output)
        os.symlink('/t/phone/elsewhere', STAGE + '/link')
        self.assertEqual(self.tool('extract', 'step.sh', STAGE + '/link')[0], 6)
        self.assertFalse(os.path.exists('/t/phone/elsewhere'))

    def test_only_small_files_or_only_runs(self):
        self.runs = []
        self.images = [[name, len(self.old[name]), sha(self.old[name])] for name in ('system', 'vendor')]
        self.plan()
        self.assertEqual(self.tool('check')[0], 0)
        code, output = self.tool('apply', BB2DROID_FAKE_NOWRITE='1')
        self.assertEqual(code, 0, output)
        self.assertUntouched()
        self.setUp()
        self.files = []
        self.plan()
        code, output = self.tool('apply')
        self.assertEqual(code, 0, output)
        self.assertUpdated()

    def test_neither_files_nor_runs(self):
        """The way back from a release with the same images: another kernel, another boot chooser. Its plan names no files,
        because BB10 has kept the old ones. The images are still compared."""
        self.runs, self.files = [], []
        self.images = [[name, len(self.old[name]), sha(self.old[name])] for name in ('system', 'vendor')]
        self.plan()
        for command in ('show', 'check', 'apply', 'verify'):
            code, output = self.tool(command, BB2DROID_FAKE_NOWRITE='1')
            self.assertEqual(code, 0, (command, output))
        self.assertUntouched()
        write(EMMC + '/system.img', self.new['system'])
        code, output = self.tool('apply')
        self.assertEqual(code, 3, output)
        self.assertIn('differs: system is not what the plan says', output)


class Targets(Case):
    def refused(self, text):
        for command in ('check', 'apply', 'verify'):
            code, output = self.tool(command)
            self.assertEqual(code, 6, output)
            self.assertIn(text, output)

    def test_a_file_that_would_move(self):
        write(EMMC + '/vendor.img.moves', b'')
        self.refused('vendor.img is not in in-place mode')
        self.assertUntouched()

    def test_another_size(self):
        with open(EMMC + '/system.img', 'ab') as fh:
            fh.write(b'x')
        self.refused('system.img has %d bytes, the plan says %d' % (SYSTEM + 1, SYSTEM))

    def test_no_regular_file(self):
        os.rename(EMMC + '/system.img', PHONE + '/other')
        self.refused('system.img is not a regular file')
        os.symlink(PHONE + '/other', EMMC + '/system.img')
        self.refused('system.img is not a regular file')
        self.assertTrue(read(PHONE + '/other') == self.old['system'])

    def test_user_data_too_short_or_missing(self):
        with open(EMMC + '/userdata.img', 'r+b') as fh:
            fh.truncate(30 * MIB)
        for command in ('check', 'apply'):
            code, output = self.tool(command)
            self.assertEqual(code, 6, output)
            self.assertIn('piece 0 lies beyond userdata.img', output)
        os.remove(EMMC + '/userdata.img')
        code, output = self.tool('apply')
        self.assertEqual(code, 6, output)
        self.assertUntouched()


class Plans(Case):
    def refused(self, text, what=''):
        self.plan(text)
        for command in ('show', 'check', 'apply', 'verify'):
            code, output = self.tool(command)
            self.assertEqual(code, 6, (text[-400:], output))
            self.assertIn('EMMCUPDATE refused: plan line ', output)
            self.assertIn(what, output)
        self.assertUntouched()

    def change(self, number, line):
        """The plan with its line <number> (from 1) changed, taken out (None), or given twice (a list)."""
        lines = self.text().splitlines()[:-1]
        lines[number - 1:number] = [] if line is None else line if isinstance(line, list) else [line]
        lines.append('end %d' % len(lines))
        return ''.join(item + '\n' for item in lines)

    def test_every_line_is_needed(self):
        lines = self.text().splitlines()
        for number in range(1, len(lines)):
            if lines[number - 1].split()[0] in ('run', 'file'):
                continue            # one less of them is a plan too, of another update
            self.refused(self.change(number, None))
        self.refused('')
        self.refused(self.text()[:-1], 'no newline')
        self.refused(''.join(line + '\n' for line in lines[:-1]), 'not complete')
        self.refused(self.text() + 'end 1\n', 'a line after the last one')
        self.refused(self.text() + '\n', 'a line after the last one')

    def test_no_line_twice_but_the_lists(self):
        lines = self.text().splitlines()
        for number in range(1, len(lines)):
            self.refused(self.change(number, [lines[number - 1]] * 2))

    def test_another_version(self):
        self.refused(self.change(1, 'BB2DROID-UPDATE 2'), 'another version')

    def test_words(self):
        lines = self.text().splitlines()
        for number in range(2, len(lines)):
            line = lines[number - 1]
            for bad in (line + ' ', ' ' + line, line + ' x', line.replace(' ', '  ', 1), line.replace(' ', '\t', 1),
                        line.rsplit(' ', 1)[0], line.upper()):
                self.refused(self.change(number, bad))
        self.refused(self.change(2, 'from ../x'))
        self.refused(self.change(2, 'from ' + 'a' * 48))
        self.refused(self.change(2, 'from a b c d e f g h i'), 'too many words')

    def test_numbers(self):
        lines = self.text().splitlines()
        for number, line in enumerate(lines, 1):
            words = line.split()
            if words[0] not in ('stage', 'piece', 'image', 'run', 'file'):
                continue
            for index, word in enumerate(words):
                if not word.isdigit():
                    continue
                for bad in ('-1', '+1', '0x10', '1.5', '', '00', '0' + word, '9' * 14, '9999999999999', '18446744073709551616'):
                    self.refused(self.change(number, ' '.join(words[:index] + [bad] + words[index + 1:])))

    def test_sums(self):
        lines = self.text().splitlines()
        for number, line in enumerate(lines, 1):
            words = line.split()
            if len(words[-1]) != 64:
                continue
            for bad in (words[-1][:-1], words[-1] + '0', words[-1][:-1] + 'g', words[-1].upper()):
                if bad != words[-1]:
                    self.refused(self.change(number, ' '.join(words[:-1] + [bad])))

    def test_places(self):
        first = 5                                       # the line of the first piece
        self.refused(self.change(first, 'piece 512 %d %d' % (self.pieces[0][1], self.pieces[0][2])), 'out of order')
        self.refused(self.change(first, 'piece 0 %d %d' % (self.pieces[0][1] + 1, self.pieces[0][2])), 'whole sectors')
        self.refused(self.change(first, 'piece 0 %d %d' % (self.pieces[0][1], self.pieces[0][2] + 512)))
        self.refused(self.change(first + 3, None), 'do not cover the stage')
        run = first + 4 + 2                             # the line of the first run
        name, at, size, stage, digest = self.runs[0]
        for bad in ('system %d %d %d' % (SYSTEM, size, stage), 'system %d %d %d' % (SYSTEM - size + 512, size, stage),
                    'system 0 %d %d' % (MIB + 512, stage), 'system 0 0 %d' % stage, 'system 1 512 0', 'system 0 513 0',
                    'system 0 512 %d' % len(self.stage), 'userdata 0 512 0', '../x 0 512 0'):
            self.refused(self.change(run, 'run %s %s' % (bad, digest)))
        lines = self.text().splitlines()
        self.refused(self.change(run + 1, 'run system 512 512 0 ' + digest), 'over the one before it')
        self.refused(self.change(run + 3, [lines[run + 2], 'run system 0 512 0 ' + digest]), 'out of order')
        one = run + 4                                   # the line of the first file
        for bad in ('a/b 1 0', '../a 1 0', '.a 1 0', 'a 0 0', 'a %d 0' % (16 * MIB + 1), 'a 512 %d' % len(self.stage)):
            self.refused(self.change(one, 'file %s %s' % (bad, digest)))
        self.refused(self.change(one + 1, 'file boot.bundle 1 0 ' + digest), 'two files of one name')

    def test_too_much(self):
        self.refused('BB2DROID-UPDATE 1\n' + 'x' * MIB, 'longer than 1 MiB')
        self.plan()
        with open(PHONE + '/plan', 'ab') as fh:
            fh.write(b'\0')
        code, output = self.tool('show')
        self.assertEqual(code, 6, output)
        self.runs = [['system', 512 * index, 512, 0, sha(b'')] for index in range(4097)]
        self.refused(self.text(), 'too many runs')

    def test_no_plan(self):
        os.remove(PHONE + '/plan')
        code, output = self.tool('show')
        self.assertEqual(code, 2, output)

    def test_usage(self):
        for args in ((), ('show',), ('check',), ('plan', '1'), ('apply', 'a', 'b'), ('extract', 'a', 'b'), ('fill', 'a'), ('erase', 'x')):
            code, output = self.run_tool(*args)
            self.assertEqual(code, 1, output)
        code, output = subprocess.getstatusoutput(TOOL + ' -l /dev/null show ' + PHONE + '/plan')
        self.assertEqual(code, 6, output)
        self.assertIn('the log /dev/null is not a regular file', output)


def bundle(slots=1, extra=b'', segment_of_the_slot=1):
    """A small boot bundle: a header blob and three segments, the second one a ramdisk with the empty map slot."""
    slot = emmclib.MAP_SLOT_LINE + bytes(emmclib.MAP_SLOT_BYTES - len(emmclib.MAP_SLOT_LINE))
    cpio = b'070701' + b'0' * 48 + b'%08X' % emmclib.MAP_SLOT_BYTES + b'0' * 48 + b'emmc.map\0' + b'\0'
    segments = [bytes(range(256)) * 9 + b'abc', b'other files' + b'\0' * 5 + (cpio + slot) * slots + extra + b'the end',
                b'atags' * 11]
    if segment_of_the_slot != 1:
        segments[1], segments[segment_of_the_slot] = segments[segment_of_the_slot], segments[1]
    blob = bytearray(0x240)
    struct.pack_into('<II', blob, 4, 0x48443242, 0x424F4C42)
    struct.pack_into('<I', blob, 0x14, len(blob))
    struct.pack_into('<I', blob, 0x74, 0x1000)          # the kernel's place, and that of the atags
    struct.pack_into('<I', blob, 0x80, 0x3000)
    struct.pack_into('<I', blob, 0x84, len(segments))
    for index, data in enumerate(segments):
        struct.pack_into('<III', blob, 0xC0 + 16 * index, 0x1000 * (index + 1), len(data), emmclib._seg_sum(data))
    struct.pack_into('<I', blob, 0x1C, emmclib._blob_sum(blob))
    return bytes(blob) + b''.join(data + bytes(-len(data) % 4) for data in segments)


MAP = b'BB2DROID-EMMC-MAP 1\ndevice /dev/emmc/user0 offset 2883584 size 27893760\ncrc32 00000000\n'


class Fill(Case):
    def fill(self, data, text=MAP):
        write(PHONE + '/bundle', data)
        write(PHONE + '/map', text)
        return self.run_tool('fill', PHONE + '/bundle', PHONE + '/map', STAGE + '/boot.bundle')

    def test_as_the_installer_does(self):
        for text in (MAP, MAP + b'x' * (16383 - len(MAP))):
            code, output = self.fill(bundle(), text)
            self.assertEqual(code, 0, output)
            self.assertTrue(read(STAGE + '/boot.bundle') == emmclib.fill_slot(bundle(), text))
            os.remove(STAGE + '/boot.bundle')

    def test_refused_like_the_installer(self):
        good = bundle()
        broken = bytearray(good)
        broken[0x100] ^= 1
        segment = bytearray(good)
        segment[-9] ^= 1
        early = bytearray(good)
        early[0x240] ^= 1
        full = bytearray(good)
        full[good.index(emmclib.MAP_SLOT_LINE) + 9000] = 1
        cases = [(bundle(slots=0) + b'', MAP), (bundle(slots=2), MAP), (bytes(broken), MAP), (bytes(early), MAP),
                 (bytes(full), MAP), (bundle(segment_of_the_slot=0), MAP), (bundle(segment_of_the_slot=2), MAP),
                 (good, b'x' + MAP), (good, MAP + b'\0'), (good, MAP + b'x' * 16384), (good[4:], MAP),
                 (bundle(extra=emmclib.MAP_SLOT_LINE), MAP)]
        for index, (data, text) in enumerate(cases):
            with self.assertRaises(emmclib.MapError, msg=str(index)):
                emmclib.fill_slot(data, text)
            code, output = self.fill(data, text)
            self.assertEqual(code, 6, (index, output))
            self.assertEqual(os.listdir(STAGE), [])
        # a segment behind the ramdisk is not looked at, here as there
        emmclib.fill_slot(bytes(segment), MAP)
        self.assertEqual(self.fill(bytes(segment))[0], 0)

    def test_never_over_a_file(self):
        write(STAGE + '/boot.bundle', b'keep')
        code, output = self.fill(bundle())
        self.assertEqual(code, 6, output)
        self.assertEqual(read(STAGE + '/boot.bundle'), b'keep')


if __name__ == '__main__':
    unittest.main(verbosity=2)
