#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host tests of the release zip: tools/release/package.py, installer/lib/package.py and the macOS
launcher. Run by package-test.sh.

The release folders are the installer's fixture (installer/hosttest/make_fixture_release.py), the
phone is the installer's fake phone (installer/hosttest/fakephone.py with fake-phone/ssh in place
of ssh through BB2DROID_SSH). Nothing here runs on a phone, opens Finder or Terminal, or needs the
network. What a fake phone cannot show is listed in installer/README.md.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
INSTALLER = os.path.join(ROOT, 'installer')
FAKE = os.path.join(INSTALLER, 'hosttest')
sys.path.insert(0, INSTALLER)
sys.path.insert(0, FAKE)
import fakephone  # noqa: E402
import make_fixture_release  # noqa: E402
from lib import package as packagelib  # noqa: E402

spec = importlib.util.spec_from_file_location('release_package', os.path.join(ROOT, 'tools', 'release', 'package.py'))
packer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packer)

SHELL = os.environ.get('B2D_FAKE_SH') or shutil.which('ksh') or 'ksh'
CARD_MIB = 1536
ERASE = 'erase card %d MiB' % CARD_MIB
RELEASE = '0.1.0'
TOP = 'bb2droid-%s-standard' % RELEASE
W = {}


class Options:
    def __init__(self, release, zip_path, allow_dev=False):
        self.release, self.zip, self.allow_dev = release, zip_path, allow_dev


def setUpModule():
    W['work'] = work = tempfile.mkdtemp(prefix='b2d-zip-')
    W['tool'] = tool = os.path.join(work, 'sha256-file')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c17', '-O2', '-o', tool,
                    os.path.join(ROOT, 'bb10', 'boot-chooser', 'sha256-file.c')], check=True)
    W['standard'] = os.path.join(work, 'release-standard')
    W['dev'] = os.path.join(work, 'release-dev')
    make_fixture_release.make(W['standard'], tool, release=RELEASE, flavours=('standard',), info=True)
    make_fixture_release.make(W['dev'], tool, release=RELEASE, flavours=('dev',), info=True)
    W['zip'] = pack(W['standard'], 'good')
    W['fresh'] = fakephone.create(os.path.join(work, 'fresh'), SHELL, CARD_MIB)
    # A fake phone whose two stock programs have the sizes of the real ones: the installer's own profile accepts
    # it as far as a dry run goes (the SHA-256 is compared only once the tools are on the phone).
    W['real-sizes'] = os.path.join(work, 'real-sizes')
    fakephone.clone(W['fresh'], W['real-sizes'])
    from lib import profile
    for name, (size, _sha256) in profile.FIRMWARE.items():
        with open(os.path.join(W['real-sizes'], 'proc', 'boot', name), 'wb') as stand_in:
            stand_in.write(hashlib.shake_256(name.encode()).digest(size))


def tearDownModule():
    shutil.rmtree(W['work'], ignore_errors=True)


def pack(folder, name, allow_dev=False):
    target = os.path.join(W['work'], 'zips-' + name, 'bb2droid.zip')
    os.makedirs(os.path.dirname(target))
    packer.make(Options(folder, target, allow_dev))
    return target


