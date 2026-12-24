# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""A release zip: one file with a release folder, the installer and the macOS launcher.

tools/release/package.py makes it; this module reads it. Inside the zip everything is under one
top folder (bb2droid-<release>-<flavour>):

    Install bb2droid.command   the macOS launcher (double-click in Finder)
    README.txt
    SHA256SUMS                 "<sha256>  <path>" for every other file of the zip, paths relative
                               to the top folder; `shasum -a 256 -c SHA256SUMS` checks an unzipped
                               folder
    release/                   the release folder: release.json, the files it names,
                               release-info.txt, and LICENSE.qcom and NOTICE.qcom when the kernel
                               has GPU microcode built in
    installer/, bb10/...       the installer and the phone-side scripts it sends, at the same
                               places as in the repository
    android-update.txt         fork, only in a release Android can install itself: what its updater
                               reads (docs/update-from-android.md; written by tools/release/package.py)
    LICENSE, NOTICE, ...       the licence and notice texts

`bb2droid install --release <zip>` takes the zip itself. Before anything is unpacked, and before
the phone is contacted, the zip is refused when:

  - a name is absolute, has an empty, `.` or `..` part, a part that starts with `.`, `-`, `+` or
    a blank, a backslash or a character other than letters, digits, blank, `.`, `_`, `+` and `-`,
    or is not under the one top folder;
  - an entry is a folder, a link or any other special file, is encrypted, is stored with another
    method than stored or deflated, or appears twice;
  - SHA256SUMS is missing or malformed, or the zip holds a file SHA256SUMS does not list, or
    lacks one it lists;
  - release.json differs from its line in SHA256SUMS, is not accepted by release.py, or names a
    file that is not in release/; release/ holds a file release.json does not name (other than
    release-info.txt, LICENSE.qcom, NOTICE.qcom); a file of release.json has another size in the
    zip, or another SHA-256 in SHA256SUMS, than release.json states;
  - a file that release.json does not describe is larger than 16 MiB;
  - the cache folder has not enough free space for the release.

Then every file is read and compared with SHA256SUMS. Only release/ is unpacked: into
<configuration folder>/cache/releases/<top folder>-<first 12 digits of the SHA-256 of
release.json>, through a folder of its own that gets its name only when every file is complete.
Another release unpacked there before is removed then. The installer goes on with that folder
as with any release folder, so release.py checks every file once more. A zip whose release is
already unpacked there is checked as above except for reading the files again.

Nothing is signed: these checks find a damaged or mixed-up zip, not one made to deceive.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile

from . import release as releaselib
from .transport import Refusal

SUMS = 'SHA256SUMS'
RELEASE = 'release'
LAUNCHER = 'Install bb2droid.command'
README = 'README.txt'
UPDATE_LIST = 'android-update.txt'
# Files a release folder holds besides release.json and its assets (tools/release/assemble.py writes them).
RELEASE_EXTRAS = ('release-info.txt', 'LICENSE.qcom', 'NOTICE.qcom')
SMALL = 16 << 20
MAX_ENTRIES = 1000
MAX_DEPTH = 6
SPARE = 256 << 20           # free space left in the cache folder after unpacking
DONE = '.unpacked'          # in an unpacked folder: the SHA-256 of the SHA256SUMS it was unpacked from

_PART = re.compile(r'[A-Za-z0-9_][A-Za-z0-9 ._+-]{0,99}\Z')
_TOP = re.compile(r'bb2droid-[0-9][A-Za-z0-9.-]{0,40}\Z')
_LINE = re.compile(r'([0-9a-f]{64})  (.+)\Z')


def _bad(what):
    return Refusal('release', 'The release zip is refused: %s.' % what)


def parts_of(name):
    """The parts of a relative path written with `/`, or None when it is not a plain one."""
    if not isinstance(name, str) or not name or name.startswith('/') or '\\' in name or len(name) > 400:
        return None
    parts = name.split('/')
    if len(parts) > MAX_DEPTH or not all(_PART.match(part) and part not in ('.', '..') for part in parts):
        return None
    return parts


def read_sums(text):
    """{path: sha256} from the text of SHA256SUMS; None when a line is malformed or a path repeats."""
    sums = {}
    for line in text.splitlines():
        match = _LINE.match(line)
        if not match or parts_of(match.group(2)) is None or match.group(2) == SUMS or match.group(2) in sums:
            return None
        sums[match.group(2)] = match.group(1)
    return sums or None


def sums_text(entries):
    """The text of SHA256SUMS for {path: sha256}, in the order of the paths."""
    return ''.join('%s  %s\n' % (entries[path], path) for path in sorted(entries))


def release_flavours(folder):
    """The flavours release.json in the folder describes completely, and the refusal of the first one that is not."""
    found, first = [], None
    for flavour in releaselib.FLAVOURS:
        try:
            releaselib.Release(folder, flavour)
            found.append(flavour)
        except Refusal as problem:
            first = first or problem
    return found, first


