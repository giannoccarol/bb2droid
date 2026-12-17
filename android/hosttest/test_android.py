#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of the flavour definition, android/build/flavour.py and android/ramdisk/mk-q20-ramdisk.py.
Run by run.sh.

Nothing here builds Android or needs the source tree. Key folders are made of made-up certificate
files (a few hundred bytes that only look like DER) and empty private key files: no real key is
generated or read. The ramdisks are small cpio archives made here.

Also checks that the files that implement the flavours agree with devices/classic/android/flavours.json:
the init scripts, device.mk, the overlays and android/build/run.sh. The flavour rules of device.mk and the
lock screen defaults are checked in both device trees (12L and the fork's Android 11 tree).

Checks the USB gadget rules of both device trees (init.classic.usb.rc and init.classic.dev.rc,
docs/hardware/usb.md): product IDs and function lists, the serial port first in the acm-first mode, no storage or modem function, only dev
images leaving the normal mode, the descriptor strings set once before the first enable, no public volume on
the card or the eMMC, and no file that turns adb authorisation off.

Checks the hardware test app as the build takes it (tools/hwtest-app): its module, its manifest, that device.mk
adds it outside any condition, and that its source has no logging, file, process or network calls. The camera test
app (tools/camera-test-app) goes into the device tree the same way (its own checks are in its hosttest/).

Runs boot scripts of the device tree on the computer, under every POSIX shell found (sh, dash, ksh, mksh,
bash): "q20-boot.sh firmware-import" against card images with a firmware area made here, "q20-boot.sh
data-prep", "data-fstab" and "data-check" against small userdata partition images made here (an ext4
superblock or a crypto footer of a few made-up fields; nothing is formatted, mounted or encrypted), and
q20-bt-addr.sh, and "q20-boot.sh gpu-rate" and "cpu-rate" against a made-up /proc/q20_gpu and
/proc/q20_cpufreq (files that a stand-in for the kernel rewrites when the script writes a rate; sleep is a
stand-in that returns at once), and "q20-boot.sh acm-adb" and "acm-guard" against a folder of files for the USB
gadget's sysfs nodes and stand-ins for setprop, getprop and adbd (class UsbSerialAdb). Checks that the services
of the su domain are defined only in init.classic.dev.rc and that device.mk copies that file for the dev flavour alone
(Implementation.test_root_helpers_are_only_in_the_dev_image), and the same split for the services only the dev
flavour starts in the fork's Android 11 tree, with its acm-guard's refusal outside that mode (class DevHelpers11).
Checks the tuner app (tunerapp/) as text: its lists of rates against the
helpers' and the kernel's, its manifest, its strings in both languages and its policy. A copy of
each script has its device paths pointed into a scratch folder; setprop,
getprop and log are stand-ins. The files in the firmware area are made-up bytes with a pin list of
their own; no BlackBerry file is used. Also runs install-device-tree.sh against a fake source tree.

Checks what the device tree does to keep full-screen layers and passes away from the GPU (class FillRate): the
overlay values SystemUI and the framework read, the renderer property of the GPU path, and that the two source
patches of android/patches are listed, name the files they change and agree with perf/product.prop.
No sleeps, no timeouts, nothing from the clock.
"""
import base64
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ANDROID = os.path.dirname(HERE)
ROOT = os.path.dirname(ANDROID)
DEVICE = os.path.join(ROOT, 'devices', 'classic', 'android', 'device')
# Fork: the Android 11 (LineageOS 18.1) device tree, a copy of the 12L one with its own flavour files.
DEVICE_11 = os.path.join(ROOT, 'devices', 'classic', 'android-11', 'device')
DEVICE_TREES = (DEVICE, DEVICE_11)
HWTEST_APP = os.path.join(ROOT, 'tools', 'hwtest-app')
CAMTEST_APP = os.path.join(ROOT, 'tools', 'camera-test-app')
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(ANDROID, 'build'))
import flavour  # noqa: E402

FLAVOUR_PY = os.path.join(ANDROID, 'build', 'flavour.py')
RAMDISK_PY = os.path.join(ANDROID, 'ramdisk', 'mk-q20-ramdisk.py')
W = {}


def noise(label, size):
    return hashlib.shake_256(label.encode()).digest(size)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as target:
        target.write(data if isinstance(data, bytes) else data.encode())
    return path


def fake_certificate(label):
    """PEM text around bytes that start like DER. Not a certificate; enough for the fingerprint code."""
    der = b'\x30\x82\x01\x00' + noise(label, 300)
    return der, ('-----BEGIN CERTIFICATE-----\n%s\n-----END CERTIFICATE-----\n'
                 % base64.encodebytes(der).decode().strip()).encode()


def key_folder(folder, names, label='own', same=None, skip=()):
    """A folder with <name>.x509.pem (made-up) and an empty <name>.pk8 per name. Returns {name: sha256}."""
    hashes = {}
    for name in names:
        der, pem = fake_certificate('%s-%s' % (label, same if name in (same or ()) else name))
        write(os.path.join(folder, name + '.x509.pem'), pem)
        if name + '.pk8' not in skip:
            write(os.path.join(folder, name + '.pk8'), b'')
        hashes[name] = hashlib.sha256(der).hexdigest()
    return hashes


def definition_with_test_certificates(hashes):
    data = flavour.load()
    data['signing']['aosp_test_certificates'] = dict(hashes)
    return data


def cpio(entries):
    archive = b''
    for number, (name, mode, body) in enumerate(entries + [('TRAILER!!!', 0, b'')]):
        encoded = name.encode() + b'\0'
        head = '070701' + ''.join('%08X' % value for value in (
            300 + number, mode, 0, 0, 1, 1234567, len(body), 0, 0, 0, 0, len(encoded), 0))
        archive += head.encode() + encoded
        archive += bytes(-len(archive) % 4) + body
        archive += bytes(-len(archive) % 4)
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode='wb', mtime=0, filename='') as target:
        target.write(archive + bytes(-len(archive) % 512))
    return packed.getvalue()


def ramdisk_entries(more=()):
    with open(os.path.join(DEVICE, 'rootdir', 'etc', 'fstab.classic'), 'rb') as fstab:
        entries = [('debug_ramdisk', 0o040755, b''), ('dev', 0o040755, b''), ('fstab.classic', 0o100644, fstab.read()),
                   ('init', 0o100755, noise('init', 900)), ('proc', 0o040755, b''), ('sys', 0o040755, b''),
                   ('system/etc/ramdisk/build.prop', 0o100644, b'ro.build.tags=test-keys\n')]
    return entries + [(name, 0o100644, b'') for name in more]


def cpio_listing(packed):
    data, names, at = gzip.decompress(packed), [], 0
    while True:
        fields = [int(data[at + 6 + 8 * i:at + 14 + 8 * i], 16) for i in range(13)]
        size, name_size = fields[6], fields[11]
        name = data[at + 110:at + 110 + name_size - 1].decode()
        at = (at + 110 + name_size + 3) & ~3
        body = data[at:at + size]
        at = (at + size + 3) & ~3
        if name == 'TRAILER!!!':
            return names
        names.append((name, fields[1], body))


def run(arguments, environment=None):
    done = subprocess.run([sys.executable, '-B'] + arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, **(environment or {})))
    return done.returncode, done.stdout.decode('utf-8', 'replace')


def setUpModule():
    W['work'] = tempfile.mkdtemp(prefix='b2d-android-')


def tearDownModule():
    shutil.rmtree(W['work'], ignore_errors=True)


def scratch(name):
    path = os.path.join(W['work'], name)
    os.makedirs(path)
    return path


# ---------------------------------------------------------------- the definition

class Definition(unittest.TestCase):
    def test_repository_definition(self):
        data = flavour.load()
        self.assertEqual(sorted(data['flavours']), ['dev', 'standard'])
        standard, dev = data['flavours']['standard'], data['flavours']['dev']
        self.assertEqual((standard['ramdisk'], standard['signing'], standard['build_record']), ('plain', 'own-keys', 'required'))
        self.assertTrue(standard['release_kernel'])
        self.assertEqual(standard['fixed_switches'], {'Q20_CAMERA_HAL': 'torch', 'Q20_FIRMWARE_IN_IMAGE': 'false',
                                                      'Q20_GPU_DRIVER_IN_IMAGE': 'false', 'Q20_WITH_TELEPHONY': 'false'})
        self.assertEqual((dev['ramdisk'], dev['signing']), ('debug', 'any'))
        # Item 11 of the minimum bar: the kernel pets the three watchdogs itself and for ever. q20_wdt_max=0 is
        # required, not forbidden: the word is a maximum uptime.
        self.assertEqual([rule['word'] for rule in standard['required_command_line']],
                         ['q20_wdt=takeover', 'q20_wdt_max=0', 'q20_tz=pet', 'q20_tft=pet'])
        self.assertEqual(dev['required_command_line'], [])
        self.assertFalse([rule for rule in standard['forbidden_command_line'] if 'wdt' in rule['pattern']])
        for name in data['flavours']:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, data['flavours'][name]['boot_config'])), name)
        signing = data['signing']
        self.assertIn(signing['default_key'], signing['key_names'])
        self.assertTrue(set(signing['aosp_test_certificates']) <= set(signing['key_names']))

    def test_malformed_definitions(self):
        good = flavour.load()
        changes = [
            lambda d: d['flavours']['standard'].update(ramdisk='maybe'),
            lambda d: d['flavours']['standard'].update(signing='none'),
            lambda d: d['flavours']['standard'].update(build_record='later'),
            lambda d: d['flavours']['standard'].update(release_kernel='yes'),
            lambda d: d['flavours']['standard'].pop('boot_config'),
            lambda d: d['flavours']['standard']['forbidden_command_line'].append({'pattern': '(', 'why': 'x'}),
            lambda d: d['flavours']['standard'].pop('required_command_line'),
            lambda d: d['flavours']['standard']['required_command_line'].append({'word': 'q20_wdt_max', 'why': 'x'}),
            lambda d: d['flavours']['standard']['required_command_line'].append({'word': 'q20_tz=pet now', 'why': 'x'}),
            lambda d: d['flavours']['standard']['required_command_line'].append({'word': 'q20_tz=off', 'why': 'x'}),
            lambda d: d['flavours']['standard']['required_command_line'].append({'word': 'q20_new=1'}),
            lambda d: d['flavours']['standard']['forbidden_files'].append({'path': '/x'}),
            lambda d: d['flavours']['standard']['kernel_config'].append({'option': 'CONFIG_X', 'why': 'x'}),
            lambda d: d['flavours']['dev'].update(release_kernel='false'),
            lambda d: d['signing'].update(default_key='nothere'),
            lambda d: d['signing'].update(folder_in_source_tree='/abs'),
            lambda d: d['signing'].update(aosp_test_link_folder='../out'),
            lambda d: d['signing']['aosp_test_certificates'].update(platform='12'),
            lambda d: d.update(schema=2),
        ]
        for number, change in enumerate(changes):
            data = json.loads(json.dumps(good))
            change(data)
            path = write(os.path.join(W['work'], 'definitions', '%d.json' % number), json.dumps(data))
            with self.assertRaises(flavour.Refused, msg='change %d' % number):
                flavour.load(path)
        with self.assertRaises(flavour.Refused):
            flavour.load(write(os.path.join(W['work'], 'definitions', 'broken.json'), '{'))

    def test_switches(self):
        data = flavour.load()
        fixed = {'Q20_CAMERA_HAL': 'torch', 'Q20_FIRMWARE_IN_IMAGE': 'false', 'Q20_GPU_DRIVER_IN_IMAGE': 'false',
                 'Q20_WITH_TELEPHONY': 'false'}
        self.assertEqual(flavour.switches(data, 'standard', {}), fixed)
        self.assertEqual(flavour.switches(data, 'standard', {'Q20_FIRMWARE_IN_IMAGE': 'false'}), fixed)
        with self.assertRaises(flavour.Refused):
            flavour.switches(data, 'standard', {'Q20_FIRMWARE_IN_IMAGE': 'true'})
        # Fork: a standard image carries no file of the Adreno user-space driver (the installer fetches them).
        with self.assertRaises(flavour.Refused):
            flavour.switches(data, 'standard', {'Q20_GPU_DRIVER_IN_IMAGE': 'true'})
        self.assertEqual(flavour.switches(data, 'dev', {'Q20_GPU_DRIVER_IN_IMAGE': 'true'}), {})
        # The standard flavour has the torch HAL (the release kernel has the torch, kernel patch 0150): no HAL, the
        # donor's and upstream's HAL3 (camera, which needs the test kernel's capture driver) are refused.
        for hal in ('none', 'donor', 'camera'):
            with self.assertRaises(flavour.Refused, msg=hal):
                flavour.switches(data, 'standard', {'Q20_CAMERA_HAL': hal})
        self.assertEqual(flavour.switches(data, 'dev', {'Q20_FIRMWARE_IN_IMAGE': 'true'}), {})
        # Nor telephony (as upstream): the RIL needs the test kernel's QMUX devices, which the release kernel has not.
        with self.assertRaises(flavour.Refused):
            flavour.switches(data, 'standard', {'Q20_WITH_TELEPHONY': 'true'})
        self.assertEqual(flavour.switches(data, 'dev', {'Q20_WITH_TELEPHONY': 'true'}), {})
        with self.assertRaises(flavour.Refused):
            flavour.switches(data, 'beta', {})

    def test_command_line(self):
        status, output = run([FLAVOUR_PY, 'switches', 'standard'], {'Q20_FIRMWARE_IN_IMAGE': 'false'})
        self.assertEqual((status, output), (0, 'Q20_CAMERA_HAL=torch\nQ20_FIRMWARE_IN_IMAGE=false\n'
                                               'Q20_GPU_DRIVER_IN_IMAGE=false\nQ20_WITH_TELEPHONY=false\n'))
        status, output = run([FLAVOUR_PY, 'switches', 'standard'], {'Q20_WITH_TELEPHONY': 'true'})
        self.assertEqual(status, 3, output)
        self.assertIn('Q20_WITH_TELEPHONY', output)
        status, output = run([FLAVOUR_PY, 'switches', 'standard'], {'Q20_FIRMWARE_IN_IMAGE': 'true'})
        self.assertEqual(status, 3, output)
        self.assertIn('Q20_FIRMWARE_IN_IMAGE', output)
        self.assertEqual(run([FLAVOUR_PY, 'get', 'dev', 'ramdisk']), (0, 'debug\n'))
        self.assertEqual(run([FLAVOUR_PY, 'names']), (0, 'dev\nstandard\n'))
        self.assertEqual(run([FLAVOUR_PY, 'get', 'dev', 'fixed_switches'])[0], 3)
        self.assertEqual(run([FLAVOUR_PY, 'no-such-command'])[0], 2)
        self.assertEqual(run([FLAVOUR_PY])[0], 2)


# ---------------------------------------------------------------- keys

class Keys(unittest.TestCase):
    def setUp(self):
        self.root = scratch('root-%s' % self.id().rsplit('.', 1)[-1])
        self.names = flavour.load()['signing']['key_names']

    def test_own_folder(self):
        hashes = key_folder(os.path.join(self.root, 'vendor', 'keys'), self.names)
        found = flavour.check_keys(flavour.load(), 'standard', 'vendor/keys', self.root)
        self.assertEqual(found, {'kind': 'folder', 'folder': 'vendor/keys', 'certificates': hashes,
                                 'platform_cert_sha256': hashes['platform'], 'aosp_test': False})
        status, output = run([FLAVOUR_PY, 'check-keys', 'standard', 'vendor/keys', '--root', self.root])
        self.assertEqual(status, 0, output)
        self.assertIn('platform_cert_sha256=%s\n' % hashes['platform'], output)
        self.assertIn('aosp_test=0\n', output)

    def test_der_certificate_files(self):
        folder = os.path.join(self.root, 'keys')
        key_folder(folder, self.names)
        der, _ = fake_certificate('der form')
        write(os.path.join(folder, 'platform.x509.pem'), der)
        found = flavour.check_keys(flavour.load(), 'standard', 'keys', self.root)
        self.assertEqual(found['platform_cert_sha256'], hashlib.sha256(der).hexdigest())
        write(os.path.join(folder, 'platform.x509.pem'), b'not a certificate at all')
        with self.assertRaises(flavour.Refused):
            flavour.check_keys(flavour.load(), 'standard', 'keys', self.root)

    def test_missing_private_key(self):
        key_folder(os.path.join(self.root, 'keys'), self.names, skip=('media.pk8',))
        with self.assertRaisesRegex(flavour.Refused, 'lacks media.pk8'):
            flavour.check_keys(flavour.load(), 'dev', 'keys', self.root)

    def test_standard_needs_a_folder(self):
        for keys in ('', 'aosp-test'):
            with self.assertRaisesRegex(flavour.Refused, 'your own keys'):
                flavour.check_keys(flavour.load(), 'standard', keys, self.root)
        with self.assertRaisesRegex(flavour.Refused, 'does not exist'):
            flavour.check_keys(flavour.load(), 'standard', 'vendor/none', self.root)
        for keys in ('/abs/keys', '../keys', 'vendor/../../keys'):
            with self.assertRaisesRegex(flavour.Refused, 'relative to the source tree'):
                flavour.check_keys(flavour.load(), 'standard', keys, self.root)

    def test_standard_refuses_public_test_certificates(self):
        hashes = key_folder(os.path.join(self.root, 'keys'), self.names)
        data = definition_with_test_certificates({'platform': hashes['shared']})
        with self.assertRaisesRegex(flavour.Refused, 'public AOSP test keys.*shared'):
            flavour.check_keys(data, 'standard', 'keys', self.root)
        found = flavour.check_keys(data, 'dev', 'keys', self.root)
        self.assertTrue(found['aosp_test'])

    def test_standard_refuses_a_shared_certificate(self):
        key_folder(os.path.join(self.root, 'keys'), self.names, same=('platform', 'releasekey'))
        with self.assertRaisesRegex(flavour.Refused, 'same certificate'):
            flavour.check_keys(flavour.load(), 'standard', 'keys', self.root)
        self.assertEqual(flavour.check_keys(flavour.load(), 'dev', 'keys', self.root)['kind'], 'folder')

    def aosp_folder(self):
        data = flavour.load()
        stems = ['testkey' if name == data['signing']['default_key'] else name for name in self.names]
        hashes = key_folder(os.path.join(self.root, data['signing']['aosp_test_folder']), sorted(set(stems)), 'aosp')
        return definition_with_test_certificates(hashes), hashes

    def test_dev_default_and_aosp_test(self):
        data, hashes = self.aosp_folder()
        found = flavour.check_keys(data, 'dev', '', self.root)
        self.assertEqual((found['kind'], found['folder'], found['aosp_test']),
                         ('build-default', data['signing']['aosp_test_folder'], True))
        self.assertEqual(found['certificates']['releasekey'], hashes['testkey'])
        found = flavour.check_keys(data, 'dev', 'aosp-test', self.root)
        self.assertEqual((found['kind'], found['folder']), ('aosp-test', data['signing']['aosp_test_link_folder']))

    def test_standard_with_the_test_keys_on_request(self):
        """BB2DROID_TEST_KEYS=1: the one way a flavour signed with own keys takes the public AOSP test keys."""
        data, hashes = self.aosp_folder()
        with self.assertRaisesRegex(flavour.Refused, 'your own keys.*BB2DROID_TEST_KEYS=1'):
            flavour.check_keys(data, 'standard', '', self.root)
        found = flavour.check_keys(data, 'standard', '', self.root, test_keys=True)
        self.assertEqual((found['kind'], found['folder'], found['aosp_test'], found['platform_cert_sha256']),
                         ('build-default', data['signing']['aosp_test_folder'], True, hashes['platform']))
        # Only the build's default keys: a key folder or the folder of links would make ro.build.tags say dev-keys.
        key_folder(os.path.join(self.root, 'keys'), self.names)
        for keys in ('keys', 'aosp-test'):
            with self.assertRaisesRegex(flavour.Refused, 'give no key folder'):
                flavour.check_keys(data, 'standard', keys, self.root, test_keys=True)
        with self.assertRaisesRegex(flavour.Refused, 'dev takes the AOSP test keys as it is'):
            flavour.check_keys(data, 'dev', '', self.root, test_keys=True)
        status, output = run([FLAVOUR_PY, 'check-keys', 'standard', '', '--root', self.root, '--test-keys'])
        self.assertEqual(status, 0, output)
        self.assertIn('kind=build-default\n', output)
        status, output = run([FLAVOUR_PY, 'check-keys', 'standard', '', '--root', self.root])
        self.assertEqual(status, 3, output)
        status, output = run([FLAVOUR_PY, 'check-keys', 'standard', '', '--root', self.root, '--other'])
        self.assertEqual(status, 2, output)

    def test_links_to_the_aosp_test_keys(self):
        data, hashes = self.aosp_folder()
        folder = flavour.link_aosp_test_keys(data, self.root)
        self.assertEqual(folder, data['signing']['aosp_test_link_folder'])
        target = os.path.join(self.root, folder)
        for _ in range(2):
            entries = sorted(os.listdir(target))
            self.assertEqual(entries, sorted(n + s for n in self.names for s in ('.pk8', '.x509.pem')))
            for entry in entries:
                link = os.path.join(target, entry)
                self.assertTrue(os.path.islink(link) and not os.path.isabs(os.readlink(link)))
            self.assertEqual(flavour.certificate_sha256(os.path.join(target, 'releasekey.x509.pem')), hashes['testkey'])
            flavour.link_aosp_test_keys(data, self.root)
        found = flavour.check_keys(data, 'dev', folder, self.root)
        self.assertTrue(found['aosp_test'])
        write(os.path.join(target, 'stray'), b'x')
        with self.assertRaisesRegex(flavour.Refused, 'other than links'):
            flavour.link_aosp_test_keys(data, self.root)


# ---------------------------------------------------------------- device tree state and build record

def installed_copy(target):
    """What install-device-tree.sh --tree-only makes of the repository's device tree."""
    shutil.copytree(DEVICE, target)
    os.makedirs(os.path.join(target, 'graphics'))
    for name in flavour.GRAPHICS_FILES:
        shutil.copyfile(os.path.join(ROOT, 'devices', 'classic', 'android', 'graphics', name),
                        os.path.join(target, 'graphics', name))
    for app, folder in ((HWTEST_APP, flavour.HWTEST_APP_FOLDER), (CAMTEST_APP, flavour.CAMTEST_APP_FOLDER)):
        for name in flavour.HWTEST_APP_FILES:
            source, copy = os.path.join(app, name), os.path.join(target, folder, name)
            if os.path.isdir(source):
                shutil.copytree(source, copy)
            else:
                os.makedirs(os.path.dirname(copy), exist_ok=True)
                shutil.copyfile(source, copy)


class Record(unittest.TestCase):
    def test_tree_state_of_an_installed_copy(self):
        target = os.path.join(scratch('tree'), 'classic')
        installed_copy(target)
        repository = flavour.tree_state(flavour.repository_tree_entries(ROOT))
        self.assertEqual(flavour.tree_state(flavour.installed_tree_entries(target)), repository)
        with open(os.path.join(target, 'device.mk'), 'ab') as changed:
            changed.write(b'\n')
        self.assertNotEqual(flavour.tree_state(flavour.installed_tree_entries(target)), repository)

    def product(self, root, flavour_name='dev'):
        out = os.path.join(root, 'out', 'target', 'product', 'classic')
        for image, listing, paths in (('system.img', 'installed-files.txt', ['/system/app/A/A.apk', '/system/app/B/B.apk',
                                                                             '/system/bin/sh']),
                                      ('vendor.img', 'installed-files-vendor.txt', ['/vendor/bin/q20-boot.sh']),
                                      ('ramdisk.img', 'installed-files-ramdisk.txt', ['/ramdisk/init'])):
            write(os.path.join(out, image), noise(image, 5000))
            write(os.path.join(out, listing), ''.join('%12d  %s\n' % (100, path) for path in reversed(paths)))
        write(os.path.join(out, 'system', 'build.prop'), '# x\nro.build.type=userdebug\nro.build.tags=dev-keys\n')
        write(os.path.join(out, 'vendor', 'build.prop'), 'ro.vendor.q20.flavour=%s\nro.build.tags=x\n' % flavour_name)
        write(os.path.join(out, 'obj', 'PACKAGING', 'apkcerts_intermediates', 'lineage_classic-apkcerts-eng.txt'),
              'name="A.apk" certificate="keys/platform.x509.pem" private_key="keys/platform.pk8" partition="system"\n'
              'name="B.apk" certificate="PRESIGNED" private_key="" partition="system"\n'
              'name="CtsTest.apk" certificate="cts/certs/x.x509.pem" private_key="cts/certs/x.pk8" partition="data"\n')
        installed_copy(os.path.join(root, 'device', 'blackberry', 'classic'))
        return out

    def test_record(self):
        root = scratch('record')
        out = self.product(root, 'standard')
        hashes = key_folder(os.path.join(root, 'keys'), flavour.load()['signing']['key_names'])
        record_path = os.path.join(root, 'record.json')
        status, output = run([FLAVOUR_PY, 'record', '--flavour', 'standard', '--root', root, '--product-out', out,
                              '--keys', 'keys', '--lunch', 'lineage_classic-userdebug', '--targets',
                              'systemimage vendorimage ramdisk', '--out', record_path],
                             {'Q20_FIRMWARE_IN_IMAGE': 'false', 'Q20_WITH_GMS': 'false'})
        self.assertEqual(status, 0, output)
        record = flavour.read_record(record_path)
        self.assertEqual(record['flavour'], 'standard')
        self.assertEqual(sorted(record['images']), ['ramdisk.img', 'system.img', 'vendor.img'])
        self.assertEqual(record['images']['system.img']['sha256'], hashlib.sha256(noise('system.img', 5000)).hexdigest())
        self.assertEqual(record['images']['system.img']['files'], ['/system/app/A/A.apk', '/system/app/B/B.apk',
                                                                   '/system/bin/sh'])
        self.assertEqual(record['signing']['platform_cert_sha256'], hashes['platform'])
        self.assertEqual(record['properties'], {'ro.build.type': 'userdebug', 'ro.build.tags': 'dev-keys',
                                                'ro.vendor.q20.flavour': 'standard'})
        self.assertEqual(record['switches']['Q20_FIRMWARE_IN_IMAGE'], 'false')
        self.assertEqual(record['apk_certificates'], {'A.apk': 'keys/platform.x509.pem', 'B.apk': 'PRESIGNED'})
        self.assertEqual(record['device_tree_sha256'], flavour.tree_state(flavour.repository_tree_entries(ROOT)))
        with open(record_path, encoding='utf-8') as written:
            self.assertNotIn(root, written.read())

    def test_record_names_only_the_images_built(self):
        root = scratch('record-vendor')
        out = self.product(root)
        key_folder(os.path.join(root, 'keys'), flavour.load()['signing']['key_names'])
        data = flavour.record(flavour.load(), 'dev', root, out, 'keys', 'l', ['vendorimage'], {})
        self.assertEqual(sorted(data['images']), ['vendor.img'])
        data = flavour.record(flavour.load(), 'dev', root, out, 'keys', 'l', ['droid'], {})
        self.assertEqual(sorted(data['images']), ['ramdisk.img', 'system.img', 'vendor.img'])

    def test_record_refuses_test_keys_for_standard(self):
        root = scratch('record-test-keys')
        out = self.product(root)
        with self.assertRaises(flavour.Refused):
            flavour.record(flavour.load(), 'standard', root, out, '', 'l', ['systemimage'], {})

    def test_record_of_standard_with_the_test_keys_on_request(self):
        root = scratch('record-test-keys-asked')
        out = self.product(root, 'standard')
        data = flavour.load()
        stems = sorted(set('testkey' if name == data['signing']['default_key'] else name
                           for name in data['signing']['key_names']))
        hashes = key_folder(os.path.join(root, data['signing']['aosp_test_folder']), stems, 'aosp')
        data = definition_with_test_certificates(hashes)
        made = flavour.record(data, 'standard', root, out, '', 'l', ['systemimage'],
                              {'BB2DROID_FLAVOUR': 'standard', 'BB2DROID_TEST_KEYS': '1', 'HOME': '/'})
        self.assertEqual((made['signing']['kind'], made['signing']['aosp_test'], made['signing']['platform_cert_sha256']),
                         ('build-default', True, hashes['platform']))
        self.assertEqual(made['switches'], {'BB2DROID_FLAVOUR': 'standard', 'BB2DROID_TEST_KEYS': '1'})
        # Only the value 1 is the request.
        with self.assertRaises(flavour.Refused):
            flavour.record(data, 'standard', root, out, '', 'l', ['systemimage'], {'BB2DROID_TEST_KEYS': 'yes'})

    def test_malformed_records(self):
        folder = scratch('records')
        for number, data in enumerate([{}, {'schema': 1}, {'schema': 1, 'flavour': 'dev', 'signing': {}, 'images': {
                'system.img': {'sha256': 'x', 'size': 1}}}, [1]]):
            with self.assertRaises(flavour.Refused):
                flavour.read_record(write(os.path.join(folder, '%d.json' % number), json.dumps(data)))


# ---------------------------------------------------------------- ramdisk tool