def run_packer(folder, target, *more):
    done = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'release', 'package.py'), '--release',
                           folder, '--zip', target] + list(more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode('utf-8', 'replace')


def copy_release(name):
    target = os.path.join(W['work'], 'copy-' + name)
    shutil.copytree(W['standard'], target)
    return target


def read_zip(path):
    """[(name, data, mode)] in the order of the zip."""
    with zipfile.ZipFile(path) as archive:
        return [(info.filename, archive.read(info), info.external_attr >> 16) for info in archive.infolist()]


def write_zip(path, entries):
    """Write (name, data, mode) entries; mode carries the file type (a link has S_IFLNK)."""
    with warnings.catch_warnings(), zipfile.ZipFile(path, 'w') as archive:
        warnings.simplefilter('ignore')         # a duplicate name is one of the cases
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = mode << 16
            archive.writestr(info, data)


def unzip(path, target):
    """Unzip the way a user would: ditto (what Finder uses) on macOS, otherwise unzip."""
    os.makedirs(target)
    if shutil.which('ditto'):
        subprocess.run(['ditto', '-x', '-k', path, target], check=True)
    elif shutil.which('unzip'):
        subprocess.run(['unzip', '-q', path, '-d', target], check=True)
    else:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                archive.extract(info, target)
                os.chmod(os.path.join(target, info.filename), (info.external_attr >> 16) & 0o777)
    return os.path.join(target, TOP)


class Phone:
    count = [0]

    def __init__(self, source='fresh'):
        self.count[0] += 1
        self.root = os.path.join(W['work'], 'phone-%d' % self.count[0])
        self.config = self.root + '-config'
        fakephone.clone(W[source], self.root)

    def env(self, **more):
        return dict(os.environ, B2D_FAKE_ROOT=self.root, B2D_FAKE_SH=SHELL, PYTHONDONTWRITEBYTECODE='1',
                    BB2DROID_SSH=os.path.join(FAKE, 'fake-phone', 'ssh'), BB2DROID_CONFIG_DIR=self.config, **more)

    def driver(self, *arguments, stdin=''):
        """The installer with the fake phone's firmware profile (installer/hosttest/driver.py)."""
        done = subprocess.run([sys.executable, os.path.join(FAKE, 'driver.py')] + list(arguments),
                              input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env())
        return done.returncode, done.stdout.decode('utf-8', 'replace')

    def launcher(self, folder, stdin='', path=None, arguments=(), events=(), env=None):
        """Run the launcher. events: what happens to the phone while `go` waits (fakephone.GO_TEST_SOURCE; only an
        installer that with_fake_profile() prepared reads them), with {root} for the phone's folder."""
        listing = self.root + '-events'
        with open(listing, 'w') as target:
            target.write(''.join(line.format(root=self.root) + '\n' for line in events))
        environment = self.env(B2D_TEST_GO_EVENTS=listing, **(env or {}))
        if path is not None:
            environment['PATH'] = path
        done = subprocess.run(['/bin/sh', os.path.join(folder, packagelib.LAUNCHER)] + list(arguments),
                              input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment)
        return done.returncode, done.stdout.decode('utf-8', 'replace')

    def calls(self):
        return fakephone.calls(self.root)

    def state(self):
        return fakephone.snapshot(self.root)

    def unpacked(self):
        folder = os.path.join(self.config, 'cache', 'releases')
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def python_on_path():
    """A folder with python3 (this test's interpreter) and the programs the launcher looks for."""
    folder = os.path.join(W['work'], 'bin')
    if not os.path.isdir(folder):
        os.makedirs(folder)
        os.symlink(sys.executable, os.path.join(folder, 'python3'))
    return folder + os.pathsep + os.environ.get('PATH', '/usr/bin:/bin')


def with_fake_profile(top):
    """An unzipped release zip whose installer knows the fake phone's stand-ins for BB10's files and whose `go` does
    not wait (fakephone.GO_TEST_SOURCE), and whose SHA256SUMS says so (installer/bb2droid itself has no way to
    change its profile or its waits)."""
    # (No GPU driver file: the real ones are fetched from the network, which a host test does not touch.)
    changed = {'installer/lib/profile.py': '\n# host test: the stand-ins of the fake phone\nFIRMWARE = %r\nRADIO = %r\n'
                                           'GPU_DRIVER = ()\n' % (fakephone.firmware_profile(), fakephone.radio_profile()),
               'installer/lib/go.py': fakephone.GO_TEST_SOURCE}
    sums_path = os.path.join(top, packagelib.SUMS)
    with open(sums_path) as listing:
        sums = packagelib.read_sums(listing.read())
    for relative, text in changed.items():
        path = os.path.join(top, *relative.split('/'))
        with open(path, 'a') as module:
            module.write(text)
        with open(path, 'rb') as module:
            sums[relative] = hashlib.sha256(module.read()).hexdigest()
    with open(sums_path, 'w') as listing:
        listing.write(packagelib.sums_text(sums))
    return top


MOUNTS = '/dev/emmc/sd0t12 on /accounts/1000/removable/sdcard type dos\n'


class Packing(unittest.TestCase):
    def test_same_inputs_same_bytes(self):
        again = pack(W['standard'], 'again')
        with open(W['zip'], 'rb') as one, open(again, 'rb') as two:
            first = one.read()
            self.assertEqual(first, two.read())
        with open(W['zip'] + '.sha256') as record:
            self.assertEqual(record.read(), '%s  bb2droid.zip\n' % hashlib.sha256(first).hexdigest())

    def test_layout(self):
        with zipfile.ZipFile(W['zip']) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            self.assertEqual(names, sorted(names))
            relative = [name[len(TOP) + 1:] for name in names]
            self.assertTrue(all(name.startswith(TOP + '/') for name in names))
            for info in infos:
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0), info.filename)
                self.assertEqual(info.extra, b'', info.filename)
                self.assertEqual(info.create_system, 3, info.filename)
                self.assertFalse(info.is_dir(), info.filename)
                mode = info.external_attr >> 16
                executable = info.filename[len(TOP) + 1:] in ('installer/bb2droid', packagelib.LAUNCHER)
                self.assertEqual(mode, stat.S_IFREG | (0o755 if executable else 0o644), info.filename)
                stored = info.filename.endswith(('.xz', '.bar'))
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
            sums = packagelib.read_sums(archive.read(TOP + '/' + packagelib.SUMS).decode())
            self.assertEqual(sorted(sums), sorted(set(relative) - {packagelib.SUMS}))
            for name in sums:
                self.assertEqual(hashlib.sha256(archive.read(TOP + '/' + name)).hexdigest(), sums[name], name)
            with open(os.path.join(ROOT, packer.LAUNCHER_SOURCE), 'rb') as launcher:
                self.assertEqual(archive.read(TOP + '/' + packagelib.LAUNCHER), launcher.read())
            readme = archive.read(TOP + '/' + packagelib.README).decode()
            self.assertNotIn('NOT FOR PUBLICATION', readme)
        released = sorted(name for name in relative if name.startswith('release/'))
        self.assertEqual(released, sorted('release/' + name for name in os.listdir(W['standard'])))
        outside = set(name.split('/')[0] for name in relative)
        self.assertEqual(outside, {'release', 'installer', 'bb10', 'LICENSES', 'LICENSE', 'NOTICE',
                                   'THIRD-PARTY-NOTICES.md', packagelib.README, packagelib.SUMS, packagelib.LAUNCHER})

    def test_installer_files_are_the_ones_it_uses(self):
        """Every script and module the installer names is in the zip, and nothing else of installer/ and bb10/."""
        with zipfile.ZipFile(W['zip']) as archive:
            names = set(name[len(TOP) + 1:] for name in archive.namelist())
        named = {'installer/bb2droid', 'installer/sdcard/sdcard.py'}
        library = os.path.join(INSTALLER, 'lib')
        for module in sorted(os.listdir(library)):
            if not module.endswith('.py'):
                continue
            named.add('installer/lib/' + module)
            with open(os.path.join(library, module)) as source:
                text = source.read()
            for script in set(re.findall(r"'((?:phone/|\.\./)[a-z0-9_/.-]+\.sh)'", text)):
                named.add(os.path.normpath(os.path.join('installer', script)))
        for script in os.listdir(os.path.join(INSTALLER, 'phone')):
            named.add('installer/phone/' + script)
        named |= {'bb10/boot-chooser-app/FONT-LICENSE.txt'}
        self.assertEqual(set(name for name in names if name.split('/')[0] in ('installer', 'bb10')), named)

    def test_the_list_for_androids_updater(self):
        """Fork: android-update.txt is there when Android can install the release itself, and says of every file what
        the zip holds."""
        def packed(name, raw):
            folder = os.path.join(W['work'], name)
            make_fixture_release.make(folder, W['tool'], release=RELEASE, emmc=True, flavours=('standard',), info=True,
                                      raw=raw)
            target = os.path.join(W['work'], name + '-zip', 'bb2droid.zip')
            os.makedirs(os.path.dirname(target))
            status, output = run_packer(folder, target)
            self.assertEqual(status, 0, output)
            return zipfile.ZipFile(target)

        def text(archive):
            return archive.read(TOP + '/' + packagelib.README).decode('ascii')

        with packed('emmc-xz', raw=False) as archive:
            self.assertNotIn(TOP + '/' + packagelib.UPDATE_LIST, archive.namelist())
            self.assertNotIn('System update', text(archive))
        with zipfile.ZipFile(W['zip']) as archive:
            self.assertNotIn(TOP + '/' + packagelib.UPDATE_LIST, archive.namelist())
            self.assertNotIn('System update', text(archive))
        with packed('emmc-raw', raw=True) as archive:
            self.assertIn('Settings, System, Advanced, System update', text(archive))
            lines = archive.read(TOP + '/' + packagelib.UPDATE_LIST).decode('ascii').splitlines()
            described = json.loads(archive.read(TOP + '/release/release.json'))
            self.assertEqual(lines[:4], ['BB2DROID-PACKAGE 1', 'release %s standard' % RELEASE, 'device classic',
                                         'cert ' + described['platform_cert_sha256']['standard']])
            self.assertEqual(lines[-1], 'end %d' % (len(lines) - 1))
            self.assertEqual([line.split()[:2] for line in lines[4:6]], [['image', 'system'], ['image', 'vendor']])
            with open(os.path.join(INSTALLER, 'phone', 'update-files'), encoding='ascii') as listing:
                wanted = [line.split()[0] for line in listing if not line.startswith('#')]
            self.assertEqual([line.split()[:2] for line in lines[6:-1]], [['file', name] for name in wanted])
            for line in lines[4:-1]:
                _word, _name, path, size, sha256 = line.split()
                data = archive.read(TOP + '/' + path)
                self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (int(size), sha256), path)
            roles = dict((asset['role'], asset['file']) for asset in described['assets'])
            self.assertEqual(lines[4].split()[2], 'release/' + roles['system.img'])
            self.assertEqual(lines[5].split()[2], 'release/' + roles['vendor-emmc.img'])

    def test_dev_only_with_allow_dev(self):
        target = os.path.join(W['work'], 'dev-refused', 'bb2droid.zip')
        os.makedirs(os.path.dirname(target))
        status, output = run_packer(W['dev'], target)
        self.assertEqual(status, 3, output)
        self.assertIn('not for publication', output)
        self.assertIn('--allow-dev', output)
        self.assertEqual(os.listdir(os.path.dirname(target)), [])
        status, output = run_packer(W['dev'], target, '--allow-dev')
        self.assertEqual(status, 0, output)
        self.assertIn('NOTE: not for publication', output)
        with zipfile.ZipFile(target) as archive:
            readme = archive.read('bb2droid-%s-dev/%s' % (RELEASE, packagelib.README)).decode()
        self.assertTrue(readme.startswith('NOT FOR PUBLICATION.'), readme[:200])
        self.assertNotIn('The GPU driver is not in this zip', readme)

    def test_test_keys_release_says_so(self):
        """Fork: a standard release that says it is signed with the public AOSP test keys is packed for
        publication, with test-keys in the names; the keys without that line stay not for publication."""
        def info_of(name, *lines):
            folder = copy_release(name)
            with open(os.path.join(folder, 'release-info.txt'), encoding='ascii') as source:
                text = source.read().replace('platform_cert_is_aosp_test=0\n', '')
            with open(os.path.join(folder, 'release-info.txt'), 'w', encoding='ascii') as target:
                target.write(text + ''.join(line + '\n' for line in lines))
            return folder

        def packed(folder, name):
            target = os.path.join(W['work'], 'test-keys-zip-%s' % os.path.basename(folder), name, name + '.zip')
            os.makedirs(os.path.dirname(target))
            status, output = run_packer(folder, target)
            if status:
                self.assertEqual(os.listdir(os.path.dirname(target)), [], output)
            return status, output, target

        # the keys without the line that names them: as before
        status, output, _ = packed(info_of('test-cert-unnamed', 'platform_cert_is_aosp_test=1'), 'bb2droid-test-keys')
        self.assertEqual(status, 3, output)
        self.assertIn('images signed with the public AOSP test certificate', output)
        # the line without the keys
        status, output, _ = packed(info_of('test-name-only', 'platform_cert_is_aosp_test=0', 'signing=aosp-test-keys'),
                                   'bb2droid-test-keys')
        self.assertEqual(status, 3, output)
        self.assertIn('without the public AOSP test certificate', output)
        # both: for publication, when the zip's own name says it
        folder = info_of('test-keys', 'platform_cert_is_aosp_test=1', 'signing=aosp-test-keys')
        status, output, _ = packed(folder, 'bb2droid')
        self.assertEqual(status, 3, output)
        self.assertIn('the name of the zip must contain test-keys', output)
        status, output, target = packed(folder, 'bb2droid-%s-standard-test-keys' % RELEASE)
        self.assertEqual(status, 0, output)
        self.assertNotIn('not for publication', output)
        top = 'bb2droid-%s-standard-test-keys' % RELEASE
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(set(name.split('/')[0] for name in archive.namelist()), {top})
            readme = archive.read('%s/%s' % (top, packagelib.README)).decode()
        self.assertFalse(readme.startswith('NOT FOR PUBLICATION.'), readme[:200])
        self.assertIn('This release is signed with the public AOSP test keys', readme)
        # rule 13: the zip says what the installer fetches, and from where
        self.assertIn('The GPU driver is not in this zip', readme)
        self.assertIn('https://github.com/AdrianDC/proprietary_vendor_sony', readme)
        self.assertIn('https://github.com/giannoccarol/bb2droid/blob/main/docs/install.md', readme)
        # the installer takes it as any zip
        opened = packagelib.Package(target)
        try:
            self.assertEqual((opened.top, opened.flavours, opened.release), (top, ['standard'], RELEASE))
            opened.verify(lambda text: None)
        finally:
            opened.close()
        # a dev release with the line is still a dev release
        dev = os.path.join(W['work'], 'copy-dev-test-keys')
        shutil.copytree(W['dev'], dev)
        with open(os.path.join(dev, 'release-info.txt'), 'a', encoding='ascii') as target_file:
            target_file.write('signing=aosp-test-keys\n')
        status, output, _ = packed(dev, 'bb2droid-dev-test-keys')
        self.assertEqual(status, 3, output)
        self.assertIn('the dev flavour', output)

    def test_refusals(self):
        def changed_asset(folder):
            with open(os.path.join(folder, 'start.sh'), 'r+b') as asset:
                asset.write(b'X')

        def extra_file(folder):
            with open(os.path.join(folder, '.DS_Store'), 'wb') as extra:
                extra.write(b'\0')

        def no_info(folder):
            os.unlink(os.path.join(folder, 'release-info.txt'))

        def dev_switch(folder):
            path = os.path.join(folder, 'release-info.txt')
            with open(path) as info:
                text = info.read()
            with open(path, 'w') as info:
                info.write(text.replace('usb_root_shell=0', 'usb_root_shell=1'))

        def broken_json(folder):
            with open(os.path.join(folder, 'release.json'), 'a') as description:
                description.write('{')

        def link(folder):
            os.symlink('start.sh', os.path.join(folder, 'start-link.sh'))

        for name, change, expected in (('changed asset', changed_asset, 'does not verify'),
                                       ('extra file', extra_file, 'does not name: .DS_Store'),
                                       ('no release-info', no_info, 'no release-info.txt'),
                                       ('USB root shell', dev_switch, 'a root shell on the USB port'),
                                       ('release.json', broken_json, 'does not verify'),
                                       ('link', link, 'not a plain file')):
            with self.subTest(name):
                folder = copy_release(name.replace(' ', '-'))
                change(folder)
                target = os.path.join(W['work'], 'refused-' + name.replace(' ', '-'), 'bb2droid.zip')
                os.makedirs(os.path.dirname(target))
                status, output = run_packer(folder, target)
                self.assertEqual(status, 3, output)
                self.assertIn(expected, output)
                self.assertEqual(os.listdir(os.path.dirname(target)), [])
        status, output = run_packer(W['standard'], W['zip'])
        self.assertEqual(status, 3, output)
        self.assertIn('exists already', output)