def release_files(description):
    """{file name: (size, sha256)} of every asset release.json names, in any flavour."""
    files = {}
    for asset in description['assets']:
        entry = (asset['size'], asset['sha256'])
        if files.setdefault(asset['file'], entry) != entry:
            raise _bad('release.json names %s twice, with different contents' % asset['file'])
    return files


class Package:
    """The checks of a release zip that need no unpacking. Raises Refusal."""

    def __init__(self, path):
        self.path = path
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError, ValueError):
            raise _bad('the file is not a zip archive, or it is damaged')
        try:
            self._check()
        except BaseException:
            self.zip.close()
            raise

    def close(self):
        self.zip.close()

    def _check(self):
        entries = self.zip.infolist()
        if not entries or len(entries) > MAX_ENTRIES:
            raise _bad('it has no entries or too many')
        self.entries, top = {}, None
        for entry in entries:
            parts = parts_of(entry.filename)
            if parts is None or len(parts) < 2:
                raise _bad('it holds a name that is not a plain path inside one folder: %r' % entry.filename[:80])
            if top is None:
                top = parts[0]
            if parts[0] != top or not _TOP.match(top):
                raise _bad('its files are not all in one folder named bb2droid-<release>')
            kind = stat.S_IFMT(entry.external_attr >> 16) if entry.create_system == 3 else 0
            if entry.is_dir() or kind not in (0, stat.S_IFREG):
                raise _bad('%s is a folder, a link or another special file' % entry.filename)
            if entry.flag_bits & 0x1:
                raise _bad('%s is encrypted' % entry.filename)
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise _bad('%s is compressed with a method other than deflate' % entry.filename)
            relative = '/'.join(parts[1:])
            if relative in self.entries:
                raise _bad('%s appears twice' % entry.filename)
            self.entries[relative] = entry
        self.top = top
        if SUMS not in self.entries or self.entries[SUMS].file_size > 1 << 18:
            raise _bad('%s is missing or too large' % SUMS)
        sums = read_sums(self._small(SUMS).decode('utf-8', 'replace'))
        if sums is None:
            raise _bad('%s is malformed' % SUMS)
        self.sums_sha256 = hashlib.sha256(self._small(SUMS)).hexdigest()
        self.sums = sums
        for relative in sorted(self.entries):
            if relative != SUMS and relative not in sums:
                raise _bad('it holds a file that %s does not list: %s' % (SUMS, relative))
        for relative in sorted(sums):
            if relative not in self.entries:
                raise _bad('a file that %s lists is missing: %s' % (SUMS, relative))
        manifest = RELEASE + '/release.json'
        if manifest not in sums:
            raise _bad('it has no %s' % manifest)
        self.manifest = self._small(manifest)
        if hashlib.sha256(self.manifest).hexdigest() != sums[manifest]:
            raise _bad('%s differs from its line in %s' % (manifest, SUMS))
        with tempfile.TemporaryDirectory(prefix='bb2droid-release-') as folder:
            with open(os.path.join(folder, 'release.json'), 'wb') as copy:
                copy.write(self.manifest)
            self.flavours, problem = release_flavours(folder)
        if not self.flavours:
            raise _bad(str(problem).replace('The release is refused: ', '').rstrip('.'))
        description = json.loads(self.manifest.decode('utf-8'))
        self.release = description['release']
        assets = release_files(description)
        self.release_paths = []
        for relative in sorted(sums):
            parts = relative.split('/')
            if parts[0] != RELEASE:
                if self.entries[relative].file_size > SMALL:
                    raise _bad('%s is larger than any file of the installer' % relative)
                continue
            if len(parts) != 2:
                raise _bad('%s is in a folder inside %s/' % (relative, RELEASE))
            name = parts[1]
            self.release_paths.append(relative)
            if name in assets:
                size, sha256 = assets[name]
                if self.entries[relative].file_size != size:
                    raise _bad('the size of %s differs from release.json' % relative)
                if sums[relative] != sha256:
                    raise _bad('the SHA-256 of %s in %s differs from release.json' % (relative, SUMS))
            elif name not in ('release.json',) + RELEASE_EXTRAS:
                raise _bad('%s/ holds a file that release.json does not name: %s' % (RELEASE, name))
            elif self.entries[relative].file_size > SMALL:
                raise _bad('%s is larger than such a file can be' % relative)
        for name in sorted(assets):
            if RELEASE + '/' + name not in sums:
                raise _bad('a file that release.json names is missing: %s' % name)

    def _small(self, relative):
        entry = self.entries[relative]
        try:
            with self.zip.open(entry) as member:
                data = member.read(SMALL + 1)
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError):
            raise _bad('%s cannot be read: the zip is damaged' % relative)
        if len(data) != entry.file_size:
            raise _bad('%s has another size than the zip says' % relative)
        return data

    def size_of(self, paths):
        return sum(self.entries[relative].file_size for relative in paths)

    def copy(self, relative, target=None):
        """Read one file, compare it with SHA256SUMS, and write it to target when one is given."""
        entry, digest, size = self.entries[relative], hashlib.sha256(), 0
        out = open(target, 'xb') if target else None
        try:
            with self.zip.open(entry) as member:
                while True:
                    block = member.read(1 << 20)
                    if not block:
                        break
                    size += len(block)
                    if size > entry.file_size:
                        break
                    digest.update(block)
                    if out:
                        out.write(block)
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError):
            raise _bad('%s cannot be read: the zip is damaged' % relative)
        finally:
            if out:
                out.close()
        if size != entry.file_size or digest.hexdigest() != self.sums[relative]:
            raise _bad('%s differs from %s' % (relative, SUMS))

    def verify(self, say=None):
        """Read every file and compare it with SHA256SUMS (nothing is written)."""
        for relative in sorted(self.sums):
            if say and self.entries[relative].file_size >= 1 << 20:
                say('  checking %s' % relative)
            self.copy(relative)
        return len(self.sums)