class Ramdisk(unittest.TestCase):
    def make(self, arguments, entries=None, name='out.img'):
        folder = scratch('ramdisk-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        source = write(os.path.join(folder, 'ramdisk.img'), cpio(entries or ramdisk_entries()))
        target = os.path.join(folder, name)
        status, output = run([RAMDISK_PY, source, '-o', target] + arguments)
        return status, output, source, target

    def test_plain_by_default(self):
        status, output, source, target = self.make([])
        self.assertEqual(status, 0, output)
        self.assertIn('plain ramdisk', output)
        with open(source, 'rb') as a, open(target, 'rb') as b:
            before, after = cpio_listing(a.read()), cpio_listing(b.read())
        self.assertEqual(sorted(before), after)
        self.assertFalse({'force_debuggable', 'adb_debug.prop'} & set(name for name, _, _ in after))
        with open(target + '.txt') as listing:
            self.assertTrue(listing.read().startswith('mode   plain\n'))
        status, listing = run([RAMDISK_PY, target, '--list'])
        self.assertEqual(status, 0)
        self.assertNotIn('force_debuggable', listing)
        self.assertNotIn('adb_debug.prop', listing)

    def test_debug(self):
        status, output, _, target = self.make(['--debug', '--headless', '--prop', 'a.b=c'])
        self.assertEqual(status, 0, output)
        self.assertIn('DEBUG ramdisk', output)
        with open(target, 'rb') as packed:
            entries = dict((name, body) for name, _, body in cpio_listing(packed.read()))
        self.assertEqual(entries['force_debuggable'], b'')
        prop = entries['adb_debug.prop'].decode()
        for line in ('ro.adb.secure=0', 'ro.debuggable=1', 'persist.sys.usb.config=adb',
                     'ro.zygote.disable_gl_preload=true', 'a.b=c'):
            self.assertIn('\n' + line + '\n', prop)
        status, listing = run([RAMDISK_PY, target, '--list'])
        self.assertIn('force_debuggable', listing)

    def test_same_input_same_bytes(self):
        first, second = self.make([])[3], self.make([])[3]
        with open(first, 'rb') as a, open(second, 'rb') as b:
            self.assertEqual(a.read(), b.read())

    def test_refusals(self):
        for arguments in (['--headless'], ['--prop', 'a=b'], ['--debug', '--no-debug']):
            self.assertEqual(self.make(arguments)[0], 1, arguments)
        self.assertEqual(self.make(['--no-debug'])[0], 0)
        for debug_file in ('force_debuggable', 'adb_debug.prop', 'userdebug_plat_sepolicy.cil'):
            status, output, _, _ = self.make([], ramdisk_entries([debug_file]))
            self.assertEqual(status, 1, debug_file)
            self.assertIn('debug file', output)
        self.assertEqual(self.make(['--expect-fstab', os.path.join(DEVICE, 'rootdir', 'etc', 'fstab.classic.ram')])[0], 1)


# ---------------------------------------------------------------- the files that implement the flavours

def rc_blocks(path):
    """{trigger line: [command lines]} of an init script."""
    blocks, current = {}, None
    with open(path, encoding='utf-8') as source:
        for line in source:
            if line.startswith('on ') or line.startswith('service '):
                current = blocks.setdefault(line.strip(), [])
            elif current is not None and line.startswith('    ') and not line.strip().startswith('#'):
                current.append(line.strip())
            elif not line.strip():
                current = None
    return blocks


def rc_sections(path):
    """[(section line, [command lines])] of an init script in file order, as init reads it: a section runs to
    the next "on", "service" or "import" line, across empty lines (where rc_blocks ends a block)."""
    sections = []
    with open(path, encoding='utf-8') as source:
        for line in source:
            words = line.split()
            if not words or words[0].startswith('#'):
                continue
            if line[0] not in ' \t' and words[0] in ('on', 'service', 'import'):
                sections.append((line.strip(), []))
            elif sections:
                sections[-1][1].append(line.strip())
    return sections


# The dev flavour's rc file and the services it defines: all that run as root in the su domain.
DEV_RC = os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.dev.rc')
ROOT_HELPERS = ('vendor.q20-acm-shell', 'q20-acm-adb', 'q20-acm-guard', 'q20-logkmsg', 'q20-gltest')
SU_LABEL = 'seclabel u:r:su:s0'


def copied_by_device_mk(name, device=None):
    """{file of the device tree: where it goes in the image} for the PRODUCT_COPY_FILES lines of device.mk that
    a build of the flavour <name> can reach. Only conditions on BB2DROID_FLAVOUR are decided; a condition on
    any other switch counts as possible both ways, so the result is every file the flavour may get."""
    def decide(line):
        found = re.match(r'(ifeq|ifneq) \((.*),(.*)\)$', line)
        if not found:
            return None
        left, right = (side.replace('$(or $(BB2DROID_FLAVOUR),dev)', name).replace('$(BB2DROID_FLAVOUR)', name)
                       for side in found.group(2, 3))
        if '$' in left + right:
            return None
        return (left.strip() == right.strip()) == (found.group(1) == 'ifeq')

    copied, stack = {}, []
    with open(os.path.join(device or DEVICE, 'device.mk'), encoding='utf-8') as source:
        for line in source:
            line = line.strip()
            if line.startswith('#'):
                continue
            if line.startswith(('ifeq ', 'ifneq ', 'ifdef ', 'ifndef ')):
                value = decide(line)
                stack.append({'live': value is not False, 'rest': value is not True})
            elif line == 'else' or line.startswith('else '):
                value = decide(line[5:]) if line != 'else' else True
                stack[-1] = {'live': stack[-1]['rest'] and value is not False,
                             'rest': stack[-1]['rest'] and value is not True}
            elif line == 'endif':
                stack.pop()
            elif all(level['live'] for level in stack):
                for local, target in re.findall(r'\$\(LOCAL_PATH\)/([^\s:]+):(\S+)', line):
                    copied[local] = target
    assert not stack
    return copied


class Implementation(unittest.TestCase):
    rc = os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc')
    usb_rc = os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.usb.rc')
    dev_rc = DEV_RC

    def test_init_defaults_follow_the_definition(self):
        data, blocks = flavour.load(), rc_blocks(self.rc)
        for name, entry in data['flavours'].items():
            block = blocks['on early-init && property:ro.vendor.q20.flavour=%s' % name]
            for prop, value in entry['init_defaults'].items():
                boot = 'ro.boot.' + prop.split('.', 1)[1]
                self.assertIn('setprop %s ${%s:-%s}' % (prop, boot, value), block, (name, prop))
        unconditional = blocks['on early-init']
        self.assertFalse([line for line in unconditional if 'debugfs' in line or 'stayon' in line or 'suw' in line])

    def test_release_boot_configurations_leave_the_standard_defaults(self):
        """default.json and default-emmc.json, the standard flavour's boot configurations: no androidboot.q20.
        word that gives one of the flavour's init defaults another value. A word of the command line wins over
        the default: androidboot.q20.stayon=0 in these files put the screen time-out back to 60 s after every
        boot, where the definition says it is left as the user sets it."""
        standard = flavour.load()['flavours']['standard']
        self.assertEqual(standard['boot_config'], 'devices/classic/boot/default.json')
        for name in ('default.json', 'default-emmc.json'):
            with open(os.path.join(ROOT, 'devices', 'classic', 'boot', name), encoding='utf-8') as source:
                words = json.load(source)['cmdline'].split()
            for prop, value in standard['init_defaults'].items():
                word = 'androidboot.%s=' % prop.split('.', 1)[1]
                self.assertIn([found for found in words if found.startswith(word)], ([], [word + value]), (name, prop))

    def test_dev_only_services(self):
        blocks = dict(rc_blocks(self.rc), **rc_blocks(self.usb_rc), **rc_blocks(self.dev_rc))
        starts = {'vendor.q20-acm-shell': 0, 'q20-acm-adb': 0, 'q20-acm-guard': 0, 'q20-logkmsg': 0, 'q20-gltest': 0,
                  'q20-gpu-rate': 0, 'q20-cpu-rate': 0}
        for trigger, commands in blocks.items():
            if not trigger.startswith('on '):
                continue
            for service in starts:
                if 'start %s' % service in commands:
                    starts[service] += 1
                    self.assertIn('property:ro.vendor.q20.flavour=dev', trigger, service)
            if any(command.startswith('mount debugfs') for command in commands):
                self.assertIn('property:ro.vendor.q20.flavour=dev', trigger)
        self.assertTrue(all(starts.values()), starts)

    def test_root_helpers_are_only_in_the_dev_image(self):
        # The services that run as root in the su domain. A condition on the action that starts one is not
        # enough: while the phone boots permissive, a service that is defined can be asked for by name
        # (ctl.start). So the definitions are in a file that only the dev flavour installs.
        dev_blocks = rc_blocks(self.dev_rc)
        defined = {trigger.split()[1]: commands for trigger, commands in dev_blocks.items()
                   if trigger.startswith('service ')}
        self.assertEqual(sorted(defined), sorted(ROOT_HELPERS))
        for service, commands in defined.items():
            self.assertIn(SU_LABEL, commands, service)
            self.assertIn('disabled', commands, service)
        # nothing else of the device tree has the label: no other rc file, whoever installs it
        labelled = []
        for top, _, names in os.walk(DEVICE):
            for name in names:
                with open(os.path.join(top, name), 'rb') as source:
                    lines = source.read().decode('utf-8', 'replace').splitlines()
                if any('u:r:su:s0' in line and not line.strip().startswith('#') for line in lines):
                    labelled.append(os.path.relpath(os.path.join(top, name), DEVICE))
        self.assertEqual(labelled, [os.path.join('rootdir', 'etc', 'init.classic.dev.rc')])
        # device.mk copies that file for the dev flavour alone, to the place init.classic.rc imports it from
        local, target = 'rootdir/etc/init.classic.dev.rc', '$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.classic.dev.rc'
        standard, dev = copied_by_device_mk('standard'), copied_by_device_mk('dev')
        self.assertNotIn(local, standard)
        self.assertNotIn(target, standard.values())
        self.assertEqual(dev.get(local), target)
        self.assertEqual({key: value for key, value in dev.items() if key in standard and standard[key] != value}, {})
        imports = [trigger.split()[1] for trigger, _ in rc_sections(self.rc) if trigger.startswith('import ')]
        self.assertEqual(imports, ['/vendor/etc/init/hw/init.classic.usb.rc', '/vendor/etc/init/hw/init.classic.dev.rc'])
        for other in (self.usb_rc, self.dev_rc):
            self.assertFalse([trigger for trigger, _ in rc_sections(other) if trigger.startswith('import ')], other)
        for name in os.listdir(DEVICE):
            if name.endswith('.mk') and name != 'device.mk':
                with open(os.path.join(DEVICE, name), encoding='utf-8') as source:
                    self.assertNotIn('init.classic.dev.rc', source.read(), name)
        # what a standard image may get: no file with the label, and no rc file that defines, starts or
        # otherwise names one of the services outside a comment
        self.assertIn('rootdir/etc/init.classic.rc', standard)
        self.assertIn('rootdir/etc/init.classic.usb.rc', standard)
        self.assertIn('rootdir/bin/q20-boot.sh', standard)
        read = 0
        for local in sorted(standard):
            path = os.path.join(DEVICE, local)
            if not os.path.isfile(path):
                continue
            with open(path, 'rb') as source:
                text = source.read().decode('utf-8', 'replace')
            read += 1
            self.assertNotIn(SU_LABEL, text, local)
            if local.endswith('.rc'):
                for line in text.splitlines():
                    if not line.strip().startswith('#'):
                        self.assertFalse([service for service in ROOT_HELPERS if service in line], (local, line))
        self.assertGreater(read, 10)
        # the dev image has all five, each started by an action of the same file under the flavour's condition
        self.assertEqual(dev.get('rootdir/etc/init.classic.rc'), standard['rootdir/etc/init.classic.rc'])
        for service in ROOT_HELPERS:
            starting = [trigger for trigger, commands in dev_blocks.items()
                        if trigger.startswith('on ') and 'start %s' % service in commands]
            self.assertTrue(starting, service)
            for trigger in starting:
                self.assertIn('property:ro.vendor.q20.flavour=dev', trigger)

    def test_dev_rc_keeps_the_order_of_its_actions(self):
        # init runs the actions of one trigger in the order it read them: the watcher before the logcat copy on
        # post-fs, the restart of the serial shell before adb on zygote-start, as when they were in the two
        # shared files.
        triggers = [trigger for trigger, _ in rc_sections(self.dev_rc) if trigger.startswith('on ')]
        dev = ' && property:ro.vendor.q20.flavour=dev'
        self.assertEqual(triggers, [
            'on init && property:ro.boot.q20.usb=acm' + dev,
            'on zygote-start && property:ro.boot.q20.usb=acm' + dev,
            'on property:sys.usb.config=* && property:sys.usb.configfs=2',
            'on zygote-start && property:ro.boot.q20.usb=acm && property:vendor.q20.acmadb=1' + dev,
            'on property:init.svc.vendor.q20-acm-shell=stopped && property:ro.boot.q20.usb=acm' + dev,
            # fork: mode 3 (acm-first), its rules keyed on sys.usb.configfs=3, which only its own action sets
            'on init && property:ro.boot.q20.usb=acm-first' + dev]
            + ['on property:sys.usb.config=%s && property:sys.usb.configfs=3' % config
               for config in ('none', 'adb', 'mtp', 'mtp,adb', 'ptp', 'ptp,adb', 'midi', 'midi,adb')]
            + ['on property:init.svc.vendor.q20-acm-shell=stopped && property:ro.boot.q20.usb=acm-first' + dev,
            'on post-fs && property:ro.boot.q20.usb=acm && property:vendor.q20.acmguard=1' + dev,
            'on post-fs && property:ro.boot.q20.logkmsg=1' + dev,
            'on early-boot && property:ro.boot.q20.gltest=1' + dev])
        # the one action without the flavour in its condition only answers a property and starts nothing; the
        # value it waits for is set by the first action of this file alone
        blocks = rc_blocks(self.dev_rc)
        self.assertEqual(blocks['on property:sys.usb.config=* && property:sys.usb.configfs=2'],
                         ['setprop sys.usb.state ${sys.usb.config}'])
        setters = [trigger for path in (self.rc, self.usb_rc, self.dev_rc) for trigger, commands in rc_sections(path)
                   if 'setprop sys.usb.configfs 2' in commands]
        self.assertEqual(setters, [triggers[0]])
        # fork: the same for mode 3, whose rules have no flavour in their condition either
        setters = [trigger for path in (self.rc, self.usb_rc, self.dev_rc) for trigger, commands in rc_sections(path)
                   if 'setprop sys.usb.configfs 3' in commands]
        self.assertEqual(setters, ['on init && property:ro.boot.q20.usb=acm-first' + dev])

    def test_process_group_hierarchy_before_the_services(self):
        # 12L's init, zygote and system_server keep process groups under /sys/fs/cgroup and kill through them;
        # the 3.4 kernel has no cgroup v2, so a cgroup v1 hierarchy without controllers is mounted there. It has
        # to be there before a service of this file starts: a service started earlier has no group and a stop
        # sends it no signal.
        sections, usb = rc_sections(self.rc), rc_sections(self.usb_rc) + rc_sections(self.dev_rc)
        mount = 'mount cgroup none /sys/fs/cgroup nodev noexec nosuid none,name=q20procgroup'
        # the unconditional early-init action is the first action of the file that init.rc imports
        actions = [(trigger, commands) for trigger, commands in sections if trigger.startswith('on ')]
        self.assertEqual(actions[0][0], 'on early-init')
        early = actions[0][1]
        self.assertEqual(early.count(mount), 1)
        # owner as cgroups.json of AOSP has it: a new group takes it over, and system_server removes groups
        self.assertEqual(early.index('chown system system /sys/fs/cgroup'), early.index(mount) + 1)
        # nowhere else, and under no condition
        everywhere = [(trigger, command) for trigger, commands in sections + usb for command in commands
                      if '/sys/fs/cgroup' in command]
        self.assertEqual(everywhere, [('on early-init', mount), ('on early-init', early[early.index(mount) + 1])])
        # no early-init action of the device starts anything, so the first start of these files comes later
        starting = ('start ', 'restart ', 'exec ', 'exec_start ', 'exec_background ', 'class_start ')
        seen = 0
        for trigger, commands in sections + usb:
            if trigger.startswith('on early-init'):
                seen += 1
                self.assertFalse([command for command in commands if command.startswith(starting)], trigger)
        self.assertGreater(seen, 1)
        blocks = rc_blocks(self.rc)
        # the type of that hierarchy's files is cgroup; system_server makes groups there for the children of
        # the WebView and app zygotes, which AOSP's policy allows on cgroup_v2 only
        rules = self.policy_rules(os.path.join('..', 'vendor', 'hal.te'))
        self.assertIn('allow system_server cgroup:dir create_dir_perms;', rules)
        self.assertIn('allow system_server cgroup:file setattr;', rules)
        # the key daemon's own stop does not depend on init's and is still there
        self.assertIn('service q20-keys-stop /vendor/bin/q20-keys.sh stop', blocks)

    def test_service_state_triggers_use_vendor_names(self):
        # init accepts "property:init.svc.<service>" in an rc file of the vendor image without asking the policy
        # only for a service named vendor.* (system/core/init/action_parser.cpp, IsActionableProperty). Any other
        # name is a read of a platform-private property type by vendor_init: logged while permissive, and the
        # action is dropped when the phone enforces.
        blocks = dict(rc_blocks(self.rc), **rc_blocks(self.usb_rc), **rc_blocks(self.dev_rc))
        names = [name for trigger in blocks for name in re.findall(r'property:(init\.svc\.[^= ]+)=', trigger)]
        # Fork: two such triggers, one for usb=acm and one for the fork's usb=acm-first
        self.assertEqual(names, ['init.svc.vendor.q20-acm-shell', 'init.svc.vendor.q20-acm-shell'])
        self.assertIn('service vendor.q20-acm-shell /system/bin/sh', blocks)
        self.assertFalse([trigger for trigger in blocks if trigger.startswith('service q20-acm-shell')])

    def test_policy_labels_from_the_first_phone_run(self):
        # The nodes whose denials the first boot with the device policy showed, and the label each gets.
        policy = os.path.join(DEVICE, 'sepolicy', 'vendor')
        expressions, genfs = [], {}
        with open(os.path.join(policy, 'file_contexts'), encoding='utf-8') as source:
            for line in source:
                fields = line.split()
                if len(fields) == 2 and fields[0].startswith('/'):
                    expressions.append((re.compile(fields[0]), fields[1].split(':')[2]))
        with open(os.path.join(policy, 'genfs_contexts'), encoding='utf-8') as source:
            for line in source:
                fields = line.split()
                if fields[:1] == ['genfscon']:
                    genfs[(fields[1], fields[2])] = fields[3].split(':')[2]

        def types(path):
            return {name for expression, name in expressions if expression.fullmatch(path)}
        card = '/sys/devices/platform/msm_sdcc.3/mmc_host/mmc1/mmc1:0001'
        self.assertEqual(types(card + '/block/mmcblk0/mmcblk0p4/size'), {'q20_sysfs_data_size'})
        self.assertEqual(types(card + '/block/mmcblk0/mmcblk0p3/size'), set())
        self.assertEqual(types(card + '/block/mmcblk0/size'), set())
        for path in ('/sys/devices/virtual/input/input3/name', '/sys/devices/platform/q20-keypad/input/input0/name'):
            self.assertEqual(types(path), {'q20_sysfs_input_name'}, path)
        self.assertEqual(types('/sys/devices/i2c-12/12-001d/input/input6/name'),
                         {'q20_sysfs_input_name', 'q20_sysfs_sensors'})
        self.assertEqual(types('/sys/devices/virtual/input/input3/uevent'), set())
        for name in ('q20-nvram_net.txt', 'q20-nvram_net.txt.tmp'):
            self.assertEqual(types('/data/vendor/wifi/' + name), {'q20_wifi_nvram_file'}, name)
        self.assertEqual(types('/data/vendor/wifi/wpa/wpa_supplicant.conf'), set())
        self.assertEqual(genfs[('proc', '/last_kmsg')], 'q20_proc_last_kmsg')
        for gadget in ('/devices/platform/msm_otg/msm_hsusb/gadget', '/devices/platform/msm_hsusb/gadget'):
            self.assertEqual(genfs[('sysfs', gadget + '/lun')], 'sysfs_android_usb', gadget)
        # The copy "wifi-mac" writes is the file the policy names, and the helper makes it with that type.
        with open(os.path.join(DEVICE, 'rootdir', 'bin', 'q20-boot.sh'), encoding='utf-8') as source:
            script = source.read()
        self.assertIn('dir=/data/vendor/wifi\n\tdst=$dir/q20-nvram_net.txt\n', script)
        self.assertIn('> "$dst.tmp"', script)
        self.assertIn('cat /sys/class/block/mmcblk0p4/size', script)
        with open(os.path.join(policy, 'q20_boot.te'), encoding='utf-8') as source:
            self.assertIn('type_transition q20_firmware wifi_vendor_data_file:file q20_wifi_nvram_file;', source.read())
        with open(os.path.join(policy, 'property_contexts'), encoding='utf-8') as source:
            self.assertIn(['ro.bluetooth.library_name', 'u:object_r:exported_default_prop:s0', 'exact', 'string'],
                          [line.split() for line in source])

    def test_random_seed_helper_files(self):
        # q20-entropy: the seed is loaded right after data-check, in the two actions that run it, which is before
        # init.rc's post-fs-data and its "vdc keymaster earlyBootEnded"; it is saved after boot and at shutdown.
        blocks = rc_blocks(self.rc)
        tool = 'u:r:q20_entropy:s0 root root -- /vendor/bin/q20-entropy '
        check = 'exec u:r:q20_data:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh data-check'
        loading = sorted(trigger for trigger, commands in blocks.items() if 'exec ' + tool + 'load' in commands)
        self.assertEqual(loading, [
            'on late-fs && property:vendor.q20.data=sd',
            'on property:vold.decrypt=trigger_post_fs_data && property:vendor.q20.data_state=encrypted-pending'])
        for trigger in loading:
            self.assertEqual(blocks[trigger][-2:], [check, 'exec ' + tool + 'load'], trigger)
        self.assertIn('exec_background ' + tool + 'save', blocks['on property:sys.boot_completed=1'])
        self.assertEqual(blocks['on shutdown'], ['exec ' + tool + 'save'])
        made = [trigger for trigger, commands in rc_sections(self.rc)
                if 'mkdir /data/vendor/q20-entropy 0700 root root' in commands]
        self.assertEqual(made, ['on post-fs-data'])
        # The tool, the folder init makes and the names the policy labels are the same.
        with open(os.path.join(DEVICE, 'entropy', 'q20-entropy.c'), encoding='utf-8') as source:
            code = source.read()
        self.assertIn('#define SEED_DIR "/data/vendor/q20-entropy"\n', code)
        self.assertIn('__system_property_get("vendor.q20.data_state", value);', code)
        self.assertIn('return !strcmp(value, "sd") || !strcmp(value, "sd-encrypted");', code)
        policy = os.path.join(DEVICE, 'sepolicy', 'vendor')
        with open(os.path.join(policy, 'file_contexts'), encoding='utf-8') as source:
            labels = {tuple(line.split()) for line in source if 'q20-entropy' in line and not line.startswith('#')}
        self.assertEqual(labels, {
            ('/(vendor|system/vendor)/bin/q20-entropy', 'u:object_r:q20_entropy_exec:s0'),
            ('/data/vendor/q20-entropy(/.*)?', 'u:object_r:q20_entropy_data_file:s0')})
        # The domain: the one ioctl that counts entropy, the capability the kernel asks for it, its own files, and
        # nothing else. It is not permissive.
        self.assertEqual(self.policy_rules(os.path.join('..', 'vendor', 'q20_entropy.te')), [
            'type q20_entropy, domain;',
            'type q20_entropy_exec, exec_type, vendor_file_type, file_type;',
            'init_daemon_domain(q20_entropy)',
            'allow q20_entropy kmsg_device:chr_file w_file_perms;',
            'get_prop(q20_entropy, q20_state_prop)',
            'allow q20_entropy self:capability sys_admin;',
            'allowxperm q20_entropy random_device:chr_file ioctl RNDADDENTROPY;',
            'allow q20_entropy vendor_data_file:dir search;',
            'allow q20_entropy q20_entropy_data_file:dir rw_dir_perms;',
            'allow q20_entropy q20_entropy_data_file:file create_file_perms;'])
        with open(os.path.join(DEVICE, 'device.mk'), encoding='utf-8') as source:
            self.assertIn('PRODUCT_PACKAGES += \\\n    q20-entropy\n', source.read())

    def test_gpu_rate_helper_files(self):
        # The service, its two triggers, and the dev flavour's policy for it: the node labels are the paths
        # the script uses, the mark has the helper's type and the request the type the tuner app may set, and
        # the domain is not permissive.
        blocks = rc_blocks(self.rc)
        self.assertEqual(blocks['service q20-gpu-rate /system/bin/sh /vendor/bin/q20-boot.sh gpu-rate'],
                         ['disabled', 'oneshot', 'user root', 'group root', 'seclabel u:r:q20_gpu_rate:s0'])
        triggers = sorted(trigger for trigger, commands in blocks.items() if 'start q20-gpu-rate' in commands)
        self.assertEqual(triggers, [
            'on property:persist.vendor.q20.gpu_mhz=* && property:sys.boot_completed=1 && '
            'property:ro.vendor.q20.flavour=dev',
            'on property:sys.boot_completed=1 && property:ro.vendor.q20.flavour=dev'])
        dev = os.path.join(DEVICE, 'sepolicy', 'dev')
        with open(BOOT_SH, encoding='utf-8') as source:
            script = source.read()
        genfs = {}
        with open(os.path.join(dev, 'genfs_contexts'), encoding='utf-8') as source:
            for line in source:
                fields = line.split()
                if fields[:1] == ['genfscon']:
                    genfs['/%s%s' % ({'proc': 'proc', 'sysfs': 'sys'}[fields[1]], fields[2])] = fields[3]
        self.assertEqual(genfs, {
            '/proc/q20_gpu': 'u:object_r:q20_proc_gpu:s0',
            '/sys/devices/platform/kgsl-3d0.0/kgsl/kgsl-3d0/snapshot/timestamp': 'u:object_r:q20_sysfs_gpu_snapshot:s0',
            # No line for /sys/devices/virtual/thermal: the legacy Qualcomm policy has one already, and
            # checkpolicy refuses a second ("duplicate entry for genfs entry").
            '/proc/q20_cpufreq': 'u:object_r:q20_proc_cpufreq:s0'})
        action = script[script.index('\ngpu-rate)\n'):script.index('\n*)\n\techo "usage:')]
        helpers = script[script.index('# --- gpu-rate:'):script.index('\ncase "$1" in\n')]
        used = set(re.findall(r'/(?:proc|sys)/[\w./-]+', re.sub(r'(?m)^\s*#.*$', '', helpers + action)))
        self.assertEqual(used, {'/proc/q20_gpu', '/sys/devices/platform/kgsl-3d0.0/kgsl/kgsl-3d0/snapshot/timestamp'})
        self.assertIn('echo "rate $want" > /proc/q20_gpu 2>/dev/null', action)
        # every write: the rate asked for (one of the list), the rate from before a try, the rate of the boot
        self.assertEqual(sorted(set(re.findall(r'echo "?([^>|"]*)"? > /proc/q20_gpu', helpers + action))),
                         ['rate $before', 'rate $gpu_boot', 'rate $want'])
        self.assertIn('\nGPU_RATES="192 200 228 266 320 400"\n', helpers)
        self.assertEqual(self.property_contexts()[:2], [
            ['persist.vendor.q20.gpu_mhz', 'u:object_r:q20_tuner_gpu_prop:s0', 'exact', 'uint'],
            ['persist.vendor.q20.gpu_mhz_trying', 'u:object_r:q20_gpu_rate_prop:s0', 'exact', 'uint']])
        self.assertIn('GPU_RATE_PROP=persist.vendor.q20.gpu_mhz\nGPU_RATE_MARK=persist.vendor.q20.gpu_mhz_trying\n',
                      helpers)
        with open(os.path.join(dev, 'q20_gpu_rate.te'), encoding='utf-8') as source:
            rules = [line.strip() for line in source if line.strip() and not line.startswith('#')]
        self.assertEqual(rules, [
            'type q20_proc_gpu, fs_type, proc_type;',
            'type q20_sysfs_gpu_snapshot, sysfs_type, fs_type;',
            'vendor_internal_prop(q20_gpu_rate_prop)',
            'vendor_internal_prop(q20_tuner_gpu_prop)',
            'type q20_gpu_rate, domain;',
            'domain_trans(init, shell_exec, q20_gpu_rate)',
            'allow q20_gpu_rate vendor_file:file r_file_perms;',
            'allow q20_gpu_rate shell_exec:file rx_file_perms;',
            'allow q20_gpu_rate toolbox_exec:file rx_file_perms;',
            'allow q20_gpu_rate kmsg_device:chr_file w_file_perms;',
            'allow q20_gpu_rate q20_proc_gpu:file rw_file_perms;',
            'allow q20_gpu_rate q20_sysfs_gpu_snapshot:file r_file_perms;',
            'set_prop(q20_gpu_rate, q20_gpu_rate_prop)',
            'set_prop(q20_gpu_rate, q20_tuner_gpu_prop)',
            'get_prop(vendor_init, q20_tuner_gpu_prop)'])
        # The standard flavour's policy has none of it: the directory is added for the dev flavour alone.
        with open(os.path.join(DEVICE, 'BoardConfig.mk'), encoding='utf-8') as source:
            self.assertIn('ifeq ($(BB2DROID_FLAVOUR),dev)\nBOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/sepolicy/dev\nendif\n',
                          source.read())
        for name in os.listdir(os.path.join(DEVICE, 'sepolicy', 'vendor')):
            with open(os.path.join(DEVICE, 'sepolicy', 'vendor', name), encoding='utf-8') as source:
                text = source.read()
            for word in ('q20_gpu_rate', 'q20_cpu_rate', 'q20_tuner'):
                self.assertNotIn(word, text, name)
        for name, entry in flavour.load()['flavours'].items():
            self.assertEqual(entry['on_the_phone']['gpu_clock_rate_property'].startswith('never'), name != 'dev', name)
            self.assertEqual(entry['on_the_phone']['clock_tuner_app'].startswith('not in the image'), name != 'dev', name)

    def property_contexts(self):
        with open(os.path.join(DEVICE, 'sepolicy', 'dev', 'property_contexts'), encoding='utf-8') as source:
            return [line.split() for line in source if line.strip() and not line.startswith('#')]

    def policy_rules(self, name):
        with open(os.path.join(DEVICE, 'sepolicy', 'dev', name), encoding='utf-8') as source:
            return [line.strip() for line in source if line.strip() and not line.startswith('#')]

    def test_cpu_rate_helper_files(self):
        # The CPU clock helper: service, triggers, the one node it touches, its properties and its domain.
        blocks = rc_blocks(self.rc)
        self.assertEqual(blocks['service q20-cpu-rate /system/bin/sh /vendor/bin/q20-boot.sh cpu-rate'],
                         ['disabled', 'oneshot', 'user root', 'group root', 'seclabel u:r:q20_cpu_rate:s0'])
        triggers = sorted(trigger for trigger, commands in blocks.items() if 'start q20-cpu-rate' in commands)
        self.assertEqual(triggers, [
            'on property:persist.vendor.q20.cpu_mhz=* && property:sys.boot_completed=1 && '
            'property:ro.vendor.q20.flavour=dev',
            'on property:sys.boot_completed=1 && property:ro.vendor.q20.flavour=dev'])
        with open(BOOT_SH, encoding='utf-8') as source:
            script = source.read()
        action = script[script.index('\ncpu-rate)\n'):script.index('\ngpu-rate)\n')]
        helpers = script[script.index('# --- cpu-rate:'):script.index('# --- gpu-rate:')]
        used = set(re.findall(r'/(?:proc|sys)/[\w./-]+', re.sub(r'(?m)^\s*#.*$', '', helpers + action)))
        self.assertEqual(used, {'/proc/q20_cpufreq'})
        # every write is a clock of the list or the clock of the boot
        self.assertEqual(sorted(set(re.findall(r'echo "?([^>|"]*)"? > /proc/q20_cpufreq', action))),
                         ['$CPU_RATE_BOOT', '$want'])
        self.assertIn('\nCPU_RATES="384 756 1512"\nCPU_RATE_BOOT=1512\n', helpers)
        self.assertIn('CPU_RATE_PROP=persist.vendor.q20.cpu_mhz\nCPU_RATE_MARK=persist.vendor.q20.cpu_mhz_trying\n'
                      'CPU_RATE_NOW=vendor.q20.tuner.cpu_mhz\nCPU_RATE_STATE=vendor.q20.tuner.cpu_state\n', helpers)
        # the clocks are the kernel's (upstream's patch 0102, this fork's 0123), and its file is for root only: hence the
        # published state
        patch = [name for name in os.listdir(os.path.join(ROOT, 'kernel', 'msm8960', 'patches'))
                 if name.startswith('0123-')]
        with open(os.path.join(ROOT, 'kernel', 'msm8960', 'patches', patch[0]), encoding='utf-8') as source:
            kernel = source.read()
        self.assertIn('switches allowed (echo 384|756|1512)', kernel)
        self.assertIn('proc_create("q20_cpufreq", S_IRUSR | S_IWUSR, NULL', kernel)
        self.assertEqual(self.property_contexts()[2:], [
            ['persist.vendor.q20.cpu_mhz', 'u:object_r:q20_tuner_cpu_prop:s0', 'exact', 'uint'],
            ['persist.vendor.q20.cpu_mhz_trying', 'u:object_r:q20_cpu_rate_prop:s0', 'exact', 'uint'],
            ['vendor.q20.tuner.cpu_mhz', 'u:object_r:q20_cpu_rate_prop:s0', 'exact', 'uint'],
            ['vendor.q20.tuner.cpu_state', 'u:object_r:q20_cpu_rate_prop:s0', 'exact', 'enum', 'ok', 'locked', 'none']])
        self.assertEqual(self.policy_rules('q20_cpu_rate.te'), [
            'type q20_proc_cpufreq, fs_type, proc_type;',
            'vendor_internal_prop(q20_cpu_rate_prop)',
            'vendor_internal_prop(q20_tuner_cpu_prop)',
            'type q20_cpu_rate, domain;',
            'domain_trans(init, shell_exec, q20_cpu_rate)',
            'allow q20_cpu_rate vendor_file:file r_file_perms;',
            'allow q20_cpu_rate shell_exec:file rx_file_perms;',
            'allow q20_cpu_rate toolbox_exec:file rx_file_perms;',
            'allow q20_cpu_rate kmsg_device:chr_file w_file_perms;',
            'allow q20_cpu_rate q20_proc_cpufreq:file rw_file_perms;',
            'set_prop(q20_cpu_rate, q20_cpu_rate_prop)',
            'set_prop(q20_cpu_rate, q20_tuner_cpu_prop)',
            'get_prop(vendor_init, q20_tuner_cpu_prop)'])

    def test_tuner_app(self):
        app = os.path.join(DEVICE, 'tunerapp')

        def text(*parts):
            with open(os.path.join(app, *parts), encoding='utf-8') as source:
                return source.read()

        # Its lists are the helpers' lists and its properties the helpers' properties.
        status = text('src', 'org', 'q20', 'tuner', 'Status.java')
        with open(BOOT_SH, encoding='utf-8') as source:
            script = source.read()

        def java_list(name):
            return re.search(r'static final int\[\] %s = \{([\d, ]+)\};' % name, status).group(1).replace(',', '')

        def shell(name):
            return re.search(r'^%s="?([^"\n]*)"?$' % name, script, re.M).group(1)

        self.assertEqual(java_list('GPU_RATES'), shell('GPU_RATES'))
        self.assertEqual(java_list('CPU_RATES'), shell('CPU_RATES'))
        self.assertIn('static final int CPU_BOOT = %s;' % shell('CPU_RATE_BOOT'), status)
        strings = dict(re.findall(r'static final String (\w+) = "([^"]*)";', status))
        self.assertEqual({strings[name] for name in ('GPU_PROP', 'GPU_MARK', 'CPU_PROP', 'CPU_MARK', 'CPU_NOW', 'CPU_STATE')},
                         {shell(name) for name in ('GPU_RATE_PROP', 'GPU_RATE_MARK', 'CPU_RATE_PROP', 'CPU_RATE_MARK',
                                                   'CPU_RATE_NOW', 'CPU_RATE_STATE')})
        # The GPU rates are rows of the kernel's table (upstream's patch 0146, this fork's 0190, names them in its refusal).
        patch = [name for name in os.listdir(os.path.join(ROOT, 'kernel', 'msm8960', 'patches'))
                 if name.startswith('0190-')]
        with open(os.path.join(ROOT, 'kernel', 'msm8960', 'patches', patch[0]), encoding='utf-8') as source:
            rows = re.search(r'is not a row: ([\d, or]+)\\n', source.read()).group(1)
        self.assertEqual(re.findall(r'\d+', rows), ['128'] + shell('GPU_RATES').split())
        # What it reads, all of it: the GPU file, the thermal zones, the CPU files of every kernel. It writes no
        # file, starts no program and uses no network; the only thing it sets is one of the two requests.
        sources = ''.join(text('src', 'org', 'q20', 'tuner', name)
                          for name in sorted(os.listdir(os.path.join(app, 'src', 'org', 'q20', 'tuner'))))
        code = re.sub(r'(?s)/\*.*?\*/|//[^\n]*', '', sources)
        self.assertEqual(sorted(set(re.findall(r'"(/[\w./-]*)"', code))),
                         ['/proc/q20_gpu', '/sys/devices/system/cpu/', '/sys/devices/virtual/thermal/thermal_zone',
                          '/temp', '/type'])
        for word in ('FileWriter', 'OutputStream', 'RandomAccessFile', 'Runtime', 'ProcessBuilder', 'java.net',
                     'Socket', 'telephony', 'android.util.Log', 'System.out', 'SharedPreferences'):
            self.assertNotIn(word, code, word)
        self.assertEqual(re.findall(r'Props\.set\(([^)]*)\)', code), ['prop, value'])
        self.assertEqual(sorted(set(re.findall(r'\bask\((Status\.\w+|prop), ', code))), ['prop'])
        self.assertEqual(sorted(set(re.findall(r'Status\.(\w+_PROP)\b', code))), ['CPU_PROP', 'GPU_PROP'])
        # An ordinary app: no shared UID, no permission, not privileged; the platform key only selects the domain.
        manifest = text('AndroidManifest.xml')
        self.assertIn('package="org.q20.tuner"', manifest)
        for word in ('sharedUserId', 'uses-permission', 'android:persistent', '<service', '<receiver', '<provider'):
            self.assertNotIn(word, re.sub(r'(?s)<!--.*?-->', '', manifest), word)
        module = re.sub(r'(?m)^//.*$', '', text('Android.bp'))
        self.assertIn('name: "Q20Tuner"', module)
        self.assertIn('certificate: "platform"', module)
        self.assertIn('vendor: true', module)
        self.assertIn('sdk_version: "current"', module)
        for word in ('privileged', 'static_libs', 'libs:', 'platform_apis'):
            self.assertNotIn(word, module, word)
        # In the dev image only.
        with open(os.path.join(DEVICE, 'device.mk'), encoding='utf-8') as source:
            makefile = source.read()
        self.assertEqual(makefile.count('Q20Tuner\n'), 1)
        self.assertIn('ifeq ($(BB2DROID_FLAVOUR),dev)\nPRODUCT_PACKAGES += \\\n    Q20Tuner\nendif\n', makefile)
        # Its domain: the package with the platform signature, and exactly these rules.
        with open(os.path.join(DEVICE, 'sepolicy', 'dev', 'seapp_contexts'), encoding='utf-8') as source:
            contexts = [line.strip() for line in source if line.strip() and not line.startswith('#')]
        self.assertEqual(contexts, ['user=_app seinfo=platform name=org.q20.tuner domain=q20_tuner_app '
                                    'type=app_data_file levelFrom=all'])
        self.assertEqual(self.policy_rules('q20_tuner_app.te'), [
            'type q20_tuner_app, domain;',
            'app_domain(q20_tuner_app)',
            'allow q20_tuner_app app_api_service:service_manager find;',
            'set_prop(q20_tuner_app, q20_tuner_gpu_prop)',
            'set_prop(q20_tuner_app, q20_tuner_cpu_prop)',
            'get_prop(q20_tuner_app, q20_gpu_rate_prop)',
            'get_prop(q20_tuner_app, q20_cpu_rate_prop)',
            'allow q20_tuner_app q20_proc_gpu:file r_file_perms;',
            'allow q20_tuner_app sysfs_thermal:dir search;',
            'allow q20_tuner_app sysfs_thermal:file r_file_perms;'])
        # No other domain of the dev policy may set a request, apart from the helper that clears it.
        setters = []
        for name in sorted(os.listdir(os.path.join(DEVICE, 'sepolicy', 'dev'))):
            if name.endswith('.te'):
                setters += re.findall(r'set_prop\((\w+), q20_tuner_(?:gpu|cpu)_prop\)', '\n'.join(self.policy_rules(name)))
        self.assertEqual(sorted(setters), ['q20_cpu_rate', 'q20_gpu_rate', 'q20_tuner_app', 'q20_tuner_app'])
        # Both languages have every string, with the same arguments, and one hint per rate.
        def resources(folder):
            xml = re.sub(r'(?s)<!--.*?-->', '', text('res', folder, 'strings.xml'))
            plain = dict(re.findall(r'<string name="(\w+)">(.*?)</string>', xml))
            arrays = {name: re.findall(r'<item>(.*?)</item>', body)
                      for name, body in re.findall(r'(?s)<string-array name="(\w+)">(.*?)</string-array>', xml)}
            return plain, arrays
        english, english_arrays = resources('values')
        korean, korean_arrays = resources('values-ko')
        self.assertEqual(sorted(english), sorted(korean))
        for name in english:
            self.assertEqual(sorted(re.findall(r'%\d\$[ds]', english[name])),
                             sorted(re.findall(r'%\d\$[ds]', korean[name])), name)
            self.assertTrue(re.search(r'[\uac00-\ud7a3]', korean[name]) or name in ('choice_mhz', 'choice_mhz_hint'), name)
        self.assertEqual(sorted(set(re.findall(r'(?<!android\.)R\.(?:string|array)\.(\w+)', code)) | {'app_name'}),
                         sorted(list(english) + list(english_arrays)))
        self.assertIn('android:label="@string/app_name"', manifest)
        for arrays in (english_arrays, korean_arrays):
            self.assertEqual({name: len(items) for name, items in arrays.items()},
                             {'gpu_hints': len(shell('GPU_RATES').split()), 'cpu_hints': len(shell('CPU_RATES').split())})

    def test_notification_led_nodes(self):
        # What lights.msm8960 (hardware/qcom-caf/msm8960/display/liblight/lights.c) opens for the RGB LED,
        # and where the kernel driver (board-q20-led.c) puts each file below /sys/devices.
        group = ['lock', 'grpfreq', 'grppwm', 'blink']
        nodes = ['/sys/class/leds/%s/brightness' % colour for colour in ('red', 'green', 'blue')]
        nodes += ['/sys/class/leds/red/device/%s' % name for name in group]
        real = ['/devices/platform/q20-led/leds/%s/brightness' % colour for colour in ('red', 'green', 'blue')]
        real += ['/devices/platform/q20-led/%s' % name for name in group]
        with open(self.rc, encoding='utf-8') as source:  # every command of the file, whatever its trigger
            commands = [line.strip() for line in source if not line.strip().startswith('#')]
        touched = [line for line in commands if re.search(r' /sys/class/leds/(red|green|blue|white)/', line)]
        self.assertEqual(touched, ['chown system system %s' % node for node in nodes])
        labels = {}
        with open(os.path.join(DEVICE, 'sepolicy', 'vendor', 'genfs_contexts'), encoding='utf-8') as source:
            for line in source:
                fields = line.split()
                if fields[:2] == ['genfscon', 'sysfs']:
                    labels[fields[2]] = fields[3]

        def label(path):  # the kernel takes the longest genfscon path that is a prefix
            hits = [prefix for prefix in labels if path.startswith(prefix)]
            return labels[max(hits, key=len)] if hits else None
        for path in real:
            self.assertEqual(label(path), 'u:object_r:sysfs_leds:s0', path)
        for name in ('state', 'regs', 'uevent', 'power/control'):
            self.assertIsNone(label('/devices/platform/q20-led/' + name), name)
        patches = os.path.join(ROOT, 'kernel', 'msm8960', 'patches')
        for patch in [name for name in os.listdir(patches) if name.startswith('0142-') and 'notification-LED' in name]:
            with open(os.path.join(patches, patch), encoding='utf-8') as source:
                driver = source.read()
            self.assertIn('platform_device_register_simple("q20-led", -1, NULL, 0)', driver)
            self.assertIn('led_classdev_register(&q20l_pdev->dev, ', driver)
            for name in group:
                self.assertIn('__ATTR(%s, S_IRUGO | S_IWUSR, ' % name, driver)

    def test_device_makefile(self):
        data = flavour.load()
        for tree in DEVICE_TREES:
            with open(os.path.join(tree, 'device.mk'), encoding='utf-8') as source:
                text = source.read()
            for name, entry in data['flavours'].items():
                with open(os.path.join(tree, 'flavour', name + '.prop'), encoding='utf-8') as source:
                    lines = [line.strip() for line in source if line.strip() and not line.startswith('#')]
                self.assertEqual(lines, ['%s=%s' % kv for kv in sorted(entry['image_properties'].items())], tree)
            with open(os.path.join(tree, 'BoardConfig.mk'), encoding='utf-8') as source:
                self.assertIn('TARGET_VENDOR_PROP += $(DEVICE_PATH)/flavour/$(or $(BB2DROID_FLAVOUR),dev).prop', source.read(), tree)
            self.assertIn('PRODUCT_DEFAULT_DEV_CERTIFICATE := $(BB2DROID_SIGNING_KEYS)/%s' % data['signing']['default_key'], text, tree)
            # standard without a key folder stops the build unless BB2DROID_TEST_KEYS is 1, and that with a
            # key folder stops it too.
            self.assertRegex(text, r'\nelse ifeq \(\$\(BB2DROID_FLAVOUR\),standard\)\nifneq \(\$\(BB2DROID_TEST_KEYS\),1\)\n'
                                   r'\$\(error [^\n]*\)\nendif\nendif\n', tree)
            self.assertRegex(text, r'\nifneq \(\$\(BB2DROID_SIGNING_KEYS\),\)\nifeq \(\$\(BB2DROID_TEST_KEYS\),1\)\n'
                                   r'\$\(error [^\n]*\)\nendif\nPRODUCT_DEFAULT_DEV_CERTIFICATE := ', tree)
            self.assertRegex(text, r'\nifeq \(\$\(BB2DROID_FLAVOUR\),dev\)\nPRODUCT_SYSTEM_PROPERTIES \+= \\\n'
                                   r'    ro\.lockscreen\.disable\.default=true\nendif\n', tree)

    def test_optional_libraries_of_the_compiled_apps(self):
        # An app compiled in the image against an optional library that the image lacks loses its compiled
        # code at run time. Settings is the one app of the speed list that names optional libraries.
        with open(os.path.join(DEVICE, 'device.mk'), encoding='utf-8') as source:
            text = re.sub(r'(?m)^#.*$', '', source.read())
        speed = re.search(r'PRODUCT_DEXPREOPT_SPEED_APPS \+= \\\n((?:.*\\\n)*.*)\n', text).group(1).replace('\\', '').split()
        self.assertIn('Settings', speed)
        self.assertIn('PRODUCT_PACKAGES += \\\n    androidx.window.extensions \\\n    androidx.window.sidecar\n', text)
        # The phone must name the jars as the build records them in Settings.odex: system_ext is a folder of
        # the system image (no partition of its own in BoardConfig.mk), and ART compares the paths as strings.
        with open(os.path.join(DEVICE, 'BoardConfig.mk'), encoding='utf-8') as source:
            self.assertNotIn('TARGET_COPY_OUT_SYSTEM_EXT', source.read())
        with open(os.path.join(ANDROID, 'patches', 'frameworks_base-q20-window-library-paths.patch'), encoding='utf-8') as source:
            patch = source.read()
        self.assertEqual(re.findall(r'^\+ +file="(\S+)"/>$', patch, re.M),
                         ['/system/system_ext/framework/androidx.window.extensions.jar',
                          '/system/system_ext/framework/androidx.window.sidecar.jar'])

    # Lock screen defaults (docs/hardware/lock-screen.md). The dev flavour turns the lock screen off
    # through ro.lockscreen.disable.default alone, which only seeds the stored choice on empty user
    # data, so Settings can still select Swipe. config_disableLockscreenByDefault cannot be overridden
    # from Settings and is set nowhere; nothing in either tree turns the lock screen or the stock
    # menu-key unlock off for the standard flavour.
    LOCK_OVERLAY_VALUES = re.compile(r'<(bool|integer|string) name="(config_disableLockscreenByDefault|def_lockscreen_disabled'
                                     r'|config_disableMenuKeyInLockScreen)">')
    LOCK_COMMANDS = re.compile(r'\b(locksettings|lock_settings|dismiss-keyguard|disable-keyguard)\b|lockscreen\.disabled'
                               r'|\bkeyguard_disabled\b')

    def test_lock_screen_defaults(self):
        data = flavour.load()
        self.assertIn('ro.lockscreen.disable.default', data['flavours']['dev']['on_the_phone']['lock_screen'])
        self.assertNotIn('ro.lockscreen.disable.default', data['flavours']['standard']['on_the_phone']['lock_screen'])
        for tree in DEVICE_TREES:
            self.assertFalse(os.path.exists(os.path.join(tree, 'overlay-dev')), tree)
            settings = []
            for top, _, names in os.walk(tree):
                for name in names:
                    path = os.path.join(top, name)
                    where = os.path.relpath(path, tree)
                    with open(path, 'rb') as source:
                        raw = source.read()
                    if b'\0' in raw:
                        continue
                    text = raw.decode('utf-8')
                    if name.endswith('.xml'):
                        self.assertIsNone(self.LOCK_OVERLAY_VALUES.search(text), (tree, where))
                        continue
                    if not (name.endswith(('.mk', '.prop', '.rc', '.sh')) or name == 'Android.bp'):
                        continue
                    for number, line in enumerate(text.splitlines(), 1):
                        if line.lstrip().startswith('#'):
                            continue
                        self.assertIsNone(self.LOCK_COMMANDS.search(line), (tree, where, number))
                        if 'ro.lockscreen.disable.default' in line:
                            settings.append((where, line.strip()))
            self.assertEqual(settings, [('device.mk', 'ro.lockscreen.disable.default=true')], tree)

    def test_run_script_mounts_where_the_definition_says(self):
        with open(os.path.join(ANDROID, 'build', 'run.sh'), encoding='utf-8') as source:
            found = re.search(r'^KEYS_IN_TREE=(\S+)$', source.read(), re.M)
        self.assertEqual(found.group(1), flavour.load()['signing']['folder_in_source_tree'])

    def test_scripts_pass_the_test_keys_request_on(self):
        with open(os.path.join(ANDROID, 'build', 'run.sh'), encoding='utf-8') as source:
            self.assertIn('args+=(-e BB2DROID_TEST_KEYS="$BB2DROID_TEST_KEYS")', source.read())
        with open(os.path.join(ANDROID, 'build', 'build.sh'), encoding='utf-8') as source:
            text = source.read()
        # build.sh takes 1 or nothing, hands the request to the key check and exports it for device.mk.
        self.assertIn('  1) TEST_KEYS=(--test-keys) ; export BB2DROID_TEST_KEYS=1 ;;\n', text)
        self.assertIn('check-keys "$FLAVOUR" "$KEYS" --root "$ROOT" "${TEST_KEYS[@]}")', text)
        self.assertIn('  *) echo "BB2DROID_TEST_KEYS takes 1 (or nothing)', text)

    def test_shell_syntax(self):
        for name in ('build.sh', 'run.sh', 'export.sh', 'sync.sh'):
            done = subprocess.run(['bash', '-n', os.path.join(ANDROID, 'build', name)], stderr=subprocess.PIPE)
            self.assertEqual(done.returncode, 0, (name, done.stderr))


class Usb(unittest.TestCase):
    """init.classic.usb.rc of both device trees: the gadget compositions (docs/hardware/usb.md)."""
    trees = (DEVICE, os.path.join(ROOT, 'devices', 'classic', 'android-11', 'device'))
    gadget = '/sys/class/android_usb/android0/'
    # sys.usb.config -> (idProduct, function list) of the normal mode (sys.usb.configfs=0, vendor 18D1).
    # none, adb, accessory and audio_source are AOSP's own rules (init.usb.rc).
    normal = {'mtp': ('4EE1', 'mtp'), 'mtp,adb': ('4EE2', 'mtp,adb'), 'ptp': ('4EE5', 'ptp'),
              'ptp,adb': ('4EE6', 'ptp,adb'), 'midi': ('4EE8', 'midi'), 'midi,adb': ('4EE9', 'midi,adb')}
    # Functions that hand a block device to the computer or reach the modem over SMD.
    forbidden = re.compile(r'(^|,)(mass_storage|cdrom|diag|diag_mdm|serial|rmnet\w*|mbim|qdss|ccid|rndis_qc|'
                           r'ecm_qc|ncm|uasp|dtf)(,|$)')

    def blocks(self, tree):
        # the gadget rules of mode 0 (every image) and of the serial modes 2 and 3 (init.classic.dev.rc, dev only)
        etc = os.path.join(tree, 'rootdir', 'etc')
        return dict(rc_blocks(os.path.join(etc, 'init.classic.usb.rc')),
                    **rc_blocks(os.path.join(etc, 'init.classic.dev.rc')))

    def writes(self, commands):
        """{sysfs node under android0: value} of the write commands of a block."""
        found = {}
        for command in commands:
            if command.startswith('write ' + self.gadget):
                node, _, value = command[len('write ' + self.gadget):].partition(' ')
                found[node] = value
        return found

    def test_normal_mode(self):
        for tree in self.trees:
            blocks = self.blocks(tree)
            for config, (product, functions) in self.normal.items():
                commands = blocks['on property:sys.usb.config=%s && property:sys.usb.configfs=0' % config]
                written = self.writes(commands)
                self.assertEqual((written['idVendor'], written['idProduct'], written['functions']),
                                 ('18D1', product, functions), (tree, config))
                self.assertEqual((written['bDeviceClass'], written['bDeviceSubClass'], written['bDeviceProtocol']),
                                 ('0', '0', '0'), (tree, config))
                self.assertEqual(commands[-1], 'setprop sys.usb.state ${sys.usb.config}', (tree, config))
                self.assertIn('start adbd' if 'adb' in config.split(',') else 'stop adbd', commands, (tree, config))
            for trigger in blocks:
                if trigger.startswith('on property:sys.usb.config=') and trigger.endswith('configfs=0'):
                    config = trigger.split('=', 1)[1].split(' ')[0]
                    self.assertIn(config, self.normal, (tree, 'none and adb are AOSP rules'))

    def test_acm_first_mode(self):
        for tree in self.trees:
            blocks = self.blocks(tree)
            start = blocks['on init && property:ro.boot.q20.usb=acm-first && property:ro.vendor.q20.flavour=dev']
            self.assertIn('setprop sys.usb.configfs 3', start)
            written = self.writes(start)
            self.assertEqual([written[node] for node in ('idVendor', 'idProduct', 'bDeviceClass', 'bDeviceSubClass',
                                                          'bDeviceProtocol', 'functions')],
                             ['1D6B', '0104', '239', '2', '1', 'acm'], tree)
            seen = set()
            for trigger, commands in blocks.items():
                if not (trigger.startswith('on property:sys.usb.config=') and trigger.endswith('configfs=3')):
                    continue
                config = trigger.split('=', 1)[1].split(' ')[0]
                seen.add(config)
                written = self.writes(commands)
                self.assertEqual(commands[-1], 'setprop sys.usb.state ${sys.usb.config}', (tree, config))
                if config == 'none':
                    self.assertEqual(written, {}, tree)
                    self.assertIn('stop adbd', commands, tree)
                    continue
                # The same identity for every composition, ACM always first.
                self.assertEqual(sorted(written), ['enable', 'functions'], (tree, config))
                self.assertEqual(written['functions'], 'acm,' + config, (tree, config))
                self.assertIn('start adbd' if 'adb' in config.split(',') else 'stop adbd', commands, (tree, config))
            self.assertEqual(seen, set(self.normal) | {'none', 'adb'}, tree)

    def test_acm_mode_unchanged(self):
        for tree in self.trees:
            start = self.blocks(tree)['on init && property:ro.boot.q20.usb=acm && property:ro.vendor.q20.flavour=dev']
            self.assertIn('setprop sys.usb.configfs 2', start)
            written = self.writes(start)
            self.assertEqual([written[node] for node in ('idVendor', 'idProduct', 'bDeviceClass', 'functions')],
                             ['0525', 'a4a7', '2', 'acm'], tree)

    def test_only_dev_leaves_the_normal_mode(self):
        for tree in self.trees:
            for name in ('init.classic.rc', 'init.classic.usb.rc', 'init.classic.dev.rc'):
                for trigger, commands in rc_blocks(os.path.join(tree, 'rootdir', 'etc', name)).items():
                    if any(command.startswith('setprop sys.usb.configfs') for command in commands):
                        self.assertIn('property:ro.vendor.q20.flavour=dev', trigger, (tree, name))

    def test_strings_before_the_first_enable(self):
        for tree in self.trees:
            blocks = self.blocks(tree)
            first = self.writes(blocks['on init'])
            self.assertEqual((first['iManufacturer'], first['iProduct'], first['iSerial']),
                             ('${ro.product.manufacturer}', '${ro.product.model}', '${ro.serialno:-Q20LINEAGE}'), tree)
            self.assertNotIn('enable', first, tree)
            for trigger, commands in blocks.items():
                if trigger != 'on init':
                    self.assertFalse({'iManufacturer', 'iProduct', 'iSerial'} & set(self.writes(commands)),
                                     (tree, trigger))

    def test_no_storage_or_modem_functions(self):
        for tree in self.trees:
            for top, _, names in os.walk(os.path.join(tree, 'rootdir')):
                for name in names:
                    if not name.endswith('.rc'):
                        continue
                    for trigger, commands in rc_blocks(os.path.join(top, name)).items():
                        for node, value in self.writes(commands).items():
                            self.assertFalse(node.startswith('f_mass_storage'), (tree, name, trigger))
                            if node == 'functions':
                                self.assertIsNone(self.forbidden.search(value), (tree, name, trigger, value))

    def test_no_card_or_internal_storage_as_a_public_volume(self):
        # MTP shows what vold mounts. Only the emulated storage on /data, never a partition of the card or the
        # eMMC (BB10's partitions are on the eMMC).
        for tree in self.trees:
            folder = os.path.join(tree, 'rootdir', 'etc')
            for name in os.listdir(folder):
                if name.startswith('fstab.'):
                    with open(os.path.join(folder, name), encoding='utf-8') as source:
                        for line in source:
                            if 'voldmanaged' in line and not line.lstrip().startswith('#'):
                                self.assertNotRegex(line, r'mmc|sdcc|sdhci', (tree, name))

    def test_adb_authorisation_is_not_weakened(self):
        # ro.adb.secure=1 comes from vendor/lineage/config/common.mk for userdebug; only the debug ramdisk of the
        # dev flavour (mk-q20-ramdisk.py) turns it off.
        pattern = re.compile(r'ro\.adb\.secure|WITH_ADB_INSECURE|persist\.sys\.usb\.config\s*[=:]|ro\.debuggable')
        for tree in self.trees:
            for top, _, names in os.walk(tree):
                for name in names:
                    if name.endswith(('.mk', '.prop', '.rc')):
                        with open(os.path.join(top, name), encoding='utf-8', errors='replace') as source:
                            for line in source:
                                if not line.lstrip().startswith('#'):
                                    self.assertIsNone(pattern.search(line), (os.path.join(top, name), line))



# ---------------------------------------------------------------- boot scripts on the computer

SHELLS = []
for _name in ('sh', 'dash', 'ksh', 'mksh', 'bash'):
    _path = shutil.which(_name)
    if _path and os.path.realpath(_path) not in [os.path.realpath(other) for other in SHELLS]:
        SHELLS.append(_path)
BOOT_SH = os.path.join(DEVICE, 'rootdir', 'bin', 'q20-boot.sh')
# Fork: the Android 11 tree's copy, which also reads the firmware area from the eMMC file (dm-3).
BOOT_SH_11 = os.path.join(ROOT, 'devices', 'classic', 'android-11', 'device', 'rootdir', 'bin', 'q20-boot.sh')
BT_ADDR_SH = os.path.join(DEVICE, 'bluetooth', 'q20-bt-addr.sh')
SLOTS = ('wifi-fw', 'wifi-cal', 'bt-patch', 'gpu-pm4p5')
SLOT_NAMES = {'wifi-fw': ('bcmdhd_sta.bin', 'bcmdhd_apsta.bin'), 'wifi-cal': ('nvram_net.txt',),
              'bt-patch': ('BCM4334B0.hcd',), 'gpu-pm4p5': ('a225p5_pm4.fw',)}
# Where a development image keeps its own copy (Q20_FIRMWARE_IN_IMAGE=true), relative to /vendor.
IMAGE_COPY = {'wifi-fw': 'etc/wifi/bcmdhd_sta.bin', 'wifi-cal': 'etc/wifi/nvram_net.txt',
              'bt-patch': 'firmware/BCM4334B0.hcd', 'gpu-pm4p5': 'firmware/a225p5_pm4.fw'}
TMPFS = '/mnt/vendor/q20-firmware'
# Fork: the Adreno user-space driver of an image that does not carry it (Android 11 tree).
GPU_TMPFS = '/mnt/vendor/q20-gpu'
GPU_LIST = os.path.join(ROOT, 'devices', 'classic', 'android-11', 'device', 'gpu-driver', 'q20-gpu-driver.txt')


def gpu_list():
    """[(slot, sha256, size, path under /vendor)] of the device tree's list."""
    with open(GPU_LIST, encoding='utf-8') as source:
        rows = [line.split() for line in source if line.strip() and not line.startswith('#')]
    return [(slot, value, int(size), path) for slot, value, size, path in rows]


def gpu_stand_in(slot):
    """Made-up bytes in place of a driver file (they compress, as the real ones do)."""
    return (noise('gpu driver ' + slot, 700) + bytes(900)) * (3 + len(slot) % 4)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def stand_in(slot, variant=''):
    """Made-up bytes in place of BB10's file of a slot (sizes of the order of the real ones)."""
    return noise('stand-in %s%s' % (slot, variant),
                 {'wifi-fw': 40000, 'wifi-cal': 1831, 'bt-patch': 5529, 'gpu-pm4p5': 9220}[slot])


def firmware_area(files, lines=None, first='bb2droid-firmware-area 1', more=()):
    """MiB 1-3 of a card as installer/phone/firmware.sh composes them: a text header, each file at a 4 KiB boundary.
    more: (slot, bytes) of further slots after the four (the compressed files of the GPU driver)."""
    body, header, at = bytearray(3 << 20), [], 4096
    for slot, data in [(slot, files[slot]) for slot in SLOTS if slot in files] + list(more):
        body[at:at + len(data)] = data
        header.append('%s %d %d %s' % (slot, at, len(data), sha256(data)))
        at += -(-len(data) // 4096) * 4096
    text = '\n'.join([first] + (header if lines is None else lines) + ['end']) + '\n'
    body[:len(text)] = text.encode()
    return bytes(body)


def local_copy(script, root, paths, out):
    """The script with the device paths named in paths (one pass, longest first) moved under root."""
    with open(script, encoding='utf-8') as source:
        text = source.read()
    keys = sorted(paths, key=len, reverse=True)
    text = re.sub('|'.join(re.escape(key) for key in keys), lambda found: paths[found.group(0)], text)
    return write(out, text)


def tool(folder, name, body):
    path = write(os.path.join(folder, name), '#!/bin/sh\n' + body)
    os.chmod(path, 0o755)


class FirmwareImport(unittest.TestCase):
    """q20-boot.sh firmware-import: what lands in the tmpfs, the properties, the driver paths."""
    SCRIPT = BOOT_SH
    NO_AREA = 'no firmware area on the card'
    GPU = False                 # does this copy of the script also import the GPU driver (the Android 11 one does)

    def devices(self, root):
        """Where the firmware area is read from: MiB 1 to 3 of the card."""
        return {'/dev/block/mmcblk0': root + '/card.img'}, bytes(1 << 20)

    def phone(self, card=None, image=None, pins=None, tmpfs=True, gpu_pins=None, gfx='sw'):
        """gpu_pins: the text of /vendor/etc/q20-gpu-driver.txt (None: the image has no such list). gfx: what
        getprop vendor.q20.gfx answers, the graphics path the command line asked for."""
        root = scratch('fw-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        devices, before = self.devices(root)
        if card is not None:
            write(os.path.join(root, 'card.img'), before + card)
        if pins is None:
            pins = ''.join('%s %s %d\n' % (slot, sha256(stand_in(slot)), len(stand_in(slot))) for slot in SLOTS)
        if pins is not False:
            write(os.path.join(root, 'vendor', 'etc', 'q20-firmware.txt'), '# pins\n' + pins)
        for slot, data in (image or {}).items():
            write(os.path.join(root, 'vendor', IMAGE_COPY[slot]), data)
        if tmpfs:
            os.makedirs(os.path.join(root, 'tmpfs'))
        for name, value in (('firmware_path', '/vendor/etc/wifi/bcmdhd_sta.bin'), ('nvram_path', '/vendor/etc/wifi/nvram_net.txt')):
            write(os.path.join(root, 'sys', name), value + '\n')
        tool(os.path.join(root, 'bin'), 'setprop', 'echo "$1=$2" >> %s/props\n' % root)
        tool(os.path.join(root, 'bin'), 'getprop', '[ "$1" = vendor.q20.gfx ] && cat %s/gfx\n' % root)
        write(os.path.join(root, 'gfx'), gfx + '\n')
        os.makedirs(os.path.join(root, 'gputmpfs'))
        if gpu_pins is not None:
            write(os.path.join(root, 'vendor', 'etc', 'q20-gpu-driver.txt'), '# pins\n' + gpu_pins)
        if not shutil.which('sha256sum'):
            tool(os.path.join(root, 'bin'), 'sha256sum', 'shasum -a 256 "$@"\n')
        local_copy(self.SCRIPT, root, dict(devices, **{
            # each write to /dev/kmsg is a record of its own; to a file it has to append
            '> /dev/kmsg': '>> ' + root + '/kmsg',
            '/vendor/etc/q20-firmware.txt': root + '/vendor/etc/q20-firmware.txt', TMPFS: root + '/tmpfs',
            '/vendor/etc/q20-gpu-driver.txt': root + '/vendor/etc/q20-gpu-driver.txt', GPU_TMPFS: root + '/gputmpfs',
            '/vendor/lib/egl/libEGL_adreno.so': root + '/vendor/lib/egl/libEGL_adreno.so',
            '/vendor/etc/wifi/': root + '/vendor/etc/wifi/', '/vendor/firmware/': root + '/vendor/firmware/',
            '/sys/module/bcmdhd/parameters': root + '/sys'}), os.path.join(root, 'q20-boot.sh'))
        return root

    def run_import(self, root, shell):
        for name in ('props', 'kmsg'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'firmware-import'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        props, kmsg, placed = {}, '', {}
        if os.path.exists(os.path.join(root, 'props')):
            with open(os.path.join(root, 'props')) as source:
                props = dict(line.strip().split('=', 1) for line in source if line.strip())
        if os.path.exists(os.path.join(root, 'kmsg')):
            with open(os.path.join(root, 'kmsg')) as source:
                kmsg = source.read()
        if os.path.isdir(os.path.join(root, 'tmpfs')):
            for name in os.listdir(os.path.join(root, 'tmpfs')):
                with open(os.path.join(root, 'tmpfs', name), 'rb') as source:
                    placed[name] = (source.read(), os.stat(os.path.join(root, 'tmpfs', name)).st_mode & 0o777)
        return done.returncode, done.stdout.decode('utf-8', 'replace'), props, kmsg, placed

    def expect(self, root, states, files=None, gpu='absent', gpu_files=None, fallback=False):
        """Every shell: exit 0, the property and kernel line of each slot, exactly the files of the slots that are
        ok (read-only, the given bytes), the driver paths pointing into the tmpfs. For a script that imports the
        GPU driver: its state, exactly gpu_files ({name: bytes}) in its tmpfs, and whether the graphics path fell
        back to sw."""
        for shell in SHELLS:
            for folder in ('tmpfs', 'gputmpfs'):
                for name in os.listdir(os.path.join(root, folder)):
                    os.remove(os.path.join(root, folder, name))
            status, output, props, kmsg, placed = self.run_import(root, shell)
            where = '%s: %s' % (shell, output)
            self.assertEqual(status, 0, where)
            self.assertEqual(output, '', where)
            want_props, want_files = {}, {}
            for slot, state in zip(SLOTS, states):
                want_props['vendor.q20.firmware.' + slot.replace('-', '_')] = state
                self.assertIn('q20-firmware: %s %s\n' % (slot, state), kmsg, where)
                if state == 'ok':
                    for name in SLOT_NAMES[slot]:
                        want_files[name] = ((files or {}).get(slot, stand_in(slot)), 0o444)
            if self.GPU:
                want_props['vendor.q20.gpu.driver'] = gpu
                self.assertIn('q20-firmware: gpu driver %s\n' % gpu, kmsg, where)
                if fallback:
                    want_props.update({'vendor.q20.gfx': 'sw', 'vendor.q20.gfx.fallback': '1'})
                    self.assertIn('GPU driver %s: graphics fall back to sw' % gpu, kmsg, where)
                else:
                    self.assertNotIn('fall back', kmsg, where)
                found = {}
                for name in os.listdir(os.path.join(root, 'gputmpfs')):
                    with open(os.path.join(root, 'gputmpfs', name), 'rb') as source:
                        found[name] = (source.read(), os.stat(os.path.join(root, 'gputmpfs', name)).st_mode & 0o777)
                self.assertEqual(found, dict((name, (data, 0o644)) for name, data in (gpu_files or {}).items()), where)
            self.assertEqual(props, want_props, where)
            self.assertEqual(placed, want_files, where)
            for name, value in (('firmware_path', 'bcmdhd_sta.bin'), ('nvram_path', 'nvram_net.txt')):
                with open(os.path.join(root, 'sys', name)) as source:
                    self.assertEqual(source.read(), '%s/tmpfs/%s\n' % (root, value), (shell, name))
        return kmsg

    def all_files(self):
        return dict((slot, stand_in(slot)) for slot in SLOTS)

    def test_shells(self):
        self.assertTrue(SHELLS, 'no POSIX shell found')

    def test_good_area(self):
        kmsg = self.expect(self.phone(firmware_area(self.all_files())), ('ok', 'ok', 'ok', 'ok'))
        self.assertNotIn('no firmware area', kmsg)

    def test_a_changed_byte(self):
        files = self.all_files()
        files['bt-patch'] = files['bt-patch'][:100] + bytes([files['bt-patch'][100] ^ 1]) + files['bt-patch'][101:]
        self.expect(self.phone(firmware_area(files)), ('ok', 'ok', 'differs', 'ok'))

    def test_gpu_microcode_alone_differs_or_is_absent(self):
        """The GPU slot is the last of the area: a changed byte in it, or no line for it, touches no other slot."""
        files = self.all_files()
        data = files['gpu-pm4p5']
        files['gpu-pm4p5'] = data[:9000] + bytes([data[9000] ^ 0x80]) + data[9001:]
        self.expect(self.phone(firmware_area(files)), ('ok', 'ok', 'ok', 'differs'))
        del files['gpu-pm4p5']
        self.expect(self.phone(firmware_area(files)), ('ok', 'ok', 'ok', 'absent'))

    def test_another_file_of_the_right_size_or_a_longer_one(self):
        files = self.all_files()
        files['wifi-cal'] = stand_in('wifi-cal', ' other variant')
        files['wifi-fw'] = files['wifi-fw'] + b'\0'
        self.expect(self.phone(firmware_area(files)), ('differs', 'differs', 'ok', 'ok'))

    def test_no_area(self):
        for card in (bytes(3 << 20), firmware_area(self.all_files(), first='bb2droid-firmware-area 2'), None):
            kmsg = self.expect(self.phone(card), ('absent', 'absent', 'absent', 'absent'))
            self.assertIn(self.NO_AREA, kmsg)

    def test_slot_not_in_the_header(self):
        files = self.all_files()
        del files['wifi-cal']
        self.expect(self.phone(firmware_area(files)), ('ok', 'absent', 'ok', 'ok'))

    def test_bad_header_lines(self):
        data = stand_in('bt-patch')
        good = 'bt-patch 4096 %d %s' % (len(data), sha256(data))
        for line, state in (('bt-patch 4100 %d %s' % (len(data), sha256(data)), 'differs'),       # not on a 4 KiB boundary
                            ('bt-patch 3141632 %d %s' % (len(data), sha256(data)), 'differs'),    # past the end of the area
                            ('bt-patch 4096 3145728 %s' % sha256(data), 'differs'),               # larger than the area
                            ('bt-patch 04096 %d %s' % (len(data), sha256(data)), 'absent'),       # leading zero
                            ('bt-patch 4096 %d %s' % (len(data), sha256(data)[:63]), 'absent'),   # short hash
                            ('bt-patch 4096 -1 %s' % sha256(data), 'absent'),
                            (good.replace('bt-patch', 'bt-patch2'), 'absent')):
            card = bytearray(firmware_area({}, lines=[line]))
            card[4096:4096 + len(data)] = data
            self.expect(self.phone(bytes(card)), ('absent', 'absent', state, 'absent'))
        card = bytearray(firmware_area({}, lines=[good]))
        card[4096:4096 + len(data)] = data
        self.expect(self.phone(bytes(card)), ('absent', 'absent', 'ok', 'absent'))

    def test_copies_of_a_development_image(self):
        files = self.all_files()
        self.expect(self.phone(bytes(3 << 20), image=files), ('ok', 'ok', 'ok', 'ok'))
        # The card wins over the image; an image copy that differs is not taken.
        image = dict(files, **{'wifi-cal': stand_in('wifi-cal', ' changed'), 'gpu-pm4p5': stand_in('gpu-pm4p5', ' changed')})
        self.expect(self.phone(firmware_area({'wifi-fw': files['wifi-fw']}), image=image),
                    ('ok', 'differs', 'ok', 'differs'))

    def test_a_second_pinned_variant(self):
        other = stand_in('wifi-cal', ' second variant')
        pins = ''.join('%s %s %d\n' % (slot, sha256(stand_in(slot)), len(stand_in(slot))) for slot in SLOTS)
        pins += 'wifi-cal %s %d\n' % (sha256(other), len(other))
        files = dict(self.all_files(), **{'wifi-cal': other})
        self.expect(self.phone(firmware_area(files), pins=pins), ('ok', 'ok', 'ok', 'ok'), files)

    def test_a_copy_that_fails_leaves_no_name_of_its_slot(self):
        root = self.phone(firmware_area(self.all_files()))
        # The second name of the Wi-Fi firmware cannot be written (a cp that fails for it, the same for root).
        tool(os.path.join(root, 'bin'), 'cp', 'case "$2" in *bcmdhd_apsta.bin) exit 1 ;; esac\nexec %s "$@"\n'
             % shutil.which('cp'))
        for shell in SHELLS:
            for name in os.listdir(os.path.join(root, 'tmpfs')):
                os.remove(os.path.join(root, 'tmpfs', name))
            status, output, props, kmsg, placed = self.run_import(root, shell)
            self.assertEqual(status, 0, (shell, output))
            self.assertEqual(props['vendor.q20.firmware.wifi_fw'], 'differs', shell)
            self.assertEqual(sorted(placed), ['BCM4334B0.hcd', 'a225p5_pm4.fw', 'nvram_net.txt'], shell)
            self.assertFalse(os.path.lexists(os.path.join(root, 'tmpfs', 'bcmdhd_apsta.bin')), shell)

    def test_missing_pieces(self):
        for arguments, why in (({'pins': False}, 'no %s/vendor/etc/q20-firmware.txt'), ({'tmpfs': False}, 'no %s/tmpfs')):
            root = self.phone(firmware_area(self.all_files()), **arguments)
            for shell in SHELLS:
                status, output, props, kmsg, placed = self.run_import(root, shell)
                self.assertEqual(status, 1, shell)
                self.assertEqual((props, placed), ({}, {}), shell)
                self.assertIn(why % root, kmsg, shell)

    def test_the_lists_of_the_device_tree(self):
        """wifi/q20-firmware.txt: one known file per slot, the same hashes as the lists of the files a development
        image may carry (wifi/proprietary-files-wifi.txt; for the GPU microcode graphics/proprietary-files-graphics.txt,
        and kernel/msm8960/gpu-fw.sha256 does not list it: it is never built into the kernel)."""
        with open(os.path.join(DEVICE, 'wifi', 'q20-firmware.txt'), encoding='utf-8') as source:
            pins = [line.split() for line in source if line.strip() and not line.startswith('#')]
        image = {}
        for path in (os.path.join(DEVICE, 'wifi', 'proprietary-files-wifi.txt'),
                     os.path.join(os.path.dirname(DEVICE), 'graphics', 'proprietary-files-graphics.txt')):
            with open(path, encoding='utf-8') as source:
                image.update(line.strip().split('|') for line in source if '|' in line and not line.startswith('#'))
        self.assertEqual(sorted(set(slot for slot, _, _ in pins)), sorted(SLOTS))
        for slot, digest, size in pins:
            self.assertRegex(digest, r'\A[0-9a-f]{64}\Z')
            self.assertRegex(size, r'\A[1-9][0-9]{0,6}\Z')
            listed = 'etc/firmware/a225p5_pm4.fw' if slot == 'gpu-pm4p5' else 'vendor/' + IMAGE_COPY[slot]
            self.assertEqual(image[listed], digest, slot)
        with open(os.path.join(ROOT, 'kernel', 'msm8960', 'gpu-fw.sha256'), encoding='utf-8') as source:
            built_in = source.read()
        self.assertIn('  a225_pm4.fw\n', built_in)
        self.assertNotIn('a225p5_pm4.fw', built_in)
        self.assertNotIn(dict((slot, digest) for slot, digest, _ in pins)['gpu-pm4p5'], built_in)


P4_SECTORS = 2048
FOOTER = 16384


def ext4_head(blocks, log_block_size=2, incompat=0x2c2, blocks_hi=0):
    """The first 4 KiB of a partition with an ext4 superblock: only the fields q20-boot.sh reads (the block
    count, the block size, the magic, the incompatible features, the high half of the count)."""
    superblock = bytearray(1024)
    superblock[0x04:0x08] = struct.pack('<I', blocks)
    superblock[0x18:0x1c] = struct.pack('<I', log_block_size)
    superblock[0x38:0x3a] = b'\x53\xef'
    superblock[0x60:0x64] = struct.pack('<I', incompat)
    superblock[0x150:0x154] = struct.pack('<I', blocks_hi)
    return bytes(1024) + bytes(superblock) + bytes(2048)


def crypto_footer(magic=0xD0B5B1C4, major=1, minor=3):
    """The start of vold's crypt_mnt_ftr (magic, major and minor version, little-endian), then made-up bytes."""
    return struct.pack('<IHH', magic, major, minor) + noise('footer', 200)


def partition(head=b'', footer=b'', sectors=P4_SECTORS, fill=False):
    """A partition image: head at its start, footer 16 KiB before its end, zeros or made-up bytes between."""
    body = bytearray(noise('ciphertext', sectors * 512) if fill else bytes(sectors * 512))
    body[:len(head)] = head
    if footer:
        body[len(body) - FOOTER:len(body) - FOOTER + len(footer)] = footer
    return bytes(body)


class UserData(unittest.TestCase):
    """q20-boot.sh data-prep, data-fstab and data-check against partition images made here: the size given to
    mke2fs, which fstab the late mount_all gets, and that a partition with a crypto footer never gets the tmpfs
    fallback. mke2fs, e2fsdroid, mount, restorecon, setprop and getprop are stand-ins that record their arguments."""

    def phone(self, image=None, size='image', mounts='', props='', failing=()):
        root = scratch('data-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        if image is not None:
            write(os.path.join(root, 'p4.img'), image)
        if size == 'image' and image is not None:
            size = '%d\n' % (len(image) // 512)
        if size not in (None, 'image'):
            write(os.path.join(root, 'size'), size)
        write(os.path.join(root, 'mounts'), mounts.replace('P4', os.path.join(root, 'p4.img')))
        write(os.path.join(root, 'props'), props)
        tool(os.path.join(root, 'bin'), 'setprop', 'echo "$1=$2" >> %s/props\n' % root)
        tool(os.path.join(root, 'bin'), 'getprop', 'sed -n "s/^$1=//p" %s/props | tail -n 1\n' % root)
        for name in ('mke2fs', 'e2fsdroid', 'mount', 'restorecon'):
            tool(os.path.join(root, 'bin'), name, 'echo "%s $*" >> %s/calls\nexit %d\n' % (name, root, name in failing))
        local_copy(BOOT_SH, root, {
            '/dev/block/mmcblk0p4': root + '/p4.img', '/sys/class/block/mmcblk0p4/size': root + '/size',
            '> /dev/kmsg': '>> ' + root + '/kmsg', '/proc/mounts': root + '/mounts',
            '/system/bin/mke2fs': root + '/bin/mke2fs', '/system/bin/e2fsdroid': root + '/bin/e2fsdroid',
            # the stand-in for the block device is a file
            '[ -b "$dev" ]': '[ -f "$dev" ]', '[ ! -b "$Q20_DATA_DEV" ]': '[ ! -f "$Q20_DATA_DEV" ]'},
            os.path.join(root, 'q20-boot.sh'))
        with open(os.path.join(root, 'q20-boot.sh'), encoding='utf-8') as source:
            self.assertNotIn('-b "$', source.read())
        return root

    def read(self, root, name, binary=False):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            return b'' if binary else ''
        with open(path, 'rb') as source:
            data = source.read()
        return data if binary else data.decode()

    def role(self, root, shell, role, image=None, props=''):
        """One run from the same start: the image, the properties, no calls and no kernel lines."""
        for name in ('calls', 'kmsg'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        write(os.path.join(root, 'props'), props)
        if image is not None:
            write(os.path.join(root, 'p4.img'), image)
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), role], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        where = '%s %s: %s' % (shell, role, done.stdout.decode('utf-8', 'replace'))
        self.assertEqual(done.stdout, b'', where)
        after = self.read(root, 'props')
        self.assertTrue(after.startswith(props), where)
        set_now = after[len(props):].splitlines()
        self.assertEqual(len(set_now), len(set(set_now)), where)
        return done.returncode, self.read(root, 'calls').splitlines(), dict(line.split('=', 1) for line in set_now), \
            self.read(root, 'kmsg'), where

    # ---- data-prep

    def test_prep_formats_a_blank_partition_with_room_for_the_footer(self):
        for sectors in (P4_SECTORS, P4_SECTORS + 5, 2 * P4_SECTORS + 7):
            # A footer of an earlier use is in the image: it is zeroed, and nothing else is written.
            image = partition(footer=crypto_footer(), sectors=sectors)
            root = self.phone(image)
            blocks = (sectors * 512 - FOOTER) // 4096
            for shell in SHELLS:
                status, calls, props, kmsg, where = self.role(root, shell, 'data-prep', image)
                self.assertEqual(status, 0, where)
                self.assertEqual(calls, ['mke2fs -t ext4 -b 4096 -E nodiscard %s/p4.img %d' % (root, blocks),
                                         'e2fsdroid -e -a /data %s/p4.img' % root], where)
                self.assertEqual(self.read(root, 'p4.img', True), bytes(sectors * 512), where)
                self.assertEqual(props, {}, where)
                self.assertIn('%d blocks of 4 KiB (16 KiB left for a crypto footer)' % blocks, kmsg, where)
                self.assertLessEqual(blocks * 4096 + FOOTER, sectors * 512)
                self.assertGreater((blocks + 1) * 4096 + FOOTER, sectors * 512)

    def test_prep_leaves_a_partition_that_is_not_blank(self):
        full = P4_SECTORS // 8
        for image in (partition(ext4_head(full)), partition(ext4_head(full - 4)),
                      partition(noise('head', 4096), crypto_footer(), fill=True),
                      partition(bytes(4095) + b'\x01'), partition(b'\x01')):
            root = self.phone(image)
            for shell in SHELLS:
                status, calls, props, kmsg, where = self.role(root, shell, 'data-prep')
                self.assertEqual((status, calls, props, kmsg), (0, [], {}, ''), where)
                self.assertEqual(self.read(root, 'p4.img', True), image, where)

    def test_prep_without_a_usable_size_formats_as_before(self):
        image = partition(footer=crypto_footer())
        for size in (None, '', 'x\n', '0\n', '64\n', '2140000000\n', '4294967296\n', '08192\n'):
            root = self.phone(image, size=size)
            for shell in SHELLS:
                status, calls, _, kmsg, where = self.role(root, shell, 'data-prep', image)
                self.assertEqual(status, 0, where)
                self.assertEqual(calls, ['mke2fs -t ext4 -b 4096 -E nodiscard %s/p4.img' % root,
                                         'e2fsdroid -e -a /data %s/p4.img' % root], where)
                self.assertEqual(self.read(root, 'p4.img', True), image, where)
                self.assertIn('no room for a crypto footer', kmsg, where)

    def test_prep_failures(self):
        root = self.phone(partition(), failing=('mke2fs',))
        for shell in SHELLS:
            status, calls, _, kmsg, where = self.role(root, shell, 'data-prep')
            self.assertEqual(status, 1, where)
            self.assertEqual(len(calls), 1, where)
            self.assertIn('q20-data-prep: mke2fs failed\n', kmsg, where)
        root = self.phone(None)
        for shell in SHELLS:
            status, calls, props, kmsg, where = self.role(root, shell, 'data-prep')
            self.assertEqual((status, calls, props, kmsg), (0, [], {}, ''), where)

    # ---- data-fstab

    def fstab(self, image, want, size='image'):
        root = self.phone(image, size=size)
        for shell in SHELLS:
            status, calls, props, kmsg, where = self.role(root, shell, 'data-fstab')
            self.assertEqual(status, 0, where)
            self.assertEqual(calls, [], where)
            self.assertEqual(props, {'vendor.q20.data_fstab': want}, where)
            self.assertIn('q20-data-fstab: %s (' % want, kmsg, where)
            if image is not None:
                self.assertEqual(self.read(root, 'p4.img', True), image, where)

    def test_fstab_of_a_file_system_that_fills_the_partition(self):
        """Every install made before data-prep left the room: the fstab without the flag, as before."""
        full = P4_SECTORS // 8
        for blocks in (full, full - 1, full - 3):
            self.fstab(partition(ext4_head(blocks)), 'fstab.classic.plain')
        self.fstab(partition(ext4_head(full * 4, log_block_size=0)), 'fstab.classic.plain')
        self.fstab(partition(ext4_head(full * 4 - 15, log_block_size=0)), 'fstab.classic.plain')

    def test_fstab_of_a_file_system_with_room(self):
        full = P4_SECTORS // 8
        for blocks in (full - 4, full - 5, 1):
            self.fstab(partition(ext4_head(blocks)), 'fstab.classic')
        self.fstab(partition(ext4_head(full * 4 - 16, log_block_size=0)), 'fstab.classic')
        self.fstab(partition(ext4_head(full * 2 - 8, log_block_size=1)), 'fstab.classic')
        # the 64bit feature: the high half of the count is read
        self.fstab(partition(ext4_head(full - 4, incompat=0x2c2 | 0x80)), 'fstab.classic')
        self.fstab(partition(ext4_head(full - 4, incompat=0x2c2 | 0x80, blocks_hi=1)), 'fstab.classic.plain')
        # a partition whose size is not a multiple of 4 KiB
        self.fstab(partition(ext4_head(full - 3), sectors=P4_SECTORS + 8), 'fstab.classic')
        self.fstab(partition(ext4_head(full - 3), sectors=P4_SECTORS + 7), 'fstab.classic.plain')

    def test_fstab_with_a_crypto_footer_or_a_blank_partition(self):
        self.fstab(partition(noise('head', 4096), crypto_footer(), fill=True), 'fstab.classic')
        self.fstab(partition(noise('head', 4096), crypto_footer(minor=0), fill=True), 'fstab.classic')
        # the footer of an encryption that was asked for and has not run yet: the file system is still plain
        self.fstab(partition(ext4_head(P4_SECTORS // 8 - 4), crypto_footer()), 'fstab.classic')
        self.fstab(partition(), 'fstab.classic')
        self.fstab(partition(footer=b'\x01'), 'fstab.classic')

    def test_fstab_of_anything_else(self):
        self.fstab(partition(noise('head', 4096), fill=True), 'fstab.classic.plain')
        self.fstab(partition(noise('head', 4096), crypto_footer(magic=0xD0B5B1C5), fill=True), 'fstab.classic.plain')
        self.fstab(partition(noise('head', 4096), crypto_footer(major=2), fill=True), 'fstab.classic.plain')
        self.fstab(partition(noise('head', 4096), bytes(8) + crypto_footer(), fill=True), 'fstab.classic.plain')
        head = bytearray(ext4_head(P4_SECTORS // 8 - 4))
        for change in ((0x438, b'\x53\xee'), (0x418, b'\x03'), (0x404, struct.pack('<I', 0)),
                       (0x404, struct.pack('<I', 0x80000000)), (0x404, struct.pack('<I', 0xffffffff))):
            damaged = bytearray(head)
            damaged[change[0]:change[0] + len(change[1])] = change[1]
            self.fstab(partition(bytes(damaged)), 'fstab.classic.plain')
        self.fstab(None, 'fstab.classic.plain')
        # Without a usable size neither the footer nor the room can be told. (A blank partition still gets
        # the flag: fs_mgr formats it.)
        for size in (None, 'x\n', '2140000000\n'):
            self.fstab(partition(ext4_head(P4_SECTORS // 8 - 4), crypto_footer()), 'fstab.classic.plain', size=size)
            self.fstab(partition(), 'fstab.classic', size=size)

    # ---- data-check

    def check(self, image, mounts, props, want_status, want_props, mounted, size='image', failing=()):
        root = self.phone(image, size=size, mounts=mounts, failing=failing)
        tmpfs = 'mount -t tmpfs -o nosuid,nodev,noatime,mode=0771,uid=1000,gid=1000,size=640m tmpfs /data'
        for shell in SHELLS:
            status, calls, set_props, kmsg, where = self.role(root, shell, 'data-check', props=props)
            self.assertEqual(status, want_status, where)
            self.assertEqual(set_props, want_props, where)
            self.assertEqual(calls, ([tmpfs] + ([] if 'mount' in failing else ['restorecon /data'])) if mounted else [], where)
            self.assertIn('q20-data-check: ', kmsg, where)
            if image is not None:
                self.assertEqual(self.read(root, 'p4.img', True), image, where)
        return kmsg

    def test_check_card_mounted(self):
        plain = partition(ext4_head(P4_SECTORS // 8))
        for state in ('unsupported', 'unencrypted'):
            self.check(plain, 'tmpfs /dev tmpfs rw 0 0\nP4 /data ext4 rw,nosuid,nodev,noatime 0 0\n',
                       'ro.crypto.state=%s\n' % state, 0, {'vendor.q20.data_state': 'sd'}, False)
        # A footer that is there while the plain file system mounts changes nothing.
        self.check(partition(ext4_head(P4_SECTORS // 8 - 4), crypto_footer()), 'P4 /data ext4 rw,noatime 0 0\n',
                   'ro.crypto.state=unencrypted\n', 0, {'vendor.q20.data_state': 'sd'}, False)

    def test_check_decrypted_device_mounted(self):
        encrypted = partition(noise('head', 4096), crypto_footer(), fill=True)
        for name in ('dm-0', 'dm-12'):
            kmsg = self.check(encrypted, 'tmpfs /data tmpfs rw 0 0\n/dev/block/%s /data ext4 rw,noatime 0 0\n' % name,
                              'ro.crypto.state=encrypted\nvendor.q20.data_state=encrypted-pending\n', 0,
                              {'vendor.q20.data_state': 'sd-encrypted'}, False)
            self.assertIn('/data = /dev/block/%s ext4 rw (dm-crypt over ' % name, kmsg)

    def test_check_never_covers_an_encrypted_partition(self):
        encrypted = partition(noise('head', 4096), crypto_footer(), fill=True)
        pending = {'vendor.q20.data_state': 'encrypted-pending'}
        # the tmpfs of fs_mgr or vold is on /data while vold maps the device or waits for the password
        self.check(encrypted, 'tmpfs /data tmpfs rw,nosuid,nodev,noexec,noatime,size=524288k 0 0\n',
                   'ro.crypto.state=encrypted\nro.crypto.type=block\n', 0, pending, False)
        # nothing on /data and no state: the boot that encrypts (fs_mgr unmounted /data for vold), or a mount
        # error on a partition that has a footer
        self.check(encrypted, '', '', 0, pending, False)
        self.check(partition(ext4_head(P4_SECTORS // 8 - 4), crypto_footer()), '', '', 0, pending, False)
        # The second run, which vold's request for post-fs-data starts, while the tmpfs is still there (the
        # boot that encrypts): the value is not written again, so the init action is not woken again.
        self.check(encrypted, 'tmpfs /data tmpfs rw,noexec 0 0\n',
                   'ro.crypto.state=encrypted\nvendor.q20.data_state=encrypted-pending\n', 0, {}, False)
        # mounted read-only, a dm device mounted read-only, another device on /data
        for mounts in ('P4 /data ext4 ro,noatime 0 0\n', '/dev/block/dm-0 /data ext4 ro,noatime 0 0\n',
                       '/dev/block/loop0 /data ext4 rw 0 0\n'):
            self.check(encrypted, mounts, 'ro.crypto.state=unsupported\n', 0, pending, False)

    def test_check_taken_for_encrypted_without_a_footer(self):
        kmsg = self.check(partition(ext4_head(P4_SECTORS // 8 - 4)), 'tmpfs /data tmpfs rw,noexec 0 0\n',
                          'ro.crypto.state=encrypted\nro.crypto.type=block\n', 1,
                          {'vendor.q20.data_state': 'encrypted-no-footer'}, False)
        self.assertIn('no fallback is possible in this boot', kmsg)

    def test_check_falls_back_to_tmpfs_without_a_footer(self):
        """The cases the fallback exists for, unchanged: no card mount, and no crypto footer on the partition."""
        full = partition(ext4_head(P4_SECTORS // 8))
        trigger = {'ro.crypto.state': 'unsupported', 'vendor.q20.data_state': 'ram-fallback-trigger'}
        for image, size in ((full, 'image'), (partition(noise('head', 4096), fill=True), 'image'), (None, None),
                            (partition(noise('head', 4096), crypto_footer(magic=1), fill=True), 'image'),
                            (full, None)):
            for mounts in ('', 'P4 /data ext4 ro,noatime 0 0\n', 'tmpfs /dev tmpfs rw 0 0\n'):
                self.check(image, mounts, '', 0, trigger, True, size=size)
                self.check(image, mounts, 'ro.crypto.state=unsupported\n', 0, {'vendor.q20.data_state': 'ram-fallback'},
                           True, size=size)
        self.check(full, '', '', 1, {}, True, failing=('mount',))


# The stand-in for the kernel behind the made-up /proc/q20_gpu: the script's "echo rate <MHz> >" is a pipe
# into this. It takes the rows up to the number in the file "top" and rewrites the file as the kernel's
# "switch:" line would read; the word in the file "kernel" makes it fail in one of two other ways.
GPU_KERNEL = r"""
read -r word mhz
echo "write $word $mhz" >> ROOT/journal
[ "$word" = rate ] || exit 1
case $mhz in
128) hz=128000000 ;; 192) hz=192000000 ;; 200) hz=200000000 ;; 228) hz=228571428 ;;
266) hz=266666666 ;; 320) hz=320000000 ;; 400) hz=400000000 ;;
*) exit 1 ;;
esac
case $(cat ROOT/kernel 2>/dev/null) in
deaf) exit 0 ;;
esac
if [ "$mhz" -gt "$(cat ROOT/top)" ]; then
	sed -i.bak "s/last_mhz=[0-9]* last_rc=[-0-9]*/last_mhz=$mhz last_rc=-1/" ROOT/q20_gpu
	exit 1
fi
printf 'mode: kgsl\nrate: q20_gpu_mhz=192, gfx3d_clk is programmed for 192000000 Hz (as asked); refused: nothing\nswitch: bank=1 hz=%s done=1 same=0 refused=0 failed=0 busy=0 last_mhz=%s last_rc=0 last: ok: bank switched, hz=7 last_rc=5 in 14 us\nbus: stock_khz=128000 fabric_khz=222000 (enough): hz=1 last_rc=9\n' "$hz" "$mhz" > ROOT/q20_gpu
"""


class GpuRate(unittest.TestCase):
    """q20-boot.sh gpu-rate: the rate of persist.vendor.q20.gpu_mhz written to /proc/q20_gpu, and the mark
    persist.vendor.q20.gpu_mhz_trying that keeps a rate the phone did not survive from being written again.
    The journal has every setprop, every write to the node and every sleep, in order."""
    WANT, MARK = 'persist.vendor.q20.gpu_mhz', 'persist.vendor.q20.gpu_mhz_trying'
    HZ = {192: 192000000, 228: 228571428, 266: 266666666}

    def phone(self, switch=True, top=400):
        root = scratch('gpu-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        tool(os.path.join(root, 'bin'), 'setprop',
             'echo "set $1=$2" >> %(r)s/journal\n[ -e %(r)s/readonly ] || echo "$1=$2" >> %(r)s/props\n' % {'r': root})
        tool(os.path.join(root, 'bin'), 'getprop', 'sed -n "s/^$1=//p" %s/props 2>/dev/null | tail -n 1\n' % root)
        # sleep returns at once; the file "on_sleep" is run with the number of sleeps so far in n
        tool(os.path.join(root, 'bin'), 'sleep',
             'echo "sleep $*" >> %(r)s/journal\nn=$(grep -c "^sleep " %(r)s/journal)\n'
             '[ ! -e %(r)s/on_sleep ] || . %(r)s/on_sleep\n' % {'r': root})
        tool(os.path.join(root, 'bin'), 'q20-gpu-kernel', GPU_KERNEL.replace('ROOT', root))
        write(os.path.join(root, 'top'), '%d\n' % top)
        self.clock(root, 192, switch)
        write(os.path.join(root, 'snapshot'), '0\n')
        local_copy(BOOT_SH, root, {
            '> /proc/q20_gpu': '| ' + root + '/bin/q20-gpu-kernel', '/proc/q20_gpu': root + '/q20_gpu',
            '/sys/devices/platform/kgsl-3d0.0/kgsl/kgsl-3d0/snapshot/timestamp': root + '/snapshot',
            '> /dev/kmsg': '>> ' + root + '/kmsg',
            # by its path: sleep is built into some shells (ksh93), which would really wait
            'sleep $GPU_RATE_STEP': root + '/bin/sleep $GPU_RATE_STEP'}, os.path.join(root, 'q20-boot.sh'))
        return root

    def clock(self, root, mhz, switch=True):
        """/proc/q20_gpu as after a boot at this rate; without the "switch:" line it is the release kernel's."""
        text = 'mode: kgsl\nrate: q20_gpu_mhz=%d, gfx3d_clk is programmed for %d Hz (as asked); refused: nothing\n' % (
            mhz, self.HZ[mhz])
        if switch:
            text += ('switch: bank=0 hz=%d done=0 same=0 refused=0 failed=0 busy=0 last_mhz=0 last_rc=0 last: none yet\n'
                     'bank0: in use, source PLL8, N-M field 0xe, MD0 0x1d, mode 2, counter on, reset 0: %d Hz\n'
                     % (self.HZ[mhz], self.HZ[mhz]))
        write(os.path.join(root, 'q20_gpu'), text + 'state: idle, last step register rc 0, aborts 0\n')

    def text(self, root, name):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            return ''
        with open(path, encoding='utf-8') as source:
            return source.read()

    def boot(self, root, shell, props, expect_rc=0):
        """One start of the helper with these persistent properties. Returns (journal lines, the properties
        as they are afterwards, kernel log lines, the rate of the "switch:" line)."""
        for name in ('journal', 'kmsg'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        write(os.path.join(root, 'props'), ''.join('%s=%s\n' % item for item in props.items()))
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'gpu-rate'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        where = '%s: %s' % (shell, done.stdout.decode('utf-8', 'replace'))
        self.assertEqual(done.returncode, expect_rc, where)
        if expect_rc == 0:
            self.assertEqual(done.stdout, b'', where)
        after = dict(line.split('=', 1) for line in self.text(root, 'props').splitlines())
        kmsg = self.text(root, 'kmsg').splitlines()
        self.assertTrue(all(line.startswith('q20-gpu-rate: ') for line in kmsg), kmsg)
        found = re.search(r'^switch: bank=\d hz=(\d+) ', self.text(root, 'q20_gpu'), re.M)
        return self.text(root, 'journal').splitlines(), after, kmsg, int(found.group(1)) // 1000000 if found else None

    def every_shell(self, **phone):
        """(shell, a new made-up phone) for every shell found."""
        return [(shell, self.phone(**phone)) for shell in SHELLS]

    def test_shells(self):
        self.assertTrue(SHELLS)

    def test_no_request(self):
        for shell, root in self.every_shell():
            self.assertEqual(self.boot(root, shell, {}), ([], {}, [], 192))
            # a request taken back earlier
            self.assertEqual(self.boot(root, shell, {self.WANT: '', self.MARK: ''}),
                             ([], {self.WANT: '', self.MARK: ''}, [], 192))

    def test_a_rate_that_holds(self):
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            # the mark before the write, 120 seconds in steps of ten, the mark cleared last
            self.assertEqual(journal, ['set %s=266' % self.MARK, 'write rate 266'] + ['sleep 2'] * 60
                             + ['set %s=' % self.MARK])
            self.assertEqual((props, mhz), ({self.WANT: '266', self.MARK: ''}, 266))
            self.assertEqual(len(kmsg), 2, kmsg)
            self.assertIn('trying 266 MHz (was 192 MHz)', kmsg[0])
            self.assertIn('266 MHz ran 120 s: kept', kmsg[1])
            # started again in the same boot (a framework restart sets sys.boot_completed again): nothing to do
            journal, props, kmsg, mhz = self.boot(root, shell, props)
            self.assertEqual((journal, props, mhz), ([], {self.WANT: '266', self.MARK: ''}, 266))
            self.assertEqual(kmsg, ['q20-gpu-rate: the clock already runs at 266 MHz: nothing written'])
            # the next boot: the kernel starts at the bundle's rate and the request is tried again
            self.clock(root, 192)
            journal, props, kmsg, mhz = self.boot(root, shell, props)
            self.assertEqual(journal[:2], ['set %s=266' % self.MARK, 'write rate 266'])
            self.assertEqual((props, mhz), ({self.WANT: '266', self.MARK: ''}, 266))

    def test_a_228_mhz_row(self):
        # 228.571 MHz reads as 228
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '228'})
            self.assertEqual((props, mhz, len(journal)), ({self.WANT: '228', self.MARK: ''}, 228, 63))

    def test_the_phone_dies_during_the_try(self):
        for shell, root in self.every_shell():
            # the third sleep never returns: the helper is killed as a hang or a restart would end it
            write(os.path.join(root, 'on_sleep'), '[ "$n" -lt 3 ] || kill -9 $PPID\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '320'}, expect_rc=-9)
            self.assertEqual(journal, ['set %s=320' % self.MARK, 'write rate 320'] + ['sleep 2'] * 3)
            self.assertEqual(props, {self.WANT: '320', self.MARK: '320'})
            # the boot after it: nothing is written, the request is gone, one line
            os.remove(os.path.join(root, 'on_sleep'))
            self.clock(root, 192)
            journal, props, kmsg, mhz = self.boot(root, shell, props)
            self.assertEqual(journal, ['set %s=' % self.WANT, 'set %s=' % self.MARK])
            self.assertEqual((props, mhz), ({self.WANT: '', self.MARK: ''}, 192))
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('the try of 320 MHz did not finish', kmsg[0])
            self.assertIn('persist.vendor.q20.gpu_mhz cleared', kmsg[0])
            # and the boot after that one is quiet
            self.assertEqual(self.boot(root, shell, props), ([], props, [], 192))

    def test_a_mark_without_a_request(self):
        # the request was taken back during a try that the phone did not survive
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '', self.MARK: '400'})
            self.assertEqual((props, mhz, len(kmsg)), ({self.WANT: '', self.MARK: ''}, 192, 1))
            self.assertFalse([line for line in journal if line.startswith('write')])

    def test_a_kernel_without_the_switch(self):
        for shell, root in self.every_shell(switch=False):
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual((journal, props), ([], {self.WANT: '266'}))
            self.assertEqual(kmsg, ['q20-gpu-rate: no rate switch in /proc/q20_gpu (not the test kernel): '
                                    'persist.vendor.q20.gpu_mhz=266 not applied'.replace('/proc/q20_gpu', root + '/q20_gpu')])
            # no file at all
            os.remove(os.path.join(root, 'q20_gpu'))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual((journal, props, len(kmsg)), ([], {self.WANT: '266'}, 1))

    def test_a_rate_the_kernel_refuses(self):
        for shell, root in self.every_shell(top=228):
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(journal, ['set %s=266' % self.MARK, 'write rate 266', 'set %s=' % self.WANT,
                                       'set %s=' % self.MARK])
            self.assertEqual((props, mhz), ({self.WANT: '', self.MARK: ''}, 192))
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('the kernel did not take 266 MHz (write status 1, last_rc=-1, the clock runs at 192 MHz)', kmsg[0])
            # a write that succeeds and changes nothing
            write(os.path.join(root, 'kernel'), 'deaf\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '200'})
            self.assertEqual((props, mhz, len(kmsg)), ({self.WANT: '', self.MARK: ''}, 192, 1))
            self.assertIn('write status 0', kmsg[0])
            self.assertFalse([line for line in journal if line.startswith('sleep')])

    def test_values_that_are_no_rate(self):
        for shell, root in self.every_shell():
            # also numbers that are no row of the kernel's table, and 128, a row no request may name
            for value in ('fast', '266MHz', '0266', '12345', '-1', '2 66', '0', '250', '128', '999', '192 200'):
                journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: value})
                self.assertEqual(journal, ['set %s=' % self.WANT], value)
                self.assertEqual((props, mhz), ({self.WANT: ''}, 192), value)
                # the value itself is not put into the log
                self.assertEqual(kmsg, ['q20-gpu-rate: persist.vendor.q20.gpu_mhz is not one of 192 200 228 266 320 '
                                        '400: cleared, nothing written'], value)

    def test_every_rate_of_the_list(self):
        shell, root = self.every_shell()[0]
        for rate in (192, 200, 228, 266, 320, 400):
            self.clock(root, 192 if rate != 192 else 266)
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: str(rate)})
            self.assertEqual((journal[:2], mhz), (['set %s=%d' % (self.MARK, rate), 'write rate %d' % rate], rate))

    def test_a_request_taken_back(self):
        # "Rate of the boot" in the tuner app: the property is emptied, and the clock goes back at once.
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(mhz, 266)
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '', self.MARK: ''})
            self.assertEqual((journal, props, mhz), (['write rate 192'], {self.WANT: '', self.MARK: ''}, 192))
            self.assertEqual(kmsg, ['q20-gpu-rate: no request in persist.vendor.q20.gpu_mhz: back from 266 MHz to the '
                                    'rate of the boot, 192 MHz'])
            # the clock is there already: quiet
            self.assertEqual(self.boot(root, shell, props), ([], props, [], 192))
            # a kernel that does not take the write
            self.boot(root, shell, {self.WANT: '266'})
            write(os.path.join(root, 'kernel'), 'deaf\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual((journal, mhz, len(kmsg)), (['write rate 192'], 266, 1))
            self.assertIn('the kernel did not take the rate of the boot', kmsg[0])
            self.assertIn('the clock runs at 266 MHz until the next boot', kmsg[0])
            os.remove(os.path.join(root, 'kernel'))
            # the boot's own rate was refused by the kernel: it is not known, nothing is written
            text = self.text(root, 'q20_gpu').replace('(as asked)', '(the rate asked for REFUSED)')
            write(os.path.join(root, 'q20_gpu'), text)
            self.assertEqual(self.boot(root, shell, {}), ([], {}, [], 266))
            # a boot at 128 MHz (no q20_gpu_mhz= on the command line)
            write(os.path.join(root, 'q20_gpu'), text.replace('(the rate asked for REFUSED)', '(as asked)')
                  .replace('q20_gpu_mhz=192,', 'q20_gpu_mhz=128,'))
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual((journal, mhz), (['write rate 128'], 128))

    def test_the_mark_cannot_be_kept(self):
        # without the mark there is no guard, so nothing is written
        for shell, root in self.every_shell():
            write(os.path.join(root, 'readonly'), '')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual((journal, props, mhz), (['set %s=266' % self.MARK], {self.WANT: '266'}, 192))
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('cannot record the try', kmsg[0])

    def test_the_gpu_hangs_during_the_hold_time(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'on_sleep'), '[ "$n" != 4 ] || echo 1797300000 > %s/snapshot\n' % root)
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(journal, ['set %s=266' % self.MARK, 'write rate 266'] + ['sleep 2'] * 4
                             + ['write rate 192', 'set %s=' % self.WANT, 'set %s=' % self.MARK])
            self.assertEqual((props, mhz), ({self.WANT: '', self.MARK: ''}, 192))
            self.assertIn('the GPU hung at 266 MHz', kmsg[-1])
            self.assertIn('192 MHz, written', kmsg[-1])

    def test_the_request_changes_during_the_hold_time(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'on_sleep'), '[ "$n" != 2 ] || echo "%s=228" >> %s/props\n' % (self.WANT, root))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(journal, ['set %s=266' % self.MARK, 'write rate 266'] + ['sleep 2'] * 2
                             + ['set %s=' % self.MARK, 'set %s=228' % self.MARK, 'write rate 228'] + ['sleep 2'] * 60
                             + ['set %s=' % self.MARK])
            self.assertEqual((props, mhz), ({self.WANT: '228', self.MARK: ''}, 228))
            # taken back during the hold time: the try ends and the clock goes back to the rate of the boot
            self.clock(root, 192)
            write(os.path.join(root, 'on_sleep'), '[ "$n" != 1 ] || echo "%s=" >> %s/props\n' % (self.WANT, root))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(journal, ['set %s=266' % self.MARK, 'write rate 266', 'sleep 2', 'set %s=' % self.MARK,
                                       'write rate 192'])
            self.assertEqual((props, mhz), ({self.WANT: '', self.MARK: ''}, 192))
            self.assertIn('back from 266 MHz to the rate of the boot, 192 MHz', kmsg[-1])

    def test_another_writer_during_the_hold_time(self):
        # a rate sweep of tools/perf at the same time: neither kept nor dropped
        for shell, root in self.every_shell():
            write(os.path.join(root, 'on_sleep'),
                  '[ "$n" != 5 ] || echo "rate 200" | %s/bin/q20-gpu-kernel\n' % root)
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '266'})
            self.assertEqual(len([line for line in journal if line == 'sleep 2']), 60)
            self.assertEqual(journal[-1], 'set %s=' % self.MARK)
            self.assertEqual((props, mhz), ({self.WANT: '266', self.MARK: ''}, 200))
            self.assertIn('not confirmed', kmsg[-1])


def cpufreq_text(mhz, other=None, state='switches allowed (echo 384|756|1512)', second='online'):
    """/proc/q20_cpufreq as board-q20-cpufreq.c prints it, with core 0 at mhz and core 1 at other (default: the same)."""
    names = {384: ('0x00000008', '0 secondary, secondary 2 AUX'), 756: ('0x0000000a', '2 HFPLL/2, secondary 2 AUX'),
             1512: ('0x00000001', '1 HFPLL, secondary 0 QSB')}
    lines = ['state: %s' % state, 'last refusal: none']
    for cpu, rate in ((0, mhz), (1, mhz if other is None else other)):
        if cpu == 1 and second == 'not read':
            lines.append('cpu1: offline, not read')
            continue
        lines.append('cpu%d: L2CPMR %s (boot 0x00000001): primary %s, div2 bits 0, SECCLKAGD 0 -> %s MHz%s' % (
            cpu, names.get(rate, ('0x00000000', '0 secondary, secondary 0 QSB'))[0],
            names.get(rate, ('', '0 secondary, secondary 0 QSB'))[1], 'NOT PLL8, 384' if rate == 'odd' else rate,
            ' (offline: as last read)' if cpu == 1 and second == 'offline' else ''))
        lines.append('cpu%d: AUX_CLK_SEL 0x3, HFPLL MODE 0x7 L 0x38, SAW2 VCTL 0xa4; switches 2 (to 384: 1, 1512: 1, '
                     '756: 0); ms at 384 1000, 1512 90000, 756 0' % cpu)
    lines += ['l2: HFPLL MODE 0x7 L 0x38 (read only, never switched)',
              'pll8: BB_PLL8_STATUS 0x00010000 (running 1), apps vote 1',
              'counters: requests 2 refused 0 switches 4 writes 6 verify_fail 0',
              'switch at 60000 ms: cpu0 1512 -> 384 MHz: ok, L2CPMR 0x00000008',
              'switch at 61000 ms: cpu0 384 -> 1512 MHz: ok, L2CPMR 0x00000001']
    return '\n'.join(lines) + '\n'


# The kernel's side of a write to /proc/q20_cpufreq: every core at the clock written. The file "kernel" changes
# that: "deaf" takes the write and changes nothing, "locked" refuses it as after a read-back that differed.
CPU_KERNEL = r"""
read -r mhz
echo "write $mhz" >> ROOT/journal
case $mhz in
384 | 756 | 1512) ;;
*) exit 1 ;;
esac
case $(cat ROOT/kernel 2>/dev/null) in
deaf) exit 0 ;;
locked)
	sed -i.bak "s/^state: .*/state: NO SWITCH until the next boot (a read-back differed)/" ROOT/q20_cpufreq
	exit 1
	;;
esac
sed -i.bak "s/ -> [0-9]* MHz/ -> $mhz MHz/" ROOT/q20_cpufreq
"""


class CpuRate(unittest.TestCase):
    """q20-boot.sh cpu-rate: the clock of persist.vendor.q20.cpu_mhz written to /proc/q20_cpufreq, the mark
    persist.vendor.q20.cpu_mhz_trying, and the state published for the tuner app at every start.
    The journal has every setprop, every write to the node and every sleep, in order."""
    WANT, MARK = 'persist.vendor.q20.cpu_mhz', 'persist.vendor.q20.cpu_mhz_trying'
    NOW, STATE = 'vendor.q20.tuner.cpu_mhz', 'vendor.q20.tuner.cpu_state'

    def phone(self, text=None):
        root = scratch('cpu-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        tool(os.path.join(root, 'bin'), 'setprop',
             'echo "set $1=$2" >> %(r)s/journal\n[ -e %(r)s/readonly ] || echo "$1=$2" >> %(r)s/props\n' % {'r': root})
        tool(os.path.join(root, 'bin'), 'getprop', 'sed -n "s/^$1=//p" %s/props 2>/dev/null | tail -n 1\n' % root)
        tool(os.path.join(root, 'bin'), 'sleep',
             'echo "sleep $*" >> %(r)s/journal\nn=$(grep -c "^sleep " %(r)s/journal)\n'
             '[ ! -e %(r)s/on_sleep ] || . %(r)s/on_sleep\n' % {'r': root})
        tool(os.path.join(root, 'bin'), 'q20-cpu-kernel', CPU_KERNEL.replace('ROOT', root))
        if text is not False:
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(1512) if text is None else text)
        local_copy(BOOT_SH, root, {
            '> /proc/q20_cpufreq': '| ' + root + '/bin/q20-cpu-kernel', '/proc/q20_cpufreq': root + '/q20_cpufreq',
            '> /dev/kmsg': '>> ' + root + '/kmsg',
            'sleep $CPU_RATE_STEP': root + '/bin/sleep $CPU_RATE_STEP'}, os.path.join(root, 'q20-boot.sh'))
        return root

    def text(self, root, name):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            return ''
        with open(path, encoding='utf-8') as source:
            return source.read()

    def boot(self, root, shell, props, expect_rc=0):
        """One start of the helper with these properties. Returns (journal lines, the properties as they are
        afterwards, kernel log lines, the clock of core 0 in the made-up file)."""
        for name in ('journal', 'kmsg'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        write(os.path.join(root, 'props'), ''.join('%s=%s\n' % item for item in props.items()))
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'cpu-rate'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        where = '%s: %s' % (shell, done.stdout.decode('utf-8', 'replace'))
        self.assertEqual(done.returncode, expect_rc, where)
        if expect_rc == 0:
            self.assertEqual(done.stdout, b'', where)
        after = dict(line.split('=', 1) for line in self.text(root, 'props').splitlines())
        kmsg = self.text(root, 'kmsg').splitlines()
        self.assertTrue(all(line.startswith('q20-cpu-rate: ') for line in kmsg), kmsg)
        found = re.search(r'^cpu0: L2CPMR .* -> (\d+) MHz', self.text(root, 'q20_cpufreq'), re.M)
        return self.text(root, 'journal').splitlines(), after, kmsg, int(found.group(1)) if found else None

    def published(self, mhz, state='ok'):
        return ['set %s=%s' % (self.NOW, mhz), 'set %s=%s' % (self.STATE, state)]

    def every_shell(self, **phone):
        return [(shell, self.phone(**phone)) for shell in SHELLS]

    def test_no_request(self):
        # every boot: the state is published, nothing is written, nothing is logged
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual((journal, kmsg, mhz), (self.published(1512), [], 1512))
            self.assertEqual(props, {self.NOW: '1512', self.STATE: 'ok'})

    def test_a_kernel_without_the_switch(self):
        for shell, root in self.every_shell(text=False):
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual((journal, kmsg), (self.published('', 'none'), []))
            # a request stays and is not applied; one line
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            self.assertEqual(journal, self.published('', 'none'))
            self.assertEqual(props[self.WANT], '384')
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('persist.vendor.q20.cpu_mhz=384 not applied', kmsg[0])
        # a file without the "state:" line is not the switch either
        shell, root = SHELLS[0], self.phone(text='something else\n')
        self.assertEqual(self.boot(root, shell, {})[0], self.published('', 'none'))

    def test_a_clock_that_holds(self):
        for shell, root in self.every_shell():
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            # the mark before the write, 120 seconds in steps of ten, the mark cleared last
            self.assertEqual(journal, self.published(1512) + ['set %s=384' % self.MARK, 'write 384']
                             + self.published(384) + ['sleep 2'] * 60 + self.published(384) + ['set %s=' % self.MARK])
            self.assertEqual((props[self.WANT], props[self.MARK], props[self.NOW], mhz), ('384', '', '384', 384))
            self.assertEqual(len(kmsg), 2, kmsg)
            self.assertIn('trying 384 MHz (was 1512 MHz)', kmsg[0])
            self.assertIn('384 MHz ran 120 s: kept', kmsg[1])
            # started again in the same boot: nothing to do
            journal, props, kmsg, mhz = self.boot(root, shell, props)
            self.assertEqual((journal, mhz), (self.published(384), 384))
            self.assertEqual(kmsg, ['q20-cpu-rate: the cores already run at 384 MHz: nothing written'])
            # the next boot starts at 1512 MHz and the request is tried again
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(1512))
            journal, props, kmsg, mhz = self.boot(root, shell, props)
            self.assertEqual(journal[2:4], ['set %s=384' % self.MARK, 'write 384'])
            self.assertEqual(mhz, 384)

    def test_every_clock_of_the_list(self):
        shell = SHELLS[0]
        for rate, start in ((384, 1512), (756, 1512), (1512, 384)):
            root = self.phone(text=cpufreq_text(start))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: str(rate)})
            self.assertEqual((journal[2:4], mhz), (['set %s=%d' % (self.MARK, rate), 'write %d' % rate], rate))

    def test_a_request_taken_back(self):
        # "Clock of the boot" in the tuner app: back to 1512 MHz at once, without a mark or a hold time
        for shell, root in self.every_shell(text=cpufreq_text(384)):
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '', self.MARK: ''})
            self.assertEqual(journal, self.published(384) + ['write 1512'] + self.published(1512))
            self.assertEqual(kmsg, ['q20-cpu-rate: no request in persist.vendor.q20.cpu_mhz: back from 384 MHz to the '
                                    'clock of the boot, 1512 MHz'])
            self.assertEqual(mhz, 1512)
            # a kernel that does not take it
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(756))
            write(os.path.join(root, 'kernel'), 'locked\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual(journal, self.published(756) + ['write 1512'] + self.published(756, 'locked'))
            self.assertIn('the kernel did not take 1512 MHz (write status 1, switch state locked)', kmsg[0])

    def test_the_phone_dies_during_the_try(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'on_sleep'), '[ "$n" -lt 3 ] || kill -9 $PPID\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '756'}, expect_rc=-9)
            self.assertEqual(journal[2:], ['set %s=756' % self.MARK, 'write 756'] + self.published(756) + ['sleep 2'] * 3)
            self.assertEqual((props[self.WANT], props[self.MARK]), ('756', '756'))
            # the boot after it: nothing is written, the request is gone, one line
            os.remove(os.path.join(root, 'on_sleep'))
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(1512))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '756', self.MARK: '756'})
            self.assertEqual(journal, self.published(1512) + ['set %s=' % self.WANT, 'set %s=' % self.MARK])
            self.assertEqual((props[self.WANT], props[self.MARK], mhz), ('', '', 1512))
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('the try of 756 MHz did not finish', kmsg[0])
            # and the boot after that one is quiet
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '', self.MARK: ''})
            self.assertEqual((journal, kmsg), (self.published(1512), []))

    def test_a_clock_the_kernel_refuses(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'kernel'), 'locked\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            self.assertEqual(journal, self.published(1512) + ['set %s=384' % self.MARK, 'write 384']
                             + self.published(1512, 'locked') + ['set %s=' % self.WANT, 'set %s=' % self.MARK])
            self.assertEqual((props[self.WANT], props[self.MARK], props[self.STATE], mhz), ('', '', 'locked', 1512))
            self.assertEqual(len(kmsg), 1, kmsg)
            self.assertIn('the kernel did not take 384 MHz (write status 1, switch state locked, the cores run at 1512 MHz)',
                          kmsg[0])
            # a write that succeeds and changes nothing
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(1512))
            write(os.path.join(root, 'kernel'), 'deaf\n')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '756'})
            self.assertEqual((props[self.WANT], props[self.MARK], mhz, len(kmsg)), ('', '', 1512, 1))
            self.assertIn('write status 0', kmsg[0])
            self.assertFalse([line for line in journal if line.startswith('sleep')])

    def test_values_that_are_no_clock(self):
        for shell, root in self.every_shell():
            for value in ('fast', '384MHz', '0384', '1000', '-1', '38 4', '0', '192', '384 756', '15120'):
                journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: value})
                self.assertEqual(journal, self.published(1512) + ['set %s=' % self.WANT], value)
                self.assertEqual((props[self.WANT], mhz), ('', 1512), value)
                # the value itself is not put into the log
                self.assertEqual(kmsg, ['q20-cpu-rate: persist.vendor.q20.cpu_mhz is not one of 384 756 1512: cleared, '
                                        'nothing written'], value)

    def test_the_mark_cannot_be_kept(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'readonly'), '')
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            self.assertEqual((journal, props, mhz), (self.published(1512) + ['set %s=384' % self.MARK],
                                                     {self.WANT: '384'}, 1512))
            self.assertIn('cannot record the try', kmsg[0])

    def test_the_request_changes_during_the_hold_time(self):
        for shell, root in self.every_shell():
            write(os.path.join(root, 'on_sleep'), '[ "$n" != 2 ] || echo "%s=756" >> %s/props\n' % (self.WANT, root))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            self.assertEqual([line for line in journal if not line.startswith('set vendor.')],
                             ['set %s=384' % self.MARK, 'write 384'] + ['sleep 2'] * 2
                             + ['set %s=' % self.MARK, 'set %s=756' % self.MARK, 'write 756'] + ['sleep 2'] * 60
                             + ['set %s=' % self.MARK])
            self.assertEqual((props[self.WANT], props[self.MARK], props[self.NOW], mhz), ('756', '', '756', 756))
            # taken back during the hold time: back to 1512 MHz
            write(os.path.join(root, 'q20_cpufreq'), cpufreq_text(1512))
            write(os.path.join(root, 'on_sleep'), '[ "$n" != 1 ] || echo "%s=" >> %s/props\n' % (self.WANT, root))
            journal, props, kmsg, mhz = self.boot(root, shell, {self.WANT: '384'})
            self.assertEqual([line for line in journal if not line.startswith('set vendor.')],
                             ['set %s=384' % self.MARK, 'write 384', 'sleep 2', 'set %s=' % self.MARK, 'write 1512'])
            self.assertEqual((props[self.WANT], props[self.NOW], mhz), ('', '1512', 1512))

    def test_cores_that_cannot_be_read_as_one_clock(self):
        shell = SHELLS[0]
        # two clocks, or a secondary source that is not PLL8: no clock is published, and without a request
        # nothing is written
        for text in (cpufreq_text(1512, 384), cpufreq_text(384, 'odd'), cpufreq_text('odd')):
            root = self.phone(text=text)
            journal, props, kmsg, mhz = self.boot(root, shell, {})
            self.assertEqual((journal, kmsg), (self.published(''), []))
        # a core that is offline does not count
        for second in ('offline', 'not read'):
            root = self.phone(text=cpufreq_text(1512, 384, second=second))
            self.assertEqual(self.boot(root, shell, {})[0], self.published(1512), second)
        # the kernel refuses every switch until the next boot: published as such
        root = self.phone(text=cpufreq_text(1512, state='NO SWITCH until the next boot (a read-back differed)'))
        self.assertEqual(self.boot(root, shell, {})[0], self.published(1512, 'locked'))


