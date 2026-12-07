#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of tools/release/assemble.py with tiny made-up inputs. Run by run.sh.

Nothing here is a real build output and nothing runs on a phone. The inputs are a few kilobytes
each: ELF headers for the BB10 programs, a zip for the app package, a 4 KiB "zImage" that has
only the header words the bundle tools read, a kernel build record that names the patch series
of this repository, a small cpio ramdisk, and 64 KiB "ext4 images" that hold the ext4 magic
number and the lines of the SELinux policy file that name the platform signer.

The bundle is made by the real bb10/loader/make-boot-bundle.sh, which needs the payload template
(bb10/payload/out/payload.bin, from bb10/payload/build.sh). Without it the test stops with a
message and exit status 1.

No sleeps, no timeouts, nothing from the clock.
"""
import gzip
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
RELEASE = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(RELEASE))
sys.dont_write_bytecode = True
sys.path.insert(0, RELEASE)
import assemble  # noqa: E402  (puts installer/ on the path)
from lib import release as releaselib  # noqa: E402
from lib.transport import Refusal  # noqa: E402

PACKAGE_ID = 'testDev_bootchooserfixture0'
OWN_CERT = b'\x30\x82\x01\x00' + hashlib.shake_256(b'a certificate of our own').digest(256)
W = {}


def noise(label, size):
    return hashlib.shake_256(label.encode()).digest(size)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as target:
        target.write(data)
    return path


def with_record(path, data):
    write(path, data)
    write(path + '.sha256', ('%s  %s\n' % (hashlib.sha256(data).hexdigest(), os.path.basename(path))).encode())
    return path


def arm_elf(label):
    head = bytearray(52)
    head[:7] = b'\x7fELF\x01\x01\x01'
    struct.pack_into('<HHI', head, 16, 2, 40, 1)
    return bytes(head) + noise(label, 400)


def bar():
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as package:
        package.writestr(zipfile.ZipInfo('META-INF/MANIFEST.MF', (2000, 1, 1, 0, 0, 0)),
                         'Archive-Manifest-Version: 1.2\nPackage-Name: org.bb2droid.bootchooser\nPackage-Id: %s\n'
                         % PACKAGE_ID)
        package.writestr(zipfile.ZipInfo('native/boot-chooser', (2000, 1, 1, 0, 0, 0)), noise('app', 3000))
    return data.getvalue()


def zimage():
    """What kernel/msm8960/patch-crumb-addr.py and make-atags.py read of a zImage: the magic, the breadcrumb
    address block and the two constants of the trace window in the decompressor."""
    size, block, low, high = 0x1000, 0x220, 0xBFEFB000, 0xBFFF7000
    image = bytearray(noise('zImage', size))
    struct.pack_into('<5I', image, 0x24, 0x016F2818, 0, size, 0x42303251, block)
    for at in range(0x1A0, 0x220, 4):
        struct.pack_into('<I', image, at, 0xE1A00000)
    for index, value in enumerate((low & 0xFFFF, low >> 16, high & 0xFFFF, high >> 16)):
        struct.pack_into('<I', image, 0x1E4 + 4 * index,
                         (0xE3403000 if index % 2 else 0xE3003000) | ((value & 0xF000) << 4) | (value & 0xFFF))
    struct.pack_into('<4I', image, block, 0x50303251, 0xBFEFC000, 0xBFEFC000 ^ 0xFFFFFFFF, 0xBFEFC000)
    return bytes(image)


def kernel(folder, devmem=True, state=None, sha256=None, defconfig='q20_android_test_defconfig', more=()):
    image = zimage()
    write(os.path.join(folder, 'zImage'), image)
    write(os.path.join(folder, 'build-info.txt'), '\n'.join([
        'base_commit=%s' % assemble.pinned_base(ROOT), 'tree_state=%s' % (state or assemble.series_state(ROOT)),
        'phys_offset=0x90000000', 'kernelrelease=3.4.113-q20+', 'defconfig=%s' % defconfig, 'fragment=', 'gcc=4.9.3',
        'zImage_size=%d' % len(image), 'zImage_sha256=%s' % (sha256 or hashlib.sha256(image).hexdigest()),
        'sym__end=0xc0100000', 'zsym__end=0x00001400'] + list(more) + ['']).encode())
    write(os.path.join(folder, 'kernel.config'), '\n'.join([
        'CONFIG_PHYS_OFFSET=0x90000000', 'CONFIG_Q20_RAM_CONSOLE_PHYS=0xBFF3B000', 'CONFIG_Q20_RAM_CONSOLE_SIZE=0x40000',
        'CONFIG_Q20_BREADCRUMB=y', 'CONFIG_Q20_BREADCRUMB_PHYS=0xBFEFC000', 'CONFIG_Q20_TZ_WDT=y',
        'CONFIG_DEVMEM=y' if devmem else '# CONFIG_DEVMEM is not set',
        'CONFIG_INITRAMFS_SOURCE="%s"' % ('/src/initramfs.list' if devmem else ''),
        'CONFIG_EXTRA_FIRMWARE="%s"' % ('a225_pm4.fw a225_pfp.fw' if devmem else ''), '']).encode())
    return folder


def ramdisk(path, more=()):
    with open(os.path.join(ROOT, 'devices', 'classic', 'android', 'device', 'rootdir', 'etc', 'fstab.classic'), 'rb') as fstab:
        entries = [('debug_ramdisk', 0o040755, b''), ('dev', 0o040755, b''), ('fstab.classic', 0o100644, fstab.read()),
                   ('init', 0o100755, noise('init', 900)), ('proc', 0o040755, b''), ('sys', 0o040755, b'')]
    entries += [(name, 0o100644, b'') for name in more]
    archive = b''
    for number, (name, mode, body) in enumerate(entries + [('TRAILER!!!', 0, b'')]):
        encoded = name.encode() + b'\0'
        head = '070701' + ''.join('%08X' % value for value in (
            300 + number, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(encoded), 0))
        archive += head.encode() + encoded
        archive += bytes(-len(archive) % 4) + body
        archive += bytes(-len(archive) % 4)
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode='wb', mtime=0, filename='') as target:
        target.write(archive + bytes(-len(archive) % 512))
    return write(path, packed.getvalue())


def image(path, label, certificate=None, hwtest=False):
    data = bytearray(noise(label, 1 << 16))
    data[0x438:0x43A] = b'\x53\xef'
    text = b'\nro.build.type=userdebug\n'
    if certificate:
        text += b'<policy>\n    <signer signature="' + certificate.hex().encode() + \
                b'" >\n      <seinfo value="platform" />\n    </signer>\n</policy>\n'
    if hwtest:
        text += b'\0Q20HwTest\0'
    data[0x2000:0x2000 + len(text)] = text
    return write(path, bytes(data))


def setUpModule():
    if not os.path.isfile(os.path.join(ROOT, 'bb10', 'payload', 'out', 'payload.bin')):
        sys.exit('release host test: bb10/payload/out/payload.bin is missing; run bb10/payload/build.sh first')
    W['work'] = work = tempfile.mkdtemp(prefix='b2d-release-')
    inputs = os.path.join(work, 'in')
    for role in assemble.TOOLS:
        with_record(os.path.join(inputs, role), arm_elf(role))
    with_record(os.path.join(inputs, 'libslog2.so.1'), arm_elf('hook'))
    with_record(os.path.join(inputs, 'boot-chooser.bar'), bar())
    write(os.path.join(inputs, 'boot-chooser.sh'), b'#!/bin/sh\n# stand-in\nexit 0\n')
    write(os.path.join(inputs, 'start.sh'), b'#!/bin/sh\n# stand-in\nexit 0\n')
    write(os.path.join(inputs, 'settings.example'), b'default=android\nauto=0\narmed=0\npmem=bfefb000\npark=bff7b000\n')
    write(os.path.join(inputs, 'hwtest.apk'), noise('hwtest', 2000))
    kernel(os.path.join(inputs, 'kernel-test'))
    kernel(os.path.join(inputs, 'kernel-plain'), devmem=False, defconfig='q20_android_daily_defconfig')
    ramdisk(os.path.join(inputs, 'ramdisk.img'))
    ramdisk(os.path.join(inputs, 'ramdisk-debug.img'), more=('force_debuggable',))
    image(os.path.join(inputs, 'system.img'), 'system', certificate=OWN_CERT)
    image(os.path.join(inputs, 'system-nocert.img'), 'system')
    image(os.path.join(inputs, 'vendor.img'), 'vendor')
    image(os.path.join(inputs, 'vendor-hwtest.img'), 'vendor', hwtest=True)
    write(os.path.join(inputs, 'own.der'), OWN_CERT)
    write(os.path.join(inputs, 'other.der'), b'\x30\x82\x01\x00' + noise('another certificate', 256))
    W['in'] = inputs
    W['count'] = 0


def tearDownModule():
    shutil.rmtree(W['work'], ignore_errors=True)


def run(flavour, version='0.1.0-test', out=None, replace=None, more=(), environment=None, program=None):
    """Runs assemble.py. Returns (exit status, output, folder)."""
    inputs = W['in']
    W['count'] += 1
    out = out or os.path.join(W['work'], 'out-%d' % W['count'])
    values = {'kernel': 'kernel-test' if flavour == 'dev' else 'kernel-plain', 'ramdisk': 'ramdisk.img',
              'system': 'system.img', 'vendor': 'vendor.img'}
    roles = {'sha256-file': 'sha256-file', 'handoff-loader': 'handoff-loader', 'pmem-object': 'pmem-object',
             'tzwdt-state': 'tzwdt-state', 'physmem-read': 'physmem-read', 'boot-chooser.bar': 'boot-chooser.bar',
             'autostart-hook': 'libslog2.so.1', 'boot-chooser.sh': 'boot-chooser.sh', 'start.sh': 'start.sh',
             'settings.example': 'settings.example'}
    for key, value in (replace or {}).items():
        (values if key in values else roles)[key] = value
    arguments = [sys.executable, '-B'] + (program or [os.path.join(RELEASE, 'assemble.py')])
    arguments += ['--flavour', flavour, '--version', version, '--out', out,
                  '--work', os.path.join(W['work'], 'work-%d' % W['count'])]
    for key, value in values.items():
        arguments += ['--' + key, os.path.join(inputs, value)]
    for role, value in roles.items():
        arguments += ['--input', '%s=%s' % (role, os.path.join(inputs, value))]
    done = subprocess.run(arguments + list(more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, **(environment or {})))
    return done.returncode, done.stdout.decode('utf-8', 'replace'), out


def folder_bytes(folder):
    content = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), 'rb') as data:
            content[name] = data.read()
    return content


class Accepted(unittest.TestCase):
    def test_dev(self):
        status, output, out = run('dev')
        self.assertEqual(status, 0, output)
        chosen = releaselib.Release(out, 'dev')
        self.assertEqual(chosen.verify(lambda text: None), 13)
        self.assertEqual(chosen.cert, hashlib.sha256(OWN_CERT).hexdigest())
        self.assertEqual(chosen.assets['boot-chooser.bar']['package_id'], PACKAGE_ID)
        with self.assertRaises(Refusal):
            releaselib.Release(out, 'standard')
        info = folder_bytes(out)['release-info.txt'].decode()
        for line in ('usb_root_shell=1', 'ramdisk_debug=1', 'kernel_devmem=1', 'android_build_type=userdebug',
                     'platform_cert_is_aosp_test=0', 'source_date_epoch=not set'):
            self.assertIn(line + '\n', info)
        self.assertNotIn(W['work'], info)
        self.assertNotIn(W['work'].encode(), folder_bytes(out)['release.json'])
        self.assertIn('LICENSE.qcom', os.listdir(out))
        self.assertIn('open to anyone with a USB cable', output)

    def test_standard(self):
        status, output, out = run('standard', version='1.2.3')
        self.assertEqual(status, 0, output)
        self.assertEqual(releaselib.Release(out, 'standard').verify(lambda text: None), 13)
        with self.assertRaises(Refusal):
            releaselib.Release(out, 'dev')
        info = folder_bytes(out)['release-info.txt'].decode()
        for line in ('usb_root_shell=0', 'ramdisk_debug=0', 'kernel_devmem=0', 'hwtest_app_in_images=0'):
            self.assertIn(line + '\n', info)
        self.assertNotIn('LICENSE.qcom', os.listdir(out))

    def test_same_inputs_same_bytes(self):
        first = run('dev', environment={'SOURCE_DATE_EPOCH': '1700000000'})
        second = run('dev', environment={'SOURCE_DATE_EPOCH': '1700000000'})
        self.assertEqual((first[0], second[0]), (0, 0), first[1] + second[1])
        self.assertEqual(folder_bytes(first[2]), folder_bytes(second[2]))
        self.assertEqual({int(os.path.getmtime(os.path.join(first[2], name))) for name in os.listdir(first[2])},
                         {1700000000})
        third = run('dev', version='0.1.1-test')
        self.assertNotEqual(folder_bytes(first[2])['boot.bundle'], folder_bytes(third[2])['boot.bundle'])

    def test_packed_images_and_options(self):
        status, output, out = run('dev', more=['--xz', '--without-autostart-hook', '--input',
                                               'hwtest-app=' + os.path.join(W['in'], 'hwtest.apk'),
                                               '--platform-cert', os.path.join(W['in'], 'own.der')])
        self.assertEqual(status, 0, output)
        chosen = releaselib.Release(out, 'dev')
        self.assertEqual(chosen.verify(lambda text: None), 13)
        self.assertNotIn('autostart-hook', chosen.assets)
        self.assertIn('hwtest-app', chosen.assets)
        with open(os.path.join(W['in'], 'system.img'), 'rb') as source:
            raw = source.read()
        self.assertEqual(chosen.assets['system.img']['unpacked_sha256'], hashlib.sha256(raw).hexdigest())
        with open(chosen.image('system.img', os.path.join(W['work'], 'cache'), lambda text: None), 'rb') as unpacked:
            self.assertEqual(unpacked.read(), raw)

    def test_certificate_from_option_when_the_image_names_none(self):
        status, output, out = run('dev', replace={'system': 'system-nocert.img'},
                                  more=['--platform-cert', os.path.join(W['in'], 'own.der')])
        self.assertEqual(status, 0, output)
        self.assertEqual(releaselib.Release(out, 'dev').cert, hashlib.sha256(OWN_CERT).hexdigest())


class Refused(unittest.TestCase):
    def refused(self, why, flavour, **arguments):
        status, output, out = run(flavour, **arguments)
        self.assertEqual(status, 3, output)
        self.assertIn(why, output)
        self.assertFalse(os.path.lexists(out), 'a refused release left a folder')
        self.assertFalse(os.path.lexists(out + '.part'), 'a refused release left a partial folder')

    # ---- rules of the standard flavour
    def test_standard_development_boot_configuration(self):
        self.refused('androidboot.q20.usb=acm', 'standard',
                     more=['--boot-config', os.path.join(ROOT, 'devices', 'classic', 'boot', 'development.json')])

    def test_standard_debug_ramdisk(self):
        self.refused('debug ramdisk', 'standard', replace={'ramdisk': 'ramdisk-debug.img'})

    def test_standard_hardware_test_app_in_an_image(self):
        self.refused('contains the hardware test app', 'standard', replace={'vendor': 'vendor-hwtest.img'})

    def test_standard_hardware_test_app_as_a_file(self):
        self.refused('hardware test app', 'standard',
                     more=['--input', 'hwtest-app=' + os.path.join(W['in'], 'hwtest.apk')])

    def test_standard_test_kernel(self):
        self.refused('/dev/mem', 'standard', replace={'kernel': 'kernel-test'})

    def test_standard_public_test_certificate(self):
        # The public certificate itself is not in this repository: the rule is tried with the constant replaced.
        code = ('import sys; sys.argv[0] = "assemble.py"; sys.path.insert(0, %r); import assemble; '
                'assemble.AOSP_TEST_PLATFORM_CERT = %r; sys.exit(assemble.main())'
                % (RELEASE, hashlib.sha256(OWN_CERT).hexdigest()))
        self.refused('public AOSP test certificate', 'standard', program=['-c', code])

    # ---- rules of both flavours
    def test_missing_input(self):
        self.refused('is missing', 'dev', replace={'handoff-loader': 'no-such-file'})
        self.refused('is missing', 'dev', replace={'vendor': 'no-such-file'})
        self.refused('is missing', 'dev', replace={'kernel': 'no-such-folder'})

    def test_program_differs_from_its_record(self):
        changed = os.path.join(W['in'], 'changed', 'pmem-object')
        write(changed, arm_elf('pmem-object') + b'x')
        shutil.copyfile(os.path.join(W['in'], 'pmem-object.sha256'), changed + '.sha256')
        self.refused('differs from the record', 'dev', replace={'pmem-object': 'changed/pmem-object'})

    def test_program_built_for_the_computer(self):
        with_record(os.path.join(W['in'], 'host', 'sha256-file'), b'\xcf\xfa\xed\xfe' + noise('host', 300))
        self.refused('not a 32-bit little-endian ARM ELF', 'dev', replace={'sha256-file': 'host/sha256-file'})

    def test_kernel_of_another_series(self):
        kernel(os.path.join(W['in'], 'kernel-old'), state='patched-0123456789abcdef')
        self.refused('another patch series', 'dev', replace={'kernel': 'kernel-old'})

    def test_kernel_image_differs_from_its_record(self):
        kernel(os.path.join(W['in'], 'kernel-bad'), sha256='0' * 64)
        self.refused('not the one build-info.txt records', 'dev', replace={'kernel': 'kernel-bad'})

    def test_kernel_that_does_not_start_android(self):
        kernel(os.path.join(W['in'], 'kernel-min'), defconfig='q20_defconfig')
        self.refused('not one that starts Android', 'dev', replace={'kernel': 'kernel-min'})

    def test_kernel_with_another_builtin_init(self):
        kernel(os.path.join(W['in'], 'kernel-init'), more=['test_initramfs_init_sha256=' + '0' * 64])
        self.refused('built-in test ramdisk', 'dev', replace={'kernel': 'kernel-init'})
        status, output, out = run('dev', replace={'kernel': 'kernel-init'}, more=['--accept-stale-builtin-init'])
        self.assertEqual(status, 0, output)
        self.assertIn(b'kernel_builtin_ramdisk_differs_from_repository=/init\n', folder_bytes(out)['release-info.txt'])
        kernel(os.path.join(W['in'], 'kernel-busybox'), more=['test_initramfs_busybox_sha256=' + '0' * 64])
        self.refused('busybox', 'dev', replace={'kernel': 'kernel-busybox'}, more=['--accept-stale-builtin-init'])

    def test_armed_settings(self):
        write(os.path.join(W['in'], 'armed', 'settings.example'), b'armed=1\npmem=bfefb000\npark=bff7b000\n')
        self.refused('armed=0', 'dev', replace={'settings.example': 'armed/settings.example'})

    def test_app_package_of_something_else(self):
        with_record(os.path.join(W['in'], 'other', 'boot-chooser.bar'), noise('not a zip', 500))
        self.refused('not a BAR', 'dev', replace={'boot-chooser.bar': 'other/boot-chooser.bar'})

    def test_no_certificate(self):
        self.refused('--platform-cert', 'dev', replace={'system': 'system-nocert.img'})

    def test_certificate_that_disagrees_with_the_image(self):
        self.refused('is not the certificate', 'dev', more=['--platform-cert', os.path.join(W['in'], 'other.der')])

    def test_version_form(self):
        self.refused('does not have the form', 'dev', version='v1')

    def test_folder_exists(self):
        out = os.path.join(W['work'], 'exists')
        os.makedirs(out)
        status, output, _ = run('dev', out=out)
        self.assertEqual(status, 3, output)
        self.assertIn('exists already', output)
        self.assertEqual(os.listdir(out), [])

    def test_release_json_form(self):
        status, output, out = run('dev')
        self.assertEqual(status, 0, output)
        description = json.loads(folder_bytes(out)['release.json'])
        self.assertEqual(sorted(description), ['assets', 'device', 'platform_cert_sha256', 'release', 'schema'])
        self.assertEqual([asset['flavours'] for asset in description['assets']], [['dev']] * 13)
        for asset in description['assets']:
            data = folder_bytes(out)[asset['file']]
            self.assertEqual((asset['size'], asset['sha256']), (len(data), hashlib.sha256(data).hexdigest()))


if __name__ == '__main__':
    unittest.main(verbosity=1)
