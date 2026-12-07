#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Assembles a release folder for the installer (installer/bb2droid) from finished build outputs.

    tools/release/assemble.py --flavour dev|standard --version ID --out FOLDER \\
        --kernel DIR --ramdisk FILE --system FILE --vendor FILE \\
        [--boot-config JSON] [--input ROLE=PATH ...] [--without-autostart-hook] \\
        [--platform-cert FILE] [--xz] [--work FOLDER] [--accept-stale-builtin-init]

It builds no program and no image. It takes what the builds left, checks it, makes the two things
that exist only per release (the ramdisk for the boot bundle, and the boot bundle), and writes a
folder with every file the installer places plus the release.json that installer/lib/release.py
reads. The finished folder is read back with that module before it gets its name; a folder that
the installer would refuse is never left behind. Runs on the computer; nothing here contacts a
phone. Python 3.8 or later, standard library only; the bundle is made by
bb10/loader/make-boot-bundle.sh (sh, python3, shasum, cksum).

Inputs
  --kernel DIR       output folder of kernel/msm8960/build.sh: zImage, build-info.txt, kernel.config
  --ramdisk FILE     ramdisk.img of the Android build (not yet passed through mk-q20-ramdisk.py)
  --system FILE      system.img of the Android build (raw ext4, not sparse)
  --vendor FILE      vendor.img of the Android build (raw ext4, not sparse)
  --boot-config JSON boot configuration (default: devices/classic/boot/development.json for dev,
                     default.json for standard)
  --input ROLE=PATH  another file for one of the roles below (default in brackets, from the
                     repository this script is in)
        sha256-file       [bb10/boot-chooser/out/sha256-file]
        handoff-loader    [bb10/loader/out/handoff-loader]
        pmem-object       [bb10/preserved-memory/out/pmem-object]
        tzwdt-state       [bb10/tz-watchdog-state/out/tzwdt-state]
        physmem-read      [bb10/physmem-read/out/physmem-read]
        boot-chooser.bar  [bb10/boot-chooser-app/out/boot-chooser.bar]
        autostart-hook    [bb10/autostart-hook/out/libslog2.so.1]   (left out with --without-autostart-hook)
        boot-chooser.sh, start.sh, settings.example   [bb10/boot-chooser/<name>]
        hwtest-app        [none]   the hardware test app as a file; dev only
  --platform-cert FILE  the certificate (PEM or DER) the Android images are signed with. Without
                     it the certificate is read from the SELinux policy file in the system image
                     (the signer of seinfo "platform"); with it the two must agree.
  --xz               store system.img and vendor.img xz-compressed (slow; for publishing)
  --work FOLDER      intermediates (default tools/release/out/work/<version>-<flavour>)
  --accept-stale-builtin-init
                     dev only: take a kernel whose built-in test ramdisk was made from another
                     /init than kernel/msm8960/initramfs/test/init is now. That /init runs only
                     when a bundle carries no ramdisk; a release bundle always carries one, which
                     the kernel unpacks over it. The fact is recorded in release-info.txt.

Output: FOLDER (must not exist yet) with one file per role, release.json, release-info.txt (what
went in: hashes, kernel record, command line; no path of this computer) and, when the kernel has
the GPU microcode built in, LICENSE.qcom and NOTICE.qcom. One folder holds one flavour.

The same inputs give the same bytes. Nothing is taken from the clock. When SOURCE_DATE_EPOCH is
set, it is recorded in release-info.txt and becomes the modification time of every file. (With
--xz the bytes also depend on the liblzma of the Python that runs this.)

