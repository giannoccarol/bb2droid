#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Where the files of a release's images lie, for the next release to keep them there.

    python3 -I tools/release/blockmap.py RELEASE FOLDER

RELEASE is the release people have now: its zip, or a folder that holds system.img and vendor-emmc.img (the output of
assemble.py, or release/ of the unpacked zip). FOLDER gets system.base_fs and vendor.base_fs, which the Android build
takes with Q20_KEEP_LAYOUT=FOLDER (docs/building.md, "Keep the files where they are").

Why: the build puts the files of an image one after the other. One file more or less, and thousands of others move. An
update from within Android brings what is different in the image, and to it a file that moved is different
(docs/update-from-android.md, "Files that stay where they are"). A file that is in these lists gets the blocks it had.

The format is "Base EXT4 version 1.0" of e2fsdroid (external/e2fsprogs/contrib/android/base_fs.c in the Android tree):
one regular file a line, its blocks in the order of the file, a 0 for every block that is a hole.

Only reads RELEASE. A zip is unpacked into a temporary file in FOLDER, 1.3 GB for a short time. Python 3.8 or later,
standard library only.
"""
import os
import shutil
import struct
import sys
import tempfile
import zipfile

REGULAR, FOLDER = 8, 4                          # the file type in i_mode
EXTENTS, INLINE = 0x80000, 0x10000000           # i_flags
# list in FOLDER, image of the release, what the Android build calls the image's mount point (system.img has the root)
LISTS = (('system.base_fs', 'system.img', '/'), ('vendor.base_fs', 'vendor-emmc.img', '/vendor'))
KNOWN = 0x2 | 0x40 | 0x80 | 0x200 | 0x2000 | 0x4000     # filetype extents 64bit flex_bg csum_seed largedir


class Refused(Exception):
    pass


class Image:
    """What of ext4 is needed here: the inodes, their extents and the folders."""

    def __init__(self, file):
        self.file = file
        block = self.read(1024, 1024)
        if len(block) != 1024 or struct.unpack_from('<H', block, 56)[0] != 0xEF53:
            raise Refused('not a raw ext4 image')
        self.first, shift = struct.unpack_from('<2I', block, 20)
        self.block = 1024 << shift
        self.blocks = struct.unpack_from('<I', block, 4)[0]
        per_group, _, self.per_group = struct.unpack_from('<3I', block, 32)
        self.inode_size = struct.unpack_from('<H', block, 88)[0]
        features = struct.unpack_from('<I', block, 96)[0]
        if features & ~KNOWN:
            raise Refused('an ext4 feature this tool does not know (incompat 0x%x)' % features)
        size = struct.unpack_from('<H', block, 254)[0] if features & 0x80 else 32
        groups = -(-(self.blocks - self.first) // per_group)
        table = self.read((self.first + 1) * self.block, groups * size)
        self.tables = [struct.unpack_from('<I', table, group * size + 8)[0] for group in range(groups)]

    def read(self, offset, size):
        self.file.seek(offset)
        return self.file.read(size)

    def extents(self, node, name):
        magic, count, _, depth = struct.unpack_from('<4H', node)
        if magic != 0xF30A:
            raise Refused('%s: its extents cannot be read' % name)
        for at in range(12, 12 + 12 * count, 12):
            logical, one, two, low = struct.unpack_from('<IHHI', node, at)
            if depth:
                # an index: the block is low half first
                child = struct.unpack_from('<I', node, at + 4)[0]
                yield from self.extents(self.read(child * self.block, self.block), name)
            elif one > 0x8000:
                raise Refused('%s has blocks that were reserved and never written' % name)
            else:
                yield logical, (two << 32) + low, one

    def inode(self, number, name):
        """(file type, size, extents in the order of the file)"""
        group, index = divmod(number - 1, self.per_group)
        raw = self.read(self.tables[group] * self.block + index * self.inode_size, self.inode_size)
        kind = struct.unpack_from('<H', raw)[0] >> 12
        size = struct.unpack_from('<I', raw, 4)[0] + (struct.unpack_from('<I', raw, 108)[0] << 32)
        flags = struct.unpack_from('<I', raw, 32)[0]
        if kind not in (REGULAR, FOLDER):
            return kind, size, []
        if flags & INLINE or not flags & EXTENTS:
            if size == 0:
                return kind, size, []
            raise Refused('%s does not use extents' % name)
        return kind, size, sorted(self.extents(raw[40:100], name))

    def names(self, extents):
        for _logical, start, count in extents:
            data = self.read(start * self.block, count * self.block)
            for block in range(0, len(data), self.block):
                at = block
                while at < block + self.block:
                    number, length, name = struct.unpack_from('<IHB', data, at)
                    if length < 8:
                        break
                    if number:
                        yield data[at + 8:at + 8 + name], number
                    at += length

    def files(self, number=2, path=b''):
        """(path, extents) of every regular file"""
        kind, _size, extents = self.inode(number, path.decode('utf-8', 'replace') or '/')
        if kind == REGULAR:
            yield path, extents
        elif kind == FOLDER:
            for name, child in self.names(extents):
                if name not in (b'.', b'..') and not (path == b'' and name == b'lost+found'):
                    yield from self.files(child, path + b'/' + name)


def blocks(extents):
    """'5000-5004,0,8000': a hole is one 0 for each of its blocks"""
    parts, at, last = [], 0, None
    for logical, start, count in extents:
        parts += [[0, 0]] * (logical - at)
        if logical == at and last is not None and last[1] + 1 == start:
            last[1] += count
        else:
            last = [start, start + count - 1]
            parts.append(last)
        at = logical + count
    return ','.join('%d' % a if a == b else '%d-%d' % (a, b) for a, b in parts)


def layout(file, mount):
    lines = []
    for path, extents in Image(file).files():
        if not extents:
            continue
        name = path.decode('ascii', 'replace')
        if any(c.isspace() or c == '\ufffd' for c in name):
            raise Refused('%r: the format has no way to write this name' % path)
        lines.append('%s%s %s\n' % (mount, name, blocks(extents)))
    return ''.join(['Base EXT4 version 1.0\n'] + sorted(lines))


def lists(release, folder):
    """{name in the folder: text}. Raises Refused."""
    texts = {}
    if os.path.isdir(release):
        for name, image, mount in LISTS:
            with open(os.path.join(release, image), 'rb') as file:
                texts[name] = named(image, file, mount)
        return texts
    with zipfile.ZipFile(release) as package:
        for name, image, mount in LISTS:
            inside = [entry for entry in package.namelist() if entry.endswith('/release/' + image)]
            if len(inside) != 1:
                raise Refused('no release/%s in it' % image)
            with package.open(inside[0]) as packed, tempfile.TemporaryFile(dir=folder) as file:
                shutil.copyfileobj(packed, file, 1 << 20)
                texts[name] = named(image, file, mount)
    return texts


def named(image, file, mount):
    try:
        return layout(file, mount)
    except Refused as problem:
        raise Refused('%s: %s' % (image, problem))


def main(arguments):
    if len(arguments) != 2:
        print(__doc__.split('\n\n')[1].strip(), file=sys.stderr)
        return 64
    release, folder = arguments
    try:
        os.makedirs(folder, exist_ok=True)
        for name, text in lists(release, folder).items():
            with open(os.path.join(folder, name), 'w', encoding='ascii') as file:
                file.write(text)
            print('%s: %d files' % (name, text.count('\n') - 1))
    except (Refused, OSError, zipfile.BadZipFile) as problem:
        print('blockmap: %s: %s' % (release, problem), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
