#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of tools/release/blockmap.py with small ext4 images. No phone, no container, no network.

The images come from mke2fs, and debugfs says where each block of each file is; both are in the package e2fsprogs. What
e2fsdroid makes of the lists is not tested here: that program exists only in an Android tree (docs/building.md,
"Keep the files where they are", has what was measured with it).

    python3 -I tools/release/hosttest/test_blockmap.py
"""
import importlib.util
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('blockmap', os.path.join(HERE, '..', 'blockmap.py'))
blockmap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blockmap)

ROOM = os.environ.get('PATH', '') + ':/usr/sbin:/sbin'
MKE2FS, DEBUGFS = (shutil.which(name, path=ROOM) for name in ('mke2fs', 'debugfs'))
BLOCK = 4096


def tool(*arguments, **more):
    done = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, **more)
    if done.returncode:
        raise AssertionError('%s: %s' % (arguments[0], done.stdout))
    return done.stdout


def expand(text):
    """The blocks of one line of a list, one number each."""
    numbers = []
    for part in text.split(','):
        first, _, last = part.partition('-')
        numbers += range(int(first), int(last or first) + 1)
    return numbers


class BlockMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MKE2FS or not DEBUGFS:
            raise AssertionError('mke2fs and debugfs are needed (package e2fsprogs; tools/ci/setup.sh)')
        cls.work = tempfile.mkdtemp(prefix='blockmap-test-')
        cls.tree = os.path.join(cls.work, 'tree')
        cls.make_tree(cls.tree)
        cls.image = cls.make_image('image.img', cls.tree)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    @staticmethod
    def make_tree(tree):
        def put(path, data):
            path = os.path.join(tree, path)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as file:
                file.write(data)
        put('bin/sh', b's' * 10)
        put('bin/large', os.urandom(3 << 20))
        put('etc/empty', b'')
        put('etc/exactly-a-block', b'x' * BLOCK)
        # more than four pieces: the extents no longer fit into the inode, there is an index above them
        put('lib/pieces.so', b''.join(b'%d' % (n % 10) * BLOCK + bytes(BLOCK * (1 + n % 3)) for n in range(700)) + b'end')
        put('lib/starts-with-a-hole.so', bytes(3 * BLOCK) + b'data')
        # a folder of several blocks
        for number in range(400):
            put('app/%s-%03d.apk' % ('n' * 40, number), b'%d' % number)
        os.symlink('sh', os.path.join(tree, 'bin', 'link'))
        os.mkdir(os.path.join(tree, 'data'))

    @classmethod
    def make_image(cls, name, tree, *options):
        path = os.path.join(cls.work, name)
        with open(path, 'wb') as file:
            file.truncate(48 << 20)
        tool(MKE2FS, '-q', '-F', '-t', 'ext4', '-b', str(BLOCK), '-d', tree, *(options + (path,)))
        return path

    def lines(self, text):
        first, *lines = text.splitlines()
        self.assertEqual(first, 'Base EXT4 version 1.0')
        self.assertTrue(text.endswith('\n'))
        return dict(line.split(' ') for line in lines)

    def said_by_debugfs(self, image, sizes):
        """{path: [the block of every logical block, 0 for a hole]}"""
        asked = [(path, block) for path, size in sorted(sizes.items()) for block in range(-(-size // BLOCK))]
        commands = os.path.join(self.work, 'commands')
        with open(commands, 'w') as file:
            file.writelines('bmap %s %d\n' % question for question in asked)
        answers = [line for line in tool(DEBUGFS, '-f', commands, image, env=dict(os.environ, LC_ALL='C')).splitlines()
                   if re.fullmatch(r'\d+', line)]
        self.assertEqual(len(answers), len(asked))
        found = {}
        for (path, _block), answer in zip(asked, answers):
            found.setdefault(path, []).append(int(answer))
        return found

    def test_every_block_is_where_debugfs_finds_it(self):
        with open(self.image, 'rb') as file:
            listed = self.lines(blockmap.layout(file, '/vendor'))
        sizes = {}
        for folder, _folders, files in os.walk(self.tree):
            for name in files:
                path = os.path.join(folder, name)
                if not os.path.islink(path) and os.path.getsize(path):
                    sizes['/' + os.path.relpath(path, self.tree)] = os.path.getsize(path)
        self.assertEqual(sorted(listed), sorted('/vendor' + path for path in sizes))
        for path, blocks in self.said_by_debugfs(self.image, sizes).items():
            self.assertEqual(expand(listed['/vendor' + path]), blocks, path)
        # the cases the tree was made for
        self.assertIn('-', listed['/vendor/bin/large'])
        self.assertTrue(listed['/vendor/lib/starts-with-a-hole.so'].startswith('0,0,0,'))
        self.assertGreater(listed['/vendor/lib/pieces.so'].count(',0'), 699)
        self.assertIn('Inode count', tool(DEBUGFS, '-R', 'stats', self.image))
        self.assertIn('(ETB', tool(DEBUGFS, '-R', 'stat /lib/pieces.so', self.image))

    def test_the_root_of_the_system_image(self):
        """e2fsdroid cuts its mount point "/" off the front of a name and looks for the rest, which starts with a slash."""
        with open(self.image, 'rb') as file:
            listed = self.lines(blockmap.layout(file, '/'))
        self.assertIn('//bin/sh', listed)

    def release(self, name, images=('system.img', 'vendor-emmc.img')):
        folder = os.path.join(self.work, name)
        os.makedirs(folder)
        for image in images:
            shutil.copyfile(self.image, os.path.join(folder, image))
        return folder

    def run_main(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = blockmap.main(list(arguments))
        return status, out.getvalue(), err.getvalue()

    def read(self, *path):
        with open(os.path.join(*path), encoding='ascii') as file:
            return file.read()

    def test_a_folder_and_a_zip_give_the_same(self):
        folder = self.release('release')
        packed = os.path.join(self.work, 'release.zip')
        with zipfile.ZipFile(packed, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as package:
            for image in os.listdir(folder):
                package.write(os.path.join(folder, image), 'bb2droid-1.2.3-standard/release/' + image)
            package.writestr('bb2droid-1.2.3-standard/README.txt', 'x')
        one, two = os.path.join(self.work, 'deep', 'one'), os.path.join(self.work, 'two')
        self.assertEqual(self.run_main(folder, one)[0], 0)
        self.assertEqual(self.run_main(packed, two)[0], 0)
        for name, mount in (('system.base_fs', '/'), ('vendor.base_fs', '/vendor')):
            self.assertEqual(self.read(one, name), self.read(two, name))
            self.assertIn('\n%s/bin/sh ' % mount, self.read(one, name))
        self.assertEqual(sorted(os.listdir(two)), ['system.base_fs', 'vendor.base_fs'])

    def test_a_release_without_an_image(self):
        folder = self.release('half', ('system.img',))
        out = os.path.join(self.work, 'half-out')
        status, _out, err = self.run_main(folder, out)
        self.assertEqual(status, 1)
        self.assertIn('vendor-emmc.img', err)
        self.assertEqual(os.listdir(out), [])
        packed = os.path.join(self.work, 'half.zip')
        with zipfile.ZipFile(packed, 'w') as package:
            package.writestr('bb2droid/release/system.img', b'')
        self.assertEqual(self.run_main(packed, out)[0], 1)
        with open(packed, 'wb') as file:
            file.write(b'not a zip')
        self.assertEqual(self.run_main(packed, out)[0], 1)
        self.assertEqual(self.run_main(os.path.join(self.work, 'nowhere.zip'), out)[0], 1)
        self.assertEqual(os.listdir(out), [])
        self.assertEqual(self.run_main(folder)[0], 64)

    def refused(self, path, mount='/'):
        with open(path, 'rb') as file, self.assertRaises(blockmap.Refused) as refusal:
            blockmap.layout(file, mount)
        return str(refusal.exception)

    def test_what_it_cannot_read(self):
        nothing = os.path.join(self.work, 'nothing.img')
        with open(nothing, 'wb') as file:
            file.truncate(1 << 20)
        self.assertIn('not a raw ext4 image', self.refused(nothing))
        with open(nothing, 'wb') as file:
            file.write(b'short')
        self.assertIn('not a raw ext4 image', self.refused(nothing))
        self.assertIn('does not use extents', self.refused(self.make_image('blocks.img', self.tree, '-O', '^extent,^64bit')))
        self.assertIn('ext4 feature', self.refused(self.make_image('inline.img', self.tree, '-O', 'inline_data')))
        spaced = os.path.join(self.work, 'spaced')
        os.mkdir(spaced)
        with open(os.path.join(spaced, 'two words'), 'w') as file:
            file.write('x')
        self.assertIn('two words', self.refused(self.make_image('spaced.img', spaced)))


if __name__ == '__main__':
    unittest.main()