What is checked. Any failure refuses the whole release (exit status 3) and leaves no folder.

  both flavours
    - every input is there; each BB10 program, the app package and the payload template equal
      the .sha256 file their build wrote next to them; the BB10 programs are 32-bit ARM ELF files
    - the app package names org.bb2droid.bootchooser and a package id of the form the installer
      accepts
    - settings.example has armed=0 (a new installation starts in rehearsal mode) and names the
      two preserved-memory addresses the bundle is made for
    - the kernel: zImage equals zImage_sha256 of build-info.txt; build-info.txt names the pinned
      base commit and the hash of kernel/msm8960/patches as it is in this repository (so the
      image was built from this series); the configuration is one of the q20_android ones;
      where build-info.txt records the busybox and the /init of a built-in test ramdisk, they
      are the ones of this repository (see --accept-stale-builtin-init)
    - the ramdisk holds /init and /fstab.classic, and that file equals the one in the device tree
    - the finished bundle, read back: the kernel segment differs from the built zImage in at
      most the two breadcrumb address words, the command line carries the addresses of
      settings.example, the ramdisk segment is the ramdisk made here
    - the images: the platform certificate can be determined
    - the folder is accepted by installer/lib/release.py for its flavour
  standard only
    - the command line in the bundle has no androidboot.q20.usb= switch (the development boot
      configuration opens a root shell on the USB port)
    - the ramdisk in the bundle is not a debug ramdisk (no /force_debuggable, /adb_debug.prop,
      /userdebug_plat_sepolicy.cil)
    - no hardware test app: neither as a file nor inside system.img or vendor.img (the name of
      its module, Q20HwTest, does not occur in the image bytes; needs raw ext4 images)
    - the platform certificate is not the public AOSP test certificate
    - the kernel has no /dev/mem (CONFIG_DEVMEM), no built-in ramdisk (CONFIG_INITRAMFS_SOURCE)
      and was built without a configuration fragment
  not checked here (nothing to check it against yet): whether the Android images were built from
  this repository and with which switches, the build type (it is recorded when found), the other
  weakening switches of the command line, the licence of the GPU microcode inside the kernel.
"""
import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
import os
import re
import shutil
import ssl
import struct
import subprocess
import sys
import zipfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
from lib import release as releaselib  # noqa: E402
from lib.transport import Refusal  # noqa: E402

FLAVOURS = ('dev', 'standard')
TOOLS = ('sha256-file', 'handoff-loader', 'pmem-object', 'tzwdt-state', 'physmem-read')
DEFAULTS = {
    'sha256-file': 'bb10/boot-chooser/out/sha256-file',
    'handoff-loader': 'bb10/loader/out/handoff-loader',
    'pmem-object': 'bb10/preserved-memory/out/pmem-object',
    'tzwdt-state': 'bb10/tz-watchdog-state/out/tzwdt-state',
    'physmem-read': 'bb10/physmem-read/out/physmem-read',
    'boot-chooser.sh': 'bb10/boot-chooser/boot-chooser.sh',
    'start.sh': 'bb10/boot-chooser/start.sh',
    'settings.example': 'bb10/boot-chooser/settings.example',
    'boot-chooser.bar': 'bb10/boot-chooser-app/out/boot-chooser.bar',
    'autostart-hook': 'bb10/autostart-hook/out/libslog2.so.1',
    'hwtest-app': None,
}
# The name each role gets in the release folder.
NAMES = {'autostart-hook': 'libslog2.so.1', 'hwtest-app': 'hwtest.apk'}
BOOT_CONFIG = {'dev': 'development.json', 'standard': 'default.json'}
VERSION = re.compile(r'[0-9]{1,4}(\.[0-9]{1,4}){1,2}(-[a-z][a-z0-9]{0,11})?\Z')
PACKAGE_ID = re.compile(r'testDev_[A-Za-z0-9_]{1,40}\Z')
KERNEL_AT, ATAGS_AT = 0x92000000, 0x90000100
DEBUG_RAMDISK_FILES = ('force_debuggable', 'adb_debug.prop', 'userdebug_plat_sepolicy.cil')
HWTEST_MODULE = b'Q20HwTest'
# SHA-256 of the platform certificate in build/make/target/product/security of AOSP. Its private
# key is public, so images signed with it must not be released as the standard flavour.
AOSP_TEST_PLATFORM_CERT = 'c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8'
SIGNER = re.compile(rb'<signer signature="([0-9a-f]{200,8000})"\s*>\s*<seinfo value="platform"')
BUILD_TYPE = re.compile(rb'\nro\.build\.type=([a-z]{1,12})\n')
BLOCK = 1 << 24
OVERLAP = 1 << 15


class Refused(Exception):
    pass


def say(text):
    print(text)
    sys.stdout.flush()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read(path, what):
    if not os.path.isfile(path):
        raise Refused('%s is missing: %s' % (what, path))
    with open(path, 'rb') as data:
        return data.read()


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def key_values(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if '=' in line and not line.startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip().strip('"')
    return values


# ---------------------------------------------------------------- the small inputs

def recorded_sha256(path, data, what):
    """The file equals the <file>.sha256 its build wrote next to it."""
    record = read(path + '.sha256', 'the .sha256 record of %s' % what).split()
    if not record or record[0].decode('ascii', 'replace') != sha256_bytes(data):
        raise Refused('%s differs from the record next to it (%s.sha256): build it again' % (what, path))


def check_arm_elf(data, what):
    if len(data) < 52 or data[:4] != b'\x7fELF' or data[4] != 1 or data[5] != 1 \
            or struct.unpack_from('<H', data, 18)[0] != 40:
        raise Refused('%s is not a 32-bit little-endian ARM ELF file (a build for the computer?)' % what)


def check_settings(data):
    """armed=0, and the two addresses the bundle has to be made for."""
    values = key_values(data.decode('ascii', 'replace'))
    if values.get('armed') != '0':
        raise Refused('settings.example does not have armed=0: a new installation must start in rehearsal mode')
    addresses = []
    for key in ('pmem', 'park'):
        value = values.get(key, '')
        if not re.match(r'[0-9a-f]{8}\Z', value):
            raise Refused('settings.example has no %s=<8 hex digits>' % key)
        addresses.append(int(value, 16))
    return addresses


def check_bar(data):
    """(dname, package id) from the manifest of the app package."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            manifest = package.read('META-INF/MANIFEST.MF').decode('utf-8', 'replace')
    except (zipfile.BadZipFile, KeyError):
        raise Refused('the app package is not a BAR (a zip with META-INF/MANIFEST.MF)')
    fields = {}
    for line in manifest.splitlines():
        if ': ' in line:
            key, value = line.split(': ', 1)
            fields.setdefault(key, value.strip())
    name, package_id = fields.get('Package-Name'), fields.get('Package-Id', '')
    if name != 'org.bb2droid.bootchooser' or not PACKAGE_ID.match(package_id):
        raise Refused('the app package is not org.bb2droid.bootchooser with a testDev_ package id')
    return name + '.' + package_id, package_id


