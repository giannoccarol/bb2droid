# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""A release folder: the files the installer puts on a phone, and release.json that describes them.

The installer builds nothing. It takes finished files from a local folder, checks every one of
the chosen flavour against the size and SHA-256 that release.json states, and refuses the
whole release when one differs, is missing, or release.json itself is not exactly of the form
below.

release.json (schema 1):

    {
      "schema": 1,
      "release": "0.1.0",                     release id: digits and dots, optional -word suffix
      "device": "classic",
      "platform_cert_sha256": {"standard": "<sha256>", "dev": "<sha256>"},
      "boot": {"dev": {"usb_root_shell": false, "ramdisk_debug": false, "selinux": "enforcing"}},
      "assets": [
        {"file": "<name in the folder>", "role": "<role>", "flavours": ["standard", "dev"],
         "size": <bytes>, "sha256": "<sha256>"}
      ]
    }

  platform_cert_sha256   per flavour, the SHA-256 of the certificate the Android images are signed
                         with. The installer records it and refuses to put images signed with
                         another certificate over existing Android user data.
  boot                   optional (releases made before it existed do not have it); per flavour,
                         what the boot bundle of that flavour opens: usb_root_shell (Android
                         starts a root shell on the USB port), ramdisk_debug (the debug ramdisk:
                         adb as root without asking for the computer's key) and selinux
                         (enforcing or permissive, as the command line in the bundle says). The
                         installer asks for the phrase of an open phone, and waits for the root
                         shell's USB serial port, by these facts. For a flavour without them it
                         goes by the flavour: dev counts as having both, standard as having none.
  assets[].file          a plain file name (letters, digits, `.`, `_`, `-`); no folders
  assets[].flavours      which flavours use the file. A flavour is complete when it has exactly one
                         asset for every required role.
  assets[].role          required: sha256-file, handoff-loader, pmem-object, tzwdt-state,
                         physmem-read (the BB10 tools); boot-chooser.sh, start.sh, settings.example;
                         boot.bundle; boot-chooser.bar; system.img; vendor.img
                         optional: autostart-hook (libslog2.so.1)
  role boot-chooser.bar  also "dname" and "package_id" (what the BB10 package installs as)
  roles system.img, vendor.img
                         may be xz-compressed: "packed": "xz", with "size"/"sha256" of the file as
                         it is in the folder and "unpacked_size"/"unpacked_sha256" of the image

The standard and the dev flavour differ only in which assets they name (boot bundle, images) and
in what "boot" says of them.
The hardware test app is inside the images of both flavours; a release has no separate file for it.
"""
import hashlib
import json
import lzma
import os
import re

from .transport import Refusal

REQUIRED = ('sha256-file', 'handoff-loader', 'pmem-object', 'tzwdt-state', 'physmem-read',
            'boot-chooser.sh', 'start.sh', 'settings.example', 'boot.bundle', 'boot-chooser.bar',
            'system.img', 'vendor.img')
OPTIONAL = ('autostart-hook',)
FLAVOURS = ('standard', 'dev')
# The files device-install.sh places, by role (the role is also the name in the stage folder).
PLACED = ('sha256-file', 'boot-chooser.sh', 'start.sh', 'handoff-loader', 'pmem-object', 'tzwdt-state',
          'physmem-read', 'boot.bundle')

_SHA256 = re.compile(r'[0-9a-f]{64}\Z')
_FILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')
_RELEASE = re.compile(r'[0-9]{1,4}(\.[0-9]{1,4}){1,2}(-[a-z][a-z0-9]{0,11})?\Z')
_DNAME = re.compile(r'org\.bb2droid\.bootchooser\.testDev_[A-Za-z0-9_]{1,40}\Z')
_BOOT_KEYS = ('usb_root_shell', 'ramdisk_debug', 'selinux')
_ASSET_KEYS = {'file', 'role', 'flavours', 'size', 'sha256', 'dname', 'package_id', 'packed', 'unpacked_size',
               'unpacked_sha256'}


def _bad(what):
    return Refusal('release', 'The release is refused: %s.' % what)


def _is_size(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 1 << 40


def file_hash(path):
    digest = hashlib.sha256()
    size = 0
    with open(path, 'rb') as data:
        while True:
            block = data.read(1 << 20)
            if not block:
                break
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def boot_facts(data, flavour):
    """What a release.json (as read from JSON) says the flavour's boot bundle opens, or None when it does not say."""
    facts = data.get('boot', {})
    if not isinstance(facts, dict) or not all(
            key in FLAVOURS and isinstance(value, dict) and set(value) == set(_BOOT_KEYS)
            and isinstance(value['usb_root_shell'], bool) and isinstance(value['ramdisk_debug'], bool)
            and value['selinux'] in ('enforcing', 'permissive') for key, value in facts.items()):
        raise _bad('boot is malformed')
    return facts.get(flavour)


def open_on_usb(flavour, boot):
    """Is a phone started from a release with these boot facts open to anyone with a cable: a root shell on the USB
    port, or the debug ramdisk (adb as root without asking). A release that does not say (None): dev is."""
    return boot['usb_root_shell'] or boot['ramdisk_debug'] if boot else flavour == 'dev'


class Release:
    def __init__(self, folder, flavour):
        self.folder = folder
        self.flavour = flavour
        path = os.path.join(folder, 'release.json')
        try:
            with open(path, encoding='utf-8') as description:
                data = json.load(description)
        except (OSError, ValueError):
            raise _bad('release.json is missing from the folder or is not JSON')
        if not isinstance(data, dict) or set(data) - {'boot'} != {'schema', 'release', 'device',
                                                                 'platform_cert_sha256', 'assets'}:
            raise _bad('release.json does not have exactly the keys of schema 1')
        if data['schema'] != 1 or data['device'] != 'classic':
            raise _bad('release.json is for another schema or device')
        if not isinstance(data['release'], str) or not _RELEASE.match(data['release']):
            raise _bad('the release id has an unexpected form')
        self.id = data['release']
        certs = data['platform_cert_sha256']
        if not isinstance(certs, dict) or flavour not in certs or not all(
                key in FLAVOURS and isinstance(value, str) and _SHA256.match(value) for key, value in certs.items()):
            raise _bad('platform_cert_sha256 is missing or malformed for the flavour ' + flavour)
        self.cert = certs[flavour]
        self.boot = boot_facts(data, flavour)
        if not isinstance(data['assets'], list):
            raise _bad('assets is not a list')
        self.assets = {}
        for asset in data['assets']:
            self._check_asset(asset)
            if flavour not in asset['flavours']:
                continue
            if asset['role'] in self.assets:
                raise _bad('two assets have the role %s for the flavour %s' % (asset['role'], flavour))
            self.assets[asset['role']] = asset
        missing = [role for role in REQUIRED if role not in self.assets]
        if missing:
            raise _bad('the flavour %s has no asset for: %s' % (flavour, ', '.join(missing)))

    def usb_root_shell(self):
        """Does Android of this release start a root shell on the USB port. A release that does not say: dev does."""
        return self.boot['usb_root_shell'] if self.boot else self.flavour == 'dev'

    def open_on_usb(self):
        return open_on_usb(self.flavour, self.boot)

    @staticmethod
    def _check_asset(asset):
        if not isinstance(asset, dict) or not set(asset) <= _ASSET_KEYS:
            raise _bad('an asset has unknown keys')
        role = asset.get('role')
        if role not in REQUIRED + OPTIONAL:
            raise _bad('an asset has an unknown role')
        if not isinstance(asset.get('file'), str) or not _FILE.match(asset['file']):
            raise _bad('the file name of %s is not a plain name' % role)
        flavours = asset.get('flavours')
        if not isinstance(flavours, list) or not flavours or not all(name in FLAVOURS for name in flavours):
            raise _bad('the flavours of %s are malformed' % role)
        if not _is_size(asset.get('size')) or not isinstance(asset.get('sha256'), str) \
                or not _SHA256.match(asset['sha256']):
            raise _bad('size or sha256 of %s is malformed' % role)
        extra = set(asset) - {'file', 'role', 'flavours', 'size', 'sha256'}
        if role == 'boot-chooser.bar':
            if extra != {'dname', 'package_id'} or not isinstance(asset['dname'], str) \
                    or not _DNAME.match(asset['dname']) \
                    or asset['dname'] != 'org.bb2droid.bootchooser.' + str(asset['package_id']):
                raise _bad('dname and package_id of the app are missing or do not belong together')
        elif role in ('system.img', 'vendor.img') and extra:
            if extra != {'packed', 'unpacked_size', 'unpacked_sha256'} or asset['packed'] != 'xz' \
                    or not _is_size(asset['unpacked_size']) or not isinstance(asset['unpacked_sha256'], str) \
                    or not _SHA256.match(asset['unpacked_sha256']):
                raise _bad('the packing of %s is malformed' % role)
        elif extra:
            raise _bad('%s has keys that do not belong to its role' % role)

    def path(self, role):
        return os.path.join(self.folder, self.assets[role]['file'])

    def sha256(self, role):
        return self.assets[role]['sha256']

    def verify(self, say):
        """Compare every asset of the flavour with release.json. Returns the number checked."""
        for role in sorted(self.assets):
            asset = self.assets[role]
            path = self.path(role)
            if not os.path.isfile(path) or os.path.islink(path):
                raise _bad('the file for %s is not in the folder' % role)
            if os.path.getsize(path) != asset['size']:
                raise _bad('the size of the file for %s differs from release.json' % role)
            say('  checking %s' % asset['file'])
            if file_hash(path)[0] != asset['sha256']:
                raise _bad('the SHA-256 of the file for %s differs from release.json' % role)
        return len(self.assets)

    def data(self, role):
        with open(self.path(role), 'rb') as asset:
            return asset.read()

    def image(self, role, cache, say):
        """The path of a raw image. A packed one is unpacked into the cache folder and checked there."""
        asset = self.assets[role]
        if 'packed' not in asset:
            return self.path(role)
        os.makedirs(cache, mode=0o700, exist_ok=True)
        target = os.path.join(cache, asset['unpacked_sha256'] + '.img')
        if os.path.isfile(target) and file_hash(target) == (asset['unpacked_sha256'], asset['unpacked_size']):
            return target
        say('  unpacking %s' % asset['file'])
        digest = hashlib.sha256()
        size = 0
        try:
            with lzma.open(self.path(role)) as packed, open(target + '.part', 'wb') as raw:
                while True:
                    block = packed.read(1 << 20)
                    if not block:
                        break
                    digest.update(block)
                    size += len(block)
                    if size > asset['unpacked_size']:
                        break
                    raw.write(block)
        except (lzma.LZMAError, EOFError):
            size = -1
        if (digest.hexdigest(), size) != (asset['unpacked_sha256'], asset['unpacked_size']):
            os.unlink(target + '.part')
            raise _bad('the unpacked %s differs from release.json' % role)
        os.replace(target + '.part', target)
        return target