def unpack(path, cache, say):
    """Check a release zip and unpack its release folder into the cache. Returns the folder."""
    package = Package(path)
    try:
        say('Checking the release zip %s ...' % os.path.basename(path))
        others = [relative for relative in sorted(package.sums) if relative not in package.release_paths]
        for relative in others:
            package.copy(relative)
        base = os.path.join(cache, 'releases')
        name = '%s-%s' % (package.top, hashlib.sha256(package.manifest).hexdigest()[:12])
        folder = os.path.join(base, name)
        marker = os.path.join(folder, DONE)
        if os.path.isfile(marker) and not os.path.islink(folder):
            with open(marker, encoding='ascii') as done:
                if done.read().strip() == package.sums_sha256:
                    say('  already unpacked: %s' % folder)
                    return folder
        os.makedirs(base, mode=0o700, exist_ok=True)
        need = package.size_of(package.release_paths)
        free = shutil.disk_usage(base).free
        if need + SPARE > free:
            raise _bad('the cache folder %s has %d MiB free; unpacking needs %d MiB and leaves %d MiB'
                       % (base, free >> 20, need >> 20, SPARE >> 20))
        part = folder + '.part'
        for stale in (part, folder):
            if os.path.lexists(stale):
                shutil.rmtree(stale) if os.path.isdir(stale) and not os.path.islink(stale) else os.unlink(stale)
        os.makedirs(part, mode=0o700)
        try:
            say('Unpacking the release (%d MiB) into %s ...' % (need >> 20, folder))
            for relative in package.release_paths:
                target = os.path.join(part, relative.split('/')[1])
                if os.path.dirname(os.path.realpath(target)) != os.path.realpath(part):
                    raise _bad('%s would be written outside the cache folder' % relative)
                if package.entries[relative].file_size >= 1 << 20:
                    say('  unpacking %s' % relative)
                package.copy(relative, target)
                os.chmod(target, 0o644)
            with open(os.path.join(part, DONE), 'w', encoding='ascii') as done:
                done.write(package.sums_sha256 + '\n')
            os.rename(part, folder)
        except BaseException:
            shutil.rmtree(part, ignore_errors=True)
            raise
        for other in sorted(os.listdir(base)):
            where = os.path.join(base, other)
            if other != name and _TOP.match(other.rsplit('-', 1)[0]) and os.path.isdir(where) \
                    and not os.path.islink(where):
                shutil.rmtree(where, ignore_errors=True)
                say('  removed an older unpacked release from the cache: %s' % other)
        return folder
    finally:
        package.close()


def check_folder(top, say=None):
    """For an unzipped release zip: every file of SHA256SUMS outside release/ is there and unchanged, and
    release/release.json is the one listed. The files of release/ are checked by release.py. Returns False when
    the folder has no SHA256SUMS (a release folder that did not come from a zip)."""
    path = os.path.join(top, SUMS)
    if not os.path.isfile(path):
        return False
    with open(path, 'rb') as listing:
        sums = read_sums(listing.read(1 << 18).decode('utf-8', 'replace'))
    if sums is None:
        raise Refusal('release', 'The folder is refused: %s is malformed. Unzip the release zip again.' % SUMS)
    for relative in sorted(sums):
        parts = relative.split('/')
        if parts[0] == RELEASE and relative != RELEASE + '/release.json':
            continue
        target = os.path.join(top, *parts)
        if os.path.islink(target) or not os.path.isfile(target) \
                or releaselib.file_hash(target)[0] != sums[relative]:
            raise Refusal('release', 'The folder is refused: %s is missing or differs from %s. Unzip the release '
                                     'zip again.' % (relative, SUMS))
    if say:
        say('  the installer\'s files are the ones %s lists' % SUMS)
    return True