# ---------------------------------------------------------------- kernel

def series_state(root):
    """The tree_state value kernel/msm8960/container-build.sh records for the series in this repository."""
    folder = os.path.join(root, 'kernel', 'msm8960', 'patches')
    names = sorted(name for name in (os.listdir(folder) if os.path.isdir(folder) else []) if name.endswith('.patch'))
    if not names:
        raise Refused('no patch series in %s' % folder)
    digest = hashlib.sha256()
    for name in names:
        with open(os.path.join(folder, name), 'rb') as patch:
            digest.update(patch.read())
    return 'patched-' + digest.hexdigest()[:16]


def pinned_base(root):
    text = read(os.path.join(root, 'kernel', 'msm8960', 'build.sh'), 'kernel/msm8960/build.sh').decode('utf-8', 'replace')
    found = re.search(r'KERNEL_COMMIT=\$\{KERNEL_COMMIT:-([0-9a-f]{40})\}', text)
    if not found:
        raise Refused('kernel/msm8960/build.sh does not name the pinned base commit in the expected form')
    return found.group(1)


def builtin_ramdisk_differences(info, root):
    """Which recorded parts of a built-in test ramdisk are not the ones of this repository."""
    folder = os.path.join(root, 'kernel', 'msm8960', 'initramfs', 'test')
    differences = []
    if 'test_initramfs_init_sha256' in info and \
            info['test_initramfs_init_sha256'] != sha256_bytes(read(os.path.join(folder, 'init'), 'initramfs/test/init')):
        differences.append('/init')
    if 'test_initramfs_busybox_sha256' in info:
        pins = key_values(read(os.path.join(folder, 'busybox.source'), 'initramfs/test/busybox.source').decode())
        if info['test_initramfs_busybox_sha256'] != pins.get('BUSYBOX_BIN_SHA256'):
            differences.append('busybox')
    return differences