ACM_SETPROP = """echo "set $1=$2" >> ROOT/journal
case "$1=$2" in
ctl.start=adbd)
    [ ! -e ROOT/adbd_starts ] || printf 'init.svc.adbd=running\\nsys.usb.ffs.ready=1\\n' >> ROOT/props ;;
ctl.stop=adbd)
    printf 'init.svc.adbd=stopped\\nsys.usb.ffs.ready=0\\n' >> ROOT/props ;;
*)
    echo "$1=$2" >> ROOT/props ;;
esac
"""
# What the kernel does with a function list: "adb" is listed under the name of its function, ffs.
ACM_GADGET_PUT = """gadget_put() {
	echo "put $1=$2" >> ROOT/journal
	if [ "$1" = functions ]; then echo "$2" | sed 's/adb/ffs/' > "$Q20_GADGET/$1"; else echo "$2" > "$Q20_GADGET/$1"; fi
}"""


class UsbSerialAdb(unittest.TestCase):
    """The USB serial shell mode of the dev flavour (androidboot.q20.usb=acm): the init rules that put adb beside
    the serial port, "q20-boot.sh acm-adb" that switches the gadget, and "q20-boot.sh acm-guard" that keeps the
    configuration that is meant. The gadget is a folder of files; a stand-in for the kernel's function list turns
    "adb" into "ffs". The journal has every write to the gadget, every setprop and every sleep, in order.
    The switch was typed into a phone's serial shell once (2026-12-17); the rules and the script ran only here."""
    rc = os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc')
    usb_rc = os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.usb.rc')
    dev_rc = DEV_RC
    STATE = 'vendor.q20.usb_gadget'
    # what the helper asks before it does anything: a dev image, booted with the serial switch
    MODE = {'ro.vendor.q20.flavour': 'dev', 'ro.boot.q20.usb': 'acm'}
    ACM = ['put enable=0', 'put idVendor=0525', 'put idProduct=a4a7', 'put bDeviceClass=2', 'put bDeviceSubClass=0',
           'put bDeviceProtocol=0', 'put f_acm/acm_transports=tty', 'put functions=acm']
    BOTH = ['put enable=0', 'put idVendor=0525', 'put idProduct=a4ab', 'put bDeviceClass=0', 'put bDeviceSubClass=0',
            'put bDeviceProtocol=0', 'put f_acm/acm_transports=tty', 'put f_ffs/aliases=adb', 'put functions=acm,adb']
    ACM_ON = ACM + ['put enable=1', 'set vendor.q20.usb_gadget=acm']
    BOTH_ON = BOTH + ['put enable=1']
    RUNNING = {'init.svc.adbd': 'running', 'sys.usb.ffs.ready': '1'}

    # ---- the init rules

    def test_rules_only_for_the_dev_flavour_with_the_serial_switch(self):
        blocks = rc_blocks(self.dev_rc)
        service = blocks['service q20-acm-adb /system/bin/sh /vendor/bin/q20-boot.sh acm-adb']
        self.assertEqual(service, ['disabled', 'oneshot', 'user root', 'group root', 'seclabel u:r:su:s0'])
        starts = [trigger for trigger, commands in blocks.items() if 'start q20-acm-adb' in commands]
        self.assertEqual(starts, ['on zygote-start && property:ro.boot.q20.usb=acm && property:vendor.q20.acmadb=1'
                                  ' && property:ro.vendor.q20.flavour=dev'])
        # the serial shell is started again by the action before it, in the same trigger
        triggers = [trigger for trigger in blocks if trigger.startswith('on zygote-start')]
        self.assertEqual(triggers.index(starts[0]), 1, triggers)
        self.assertEqual(blocks[triggers[0]], ['restart vendor.q20-acm-shell'])
        # everything that touches the serial gadget, the shell or adbd for this mode has both conditions
        # (fork: the rules of the acm-first mode are keyed on sys.usb.configfs=3, which only its own dev-only "on init"
        # action sets; the fork's USB tests check that)
        everything = dict(rc_blocks(self.rc), **rc_blocks(self.usb_rc), **blocks)
        for trigger, commands in everything.items():
            if 'property:sys.usb.configfs=3' in trigger:
                continue
            if trigger.startswith('on ') and any('q20-acm' in command or 'functions acm' in command
                                                 for command in commands):
                self.assertIn('property:ro.boot.q20.usb=acm', trigger)
                self.assertIn('property:ro.vendor.q20.flavour=dev', trigger)
        # the early port stays as it was: the serial port alone, at "on init"
        early = blocks['on init && property:ro.boot.q20.usb=acm && property:ro.vendor.q20.flavour=dev']
        self.assertIn('write /sys/class/android_usb/android0/functions acm', early)
        self.assertIn('write /sys/class/android_usb/android0/idProduct a4a7', early)
        self.assertFalse([command for command in early if 'adb' in command])

    def test_the_switch_off_and_what_init_leaves_to_the_helper(self):
        blocks = dict(rc_blocks(self.rc), **rc_blocks(self.usb_rc), **rc_blocks(self.dev_rc))
        # on by default, off with androidboot.q20.acmadb=0
        self.assertIn('setprop vendor.q20.acmadb ${ro.boot.q20.acmadb:-1}', blocks['on early-init'])
        # vendor_init may not set service.adb.root (shell_prop), and only the helper knows whether adbd is ready
        commands = [command for trigger, lines in blocks.items() if trigger.startswith('on ') for command in lines]
        self.assertFalse([command for command in commands if 'service.adb.root' in command])
        # (fork: the acm-first mode's own compositions, keyed on sys.usb.configfs=3, are not this mode's)
        mode2 = [command for trigger, lines in blocks.items() if trigger.startswith('on ')
                 and 'property:sys.usb.configfs=3' not in trigger for command in lines]
        self.assertFalse([command for command in mode2 if 'functions acm,' in command or 'a4ab' in command])
        with open(BOOT_SH, encoding='utf-8') as source:
            text = source.read()
        self.assertIn('setprop service.adb.root 1', text)
        # no boot configuration of the repository switches it off, and the standard one does not have the mode
        boot = os.path.join(ROOT, 'devices', 'classic', 'boot')
        with open(os.path.join(boot, 'development.json'), encoding='utf-8') as source:
            words = json.load(source)['cmdline'].split()
        self.assertIn('androidboot.q20.usb=acm', words)
        self.assertFalse([word for word in words if word.startswith('androidboot.q20.acmadb')])
        with open(os.path.join(boot, 'default.json'), encoding='utf-8') as source:
            self.assertFalse([word for word in json.load(source)['cmdline'].split()
                              if word.startswith(('androidboot.q20.usb', 'androidboot.q20.acmadb'))])

    # ---- the helper

    def phone(self, functions='acm', enable='1', adbd_starts=True):
        root = scratch('usb-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        tool(os.path.join(root, 'bin'), 'setprop', ACM_SETPROP.replace('ROOT', root))
        tool(os.path.join(root, 'bin'), 'getprop', 'sed -n "s/^$1=//p" %s/props 2>/dev/null | tail -n 1\n' % root)
        # sleep <poll|step>: recorded, then the test's events for that sleep (n counts the sleeps of its kind)
        tool(os.path.join(root, 'bin'), 'sleep',
             'echo "sleep $1" >> %(r)s/journal\nn=$(grep -c "^sleep $1" %(r)s/journal)\ng=%(r)s/gadget\n'
             'prop() { echo "$1" >> %(r)s/props; }\n[ ! -e %(r)s/on_sleep ] || . %(r)s/on_sleep\n' % {'r': root})
        for name, value in (('functions', functions), ('enable', enable), ('f_acm/acm_transports', 'tty'),
                            ('f_ffs/aliases', '')):
            if value is not None:
                write(os.path.join(root, 'gadget', name), value + '\n')
        if adbd_starts:
            write(os.path.join(root, 'adbd_starts'), '')
        with open(BOOT_SH, encoding='utf-8') as source:
            self.assertEqual(source.read().count('gadget_put() { echo "$2" > "$Q20_GADGET/$1"; }'), 1)
        local_copy(BOOT_SH, root, {
            'gadget_put() { echo "$2" > "$Q20_GADGET/$1"; }': ACM_GADGET_PUT.replace('ROOT', root),
            '/sys/class/android_usb/android0': root + '/gadget', '> /dev/kmsg': '>> ' + root + '/kmsg',
            'sleep $ACM_POLL': root + '/bin/sleep poll', 'sleep $ACM_STEP': root + '/bin/sleep step'},
            os.path.join(root, 'q20-boot.sh'))
        return root

    def text(self, root, name):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            return ''
        with open(path, encoding='utf-8') as source:
            return source.read()

    def start(self, root, shell, action, props, on_sleep='', ends=0, mode=None):
        """One start of the helper. on_sleep is shell text the stand-in for sleep runs: $1 is poll or step, $n the
        number of that sleep, $g the gadget folder, "prop name=value" sets a property. mode is the two read-only
        properties the helper asks first (MODE when not given). Returns (the journal without the guard's own
        polls, the properties afterwards without those two, the kernel log lines, the number of polls)."""
        mode = self.MODE if mode is None else mode
        props = dict(mode, **props)
        for name in ('journal', 'kmsg'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        write(os.path.join(root, 'props'), ''.join('%s=%s\n' % item for item in props.items()))
        write(os.path.join(root, 'on_sleep'), on_sleep)
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), action], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        where = '%s: %s' % (shell, done.stdout.decode('utf-8', 'replace'))
        self.assertEqual((done.returncode, done.stdout), (ends, b''), where)
        journal = self.text(root, 'journal').splitlines()
        after = dict(line.split('=', 1) for line in self.text(root, 'props').splitlines())
        for name, value in mode.items():
            self.assertEqual(after.pop(name), value)
        kmsg = self.text(root, 'kmsg').splitlines()
        self.assertTrue(all(line.startswith('q20-%s: ' % action) for line in kmsg), kmsg)
        return [line for line in journal if line != 'sleep poll'], after, kmsg, journal.count('sleep poll')

    def gadget(self, root):
        return self.text(root, 'gadget/functions').strip(), self.text(root, 'gadget/enable').strip()

    def every_shell(self, **phone):
        return [(shell, self.phone(**phone)) for shell in SHELLS]

    def test_helpers_do_nothing_outside_the_dev_serial_mode(self):
        # The second check, in the script: both actions end before the first write unless the image is dev and
        # the boot has the serial switch. One line in the kernel log, status 1, the gadget and adbd untouched.
        refused = ({}, {'ro.vendor.q20.flavour': 'standard', 'ro.boot.q20.usb': 'acm'},
                   {'ro.vendor.q20.flavour': 'dev'}, {'ro.boot.q20.usb': 'acm'},
                   {'ro.vendor.q20.flavour': 'dev', 'ro.boot.q20.usb': 'adb'},
                   {'ro.vendor.q20.flavour': 'developer', 'ro.boot.q20.usb': 'acm'})
        for shell, root in self.every_shell(functions='adb', enable='0'):
            for action in ('acm-adb', 'acm-guard'):
                for mode in refused:
                    journal, props, kmsg, polls = self.start(root, shell, action, {}, ends=1, mode=mode)
                    self.assertEqual((journal, props, polls), ([], {}, 0), (shell, action, mode))
                    self.assertEqual(kmsg, ['q20-%s: not a dev image booted with androidboot.q20.usb=acm, '
                                            'nothing done' % action])
                    self.assertEqual(self.gadget(root), ('adb', '0'))
        with open(BOOT_SH, encoding='utf-8') as source:
            text = source.read()
        # the check is the first command of each action, and no other action of the script uses the su domain
        for action in ('acm-adb', 'acm-guard'):
            body = re.search(r'\n%s\)\n((?:\t.*\n)*?)\t;;\n' % action, text).group(1)
            commands = [line.strip() for line in body.splitlines() if not line.strip().startswith('#')]
            self.assertEqual(commands[0], 'if ! acm_mode; then', action)
        self.assertIn('acm_mode() {\n\t[ "$(getprop ro.vendor.q20.flavour)" = dev ] && '
                      '[ "$(getprop ro.boot.q20.usb)" = acm ]\n}\n', text)
        helpers = [trigger.split()[-1] for trigger in rc_blocks(self.dev_rc)
                   if trigger.startswith('service ') and 'q20-boot.sh' in trigger]
        self.assertEqual(sorted(helpers), ['acm-adb', 'acm-guard'])

    def test_adb_joins_the_serial_port(self):
        for shell, root in self.every_shell():
            journal, props, kmsg, polls = self.start(root, shell, 'acm-adb', {})
            # the mark for the guard first; root before adbd starts; adb in the list before adbd starts; the
            # gadget enabled only with adbd ready
            self.assertEqual(journal, ['set %s=switching' % self.STATE, 'set service.adb.root=1'] + self.BOTH
                             + ['set ctl.start=adbd', 'put enable=1', 'set %s=acm,adb' % self.STATE])
            self.assertEqual(self.gadget(root), ('acm,ffs', '1'))
            self.assertEqual((props[self.STATE], props['service.adb.root']), ('acm,adb', '1'))
            self.assertEqual(kmsg, ['q20-acm-adb: adbd ready after 0 s, gadget is acm,adb (0525:a4ab)'])

    def test_adbd_that_takes_a_while(self):
        for shell, root in self.every_shell(adbd_starts=False):
            journal, props, kmsg, polls = self.start(
                root, shell, 'acm-adb', {},
                on_sleep='[ "$n" != 4 ] || { prop init.svc.adbd=running; prop sys.usb.ffs.ready=1; }\n')
            self.assertEqual(journal[-7:], ['set ctl.start=adbd'] + ['sleep step'] * 4
                             + ['put enable=1', 'set %s=acm,adb' % self.STATE])
            self.assertEqual(self.gadget(root), ('acm,ffs', '1'))
            self.assertIn('adbd ready after 4 s', kmsg[0])
        # running without its descriptors written is not ready
        shell, root = SHELLS[0], self.phone(adbd_starts=False)
        journal, props, kmsg, polls = self.start(root, shell, 'acm-adb', {},
                                                 on_sleep='[ "$n" != 1 ] || prop init.svc.adbd=running\n')
        self.assertEqual(journal[-len(self.ACM_ON) - 16:], ['sleep step'] * 15 + ['set ctl.stop=adbd'] + self.ACM_ON)
        self.assertEqual(self.gadget(root), ('acm', '1'))

    def test_adbd_that_never_comes_falls_back_to_the_serial_port(self):
        for shell, root in self.every_shell(adbd_starts=False):
            journal, props, kmsg, polls = self.start(root, shell, 'acm-adb', {})
            # fifteen seconds, then the serial port alone, enabled: the gadget is never left disabled
            self.assertEqual(journal, ['set %s=switching' % self.STATE, 'set service.adb.root=1'] + self.BOTH
                             + ['set ctl.start=adbd'] + ['sleep step'] * 15 + self.ACM_ON)
            self.assertEqual(self.gadget(root), ('acm', '1'))
            self.assertEqual(props[self.STATE], 'acm')
            self.assertEqual(kmsg, ['q20-acm-adb: adbd not ready after 15 s, back to acm alone'])

    # ---- the guard. "kill $PPID" in the events ends a guard that would otherwise watch for ever (status -15).

    def watch(self, root, shell, props, events, polls):
        return self.start(root, shell, 'acm-guard', props,
                          on_sleep='[ "$1" = poll ] || return 0\n%s[ "$n" -le %d ] || kill $PPID\n' % (events, polls),
                          ends=-15)

    def test_guard_leaves_the_serial_port_alone(self):
        for shell, root in self.every_shell():
            for state in ({}, {self.STATE: 'acm'}):
                journal, props, kmsg, polls = self.watch(root, shell, state, '', 3)
                self.assertEqual((journal, kmsg, self.gadget(root)), ([], [], ('acm', '1')))
        # a node that cannot be read is left alone
        shell, root = SHELLS[0], self.phone(functions=None)
        self.assertEqual(self.watch(root, shell, {}, '', 3)[:3], ([], {}, []))

    def test_guard_restores_the_serial_port(self):
        for shell, root in self.every_shell(enable='0'):
            journal, props, kmsg, polls = self.watch(root, shell, {}, '', 3)
            self.assertEqual(journal, self.ACM_ON)
            self.assertEqual(kmsg, ["q20-acm-guard: gadget functions='acm' enable=0, meant 'acm', restoring acm (1/5)"])
            self.assertEqual(self.gadget(root), ('acm', '1'))
        # another function list; and adb in the list without the helper's mark (typed by hand): adbd is stopped
        # before the list without adb is written
        for functions, running in (('mtp', False), ('acm,ffs', True)):
            shell, root = SHELLS[0], self.phone(functions=functions)
            journal, props, kmsg, polls = self.watch(root, shell, self.RUNNING if running else {}, '', 3)
            self.assertEqual(journal, (['set ctl.stop=adbd'] if running else []) + self.ACM_ON, functions)
            self.assertEqual(self.gadget(root), ('acm', '1'))
            self.assertEqual(props.get('init.svc.adbd'), 'stopped' if running else None)

    def test_guard_accepts_the_serial_port_with_adb(self):
        for shell, root in self.every_shell(functions='acm,ffs'):
            journal, props, kmsg, polls = self.watch(root, shell, dict(self.RUNNING, **{self.STATE: 'acm,adb'}), '', 4)
            self.assertEqual((journal, kmsg, self.gadget(root)), ([], [], ('acm,ffs', '1')))

    def test_guard_restores_the_serial_port_with_adb(self):
        for functions, enable in (('acm,ffs', '0'), ('acm', '1'), ('mtp,ffs', '1')):
            for shell, root in self.every_shell(functions=functions, enable=enable):
                journal, props, kmsg, polls = self.watch(root, shell, dict(self.RUNNING, **{self.STATE: 'acm,adb'}),
                                                         '', 3)
                # adbd keeps running: nothing is started or stopped
                self.assertEqual(journal, self.BOTH_ON, (functions, enable))
                self.assertEqual(kmsg, ["q20-acm-guard: gadget functions='%s' enable=%s, meant 'acm,adb', "
                                        "restoring acm,adb (1/5)" % (functions, enable)])
                self.assertEqual(self.gadget(root), ('acm,ffs', '1'))

    def test_guard_without_adbd_goes_back_to_the_serial_port(self):
        gone = {'init.svc.adbd': 'stopped', 'sys.usb.ffs.ready': '0', self.STATE: 'acm,adb'}
        for shell, root in self.every_shell(functions='acm,ffs'):
            # the configuration is whole and adbd is away: one poll of patience, then the serial port alone
            journal, props, kmsg, polls = self.watch(root, shell, gone, '', 4)
            self.assertEqual(journal, self.ACM_ON)
            self.assertEqual(kmsg, ["q20-acm-guard: gadget functions='acm,ffs' enable=1, meant 'acm,adb', "
                                    "restoring acm (1/5)"])
            self.assertEqual((self.gadget(root), props[self.STATE]), (('acm', '1'), 'acm'))
        # ... written at the second poll, not the first
        shell, root = SHELLS[0], self.phone(functions='acm,ffs')
        self.assertEqual(self.watch(root, shell, gone, '', 1)[0], [])
        # adbd restarting ("adb unroot"): back at the second poll, nothing is written; and the patience is new
        # for the next time
        root = self.phone(functions='acm,ffs')
        back = ('case "$n" in 2|5) prop init.svc.adbd=running; prop sys.usb.ffs.ready=1 ;;\n'
                '4) prop init.svc.adbd=restarting; prop sys.usb.ffs.ready=0 ;; esac\n')
        journal, props, kmsg, polls = self.watch(root, shell, gone, back, 6)
        self.assertEqual((journal, kmsg, self.gadget(root)), ([], [], ('acm,ffs', '1')))
        # running, but its descriptors are not written: not ready either
        root = self.phone(functions='acm,ffs')
        journal, props, kmsg, polls = self.watch(root, shell, dict(gone, **{'init.svc.adbd': 'running'}), '', 3)
        self.assertEqual(journal, ['set ctl.stop=adbd'] + self.ACM_ON)
        # the gadget disabled as well: no patience, the serial port at the first poll
        root = self.phone(functions='acm,ffs', enable='0')
        journal, props, kmsg, polls = self.watch(root, shell, gone, '', 1)
        self.assertEqual(journal, self.ACM_ON)
        self.assertEqual(self.gadget(root), ('acm', '1'))

    def test_guard_waits_for_the_switch(self):
        for shell, root in self.every_shell(functions='acm,ffs', enable='0'):
            # the helper is at work (gadget disabled, adb in the list): three polls untouched, the fourth restores
            journal, props, kmsg, polls = self.watch(root, shell, {self.STATE: 'switching'}, '', 3)
            self.assertEqual((journal, kmsg, self.gadget(root)), ([], [], ('acm,ffs', '0')))
            journal, props, kmsg, polls = self.watch(root, shell, {self.STATE: 'switching'}, '', 5)
            self.assertEqual(journal, self.ACM_ON)
            self.assertEqual(kmsg, ["q20-acm-guard: gadget functions='acm,ffs' enable=0, meant 'switching', "
                                    "restoring acm (1/5)"])
            self.assertEqual((self.gadget(root), props[self.STATE]), (('acm', '1'), 'acm'))
        # the helper finishes in between
        shell, root = SHELLS[0], self.phone(functions='acm,ffs', enable='0')
        done = ('[ "$n" != 2 ] || { echo 1 > $g/enable; prop init.svc.adbd=running; prop sys.usb.ffs.ready=1; '
                'prop %s=acm,adb; }\n' % self.STATE)
        journal, props, kmsg, polls = self.watch(root, shell, {self.STATE: 'switching'}, done, 6)
        self.assertEqual((journal, kmsg, self.gadget(root)), ([], [], ('acm,ffs', '1')))

    def test_guard_gives_up_after_five_restores(self):
        # something disables the gadget again and again
        for state, running, wanted in (({}, False, self.ACM_ON), ({self.STATE: 'acm,adb'}, True, self.BOTH_ON)):
            for shell, root in self.every_shell(functions='acm,ffs' if running else 'acm'):
                props = dict(self.RUNNING if running else {}, **state)
                journal, props, kmsg, polls = self.start(root, shell, 'acm-guard', props,
                                                         on_sleep='[ "$1" != poll ] || echo 0 > $g/enable\n')
                self.assertEqual(journal, wanted * 5)
                self.assertEqual(polls, 5)
                self.assertEqual(len(kmsg), 6, kmsg)
                self.assertIn('(5/5)', kmsg[4])
                self.assertEqual(kmsg[5], 'q20-acm-guard: gave up after 5 restores')


