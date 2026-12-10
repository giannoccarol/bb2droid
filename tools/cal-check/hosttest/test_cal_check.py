#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of cal-check.sh and serial-cal.py, against a sparse file in place of the eMMC.

    python3 -I tools/cal-check/hosttest/test_cal_check.py

cal-check.sh runs under every shell of sh, dash, ksh, mksh and busybox sh that is installed.
Each hash pass reads about 1.4 GiB of a sparse file, so a shell takes some tens of seconds.
"""

import contextlib
import importlib.util
import io
import os
import pty
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
SCRIPT = os.path.join(TOOL, 'cal-check.sh')
SECTOR = 512
EMMC_SECTORS = 30777344
USER0_FIRST = 2883584
RANGES = [('ptable', 0, 128), ('nvram0', 128, 8064), ('cal_work0', 8192, 73728),
          ('unnamed', 81920, 114688), ('dmi0', 196608, 65536), ('os0', 262144, 1048576),
          ('os1', 1310720, 1048576), ('radio0', 2359296, 524288)]
HEX64 = re.compile(r'[0-9a-fA-F]{64}')


def shells():
    found = []
    for name in ('sh', 'dash', 'ksh', 'mksh'):
        path = shutil.which(name)
        if path and os.path.realpath(path) not in [os.path.realpath(p[1][0]) for p in found]:
            found.append((name, [path]))
    busybox = shutil.which('busybox')
    if busybox:
        found.append(('busybox sh', [busybox, 'sh']))
    return found


class Disk:
    """A sparse file the size of the eMMC user area, a fake sysfs folder and a state folder."""

    def __init__(self, size=EMMC_SECTORS, kind='MMC'):
        self.dir = tempfile.mkdtemp(prefix='cal-check-')
        self.dev = os.path.join(self.dir, 'mmcblk0')
        with open(self.dev, 'wb') as handle:
            handle.truncate(EMMC_SECTORS * SECTOR)
        # Some data in every range, so that the hashes differ from range to range.
        for name, first, _ in RANGES:
            self.poke(first + 1, name.encode())
        self.sys = os.path.join(self.dir, 'sys')
        os.makedirs(os.path.join(self.sys, 'device'))
        with open(os.path.join(self.sys, 'size'), 'w') as handle:
            handle.write('%d\n' % size)
        with open(os.path.join(self.sys, 'device', 'type'), 'w') as handle:
            handle.write(kind + '\n')
        self.state = os.path.join(self.dir, 'state')
        os.mkdir(self.state)
        self.env = dict(os.environ, CALCHECK_DEV=self.dev, CALCHECK_DIR=self.state,
                        CALCHECK_SYS=self.sys, LC_ALL='C')

    def poke(self, sector, data):
        with open(self.dev, 'r+b') as handle:
            handle.seek(sector * SECTOR + 7)
            handle.write(data)

    def peek(self, sector, n):
        with open(self.dev, 'rb') as handle:
            handle.seek(sector * SECTOR + 7)
            return handle.read(n)

    def run(self, shell, step):
        proc = subprocess.run(shell + [SCRIPT, step], env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=900)
        return proc.returncode, proc.stdout.decode('ascii', 'replace')

    def close(self):
        shutil.rmtree(self.dir)


class StaticTest(unittest.TestCase):
    def body(self):
        with open(SCRIPT) as handle:
            return [line for line in handle.read().splitlines() if not line.lstrip().startswith('#')]

    def shell_lines(self):
        """The body without the awk program of fstype_of, which is checked on its own."""
        lines, inside, awk = [], False, []
        for line in self.body():
            if 'awk -v d=' in line:
                inside = True
            if inside:
                awk.append(line)
                if '/proc/mounts' in line:
                    inside = False
                continue
            lines.append(line)
        return lines, awk

    def test_dd_reads_only(self):
        text = '\n'.join(self.body())
        calls = re.findall(r'(?<![\w"-])dd\s+(\S+)', text)
        self.assertEqual(calls, ['if="$DEV"'], calls)
        self.assertIn('dd if="$DEV" bs=65536 skip=', text)
        self.assertNotIn('of=', text)

    def test_redirections_only_into_the_state_or_null(self):
        allowed = ('> /dev/null', '2>/dev/null', '> "$STATE.rc"', '> "$STATE"')
        lines, awk = self.shell_lines()
        for line in lines:
            text = line
            for item in allowed:
                text = text.replace(item, '')
            text = re.sub(r'\$\(\(.*?\)\)', '', text)   # arithmetic
            self.assertNotIn('>', text, line)
        self.assertTrue(awk)
        block = '\n'.join(awk)
        self.assertIsNone(re.search(r'print[^\n]*[>|]|system\(|getline', block), block)

    def test_no_command_that_changes_a_disk(self):
        words = re.compile(r'\b(blockdev|mount|umount|mkfs|fdisk|sgdisk|hdparm|mmc|tee|truncate|sync)\b')
        for line in self.body():
            self.assertIsNone(words.search(line), line)

    def test_ranges_match_the_table(self):
        text = '\n'.join(self.body())
        want = ' '.join('%s:%d:%d' % r for r in RANGES)
        self.assertIn("RANGES='%s'" % want, text)
        self.assertEqual(sum(r[2] for r in RANGES), USER0_FIRST)
        position = 0
        for _, first, count in RANGES:
            self.assertEqual(first, position)
            self.assertEqual(first % 128, 0)
            self.assertEqual(count % 128, 0)
            position += count


class RunTest(unittest.TestCase):
    def setUp(self):
        self.disk = Disk()

    def tearDown(self):
        self.disk.close()

    def assert_no_hash(self, text):
        self.assertIsNone(HEX64.search(text), text)

    def test_every_shell(self):
        found = shells()
        self.assertTrue(found)
        for name, shell in found:
            with self.subTest(shell=name):
                self.one_shell(shell)

    def one_shell(self, shell):
        d = self.disk
        rc, out = d.run(shell, 'check')
        self.assertEqual(rc, 0, out)
        self.assertIn('CALCHECK check size and type ok', out)
        self.assertIn('CALCHECK check no saved state', out)

        rc, out = d.run(shell, 'compare')
        self.assertEqual(rc, 1, out)
        self.assertIn('CALCHECK FAIL no saved state', out)

        before = os.stat(d.dev).st_mtime_ns
        rc, out = d.run(shell, 'save')
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r'CALCHECK saved 8 ranges, 2883584 sectors')
        self.assert_no_hash(out)
        state = os.path.join(d.state, 'q20-cal-check.sums')
        self.assertEqual(stat.S_IMODE(os.stat(state).st_mode), 0o600)
        with open(state) as handle:
            lines = handle.read().splitlines()
        self.assertEqual([line.split()[0] for line in lines], [r[0] for r in RANGES])
        self.assertEqual(len(set(line.split()[1] for line in lines)), 8)

        rc, out = d.run(shell, 'save')
        self.assertEqual(rc, 1, out)
        self.assertIn('a saved state exists', out)

        rc, out = d.run(shell, 'compare')
        self.assertEqual(rc, 0, out)
        self.assertIn('CALCHECK same (8 ranges', out)
        self.assert_no_hash(out)

        # A change in the calibration and one in the last sector of radio0 are found; a change in
        # user0, where Android's files live, is not part of the check.
        old_cal = d.peek(8192 + 100, 4)
        old_radio = d.peek(USER0_FIRST - 1, 4)
        d.poke(8192 + 100, b'\x01\x02\x03\x04')
        d.poke(USER0_FIRST - 1, b'\x05\x06\x07\x08')
        d.poke(USER0_FIRST + 10, b'\x09')
        rc, out = d.run(shell, 'compare')
        self.assertEqual(rc, 0, out)
        self.assertIn('CALCHECK changed cal_work0 radio0', out)
        self.assert_no_hash(out)
        d.poke(8192 + 100, old_cal)
        d.poke(USER0_FIRST - 1, old_radio)
        rc, out = d.run(shell, 'compare')
        self.assertIn('CALCHECK same', out)

        # The script never wrote to the disk: only this test did.
        os.utime(d.dev, ns=(before, before))
        d.run(shell, 'compare')
        self.assertEqual(os.stat(d.dev).st_mtime_ns, before)

        rc, out = d.run(shell, 'forget')
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(state))
        self.assertEqual(os.listdir(d.state), [])

    def test_wrong_disk_is_refused(self):
        for size, kind, word in ((EMMC_SECTORS - 128, 'MMC', 'not this phone'), (EMMC_SECTORS, 'SD', 'not MMC')):
            disk = Disk(size=size, kind=kind)
            try:
                for step in ('check', 'save', 'compare'):
                    rc, out = disk.run(['sh'], step)
                    self.assertEqual(rc, 1, out)
                    self.assertIn(word, out)
                self.assertEqual(os.listdir(disk.state), [])
            finally:
                disk.close()

    def test_no_state_folder(self):
        self.disk.env['CALCHECK_DIR'] = os.path.join(self.disk.dir, 'missing')
        rc, out = self.disk.run(['sh'], 'save')
        self.assertEqual(rc, 1, out)
        self.assertIn('no RAM file system', out)

    def test_usage(self):
        rc, out = self.disk.run(['sh'], 'write')
        self.assertEqual(rc, 2, out)
        self.assertIn('usage:', out)


class SerialTest(unittest.TestCase):
    def test_upload_and_steps_over_a_pty(self):
        spec = importlib.util.spec_from_file_location('serial_cal', os.path.join(TOOL, 'serial-cal.py'))
        serial_cal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serial_cal)
        disk = Disk()
        remote = os.path.join(disk.dir, 'cal-check.sh')
        master, slave = pty.openpty()
        shell = subprocess.Popen(['sh', '-i'], stdin=slave, stdout=slave, stderr=slave,
                                 env=dict(disk.env, PS1='q20# ', ENV='', HOME=disk.dir),
                                 start_new_session=True)
        os.close(slave)
        port = serial_cal.Port.__new__(serial_cal.Port)
        port.fd = master
        port.buffer = b''
        with open(SCRIPT, 'rb') as handle:
            script = handle.read()
        out = io.StringIO()
        timer = threading.Timer(900, shell.kill)
        timer.start()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                serial_cal.upload(port, script, remote)
                results = [serial_cal.run_step(port, remote, step)
                           for step in ('check', 'save', 'compare', 'forget')]
        finally:
            timer.cancel()
            shell.kill()
            shell.wait()
            os.close(master)
            with open(remote, 'rb') as handle:
                copied = handle.read()
            disk.close()
        self.assertEqual(copied, script)
        self.assertEqual(results, [True, True, True, True])
        text = out.getvalue()
        self.assertTrue(all(line.startswith('CALCHECK ') for line in text.splitlines()), text)
        self.assertIn('CALCHECK same', text)
        self.assertIsNone(HEX64.search(text), text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