def check_kernel(folder, flavour, root, accept_stale_init=False):
    zimage = read(os.path.join(folder, 'zImage'), 'the kernel image')
    info = key_values(read(os.path.join(folder, 'build-info.txt'), 'the kernel build record').decode('utf-8', 'replace'))
    config = key_values(read(os.path.join(folder, 'kernel.config'), 'the kernel configuration').decode('utf-8', 'replace'))
    if info.get('zImage_sha256') != sha256_bytes(zimage):
        raise Refused('zImage in %s is not the one build-info.txt records' % folder)
    if info.get('base_commit') != pinned_base(root):
        raise Refused('the kernel was built from another base commit than kernel/msm8960/build.sh pins')
    state = series_state(root)
    if info.get('tree_state') != state:
        raise Refused('the kernel was built from another patch series (build-info.txt says %s, kernel/msm8960/patches '
                      'gives %s): build it again' % (info.get('tree_state'), state))
    defconfig = info.get('defconfig', '')
    if not defconfig.startswith('q20_android'):
        raise Refused('the kernel configuration %s is not one that starts Android' % (defconfig or '(none)'))
    facts = {
        'defconfig': defconfig,
        'fragment': info.get('fragment', ''),
        'devmem': config.get('CONFIG_DEVMEM') == 'y',
        'initramfs': config.get('CONFIG_INITRAMFS_SOURCE', ''),
        'firmware': config.get('CONFIG_EXTRA_FIRMWARE', ''),
        'info': info,
        'builtin_differs': builtin_ramdisk_differences(info, root),
        'sha256': sha256_bytes(zimage),
        'zimage': zimage,
    }
    if facts['builtin_differs'] and not (accept_stale_init and flavour == 'dev' and facts['builtin_differs'] == ['/init']):
        raise Refused('the built-in test ramdisk of the kernel was made from another %s than this repository has: build '
                      'the kernel again (a dev release may take it with --accept-stale-builtin-init when only /init '
                      'differs)' % ' and '.join(facts['builtin_differs']))
    if flavour == 'standard':
        if facts['devmem']:
            raise Refused('standard: the kernel has /dev/mem (CONFIG_DEVMEM=y)')
        if facts['initramfs']:
            raise Refused('standard: the kernel has a built-in ramdisk (CONFIG_INITRAMFS_SOURCE), whose /init opens '
                          'a root shell on the USB port when no Android ramdisk arrives')
        if facts['fragment']:
            raise Refused('standard: the kernel was built with a configuration fragment (%s)' % facts['fragment'])
    return facts


# ---------------------------------------------------------------- ramdisk and bundle

def cpio_names(packed):
    """Names in a gzip-compressed newc cpio archive."""
    try:
        data = gzip.decompress(packed)
    except (OSError, EOFError):
        raise Refused('the ramdisk is not a gzip file')
    names, at = [], 0
    while at + 110 <= len(data):
        if data[at:at + 6] != b'070701':
            raise Refused('the ramdisk is not a newc cpio archive')
        fields = [int(data[at + 6 + 8 * index:at + 14 + 8 * index], 16) for index in range(13)]
        size, name_size = fields[6], fields[11]
        name = data[at + 110:at + 110 + name_size - 1].decode('utf-8', 'replace')
        if name == 'TRAILER!!!':
            return names
        names.append(name)
        at = (at + 110 + name_size + 3) & ~3
        at = (at + size + 3) & ~3
    raise Refused('the ramdisk archive has no end record')


def run(arguments, log, what, environment=None):
    done = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment)
    text = done.stdout.decode('utf-8', 'replace')
    with open(log, 'w', encoding='utf-8') as record:
        record.write(text)
    if done.returncode != 0:
        raise Refused('%s failed (exit status %d). Its output is in %s; the last lines:\n  %s'
                      % (what, done.returncode, log, '\n  '.join(text.splitlines()[-6:])))
    return text


def make_ramdisk(source, flavour, work, root):
    target = os.path.join(work, 'ramdisk.img')
    arguments = [sys.executable, '-I', os.path.join(root, 'android', 'ramdisk', 'mk-q20-ramdisk.py'), source,
                 '-o', target, '--expect-fstab',
                 os.path.join(root, 'devices', 'classic', 'android', 'device', 'rootdir', 'etc', 'fstab.classic')]
    if flavour == 'standard':
        arguments.append('--no-debug')
    run(arguments, os.path.join(work, 'mk-q20-ramdisk.txt'), 'mk-q20-ramdisk.py')
    return target


def run_id(version, flavour):
    """A fixed, non-zero run id per release, so that the bundle does not depend on the clock."""
    return int(sha256_bytes(('bb2droid release %s %s' % (version, flavour)).encode())[:8], 16) | 1


def make_bundle(kernel, boot_config, ramdisk, pmem, park, identity, work, root):
    environment = dict(os.environ, BB2DROID_BUNDLE_KERNEL=kernel, BB2DROID_BUNDLE_CONFIG=boot_config,
                       BB2DROID_BUNDLE_WORK=os.path.join(work, 'bundle'), BB2DROID_BUNDLE_RAMDISK=ramdisk,
                       BB2DROID_BUNDLE_PARK='0x%08x' % park)
    environment.pop('BB2DROID_BUNDLE_RAMDISK_ADDR', None)
    run(['sh', os.path.join(root, 'bb10', 'loader', 'make-boot-bundle.sh'), '0x%08x' % pmem, '0x%08x' % identity],
        os.path.join(work, 'make-boot-bundle.txt'), 'make-boot-bundle.sh', environment)
    return os.path.join(work, 'bundle', 'boot.bundle')