class ZipChecks(unittest.TestCase):
    """A zip the installer refuses is refused before anything is unpacked and before the phone is contacted."""

    def variant(self, name, change):
        entries = read_zip(W['zip'])
        entries = change(entries)
        path = os.path.join(W['work'], 'bad-%s.zip' % name.replace(' ', '-'))
        write_zip(path, entries)
        return path

    @staticmethod
    def edit_sums(entries, edit):
        out = []
        for name, data, mode in entries:
            if name == TOP + '/' + packagelib.SUMS:
                sums = packagelib.read_sums(data.decode())
                edit(sums)
                data = packagelib.sums_text(sums).encode()
            out.append((name, data, mode))
        return out

    def test_refused_before_the_phone(self):
        regular = stat.S_IFREG | 0o644
        asset = TOP + '/release/start.sh'

        def add(name, data=b'x\n', mode=regular, listed=None):
            def change(entries):
                entries = entries + [(name, data, mode)]
                if listed:
                    entries = self.edit_sums(entries, lambda sums: sums.update({listed: hashlib.sha256(data).hexdigest()}))
                return entries
            return change

        def drop(name, unlist=False):
            def change(entries):
                entries = [entry for entry in entries if entry[0] != TOP + '/' + name]
                if unlist:
                    entries = self.edit_sums(entries, lambda sums: sums.pop(name))
                return entries
            return change

        def replace(name, data, relist=False):
            def change(entries):
                entries = [(entry[0], data if entry[0] == TOP + '/' + name else entry[1], entry[2]) for entry in entries]
                if relist:
                    entries = self.edit_sums(entries, lambda sums: sums.update({name: hashlib.sha256(data).hexdigest()}))
                return entries
            return change

        with zipfile.ZipFile(W['zip']) as archive:
            start = archive.read(asset)
            description = archive.read(TOP + '/release/release.json')
        flipped = bytes([start[0] ^ 1]) + start[1:]
        cases = (
            ('traversal', add(TOP + '/release/../../evil', listed='release/../../evil'), 'not a plain path'),
            ('absolute', add('/tmp/evil'), 'not a plain path'),
            ('backslash', add(TOP + '\\..\\evil'), 'not a plain path'),
            ('second folder', add('other/evil'), 'not all in one folder'),
            ('symlink', add(TOP + '/release/link', b'release.json', stat.S_IFLNK | 0o777, listed='release/link'),
             'a link'),
            ('folder entry', add(TOP + '/release/more/', b'', stat.S_IFDIR | 0o755), 'not a plain path'),
            ('extra file', add(TOP + '/release/extra.txt'), 'does not list: release/extra.txt'),
            ('extra file listed', add(TOP + '/release/extra.txt', listed='release/extra.txt'),
             'release.json does not name: extra.txt'),
            ('duplicate', add(asset, start), 'appears twice'),
            ('missing file', drop('release/start.sh'), 'lists is missing: release/start.sh'),
            ('missing file and line', drop('release/start.sh', unlist=True),
             'release.json names is missing: start.sh'),
            ('missing SHA256SUMS', drop(packagelib.SUMS), 'SHA256SUMS is missing'),
            ('wrong hash', replace('release/start.sh', flipped), 'release/start.sh differs from SHA256SUMS'),
            ('wrong hash listed', replace('release/start.sh', flipped, relist=True),
             'SHA-256 of release/start.sh in SHA256SUMS differs from release.json'),
            ('wrong size', replace('release/start.sh', start + b'#', relist=True),
             'size of release/start.sh differs from release.json'),
            ('installer changed', replace('installer/lib/cli.py', b'# changed\n'),
             'installer/lib/cli.py differs from SHA256SUMS'),
            ('release.json changed', replace('release/release.json', description.replace(b'0.1.0', b'0.1.1')),
             'release.json differs from its line'),
        )
        for name, change, expected in cases:
            with self.subTest(name):
                path = self.variant(name, change)
                phone = Phone()
                status, output = phone.driver('install', '--release', path, stdin=ERASE + '\n')
                self.assertEqual(status, 3, output)
                self.assertIn('The release zip is refused', output)
                self.assertIn(expected, output)
                self.assertEqual(phone.calls(), [], 'the phone was contacted')
                self.assertEqual(phone.unpacked(), [])
        phone = Phone()
        not_zip = os.path.join(W['work'], 'not-a-zip.zip')
        with open(not_zip, 'wb') as junk:
            junk.write(b'PK\x03\x04 not really')
        status, output = phone.driver('install', '--release', not_zip)
        self.assertEqual((status, phone.calls()), (3, []), output)
        self.assertIn('not a zip archive', output)

    def test_good_zip_installs(self):
        phone = Phone()
        status, output = phone.driver('install', '--release', W['zip'], stdin=ERASE + '\n')
        self.assertEqual(status, 0, output)
        self.assertIn('Unpacking the release', output)
        self.assertIn('Installed release %s (standard).' % RELEASE, output)
        self.assertEqual(len(phone.unpacked()), 1)
        status, output = phone.driver('install', '--release', W['zip'])
        self.assertEqual(status, 0, output)
        self.assertIn('already unpacked', output)
        self.assertIn('Nothing to do', output)