def made_up(first, rest='11'):
    """A made-up address of six pairs (put together here, so that the file holds no address-shaped text)."""
    return ':'.join([first] + [rest] * 5)


class FirmwareImportEmmc(FirmwareImport):
    """Fork, installation on the internal storage: the Android 11 copy of q20-boot.sh reads the same area from the
    file firmware.img, which q20-emmc-init maps read-only as dm-3, from its first byte; the eMMC fstab says so (/data
    on dm-2). Every case of FirmwareImport runs again this way."""
    SCRIPT = BOOT_SH_11
    NO_AREA = 'no firmware area in the eMMC file (dm-3)'
    GPU = True

    def devices(self, root):
        fstab = write(os.path.join(root, 'fstab.classic'), '/dev/block/dm-0 /system ext4 ro wait,first_stage_mount\n'
                      '/dev/block/dm-2 /data ext4 noatime wait\n')
        return {'/dev/block/dm-3': root + '/card.img', '/vendor/etc/fstab.classic': fstab,
                # never read on this path: an unchanged path would name the computer's own device
                '/dev/block/mmcblk0': root + '/not-the-card'}, b''

    # ---- the Adreno user-space driver of an image that does not carry it
    def driver(self):
        """Stand-ins for the driver's files, with the slots and names of the device tree's list:
        (pins text, [(slot, compressed bytes)], {file name: bytes})."""
        files = [(slot, path, gpu_stand_in(slot)) for slot, _sha256, _size, path in gpu_list()]
        pins = ''.join('%s %s %d %s\n' % (slot, sha256(data), len(data), path) for slot, path, data in files)
        packed = [(slot, gzip.compress(data, 9, mtime=0)) for slot, _path, data in files]
        return pins, packed, dict((os.path.basename(path), data) for _slot, path, data in files)

    def test_gpu_driver_from_the_area(self):
        pins, packed, files = self.driver()
        area = firmware_area(self.all_files(), more=packed)
        for gfx in ('adreno', 'sw'):
            self.expect(self.phone(area, gpu_pins=pins, gfx=gfx), ('ok', 'ok', 'ok', 'ok'), gpu='ok', gpu_files=files)
        # The driver alone, with none of BB10's files before it.
        self.expect(self.phone(firmware_area({}, more=packed), gpu_pins=pins, gfx='adreno'),
                    ('absent', 'absent', 'absent', 'absent'), gpu='ok', gpu_files=files)

    def test_gpu_driver_absent_falls_back_to_sw(self):
        pins, _packed, _files = self.driver()
        area = firmware_area(self.all_files())
        # adreno asked, no driver in the area: sw, and the kernel log says why
        self.expect(self.phone(area, gpu_pins=pins, gfx='adreno'), ('ok', 'ok', 'ok', 'ok'), gpu='absent', fallback=True)
        # no area at all
        self.expect(self.phone(None, gpu_pins=pins, gfx='adreno'), ('absent', 'absent', 'absent', 'absent'),
                    gpu='absent', fallback=True)
        # an image without the list (the 12L one, or an older build) and adreno asked
        self.expect(self.phone(area, gfx='adreno'), ('ok', 'ok', 'ok', 'ok'), gpu='absent', fallback=True)
        # sw or sw-ion asked: nothing to fall back from
        for gfx in ('sw', 'sw-ion'):
            self.expect(self.phone(area, gpu_pins=pins, gfx=gfx), ('ok', 'ok', 'ok', 'ok'), gpu='absent')

    def test_gpu_driver_incomplete_is_not_kept(self):
        pins, packed, _files = self.driver()
        changed = gzip.compress(gpu_stand_in(packed[2][0])[:-1] + b'\x01', 9, mtime=0)
        cases = {
            'one file missing': packed[:3] + packed[4:],
            'only the first': packed[:1],
            'one file with another content': packed[:2] + [(packed[2][0], changed)] + packed[3:],
            'one file that is not gzip': packed[:5] + [(packed[5][0], noise('not gzip', 5000))] + packed[6:],
            'one file cut short': packed[:1] + [(packed[1][0], packed[1][1][:len(packed[1][1]) // 2])] + packed[2:],
        }
        for name, slots in cases.items():
            with self.subTest(name):
                self.expect(self.phone(firmware_area(self.all_files(), more=slots), gpu_pins=pins, gfx='adreno'),
                            ('ok', 'ok', 'ok', 'ok'), gpu='incomplete', fallback=True)
        # every slot is there, with values the image does not list (other files than this image was built for)
        other = ''.join('%s %s %d %s\n' % (slot, sha256(b'other' + slot.encode()), 5 + len(slot), path)
                        for slot, _sha256, _size, path in gpu_list())
        self.expect(self.phone(firmware_area(self.all_files(), more=packed), gpu_pins=other, gfx='adreno'),
                    ('ok', 'ok', 'ok', 'ok'), gpu='absent', fallback=True)

    def test_gpu_driver_in_the_image(self):
        """A development image that carries the files: nothing is unpacked, and adreno stays adreno."""
        pins, packed, _files = self.driver()
        for area in (firmware_area(self.all_files()), firmware_area(self.all_files(), more=packed)):
            root = self.phone(area, gpu_pins=pins, gfx='adreno')
            write(os.path.join(root, 'vendor', 'lib', 'egl', 'libEGL_adreno.so'), b'the driver itself')
            self.expect(root, ('ok', 'ok', 'ok', 'ok'), gpu='image')

    def test_gpu_driver_links_of_the_image(self):
        """An image without the files has links into the tmpfs at their paths: a link is not the driver."""
        pins, packed, files = self.driver()
        for more, state in ((packed, 'ok'), ((), 'absent')):
            root = self.phone(firmware_area(self.all_files(), more=more), gpu_pins=pins, gfx='adreno')
            os.makedirs(os.path.join(root, 'vendor', 'lib', 'egl'))
            os.symlink(os.path.join(root, 'gputmpfs', 'libEGL_adreno.so'),
                       os.path.join(root, 'vendor', 'lib', 'egl', 'libEGL_adreno.so'))
            self.expect(root, ('ok', 'ok', 'ok', 'ok'), gpu=state, gpu_files=files if state == 'ok' else None,
                        fallback=state != 'ok')


class GpuDriverOutsideTheImage(unittest.TestCase):
    """Fork, Android 11 tree: an image for publication carries no file of the Adreno user-space driver. The
    list of the files, the links at their paths, the build switch and the order of init's graphics actions."""
    tree = os.path.join(ROOT, 'devices', 'classic', 'android-11', 'device')

    def text(self, *parts):
        with open(os.path.join(self.tree, *parts), encoding='utf-8') as source:
            return source.read()

    def test_the_list(self):
        rows = gpu_list()
        self.assertEqual(len(rows), 10)
        for slot, value, size, path in rows:
            self.assertRegex(slot, r'adreno-[a-z0-9]{1,8}\Z')
            self.assertRegex(value, r'[0-9a-f]{64}\Z')
            self.assertTrue(0 < size < 2 << 20, slot)
            self.assertRegex(path, r'lib/(egl/)?[A-Za-z0-9_-]+\.so\Z')
        for column in (0, 1, 3):
            self.assertEqual(len(set(row[column] for row in rows)), len(rows), 'column %d repeats a value' % column)
        # every file goes flat into the tmpfs: no two with the same name
        self.assertEqual(len(set(os.path.basename(row[3]) for row in rows)), len(rows))

    def test_the_list_is_the_build_s(self):
        """The same files with the same values as devices/classic/android/graphics/proprietary-files-graphics.txt,
        from which install-device-tree.sh checks what a build with the driver copies into its image."""
        built = {}
        with open(os.path.join(ROOT, 'devices', 'classic', 'android', 'graphics', 'proprietary-files-graphics.txt'),
                  encoding='utf-8') as source:
            for line in source:
                if '|' in line and not line.startswith('#'):
                    path, value = line.strip().split('|')
                    built[path] = value
        for slot, value, _size, path in gpu_list():
            self.assertEqual(built.get('vendor/' + path), value, slot)
        # ...and exactly the files gfx-sw.mk copies with Q20_GPU_DRIVER_IN_IMAGE=true
        copied = re.findall(r'\$\(Q20_GFX_BLOBS\)/vendor/(lib/\S+\.so):\$\(TARGET_COPY_OUT_VENDOR\)/(lib/\S+\.so)', self.text('gfx-sw.mk'))
        self.assertEqual(sorted(copied), sorted((path, path) for _slot, _value, _size, path in gpu_list()))

    def test_links_where_the_files_are_not(self):
        rules = self.text('gpu-driver', 'Android.mk')
        links = re.search(r'Q20_GPU_DRIVER_LINKS := \$\(addprefix \$\(TARGET_OUT_VENDOR\)/, \\\n((?:    \S+ \\\n)*    \S+)\)', rules)
        self.assertIsNotNone(links, rules)
        self.assertEqual(sorted(links.group(1).replace('\\', '').split()), sorted(row[3] for row in gpu_list()))
        # made only when the image does not get the file itself, as a link into the tmpfs the import fills
        self.assertIn('ifeq ($(filter %:$(TARGET_COPY_OUT_VENDOR)/lib/egl/libEGL_adreno.so,$(PRODUCT_COPY_FILES)),)\n', rules)
        self.assertIn('\t$(hide) ln -sf %s/$(notdir $@) $@\n' % GPU_TMPFS, rules)
        self.assertIn('ALL_DEFAULT_INSTALLED_MODULES += $(Q20_GPU_DRIVER_LINKS)\n', rules)

    def test_build_switch(self):
        rules = self.text('gfx-sw.mk')
        # the default follows the flavour: standard never carries the files, dev does
        self.assertIn('ifeq ($(BB2DROID_FLAVOUR),standard)\nQ20_GPU_DRIVER_IN_IMAGE ?= false\nelse\n'
                      'Q20_GPU_DRIVER_IN_IMAGE ?= true\nendif\n', rules)
        self.assertIn('device/blackberry/classic/gpu-driver/q20-gpu-driver.txt:$(TARGET_COPY_OUT_VENDOR)/etc/q20-gpu-driver.txt\n',
                      rules)
        # every copy rule of a driver file is inside the switch, and standard stops the build when it is true
        start = rules.index('ifeq ($(Q20_GPU_DRIVER_IN_IMAGE),true)\n')
        end = rules.index('else ifneq ($(Q20_GPU_DRIVER_IN_IMAGE),false)\n')
        self.assertEqual([at for at in (found.start() for found in re.finditer(r'\$\(Q20_GFX_BLOBS\)/vendor/lib/', rules))
                          if not start < at < end and not rules.rfind('\n', 0, at) < rules.rfind('\n#', 0, at) + 1
                          and 'wildcard' not in rules[rules.rfind('\n', 0, at):at]], [])
        self.assertRegex(rules[start:end], r'\Aifeq \(\$\(Q20_GPU_DRIVER_IN_IMAGE\),true\)\n'
                                           r'ifeq \(\$\(BB2DROID_FLAVOUR\),standard\)\n\$\(error [^\n]*\)\nendif\n')
        self.assertEqual(flavour.flavour(flavour.load(), 'standard')['fixed_switches']['Q20_GPU_DRIVER_IN_IMAGE'], 'false')

    def test_init_acts_on_the_path_in_use(self):
        """The import at post-fs decides whether adreno stays adreno; every graphics action comes after it and
        takes the path from vendor.q20.gfx, never from the command line's ro.boot.q20.gfx."""
        rc = os.path.join(self.tree, 'rootdir', 'etc', 'init.classic.rc')
        blocks = rc_blocks(rc)
        self.assertEqual([trigger for trigger in blocks if 'ro.boot.q20.gfx' in trigger], [])
        self.assertEqual(sorted(trigger for trigger in blocks if 'vendor.q20.gfx' in trigger), sorted([
            'on late-fs && property:vendor.q20.gfx=adreno', 'on late-fs && property:vendor.q20.gfx=sw',
            'on late-fs && property:vendor.q20.gfx=sw-ion', 'on early-boot && property:vendor.q20.gfx=adreno',
            'on early-boot && property:vendor.q20.gfx=sw-ion', 'on early-boot && property:vendor.q20.gfx.fallback=1']))
        adreno = blocks['on late-fs && property:vendor.q20.gfx=adreno']
        self.assertEqual(adreno[0], 'setprop ro.hardware.gralloc q20ion')
        for name in ('libEGL', 'libGLESv1_CM', 'libGLESv2'):
            self.assertIn('mount none /vendor/lib/egl/%s_adreno.so /vendor/lib/egl/%s_swiftshader.so bind' % (name, name), adreno)
        self.assertEqual(blocks['on late-fs && property:vendor.q20.gfx=sw'],
                         ['setprop ro.config.avoid_gfx_accel true', 'setprop ro.zygote.disable_gl_preload true'])
        self.assertEqual(blocks['on early-boot && property:vendor.q20.gfx.fallback=1'], ['setprop debug.q20.fb.fps 15'])
        # the fallback's rate is set after the command line's
        with open(rc, encoding='utf-8') as source:
            text = source.read()
        self.assertLess(text.index('on early-boot && property:ro.boot.q20.fps=*'),
                        text.index('on early-boot && property:vendor.q20.gfx.fallback=1'))
        # post-fs: both tmpfs, the import, both read-only; the driver's tmpfs allows execution
        post = blocks['on post-fs']
        self.assertEqual(post[:7], [
            'mkdir %s 0755 root root' % TMPFS,
            'mount tmpfs tmpfs %s nosuid nodev noexec mode=0755,uid=0,gid=0,size=8m,context=u:object_r:firmware_file:s0' % TMPFS,
            'mkdir %s 0755 root root' % GPU_TMPFS,
            'mount tmpfs tmpfs %s nosuid nodev mode=0755,uid=0,gid=0,size=8m,context=u:object_r:same_process_hal_file:s0' % GPU_TMPFS,
            'exec u:r:su:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh firmware-import',
            'mount tmpfs tmpfs %s remount nosuid nodev noexec ro' % TMPFS,
            'mount tmpfs tmpfs %s remount nosuid nodev ro' % GPU_TMPFS])
        script = self.text('rootdir', 'bin', 'q20-boot.sh')
        self.assertIn('\tgdst=%s\n' % GPU_TMPFS, script)
        self.assertIn('\tgpins=/vendor/etc/q20-gpu-driver.txt\n', script)


MARKER_RC_11 = os.path.join(DEVICE_11, 'rootdir', 'etc', 'init.classic.rc')
MARKER_HEAD = 'bb2droid-marker 1'


class Marker(unittest.TestCase):
    """Fork, installation on the internal storage: "q20-boot.sh marker" of the Android 11 tree writes the boot chooser's
    markers into the device-mapper device named marker (BB10's marker.img; bb10/boot-chooser/README.md, "Markers on
    the internal storage"). Here the device is a 1 MiB file with the installer's header, among dm devices of other
    names; getprop, setprop and sleep are stand-ins. Every token is checked against sha256("<K>:<purpose>:<nonce>")."""

    KEY = hashlib.sha256(b'made-up marker key').hexdigest()

    def phone(self, header=True, device=True, props=None):
        root = scratch('marker-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        for n, name in enumerate(('system', 'vendor', 'userdata', 'firmware') + (('marker',) if device else ())):
            write(os.path.join(root, 'sys', 'block', 'dm-%d' % n, 'dm', 'name'), name + '\n')
            write(os.path.join(root, 'dev', 'block', 'dm-%d' % n), b'other device' if name != 'marker' else b'')
        if device:
            head = (MARKER_HEAD + '\nkey ' + self.KEY + '\n').encode() if header is True else header
            write(os.path.join(root, 'dev', 'block', 'dm-4'), head + bytes((1 << 20) - len(head)))
        os.makedirs(os.path.join(root, 'tmp'))
        write(os.path.join(root, 'getprops'), ''.join('%s=%s\n' % item for item in (props or {}).items()))
        tool(os.path.join(root, 'bin'), 'setprop', 'echo "$1=$2" >> %s/props\n' % root)
        tool(os.path.join(root, 'bin'), 'getprop',
             'awk -v k="$1" \'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END { print v }\' %s/getprops\n' % root)
        tool(os.path.join(root, 'bin'), 'sleep', 'echo "$1" >> %s/slept\n' % root)
        if not shutil.which('sha256sum'):
            tool(os.path.join(root, 'bin'), 'sha256sum', 'shasum -a 256 "$@"\n')
        # mksh has sleep built in, so the stand-in is called by its path
        local_copy(BOOT_SH_11, root, {'> /dev/kmsg': '>> ' + root + '/kmsg', '/sys/block/': root + '/sys/block/',
                                      '/dev/block/': root + '/dev/block/', '/dev/.q20-marker': root + '/tmp/.q20-marker',
                                      '\t\tsleep 60\n': '\t\t%s/bin/sleep 60\n' % root},
                   os.path.join(root, 'q20-boot.sh'))
        return root

    def run_marker(self, root, shell, action, props=None):
        if props is not None:
            write(os.path.join(root, 'getprops'), ''.join('%s=%s\n' % item for item in props.items()))
        for name in ('props', 'kmsg', 'slept'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'marker', action], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        out = {}
        for name in ('props', 'kmsg', 'slept'):
            try:
                with open(os.path.join(root, name)) as source:
                    out[name] = source.read()
            except OSError:
                out[name] = ''
        out['props'] = dict(line.split('=', 1) for line in out['props'].splitlines() if line)
        out['device'] = b''
        if os.path.exists(os.path.join(root, 'dev', 'block', 'dm-4')):
            with open(os.path.join(root, 'dev', 'block', 'dm-4'), 'rb') as device:
                out['device'] = device.read()
        self.assertEqual(os.listdir(os.path.join(root, 'tmp')), [], 'no sector file is left')
        self.assertNotIn(self.KEY, out['kmsg'] + done.stdout.decode('utf-8', 'replace'), 'the key is never printed')
        return done.returncode, done.stdout.decode('utf-8', 'replace'), out

    def sector(self, data, n):
        return data[n * 512:(n + 1) * 512]

    def assertMarker(self, data, n, prefix, purpose):
        """Sector n holds one marker line of that prefix with a valid token, zero bytes after it. Returns the nonce."""
        sector = self.sector(data, n)
        line, rest = sector.split(b'\n', 1)
        self.assertEqual(rest, bytes(len(rest)), 'zero bytes after the line')
        match = re.match(r'%s n=([0-9a-f]{64}) t=([0-9a-f]{64})\Z' % re.escape(prefix), line.decode())
        self.assertTrue(match, line)
        nonce, token = match.groups()
        self.assertEqual(token, hashlib.sha256(('%s:%s:%s' % (self.KEY, purpose, nonce)).encode()).hexdigest())
        return nonce

    def test_check(self):
        for shell in SHELLS:
            for kwargs, state in (({}, 'ready'), ({'device': False}, 'none'),
                                  ({'header': (MARKER_HEAD + '\n').encode()}, 'bad'),
                                  ({'header': b'bb2droid-marker 2\nkey ' + self.KEY.encode() + b'\n'}, 'bad'),
                                  ({'header': (MARKER_HEAD + '\nkey ' + self.KEY[:63] + '\n').encode()}, 'bad')):
                root = self.phone(**kwargs)
                status, output, out = self.run_marker(root, shell, 'check')
                self.assertEqual((status, out['props']), (0, {'vendor.q20.marker': state}), (shell, kwargs, output))
                self.assertIn('q20-marker: ', out['kmsg'])

    def test_ok_writes_sector_1_only(self):
        for shell in SHELLS:
            root = self.phone()
            with open(os.path.join(root, 'dev', 'block', 'dm-4'), 'rb') as device:
                before = device.read()
            status, output, out = self.run_marker(root, shell, 'ok')
            self.assertEqual(status, 0, (shell, output))
            self.assertEqual(out['props'], {'vendor.q20.marker.ok': 'written'})
            first = self.assertMarker(out['device'], 1, 'b2dok v1', 'ok')
            self.assertEqual(out['device'][:512], before[:512], 'the header is kept')
            self.assertEqual(out['device'][1024:], before[1024:], 'nothing past sector 1 is written')
            status, output, out = self.run_marker(root, shell, 'ok')
            self.assertNotEqual(self.assertMarker(out['device'], 1, 'b2dok v1', 'ok'), first, 'a new nonce each time')
            for name in ('dm-0', 'dm-1', 'dm-2', 'dm-3'):
                with open(os.path.join(root, 'dev', 'block', name), 'rb') as other:
                    self.assertEqual(other.read(), b'other device', 'only the device named marker is written')

    def test_ok_without_a_header_writes_nothing(self):
        for shell in SHELLS:
            for kwargs in ({'device': False}, {'header': (MARKER_HEAD + '\n').encode()}):
                root = self.phone(**kwargs)
                status, output, out = self.run_marker(root, shell, 'ok')
                self.assertEqual((status, out['props']), (1, {'vendor.q20.marker.ok': 'failed'}), (shell, output))
                if kwargs.get('device', True):
                    self.assertEqual(out['device'][512:], bytes((1 << 20) - 512))

    def test_ok_later(self):
        for shell in SHELLS:
            root = self.phone()
            status, output, out = self.run_marker(root, shell, 'ok-later', {'sys.boot_completed': '1',
                                                                             'sys.system_server.start_count': '1'})
            self.assertEqual((status, out['slept']), (0, '60\n'), (shell, output))
            self.assertMarker(out['device'], 1, 'b2dok v1', 'ok')
            root = self.phone()
            status, output, out = self.run_marker(root, shell, 'ok-later', {'sys.boot_completed': '0'})
            self.assertEqual((status, out['props']), (0, {}), (shell, output))
            self.assertIn('not written (the boot did not hold for 60 s)', out['kmsg'])
            self.assertEqual(out['device'][512:], bytes((1 << 20) - 512))

    def test_next_bbos(self):
        for shell in SHELLS:
            root = self.phone()
            status, output, out = self.run_marker(root, shell, 'next-bbos', {'sys.q20.bb10next': '123456',
                                                                              'sys.boot_completed': '1'})
            self.assertEqual(status, 0, (shell, output))
            self.assertEqual(out['props'], {'vendor.q20.marker.ok': 'written', 'sys.q20.bb10next.result': '123456 ok'})
            self.assertMarker(out['device'], 1, 'b2dok v1', 'ok')
            self.assertMarker(out['device'], 2, 'b2dnext v1 bbos', 'next-bbos')
            self.assertEqual(out['device'][1536:], bytes((1 << 20) - 1536))
            # this start already has its started-fine marker: only the next-boot marker
            root = self.phone()
            status, output, out = self.run_marker(root, shell, 'next-bbos', {'sys.q20.bb10next': '7',
                                                                              'vendor.q20.marker.ok': 'written',
                                                                              'sys.boot_completed': '1'})
            self.assertEqual(out['props'], {'sys.q20.bb10next.result': '7 ok'}, (shell, output))
            self.assertEqual(self.sector(out['device'], 1), bytes(512))
            self.assertMarker(out['device'], 2, 'b2dnext v1 bbos', 'next-bbos')

    def test_next_bbos_without_the_device_answers_failed(self):
        for shell in SHELLS:
            for kwargs in ({'device': False}, {'header': b'x\n'}):
                root = self.phone(**kwargs)
                status, output, out = self.run_marker(root, shell, 'next-bbos', {'sys.q20.bb10next': '9x'})
                self.assertEqual((status, out['props']), (1, {'sys.q20.bb10next.result': '0 failed'}), (shell, output))

    def test_init_and_overlay(self):
        """init starts the three steps as the script expects them, and SystemUI's item has its key in the list."""
        blocks = rc_blocks(MARKER_RC_11)
        self.assertIn('exec u:r:su:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh marker check',
                      blocks['on post-fs'])
        for service, action, trigger in (
                ('q20-marker-ok', 'ok-later', 'on property:sys.boot_completed=1 && property:vendor.q20.marker=ready'),
                ('q20-marker-next', 'next-bbos', 'on property:sys.q20.bb10next=*')):
            self.assertEqual(blocks['service %s /system/bin/sh /vendor/bin/q20-boot.sh marker %s' % (service, action)],
                             ['disabled', 'oneshot', 'user root', 'group root', 'seclabel u:r:su:s0'])
            self.assertEqual(blocks[trigger], ['start ' + service])
        overlay = os.path.join(DEVICE_11, 'overlay-lineage', 'lineage-sdk', 'lineage', 'res', 'res', 'values',
                               'config.xml')
        with open(overlay, encoding='utf-8') as source:
            self.assertRegex(source.read(), r'(?s)<string-array name="config_restartActionsList">\s*'
                                            r'<item>restart</item>\s*<item>restart_bb10</item>\s*</string-array>')
        with open(os.path.join(ANDROID, 'lineage-18.1', 'series.txt'), encoding='utf-8') as source:
            self.assertIn('| frameworks_base-q20-restart-to-bb10.patch |', source.read())
        with open(os.path.join(ANDROID, 'patches', 'frameworks_base-q20-restart-to-bb10.patch'), encoding='utf-8') as patch:
            text = patch.read()
        for needed in ('static final String KEY = "restart_bb10";', '"vendor.q20.marker"', '"sys.q20.bb10next"',
                       '"sys.q20.bb10next.result"'):
            self.assertIn(needed, text)


class DataGrow(unittest.TestCase):
    """Fork, internal storage: "q20-boot.sh data-grow" of the Android 11 tree grows the ext4 file system of dm-2 to the
    device after the installer has made userdata.img bigger. With e2fsprogs on the computer a real ext4 image is
    grown and its contents checked; the other cases use stand-ins for e2fsck and resize2fs."""

    TOOLS = ('mke2fs', 'e2fsck', 'resize2fs', 'dumpe2fs', 'debugfs')

    def phone(self, fstab_dev='/dev/block/dm-2', real=False, e2fsck_rc=0, resize_rc=0, no_clock=False):
        root = scratch('grow-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        # the fstab names the device under the scratch folder, as the script's own paths are
        write(os.path.join(root, 'fstab.classic'), '/dev/block/dm-0 /system ext4 ro wait,first_stage_mount\n'
              '%s%s /data ext4 noatime latemount,wait,check,formattable\n' % (root, fstab_dev))
        os.makedirs(os.path.join(root, 'dev', 'block'))
        paths = {'> /dev/kmsg': '>> ' + root + '/kmsg', '/vendor/etc/fstab.classic': root + '/fstab.classic',
                 '/dev/block/': root + '/dev/block/', '/sys/block/': root + '/sys/block/'}
        if real:
            for name in ('e2fsck', 'resize2fs'):
                paths['/system/bin/%s' % name] = shutil.which(name)
            if no_clock:
                # e2fsck with a time before 2010 does not record the check (E2F_FLAG_TIME_INSANE): "Last checked"
                # stays what it was. The computer's clock is right, so the stand-in puts the old value back.
                tool(os.path.join(root, 'bin'), 'e2fsck', '%s "$@"\nrc=$?\nfor last; do :; done\n'
                     '%s -w -R "ssv lastcheck 20200101000000" "$last" > /dev/null 2>&1\nexit $rc\n'
                     % (shutil.which('e2fsck'), shutil.which('debugfs')))
                paths['/system/bin/e2fsck'] = os.path.join(root, 'bin', 'e2fsck')
        else:
            for name, rc in (('e2fsck', e2fsck_rc), ('resize2fs', resize_rc)):
                tool(os.path.join(root, 'bin'), name, 'echo "%s $*" >> %s/calls\nexit %d\n' % (name, root, rc))
                paths['/system/bin/%s' % name] = os.path.join(root, 'bin', name)
        local_copy(BOOT_SH_11, root, paths, os.path.join(root, 'q20-boot.sh'))
        return root

    def device(self, root, size, name='dm-2'):
        """The device's size, as /sys/block/<name>/size gives it in sectors."""
        write(os.path.join(root, 'sys', 'block', name, 'size'), '%d\n' % (size // 512))
        return os.path.join(root, 'dev', 'block', name)

    def run_grow(self, root, shell):
        for name in ('kmsg', 'calls'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'data-grow'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        out = {}
        for name in ('kmsg', 'calls'):
            try:
                with open(os.path.join(root, name)) as source:
                    out[name] = source.read()
            except OSError:
                out[name] = ''
        return done.returncode, done.stdout.decode('utf-8', 'replace'), out

    def ext4(self, path, blocks):
        """A made-up ext4 superblock of <blocks> blocks of 4096 bytes: enough for the script's reading of it."""
        data = bytearray(blocks * 4096 if blocks * 4096 < (1 << 20) else 1 << 20)
        struct_pack = __import__('struct').pack_into
        struct_pack('<I', data, 1028, blocks)
        struct_pack('<I', data, 1048, 2)
        struct_pack('<H', data, 1080, 0xef53)
        write(path, bytes(data))

    def test_real_ext4_is_grown_and_keeps_its_files(self):
        if not all(shutil.which(name) for name in self.TOOLS):
            self.skipTest('e2fsprogs (%s) not on this computer' % ', '.join(self.TOOLS))
        for shell in SHELLS:
            root = self.phone(real=True)
            image = self.device(root, 96 << 20)
            content = scratch('grow-content-%d' % len(os.listdir(W['work'])))
            write(os.path.join(content, 'kept.txt'), 'the user data of Android\n')
            subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext4', '-b', '4096', '-d', content, image, '16384'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.truncate(image, 96 << 20)
            status, output, out = self.run_grow(root, shell)
            self.assertEqual(status, 0, (shell, output, out['kmsg']))
            self.assertIn('q20-data-grow: %s: 24576 blocks on the device, 16384 in the file system' % image,
                          out['kmsg'], shell)
            self.assertIn('grown from 16384 to 24576 blocks', out['kmsg'], shell)
            info = subprocess.run(['dumpe2fs', '-h', image], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  check=True).stdout.decode()
            self.assertIn('Block count:              24576', info)
            kept = subprocess.run(['debugfs', '-R', 'cat /kept.txt', image], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, check=True).stdout
            self.assertEqual(kept, b'the user data of Android\n')
            self.assertEqual(subprocess.run(['e2fsck', '-f', '-n', image], stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL).returncode, 0, 'clean after the grow')
            status, output, out = self.run_grow(root, shell)
            self.assertEqual(status, 0, (shell, output))
            self.assertIn('the file system fills the device (24576 blocks of 4096 bytes): nothing to do', out['kmsg'])

    def test_real_ext4_is_grown_on_a_phone_without_a_clock(self):
        """The phone has no clock before the mount: the time starts at zero at every boot. e2fsck does not record
        a check made at such a time, so "Last checked" stays at the day the file system was made while every boot
        moves "Last mount time" on, and resize2fs then refuses the file system right after its check ("Please run
        'e2fsck -f' first"; a phone on 2026-12-11, where userdata stayed at its old size). The file system must
        grow all the same."""
        if not all(shutil.which(name) for name in self.TOOLS):
            self.skipTest('e2fsprogs (%s) not on this computer' % ', '.join(self.TOOLS))
        for shell in SHELLS:
            root = self.phone(real=True, no_clock=True)
            image = self.device(root, 96 << 20)
            content = scratch('grow-content-%d' % len(os.listdir(W['work'])))
            write(os.path.join(content, 'kept.txt'), 'the user data of Android\n')
            subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext4', '-b', '4096', '-d', content, image, '16384'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.truncate(image, 96 << 20)
            mounted = time.strftime('%Y%m%d%H%M%S', time.gmtime(time.time() - 60))
            subprocess.run(['debugfs', '-w', '-R', 'ssv mtime %s' % mounted, image], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # what the phone saw, on a copy: after that check, resize2fs without -f refuses the file system
            control = image + '.control'
            shutil.copyfile(image, control)
            check = subprocess.run([os.path.join(root, 'bin', 'e2fsck'), '-f', '-p', control],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertIn(check.returncode, (0, 1))
            refused = subprocess.run(['resize2fs', control], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertNotEqual(refused.returncode, 0, 'resize2fs was expected to ask for a check')
            os.remove(control)
            status, output, out = self.run_grow(root, shell)
            self.assertEqual(status, 0, (shell, output, out['kmsg']))
            self.assertIn('grown from 16384 to 24576 blocks', out['kmsg'], shell)
            kept = subprocess.run(['debugfs', '-R', 'cat /kept.txt', image], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, check=True).stdout
            self.assertEqual(kept, b'the user data of Android\n')
            self.assertEqual(subprocess.run(['e2fsck', '-f', '-n', image], stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL).returncode, 0, 'clean after the grow')

    def test_nothing_to_do(self):
        for shell in SHELLS:
            # the card: data-grow looks at a dm device only
            root = self.phone(fstab_dev='/dev/block/mmcblk0p4')
            self.assertEqual(self.run_grow(root, shell)[:1] + (self.run_grow(root, shell)[2]['kmsg'],), (0, ''))
            # sizes that match, a blank device, superblock values it does not know
            for blocks, size, said in ((16384, 64 << 20, 'fills the device'), (16384, (64 << 20) + 2048, 'fills'),
                                       (0, 96 << 20, 'holds no ext4 file system')):
                root = self.phone()
                path = self.device(root, size)
                if blocks:
                    self.ext4(path, blocks)
                else:
                    write(path, bytes(4096))
                status, output, out = self.run_grow(root, shell)
                self.assertEqual((status, out['calls']), (0, ''), (shell, output))
                self.assertIn(said, out['kmsg'], shell)
            root = self.phone()
            path = self.device(root, 96 << 20)
            self.ext4(path, 16384)
            with open(path, 'r+b') as device:
                device.seek(1048)
                device.write(b'\x07\x00\x00\x00')
            status, output, out = self.run_grow(root, shell)
            self.assertEqual((status, out['calls']), (0, ''), (shell, output))
            self.assertIn('superblock values not understood', out['kmsg'])

    def test_a_check_that_wants_a_person_grows_nothing(self):
        for shell in SHELLS:
            root = self.phone(e2fsck_rc=4)
            self.ext4(self.device(root, 96 << 20), 16384)
            status, output, out = self.run_grow(root, shell)
            self.assertEqual(status, 1, (shell, output))
            self.assertEqual(out['calls'], 'e2fsck -f -p %s/dev/block/dm-2\n' % root)
            self.assertIn('e2fsck -f -p ended with 4: not grown, the file system is left as it is', out['kmsg'])

    def test_a_failed_resize_is_checked_again(self):
        for shell in SHELLS:
            root = self.phone(resize_rc=1)
            self.ext4(self.device(root, 96 << 20), 16384)
            status, output, out = self.run_grow(root, shell)
            self.assertEqual(status, 1, (shell, output))
            dev = '%s/dev/block/dm-2' % root
            self.assertEqual(out['calls'], 'e2fsck -f -p %s\nresize2fs -f %s\ne2fsck -f -p %s\n' % (dev, dev, dev))
            self.assertIn('resize2fs ended with 1: checking the file system again, it stays at 16384 blocks', out['kmsg'])

    def test_init_runs_it_before_the_mount(self):
        blocks = rc_blocks(MARKER_RC_11)['on late-fs && property:vendor.q20.data=sd']
        self.assertEqual(blocks[:2], ['exec u:r:su:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh data-grow',
                                      'mount_all /vendor/etc/fstab.classic --late'])


class SuccessMarker(unittest.TestCase):
    """q20-boot.sh boot-ok-check and boot-ok: the answer to the boot chooser's attempt marker on the card's first
    partition. The partition is a folder here, /proc/mounts a file, setprop and sync stand-ins that record."""

    KEY = sha256(b'made-up marker key')
    NONCE = sha256(b'made-up nonce')
    FROM_CARD = '/dev/block/mmcblk0p3 /vendor ext4 ro,seclabel,relatime 0 0\n'

    def token(self, nonce=None, key=None, purpose='ok'):
        """bb10/boot-chooser/README.md, "Card markers": sha256("<K>:<purpose>:<nonce>")."""
        return sha256(('%s:%s:%s' % (key or self.KEY, purpose, nonce or self.NONCE)).encode())

    def phone(self, key='default', attempt='default', mounted='rw', from_card=True, name='B2DTRY.TXT'):
        root = scratch('marker-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        os.makedirs(os.path.join(root, 'card'))
        os.makedirs(os.path.join(root, 'data'))
        if key == 'default':
            key = self.KEY + '\n'
        if key is not None:
            write(os.path.join(root, 'data', 'marker.key'), key)
        if attempt == 'default':
            attempt = 'b2dtry v1 n=%s\n' % self.NONCE
        if attempt is not None:
            write(os.path.join(root, 'card', name), attempt)
        mounts = self.FROM_CARD if from_card else '/dev/block/mmcblk1p3 /vendor ext4 ro 0 0\n'
        if mounted:
            mounts += '%s/p1 %s/card vfat %s,nosuid,nodev,noexec,uid=0,gid=0,fmask=0177,dmask=0077 0 0\n' % (root, root, mounted)
        write(os.path.join(root, 'mounts'), mounts)
        tool(os.path.join(root, 'bin'), 'setprop', 'echo "$1=$2" >> %s/props\n' % root)
        tool(os.path.join(root, 'bin'), 'sync', 'echo sync >> %s/calls\n' % root)
        if not shutil.which('sha256sum'):
            tool(os.path.join(root, 'bin'), 'sha256sum', 'shasum -a 256 "$@"\n')
        local_copy(BOOT_SH, root, {
            '/data/vendor/q20-marker/marker.key': root + '/data/marker.key', '/mnt/vendor/q20-card': root + '/card',
            '/dev/block/mmcblk0p1': root + '/p1', '/proc/mounts': root + '/mounts',
            '> /dev/kmsg': '>> ' + root + '/kmsg'}, os.path.join(root, 'q20-boot.sh'))
        return root

    def read(self, root, name):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            return ''
        with open(path) as source:
            return source.read()

    def card(self, root):
        return dict((name, self.read(root, os.path.join('card', name))) for name in os.listdir(os.path.join(root, 'card')))

    def role(self, root, shell, role, trace=False):
        for name in ('props', 'kmsg', 'calls'):
            if os.path.exists(os.path.join(root, name)):
                os.remove(os.path.join(root, name))
        done = subprocess.run([shell] + (['-x'] if trace else []) + [os.path.join(root, 'q20-boot.sh'), role],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']))
        output = done.stdout.decode('utf-8', 'replace')
        where = '%s %s: %s' % (shell, role, output)
        self.assertEqual(done.returncode, 0, where)
        if not trace:
            self.assertEqual(output, '', where)
        states = [line.split('=', 1) for line in self.read(root, 'props').splitlines()]
        self.assertEqual([name for name, _ in states], ['vendor.q20.boot_ok'], where)
        kmsg = self.read(root, 'kmsg')
        self.assertEqual(len(kmsg.splitlines()), 0 if states[0][1] == 'mount' else 1, where)
        for secret in (self.KEY, self.token()):
            self.assertNotIn(secret, kmsg, where)
        return states[0][1], kmsg, output, where

    def refused(self, root, state, said, role='boot-ok'):
        """Every shell: that state, that kernel line, and the card as it was."""
        before = self.card(root)
        for shell in SHELLS:
            got, kmsg, _, where = self.role(root, shell, role)
            self.assertEqual(got, state, where)
            self.assertIn(said, kmsg, where)
            self.assertEqual(self.card(root), before, where)
            self.assertEqual(self.read(root, 'calls'), '', where)

    # ---- boot-ok-check

    def test_check_with_a_key_on_the_card(self):
        root = self.phone()
        for shell in SHELLS:
            got, _, _, where = self.role(root, shell, 'boot-ok-check')
            self.assertEqual(got, 'mount', where)
            self.assertEqual(sorted(self.card(root)), ['B2DTRY.TXT'], where)

    def test_check_without_a_usable_key(self):
        self.refused(self.phone(key=None), 'no-key', 'no usable marker key', 'boot-ok-check')
        for key in ('', self.KEY[:63] + '\n', self.KEY[:63] + 'g\n', self.KEY.upper() + '\n', self.KEY[:32] + '\n' + self.KEY[:32],
                    ' ' + self.KEY + '\n'):
            self.refused(self.phone(key=key), 'no-key', 'no usable marker key', 'boot-ok-check')
        root = self.phone(key=None)
        write(os.path.join(root, 'elsewhere'), self.KEY + '\n')
        os.symlink(os.path.join(root, 'elsewhere'), os.path.join(root, 'data', 'marker.key'))
        self.refused(root, 'no-key', 'no usable marker key', 'boot-ok-check')

    def test_check_when_android_does_not_run_from_the_card(self):
        self.refused(self.phone(from_card=False), 'no-card', "the card's first partition is left alone", 'boot-ok-check')

    # ---- boot-ok

    def test_answer(self):
        want = 'b2dok v1 n=%s t=%s\n' % (self.NONCE, self.token())
        for old in (None, 'b2dok v1 n=%s t=%s\n' % (sha256(b'older'), self.token(sha256(b'older')))):
            root = self.phone()
            for shell in SHELLS:
                if old:
                    write(os.path.join(root, 'card', 'B2DOK.TXT'), old)
                elif os.path.exists(os.path.join(root, 'card', 'B2DOK.TXT')):
                    os.remove(os.path.join(root, 'card', 'B2DOK.TXT'))
                got, kmsg, _, where = self.role(root, shell, 'boot-ok')
                self.assertEqual(got, 'written', where)
                self.assertEqual(self.card(root), {'B2DTRY.TXT': 'b2dtry v1 n=%s\n' % self.NONCE, 'B2DOK.TXT': want}, where)
                self.assertEqual(self.read(root, 'calls'), 'sync\n', where)
                self.assertIn('wrote B2DOK.TXT for the attempt %s...\n' % self.NONCE[:8], kmsg, where)
                self.assertNotIn(self.NONCE[:9], kmsg, where)

    def test_answer_to_a_lower_case_name_and_a_key_file_without_a_line_end(self):
        root = self.phone(key=self.KEY, name='b2dtry.txt')
        for shell in SHELLS:
            got, _, _, where = self.role(root, shell, 'boot-ok')
            self.assertEqual(got, 'written', where)
            self.assertEqual(self.read(root, 'card/B2DOK.TXT'), 'b2dok v1 n=%s t=%s\n' % (self.NONCE, self.token()), where)

    def test_the_key_is_not_in_the_trace_of_the_shell(self):
        # What a shell prints with -x is what it holds in variables and passes as arguments.
        root = self.phone()
        for shell in SHELLS:
            got, _, output, where = self.role(root, shell, 'boot-ok', trace=True)
            self.assertEqual(got, 'written', where)
            self.assertIn(self.NONCE, output, where)
            self.assertNotIn(self.KEY, output, where)

    def test_nothing_written_without_a_read_write_mount(self):
        self.refused(self.phone(mounted=None), 'not-mounted', 'is not mounted on')
        self.refused(self.phone(mounted='ro'), 'read-only', 'is mounted read-only')
        self.refused(self.phone(mounted='ro,rw'), 'read-only', 'is mounted read-only')

    def test_nothing_written_without_a_key_or_an_attempt(self):
        self.refused(self.phone(key=None), 'no-key', 'no usable marker key')
        self.refused(self.phone(attempt=None), 'no-attempt', 'no B2DTRY.TXT on the card')
        for attempt in ('', 'ok\n', 'b2dtry v1 n=%s\n' % self.NONCE[:63], 'b2dtry v1 n=%sa\n' % self.NONCE,
                        'b2dtry v1 n=%s\n' % self.NONCE.upper(), 'b2dtry v2 n=%s\n' % self.NONCE, 'b2dtry v1 n=%s x\n' % self.NONCE,
                        ' b2dtry v1 n=%s\n' % self.NONCE, 'b2dtry v1 n=%s\r\n' % self.NONCE, '\nb2dtry v1 n=%s\n' % self.NONCE,
                        'b2dtry v1 n=%s; echo x\n' % self.NONCE[:56], 'b2dtry v1 n=$(echo x)\n', 'x' * 5000):
            self.refused(self.phone(attempt=attempt), 'bad-attempt', 'B2DTRY.TXT is not a b2dtry v1 line with a nonce of 64 hex digits')

    @unittest.skipIf(os.geteuid() == 0, 'root writes to a read-only folder')
    def test_a_card_that_cannot_be_written(self):
        root = self.phone()
        os.chmod(os.path.join(root, 'card'), 0o555)
        try:
            for shell in SHELLS:
                got, kmsg, _, where = self.role(root, shell, 'boot-ok')
                self.assertEqual(got, 'failed', where)
                self.assertIn('could not write B2DOK.TXT', kmsg, where)
                self.assertEqual(sorted(self.card(root)), ['B2DTRY.TXT'], where)
        finally:
            os.chmod(os.path.join(root, 'card'), 0o755)

    # ---- the files around the helper

    def text(self, *parts):
        with open(os.path.join(DEVICE, *parts), encoding='utf-8') as source:
            return source.read()

    def test_init_script(self):
        helper = 'exec u:r:q20_marker:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh '
        blocks = rc_blocks(os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc'))
        self.assertIn(helper + 'boot-ok-check', blocks['on property:sys.boot_completed=1'])
        # p1 is mounted only on the helper's word, for root alone, under its own label, and unmounted right after.
        self.assertEqual(blocks['on property:vendor.q20.boot_ok=mount'], [
            'mount vfat /dev/block/mmcblk0p1 /mnt/vendor/q20-card nosuid nodev noexec '
            'uid=0,gid=0,fmask=0177,dmask=0077,context=u:object_r:q20_card_file:s0',
            helper + 'boot-ok',
            'umount /mnt/vendor/q20-card'])
        rc = self.text('rootdir', 'etc', 'init.classic.rc')
        self.assertEqual(len(re.findall(r'^\s*mount\s.*mmcblk0p1', rc, re.M)), 1)
        self.assertEqual(len(re.findall(r'q20-boot\.sh boot-ok\b', rc.replace('boot-ok-check', ''))), 2)  # one comment, one exec
        self.assertIn('mkdir /mnt/vendor/q20-card 0700 root root', blocks['on post-fs'])
        action = re.search(r'\non post-fs-data\n((?:(?: .*)?\n)*)', rc).group(1)
        self.assertIn('\n    mkdir /data/vendor/q20-marker 0700 root root\n', action)
        # No fstab names p1: nothing else mounts it.
        for name in ('fstab.classic', 'fstab.classic.plain', 'fstab.classic.ram'):
            self.assertFalse([line for line in self.text('rootdir', 'etc', name).splitlines()
                              if line.strip() and not line.startswith('#') and 'mmcblk0p1' in line], name)

    def test_the_helper_writes_one_file_and_opens_no_device(self):
        script = self.text('rootdir', 'bin', 'q20-boot.sh')
        start = script.index('\nboot-ok)\n')
        # up to the next action (the dev flavour's cpu-rate follows boot-ok)
        action = script[start:script.index('\ncpu-rate)\n', start)]
        code = '\n'.join(line for line in action.splitlines() if not line.strip().startswith('#'))
        # every redirection to a file: the kernel log (say), nothing, or the marker
        targets = set(re.findall(r'(?<![0-9&])>>?\s*(\S+)', code))
        self.assertEqual(targets, {'/dev/kmsg;', '"$mnt/B2DOK.TXT";'})
        self.assertEqual(set(re.findall(r'\brm -f (\S+)', code)), {'"$f";', '"$mnt/B2DOK.TXT"'})
        self.assertIn('for f in "$mnt/B2DOK.TXT" "$mnt/b2dok.txt"; do', code)
        for word in ('dd ', 'mount ', 'umount', 'mke2fs', '/dev/block/', 'Q20_DATA_DEV', 'mkdir', 'mv ', 'cp '):
            self.assertNotIn(word, code, word)
        # The only use of the device name is the comparison with /proc/mounts.
        self.assertEqual(code.count('Q20_CARD_DEV'), 3)
        self.assertEqual(len(re.findall(r'Q20_CARD_DEV', script)), 4)
        # The key file is only ever read by head.
        uses = [line.strip() for line in script.splitlines() if '$Q20_MARKER_KEY' in line and not line.strip().startswith('#')]
        self.assertEqual(len(uses), 4)
        for line in uses[1:]:
            self.assertIn('head -c 64 "$Q20_MARKER_KEY"', line)
        self.assertEqual(uses[0], '[ -f "$Q20_MARKER_KEY" ] && [ ! -L "$Q20_MARKER_KEY" ] || return 1')

    def test_policy_and_images(self):
        policy = dict((name, self.text('sepolicy', 'vendor', name))
                      for name in ('q20_boot.te', 'file.te', 'file_contexts', 'init.te', 'property_contexts'))
        self.assertIn('\nq20_boot_domain(q20_marker)\n', policy['q20_boot.te'])
        self.assertIn("userdebug_or_eng(`permissive $1;')", policy['q20_boot.te'])
        rules = [line for line in policy['q20_boot.te'].splitlines() if 'q20_marker' in line and not line.startswith('#')]
        self.assertEqual(rules, [
            'q20_boot_domain(q20_marker)',
            'allow q20_marker vendor_data_file:dir search;',
            'allow q20_marker q20_marker_data_file:dir search;',
            'allow q20_marker q20_marker_data_file:file r_file_perms;',
            'allow q20_marker proc_mounts:file r_file_perms;',
            'allow q20_marker mnt_vendor_file:dir search;',
            'allow q20_marker q20_card_file:dir rw_dir_perms;',
            'allow q20_marker q20_card_file:file create_file_perms;',
            'set_prop(q20_marker, q20_state_prop)'])
        # Nobody else is given the key or the mounted partition.
        for top, _, names in os.walk(DEVICE):
            for name in names:
                if name.endswith('.te') and name != 'file.te':
                    for line in self.text(os.path.relpath(os.path.join(top, name), DEVICE)).splitlines():
                        if ('q20_marker_data_file' in line or 'q20_card_file' in line) and not line.startswith('#'):
                            self.assertRegex(line, r'^allow (q20_marker q20_|init q20_card_file:filesystem )', name)
        self.assertIn('\ntype q20_marker_data_file, file_type, data_file_type;\n', policy['file.te'])
        self.assertIn('\ntype q20_card_file, file_type;\nallow q20_card_file self:filesystem associate;\n', policy['file.te'])
        self.assertRegex(policy['file_contexts'], r'\n/data/vendor/q20-marker\(/\.\*\)\?\s+u:object_r:q20_marker_data_file:s0\n')
        self.assertIn('\nallow init q20_card_file:filesystem { mount unmount relabelfrom relabelto };\n', policy['init.te'])
        self.assertRegex(policy['property_contexts'], r'\nvendor\.q20\.boot_ok\s+u:object_r:q20_state_prop:s0 exact string\n')
        # The key is in no image: nothing that is built or copied names its file.
        for top, _, names in os.walk(DEVICE):
            for name in names:
                if name.endswith(('.mk', '.bp', '.prop')):
                    self.assertNotIn('marker.key', self.text(os.path.relpath(os.path.join(top, name), DEVICE)), name)


class BluetoothAddress(unittest.TestCase):
    """bluetooth/q20-bt-addr.sh: the local address made once on this phone (rule B), the command-line one (rule A)."""

    def phone(self):
        root = scratch('bt-%s-%d' % (self.id().rsplit('.', 1)[-1], len(os.listdir(W['work']))))
        os.makedirs(os.path.join(root, 'data'))
        tool(os.path.join(root, 'bin'), 'getprop', 'sed -n "s/^$1=//p" %s/props 2>/dev/null\n' % root)
        tool(os.path.join(root, 'bin'), 'log', 'shift 4; echo "$*" >> %s/log\n' % root)
        local_copy(BT_ADDR_SH, root, {'/data/vendor/bluetooth': root + '/data',
                                      'PATH=/vendor/bin:/vendor/xbin': 'PATH=%s/bin:%s' % (root, os.environ['PATH'])},
                   os.path.join(root, 'q20-bt-addr.sh'))
        return root

    def run_script(self, root, shell, btmacaddr=None):
        write(os.path.join(root, 'props'), '' if btmacaddr is None else 'ro.boot.btmacaddr=%s\n' % btmacaddr)
        if os.path.exists(os.path.join(root, 'log')):
            os.remove(os.path.join(root, 'log'))
        done = subprocess.run([shell, os.path.join(root, 'q20-bt-addr.sh')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log = ''
        if os.path.exists(os.path.join(root, 'log')):
            with open(os.path.join(root, 'log')) as source:
                log = source.read()
        return done.returncode, done.stdout.decode('utf-8', 'replace'), log

    def address(self, root, name='bdaddr'):
        path = os.path.join(root, 'data', name)
        with open(path) as source:
            value = source.read()
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o440)
        self.assertRegex(value, r'\A[0-9a-f]{2}(:[0-9a-f]{2}){5}\n\Z')
        first = int(value[:2], 16)
        self.assertEqual(first & 3, 2, 'locally administered, individual')
        return value

    def test_local_address_made_once_and_kept(self):
        for shell in SHELLS:
            root = self.phone()
            status, output, log = self.run_script(root, shell)
            self.assertEqual((status, output), (0, ''), shell)
            made = self.address(root)
            self.assertEqual(self.address(root, 'bdaddr.local'), made, shell)
            self.assertEqual(log, 'locally administered address (new)\n', shell)
            self.assertNotIn(made.strip(), log)
            status, output, log = self.run_script(root, shell)
            self.assertEqual((status, log), (0, 'locally administered address (kept)\n'), shell)
            self.assertEqual(self.address(root), made, shell)

    def test_command_line_address(self):
        for shell in SHELLS:
            root = self.phone()
            self.run_script(root, shell)
            made = self.address(root)
            status, output, log = self.run_script(root, shell, made_up('02'))
            self.assertEqual((status, log), (0, 'androidboot.btmacaddr is set, the HAL reads it\n'), shell)
            self.assertFalse(os.path.exists(os.path.join(root, 'data', 'bdaddr')), shell)
            # A malformed one is ignored, and the local address comes back.
            for bad in (made_up('01'), made_up('02')[:-3], made_up('00', '00'), made_up('zz')):
                status, output, log = self.run_script(root, shell, bad)
                self.assertEqual(status, 0, (shell, bad))
                self.assertIn('androidboot.btmacaddr is malformed, ignored\n', log, (shell, bad))
                self.assertEqual(self.address(root), made, (shell, bad))

    def test_damaged_local_address_and_no_folder(self):
        for shell in SHELLS:
            root = self.phone()
            write(os.path.join(root, 'data', 'bdaddr.local'), made_up('01') + '\n')
            status, output, log = self.run_script(root, shell)
            self.assertEqual((status, log), (0, 'locally administered address (new)\n'), shell)
            self.assertNotEqual(self.address(root), made_up('01') + '\n')
            shutil.rmtree(os.path.join(root, 'data'))
            status, output, log = self.run_script(root, shell)
            self.assertEqual(status, 1, shell)
            self.assertIn('no %s/data' % root, log, shell)


class InstallDeviceTree(unittest.TestCase):
    """android/install-device-tree.sh --tree-only against a fake source tree: Q20_FIRMWARE_IN_IMAGE decides whether
    the Wi-Fi and Bluetooth files are staged."""

    def source_tree(self):
        root = scratch('lineage-%d' % len(os.listdir(W['work'])))
        os.makedirs(os.path.join(root, '.repo'))
        stale = write(os.path.join(root, 'vendor', 'blackberry', 'q20', 'proprietary-wifi', 'vendor', 'etc', 'wifi',
                                   'nvram_net.txt'), 'left from an earlier build\n')
        return root, stale

    def run_install(self, root, environment):
        bin_folder = os.path.join(root, 'bin')
        if not shutil.which('sha256sum'):
            tool(bin_folder, 'sha256sum', 'shasum -a 256 "$@"\n')
        environment = dict(environment, BB2DROID_WITHOUT_GPU_DRIVER='1', PATH=bin_folder + ':' + os.environ['PATH'])
        done = subprocess.run(['bash', os.path.join(ANDROID, 'install-device-tree.sh'), root, '--tree-only'],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, **environment))
        return done.returncode, done.stdout.decode('utf-8', 'replace')

    def test_without_the_switch_the_files_are_removed(self):
        root, stale = self.source_tree()
        status, output = self.run_install(root, {})
        self.assertEqual(status, 0, output)
        self.assertIn('not in the image (Q20_FIRMWARE_IN_IMAGE is not true)', output)
        self.assertFalse(os.path.exists(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(stale))))))
        self.assertTrue(os.path.isfile(os.path.join(root, 'device', 'blackberry', 'classic', 'wifi', 'q20-firmware.txt')))

    def test_hardware_test_app_sources(self):
        """Every install places the app's sources (nothing else of its folder) and removes a prebuilt second module."""
        root, _ = self.source_tree()
        prebuilt = write(os.path.join(root, 'vendor', 'blackberry', 'q20', 'hwtest', 'Android.bp'),
                         'android_app_import { name: "Q20HwTest" }\n')
        status, output = self.run_install(root, {})
        self.assertEqual(status, 0, output)
        app = os.path.join(root, 'device', 'blackberry', 'classic', flavour.HWTEST_APP_FOLDER)
        self.assertEqual(sorted(os.listdir(app)), sorted(flavour.HWTEST_APP_FILES))
        camera_app = os.path.join(root, 'device', 'blackberry', 'classic', flavour.CAMTEST_APP_FOLDER)
        self.assertEqual(sorted(os.listdir(camera_app)), sorted(flavour.HWTEST_APP_FILES))
        self.assertFalse(os.path.exists(os.path.dirname(prebuilt)))
        self.assertIn('removed the prebuilt copy', output)
        self.assertEqual(flavour.tree_state(flavour.installed_tree_entries(os.path.dirname(app))),
                         flavour.tree_state(flavour.repository_tree_entries(ROOT)))

    def test_with_the_switch_the_files_are_checked_and_staged(self):
        root, stale = self.source_tree()
        source = scratch('staged-%d' % len(os.listdir(W['work'])))
        with open(os.path.join(DEVICE, 'wifi', 'proprietary-files-wifi.txt'), encoding='utf-8') as listing:
            paths = [line.split('|')[0] for line in listing if '|' in line and not line.startswith('#')]
        for path in paths:
            write(os.path.join(source, path), 'not the real file\n')
        status, output = self.run_install(root, {'Q20_FIRMWARE_IN_IMAGE': 'true', 'BB2DROID_WIFI_BLOBS_SRC': source})
        self.assertEqual(status, 1, output)
        self.assertIn('sha256 mismatch', output)
        status, output = self.run_install(root, {'Q20_FIRMWARE_IN_IMAGE': 'true',
                                                 'BB2DROID_WIFI_BLOBS_SRC': os.path.join(source, 'absent')})
        self.assertEqual(status, 0, output)
        self.assertIn('Q20_FIRMWARE_IN_IMAGE=true but no Wi-Fi firmware folder', output)


class HardwareTestApp(unittest.TestCase):
    """tools/hwtest-app as the build takes it: in every image, an ordinary app, nothing written or logged."""

    def text(self, *path):
        with open(os.path.join(HWTEST_APP, *path), encoding='utf-8') as source:
            return source.read()

    def test_install_script_and_build_record_name_the_same_files(self):
        with open(os.path.join(ANDROID, 'install-device-tree.sh'), encoding='utf-8') as source:
            script = source.read()
        self.assertEqual(re.search(r'^HWTEST_FILES="([^"]*)"$', script, re.M).group(1).split(),
                         list(flavour.HWTEST_APP_FILES))
        self.assertEqual(re.search(r'^HWTEST_DIR=(\S+)$', script, re.M).group(1), flavour.HWTEST_APP_FOLDER)
        self.assertEqual(re.search(r'^CAMTEST_FILES="([^"]*)"$', script, re.M).group(1), '$HWTEST_FILES')
        self.assertEqual(re.search(r'^CAMTEST_DIR=(\S+)$', script, re.M).group(1), flavour.CAMTEST_APP_FOLDER)
        self.assertIn('CAMTEST_SRC="$REPO/tools/camera-test-app"\n', script)
        with open(os.path.join(ANDROID, 'build', 'run.sh'), encoding='utf-8') as source:
            run = source.read()
        self.assertIn('-v "$REPO/tools/hwtest-app":/bb2droid/tools/hwtest-app:ro\n', run)
        self.assertIn('-v "$REPO/tools/camera-test-app":/bb2droid/tools/camera-test-app:ro\n', run)
        # Fork: the LineageOS 18.1 runner mounts both apps too, or install-device-tree.sh stops.
        with open(os.path.join(ANDROID, 'lineage-18.1', 'run.sh'), encoding='utf-8') as source:
            run18 = source.read()
        self.assertIn('-v "$repo/tools/hwtest-app:/bb2droid/tools/hwtest-app:ro"', run18)
        self.assertIn('-v "$repo/tools/camera-test-app:/bb2droid/tools/camera-test-app:ro"', run18)

    def test_in_every_image(self):
        """device.mk adds the module outside any condition."""
        depth, found = 0, []
        with open(os.path.join(DEVICE, 'device.mk'), encoding='utf-8') as source:
            for line in source:
                word = line.split(None, 1)[0] if line.strip() else ''
                if word in ('ifeq', 'ifneq', 'ifdef', 'ifndef'):
                    depth += 1
                elif word == 'endif':
                    depth -= 1
                elif line.strip() in ('Q20HwTest', 'Q20CamTest'):
                    found.append((line.strip(), depth))
        self.assertEqual(found, [('Q20HwTest', 0), ('Q20CamTest', 0)])
        self.assertNotIn('Q20_WITH_HWTEST', json.dumps(flavour.load()))

    def test_module(self):
        bp = re.sub(r'//[^\n]*', '', self.text('Android.bp'))
        self.assertIn('android_app {', bp)
        self.assertIn('name: "Q20HwTest"', bp)
        self.assertIn('vendor: true', bp)
        # Signed with the build's default key; nothing that widens what the app may do.
        for word in ('certificate', 'privileged', 'platform_apis', 'presigned', 'android_app_import'):
            self.assertNotIn(word, bp)

    def test_manifest(self):
        import xml.etree.ElementTree as ElementTree
        ns = '{http://schemas.android.com/apk/res/android}'
        manifest = ElementTree.fromstring(self.text('AndroidManifest.xml'))
        self.assertEqual(manifest.get('package'), 'org.bb2droid.hwtest')
        self.assertIsNone(manifest.get(ns + 'sharedUserId'))
        self.assertEqual(sorted(element.get(ns + 'name') for element in manifest.iter('uses-permission')),
                         ['android.permission.ACCESS_NETWORK_STATE', 'android.permission.ACCESS_WIFI_STATE',
                          'android.permission.HIGH_SAMPLING_RATE_SENSORS', 'android.permission.RECORD_AUDIO',
                          'android.permission.VIBRATE'])
        application = manifest.find('application')
        self.assertEqual(application.get(ns + 'allowBackup'), 'false')
        self.assertEqual([child.tag for child in application], ['activity'])
        actions = [action.get(ns + 'name') for action in application.iter('action')]
        categories = [category.get(ns + 'name') for category in application.iter('category')]
        self.assertEqual((actions, categories), (['android.intent.action.MAIN'], ['android.intent.category.LAUNCHER']))

    def test_sources_write_and_log_nothing(self):
        found = []
        folder = os.path.join(HWTEST_APP, 'src')
        for top, _, names in os.walk(folder):
            for name in names:
                with open(os.path.join(top, name), encoding='utf-8') as source:
                    text = source.read()
                for word in ('android.util.Log', 'Log.', 'System.out', 'System.err', 'printStackTrace', 'FileOutputStream',
                             'FileWriter', 'openFileOutput', 'SharedPreferences', 'Runtime.getRuntime().exec',
                             'ProcessBuilder', 'getIntent', 'getSerial', 'ANDROID_ID', 'getMacAddress', 'getSSID',
                             'getBSSID', 'getIpAddress', 'Socket', 'putInt', 'putString'):
                    if word in text:
                        found.append((name, word))
        self.assertEqual(found, [])


class DeviceTree(unittest.TestCase):
    """The pieces of the firmware area, Bluetooth and the sensors that live in several files agree."""

    def text(self, *path):
        with open(os.path.join(DEVICE, *path), encoding='utf-8') as source:
            return source.read()

    def test_telephony_only_when_asked(self):
        # Upstream's 12L tree (this fork builds the Android 11 one, whose switch telephony/hosttest checks).
        # Telephony (rild and the QMI RIL) is off unless the environment says Q20_WITH_TELEPHONY=true, and the
        # standard flavour fixes it off: lineage_classic.mk, device.mk and BoardConfig.mk test the same switch,
        # and the RIL's files are reached only from inside those tests.
        data = flavour.load()
        self.assertEqual(data['flavours']['standard']['fixed_switches']['Q20_WITH_TELEPHONY'], 'false')
        self.assertNotIn('Q20_WITH_TELEPHONY', data['flavours']['dev']['fixed_switches'])
        product = self.text('lineage_classic.mk')
        self.assertIn('Q20_WITH_TELEPHONY ?= false\n', product)
        before = product.split('ifeq ($(Q20_WITH_TELEPHONY),true)')[0]
        self.assertFalse([l for l in before.splitlines() if 'telephony' in l and not l.startswith('#')
                          and 'Q20_WITH_TELEPHONY ?=' not in l])
        for name, line in (('device.mk', '$(call inherit-product, $(LOCAL_PATH)/modem/ril/telephony.mk)'),
                           ('BoardConfig.mk', 'include $(DEVICE_PATH)/modem/ril/BoardConfigRil.mk')):
            text = self.text(name)
            self.assertIn('ifeq ($(Q20_WITH_TELEPHONY),true)\n%s\nendif\n' % line, text)
            uses = [l for l in text.splitlines() if 'modem/ril' in l and not l.lstrip().startswith('#')]
            self.assertEqual(uses, [line], name)
        for name in os.listdir(DEVICE):
            if name.endswith('.mk') and name not in ('device.mk', 'BoardConfig.mk'):
                self.assertNotIn('modem/ril', self.text(name), name)

    def test_ril_sms_and_calls_dev_only(self):
        # The RIL's SMS and call control switches, config_sms_capable=true and config_voice_capable=true reach the dev
        # flavour only (and only with telephony, which the standard flavour fixes off); elsewhere all stay off.
        board = self.text('modem', 'ril', 'BoardConfigRil.mk')
        self.assertIn('ifeq ($(or $(BB2DROID_FLAVOUR),dev),dev)\nTARGET_VENDOR_PROP += $(DEVICE_PATH)/modem/ril/ril-dev.prop\n'
                      'endif\n', board)
        self.assertEqual(board.count('ril-dev.prop'), 2)                       # the comment and the guarded line
        dev = [l for l in self.text('modem', 'ril', 'ril-dev.prop').splitlines() if l and not l.startswith('#')]
        self.assertEqual(dev, ['ro.vendor.q20.ril.sms=on', 'ro.vendor.q20.ril.voice=on'])
        for name in ('ril.prop',):
            self.assertNotRegex(self.text('modem', 'ril', name), r'(?m)^ro\.vendor\.q20\.ril\.(sms|voice)=')
        for name in os.listdir(os.path.join(DEVICE, 'flavour')):
            self.assertNotIn('ro.vendor.q20.ril.', self.text('flavour', name))
        # Put first by device.mk itself (an inherited makefile's overlays would come after overlay/, which wins).
        product = self.text('device.mk')
        self.assertIn('ifeq ($(Q20_WITH_TELEPHONY),true)\nifeq ($(BB2DROID_FLAVOUR),dev)\n'
                      'DEVICE_PACKAGE_OVERLAYS := $(LOCAL_PATH)/overlay-telephony-dev $(DEVICE_PACKAGE_OVERLAYS)\n'
                      'endif\nendif\n', product)
        self.assertEqual(product.count('overlay-telephony-dev $('), 1)
        self.assertNotIn('DEVICE_PACKAGE_OVERLAYS', self.text('modem', 'ril', 'telephony.mk'))
        values = {}
        for top, _, names in os.walk(DEVICE):
            for name in names:
                if name.endswith('.xml'):
                    text = self.text(os.path.relpath(os.path.join(top, name), DEVICE))
                    for key, value in re.findall(r'<bool name="(config_(?:sms|voice)_capable)">(\w+)</bool>', text):
                        values[(os.path.relpath(os.path.join(top, name), DEVICE), key)] = value
        base, dev = ('overlay/frameworks/base/core/res/res/values/config.xml',
                     'overlay-telephony-dev/frameworks/base/core/res/res/values/config.xml')
        self.assertEqual(values, {(base, 'config_sms_capable'): 'false', (base, 'config_voice_capable'): 'false',
                                  (dev, 'config_sms_capable'): 'true', (dev, 'config_voice_capable'): 'true'})

    def test_tmpfs_path_everywhere(self):
        self.assertIn('FW_PATCHFILE_LOCATION = "%s/"' % TMPFS, self.text('bluetooth', 'vnd_classic.txt'))
        board = self.text('BoardConfig.mk')
        self.assertIn('WIFI_DRIVER_FW_PATH_STA := "%s/bcmdhd_sta.bin"' % TMPFS, board)
        self.assertIn('WIFI_DRIVER_FW_PATH_AP := "%s/bcmdhd_apsta.bin"' % TMPFS, board)
        self.assertIn('\tdst=%s\n' % TMPFS, self.text('rootdir', 'bin', 'q20-boot.sh'))
        self.assertIn('\tsrc=%s/nvram_net.txt\n' % TMPFS, self.text('rootdir', 'bin', 'q20-boot.sh'))
        block = rc_blocks(os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc'))['on post-fs']
        self.assertEqual(block[:4], [
            'mkdir %s 0755 root root' % TMPFS,
            'mount tmpfs tmpfs %s nosuid nodev noexec mode=0755,uid=0,gid=0,size=8m,context=u:object_r:q20_firmware_file:s0' % TMPFS,
            'exec u:r:q20_firmware:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh firmware-import',
            'mount tmpfs tmpfs %s remount nosuid nodev noexec ro' % TMPFS])

    def test_firmware_in_the_image_only_with_its_switch(self):
        device = self.text('device.mk')
        self.assertIn('Q20_FIRMWARE_IN_IMAGE ?= false\n', device)
        self.assertIn('$(LOCAL_PATH)/wifi/q20-firmware.txt:$(TARGET_COPY_OUT_VENDOR)/etc/q20-firmware.txt', device)
        # Every copy rule of a BB10 file sits inside "ifeq ($(Q20_FIRMWARE_IN_IMAGE),true)".
        depth, inside = [], 0
        for line in device.splitlines():
            if line.startswith('ifeq') or line.startswith('ifneq'):
                depth.append('Q20_FIRMWARE_IN_IMAGE),true)' in line)
            elif line.startswith('endif'):
                depth.pop()
            elif '$(Q20_WIFI_BLOBS)/vendor/' in line and ':$(TARGET_COPY_OUT_VENDOR)' in line:
                self.assertTrue(any(depth), line)
                inside += 1
        self.assertEqual(inside, 4)

    def test_gpu_microcode_from_the_firmware_area(self):
        """ueventd serves the tmpfs to the kernel; a225p5_pm4.fw reaches an image only with the switch, and the
        standard flavour refuses it."""
        ueventd = self.text('rootdir', 'etc', 'ueventd.classic.rc')
        self.assertEqual(re.findall(r'(?m)^firmware_directories .*$', ueventd), ['firmware_directories %s/' % TMPFS])
        graphics = self.text('gfx-sw.mk')
        depth, inside = [], 0
        for line in graphics.splitlines():
            if line.startswith('ifeq') or line.startswith('ifneq'):
                depth.append('Q20_FIRMWARE_IN_IMAGE),true)' in line)
            elif line.startswith('endif'):
                depth.pop()
            elif '.fw:$(TARGET_COPY_OUT_VENDOR)' in line:
                self.assertTrue(any(depth), line)
                self.assertIn('/etc/firmware/a225p5_pm4.fw:$(TARGET_COPY_OUT_VENDOR)/firmware/a225p5_pm4.fw', line)
                inside += 1
        self.assertEqual(inside, 1)
        data = flavour.load()
        path = '/vendor/firmware/a225p5_pm4.fw'
        self.assertIn(path, [entry['path'] for entry in data['flavours']['standard']['forbidden_files']])
        self.assertIn(path, [entry['path'] for entry in data['not_for_publication']])
        self.assertEqual(data['flavours']['standard']['fixed_switches']['Q20_FIRMWARE_IN_IMAGE'], 'false')

    def test_bluetooth_on_by_default_radio_off(self):
        for name in ('device.mk', 'BoardConfig.mk'):
            self.assertIn('Q20_WITH_BLUETOOTH ?= true\n', self.text(name), name)
        overlay = self.text('overlay', 'frameworks', 'base', 'packages', 'SettingsProvider', 'res', 'values', 'defaults.xml')
        self.assertIn('<bool name="def_bluetooth_on">false</bool>', overlay)
        sys.path.insert(0, os.path.join(ROOT, 'tools', 'release'))
        try:
            import assemble
        finally:
            sys.path.pop(0)
        self.assertIn('\n%s=1\n' % assemble.BLUETOOTH_PROPERTY, self.text('bluetooth', 'bluetooth.prop'))
        board = self.text('BoardConfig.mk')
        self.assertRegex(board, r'ifeq \(\$\(Q20_WITH_BLUETOOTH\),true\)\nBOARD_VENDOR_SEPOLICY_DIRS \+= '
                                r'\$\(DEVICE_PATH\)/bluetooth/sepolicy\nTARGET_VENDOR_PROP \+= \$\(DEVICE_PATH\)/bluetooth/bluetooth.prop')
        # Both boot configurations register the UART the HAL needs.
        for name in ('default.json', 'development.json'):
            with open(os.path.join(ROOT, 'devices', 'classic', 'boot', name), encoding='utf-8') as source:
                words = [word for word in json.load(source)['cmdline'].split() if word.startswith('q20_bt=')]
            self.assertEqual(words[-1:], ['q20_bt=on'], name)

    def test_userdata_encryption_is_opt_in(self):
        """fstab.classic offers encryption of /data and forces none; fstab.classic.plain is the same file without
        the flag; init.classic.rc lets "q20-boot.sh data-fstab" choose between them and never falls back to tmpfs
        on its own."""
        def lines(name):
            return [' '.join(line.split()) for line in self.text('rootdir', 'etc', name).splitlines()
                    if line.strip() and not line.startswith('# ') and line != '#']
        flagged, plain = lines('fstab.classic'), lines('fstab.classic.plain')
        data = [line for line in flagged if ' /data ' in line]
        self.assertEqual(data, [
            '/dev/block/mmcblk0p4 /data ext4 noatime,nosuid,nodev,barrier=1,data=ordered,noauto_da_alloc,'
            'errors=remount-ro latemount,wait,check,formattable,encryptable=footer',
            '#/dev/block/mmcblk0p4 /data f2fs rw,nosuid,nodev,noatime,inline_xattr '
            'latemount,wait,check,formattable,encryptable=footer'])
        self.assertEqual([line.replace(',encryptable=footer', '') for line in flagged], plain)
        for name in ('fstab.classic', 'fstab.classic.plain', 'fstab.classic.ram'):
            for line in lines(name):
                for word in ('forceencrypt', 'forcefdeorfbe', 'fileencryption', 'metadata_encryption', 'keydirectory'):
                    self.assertNotIn(word, line, name)
        self.assertNotIn('encrypt', ' '.join(plain + lines('fstab.classic.ram')))
        device = self.text('device.mk')
        for name in ('fstab.classic', 'fstab.classic.plain', 'fstab.classic.ram'):
            self.assertIn('$(LOCAL_PATH)/rootdir/etc/%s:$(TARGET_COPY_OUT_VENDOR)/etc/%s \\\n' % (name, name), device)
        # vold's defaults are kept: the kernel has neither Adiantum nor the sector-size option of dm-crypt.
        for top, _, names in os.walk(DEVICE):
            for name in names:
                if name.endswith(('.mk', '.prop', '.rc')):
                    text = self.text(os.path.relpath(os.path.join(top, name), DEVICE))
                    for word in ('ro.crypto.fde_algorithm', 'ro.crypto.fde_sector_size', 'ro.vold.forceencryption'):
                        self.assertNotIn(word, text, name)
        helper = 'exec u:r:q20_data:s0 root root -- /system/bin/sh /vendor/bin/q20-boot.sh '
        # after data-check, in both actions: the random seed, which is on /data (test_random_seed_helper_files)
        seed = 'exec u:r:q20_entropy:s0 root root -- /vendor/bin/q20-entropy load'
        blocks = rc_blocks(os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc'))
        self.assertEqual(blocks['on late-fs && property:vendor.q20.data=sd'], [
            helper + 'data-fstab',
            'mount_all /vendor/etc/${vendor.q20.data_fstab:-fstab.classic.plain} --late',
            helper + 'data-check',
            seed])
        self.assertEqual(blocks['on late-fs && property:vendor.q20.data=sd && property:vendor.q20.mkfs=nodiscard'],
                         [helper + 'data-prep'])
        order = list(blocks)
        self.assertLess(order.index('on late-fs && property:vendor.q20.data=sd && property:vendor.q20.mkfs=nodiscard'),
                        order.index('on late-fs && property:vendor.q20.data=sd'))
        self.assertEqual(blocks['on property:vold.decrypt=trigger_post_fs_data && '
                                'property:vendor.q20.data_state=encrypted-pending'], [helper + 'data-check', seed])
        # vold waits for this value once it has mounted a decrypted /data: the last command of the action.
        action = re.search(r'\non post-fs-data\n((?:(?: .*)?\n)*)', self.text('rootdir', 'etc', 'init.classic.rc')).group(1)
        commands = [line.strip() for line in action.splitlines() if line.strip() and not line.strip().startswith('#')]
        self.assertEqual(commands[-1], 'setprop vold.post_fs_data_done 1')
        self.assertEqual(commands[0], 'mkdir /data/vendor/wifi 0770 wifi wifi')
        self.assertEqual(blocks['on property:vendor.q20.data_state=ram-fallback-trigger'], ['trigger nonencrypted'])
        # The names the helper can set are the names of installed files.
        script = self.text('rootdir', 'bin', 'q20-boot.sh')
        self.assertEqual(sorted(set(re.findall(r'pick=(\S+)', script))), ['fstab.classic', 'fstab.classic.plain'])

    def test_sensor_features(self):
        device = self.text('device.mk')
        start = device.index('ifeq ($(Q20_WITH_SENSORS),true)')
        block = device[start:device.index('\nendif', start)]
        for feature in ('accelerometer', 'compass', 'gyroscope', 'light', 'proximity'):
            self.assertIn('frameworks/native/data/etc/android.hardware.sensor.%s.xml:$(TARGET_COPY_OUT_VENDOR)/etc/'
                          'permissions/android.hardware.sensor.%s.xml' % (feature, feature), block, feature)


def overlay_values(root):
    """{(resource type, name): [(file relative to root, text), ...]} of the values files under root."""
    import xml.etree.ElementTree as ElementTree
    found = {}
    for top, _, names in os.walk(root):
        if not os.path.basename(top).startswith('values'):
            continue
        for name in sorted(names):
            if not name.endswith('.xml'):
                continue
            path = os.path.join(top, name)
            for element in ElementTree.parse(path).getroot():
                kind = element.get('type') if element.tag == 'item' else element.tag
                found.setdefault((kind, element.get('name')), []).append(
                    (os.path.relpath(path, root), (element.text or '').strip()))
    return found


def series_lines(text):
    """The entries of a patch series: lists of the six fields, in order."""
    lines = []
    for line in text.split('\n'):
        if line.strip() and not line.lstrip().startswith('#'):
            lines.append([field.strip() for field in line.split('|')])
    return lines


class FillRate(unittest.TestCase):
    """What keeps full-screen layers and passes away from a GPU that composes everything itself: the overlay
    values, the renderer property of the GPU path and the two source patches, each in the place its reader has."""

    SYSTEMUI = os.path.join('overlay', 'frameworks', 'base', 'packages', 'SystemUI', 'res', 'values')
    FRAMEWORK = os.path.join('overlay', 'frameworks', 'base', 'core', 'res', 'res', 'values', 'config.xml')
    PATCHES = os.path.join(ANDROID, 'patches')
    # What makes SystemUI's ScreenDecorations create its two full-screen windows, besides the privacy dot
    # (ScreenDecorations.java hasRoundedCorners, shouldDrawCutout, DisplayCutout.java): none may be overlaid.
    DECORATION_NAMES = ('rounded_corner_radius', 'rounded_corner_radius_top', 'rounded_corner_radius_bottom',
                        'config_roundedCornerMultipleRadius', 'config_roundedCornerMultipleRadiusArray',
                        'config_roundedCornerRadiusArray', 'config_roundedCornerTopRadiusArray',
                        'config_roundedCornerBottomRadiusArray', 'config_fillMainBuiltInDisplayCutout',
                        'config_fillBuiltInDisplayCutoutArray', 'config_mainBuiltInDisplayCutout',
                        'config_displayCutoutPathArray')

    def text(self, *path):
        with open(os.path.join(DEVICE, *path), encoding='utf-8') as source:
            return source.read()

    def test_overlay_reader_finds_every_kind(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, 'a', 'res', 'values'))
            os.makedirs(os.path.join(root, 'a', 'res', 'xml'))
            write(os.path.join(root, 'a', 'res', 'values', 'x.xml'),
                  b'<resources><bool name="b">false</bool><dimen name="d"> 0dp </dimen>'
                  b'<item name="f" format="float" type="dimen">1</item></resources>')
            write(os.path.join(root, 'a', 'res', 'xml', 'y.xml'), b'<resources><bool name="no">true</bool></resources>')
            found = overlay_values(root)
        where = os.path.join('a', 'res', 'values', 'x.xml')
        self.assertEqual(found, {('bool', 'b'): [(where, 'false')], ('dimen', 'd'): [(where, '0dp')],
                                 ('dimen', 'f'): [(where, '1')]})

    def test_no_screen_decoration_windows(self):
        values = overlay_values(DEVICE)
        self.assertEqual(values.get(('bool', 'config_enablePrivacyDot')),
                         [(os.path.join(self.SYSTEMUI, 'config.xml'), 'false')])
        overlaid = sorted(name for _, name in values if name in self.DECORATION_NAMES)
        self.assertEqual(overlaid, [], 'a value that brings the ScreenDecorations windows back')
        # A SystemUI overlay reaches SystemUI only as a static overlay: the folder is among the package
        # overlays of every flavour, and SystemUI is not turned into a runtime overlay that might not load.
        device = self.text('device.mk')
        self.assertIn('DEVICE_PACKAGE_OVERLAYS += \\\n    $(LOCAL_PATH)/overlay \\\n', device)
        self.assertEqual(re.findall(r'^PRODUCT_ENFORCE_RRO_TARGETS\s*[:+]?=\s*(.*)$', device, re.M), ['framework-res'])

    def test_wallpaper_is_never_scaled(self):
        values = overlay_values(DEVICE)
        self.assertEqual(values.get(('dimen', 'config_wallpaperMaxScale')), [(self.FRAMEWORK, '1')])
        self.assertIn('<item name="config_wallpaperMaxScale" format="float" type="dimen">1</item>',
                      self.text(self.FRAMEWORK))

    def test_task_snapshots_are_written_once(self):
        # 0 is the value TaskSnapshotPersister takes as "no low-resolution copy"; the full-size scale is
        # left alone, so the recents screen still has a sharp picture.
        values = overlay_values(DEVICE)
        self.assertEqual(values.get(('dimen', 'config_lowResTaskSnapshotScale')), [(self.FRAMEWORK, '0')])
        self.assertIn('<item name="config_lowResTaskSnapshotScale" format="float" type="dimen">0</item>',
                      self.text(self.FRAMEWORK))
        self.assertNotIn(('dimen', 'config_highResTaskSnapshotScale'), values)
        # RGB 565 snapshots need a 16-bit render target from this phone's allocator: not shown to work.
        self.assertNotIn(('bool', 'config_use16BitTaskSnapshotPixelFormat'), values)

    def test_notification_panel_clip_is_a_rectangle(self):
        values = overlay_values(DEVICE)
        self.assertEqual(values.get(('dimen', 'notification_scrim_corner_radius')),
                         [(os.path.join(self.SYSTEMUI, 'dimens.xml'), '0dp')])
        # SystemUI divides by this one (NotificationShelf, NotificationRoundnessManager): never zero it.
        self.assertNotIn(('dimen', 'notification_corner_radius'), values)

    def test_whole_window_redraw_on_the_gpu_path_only(self):
        blocks = rc_blocks(os.path.join(DEVICE, 'rootdir', 'etc', 'init.classic.rc'))
        key = 'debug.hwui.use_partial_updates'
        setters = {header: [command for command in commands if command.split()[:2] == ['setprop', key]]
                   for header, commands in blocks.items()}
        setters = {header: commands for header, commands in setters.items() if commands}
        self.assertEqual(setters, {'on init && property:ro.boot.q20.gfx=adreno': ['setprop %s false' % key]})
        for name in sorted(os.listdir(DEVICE)):
            if name.endswith('.prop'):
                self.assertNotIn(key, [line.split('=')[0] for line in self.text(name).split('\n')
                                       if not line.startswith('#')], name)

    def test_source_patches(self):
        with open(os.path.join(self.PATCHES, 'series.txt'), encoding='utf-8') as source:
            lines = series_lines(source.read())
        self.assertTrue(all(len(line) == 6 for line in lines), 'a series line without six fields')
        position = {line[4]: index for index, line in enumerate(lines)}
        expected = {
            'frameworks_base-q20-opaque-shade-scrim.patch':
                ('frameworks/base', ['packages/SystemUI/src/com/android/systemui/statusbar/phone/ScrimController.java']),
            'frameworks_base-q20-window-library-paths.patch':
                ('frameworks/base', ['libs/WindowManager/Jetpack/androidx.window.extensions.xml',
                                     'libs/WindowManager/Jetpack/androidx.window.sidecar.xml']),
            'packages_apps_Trebuchet-q20-opaque-surface-without-blur.patch':
                ('packages/apps/Trebuchet', ['quickstep/src/com/android/launcher3/statehandlers/DepthController.java']),
        }
        for name, (project, files) in expected.items():
            with self.subTest(patch=name):
                self.assertIn(name, position)
                line = lines[position[name]]
                self.assertEqual(line[:4], ['recommended', project, 'patch', '(own)'])
                with open(os.path.join(self.PATCHES, name), encoding='utf-8') as source:
                    patch = source.read()
                # apply-patches.sh knows an applied patch by its subject.
                self.assertIn('\nSubject: [PATCH] %s\n' % line[5], patch)
                self.assertNotIn('Signed-off-by', patch)
                self.assertEqual(re.findall(r'^diff --git a/(\S+) b/\S+$', patch, re.M), files)
                self.assertEqual(re.findall(r'^\+\+\+ b/(\S+)$', patch, re.M), files)
        # The framework patch was made against the merged tree.
        merge = [index for index, line in enumerate(lines) if line[1] == 'frameworks/base' and line[2] == 'merge']
        self.assertEqual(len(merge), 1)
        self.assertGreater(position['frameworks_base-q20-opaque-shade-scrim.patch'], merge[0])

    def test_shade_switch_has_one_name(self):
        with open(os.path.join(self.PATCHES, 'frameworks_base-q20-opaque-shade-scrim.patch'), encoding='utf-8') as source:
            patch = source.read()
        read = re.findall(r'^\+.*SystemProperties\.getBoolean\("([^"]+)", (\w+)\)', patch, re.M)
        self.assertEqual(read, [('persist.sysui.opaque_shade_scrim', 'false')])
        product = [line for line in self.text('perf', 'product.prop').split('\n') if line.startswith(read[0][0] + '=')]
        self.assertEqual(product, ['persist.sysui.opaque_shade_scrim=true'])
        # The comment of the property names the patch that reads it.
        self.assertIn('android/patches/frameworks_base-q20-opaque-shade-scrim.patch', self.text('perf', 'product.prop'))



class FillRate11(unittest.TestCase):
    """Fork: upstream's performance settings of its 12L tree as the Android 11 tree has them, each where Android 11
    reads it (the Trebuchet patch and the privacy dot have no counterpart: Mora 10 is the home, and Android 11 has
    no dot)."""

    def text(self, *parts):
        with open(os.path.join(DEVICE_11, *parts), encoding='utf-8') as source:
            return source.read()

    def values(self, text, key):
        return [line.split('=', 1)[1] for line in text.split('\n') if line.startswith(key + '=')]

    def test_properties(self):
        system = self.text('system.prop')
        # Android 11 sets both to true in /system/etc/prop.default, which init loads before /system/build.prop.
        self.assertEqual(self.values(system, 'dalvik.vm.minidebuginfo'), ['false'])
        self.assertEqual(self.values(system, 'dalvik.vm.dex2oat-minidebuginfo'), ['false'])
        self.assertEqual(self.values(system, 'persist.sysui.opaque_shade_scrim'), ['true'])
        for name in ('vendor.prop', 'gfx-sw.prop', 'gfx-60hz.prop'):
            self.assertNotIn('minidebuginfo', self.text(name), name)
            self.assertNotIn('opaque_shade_scrim', self.text(name), name)

    def test_whole_window_redraw_on_the_gpu_path_only(self):
        blocks = rc_blocks(os.path.join(DEVICE_11, 'rootdir', 'etc', 'init.classic.rc'))
        found = [trigger for trigger, commands in blocks.items()
                 if any('debug.hwui.use_partial_updates' in command for command in commands)]
        self.assertEqual(found, ['on late-fs && property:vendor.q20.gfx=adreno'])
        self.assertIn('setprop debug.hwui.use_partial_updates false', blocks[found[0]])
        for name in ('system.prop', 'vendor.prop', 'gfx-sw.prop', 'gfx-60hz.prop'):
            self.assertNotIn('debug.hwui.use_partial_updates', self.values_file(name), name)

    def values_file(self, name):
        return '\n'.join(line for line in self.text(name).split('\n') if not line.startswith('#'))

    def test_framework_values(self):
        config = self.text('overlay', 'frameworks', 'base', 'core', 'res', 'res', 'values', 'config.xml')
        self.assertIn('<item name="config_wallpaperMaxScale" format="float" type="dimen">1</item>', config)
        self.assertIn('<item name="config_lowResTaskSnapshotScale" format="float" type="dimen">0</item>', config)
        self.assertNotIn('config_enablePrivacyDot', config)

    def test_ueventd_parallel_restorecon(self):
        lines = [line.strip() for line in self.text('rootdir', 'etc', 'ueventd.classic.rc').split('\n')
                 if line.strip() and not line.startswith('#')]
        self.assertEqual(lines.count('parallel_restorecon enabled'), 1)

    def test_speed_apps(self):
        text = re.sub(r'(?m)^#.*$', '', self.text('device.mk'))
        lists = re.findall(r'PRODUCT_DEXPREOPT_SPEED_APPS \+= \\\n((?:.*\\\n)*.*)\n', text)
        self.assertEqual(len(lists), 1)
        names = lists[0].replace('\\', '').split()
        self.assertEqual(names[:2], ['SystemUI', 'Mora10Launcher'])
        for name in ('Settings', 'LatinIME', 'Contacts', 'DeskClock', 'Jelly', 'Q20WebView'):
            self.assertIn(name, names)
        self.assertEqual(len(names), len(set(names)))

    def test_opaque_shade_patch(self):
        with open(os.path.join(ANDROID, 'lineage-18.1', 'series.txt'), encoding='utf-8') as source:
            series = [line.split('|') for line in source.read().split('\n') if line and not line.startswith('#')]
        names = [fields[4].strip() for fields in series]
        self.assertIn('frameworks_base-q20-opaque-shade-11.patch', names)
        self.assertGreater(names.index('frameworks_base-q20-opaque-shade-11.patch'),
                           names.index('frameworks_base-q20-black-shade.patch'))
        with open(os.path.join(ANDROID, 'patches', 'frameworks_base-q20-opaque-shade-11.patch'), encoding='utf-8') as source:
            patch = source.read()
        self.assertEqual(re.findall(r'^\+.*SystemProperties\.getBoolean\("([^"]+)", (\w+)\)', patch, re.M),
                         [('persist.sysui.opaque_shade_scrim', 'false')])
        # The window is marked opaque only behind the property, and only from the scrims' own verdict.
        self.assertIn('+        if (ScrimController.OPAQUE_SHADE_SCRIM) {\n'
                      '+            blurUtils.applyOpaque(blurRoot?.viewRootImpl ?: root.viewRootImpl, scrimsVisible)\n', patch)
        self.assertIn('OPAQUE_SHADE_SCRIM && mState == ScrimState.UNLOCKED && behindFraction > 0f', patch)


class DevHelpers11(unittest.TestCase):
    """Fork: upstream's split of the dev flavour's root helpers (0217f42) in the Android 11 tree. The services that
    only the dev flavour starts are defined in init.classic.dev.rc, which device.mk copies for dev alone; the boot
    helpers that both flavours run stay in init.classic.rc (this tree has no device policy, so they are in su too).
    "q20-boot.sh acm-guard" ends at once outside a dev image booted with the serial switch. Not run on a phone."""
    rc = os.path.join(DEVICE_11, 'rootdir', 'etc', 'init.classic.rc')
    usb_rc = os.path.join(DEVICE_11, 'rootdir', 'etc', 'init.classic.usb.rc')
    dev_rc = os.path.join(DEVICE_11, 'rootdir', 'etc', 'init.classic.dev.rc')
    HELPERS = ('q20-acm-shell', 'q20-acm-guard', 'q20-logkmsg', 'q20-gltest')

    def test_dev_only_services_are_in_the_dev_file(self):
        defined = {trigger.split()[1]: commands for trigger, commands in rc_blocks(self.dev_rc).items()
                   if trigger.startswith('service ')}
        self.assertEqual(sorted(defined), sorted(self.HELPERS))
        for service, commands in defined.items():
            self.assertIn(SU_LABEL, commands, service)
            self.assertIn('disabled', commands, service)
        # every action that starts one is in that file and asks for the dev flavour
        for path in (self.rc, self.usb_rc, self.dev_rc):
            for trigger, commands in rc_blocks(path).items():
                if trigger.startswith('on ') and [c for c in commands if c.split()[-1:] and
                                                  c.split()[0] in ('start', 'restart') and c.split()[-1] in self.HELPERS]:
                    self.assertEqual(path, self.dev_rc, trigger)
                    self.assertIn('property:ro.vendor.q20.flavour=dev', trigger)
        # the serial modes left the shared USB file whole: mode 0 there, modes 2 and 3 in the dev file
        for trigger, commands in rc_blocks(self.usb_rc).items():
            self.assertNotIn('configfs=2', trigger)
            self.assertNotIn('configfs=3', trigger)
            self.assertFalse([c for c in commands if c.startswith('setprop sys.usb.configfs')], trigger)
        dev_triggers = [trigger for trigger, _ in rc_sections(self.dev_rc) if trigger.startswith('on ')]
        self.assertIn('on init && property:ro.boot.q20.usb=acm && property:ro.vendor.q20.flavour=dev', dev_triggers)
        self.assertIn('on init && property:ro.boot.q20.usb=acm-first && property:ro.vendor.q20.flavour=dev',
                      dev_triggers)
        # on post-fs the watcher still comes before the logcat copy
        post_fs = [trigger for trigger in dev_triggers if trigger.startswith('on post-fs')]
        self.assertEqual(post_fs, ['on post-fs && property:ro.boot.q20.usb=acm && property:vendor.q20.acmguard=1'
                                   ' && property:ro.vendor.q20.flavour=dev',
                                   'on post-fs && property:ro.boot.q20.logkmsg=1 && property:ro.vendor.q20.flavour=dev'])

    def test_only_a_dev_image_gets_the_file(self):
        local, target = 'rootdir/etc/init.classic.dev.rc', '$(TARGET_COPY_OUT_VENDOR)/etc/init/hw/init.classic.dev.rc'
        standard, dev = copied_by_device_mk('standard', DEVICE_11), copied_by_device_mk('dev', DEVICE_11)
        self.assertNotIn(local, standard)
        self.assertNotIn(target, standard.values())
        self.assertEqual(dev.get(local), target)
        self.assertEqual({key: value for key, value in dev.items() if key in standard and standard[key] != value}, {})
        imports = [trigger.split()[1] for trigger, _ in rc_sections(self.rc) if trigger.startswith('import ')]
        self.assertEqual(imports, ['/vendor/etc/init/hw/init.classic.usb.rc', '/vendor/etc/init/hw/init.classic.dev.rc'])
        for other in (self.usb_rc, self.dev_rc):
            self.assertFalse([trigger for trigger, _ in rc_sections(other) if trigger.startswith('import ')], other)
        # no rc file a standard image gets names one of the services outside a comment
        self.assertIn('rootdir/etc/init.classic.rc', standard)
        self.assertIn('rootdir/etc/init.classic.usb.rc', standard)
        read = 0
        for local in sorted(standard):
            path = os.path.join(DEVICE_11, local)
            if not (local.endswith('.rc') and os.path.isfile(path)):
                continue
            read += 1
            with open(path, encoding='utf-8') as source:
                for line in source:
                    if not line.strip().startswith('#'):
                        self.assertFalse([name for name in self.HELPERS if re.search(r'\b%s\b' % name, line)],
                                         (local, line))
        self.assertGreater(read, 3)

    def run_guard(self, shell, mode, functions='adb', enable='0'):
        """acm-guard of the Android 11 script with stand-ins for getprop, sleep, the gadget and the kernel log.
        The stand-in for sleep ends the script with status 7, so a guard that starts polling returns 7."""
        root = tempfile.mkdtemp(prefix='q20-guard11-')
        self.addCleanup(shutil.rmtree, root)
        write(os.path.join(root, 'props'), ''.join('%s=%s\n' % item for item in mode.items()))
        write(os.path.join(root, 'gadget', 'functions'), functions + '\n')
        write(os.path.join(root, 'gadget', 'enable'), enable + '\n')
        for name, body in (('getprop', 'sed -n "s/^$1=//p" %s/props | head -n 1\n' % root),
                           ('sleep', 'echo "sleep $1" >> %s/journal\nkill -TERM $PPID\nexit 7\n' % root)):
            os.chmod(write(os.path.join(root, 'bin', name), '#!/bin/sh\n' + body), 0o755)
        with open(BOOT_SH_11, encoding='utf-8') as source:
            text = source.read()
        self.assertEqual(text.count('g=/sys/class/android_usb/android0\n'), 1)
        text = text.replace('g=/sys/class/android_usb/android0\n', 'g=%s/gadget\n' % root)
        text = text.replace('/dev/kmsg', root + '/kmsg')
        write(os.path.join(root, 'q20-boot.sh'), text)
        done = subprocess.run([shell, os.path.join(root, 'q20-boot.sh'), 'acm-guard'], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=dict(os.environ, PATH=root + '/bin:' + os.environ['PATH']),
                              timeout=30)
        def read(name):
            path = os.path.join(root, name)
            if not os.path.exists(path):
                return ''
            with open(path, encoding='utf-8') as source:
                return source.read()
        return done.returncode, read('kmsg').splitlines(), read('journal').splitlines(), \
            (read('gadget/functions').strip(), read('gadget/enable').strip())

    def test_guard_does_nothing_outside_the_dev_serial_mode(self):
        refused = ({}, {'ro.vendor.q20.flavour': 'standard', 'ro.boot.q20.usb': 'acm'},
                   {'ro.vendor.q20.flavour': 'dev'}, {'ro.boot.q20.usb': 'acm'},
                   {'ro.vendor.q20.flavour': 'dev', 'ro.boot.q20.usb': 'acm-first'},
                   {'ro.vendor.q20.flavour': 'developer', 'ro.boot.q20.usb': 'acm'})
        for shell in SHELLS:
            for mode in refused:
                status, kmsg, journal, gadget = self.run_guard(shell, mode)
                self.assertEqual((status, journal, gadget), (1, [], ('adb', '0')), (shell, mode))
                self.assertEqual(kmsg, ['q20-acm-guard: not a dev image booted with androidboot.q20.usb=acm, '
                                        'nothing done'], (shell, mode))
            # in the mode it is for, it starts polling as before
            status, kmsg, journal, gadget = self.run_guard(shell, {'ro.vendor.q20.flavour': 'dev',
                                                                   'ro.boot.q20.usb': 'acm'})
            self.assertEqual((kmsg, journal[:1]), ([], ['sleep 10']), shell)
        # the check is the first command of the action
        with open(BOOT_SH_11, encoding='utf-8') as source:
            body = re.search(r'\nacm-guard\)\n((?:\t.*\n)*?)\t;;\n', source.read()).group(1)
        commands = [line.strip() for line in body.splitlines() if not line.strip().startswith('#')]
        self.assertTrue(commands[0].startswith('if [ "$(getprop ro.vendor.q20.flavour)" != dev ]'), commands[0])


if __name__ == '__main__':
    unittest.main(verbosity=1)