def check_bundle(data, kernel, ramdisk, pmem, park, flavour, root):
    """Read the finished bundle back, the way the loader will, and apply the rules to what is in it."""
    pack = load_module(os.path.join(root, 'bb10', 'loader', 'pack-bundle.py'), 'pack_bundle')
    try:
        blob, table = pack.header(data)
    except pack.Refused as problem:
        raise Refused('the bundle is damaged: %s' % problem)
    segments, at = {}, len(blob)
    for address, length, total in table:
        body = data[at:at + length]
        if len(body) != length or pack.seg_sum(body) != total:
            raise Refused('the bundle is damaged: the segment for 0x%08x' % address)
        segments[address] = body
        at += (length + 3) & ~3
    if at != len(data):
        raise Refused('the bundle has bytes after its last segment')
    zimage = segments.get(KERNEL_AT)
    if zimage is None or len(zimage) != len(kernel['zimage']) \
            or sum(1 for a, b in zip(zimage, kernel['zimage']) if a != b) > 8:
        raise Refused('the kernel in the bundle is not the built zImage (apart from the two breadcrumb address words)')
    error, command_line, initrd = pack.atags_walk(segments.get(ATAGS_AT, b''))
    if error or command_line is None:
        raise Refused('the boot parameters in the bundle cannot be read: %s' % (error or 'no command line'))
    words = command_line.split()
    for word in ('q20_park=0x%08x' % park, 'q20_ramcon=0x40000@0x%08X' % (pmem + 0x40000)):
        if word.lower() not in [other.lower() for other in words]:
            raise Refused('the command line in the bundle lacks %s (the addresses of settings.example)' % word)
    if initrd is None or segments.get(initrd[0]) != ramdisk or initrd[1] != len(ramdisk):
        raise Refused('the ramdisk in the bundle is not the one made for this release')
    names = cpio_names(ramdisk)
    debug = sorted(name for name in names if name in DEBUG_RAMDISK_FILES)
    usb = sorted(word for word in words if word.startswith('androidboot.q20.usb='))
    if flavour == 'standard':
        if usb:
            raise Refused('standard: the command line has %s (the development boot configuration: a root shell on '
                          'the USB port without authentication)' % usb[0])
        if debug:
            raise Refused('standard: the ramdisk is a debug ramdisk (/%s)' % debug[0])
    return {'command_line': command_line, 'usb_shell': bool(usb), 'debug_ramdisk': bool(debug)}


# ---------------------------------------------------------------- images

def certificate_sha256(path):
    data = read(path, 'the platform certificate')
    if data.lstrip().startswith(b'-----BEGIN'):
        try:
            data = ssl.PEM_cert_to_DER_cert(data.decode('ascii').strip())
        except (ValueError, UnicodeDecodeError):
            raise Refused('%s is not a PEM certificate' % path)
    if data[:2] != b'\x30\x82':
        raise Refused('%s is neither a PEM nor a DER certificate' % path)
    return sha256_bytes(data)


def place_image(source, target, packed):
    """Put an image into the folder and look through its bytes once.

    Returns the asset fields and what was seen: ext4 or not, the hardware test app's module name,
    the platform signer(s) of the SELinux policy file, ro.build.type values."""
    if not os.path.isfile(source):
        raise Refused('the image is missing: %s' % source)
    seen = {'ext4': False, 'hwtest': False, 'signers': set(), 'build_types': set()}
    digest, size, tail = hashlib.sha256(), 0, b''
    packer = lzma.LZMACompressor(format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, preset=6) if packed else None
    packed_digest, packed_size = hashlib.sha256(), 0
    if not packed:
        clone(source, target)
    with open(source, 'rb') as image, open(target if packed else os.devnull, 'wb') as out:
        while True:
            block = image.read(BLOCK)
            if not block:
                break
            if size == 0:
                seen['ext4'] = block[0x438:0x43A] == b'\x53\xef'
            digest.update(block)
            size += len(block)
            window = tail + block
            seen['hwtest'] = seen['hwtest'] or HWTEST_MODULE in window
            seen['signers'].update(sha256_bytes(bytes.fromhex(found.group(1).decode()))
                                   for found in SIGNER.finditer(window) if len(found.group(1)) % 2 == 0)
            seen['build_types'].update(found.group(1).decode() for found in BUILD_TYPE.finditer(window))
            tail = window[-OVERLAP:]
            if packer:
                piece = packer.compress(block)
                packed_digest.update(piece)
                packed_size += len(piece)
                out.write(piece)
        if packer:
            piece = packer.flush()
            packed_digest.update(piece)
            packed_size += len(piece)
            out.write(piece)
    if size == 0:
        raise Refused('the image is empty: %s' % source)
    if packed:
        fields = {'size': packed_size, 'sha256': packed_digest.hexdigest(), 'packed': 'xz', 'unpacked_size': size,
                  'unpacked_sha256': digest.hexdigest()}
    else:
        if releaselib.file_hash(target) != (digest.hexdigest(), size):
            raise Refused('the copy of %s differs from the source' % source)
        fields = {'size': size, 'sha256': digest.hexdigest()}
    return fields, seen, digest.hexdigest()


