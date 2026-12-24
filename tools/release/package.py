#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Packs a release folder, the installer and the macOS launcher into one release zip.

    tools/release/package.py --release FOLDER --zip OUT.zip [--allow-dev]

FOLDER is a release folder as tools/release/assemble.py makes it. The zip (its layout is
described at the top of installer/lib/package.py) holds, under one folder
bb2droid-<release>-<flavour>:
  - release/: the release folder as it is;
  - the installer: installer/bb2droid and what it loads or sends to the phone at run time
    (installer/lib/*.py, installer/phone/*.sh, installer/sdcard/sdcard.py, and the phone-side
    scripts bb10/boot-chooser/device-install.sh, device-remove.sh and
    bb10/autostart-hook/device-hook.sh), at the same places as in this repository; nothing else
    of the repository;
  - the licence and notice texts: LICENSE, NOTICE, THIRD-PARTY-NOTICES.md, the texts in LICENSES/
    and bb10/boot-chooser-app/FONT-LICENSE.txt (the font of the app);
  - README.txt, made here, and "Install bb2droid.command" (installer/macos/install-bb2droid.command);
  - fork: android-update.txt, made here, for a release with the files of the internal storage: what
    Android's own updater needs to know of the zip (update_list() below, docs/update-from-android.md);
  - SHA256SUMS of every other file.
Next to the zip it writes OUT.zip.sha256 ("<sha256>  <name of the zip>", for shasum -a 256 -c).

Refused (exit status 3, nothing left behind):
  - a folder whose release.json does not verify: release.py refuses it for every flavour, or a
    file differs from it;
  - a folder that holds anything but release.json, the files it names, release-info.txt and
    LICENSE.qcom and NOTICE.qcom; a link; a release-info.txt that is missing or names another
    release or flavour; a kernel with GPU microcode built in without both .qcom texts;
  - a release that is not for publication, unless --allow-dev is given: the dev flavour, or
    release-info.txt says (or does not say otherwise) that it has a root shell on the USB port,
    a debug ramdisk, images signed with the public AOSP test certificate, a kernel with /dev/mem
    or with a225p5_pm4.fw, or files that must not be published. Such a zip is for your own
    phone: its README.txt says so in its first lines. Never publish it;
  - fork: a standard release that says it is signed with the public AOSP test keys
    (signing=aosp-test-keys in release-info.txt, written by assemble.py --test-keys) is for
    publication with those keys. Its top folder gets -test-keys at the end, README.txt says what
    the signature is worth, and a zip whose own name does not contain test-keys is refused;
  - an output that exists already.

The same inputs give the same bytes: the entries are in the order of their names, every entry
has the same time (that of source_date_epoch in release-info.txt when it is set, otherwise
1980-01-01 00:00), mode 755 (installer/bb2droid, the launcher) or 644, no extra fields, no
folder entries. Images packed with xz and the app package are stored, everything else
deflated; so the bytes also depend on the zlib of the Python that runs this. The finished zip
is read back with installer/lib/package.py, every file compared with SHA256SUMS. Runs on the
computer and contacts no phone. Python 3.8 or later, standard library only.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import stat
import sys
import time
import zipfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
from lib import package as packagelib, release as releaselib  # noqa: E402
from lib.transport import Refusal  # noqa: E402

# What installer/bb2droid loads or sends to the phone at run time (a host test compares this with the modules).
# installer/phone/update-files and what it names are read by Android's updater (fork; docs/update-from-android.md).
INSTALLER = ('installer/bb2droid', 'installer/lib/*.py', 'installer/phone/*.sh', 'installer/phone/radio-pins',
             'installer/phone/update-files', 'installer/sdcard/sdcard.py',
             'bb10/boot-chooser/device-install.sh', 'bb10/boot-chooser/device-remove.sh',
             'bb10/autostart-hook/device-hook.sh')
# The licence and notice texts of what the zip holds: the project's own code (Apache-2.0), the kernel in the boot
# bundle (GPL-2.0-only), the images (THIRD-PARTY-NOTICES.md and the texts it names), the app's font.
NOTICES = ('LICENSE', 'NOTICE', 'THIRD-PARTY-NOTICES.md', 'LICENSES/Apache-2.0.txt', 'LICENSES/GPL-2.0-only.txt',
           'LICENSES/Linux-syscall-note.txt', 'LICENSES/LICENSE.qcom', 'LICENSES/NOTICE.qcom',
           'bb10/boot-chooser-app/FONT-LICENSE.txt')
LAUNCHER_SOURCE = 'installer/macos/install-bb2droid.command'
EXECUTABLE = ('installer/bb2droid', packagelib.LAUNCHER)
STORED = ('.xz', '.bar')
FIRST = (1980, 1, 1, 0, 0, 0)
# GitHub takes no release asset of 2 GiB or more.
ASSET_LIMIT = 2 << 30
REPOSITORY = 'https://github.com/giannoccarol/bb2droid'
# Fork: a standard release that tools/release/assemble.py made with --test-keys says so in release-info.txt. It is
# for publication (docs/security.md, item 1 of the minimum bar), and its zip says what it is in its names.
TEST_KEYS_SIGNING = 'aosp-test-keys'
TEST_KEYS_NAME = 'test-keys'
# release-info.txt: key, the value a release for publication has, what another value means
PUBLISHABLE = (
    ('usb_root_shell', '0', 'a root shell on the USB port'),
    ('ramdisk_debug', '0', 'a debug ramdisk'),
    ('platform_cert_is_aosp_test', '0', 'images signed with the public AOSP test certificate'),
    ('kernel_devmem', '0', 'a kernel with /dev/mem'),
    ('not_for_publication', 'none', 'files that must not be published (or no build record that says there are none)'),
)


class Refused(Exception):
    pass


def say(text):
    print(text)
    sys.stdout.flush()


def sha256_of(path):
    return releaselib.file_hash(path)[0]


def key_values(text):
    values = {}
    for line in text.splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def signed_with_test_keys(flavours, info):
    """Is this a release that says it is signed with the public AOSP test keys (assemble.py --test-keys)."""
    return 'dev' not in flavours and info.get('signing') == TEST_KEYS_SIGNING


def not_for_publication(flavours, info):
    """Why a release must not be published (an empty list when nothing says so)."""
    reasons = ['the dev flavour'] if 'dev' in flavours else []
    test_keys = signed_with_test_keys(flavours, info)
    for key, good, what in PUBLISHABLE:
        if key == 'platform_cert_is_aosp_test' and test_keys:
            # The release names its keys; what must not happen is the name without the keys.
            if info.get(key) != '1':
                reasons.append('signing=%s in release-info.txt without the public AOSP test certificate'
                               % TEST_KEYS_SIGNING)
        elif info.get(key) != good:
            reasons.append(what)
    if 'a225p5_pm4.fw' in info.get('kernel_builtin_firmware', '').split():
        reasons.append('the GPU microcode a225p5_pm4.fw in the kernel')
    return reasons


def readme(release, flavour, top, reasons, info=None, from_android=False):
    """README.txt. from_android (fork): Android can install this zip itself, it has android-update.txt."""
    info = info or {}
    android_11 = 'android-11' in info.get('device_tree', '')
    emmc = 'emmc_command_line' in info
    lines = []
    if reasons:
        lines += ['NOT FOR PUBLICATION. This zip was made with --allow-dev from a release for the maker\'s own phone:',
                  '%s. Do not publish it and do not pass it on.' % '; '.join(reasons), '']
    lines += [
        'bb2droid %s (%s flavour)' % (release, flavour),
        '',
        'bb2droid runs %s on a BlackBerry Classic (SQC100-1) with BB10 10.3.3.3216 that'
        % ('Android 11 (LineageOS 18.1)' if android_11 else 'Android 12L (LineageOS 19.1)'),
        'is rooted with AutoRoot. BB10 stays on the phone; Android runs from the microSD card, which is erased%s'
        % (',' if emmc else '.'),
    ]
    if emmc:
        lines += ['or from the phone\'s internal storage, as files next to BB10\'s own (install --storage emmc, below).']
    lines += [
        'Read the risks first: docs/install.md of the bb2droid repository,',
        '%s/blob/main/docs/install.md' % REPOSITORY,
        '',
    ]
    if flavour != 'dev':
        lines += [
            'The GPU driver is not in this zip. Its ten files (Qualcomm\'s Adreno 225 driver) come from a place that',
            'states no licence for them, so the installer fetches them on this computer, from',
            'https://github.com/AdrianDC/proprietary_vendor_sony at the commits the build uses, checks each',
            'against its own SHA-256 values, and has the phone store them next to its own Wi-Fi files. That needs',
            'a network connection the first time. With  --without-gpu-driver  nothing is fetched and Android',
            'renders in software; docs/install.md, "The GPU driver".',
            '',
        ]
    if info.get('signing') == TEST_KEYS_SIGNING:
        lines += [
            'This release is signed with the public AOSP test keys (release-info.txt: signing=%s).' % TEST_KEYS_SIGNING,
            'Anyone can sign an app or an update that this system takes as its own, so the signature says nothing',
            'about who built it; docs/security.md of the repository, "Build and signing". Moving later to a',
            'release signed with other keys means erasing the Android user data.',
            '',
        ]
    lines += [
        'Installing, on a Mac',
        '',
        '1. Check the download: in the folder that holds the zip and the .sha256 file published with it,',
        '   run  shasum -a 256 -c <name of the .sha256 file>  in Terminal. It must say OK.',
        '2. Double-click the zip. Finder unzips it into the folder %s.' % top,
        '3. In that folder, double-click "Install bb2droid.command". Terminal opens and runs it.',
        '   If macOS says it cannot open the file because it is from an unidentified developer or cannot be',
        '   checked: open System Settings, Privacy & Security, and click "Open Anyway" for it; or type  sh  and a',
        '   blank in Terminal, drag the file into the window, and press Return.',
        '4. Where it finds a Python whose tkinter has Tk 8.6 or later (python3, Python from python.org, Homebrew\'s',
        '   with python-tk), it opens a window with the same choices and questions: choose there and press',
        '   Install. Otherwise it says so and goes on in Terminal:',
        '   It checks for python3 (and tells you how to get it), asks once for the path of the SSH key you put',
        '   on the phone when you rooted it, waits for the phone (unlock it), and shows on one screen what it',
        '   will write, erase and keep. Nothing is changed before you have typed what that screen asks for:',
        '   the phrase that says what happens to the card, or yes when the card cannot be read yet.',
        '5. Then it installs, asks you to restart and unlock the phone when the card was written, rehearses a',
        '   start, arms the boot chooser if the rehearsal passed, starts Android and waits for it. Keep the',
        '   phone connected, unlocked and with its screen on. If it stops, it says where, and starting it',
        '   again goes on from there.',
        '6. Afterwards BB10 boots as usual, without a dialog. To start Android, open Boot Chooser on the BB10',
        '   home screen and tap Start Android (or run  installer/bb2droid go  again). A chooser dialog at every',
        '   BB10 boot is an option in the app\'s settings.',
        '',
        'The same from Terminal, in this folder:',
        '    installer/bb2droid go',
        'only what it would do:',
        '    installer/bb2droid go --dry-run',
        'or step by step, by hand (docs/install.md):',
        '    installer/bb2droid install --release release%s' % (' --flavour dev' if flavour == 'dev' else ''),
    ] + ([
        'On the internal storage instead of the card (docs/emmc-install.md of the repository; a double-click',
        'on the launcher and the guided installation do not do this):',
        '    installer/bb2droid go --storage emmc%s' % (' --flavour dev' if flavour == 'dev' else ''),
        'or step by step:',
        '    installer/bb2droid install --release release --storage emmc%s' % (' --flavour dev' if flavour == 'dev' else ''),
    ] if emmc else []) + ([
        'A phone that already runs release 0.3.7 or a later one from its internal storage does not need the',
        'computer for this release. In Android: Settings, System, Advanced, System update, which downloads it',
        'or takes this zip ("Choose a file"). Apps and files stay.',
    ] if from_android else []) + [
        'Removing bb2droid from the phone again:',
        '    installer/bb2droid uninstall',
        'The installer needs Python 3.8 or later (standard library only) and ssh; it builds nothing. It writes',
        'its settings and logs to ~/.config/bb2droid.',
        '',
        'What is in this folder',
        '',
        'release/            the files the installer puts on the phone and the card, release.json (the size and',
        '                    SHA-256 of each) and release-info.txt (how they were made)',
        'installer/, bb10/   the installer and the scripts it runs on the phone',
        'SHA256SUMS          the SHA-256 of every other file here:  shasum -a 256 -c SHA256SUMS',
        'LICENSE, NOTICE, THIRD-PARTY-NOTICES.md, LICENSES/, bb10/boot-chooser-app/FONT-LICENSE.txt',
        '                    licences and notices. bb2droid\'s own code is under the Apache License 2.0',
        '                    (LICENSE). The boot bundle (release/boot.bundle) holds a Linux 3.4 kernel under',
        '                    GPL-2.0-only (LICENSES/GPL-2.0-only.txt), built from the base commit that',
        '                    release-info.txt names (kernel_base_commit) with the patch series kernel/msm8960/patches',
        '                    of the bb2droid repository, %s.' % REPOSITORY,
        '                    THIRD-PARTY-NOTICES.md lists what else the images hold and under which terms.',
        '',
        'Nothing is signed. SHA256SUMS and release.json find a damaged or mixed-up file, not one changed on',
        'purpose; get the zip and its .sha256 only from the bb2droid repository\'s releases.',
    ]
    return ('\n'.join(lines) + '\n').encode('ascii')


def zip_time(info):
    epoch = info.get('source_date_epoch', '')
    if re.match(r'[0-9]{1,12}\Z', epoch):
        return max(FIRST, tuple(time.gmtime(int(epoch))[:6]))
    return FIRST


def check_folder(folder, allow_dev):
    """The release folder: (description, flavours, info, reasons, {name: sha256})."""
    if not os.path.isdir(folder):
        raise Refused('%s is not a folder' % folder)
    flavours, problem = packagelib.release_flavours(folder)
    if not flavours:
        raise Refused('release.json of %s does not verify: %s' % (folder, problem))
    for flavour in flavours:
        say('Checking the release files (%s) ...' % flavour)
        try:
            releaselib.Release(folder, flavour).verify(say)
        except Refusal as refusal:
            raise Refused('release.json of %s does not verify: %s' % (folder, refusal))
    with open(os.path.join(folder, 'release.json'), encoding='utf-8') as source:
        description = json.load(source)
    try:
        assets = packagelib.release_files(description)
    except Refusal as refusal:
        raise Refused(str(refusal))
    names = sorted(os.listdir(folder))
    for name in names:
        path = os.path.join(folder, name)
        if os.path.islink(path) or not os.path.isfile(path):
            raise Refused('%s is not a plain file' % path)
        if name not in assets and name not in ('release.json',) + packagelib.RELEASE_EXTRAS:
            raise Refused('the folder holds a file that release.json does not name: %s (a release folder holds only '
                          'what tools/release/assemble.py writes)' % name)
    if 'release-info.txt' not in names:
        raise Refused('the folder has no release-info.txt')
    with open(os.path.join(folder, 'release-info.txt'), encoding='utf-8', errors='replace') as source:
        info = key_values(source.read())
    if info.get('release') != description['release'] or info.get('flavour') not in flavours:
        raise Refused('release-info.txt names another release or flavour than release.json')
    if info.get('kernel_builtin_firmware', 'none') != 'none' and not {'LICENSE.qcom', 'NOTICE.qcom'} <= set(names):
        raise Refused('the kernel has GPU microcode built in, but LICENSE.qcom and NOTICE.qcom are not both in the '
                      'folder')
    reasons = not_for_publication(flavours, info)
    if reasons and not allow_dev:
        raise Refused('this release is not for publication (%s). A zip of it is made only with --allow-dev, for your '
                      'own phone; never publish it' % '; '.join(reasons))
    hashes = {}
    for name in names:
        hashes[name] = assets[name][1] if name in assets else sha256_of(os.path.join(folder, name))
    return description, flavours, info, reasons, hashes


def update_list(folder, flavour, files, root):
    """android-update.txt (fork; docs/update-from-android.md): the release as Android's updater reads it, one thing a
    line, so that a program running as root needs no JSON. None when Android cannot install this release by itself: no
    files for the internal storage, or images packed with xz (the updater unpacks what the zip itself packs).

        BB2DROID-PACKAGE 1
        release <release> <flavour>
        device classic
        cert <SHA-256 of the platform certificate>
        image system|vendor <path in the zip, below the top folder> <bytes> <SHA-256>
        file <name in the update's plan> <path> <bytes> <SHA-256>          (installer/phone/update-files)
        end <number of lines above>
    """
    release = releaselib.Release(folder, flavour)
    if not release.has_emmc() or 'emmc-update' not in release.assets:
        return None
    if any('packed' in release.assets[role] for role in ('system.img', 'vendor-emmc.img')):
        return None

    def of(words, relative):
        path, sha256 = files[relative]
        return '%s %s %d %s' % (words, relative, os.path.getsize(path), sha256)
    lines = ['BB2DROID-PACKAGE 1', 'release %s %s' % (release.id, flavour), 'device classic', 'cert ' + release.cert]
    for name, role in (('system', 'system.img'), ('vendor', 'vendor-emmc.img')):
        lines.append(of('image ' + name, '%s/%s' % (packagelib.RELEASE, release.assets[role]['file'])))
    with open(os.path.join(root, 'installer', 'phone', 'update-files'), encoding='ascii') as listing:
        for line in listing:
            if line.startswith('#'):
                continue
            name, place = line.split()
            if place.startswith('release:'):
                place = '%s/%s' % (packagelib.RELEASE, release.assets[place[len('release:'):]]['file'])
            lines.append(of('file ' + name, place))
    lines.append('end %d' % len(lines))
    return ('\n'.join(lines) + '\n').encode('ascii')


def contents(folder, hashes, root):
    """{path in the zip, below the top folder: (source path, sha256)}, without README.txt and SHA256SUMS."""
    files = dict(('%s/%s' % (packagelib.RELEASE, name), (os.path.join(folder, name), sha256))
                 for name, sha256 in hashes.items())
    for pattern in INSTALLER + NOTICES:
        found = sorted(glob.glob(os.path.join(root, pattern)))
        if not found:
            raise Refused('%s is missing from the repository' % pattern)
        for path in found:
            relative = os.path.relpath(path, root).replace(os.sep, '/')
            files[relative] = (path, sha256_of(path))
    source = os.path.join(root, LAUNCHER_SOURCE)
    files[packagelib.LAUNCHER] = (source, sha256_of(source))
    for relative in files:
        if packagelib.parts_of(relative) is None:
            raise Refused('%s cannot be a name in the zip' % relative)
    return files


def entry(name, size, when, relative):
    info = zipfile.ZipInfo(name, when)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | (0o755 if relative in EXECUTABLE else 0o644)) << 16
    info.compress_type = zipfile.ZIP_STORED if relative.endswith(STORED) else zipfile.ZIP_DEFLATED
    info.file_size = size
    return info


def write_zip(target, top, files, extra, when):
    """files: {relative: (path, sha256)}; extra: {relative: bytes}. Every file is hashed again while it is written."""
    names = sorted(set(files) | set(extra))
    with zipfile.ZipFile(target, 'x', allowZip64=True) as archive:
        for relative in names:
            if relative in extra:
                data = extra[relative]
                with archive.open(entry(top + '/' + relative, len(data), when, relative), 'w') as out:
                    out.write(data)
                continue
            path, sha256 = files[relative]
            size = os.path.getsize(path)
            if size >= 1 << 20:
                say('  packing %s' % relative)
            digest = hashlib.sha256()
            with open(path, 'rb') as source, archive.open(entry(top + '/' + relative, size, when, relative), 'w') as out:
                while True:
                    block = source.read(1 << 24)
                    if not block:
                        break
                    digest.update(block)
                    out.write(block)
            if digest.hexdigest() != sha256:
                raise Refused('%s changed while it was packed' % path)


def make(options, root=ROOT):
    folder = os.path.abspath(options.release)
    out = os.path.abspath(options.zip)
    if not out.endswith('.zip'):
        raise Refused('the name of the zip must end in .zip')
    for path in (out, out + '.sha256', out + '.part'):
        if os.path.lexists(path):
            raise Refused('%s exists already; a release zip is made once, not updated' % path)
    description, flavours, info, reasons, hashes = check_folder(folder, options.allow_dev)
    release = description['release']
    flavour = info['flavour']
    top = 'bb2droid-%s-%s' % (release, flavour) if len(flavours) == 1 else 'bb2droid-%s' % release
    if signed_with_test_keys(flavours, info):
        # The folder the zip unpacks to and the zip itself say it, as the release folder does.
        top += '-' + TEST_KEYS_NAME
        if TEST_KEYS_NAME not in os.path.basename(out):
            raise Refused('this release is signed with the public AOSP test keys: the name of the zip must contain %s '
                          '(e.g. %s.zip), got %s' % (TEST_KEYS_NAME, top, os.path.basename(out)))
    files = contents(folder, hashes, root)
    listing = update_list(folder, flavour, files, root) if len(flavours) == 1 else None
    extra = {packagelib.README: readme(release, flavour, top, reasons, info, from_android=listing is not None)}
    if listing is not None:
        extra[packagelib.UPDATE_LIST] = listing
    sums = dict((relative, sha256) for relative, (_path, sha256) in files.items())
    sums.update((relative, hashlib.sha256(data).hexdigest()) for relative, data in extra.items())
    extra[packagelib.SUMS] = packagelib.sums_text(sums).encode('ascii')
    part = out + '.part'
    say('Writing %s ...' % os.path.basename(out))
    try:
        write_zip(part, top, files, extra, zip_time(info))
        say('Reading the zip back ...')
        package = packagelib.Package(part)
        try:
            if package.top != top or package.flavours != flavours or package.release != release:
                raise Refused('the zip read back is not the release that was packed')
            package.verify(say)
            entries = [(relative, package.entries[relative].file_size, package.entries[relative].compress_size)
                       for relative in sorted(package.entries)]
        finally:
            package.close()
        os.rename(part, out)
    except Refusal as refusal:
        if os.path.lexists(part):
            os.unlink(part)
        raise Refused('installer/lib/package.py does not accept the zip: %s' % refusal)
    except BaseException:
        if os.path.lexists(part):
            os.unlink(part)
        raise
    digest = sha256_of(out)
    with open(out + '.sha256', 'x', encoding='ascii') as record:
        record.write('%s  %s\n' % (digest, os.path.basename(out)))
    say('')
    say('Release zip %s: %d files under %s/' % (os.path.basename(out), len(entries), top))
    for relative, size, packed in entries:
        say('  %12d %12d  %s' % (size, packed, relative))
    say('  %12d %12d  (in the zip, unpacked and packed)' % (sum(e[1] for e in entries), sum(e[2] for e in entries)))
    say('%s  %d bytes' % (out, os.path.getsize(out)))
    say('%s  %s' % (out + '.sha256', digest))
    if os.path.getsize(out) >= ASSET_LIMIT:
        say('NOTE: the zip is 2 GiB or larger; GitHub takes no release asset of that size. Assemble the release with '
            '--xz.')
    if reasons:
        say('NOTE: not for publication (%s). Do not publish this zip.' % '; '.join(reasons))
    return out


def main(arguments=None):
    parser = argparse.ArgumentParser(description='Pack a release folder, the installer and the macOS launcher into '
                                                 'one release zip.',
                                     epilog='What goes in and what is refused is described at the top of this file.')
    parser.add_argument('--release', required=True, help='release folder made by tools/release/assemble.py')
    parser.add_argument('--zip', required=True, help='the zip to make; must not exist')
    parser.add_argument('--allow-dev', action='store_true',
                        help='also pack a release that is not for publication (for your own phone only)')
    options = parser.parse_args(arguments)
    try:
        make(options)
    except Refused as problem:
        sys.stderr.write('REFUSED: %s\n' % problem)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