class Launcher(unittest.TestCase):
    def unzipped(self, name):
        return unzip(W['zip'], os.path.join(W['work'], 'unzipped-' + name))

    def test_needs_python(self):
        empty = os.path.join(W['work'], 'empty-bin')
        os.makedirs(empty, exist_ok=True)
        phone = Phone()
        status, output = phone.launcher(self.unzipped('no-python'), path=empty)
        self.assertEqual(status, 1, output)
        self.assertIn('command line developer tools', output)
        self.assertIn('xcode-select --install', output)
        self.assertFalse(os.path.exists(phone.config))
        self.assertEqual(phone.calls(), [])

    def test_dry_flow_changes_nothing(self):
        """The unmodified zip, with the installer's own profile, up to the question on the summary screen."""
        top = self.unzipped('dry')
        phone = Phone('real-sizes')
        before = phone.state()
        key = os.path.join(W['work'], 'a key file')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in: never opened\n')
        dropped = key.replace(' ', '\\ ') + ' '         # as a terminal writes a file dragged into it
        status, output = phone.launcher(top, '%s\nno\n' % dropped, path=python_on_path())
        self.assertEqual(status, 3, output)
        for text in ('Release %s (standard flavour)' % RELEASE, 'the installer\'s files are the ones SHA256SUMS lists',
                     'Remembered: ssh_key=' + key, 'This run:  FIRST INSTALLATION on this phone',
                     'erase card <size> MiB', 'update card <size> MiB', 'BB10 STOPS',
                     'To continue, type yes and press Return', 'Stopped. Nothing was changed.'):
            self.assertIn(text, output)
        self.assertNotIn('open to anyone with a cable', output)
        with open(os.path.join(phone.config, 'config')) as config:
            self.assertEqual(config.read(), 'ssh_key=%s\n' % key)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(phone.config, 'config')).st_mode), 0o600)
        self.assertEqual(phone.state(), before)
        # arguments are passed on: a dry run asks nothing
        status, output = phone.launcher(top, '', path=python_on_path(), arguments=('--dry-run',))
        self.assertEqual(status, 0, output)
        self.assertIn('SSH key: %s' % key, output)
        self.assertIn('Dry run: nothing was changed', output)
        self.assertEqual(phone.state(), before)

    def stand_in_python(self, name, tk, status=0):
        """A program in place of a Python for the window: it answers the launcher's question about Tk with `tk`
        (0: it has Tk 8.6 or later) and writes down any other call, ending it with `status`. Returns (its path,
        the file with the calls)."""
        program = os.path.join(W['work'], 'window-' + name)
        with open(program, 'w') as script:
            script.write('#!/bin/sh\n# host test: stands in for a Python that could open the window\n'
                         'if [ "$1" = -c ]; then exit %d; fi\necho "$@" >> "$0.calls"\nexit %d\n' % (tk, status))
        os.chmod(program, 0o755)
        return program, program + '.calls'

    def test_double_click_opens_the_window_when_a_python_has_tk(self):
        top = self.unzipped('window')
        phone = Phone('real-sizes')
        without, _calls = self.stand_in_python('without-tk', 1)
        program, calls = self.stand_in_python('with-tk', 0)
        status, output = phone.launcher(top, '', path=python_on_path(), env={
            'BB2DROID_LAUNCHER': 'window', 'BB2DROID_LAUNCHER_PYTHONS': 'no-such-python:%s:%s' % (without, program)})
        self.assertEqual(status, 0, output)
        self.assertIn('The installer\'s window is open.', output)
        with open(calls) as record:
            self.assertEqual(record.read(), '-I -B %s gui --release %s\n'
                             % (os.path.join(top, 'installer', 'bb2droid'), os.path.join(top, 'release')))
        self.assertEqual(phone.calls(), [], 'the launcher itself asks the phone nothing')
        self.assertNotIn('== bb2droid', output, 'go was not run as well')

    def test_without_a_python_with_tk_it_goes_on_as_text(self):
        top = self.unzipped('no-window')
        key = os.path.join(W['work'], 'key-no-window')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in: never opened\n')
        without, _calls = self.stand_in_python('none-with-tk', 1)
        closed, calls = self.stand_in_python('no-display', 0, status=3)
        for pythons, line in ((without, 'No Python with Tk 8.6 or later was found for the installer\'s window, so '
                                        'the installation goes on here, as text.'),
                              (closed, 'The window could not be opened, so the installation goes on here, as text.')):
            phone = Phone('real-sizes')
            before = phone.state()
            status, output = phone.launcher(top, '%s\nno\n' % key, path=python_on_path(), env={
                'BB2DROID_LAUNCHER': 'window', 'BB2DROID_LAUNCHER_PYTHONS': pythons})
            self.assertEqual(status, 3, output)
            self.assertEqual(output.count(line), 1, output)
            self.assertIn('To continue, type yes and press Return', output)
            self.assertIn('Stopped. Nothing was changed.', output)
            self.assertEqual(phone.state(), before)
        self.assertTrue(os.path.exists(calls))

    def test_the_window_is_only_for_a_double_click(self):
        """With arguments, or without a terminal on standard input (as here), no Python is asked about Tk."""
        top = self.unzipped('not-asked')
        program, calls = self.stand_in_python('not-asked', 0)
        for extra in ({}, {'BB2DROID_LAUNCHER': 'terminal'}):
            phone = Phone('real-sizes')
            status, output = phone.launcher(top, '\n', path=python_on_path(),
                                            env=dict(extra, BB2DROID_LAUNCHER_PYTHONS=program))
            self.assertEqual(status, 3, output)
            self.assertIn('No key given. Nothing was changed.', output)
            self.assertNotIn('window', output.split('== Your SSH key')[0])
        self.assertFalse(os.path.exists(calls))

    def test_tampered_folder_is_refused(self):
        top = self.unzipped('tampered')
        with open(os.path.join(top, 'installer', 'phone', 'step.sh'), 'a') as script:
            script.write('# changed\n')
        phone = Phone('real-sizes')
        status, output = phone.launcher(top, '', path=python_on_path())
        self.assertEqual(status, 3, output)
        self.assertIn('installer/phone/step.sh is missing or differs from SHA256SUMS', output)
        self.assertEqual(phone.calls(), [])

    def test_from_the_double_click_to_android(self):
        top = with_fake_profile(self.unzipped('full'))
        phone = Phone()
        key = os.path.join(W['work'], 'key-full')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in\n')
        mounts = os.path.join(W['work'], 'mounts')
        with open(mounts, 'w') as stand_in:
            stand_in.write(MOUNTS)
        # the person: the key, yes on the summary screen (the card cannot be read yet), the card's phrase when the
        # card step asks; then, while `go` waits, the restart of BB10
        status, output = phone.launcher(top, '%s\nyes\n%s\n' % (key, ERASE), path=python_on_path(),
                                        events=('restart 1 copy %s {root}/.fake/mounts' % mounts,))
        self.assertEqual(status, 0, output)
        for text in ('erase card <size> MiB', 'To continue, type exactly:  ' + ERASE, 'Installed release %s' % RELEASE,
                     '== Restart the phone now', 'The rehearsal passed', 'The boot chooser is armed (armed=1).',
                     '== Android was started'):
            self.assertIn(text, output)
        self.assertNotIn('boot-chooser.sh set armed 1', output, 'nothing is left to do by hand')
        with open(os.path.join(phone.root, 'var', 'addons', 'bb2droid', 'manifest')) as manifest:
            self.assertIn('\nstate=installed\n', manifest.read())
        with open(os.path.join(phone.root, 'var', 'addons', 'bb2droid', 'state', 'settings')) as settings:
            self.assertIn('armed=1', settings.read().split())
        # BB10 again (Android was restarted): the key is remembered, nothing is to be installed
        os.unlink(os.path.join(phone.root, '.fake', 'gone'))
        status, output = phone.launcher(top, '', path=python_on_path(), arguments=('--dry-run',))
        self.assertEqual(status, 0, output)
        self.assertIn('SSH key: %s' % key, output)
        self.assertIn('This run:  nothing to install', output)

    def test_locked_phone_is_waited_for(self):
        top = with_fake_profile(self.unzipped('locked'))
        phone = Phone()
        state = os.path.join(phone.root, 'pps', 'services', 'navigator', 'state')
        with open(state, 'w') as navigator:
            navigator.write(fakephone.NAVIGATOR % 'locked')
        unlocked = os.path.join(W['work'], 'unlocked')
        with open(unlocked, 'w') as navigator:
            navigator.write(fakephone.NAVIGATOR % 'notLocked')
        key = os.path.join(W['work'], 'key-locked')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in\n')
        status, output = phone.launcher(top, '%s\n' % key, path=python_on_path(), arguments=('--dry-run',),
                                        events=('phone 2 copy %s {root}/pps/services/navigator/state' % unlocked,))
        self.assertEqual(status, 0, output)
        self.assertIn('The phone answers, but it is locked.', output)
        self.assertIn('The phone answers.', output)
        self.assertIn('This run:  FIRST INSTALLATION on this phone', output)

    def test_zip_given_to_guided(self):
        phone = Phone()
        key = os.path.join(W['work'], 'key-guided')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in\n')
        status, output = phone.driver('guided', '--release', W['zip'], stdin='%s\n\n\n' % key)
        self.assertEqual(status, 3, output)
        self.assertIn('Unpacking the release', output)
        self.assertIn('card      would be done (dry run)', output)
        self.assertIn('Stopped. Nothing was changed.', output)

    def test_guided_is_for_the_card(self):
        """Fork: guided knows the microSD card only and says where the internal storage is installed from."""
        phone = Phone()
        for words in (('--storage', 'emmc'), ('--storage', 'emmc', '--userdata-gib', '8')):
            status, output = phone.driver('guided', '--release', W['zip'], *words, stdin='')
            self.assertEqual(status, 3, output)
            self.assertIn('REFUSED: guided installs on the microSD card only', output)
            self.assertIn('install --storage emmc', output)
            self.assertNotIn('Unpacking the release', output)


if __name__ == '__main__':
    unittest.main(verbosity=2)