def clone(source, target):
    """Copy a large file; on macOS as a copy-on-write clone when the file system can (no extra space)."""
    if sys.platform == 'darwin' and subprocess.run(['cp', '-c', source, target], stdout=subprocess.DEVNULL,
                                                   stderr=subprocess.DEVNULL).returncode == 0:
        return
    shutil.copyfile(source, target)


# ---------------------------------------------------------------- the release

def assemble(options, root=ROOT):
    flavour, version = options.flavour, options.version
    if not VERSION.match(version):
        raise Refused('the version %r does not have the form release.json allows (digits and dots, optional '
                      '-word suffix of lower-case letters and digits, e.g. 0.1.0 or 0.0.0-dev1)' % version)
    out = os.path.abspath(options.out)
    if os.path.lexists(out):
        raise Refused('%s exists already; a release folder is made once, not updated' % out)
    inputs = dict((role, os.path.join(root, path) if path else None) for role, path in DEFAULTS.items())
    for item in options.input:
        role, _, path = item.partition('=')
        if role not in inputs or not path:
            raise Refused('--input takes ROLE=PATH with one of: %s' % ', '.join(sorted(inputs)))
        inputs[role] = os.path.abspath(path)
    if options.without_autostart_hook:
        inputs['autostart-hook'] = None
    if inputs['hwtest-app'] and flavour == 'standard':
        raise Refused('standard: the hardware test app is not part of a standard release')
    boot_config = os.path.abspath(options.boot_config) if options.boot_config else \
        os.path.join(root, 'devices', 'classic', 'boot', BOOT_CONFIG[flavour])
    read(boot_config, 'the boot configuration')
    for path in (options.ramdisk, options.system, options.vendor):
        if not os.path.isfile(path):
            raise Refused('an input is missing: %s' % path)

    # 1. the small inputs
    say('Checking the BB10 programs, the scripts and the app package ...')
    files, extra = {}, {}
    for role in releaselib.REQUIRED + releaselib.OPTIONAL:
        if role in ('boot.bundle', 'system.img', 'vendor.img') or not inputs.get(role):
            continue
        data = read(inputs[role], 'the input for %s' % role)
        if not data:
            raise Refused('the input for %s is empty: %s' % (role, inputs[role]))
        if role in TOOLS or role == 'autostart-hook':
            recorded_sha256(inputs[role], data, role)
            check_arm_elf(data, role)
        if role == 'boot-chooser.bar':
            recorded_sha256(inputs[role], data, role)
            dname, package_id = check_bar(data)
            extra[role] = {'dname': dname, 'package_id': package_id}
        files[role] = data
    pmem, park = check_settings(files['settings.example'])
    payload = os.path.join(root, 'bb10', 'payload', 'out', 'payload.bin')
    payload_data = read(payload, 'the payload template (bb10/payload/build.sh)')
    recorded_sha256(payload, payload_data, 'the payload template')

    # 2. kernel, ramdisk, bundle
    say('Checking the kernel build ...')
    kernel = check_kernel(os.path.abspath(options.kernel), flavour, root, options.accept_stale_builtin_init)
    work = os.path.abspath(options.work) if options.work else \
        os.path.join(root, 'tools', 'release', 'out', 'work', '%s-%s' % (version, flavour))
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    say('Making the ramdisk (%s) ...' % ('debug' if flavour == 'dev' else 'no debug additions'))
    ramdisk_source = read(options.ramdisk, 'the ramdisk')
    ramdisk = read(make_ramdisk(os.path.abspath(options.ramdisk), flavour, work, root), 'the ramdisk made')
    say('Making the boot bundle (%s) ...' % os.path.basename(boot_config))
    identity = run_id(version, flavour)
    files['boot.bundle'] = read(make_bundle(os.path.abspath(options.kernel), boot_config, os.path.join(work, 'ramdisk.img'),
                                            pmem, park, identity, work, root), 'the boot bundle')
    bundle = check_bundle(files['boot.bundle'], kernel, ramdisk, pmem, park, flavour, root)

    # 3. the folder
    part = out + '.part'
    if os.path.lexists(part):
        shutil.rmtree(part)
    os.makedirs(part)
    try:
        assets = []
        for role in releaselib.REQUIRED + releaselib.OPTIONAL:
            if role not in files:
                continue
            name = NAMES.get(role, role)
            with open(os.path.join(part, name), 'wb') as target:
                target.write(files[role])
            entry = {'file': name, 'role': role, 'flavours': [flavour], 'size': len(files[role]),
                     'sha256': sha256_bytes(files[role])}
            entry.update(extra.get(role, {}))
            assets.append(entry)
        images = {}
        for role, source in (('system.img', options.system), ('vendor.img', options.vendor)):
            say('Placing %s%s ...' % (role, ' (xz)' if options.xz else ''))
            name = role + ('.xz' if options.xz else '')
            fields, seen, raw_sha256 = place_image(os.path.abspath(source), os.path.join(part, name), options.xz)
            entry = {'file': name, 'role': role, 'flavours': [flavour]}
            entry.update(fields)
            assets.append(entry)
            images[role] = dict(seen, sha256=raw_sha256)
        order = list(releaselib.REQUIRED + releaselib.OPTIONAL)
        assets.sort(key=lambda entry: order.index(entry['role']))

        signers = images['system.img']['signers']
        if len(signers) > 1:
            raise Refused('system.img names more than one platform signer; give the certificate with --platform-cert')
        certificate = certificate_sha256(options.platform_cert) if options.platform_cert else None
        if certificate and signers and certificate not in signers:
            raise Refused('--platform-cert is not the certificate the policy in system.img names for the platform')
        certificate = certificate or (sorted(signers)[0] if signers else None)
        if not certificate:
            raise Refused('the platform certificate could not be read from system.img; give it with --platform-cert')
        hwtest = sorted(role for role in images if images[role]['hwtest'])
        if flavour == 'standard':
            if certificate == AOSP_TEST_PLATFORM_CERT:
                raise Refused('standard: the images are signed with the public AOSP test certificate')
            for role in sorted(images):
                if not images[role]['ext4']:
                    raise Refused('standard: %s is not a raw ext4 image, so it cannot be searched for the hardware '
                                  'test app' % role)
            if hwtest:
                raise Refused('standard: %s contains the hardware test app (Q20HwTest)' % hwtest[0])

        description = {'schema': 1, 'release': version, 'device': 'classic',
                       'platform_cert_sha256': {flavour: certificate}, 'assets': assets}
        with open(os.path.join(part, 'release.json'), 'w', encoding='ascii') as target:
            json.dump(description, target, indent=1)
            target.write('\n')

        notices = []
        if kernel['firmware']:
            for name in ('LICENSE.qcom', 'NOTICE.qcom'):
                shutil.copyfile(os.path.join(root, 'LICENSES', name), os.path.join(part, name))
                notices.append(name)
        epoch = os.environ.get('SOURCE_DATE_EPOCH')
        if epoch is not None and not re.match(r'[0-9]{1,12}\Z', epoch):
            raise Refused('SOURCE_DATE_EPOCH is not a number of seconds')
        info = kernel['info']
        lines = [
            'release=%s' % version, 'flavour=%s' % flavour, 'device=classic',
            'source_date_epoch=%s' % (epoch if epoch is not None else 'not set'),
            'boot_config=%s sha256=%s' % (os.path.basename(boot_config), sha256_bytes(read(boot_config, 'boot configuration'))),
            'command_line=%s' % bundle['command_line'],
            'usb_root_shell=%d' % bundle['usb_shell'],
            'pmem=%08x park=%08x run_id=0x%08x' % (pmem, park, identity),
            'payload_sha256=%s' % sha256_bytes(payload_data),
            'kernel_defconfig=%s' % kernel['defconfig'],
            'kernel_fragment=%s' % (kernel['fragment'] or 'none'),
            'kernel_base_commit=%s' % info.get('base_commit'),
            'kernel_tree_state=%s' % info.get('tree_state'),
            'kernel_release=%s gcc=%s' % (info.get('kernelrelease'), info.get('gcc')),
            'kernel_zimage_sha256=%s' % kernel['sha256'],
            'kernel_devmem=%d' % kernel['devmem'],
            'kernel_builtin_ramdisk=%d' % bool(kernel['initramfs']),
            'kernel_builtin_ramdisk_differs_from_repository=%s' % (','.join(kernel['builtin_differs']) or 'no'),
            'kernel_builtin_firmware=%s' % (kernel['firmware'] or 'none'),
            'ramdisk_input_sha256=%s' % sha256_bytes(ramdisk_source),
            'ramdisk_sha256=%s size=%d' % (sha256_bytes(ramdisk), len(ramdisk)),
            'ramdisk_debug=%d' % bundle['debug_ramdisk'],
            'system_sha256=%s' % images['system.img']['sha256'],
            'vendor_sha256=%s' % images['vendor.img']['sha256'],
            'images_raw_ext4=%d' % all(images[role]['ext4'] for role in images),
            'android_build_type=%s' % (','.join(sorted(images['system.img']['build_types'])) or 'not found'),
            'platform_cert_sha256=%s' % certificate,
            'platform_cert_is_aosp_test=%d' % (certificate == AOSP_TEST_PLATFORM_CERT),
            'hwtest_app_in_images=%d' % bool(hwtest),
            'hwtest_app_file=%d' % ('hwtest-app' in files),
        ]
        with open(os.path.join(part, 'release-info.txt'), 'w', encoding='ascii') as target:
            target.write('\n'.join(lines) + '\n')

        # 4. the installer's own reading of the folder
        try:
            checked = releaselib.Release(part, flavour).verify(lambda text: None)
        except Refusal as problem:
            raise Refused('installer/lib/release.py does not accept the folder: %s' % problem)
        for name in sorted(os.listdir(part)):
            os.chmod(os.path.join(part, name), 0o644)
            if epoch is not None:
                os.utime(os.path.join(part, name), (int(epoch), int(epoch)))
        os.rename(part, out)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise

    say('')
    say('Release %s (%s): %d assets, accepted by installer/lib/release.py' % (version, flavour, checked))
    for entry in assets:
        say('  %-17s %11d  %s  %s' % (entry['role'], entry['size'], entry['sha256'], entry['file']))
    for name in ['release.json', 'release-info.txt'] + notices:
        say('  %-17s %11d  %s  %s' % ('-', os.path.getsize(os.path.join(out, name)),
                                    releaselib.file_hash(os.path.join(out, name))[0], name))
    if bundle['usb_shell'] or bundle['debug_ramdisk']:
        say('NOTE: development boot parameters%s: a phone started from this release is open to anyone with a USB '
            'cable.' % (' and a debug ramdisk' if bundle['debug_ramdisk'] else ''))
    if kernel['builtin_differs']:
        say('NOTE: the kernel was built with another built-in /init than kernel/msm8960/initramfs/test/init is now '
            '(accepted on the command line).')
    if certificate == AOSP_TEST_PLATFORM_CERT:
        say('NOTE: the images are signed with the public AOSP test certificate.')
    if 'a225p5_pm4.fw' in kernel['firmware'].split():
        say('NOTE: the kernel holds a225p5_pm4.fw, for which no licence to redistribute is known '
            '(kernel/msm8960/README.md). Do not publish this folder.')
    say('Folder: %s' % out)
    return out


def main(arguments=None):
    parser = argparse.ArgumentParser(description='Assemble a release folder for installer/bb2droid from build outputs.',
                                     epilog='The checks and the roles of --input are listed at the top of this file.')
    parser.add_argument('--flavour', required=True, choices=FLAVOURS)
    parser.add_argument('--version', required=True, help='release id, e.g. 0.1.0 or 0.0.0-dev1')
    parser.add_argument('--out', required=True, help='the folder to make; must not exist')
    parser.add_argument('--kernel', required=True, help='kernel build output folder (zImage, build-info.txt, kernel.config)')
    parser.add_argument('--ramdisk', required=True, help='ramdisk.img of the Android build')
    parser.add_argument('--system', required=True, help='system.img of the Android build (raw ext4)')
    parser.add_argument('--vendor', required=True, help='vendor.img of the Android build (raw ext4)')
    parser.add_argument('--boot-config', help='boot configuration JSON (default by flavour)')
    parser.add_argument('--input', action='append', default=[], metavar='ROLE=PATH')
    parser.add_argument('--without-autostart-hook', action='store_true')
    parser.add_argument('--platform-cert', help='platform certificate, PEM or DER')
    parser.add_argument('--xz', action='store_true', help='store the images xz-compressed')
    parser.add_argument('--work', help='folder for intermediates')
    parser.add_argument('--accept-stale-builtin-init', action='store_true')
    options = parser.parse_args(arguments)
    try:
        assemble(options)
    except Refused as problem:
        sys.stderr.write('REFUSED: %s\n' % problem)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
