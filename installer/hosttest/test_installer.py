#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host tests of installer/bb2droid against a fake phone. Run by run.sh.

Nothing here runs on a phone. The fake (fake-phone/ssh, fakephone.py) is a folder and a real
ksh; what it cannot show is listed in installer/README.md.

The tests wait for nothing and measure nothing: no sleeps, no timeouts, no dependence on the
clock, on process numbers or on how fast the computer is. Log file names and the time at the
start of each log line come from the clock and are not compared.
"""
import concurrent.futures
import gzip
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import traceback
import unittest
import unittest.mock
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, INSTALLER)
import fakephone  # noqa: E402
import make_fixture_release  # noqa: E402
from lib import b2dlog, emmc as emmclib, go as golib, install as installlib, profile, release as releaselib, sdcard_import, transport  # noqa: E402,E501
from lib.transport import Refusal  # noqa: E402

MIB = 1 << 20
SHELL = os.environ.get('B2D_FAKE_SH') or shutil.which('ksh') or 'ksh'
CARD_MIB = 1536
ERASE = 'erase card %d MiB\n' % CARD_MIB
UPDATE = 'update card %d MiB\n' % CARD_MIB
HOOK = fakephone.STOCK_APP + '/native/lib/libslog2.so.1'
HOOK_COUNT = 'var/rootdata/bb2droid-autostart-hook.count'
HOOK_SOURCE = os.path.join(INSTALLER, '..', 'bb10', 'autostart-hook')
ADDON = 'var/addons/bb2droid'
# Cases that are independent of each other (each has a phone folder of its own) run several at a time. That
# changes how long the tests take and nothing else.
JOBS = int(os.environ.get('B2D_TEST_JOBS') or min(8, os.cpu_count() or 2))
W = {}          # the shared folders: work, release, release2, fresh, installed; and their snapshots


def setUpModule():
    W['work'] = work = tempfile.mkdtemp(prefix='b2d-inst-')
    tool = os.path.join(work, 'sha256-file')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c17', '-O2', '-o', tool,
                    os.path.join(INSTALLER, '..', 'bb10', 'boot-chooser', 'sha256-file.c')], check=True)
    # the autostart hook's failsafe, built for the computer: it makes the start count on a fake phone as the hook does
    W['failsafe'] = os.path.join(work, 'failsafe-test')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c17', '-O2', '-D_DEFAULT_SOURCE', '-D_DARWIN_C_SOURCE', '-o',
                    W['failsafe'], os.path.join(HOOK_SOURCE, 'hosttest', 'failsafe-test.c'),
                    os.path.join(HOOK_SOURCE, 'failsafe.c')], check=True)
    W['release'] = os.path.join(work, 'release')
    W['release2'] = os.path.join(work, 'release2')
    make_fixture_release.make(W['release'], tool)
    make_fixture_release.make(W['release2'], tool, release='0.2.0-test', generation=2)
    W['release-emmc'] = os.path.join(work, 'release-emmc')
    make_fixture_release.make(W['release-emmc'], tool, emmc=True)
    # dev releases whose release.json says what the boot bundle opens: nothing (hardened), and everything
    W['hardened'] = os.path.join(work, 'hardened')
    W['open'] = os.path.join(work, 'open')
    make_fixture_release.make(W['hardened'], tool, flavours=('dev',), boot={'dev': make_fixture_release.HARDENED})
    make_fixture_release.make(W['open'], tool, flavours=('dev',), boot={'dev': make_fixture_release.OPEN})
    W['fresh'] = fakephone.create(os.path.join(work, 'fresh'), SHELL, CARD_MIB)
    W['fresh-state'] = fakephone.snapshot(W['fresh'])
    phone = Phone('installed', keep=True)
    status, output = phone.run('install', '--release', W['release'], stdin=ERASE)
    if status != 0:
        raise AssertionError('the first installation on the fake phone failed:\n' + output)
    W['installed'] = phone.root
    W['installed-output'] = output
    W['installed-state'] = fakephone.snapshot(phone.root)
    W['installed-calls'] = fakephone.calls(phone.root)
    for folder, flavour in (('release', 'standard'), ('release', 'dev'), ('release2', 'standard')):
        card_plan(W[folder], flavour)       # unpacks the images into the shared cache once


def tearDownModule():
    shutil.rmtree(W['work'], ignore_errors=True)


class Phone:
    """A fake phone of its own, copied from the untouched one or from the one with an installation."""
    numbers = itertools.count(1)

    def __init__(self, source='fresh', keep=False):
        self.root = os.path.join(W['work'], 'phone-%d' % next(Phone.numbers))
        self.config = self.root + '-config'
        fakephone.clone(W[source if source != 'installed' or 'installed' in W else 'fresh'], self.root)
        self.keep = keep

    def run(self, *arguments, stdin='', env=None, cwd=None):
        environment = dict(os.environ, B2D_FAKE_ROOT=self.root, B2D_FAKE_SH=SHELL, PYTHONDONTWRITEBYTECODE='1',
                           BB2DROID_SSH=os.path.join(HERE, 'fake-phone', 'ssh'), BB2DROID_CONFIG_DIR=self.config)
        environment.update(env or {})
        done = subprocess.run([sys.executable, os.path.join(HERE, 'driver.py')] + list(arguments), cwd=cwd,
                              input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment)
        return done.returncode, done.stdout.decode('utf-8', 'replace')

    def install(self, *arguments, stdin=ERASE, release='release', env=None):
        return self.run('install', '--release', W[release], *arguments, stdin=stdin, env=env)

    def path(self, relative):
        return os.path.join(self.root, relative)

    def read(self, relative, size=-1):
        with open(self.path(relative), 'rb') as data:
            return data.read(size)

    def write(self, relative, data, mode=0o644):
        os.makedirs(os.path.dirname(self.path(relative)), exist_ok=True)
        with open(self.path(relative), 'wb') as target:
            target.write(data)
        os.chmod(self.path(relative), mode)

    def manifest(self):
        return self.read(ADDON + '/manifest').decode().replace(self.root, '')

    def state(self, card=True):
        return fakephone.snapshot(self.root, card)

    def knob(self, name, text=None):
        fakephone.knob(self.root, name, text)

    def fail(self, pattern, nth, mode):
        self.knob('fail-count')
        self.knob('fail', '%s\n%d\n%s\n' % (pattern, nth, mode))

    def no_fail(self):
        self.knob('fail')
        self.knob('fail-count')

    def calls(self):
        return fakephone.calls(self.root)

    def hook_start(self, key='free'):
        """One start of the autostart hook's failsafe against this phone's start count: (verdict, count)."""
        done = subprocess.run([W['failsafe'], 'start', self.path(HOOK_COUNT), key], stdout=subprocess.PIPE, check=True)
        fields = dict(word.split('=') for word in done.stdout.decode().splitlines()[-1].split()[1:])
        return fields['verdict'], int(fields['count'])

    def shell(self, command, stdin=b''):
        """Run a command in the fake phone's root shell: (exit status, standard output, standard error)."""
        environment = dict(os.environ, B2D_FAKE_ROOT=self.root, B2D_FAKE_SH=SHELL)
        done = subprocess.run([os.path.join(HERE, 'fake-phone', 'ssh'), command], input=stdin, env=environment,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def logs(self):
        """Every line of every log this phone's runs wrote."""
        lines = []
        folder = os.path.join(self.config, 'logs')
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            with open(os.path.join(folder, name), encoding='ascii') as log:
                lines += log.read().splitlines()
        return lines

    def remove(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.config, ignore_errors=True)


def card_plan(folder, flavour='standard'):
    chosen = releaselib.Release(folder, flavour)
    cache = os.path.join(W['work'], 'plan-cache')
    quiet = lambda _text: None  # noqa: E731
    return sdcard_import.build_plan(CARD_MIB * MIB, chosen.image('system.img', cache, quiet),
                                    chosen.image('vendor.img', cache, quiet))


def parts_of(layout):
    """The four partitions of a layout."""
    (parts,) = [value for value in layout.values() if isinstance(value, list) and value and 'start_mib' in value[0]]
    return parts


def card_differences(root, folder, flavour='standard'):
    """The runs of the plan that the card file does not hold."""
    wrong = []
    with open(os.path.join(root, 'dev/emmc/sd0'), 'rb') as card:
        for run in card_plan(folder, flavour)['runs']:
            card.seek(run['dev_mib'] * MIB)
            if hashlib.sha256(card.read(run['mib'] * MIB)).hexdigest() != run['sha256']:
                wrong.append(run['what'])
    return wrong


SLOTS = ('wifi-fw', 'wifi-cal', 'bt-patch', 'gpu-pm4p5')
# Fork: the slots of the Adreno user-space driver, after BB10's own files
GPU_SLOTS = tuple(slot for slot, _name, _path in fakephone.GPU_DRIVER)
# The last slot of the firmware area: the boot chooser's marker key, 64 hex digits and a line end.
KEY_SLOT = 'marker-key'
KEY_FILE = ADDON + '/state/marker.key'
# Made-up keys for the tests that put a key file on the phone themselves.
FAKE_KEY = hashlib.sha256(b'made-up marker key').hexdigest()
SLOT_PATHS = {'wifi-fw': 'lib/firmware/bcm/firmware_bcm4334.bin', 'wifi-cal': fakephone.CAL,
              'bt-patch': 'lib/firmware/bluetooth/BCM_BCM4334_R044_Nevada.hcd',
              'gpu-pm4p5': fakephone.GPU + 'pm4_microcode_a225_v2.fw'}
# the note when the GPU microcode is not copied, after "<what> <state>, so it was not copied."
GPU_NOTE = ('This has no effect on this phone\'s GPU unless the kernel switch board_q20_gpu.chipid is changed from '
            'its default to give patch level 5.')


def radio(*slots, cal='classicrow_7'):
    """{slot: bytes} of the fake phone's stand-ins for those slots (wifi-cal: of that variant)."""
    files = fakephone.radio_files()
    return {slot: files[SLOT_PATHS[slot] % cal if slot == 'wifi-cal' else SLOT_PATHS[slot]] for slot in slots}


def read_area(root, where=('dev/emmc/sd0', MIB), key=False):
    """The card's firmware area, read the way Android reads it (the format is at the top of phone/firmware.sh), and
    checked to have exactly that format: {slot: bytes}, or None when the area does not start with the first line.
    `where`: the file and the offset of the area (on the internal storage, firmware.img from its start).
    The marker key's slot is checked here (the last one, 64 hex digits and a line end, the key of the phone's key
    file when the phone has one) and is in the answer only with key=True: BB10's files are the same on every fake
    phone, the key is not."""
    with open(os.path.join(root, where[0]), 'rb') as card:
        card.seek(where[1])
        area = card.read(3 * MIB)
    if not area.startswith(b'bb2droid-firmware-area 1\n'):
        return None
    text, end, rest = area[:4096].partition(b'end\n')
    assert end and rest == bytes(len(rest)), 'zeros after the last line of the header'
    files, offset, slots = {}, 4096, []
    for line in text.decode('ascii').splitlines()[1:]:
        slot, start, size, sha256 = line.split()
        start, size = int(start), int(size)
        assert start == offset, 'each file at the next multiple of 4096'
        files[slot] = area[start:start + size]
        assert hashlib.sha256(files[slot]).hexdigest() == sha256, slot
        offset = start + (size + 4095) // 4096 * 4096
        assert area[start + size:offset] == bytes(offset - start - size), 'zeros up to the next file'
        slots.append(slot)
    assert slots == [slot for slot in SLOTS + GPU_SLOTS + (KEY_SLOT,) if slot in files], \
        'files in slot order, the driver after BB10\'s files, the marker key last'
    assert area[offset:] == bytes(len(area) - offset), 'zeros to the end of the area'
    if KEY_SLOT in files:
        assert re.fullmatch(rb'[0-9a-f]{64}\n', files[KEY_SLOT]), 'the key slot is 64 hex digits and a line end'
        if os.path.exists(os.path.join(root, KEY_FILE)):
            with open(os.path.join(root, KEY_FILE), 'rb') as source:
                assert files[KEY_SLOT] == source.read().split()[0] + b'\n', 'the key slot holds the phone\'s key'
        if not key:
            del files[KEY_SLOT]
    return files


def area_header(root):
    """The lines of the header of the card's firmware area."""
    with open(os.path.join(root, 'dev/emmc/sd0'), 'rb') as card:
        card.seek(MIB)
        return card.read(4096).rstrip(b'\0').decode('ascii').splitlines()


def old_area(phone):
    """Give the phone the firmware area and the manifest record of an installer from before the marker key had a
    slot: the four files, no key."""
    body, lines, at = bytearray(3 * MIB), ['bb2droid-firmware-area 1'], 4096
    for slot, data in radio(*SLOTS).items():
        body[at:at + len(data)] = data
        lines.append('%s %d %d %s' % (slot, at, len(data), hashlib.sha256(data).hexdigest()))
        at += (len(data) + 4095) // 4096 * 4096
    header = ('\n'.join(lines + ['end']) + '\n').encode()
    body[:len(header)] = header
    with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
        card.seek(MIB)
        card.write(body)
    record = 'firmware - state=written header=%s area=%s' % (hashlib.sha256(header).hexdigest(),
                                                             hashlib.sha256(body).hexdigest())
    manifest = phone.read(ADDON + '/manifest').decode()
    phone.write(ADDON + '/manifest', re.sub(r'(?m)^firmware .*$', record, manifest).encode(), 0o600)


def beyond_the_area(root):
    """SHA-256 of the card outside its firmware area: the partition table and every partition."""
    digest = hashlib.sha256()
    with open(os.path.join(root, 'dev/emmc/sd0'), 'rb') as card:
        digest.update(card.read(MIB))
        card.seek(4 * MIB)
        for piece in iter(lambda: card.read(MIB), b''):
            digest.update(piece)
    return digest.hexdigest()


WRITES = re.compile(r'sh -s (lock|prepare|stage|pre-files|install|done-files|marker-key|sticky|card-begin|card-done|'
                    r'compose|fw-begin|fw-done|fw-drop|'
                    r'app|app-record|disarm|finish|hook-note|hook-place|hook-remove|un-|trust-stage|unstage|unlock|'
                    r'emmc-begin|emmc-done|emmc-drop|storage |bundle|marker have|dialog(?!-))'
                    r'|cat >|card\.sh (put|unmount|area)|emmc\.sh (create|put|zero|area|map|quickmap|remove)')


def writing_calls(calls):
    return [call for call in calls if WRITES.search(call) and not call.startswith('sh -s sticky-check')
            and not call.startswith('sh -s app-check')]


def change_release(folder, role, data):
    """Put another file for a role into a release folder (and its size and SHA-256 into release.json)."""
    path = os.path.join(folder, 'release.json')
    with open(path, encoding='utf-8') as source:
        description = json.load(source)
    (asset,) = [asset for asset in description['assets'] if asset['role'] == role]
    asset.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    with open(os.path.join(folder, asset['file']), 'wb') as target:
        target.write(data)
    with open(path, 'w', encoding='utf-8') as target:
        json.dump(description, target, indent=1)


def firmware_area(phone, files):
    """The firmware area with these files and the phone's marker key, and its manifest record."""
    files = dict(files, **{KEY_SLOT: phone.read(KEY_FILE).split()[0] + b'\n'})
    body, lines, at = bytearray(3 * MIB), ['bb2droid-firmware-area 1'], 4096
    for slot in [slot for slot in SLOTS + GPU_SLOTS + (KEY_SLOT,) if slot in files]:
        data = files[slot]
        body[at:at + len(data)] = data
        lines.append('%s %d %d %s' % (slot, at, len(data), hashlib.sha256(data).hexdigest()))
        at += (len(data) + 4095) // 4096 * 4096
    header = ('\n'.join(lines + ['end']) + '\n').encode()
    body[:len(header)] = header
    return bytes(body), 'firmware - state=written header=%s area=%s' % (hashlib.sha256(header).hexdigest(),
                                                                        hashlib.sha256(body).hexdigest())


def fixture_pins():
    """The pins of the fake phone's firmware files, as installer/phone/radio-pins lists the real ones."""
    return ['%s=%s:%d' % (slot, sha256, size) for slot, entries in fakephone.radio_profile().items()
            for _variant, size, sha256 in entries]


class Worker:
    """An update on the phone's side: the worker, and the programs it runs, built for this phone's folder."""

    def __init__(self, phone, work):
        self.phone = phone
        self.program(work)

    def program(self, work):
        """emmc-update, built for this phone's folder."""
        self.work_folder = work
        source = os.path.join(INSTALLER, '..', 'bb10', 'emmc-update')
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-Wno-unused-function',
                        '-DEMMC_DIR="%s"' % self.phone.path(EMMC_DIR), '-DSTAGE_DIR="%s"' % self.phone.path(ADDON + '/stage'),
                        '-I', source + '/hosttest/shim', '-I', os.path.join(INSTALLER, '..', 'devices', 'classic', 'bb10'),
                        '-include', source + '/hosttest/shim/shim.h', source + '/emmc-update.c',
                        '-o', self.phone.path('.fake/emmc-update')], check=True)

    def rooted(self, text):
        """A script as the fake phone's ssh hands it to the shell: every phone path under the phone's folder."""
        with open(os.path.join(HERE, 'fake-phone', 'ssh'), encoding='utf-8') as source:
            program = source.read()
        # this phone's folder, not an environment variable: tests make phones in several threads
        assert program.count("os.environ['B2D_FAKE_ROOT']") == 1
        space = {'__name__': 'fake_ssh'}
        exec(compile(program.replace("os.environ['B2D_FAKE_ROOT']", repr(self.phone.root)), 'fake-phone/ssh', 'exec'), space)
        return space['rooted'](text)

    def unrooted(self, text):
        """The phone's scripts go into the stage with a mark in the place of the phone's folder; the fake sh puts the
        folder in (see fakephone.py): the same stage serves a copy of the phone."""
        return self.rooted(text).replace(self.phone.root, '@PHONE@').encode()

    def started(self):
        """What the boot chooser leaves when it hands the phone over to Android."""
        attempt = ADDON + '/state/attempt'
        self.phone.write(attempt, b'stage=launch\nlaunch_epoch=946683700\nfails_before=0\nnonce=' + b'cd' * 32 + b'\n', 0o600)

    def environment(self, **more):
        return dict(os.environ, B2D_FAKE_ROOT=self.phone.root, B2D_FAKE_SH=SHELL,
                    PATH='%s/proc/boot:%s/bin' % (self.phone.root, self.phone.root), **more)

    def boot(self):
        """BB10 has started: the real boot chooser of this tree, while the installed one stays the release's stand-in.
        What it printed."""
        with open(os.path.join(INSTALLER, '..', 'bb10', 'boot-chooser', 'boot-chooser.sh'), encoding='utf-8') as source:
            self.phone.knob('boot-chooser.sh', self.rooted(source.read()))
        self.phone.write('pps/services/navigator/state', (fakephone.NAVIGATOR % 'notLocked').encode())
        done = subprocess.run([SHELL, self.phone.path('.fake/boot-chooser.sh'), 'boot'], stdin=subprocess.DEVNULL,
                              env=self.environment(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.stdout.decode()

    def work(self, operation, first='', **more):
        """The worker as the boot chooser runs it: (exit status, output). `first` is shell text that runs before it, in the
        same process group."""
        folder = self.phone.path(AndroidUpdate.UPD)
        command = first + 'cat "%s/common.sh" "%s/update.sh" | sh -s %s 4242' % (folder, folder, operation)
        # a process group of its own: the phone that goes off (.fake/cut) takes every process of the group with it
        done = subprocess.run([SHELL, '-c', command], stdin=subprocess.DEVNULL, env=self.environment(**more),
                              cwd=self.phone.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              start_new_session=True)
        return done.returncode, done.stdout.decode('utf-8', 'replace').replace(self.phone.root, '')

    def restart(self):
        """The phone started again: no file is registered as trusted but those BB10's root chain registers."""
        names = self.phone.read(ADDON + '/data/trusted').decode().split() if os.path.exists(
            self.phone.path(ADDON + '/data/trusted')) else []
        self.phone.knob('trusted', ''.join(self.phone.path('%s/data/%s\n' % (ADDON, name)) for name in names)
                        + self.phone.path(ADDON + '/init/start.sh\n'))

    def steps(self, output):
        return [line for line in output.splitlines() if line.startswith('  B2D ') and ' result=' in line]

    def state(self):
        text = self.phone.read(AndroidUpdate.UPD + '/state').decode()
        (state,) = [line[6:] for line in text.splitlines() if line.startswith('state=')]
        return state


class Android:
    """Android on a fake phone, as far as an update goes: its updater, built for this computer (devices/classic/android-11/
    device/update, with the tests' own platform_host.cpp), and the marker part of its boot script. Both have the phone's
    image files for their devices."""
    # where the stage lies in userdata.img: places that are not in order, the last one takes the rest
    LAYOUT = ((40 * MIB, 300 * 4096), (4096, 77 * 4096), (90 * MIB, 1000 * 4096), (200 * MIB, 64 * MIB))

    def __init__(self, phone, work):
        self.phone, self.root = phone, tempfile.mkdtemp(prefix='android-', dir=work)
        self.number = 0
        self.program = os.path.join(work, 'q20-update')
        update = os.path.join(INSTALLER, '..', 'devices', 'classic', 'android-11', 'device', 'update')
        if not os.path.exists(self.program):
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-O1', '-D_FILE_OFFSET_BITS=64',
                            '-I' + update + '/hosttest/shim', '-I' + update, '-o', self.program, update + '/q20-update.cpp',
                            update + '/zip.cpp', update + '/hosttest/platform_host.cpp', '-lz', '-lpthread'], check=True)
        for folder in ('data/app', 'sys/block/dm-0/dm', 'dev/block', 'bin'):
            os.makedirs(self.path(folder))
        os.symlink(phone.path(EMMC_DIR), self.path('emmc'))
        os.symlink(phone.path(EMMC_DIR + '/marker.img'), self.path('dev/block/dm-0'))
        self.write('sys/block/dm-0/dm/name', 'marker\n')
        self.write('layout', ''.join('%d %d\n' % piece for piece in self.LAYOUT))
        self.write('uptime', '905.12 1700.00\n')
        self.write('props', 'sys.boot_completed=1\n')
        self.tool('bin/setprop', 'echo "$1=$2" >> %s/props\n' % self.root)
        self.tool('bin/getprop', 'awk -v k="$1" \'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END { print v }\' '
                  '%s/props\n' % self.root)
        with open(os.path.join(update, '..', 'rootdir', 'bin', 'q20-boot.sh'), encoding='utf-8') as source:
            text = source.read()
        for old, new in (('> /dev/kmsg', '>> ' + self.path('kmsg')), ('/sys/block/', self.path('sys/block/')),
                         ('/dev/block/', self.path('dev/block/')), ('/dev/.q20-marker', self.path('marker-sector')),
                         ('< /proc/uptime', '< ' + self.path('uptime'))):
            assert old in text, old
            text = text.replace(old, new)
        self.write('q20-boot.sh', text)
        self.tool('ask', 'exec sh %s/q20-boot.sh marker "$@"\n' % self.root)
        self.marker('check')

    def path(self, name):
        return os.path.join(self.root, name)

    def write(self, name, text):
        with open(self.path(name), 'w', encoding='utf-8') as target:
            target.write(text)

    def tool(self, name, text):
        self.write(name, '#!/bin/sh\n' + text)
        os.chmod(self.path(name), 0o755)

    def run(self, command):
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=dict(os.environ, Q20_HOST=self.root, PATH=self.path('bin') + ':' + os.environ['PATH']))
        return done.returncode, done.stdout.decode('utf-8', 'replace')

    def marker(self, *what):
        status, output = self.run(['sh', self.path('q20-boot.sh'), 'marker'] + list(what))
        assert status == 0, output

    def property(self, name):
        with open(self.path('props'), encoding='utf-8') as source:
            values = [line.split('=', 1)[1].rstrip('\n') for line in source if line.startswith(name + '=')]
        return values[-1] if values else ''

    def request(self, text):
        """What the app asks for: (exit status, output, the answer as {word: rest of the line})."""
        self.number += 1
        self.write('data/app/request', '%d %s\n' % (self.number, text))
        status, output = self.run([self.program, 'serve'])
        with open(self.path('data/status'), encoding='utf-8') as source:
            return status, output, dict(line.rstrip('\n').split(' ', 1) for line in source)

    def left(self):
        return sorted(set(os.listdir(self.path('data'))) - {'app', 'lock', 'status'}) + os.listdir(self.path('data/app'))


class Prepared(Worker):
    """What Android's updater leaves: the stage (the changed parts of the images, the small files, the old parts and the
    plan for the way back) in pieces of its user data, the plan in marker.img, the marker. And, unless taken=False, what
    the boot chooser makes of it: the folder update/ (boot-chooser.sh, up_take)."""
    CHUNK = MIB
    UNDO_SPACE = 64 * 1024

    def __init__(self, phone, folder, work, way_back=True, taken=True, pins=None):
        super().__init__(phone, work)
        self.release = releaselib.Release(folder, 'standard')
        self.stage, self.lines = bytearray(), []
        cache = os.path.join(W['work'], 'plan-cache')
        images, runs, back = [], [], []
        for name, role in (('system', 'system.img'), ('vendor', 'vendor-emmc.img')):
            old = phone.read('%s/%s.img' % (EMMC_DIR, name))
            with open(self.release.image(role, cache, lambda text: None), 'rb') as image:
                new = image.read()
            assert len(old) == len(new)
            images.append((name, new, old))
            at = 0
            while at < len(new):
                size = min(self.CHUNK, len(new) - at)
                if new[at:at + size] != old[at:at + size]:
                    runs.append((name, at, new[at:at + size]))
                    back.append((name, at, old[at:at + size]))
                at += size
        installed = phone.manifest().split('\nrelease=')[1].split('\n')[0]
        self.put([('run %s %d %d' % (name, at, len(data)), data) for name, at, data in runs])
        self.files(pins)
        if way_back:
            undo = self.put([('run %s %d %d' % (name, at, len(data)), data) for name, at, data in back], keep=False)
            # the undo plan names the pieces of the stage it lies in, so its place is kept free before they are known
            self.lay_out(len(self.stage) + self.UNDO_SPACE)
            text = self.text(self.release.id, installed + ' standard', images, undo, old=True)
            self.lines.append('file undo.plan %d %d %s' % (len(text), len(self.stage), hashlib.sha256(text).hexdigest()))
            assert len(text) <= self.UNDO_SPACE
            self.stage += text + bytes(self.UNDO_SPACE - len(text))
        else:
            self.lay_out(len(self.stage))
        self.plan = self.text(installed, self.release.id + ' standard', images, self.lines)
        self.write()
        if taken:
            self.take()

    @classmethod
    def again(cls, phone, other):
        """The same update on a copy of the phone."""
        self = cls.__new__(cls)
        self.__dict__.update(other.__dict__)
        self.phone = phone
        self.program(other.work_folder)
        for name in ('common.sh', 'update.sh', 'step.sh', 'device-install.sh', 'firmware.sh', 'emmc.sh'):
            path = phone.path(AndroidUpdate.UPD + '/' + name)
            if os.path.exists(path):
                with open(path, encoding='utf-8') as source:
                    assert other.phone.root not in source.read()
        return self

    def put(self, parts, keep=True):
        lines = []
        for head, data in parts:
            lines.append('%s %d %s' % (head, len(self.stage), hashlib.sha256(data).hexdigest()))
            self.stage += data + bytes(-len(data) % 512)
        if keep:
            self.lines += lines
        return lines

    def files(self, pins):
        with open(os.path.join(INSTALLER, 'phone', 'update-files'), encoding='ascii') as listing:
            listed = [line.split() for line in listing if not line.startswith('#')]
        for name, place in listed:
            if place.startswith('release:'):
                data = self.release.data(name)
            elif name == 'radio-pins':
                data = ('# pins\n' + ''.join(pin + '\n' for pin in pins or fixture_pins())).encode()
            else:
                with open(os.path.join(INSTALLER, '..', place), encoding='utf-8') as source:
                    data = self.unrooted(source.read())
            self.put([('file %s %d' % (name, len(data)), data)])

    def lay_out(self, total):
        """Where the stage, of this many bytes, lies in userdata.img: four pieces, not in order."""
        quarter = total // 2048 * 512
        cuts = [0, quarter + 512, 2 * quarter, 3 * quarter + 1024, total]
        assert cuts == sorted(set(cuts)) and total < 20 * MIB, total
        starts = [40 * MIB, 4096, 90 * MIB, 20 * MIB + 512]
        self.total = total
        self.pieces = [(cuts[i], starts[i], cuts[i + 1] - cuts[i]) for i in range(4)]

    def text(self, before, after, images, runs, old=False):
        lines = ['BB2DROID-UPDATE 1', 'from ' + before, 'to ' + after, 'stage %d' % self.total]
        lines += ['piece %d %d %d' % piece for piece in self.pieces]
        lines += ['image %s %d %s' % (name, len(new), hashlib.sha256(was if old else new).hexdigest())
                  for name, new, was in images]
        lines += runs
        lines.append('end %d' % len(lines))
        return ''.join(line + '\n' for line in lines).encode('ascii')

    def write(self):
        with open(self.phone.path(EMMC_DIR + '/userdata.img'), 'r+b') as data:
            data.write(b'an ext4 file system')
            for stage, at, size in self.pieces:
                data.seek(at)
                data.write(self.stage[stage:stage + size])
        self.reach = max(at + size for _stage, at, size in self.pieces) + MIB
        self.userdata = self.phone.read(EMMC_DIR + '/userdata.img', self.reach)
        key = self.phone.read(KEY_FILE).split()[0].decode()
        digest, nonce, up = hashlib.sha256(self.plan).hexdigest(), 'ab' * 32, 900
        token = hashlib.sha256(('%s:next-update:%d:%s:%d:%s' % (key, up, digest, len(self.plan), nonce)).encode())
        with open(self.phone.path(EMMC_DIR + '/marker.img'), 'r+b') as marker:
            marker.seek(64 * 512)
            marker.write(self.plan)
            marker.seek(2 * 512)
            marker.write(('b2dnext v1 update up=%d plan=%s len=%d n=%s t=%s\n'
                          % (up, digest, len(self.plan), nonce, token.hexdigest())).encode().ljust(512, b'\0'))
        self.started()

    def take(self):
        """The folder update/ as the boot chooser makes it."""
        folder = self.phone.path(AndroidUpdate.UPD)
        os.mkdir(folder, 0o700)
        small = {line.split()[1]: line.split() for line in self.lines if line.startswith('file ')}
        for name in ('common.sh', 'update.sh'):
            _file, _name, size, at, _sum = small[name]
            self.phone.write(AndroidUpdate.UPD + '/' + name, bytes(self.stage[int(at):int(at) + int(size)]), 0o600)
        self.phone.write(AndroidUpdate.UPD + '/plan', self.plan, 0o600)
        for name, place in (('emmc-update', 'data'), ('sha256-file', 'data'), ('emmc-map', 'data'), ('emmc.map', 'state')):
            source = self.phone.path('%s/%s/%s' % (ADDON, place, name))
            shutil.copyfile(source, os.path.join(folder, name))
            os.chmod(os.path.join(folder, name), 0o700 if place == 'data' else 0o600)
        self.phone.write(AndroidUpdate.UPD + '/state', b'from=0.3.7-test\nto=0.3.8-test\nstate=ready\n', 0o600)


class Case(unittest.TestCase):
    maxDiff = None

    def phone(self, source='fresh'):
        phone = Phone(source)
        self.addCleanup(phone.remove)
        return phone

    def each(self, cases, work, name=str):
        """Run work(case) for every case, JOBS at a time, and report each as a subtest."""
        def guarded(case):
            try:
                work(case)
            except AssertionError as problem:
                return str(problem) or 'failed'
            except Exception:       # noqa: BLE001 - reported below, in the test's own thread
                return traceback.format_exc()
            return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as pool:
            results = list(pool.map(guarded, cases))
        for case, result in zip(cases, results):
            with self.subTest(case=name(case)):
                if result is not None:
                    self.fail(result)

    def assertSame(self, before, after, what):
        if 'dev/emmc/sd0' not in after:         # compared without the card
            before = {path: entry for path, entry in before.items() if path != 'dev/emmc/sd0'}
        self.assertEqual(fakephone.difference(before, after), [], what)

    def assertRefused(self, result, text=None):
        status, output = result
        self.assertEqual(status, 3, output)
        self.assertIn('REFUSED', output)
        if text:
            self.assertIn(text, output)


class FreshInstall(Case):
    def test_everything_is_in_place(self):
        root = W['installed']
        with open(os.path.join(root, ADDON, 'manifest')) as source:
            manifest = source.read().replace(root, '')
        self.assertIn('\nstate=installed\n', manifest)
        self.assertIn('\nrelease=0.1.0-test\n', manifest)
        chosen = releaselib.Release(W['release'], 'standard')
        for role, relative in (('sha256-file', 'data/sha256-file'), ('boot-chooser.sh', 'data/boot-chooser.sh'),
                               ('start.sh', 'init/start.sh'), ('handoff-loader', 'data/handoff-loader'),
                               ('pmem-object', 'data/pmem-object'), ('tzwdt-state', 'data/tzwdt-state'),
                               ('physmem-read', 'data/physmem-read'), ('boot.bundle', 'state/boot.bundle')):
            with open(os.path.join(root, ADDON, relative), 'rb') as placed:
                self.assertEqual(hashlib.sha256(placed.read()).hexdigest(), chosen.sha256(role), role)
            self.assertIn('file /%s/%s sha256=%s' % (ADDON, relative, chosen.sha256(role)), manifest)
        self.assertEqual(card_differences(root, W['release']), [])
        self.assertTrue(os.path.isdir(os.path.join(root, 'apps', make_fixture_release.DNAME)))
        self.assertFalse(os.path.exists(os.path.join(root, ADDON, 'state/disable')), 'the chooser is on')
        with open(os.path.join(root, ADDON, 'state/settings'), 'rb') as settings:
            self.assertIn(b'armed=0', settings.read())
        self.assertFalse(os.path.exists(os.path.join(root, ADDON, 'stage')), 'the stage folder is gone')
        self.assertFalse(os.path.exists(os.path.join(root, ADDON, 'lock')), 'the lock is released')
        self.assertFalse(os.path.exists(os.path.join(root, HOOK)), 'no hook without --with-autostart')
        self.assertTrue(os.stat(os.path.join(root, 'var/rootdata')).st_mode & 0o1000, 'sticky bit')
        self.assertEqual(os.stat(os.path.join(root, ADDON, 'manifest')).st_mode & 0o777, 0o600)
        self.assertIn('ERASED: THE WHOLE CARD', W['installed-output'])
        self.assertIn('open BlackBerry World once', W['installed-output'])
        self.assertNotIn('could not be released', W['installed-output'])

    def test_the_chooser_finds_what_it_needs(self):
        # The chooser does not make its run folder: without it a start of Android stops at the export.
        root = W['installed']
        self.assertTrue(os.path.isdir(os.path.join(root, 'var/rootdata/bb2droid')), 'the run folder')
        folder = os.stat(os.path.join(root, 'var/rootdata/bb2droid'))
        self.assertEqual(folder.st_mode & 0o7777, 0o755)
        self.assertRegex(self.manifest_of(root), r'(?m)^dir /var/rootdata/bb2droid created=1$')
        # its app service is started at the end of the installation and not only at the next start of BB10
        calls = W['installed-calls']
        self.assertEqual(calls[calls.index('sh -s finish') + 1], 'sh -s chooser-check')
        self.assertIn('Boot Chooser app on the BB10 home screen (its service is running)', W['installed-output'])
        self.assertNotIn('WARNING', W['installed-output'])
        self.assertTrue(os.path.isdir(os.path.join(root, 'pps/services/bb2droid')), 'the app channel')
        phone = self.phone('installed')
        status, output, _errors = phone.shell('sh /var/addons/bb2droid/data/boot-chooser.sh status')
        self.assertEqual(status, 0)
        self.assertIn('run folder (tzwdt state): OK', output)
        self.assertIn('serve: pid ', output)
        self.assertIn('chooser result=ok serve=running rundir=ok', '\n'.join(self.installed_log()))

    @staticmethod
    def manifest_of(root):
        with open(os.path.join(root, ADDON, 'manifest')) as source:
            return source.read().replace(root, '')

    @staticmethod
    def installed_log():
        folder = os.path.join(W['installed'] + '-config', 'logs')
        lines = []
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding='ascii') as log:
                lines += [line.split(' ', 1)[1] for line in log.read().splitlines()]
        return lines

    def test_the_table_is_written_last(self):
        puts = [call.split()[3:5] for call in W['installed-calls'] if ' put ' in call]
        self.assertEqual(puts[0], ['0', '1'], 'MiB 0 is zeroed first')
        self.assertEqual(puts[-1], ['0', '1'], 'and written with the table last')
        middle = [int(start) for start, _count in puts[1:-1]]
        self.assertEqual(middle, sorted(middle), 'one stream in rising order')
        self.assertTrue(middle and min(middle) > 0)
        self.assertFalse(any('skip=' in call for call in W['installed-calls']))

    def test_nothing_is_written_before_the_confirmation(self):
        before = W['installed-state']
        fresh = self.phone()
        for answer in ('', 'yes\n', 'erase card\n', 'ERASE CARD %d MIB\n' % CARD_MIB):
            self.assertRefused(fresh.install(stdin=answer), 'Not confirmed')
            self.assertEqual(W['fresh-state']['dev/emmc/sd0'], fresh.state()['dev/emmc/sd0'], 'card untouched')
            self.assertFalse(any(' put ' in call or 'card-begin' in call for call in fresh.calls()))
        self.assertEqual(fresh.install()[0], 0, 'and the run continues once confirmed')
        self.assertSame(before, fresh.state(), 'same end state as an uninterrupted installation')

    def test_dry_run_changes_nothing(self):
        phone = self.phone()
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('would be done (dry run)', output)
        self.assertSame(W['fresh-state'], phone.state(), 'dry run on an untouched phone')
        self.assertEqual(writing_calls(phone.calls()), [])


class WithoutApp(Case):
    """--without-app (fork): the chooser's own dialog at every start of BB10 is then the way to start Android
    without a root shell, so the installer turns it on (boot_dialog=1) through the chooser's `set`; without the
    option the setting is left alone."""

    @staticmethod
    def dialog(root):
        with open(os.path.join(root, ADDON, 'state', 'settings')) as settings:
            return re.findall(r'(?m)^boot_dialog=(.*)$', settings.read())

    @staticmethod
    def chooser_calls(root):
        path = os.path.join(root, ADDON, 'state', 'chooser-calls')
        if not os.path.exists(path):
            return []
        with open(path) as calls:
            return calls.read().split('\n')

    def test_the_dialog_at_boot_is_turned_on(self):
        phone = self.phone()
        before = phone.state()
        status, output = phone.install('--without-app', '--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('\ndialog    would be done (dry run)\n', output)
        self.assertSame(before, phone.state(), 'dry run')
        status, output = phone.install('--without-app')
        self.assertEqual(status, 0, output)
        for text in ('\napp       left out (--without-app)\n', '\ndialog    done\n',
                     'the installer sets boot_dialog=1 in its settings when the app is left out',
                     'boot-chooser.sh go'):
            self.assertIn(text, output)
        self.assertEqual(self.dialog(phone.root), ['1'])
        self.assertEqual(self.chooser_calls(phone.root).count('set boot_dialog 1'), 1)
        self.assertIn('step name=dialog result=done', '\n'.join(phone.logs()))
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is on')
        # a second run finds it on and asks the chooser nothing
        before = phone.state()
        status, output = phone.install('--without-app', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('\ndialog    already in place\n', output)
        self.assertEqual(self.chooser_calls(phone.root).count('set boot_dialog 1'), 1)
        self.assertSame(before, phone.state(), 'second run')

    def test_with_the_app_the_setting_is_left_alone(self):
        self.assertEqual(self.dialog(W['installed']), [])
        self.assertNotIn('set boot_dialog 1', self.chooser_calls(W['installed']))
        self.assertNotIn('\ndialog    ', W['installed-output'])
        # turned off by hand on a phone installed with the app: a later run without --without-app keeps it off
        phone = self.phone('installed')
        with open(phone.path(ADDON + '/state/settings'), 'a') as settings:
            settings.write('boot_dialog=0\n')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertEqual(self.dialog(phone.root), ['0'])


class SecondRun(Case):
    def test_second_run_changes_nothing(self):
        phone = self.phone('installed')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output)
        self.assertSame(W['installed-state'], phone.state(), 'second run')
        self.assertEqual(writing_calls(phone.calls()[len(W['installed-calls']):]), [])

    def test_dry_run_on_an_installed_phone(self):
        phone = self.phone('installed')
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertNotIn('would be done', output)
        self.assertSame(W['installed-state'], phone.state(), 'dry run')


# ssh as the Development Mode way in looks to the installer: checks the login and the helper, takes the command from
# the first line of standard input as the helper's root shell does (one byte at a time, so the rest stays for the
# command), runs it on the fake phone, and prints the status line the installer asked for. Its own exit status is
# always 0: whether the real helper passes its shell's status on is not known. The line must end with `exit`, and
# the fake leaves there as the root shell does: a line without it is refused, because a real root shell would
# read on and take what the command left unread for commands.
HELPER_SSH = """#!%s
import os, subprocess, sys
if sys.argv[-2:] != ['devuser@127.0.0.1', '/base/bin/__root']:
    sys.exit(97)
line = b''
while True:
    byte = os.read(0, 1)
    if not byte or byte == b'\\n':
        break
    line += byte
tail = b'; echo "BB2DROID-ROOT-EXIT $?"; exit'
if not line.endswith(tail):
    sys.exit(98)
done = subprocess.run([%r, line[:-len(tail)].decode()])
sys.stdout.buffer.write(b'BB2DROID-ROOT-EXIT %%d\\n' %% done.returncode)
"""


class RootHelper(Case):
    """The Development Mode way in: ssh as devuser, the root shell from a helper, the command on standard input."""

    def helper_phone(self, source='fresh', **config):
        phone = self.phone(source)
        folder = os.path.join(phone.root + '-bin')
        os.makedirs(folder)
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, 'ssh'), 'w') as ssh:
            ssh.write(HELPER_SSH % (sys.executable, os.path.join(HERE, 'fake-phone', 'ssh')))
        os.chmod(os.path.join(folder, 'ssh'), 0o755)
        key = os.path.join(folder, 'key')
        with open(key, 'w') as data:
            data.write('not read by the installer\n')
        values = dict(ssh_key=key, phone_address='127.0.0.1', host_address='127.0.0.1', login_user='devuser',
                      root_helper='/base/bin/__root')
        values.update(config)
        os.makedirs(phone.config, mode=0o700, exist_ok=True)
        with open(os.path.join(phone.config, 'config'), 'w') as text:
            text.write(''.join('%s=%s\n' % item for item in values.items()))
        os.chmod(os.path.join(phone.config, 'config'), 0o600)
        phone.env = {'BB2DROID_SSH': '', 'PATH': folder + os.pathsep + os.environ.get('PATH', '')}
        return phone

    def test_status_through_the_helper(self):
        phone = self.helper_phone('installed')
        status, output = phone.run('status', env=phone.env)
        self.assertEqual(status, 0, output)
        self.assertIn('root shell:        yes', output)
        self.assertNotIn('BB2DROID-ROOT-EXIT', output)

    def test_installation_through_the_helper_is_the_same(self):
        phone = self.helper_phone()
        status, output = phone.install(env=phone.env)
        self.assertEqual(status, 0, output)
        self.assertEqual(card_differences(phone.root, W['release']), [])
        self.assertSame(W['installed-state'], phone.state(), 'installation through the helper')

    def test_a_lost_connection_is_seen_through_the_helper(self):
        phone = self.helper_phone()
        phone.fail(r'sh -s prepare', 1, 'before')
        status, output = phone.install(env=phone.env)
        self.assertEqual(status, 4, output)
        self.assertIn('The connection to the phone failed', output)

    def test_login_and_helper_must_have_their_shape(self):
        for config in ({'login_user': 'dev user'}, {'root_helper': 'base/bin/__root'}, {'root_helper': '/a b'}):
            with self.subTest(config=config):
                phone = self.helper_phone('installed', **config)
                self.assertRefused(phone.run('status', env=phone.env))

    def test_a_shell_reads_a_piped_command_one_byte_at_a_time(self):
        # What the way in relies on, shown for the shell the tests use; on a phone it is still to be seen.
        target = os.path.join(W['work'], 'bytewise-%d' % os.getpid())
        data = bytes(range(256)) * 64
        _argv, head = transport.Phone(['ssh'], None, INSTALLER, helper='/base/bin/__root')._remote('cat > %s' % target)
        self.assertEqual(head, ('cat > %s; echo "BB2DROID-ROOT-EXIT $?"; exit\n' % target).encode())
        done = subprocess.run([SHELL], input=head + data, stdout=subprocess.PIPE, check=True)
        self.assertEqual(done.stdout, b'BB2DROID-ROOT-EXIT 0\n')
        with open(target, 'rb') as written:
            self.assertEqual(written.read(), data)
        os.remove(target)

    def test_data_the_command_left_unread_is_not_run(self):
        # A command that fails before it has read its data leaves the data on standard input. The root shell must
        # not read on and take it for commands: the line the installer sends ends with `exit`. Shown with the
        # shell the tests use and data that is a command, one that would make a file.
        phone = transport.Phone(['ssh'], None, INSTALLER, helper='/base/bin/__root')
        target = os.path.join(W['work'], 'left-unread-%d' % os.getpid())
        data = ('\n: > %s\n' % target).encode()
        for command, want in (('false', 1), ('sh -c "exit 3"', 3),
                              ('cat > %s/no-such-folder/file' % W['work'], None)):
            with self.subTest(command=command):
                argv, head = phone._remote(command)
                self.assertEqual(argv, ['ssh', '/base/bin/__root'])
                done = subprocess.run([SHELL], input=head + data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                status, output = phone._status(done.returncode, done.stdout)
                self.assertEqual(output, b'')
                self.assertNotIn(status, (0, 255))
                if want is not None:
                    self.assertEqual(status, want)
                self.assertFalse(os.path.exists(target), 'the shell ran what the command left unread')
        # The same line without its last word: this shell does run the data. That is what the word prevents.
        tail = b'; exit\n'
        self.assertTrue(head.endswith(tail))
        subprocess.run([SHELL], input=head[:-len(tail)] + b'\n' + data, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        self.assertTrue(os.path.exists(target), 'without exit the shell was expected to read on')
        os.remove(target)


class Service(Case):
    """The chooser's app service at the end of an installation."""

    def test_update_starts_the_service_again(self):
        phone = self.phone('installed')
        status, output = phone.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        calls = phone.read(ADDON + '/state/chooser-calls').decode().split('\n')
        # turned off for the update (which stops the service), turned on, started, asked
        after = calls[calls.index('disable'):]
        self.assertEqual([call for call in after if call in ('enable', 'serve', 'status')], ['enable', 'serve', 'status'])
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/serve.pid')))
        self.assertIn('(its service is running)', output)

    def test_a_chooser_the_user_turned_off_stays_off(self):
        phone = self.phone('installed')
        self.assertEqual(phone.shell('sh /var/addons/bb2droid/data/boot-chooser.sh disable')[0], 0)
        status, output = phone.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')))
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/serve.pid')), 'no service while turned off')
        self.assertIn('was turned off before this run and was left off', output)
        self.assertNotIn('its service is running', output)
        self.assertIn('chooser result=ok serve=off rundir=ok', '\n'.join(phone.logs()))

    def test_a_service_that_does_not_come_up_is_said(self):
        phone = self.phone()
        phone.knob('serve-fails', '')
        status, output = phone.install()
        self.assertEqual(status, 0, output)
        self.assertIn('did not start now', output)
        self.assertIn('restart the phone before you use the app', output)
        self.assertNotIn('its service is running', output)
        self.assertIn('chooser result=ok serve=stopped rundir=ok', '\n'.join(phone.logs()))

    def test_a_lock_that_cannot_be_released_is_said(self):
        phone = self.phone()
        # this phone's rm refuses the lock folder
        os.unlink(phone.path('bin/rm'))
        phone.write('bin/rm', b'#!/bin/sh\ncase "$*" in */lock) exit 1 ;; esac\nexec /bin/rm "$@"\n', 0o755)
        status, output = phone.install()
        self.assertEqual(status, 0, output)
        self.assertIn('The lock on the phone could not be released; the next run needs --break-lock', output)
        self.assertIn('unlock result=fail why=unlock', '\n'.join(phone.logs()))
        self.assertTrue(os.path.isdir(phone.path(ADDON + '/lock')))
        self.assertRefused(phone.install(stdin=''), '--break-lock')


# One fault per step of the installation. Each: (name, pattern of the phone command, which match, how it fails).
# `before`: the command never ran. `after`: it ran and its answer was lost. `half`: half of its input arrived.
FAULTS = (
    ('lock', r'^sh -s lock', 1, 'after'),
    ('prepare', r'^sh -s prepare', 1, 'after'),
    ('tools-upload', r'cat > \S+/stage/handoff-loader', 1, 'half'),
    ('tools-upload-last', r'cat > \S+/stage/manifest', 1, 'after'),
    ('tools-pre', r'^sh -s pre-files', 1, 'after'),
    ('tools-place', r'^sh -s install$', 1, 'half'),
    ('tools-placed', r'^sh -s install$', 1, 'after'),
    ('tools-done', r'^sh -s done-files', 1, 'before'),
    ('marker-key', r'^sh -s marker-key', 1, 'before'),
    ('firmware', r'^sh -s firmware', 1, 'before'),
    ('sticky', r'^sh -s sticky$', 1, 'after'),
    ('card-stage', r'cat > \S+/stage/card\.sh', 1, 'half'),
    ('card-begin', r'^sh -s card-begin', 1, 'after'),
    ('card-unmount', r'card\.sh unmount', 1, 'before'),
    ('card-zero', r'card\.sh put 0 1 ', 1, 'after'),
    ('card-data', r'card\.sh put 260 ', 1, 'half'),
    ('card-data-2', r'card\.sh put 264 ', 1, 'before'),
    ('card-table', r'card\.sh put 0 1 ', 2, 'before'),
    ('card-table-written', r'card\.sh put 0 1 ', 2, 'after'),
    ('card-done', r'^sh -s card-done', 1, 'before'),
    ('app-upload', r'cat > \S+/stage/boot-chooser\.bar', 1, 'half'),
    ('app-install', r'^sh -s app$', 1, 'after'),
    ('app-record', r'^sh -s app-record', 1, 'before'),
    ('hook', r'^sh -s hook-probe', 1, 'before'),
    ('finish', r'^sh -s finish', 1, 'before'),
    ('finished', r'^sh -s finish', 1, 'after'),
    ('wifi-bt-check', r'^sh -s check ', 1, 'before'),
    ('wifi-bt-stage', r'cat > \S+/stage/card\.sh', 2, 'half'),
    ('wifi-bt-compose', r'^sh -s compose ', 1, 'half'),
    ('wifi-bt-begin', r'^sh -s fw-begin', 1, 'after'),
    ('wifi-bt-write', r'card\.sh area ', 1, 'after'),
    ('wifi-bt-done', r'^sh -s fw-done', 1, 'before'),
    ('app-lock', r'^sh -s phone-lock', 1, 'before'),
)


class Resume(Case):
    def interrupted(self, fault, *arguments):
        _name, pattern, nth, mode = fault
        phone = self.phone()
        phone.fail(pattern, nth, mode)
        status, output = phone.install(*arguments)
        self.assertEqual(status, 4, output)
        self.assertIn('FAILED', output)
        phone.no_fail()
        return phone

    def test_resume_after_a_failure_in_each_step(self):
        def resume(fault):
            phone = self.interrupted(fault)
            # The lock of the interrupted run may be left (the connection was gone); that is said, not guessed.
            status, output = phone.install()
            if status == 3:
                self.assertIn('--break-lock', output)
                status, output = phone.install('--break-lock')
            self.assertEqual(status, 0, output)
            self.assertSame(W['installed-state'], phone.state(), 'state after resuming from ' + fault[0])
            self.assertEqual(card_differences(phone.root, W['release']), [])
        self.each(FAULTS, resume, lambda fault: fault[0])

    def test_uninstall_after_a_failure_in_each_step(self):
        def remove(fault):
            phone = self.interrupted(fault)
            status, output = phone.run('uninstall')
            if status == 3:
                self.assertIn('--break-lock', output)
                status, output = phone.run('uninstall', '--break-lock')
            self.assertEqual(status, 0, output)
            self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after removing from ' + fault[0])
        self.each(FAULTS, remove, lambda fault: fault[0])

    def test_app_installer_failure_then_resume(self):
        phone = self.phone()
        phone.knob('installer-fails', '')
        status, output = phone.install()
        self.assertEqual(status, 4, output)
        self.assertIn('Installing the Boot Chooser app failed', output)
        # the reason the phone-side script gave is said without --show-phone-output; the log has only the word
        self.assertIn('The phone-side script said: install job result=', output)
        self.assertIn('--show-phone-output', output)
        self.assertNotIn('CHOOSER ', output)
        self.assertNotIn('install job', '\n'.join(phone.logs()))
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser stays off until the end')
        phone.knob('installer-fails')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('card      already in place', output)
        self.assertSame(W['installed-state'], phone.state(), 'state after the app step succeeded')

    def test_lock(self):
        phone = self.phone('installed')
        os.mkdir(phone.path(ADDON + '/lock'))
        before = phone.state()
        self.assertRefused(phone.install(stdin=''), '--break-lock')
        self.assertRefused(phone.run('uninstall'), '--break-lock')
        self.assertSame(before, phone.state(), 'a held lock')
        status, output = phone.install('--break-lock', stdin='')
        self.assertEqual(status, 0, output)


class Uninstall(Case):
    def test_uninstall_after_a_full_installation(self):
        phone = self.phone('installed')
        card = phone.state()['dev/emmc/sd0']
        status, output = phone.run('uninstall', '--dry-run')
        self.assertEqual(status, 0, output)
        self.assertSame(W['installed-state'], phone.state(), 'uninstall --dry-run')
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing of bb2droid is left on the phone', output)
        self.assertIn("copies of BB10's Wi-Fi, Bluetooth and GPU files on the card cleared", output)
        self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after uninstall')
        # the card is left as it is, apart from the copies of the phone's Wi-Fi, Bluetooth and GPU files
        self.assertNotEqual(card, phone.state()['dev/emmc/sd0'])
        self.assertEqual(card_differences(phone.root, W['release']), [], 'the partitions are left as they are')
        self.assertIsNone(read_area(phone.root))
        with open(phone.path('dev/emmc/sd0'), 'rb') as data:
            data.seek(MIB)
            self.assertEqual(data.read(3 * MIB), bytes(3 * MIB), 'the firmware area is zeros')
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing on this phone was installed by this installer', output)
        self.assertSame(W['fresh-state'], phone.state(card=False), 'second uninstall')

    def test_interrupted_uninstall_is_run_again(self):
        def again(case):
            pattern, mode = case
            phone = self.phone('installed')
            phone.fail(pattern, 1, mode)
            status, output = phone.run('uninstall')
            self.assertEqual(status, 4, output)
            phone.no_fail()
            status, output = phone.run('uninstall')
            if status == 3:
                status, output = phone.run('uninstall', '--break-lock')
            self.assertEqual(status, 0, output)
            self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after the second uninstall')
        # `sh -s ` with nothing after the blank is device-remove.sh
        steps = (r'^sh -s un-begin', r'^sh -s hook-remove', r'^sh -s fw-state', r'card\.sh put 1 3 ', r'^sh -s fw-drop',
                 r'^sh -s un-sticky', r'^sh -s $', r'^sh -s un-dirs', r'^sh -s un-final')
        self.each([(pattern, mode) for pattern in steps for mode in ('before', 'after')], again,
                  lambda case: '%s %s' % case)

    def test_sticky_bit_that_was_already_set_is_kept(self):
        phone = self.phone()
        os.chmod(phone.path('var/rootdata'), 0o1777)
        before = phone.state(card=False)
        self.assertEqual(phone.install()[0], 0)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('the installer did not set it', output)
        self.assertSame(before, phone.state(card=False), 'phone after uninstall')

    def test_blank_card(self):
        phone = self.phone('installed')
        self.assertRefused(phone.run('uninstall', '--blank-card', stdin='yes\n'), 'Not confirmed')
        self.assertEqual(card_differences(phone.root, W['release']), [], 'card untouched without the phrase')
        status, output = phone.run('uninstall', '--blank-card', stdin='blank card %d MiB\n' % CARD_MIB)
        if status == 3:         # the refused run above left `state=removing`, not the lock
            self.fail(output)
        self.assertEqual(status, 0, output)
        self.assertIn('data blocks stay readable', output)
        layout = card_plan(W['release'])['layout']
        with open(phone.path('dev/emmc/sd0'), 'rb') as card:
            self.assertEqual(card.read(MIB), bytes(MIB), 'the table is gone')
            for part in parts_of(layout):
                card.seek(part['start_mib'] * MIB)
                self.assertEqual(card.read(MIB), bytes(MIB), 'start of a partition')
        self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after uninstall --blank-card')

    def test_blank_card_refuses_a_card_that_is_not_ours(self):
        phone = self.phone('installed')
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            card.seek(440)
            card.write(b'\x11\x22\x33\x44')
        before = phone.state()['dev/emmc/sd0']
        self.assertRefused(phone.run('uninstall', '--blank-card', stdin='blank card %d MiB\n' % CARD_MIB),
                           'not a bb2droid card')
        self.assertEqual(before, phone.state()['dev/emmc/sd0'])
        self.assertEqual(phone.run('uninstall')[0], 0)


class Hook(Case):
    FOREIGN = b'a hook somebody else placed\n'

    def test_foreign_hook_is_left_alone(self):
        for arguments in ((), ('--with-autostart',)):
            with self.subTest(arguments=arguments):
                phone = self.phone()
                phone.write(HOOK, self.FOREIGN, 0o755)
                phone.write(HOOK_COUNT, b'2\n', 0o600)     # a start count next to it is that hook's too
                before = phone.state(card=False)
                status, output = phone.install(*arguments)
                self.assertEqual(status, 0, output)
                self.assertIn('did not place is on the phone', output)
                self.assertEqual(phone.read(HOOK), self.FOREIGN)
                self.assertEqual(phone.read(HOOK_COUNT), b'2\n')
                self.assertRegex(phone.manifest(), r'(?m)^hook \S+ state=external')
                status, output = phone.run('uninstall')
                self.assertEqual(status, 0, output)
                self.assertIn('AUTOSTART HOOK LEFT IN PLACE', output)
                self.assertIn('an autostart hook', output.split('Still on the phone:')[1])
                self.assertEqual(phone.read(HOOK), self.FOREIGN)
                self.assertSame(before, phone.state(card=False), 'phone after uninstall')

    def test_hook_is_placed_only_on_request_and_removed_again(self):
        phone = self.phone()
        before = phone.state(card=False)
        status, output = phone.install('--with-autostart')
        self.assertEqual(status, 0, output)
        self.assertEqual(hashlib.sha256(phone.read(HOOK)).hexdigest(),
                         releaselib.Release(W['release'], 'standard').sha256('autostart-hook'))
        self.assertRegex(phone.manifest(), r'(?m)^hook \S+ state=placed')
        installed = phone.state()
        status, output = phone.install('--with-autostart', stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(installed, phone.state(), 'second run with the hook')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(installed, phone.state(), 'a run without the flag does not take the hook away')
        # two starts of BB10 that the boot chooser did not confirm: the hook keeps its start count
        self.assertEqual(phone.hook_start(), ('start', 1))
        self.assertEqual(phone.hook_start(), ('start', 2))
        counted = phone.state()
        status, output = phone.install('--with-autostart', stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(counted, phone.state(), 'a run with the hook in place leaves its start count')
        status, output = phone.run('uninstall', '--keep-hook', '--dry-run')
        self.assertEqual(status, 0, output)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('autostart hook removed', output)
        self.assertFalse(os.path.exists(phone.path(HOOK_COUNT)), 'the start count goes with the hook')
        self.assertIn('Nothing of bb2droid is left on the phone.', output)
        self.assertSame(before, phone.state(card=False), 'phone after uninstall')

    def test_hook_changed_since_the_installation_is_left(self):
        phone = self.phone()
        self.assertEqual(phone.install('--with-autostart')[0], 0)
        phone.write(HOOK, b'replaced after the installation\n', 0o755)
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('not the one this installer placed any more', output)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('AUTOSTART HOOK LEFT IN PLACE: the file is not the one the installer placed any more', output)
        self.assertEqual(phone.read(HOOK), b'replaced after the installation\n')
        self.assertFalse(os.path.exists(phone.path(ADDON)))

    def test_keep_hook(self):
        phone = self.phone()
        self.assertEqual(phone.install('--with-autostart')[0], 0)
        placed = phone.read(HOOK)
        self.assertEqual(phone.hook_start(), ('start', 1))
        status, output = phone.run('uninstall', '--keep-hook')
        self.assertEqual(status, 0, output)
        self.assertEqual(phone.read(HOOK), placed)
        self.assertEqual(phone.read(HOOK_COUNT), b'1\n', 'the start count stays with the hook it belongs to')
        self.assertIn('its start count', output.split('Still on the phone:')[1])

    def test_a_start_count_left_by_an_earlier_hook_is_deleted_when_placing(self):
        phone = self.phone()
        fresh = phone.state(card=False)
        phone.write(HOOK_COUNT, b'3\n', 0o600)
        self.assertEqual(phone.hook_start(), ('off', 3))
        status, output = phone.install('--with-autostart')
        self.assertEqual(status, 0, output)
        self.assertFalse(os.path.exists(phone.path(HOOK_COUNT)))
        self.assertEqual(phone.hook_start(), ('start', 1), 'the new hook does not start switched off')
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertSame(fresh, phone.state(card=False), 'phone after uninstall')

    def test_a_start_count_alone_is_named_as_left_over(self):
        phone = self.phone()
        phone.write(HOOK_COUNT, b'1\n', 0o600)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('left as it is: an autostart hook (libslog2.so.1 in the stock app sys.smartcardnfcdriver) or '
                      'its start count', output)
        self.assertEqual(phone.read(HOOK_COUNT), b'1\n')

    def test_failsafe_host_test(self):
        """The failsafe's own host test (bb10/autostart-hook/hosttest), run here so that it runs with this suite."""
        done = subprocess.run(['sh', os.path.join(HOOK_SOURCE, 'hosttest', 'run.sh'), os.path.join(W['work'], 'hook')],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = done.stdout.decode('utf-8', 'replace')
        self.assertEqual(done.returncode, 0, output)
        self.assertRegex(output.splitlines()[-1], r'^failsafe-test PASS=[1-9][0-9]* FAIL=0$', output)

    def test_interrupted_placing_is_finished(self):
        phone = self.phone('installed')
        phone.fail(r'^sh -s hook-place', 1, 'half')
        status, output = phone.install('--with-autostart', stdin='')
        self.assertEqual(status, 4, output)
        phone.no_fail()
        status, output = phone.install('--with-autostart', '--break-lock', stdin='')
        self.assertEqual(status, 0, output)
        self.assertRegex(phone.manifest(), r'(?m)^hook \S+ state=placed')
        self.assertEqual(phone.run('uninstall')[0], 0)
        self.assertFalse(os.path.exists(phone.path(HOOK)))

    def test_no_stock_app_no_hook(self):
        phone = self.phone()
        shutil.rmtree(phone.path(fakephone.STOCK_APP))
        before = phone.state()
        self.assertRefused(phone.install('--with-autostart'), 'sys.smartcardnfcdriver')
        self.assertSame(before, phone.state(), 'refused before any change')


class RadioFiles(Case):
    """BB10's own Wi-Fi, Bluetooth and GPU files: checked and copied on the phone into the card's firmware area."""
    ALL = radio(*SLOTS)

    def installed(self, change=None, *arguments, env=None):
        """A fresh phone, changed, then installed on: (phone, output)."""
        phone = self.phone()
        if change:
            change(phone)
        status, output = phone.install(*arguments, env=env)
        self.assertEqual(status, 0, output)
        return phone, output

    @staticmethod
    def link(phone, *variants):
        """BB10's links in /var/wlan to calibration files: one per variant named (none: no link)."""
        for name in os.listdir(phone.path('var/wlan')):
            if name.startswith('bcm_cfg'):
                os.unlink(phone.path('var/wlan/' + name))
        for number, variant in enumerate(variants):
            os.symlink(phone.path(fakephone.CAL % variant), phone.path('var/wlan/bcm_cfg%d.ini' % number))

    def test_the_files_are_in_the_firmware_area(self):
        self.assertEqual(read_area(W['installed']), self.ALL)
        log = '\n'.join(FreshInstall.installed_log())
        for slot in SLOTS:
            self.assertIn('fw-file name=%s state=ok' % slot, log)
        self.assertIn('step name=wifi-bt result=done', log)
        self.assertRegex(FreshInstall.manifest_of(W['installed']),
                         r'(?m)^firmware - state=written header=[0-9a-f]{64} area=[0-9a-f]{64}$')
        self.assertIn("BB10's own firmware files were copied on the phone", W['installed-output'])
        self.assertEqual(card_differences(W['installed'], W['release']), [], 'the partitions are as the plan says')
        calls = W['installed-calls']
        self.assertLess(calls.index(next(call for call in calls if call.startswith('sh -s card-done'))),
                        calls.index(next(call for call in calls if call.startswith('sh -s compose'))), 'after the card')
        self.assertLess(calls.index(next(call for call in calls if 'card.sh area' in call)),
                        calls.index('sh -s app'), 'before the app')

    def test_nothing_of_the_files_passes_through_the_computer(self):
        phone = self.phone()
        phone.knob('record-answers', '')
        status, output = phone.install()
        self.assertEqual(status, 0, output)
        self.assertEqual(read_area(phone.root), self.ALL)
        answers = phone.read('.fake/answers')
        self.assertIn(b'B2D fw-file name=wifi-fw state=ok', answers, 'the phone\'s answers were recorded')
        here = output.encode()
        for folder, _dirs, names in os.walk(phone.config):
            for name in names:
                with open(os.path.join(folder, name), 'rb') as data:
                    here += data.read()
        for path, data in fakephone.radio_files().items():
            middle = len(data) // 2
            for piece in (data[:64], data[middle:middle + 64], data[-64:]):
                self.assertNotIn(piece, answers, path)
                self.assertNotIn(piece, here, path)
        # The marker key went into the area as well, and nothing of it came back: not in an answer, not in the
        # output, not in a log or any other file of the computer, not in a command line.
        key = phone.read(KEY_FILE).split()[0]
        self.assertRegex(key, rb'^[0-9a-f]{64}$')
        self.assertEqual(read_area(phone.root, key=True)[KEY_SLOT], key + b'\n')
        self.assertIn(b'B2D fw-file name=marker-key state=ok', answers)
        for part in (key, key[:16], key[-16:]):
            self.assertNotIn(part, answers)
            self.assertNotIn(part, here)
            self.assertNotIn(part.decode(), '\n'.join(phone.calls()))
        self.assertFalse(any('/lib/firmware' in call or '/usr/lib/graphics' in call for call in phone.calls()),
                         'no command names a file of BB10')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/stage')), 'the copies on the phone are gone')

    def test_missing_file(self):
        cases = (('bt-patch', 'Bluetooth in Android runs without its patch file'),
                 ('wifi-fw', 'Wi-Fi will not work in Android'), ('wifi-cal', 'Wi-Fi will not work in Android'),
                 ('gpu-pm4p5', GPU_NOTE))

        def check(case):
            slot, text = case
            phone, output = self.installed(lambda phone: os.unlink(phone.path(SLOT_PATHS[slot] % 'classicrow_7'
                                                                              if slot == 'wifi-cal' else SLOT_PATHS[slot])))
            self.assertIn(text, output)
            self.assertIn('is not on the phone', output)
            self.assertEqual(read_area(phone.root), radio(*[other for other in SLOTS if other != slot]))
            self.assertIn('fw-file name=%s state=missing' % slot, '\n'.join(phone.logs()))
        self.each(cases, check, lambda case: case[0])

    def test_file_that_differs(self):
        def flip(phone):
            path = phone.path(SLOT_PATHS['wifi-fw'])
            data = bytearray(phone.read(SLOT_PATHS['wifi-fw']))
            data[100] ^= 1
            phone.write(SLOT_PATHS['wifi-fw'], bytes(data))
            self.assertEqual(os.path.getsize(path), len(self.ALL['wifi-fw']), 'same size, other content')

        def longer(phone):
            phone.write(SLOT_PATHS['bt-patch'], self.ALL['bt-patch'] + b'\0')

        for change, slot in ((flip, 'wifi-fw'), (longer, 'bt-patch')):
            with self.subTest(slot=slot):
                phone, output = self.installed(change)
                self.assertIn('is not the one of BB10 10.3.3.3216', output)
                self.assertEqual(read_area(phone.root), radio(*[other for other in SLOTS if other != slot]))
                self.assertIn('fw-file name=%s state=differs' % slot, '\n'.join(phone.logs()))

    def test_calibration_file_of_another_hardware_variant(self):
        # The stock image carries the calibration file of every variant; BB10 links to the one this phone needs.
        phone, output = self.installed(lambda phone: self.link(phone, 'classicna_7'))
        self.assertIn('fw-file name=wifi-cal state=differs', '\n'.join(phone.logs()))
        self.assertIn('another hardware variant', output)
        self.assertEqual(read_area(phone.root), radio('wifi-fw', 'bt-patch', 'gpu-pm4p5'))
        # once the installer knows that variant, its file is the one copied, not the one every phone carries
        known = {'B2D_TEST_CAL_VARIANTS': 'classicrow_7,classicna_7'}
        status, output = phone.install(stdin='', env=known)
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   done', output)
        self.assertEqual(read_area(phone.root), radio(*SLOTS, cal='classicna_7'))
        status, output = phone.install(stdin='', env=known)
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output)
        # with both known, a phone whose BB10 uses classicrow_7 still gets classicrow_7
        phone, output = self.installed(env=known)
        self.assertEqual(read_area(phone.root), self.ALL)

    def test_choice_of_bb10_not_known(self):
        for variants, state in (((), 'unknown'), (('classicrow_7', 'classicna_7'), 'unknown'),
                                (('classicrow_7', 'classicrow_7'), 'ok')):
            with self.subTest(links=variants):
                phone, output = self.installed(lambda phone: self.link(phone, *variants))
                self.assertIn('fw-file name=wifi-cal state=%s' % state, '\n'.join(phone.logs()))
                if state == 'unknown':
                    self.assertIn('could not be chosen', output)
                    self.assertEqual(read_area(phone.root), radio('wifi-fw', 'bt-patch', 'gpu-pm4p5'))
                else:
                    self.assertEqual(read_area(phone.root), self.ALL)

    def test_no_file_at_all(self):
        def none(phone):
            shutil.rmtree(phone.path('lib/firmware'))
            shutil.rmtree(phone.path(fakephone.GPU))
        phone, output = self.installed(none)
        self.assertEqual(read_area(phone.root), {})
        self.assertEqual(output.count('is not on the phone'), 4, output)

    def test_the_gpu_microcode_is_the_fourth_file(self):
        # A slot added at the end: the three files before it keep their offsets, and the file taken is the one of
        # its path, not one of the other microcode files of the same size next to it.
        with open(os.path.join(W['installed'], 'dev/emmc/sd0'), 'rb') as card:
            card.seek(MIB)
            header = card.read(4096).partition(b'end\n')[0].decode('ascii').splitlines()
        self.assertEqual(header[0], 'bb2droid-firmware-area 1')
        offset, lines = 4096, []
        for slot in SLOTS:
            data = self.ALL[slot]
            lines.append('%s %d %d %s' % (slot, offset, len(data), hashlib.sha256(data).hexdigest()))
            offset += (len(data) + 4095) // 4096 * 4096
        self.assertEqual(header[1:5], lines)
        self.assertEqual(header[4].split()[0], 'gpu-pm4p5', 'the fourth file')
        self.assertRegex(header[5], r'^marker-key %d 65 [0-9a-f]{64}$' % offset, 'then the marker key')
        self.assertEqual(len(header), 6)
        files = fakephone.radio_files()
        gpu = read_area(W['installed'])['gpu-pm4p5']
        self.assertEqual(gpu, files[SLOT_PATHS['gpu-pm4p5']])
        others = [path for path, slot in fakephone.RADIO_PATHS.items() if path.startswith(fakephone.GPU) and not slot]
        self.assertEqual(len(others), 4)
        for path in others:
            self.assertEqual(len(files[path]), len(gpu), path)
            self.assertNotEqual(files[path], gpu, path)

    def test_gpu_microcode_missing_or_different(self):
        def gone(phone):
            os.unlink(phone.path(SLOT_PATHS['gpu-pm4p5']))

        def flip(phone):
            data = bytearray(phone.read(SLOT_PATHS['gpu-pm4p5']))
            data[4000] ^= 1
            phone.write(SLOT_PATHS['gpu-pm4p5'], bytes(data))

        def other(phone):
            # another microcode file of the same GPU in its place
            phone.write(SLOT_PATHS['gpu-pm4p5'], phone.read(fakephone.GPU + 'pm4_microcode_a225.fw'))

        cases = ((gone, 'missing', 'is not on the phone'),
                 (flip, 'differs', 'on the phone is not the one of BB10 10.3.3.3216 that the installer knows'),
                 (other, 'differs', 'on the phone is not the one of BB10 10.3.3.3216 that the installer knows'))

        def check(case):
            change, state, said = case
            phone, output = self.installed(change)
            note = ('- The GPU microcode for Adreno 225 chips of patch level 5 '
                    '(/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw) %s, so it was not copied. %s'
                    % (said, GPU_NOTE))
            self.assertIn(note + '\n', output)
            self.assertEqual(output.count('GPU microcode'), 1, output)
            self.assertNotIn('Wi-Fi will not work', output)
            self.assertNotIn('Bluetooth in Android runs without', output)
            self.assertNotIn("BB10's own firmware files were copied", output, 'not all of them were')
            self.assertIn('wifi-bt   done', output)
            log = '\n'.join(phone.logs())
            self.assertIn('fw-file name=gpu-pm4p5 state=%s' % state, log)
            for slot in SLOTS[:3]:
                self.assertIn('fw-file name=%s state=ok' % slot, log)
            self.assertIn('step name=wifi-bt result=done', log)
            self.assertEqual(read_area(phone.root), radio(*SLOTS[:3]), 'the other three are written')
            headers = [area_header(root) for root in (phone.root, W['installed'])]
            self.assertEqual(headers[0][:4], headers[1][:4], 'the other three in the places they have with all four')
            # the marker key follows them, in the place the microcode would have
            self.assertRegex(headers[0][4], r'^marker-key %s 65 [0-9a-f]{64}$' % headers[1][4].split()[1])
            self.assertEqual(headers[0][5:], ['end'])
            self.assertRegex(phone.manifest(), r'(?m)^firmware - state=written ')
            # a second run with the file still not right changes nothing and says so again
            status, again = phone.install(stdin='')
            self.assertEqual(status, 0, again)
            self.assertIn('Nothing to do', again)
            self.assertIn(note + '\n', again)
        self.each(cases, check, lambda case: case[0].__name__)

    def test_pins_of_unknown_slots_are_refused(self):
        # firmware.sh takes pins for its four slots only; anything else ends the script before it reads a file. The
        # marker key's slot takes no pin: nobody but the phone knows the key
        phone = self.phone('installed')
        script = Sources('text').text('phone/common.sh') + Sources('text').text('phone/firmware.sh')
        good = ['%s=%s:%d' % (slot, sha256, size) for slot, entries in fakephone.radio_profile().items()
                for _variant, size, sha256 in entries]
        status, output, _errors = phone.shell('sh -s check ' + ' '.join(good), script.encode())
        self.assertEqual(status, 0, output)
        for slot in SLOTS + (KEY_SLOT,):
            self.assertIn('B2D fw-file name=%s state=ok\n' % slot, output)
        self.assertIn('B2D fw-check result=ok ', output)
        pin = good[-1].partition('=')[2]
        for wrong in ('marker-key=' + pin, 'gpu-pm4p6=' + pin, 'gpu=' + pin, 'gpu-pm4p5x=' + pin, 'GPU-PM4P5=' + pin, 'pm4p5=' + pin,
                      'gpu-pm4p5=' + pin[:-1] + 'x', 'gpu-pm4p5=' + pin.partition(':')[0]):
            for pins in ([wrong], good + [wrong]):
                status, output, _errors = phone.shell('sh -s check ' + ' '.join(pins), script.encode())
                self.assertEqual((status, output), (1, 'B2D fw-check result=fail why=usage\n'), wrong)

    # ---- the marker key's slot

    def test_the_marker_key_is_in_the_firmware_area(self):
        root = W['installed']
        with open(os.path.join(root, KEY_FILE), 'rb') as source:
            key = source.read()
        self.assertRegex(key, rb'^[0-9a-f]{64}\n$')
        self.assertEqual(read_area(root, key=True)[KEY_SLOT], key)
        log = '\n'.join(FreshInstall.installed_log())
        self.assertIn('fw-file name=marker-key state=ok', log)
        self.assertNotIn(key.strip().decode(), log)
        self.assertNotIn(key.strip().decode(), W['installed-output'])
        self.assertIn('- ' + installlib.KEY_COPIED + '\n', W['installed-output'])
        # the manifest's record names the header and the image that are on the card
        with open(os.path.join(root, 'dev/emmc/sd0'), 'rb') as card:
            card.seek(MIB)
            area = card.read(3 * MIB)
        header = area[:4096].rstrip(b'\0')
        self.assertIn('\nfirmware - state=written header=%s area=%s\n'
                      % (hashlib.sha256(header).hexdigest(), hashlib.sha256(area).hexdigest()),
                      FreshInstall.manifest_of(root))
        self.assertIn(('%s %d 65 %s\nend\n' % (KEY_SLOT, area.index(key), hashlib.sha256(key).hexdigest())).encode(), header)
        # the key is made before the area: the tools step, then the card, then this one
        calls = W['installed-calls']
        self.assertLess(calls.index('sh -s marker-key'),
                        calls.index(next(call for call in calls if call.startswith('sh -s compose'))))

    def test_the_script_never_shows_the_key(self):
        # What a shell prints with -x is what it holds in variables and passes as arguments.
        phone = self.phone('installed')
        key = phone.read(KEY_FILE).split()[0].decode()
        script = Sources('text').text('phone/common.sh') + Sources('text').text('phone/firmware.sh')
        pins = ' '.join('%s=%s:%d' % (slot, sha256, size) for slot, entries in fakephone.radio_profile().items()
                        for _variant, size, sha256 in entries)
        phone.shell('sh -s stage', (Sources('text').text('phone/common.sh') + Sources('text').text('phone/step.sh')).encode())
        for operation in ('check', 'compose'):
            for trace in ('', 'set -x\n'):
                status, output, errors = phone.shell('sh -s %s %s' % (operation, pins),
                                                     script.replace('\nmain "$@" < /dev/null', '\n%smain "$@" < /dev/null' % trace).encode())
                self.assertEqual(status, 0, output + errors)
                self.assertIn('B2D fw-file name=marker-key state=ok\n', output)
                self.assertEqual(bool(trace), 'fw_key' in errors, 'the trace is there when asked for')
                for text in (output, errors):
                    self.assertNotIn(key, text)
                    self.assertNotIn(key[:16], text)
        # compose leaves the key in the image only, for root alone, and not in a copy of its own
        self.assertEqual(sorted(os.listdir(phone.path(ADDON + '/stage'))), ['firmware.area'])
        self.assertEqual(os.stat(phone.path(ADDON + '/stage/firmware.area')).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(phone.path(ADDON + '/stage')).st_mode & 0o777, 0o700)

    def test_an_installation_from_before_the_key_slot_gets_it(self):
        # An installation whose area holds BB10's four files and no key, as every installer before this slot left
        # it. Running the installer again adds the key: the area is written, nothing else on the card or the phone.
        phone = self.phone('installed')
        old_area(phone)
        self.assertEqual(read_area(phone.root, key=True), self.ALL)
        outside = beyond_the_area(phone.root)
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        for step in ('tools', 'sticky', 'card', 'app'):
            self.assertRegex(output, r'(?m)^\s*%s\s+already in place' % step)
        self.assertIn('wifi-bt   done', output)
        self.assertIn('- ' + installlib.KEY_COPIED + '\n', output)
        self.assertIn('restart BB10 before the first start of Android', output)
        self.assertEqual(read_area(phone.root, key=True), dict(self.ALL, **{KEY_SLOT: phone.read(KEY_FILE)}))
        self.assertEqual(area_header(phone.root)[:5], area_header(W['installed'])[:5], 'the four files where they were')
        self.assertEqual(beyond_the_area(phone.root), outside, 'the partition table and every partition as they were')
        self.assertEqual(card_differences(phone.root, W['release']), [])
        written = writing_calls(phone.calls()[len(W['installed-calls']):])
        self.assertEqual([call for call in written if re.search(r'card\.sh (put|area)|^sh -s (install|marker-key|card-)', call)],
                         [call for call in written if 'card.sh area' in call], written)
        self.assertEqual(len([call for call in written if 'card.sh area' in call]), 1, written)
        ignored = (ADDON + '/manifest', ADDON + '/state/cancel')
        self.assertSame({path: entry for path, entry in W['installed-state'].items() if path not in ignored},
                        {path: entry for path, entry in phone.state().items() if path not in ignored},
                        'as a new installation')
        self.assertEqual(sorted(phone.manifest().splitlines()),
                         sorted(FreshInstall.manifest_of(W['installed']).splitlines()))
        status, output = phone.install(stdin='')
        self.assertIn('Nothing to do', output)
        self.assertNotIn('marker key', output)

    def test_a_dry_run_says_that_the_area_would_be_written(self):
        phone = self.phone('installed')
        old_area(phone)
        before = phone.state()
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   would be done (dry run)', output)
        self.assertSame(before, phone.state(), 'dry run')
        self.assertEqual(read_area(phone.root, key=True), self.ALL)

    def test_another_key_on_the_phone_is_written_to_the_area(self):
        # the key file was replaced (BB10's side set up anew by hand): the area follows the phone's file
        phone = self.phone('installed')
        phone.write(KEY_FILE, (FAKE_KEY + '\n').encode(), 0o600)
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   done', output)
        self.assertEqual(read_area(phone.root, key=True), dict(self.ALL, **{KEY_SLOT: (FAKE_KEY + '\n').encode()}))
        self.assertNotIn(FAKE_KEY, output)
        self.assertNotIn(FAKE_KEY, '\n'.join(phone.logs()))
        status, output = phone.install(stdin='')
        self.assertIn('Nothing to do', output)

    def test_a_key_file_in_another_form(self):
        # What the boot chooser takes as the key (the first word of the first line) is what goes into the area.
        for text in (FAKE_KEY, '  ' + FAKE_KEY + '  \n', FAKE_KEY + '\nsecond line\n', FAKE_KEY + ' more\n'):
            with self.subTest(text=text.replace(FAKE_KEY, 'KEY')):
                phone = self.phone('installed')
                phone.write(KEY_FILE, text.encode(), 0o600)
                status, output = phone.install(stdin='')
                self.assertEqual(status, 0, output)
                self.assertEqual(read_area(phone.root, key=True)[KEY_SLOT], (FAKE_KEY + '\n').encode())

    def test_a_key_file_that_is_no_key(self):
        said = '- ' + installlib.KEY_LOST % 'is not one line of 64 hex digits' + '\n'
        for text in ('', '\n' + FAKE_KEY + '\n', FAKE_KEY[:63] + '\n', FAKE_KEY + 'a\n', FAKE_KEY.upper() + '\n',
                     FAKE_KEY[:63] + 'g\n', FAKE_KEY[:32] + ' ' + FAKE_KEY[32:] + '\n'):
            with self.subTest(text=text.replace(FAKE_KEY, 'KEY')):
                phone = self.phone('installed')
                phone.write(KEY_FILE, text.encode(), 0o600)
                status, output = phone.install(stdin='')
                self.assertEqual(status, 0, output)
                self.assertIn('wifi-bt   done', output)
                self.assertIn(said, output)
                self.assertNotIn(installlib.KEY_COPIED, output)
                self.assertIn('fw-file name=marker-key state=differs', '\n'.join(phone.logs()))
                self.assertEqual(read_area(phone.root, key=True), self.ALL, 'BB10\'s files without a key')
                self.assertEqual(area_header(phone.root), area_header(W['installed'])[:5] + ['end'])
                status, output = phone.install(stdin='')
                self.assertIn('Nothing to do', output)
                self.assertIn(said, output)

    def test_a_key_file_that_is_gone_is_made_again_and_written(self):
        phone = self.phone('installed')
        old = phone.read(KEY_FILE)
        os.unlink(phone.path(KEY_FILE))
        status, output = phone.install(stdin=UPDATE)
        self.assertEqual(status, 0, output)
        new = phone.read(KEY_FILE)
        self.assertRegex(new, rb'^[0-9a-f]{64}\n$')
        self.assertNotEqual(new, old)
        self.assertEqual(read_area(phone.root, key=True)[KEY_SLOT], new)
        self.assertIn('- ' + installlib.KEY_COPIED + '\n', output)

    def test_uninstall_clears_the_key_from_the_card(self):
        phone = self.phone('installed')
        key = phone.read(KEY_FILE).strip()
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        with open(phone.path('dev/emmc/sd0'), 'rb') as card:
            card.seek(MIB)
            self.assertEqual(card.read(3 * MIB), bytes(3 * MIB))
            card.seek(0)
            self.assertNotIn(key, card.read(8 * MIB))

    def test_an_update_leaves_the_area(self):
        phone = self.phone('installed')
        status, output = phone.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   already in place', output)
        self.assertEqual(read_area(phone.root), self.ALL)
        self.assertFalse(any('card.sh area' in call for call in phone.calls()[len(W['installed-calls']):]))

    def test_an_installation_without_the_area_gets_it(self):
        # an installation made before this step existed: no record in the manifest, nothing in the area
        phone = self.phone('installed')
        manifest = phone.read(ADDON + '/manifest').decode()
        phone.write(ADDON + '/manifest', re.sub(r'(?m)^firmware .*\n', '', manifest).encode(), 0o600)
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            card.seek(MIB)
            card.write(bytes(3 * MIB))
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   done', output)
        self.assertIn('restart BB10 before the first start of Android', output)
        # the same as a new installation; the record is now the last line of the manifest, and the chooser, turned
        # off for the run and on again, leaves its cancel file
        ignored = (ADDON + '/manifest', ADDON + '/state/cancel')
        self.assertSame({path: entry for path, entry in W['installed-state'].items() if path not in ignored},
                        {path: entry for path, entry in phone.state().items() if path not in ignored},
                        'the area added to an earlier installation')
        self.assertEqual(sorted(phone.manifest().splitlines()),
                         sorted(FreshInstall.manifest_of(W['installed']).splitlines()))
        status, output = phone.install(stdin='')
        self.assertIn('Nothing to do', output)

    def test_changes_since_the_installation(self):
        def gone(phone):
            os.unlink(phone.path(SLOT_PATHS['bt-patch']))

        def damaged(phone):
            with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
                card.seek(MIB + 4096 + 10)
                byte = card.read(1)
                card.seek(MIB + 4096 + 10)
                card.write(bytes([byte[0] ^ 1]))

        def interrupted(phone):
            manifest = phone.read(ADDON + '/manifest').decode()
            phone.write(ADDON + '/manifest', manifest.replace('firmware - state=written', 'firmware - state=writing')
                        .encode(), 0o600)

        for change, expected in ((gone, radio('wifi-fw', 'wifi-cal', 'gpu-pm4p5')), (damaged, self.ALL),
                                 (interrupted, self.ALL)):
            with self.subTest(change=change.__name__):
                phone = self.phone('installed')
                change(phone)
                status, output = phone.install(stdin='')
                self.assertEqual(status, 0, output)
                self.assertIn('wifi-bt   done', output)
                self.assertEqual(read_area(phone.root), expected)
                self.assertRegex(phone.manifest(), r'(?m)^firmware - state=written ')

    def test_dry_run(self):
        phone = self.phone('installed')
        os.unlink(phone.path(SLOT_PATHS['bt-patch']))
        before = phone.state()
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('wifi-bt   would be done (dry run)', output)
        self.assertIn('Bluetooth in Android runs without its patch file', output)
        self.assertSame(before, phone.state(), 'dry run')

    def test_uninstall_without_the_card_or_with_another_card(self):
        def no_card(phone):
            os.unlink(phone.path('dev/emmc/sd0'))

        def other_card(phone):
            with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
                card.seek(440)
                card.write(b'\x11\x22\x33\x44')

        for change, text in ((no_card, 'the card is not in the phone'),
                             (other_card, 'the card in the phone is not a bb2droid card')):
            with self.subTest(change=change.__name__):
                phone = self.phone('installed')
                change(phone)
                status, output = phone.run('uninstall')
                self.assertEqual(status, 0, output)
                self.assertIn('WI-FI, BLUETOOTH AND GPU FILES LEFT ON THE CARD: ' + text, output)
                self.assertIn('Nothing of bb2droid is left on the phone', output)
                self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after uninstall')
                if change is other_card:
                    self.assertEqual(read_area(phone.root), self.ALL, 'a card that is not ours is not written')

    def test_the_lists_agree(self):
        """The profile's values are those of the stock paths (stage-wifi-firmware.sh, which knows the Wi-Fi and
        Bluetooth files) and of the device tree (all of them)."""
        sources = Sources('text')
        stage = sources.text('../tools/wifi-diagnostics/stage-wifi-firmware.sh')
        script = sources.text('phone/firmware.sh')
        self.assertEqual(tuple(profile.RADIO), SLOTS)
        self.assertEqual(profile.RADIO_SLOTS, SLOTS)
        self.assertIn('\nSLOTS="%s"\n' % ' '.join(SLOTS), script)
        for slot, entries in profile.RADIO.items():
            self.assertIn(slot, SLOTS)
            for variant, size, sha256 in entries:
                path = SLOT_PATHS[slot] % variant if slot == 'wifi-cal' else SLOT_PATHS[slot]
                if slot != 'gpu-pm4p5':
                    self.assertIn('\n%s|%s|' % (path, sha256), stage, slot)
                self.assertGreater(size, 0)
            if slot == 'gpu-pm4p5':
                self.assertIn('\nGFX=/%s\n' % fakephone.GPU.rstrip('/'), script)
                self.assertIn('"$GFX/%s"' % SLOT_PATHS[slot][len(fakephone.GPU):], script, slot)
                self.assertEqual([entry[0] for entry in entries], ['-'], 'one variant')
            elif slot != 'wifi-cal':
                self.assertIn('"$FWD/%s"' % SLOT_PATHS[slot][len('lib/firmware/'):], script, slot)
        # every Classic: the calibration files of the five variants in BB10's image, no two the same
        self.assertEqual([entry[0] for entry in profile.RADIO['wifi-cal']],
                         ['classicrow_7', 'classicna_7', 'classicatt_7', 'classicvzw_7', 'classicvzwnc_7'])
        self.assertEqual(len(set(entry[2] for entry in profile.RADIO['wifi-cal'])), 5)
        self.assertEqual(profile.radio_pins(), ['%s=%s:%d' % (slot, sha256, size) for slot in SLOTS
                                                for _variant, size, sha256 in profile.RADIO[slot]])
        tree = os.path.join(INSTALLER, '..', 'devices', 'classic', 'android', 'device', 'wifi')
        image = {'vendor/etc/wifi/bcmdhd_sta.bin': 'wifi-fw', 'vendor/etc/wifi/bcmdhd_apsta.bin': 'wifi-fw',
                 'vendor/etc/wifi/nvram_net.txt': 'wifi-cal', 'vendor/firmware/BCM4334B0.hcd': 'bt-patch'}
        checked = 0
        if os.path.exists(os.path.join(tree, 'proprietary-files-wifi.txt')):
            for line in sources.text(os.path.join(tree, 'proprietary-files-wifi.txt')).splitlines():
                if '|' in line and not line.startswith('#'):
                    path, sha256 = line.split('|')
                    self.assertIn(sha256, [entry[2] for entry in profile.RADIO[image[path]]], path)
                    checked += 1
        if os.path.exists(os.path.join(tree, 'q20-firmware.txt')):
            lines = sources.text(os.path.join(tree, 'q20-firmware.txt')).splitlines()
            listed = sorted(line for line in lines if line and not line.startswith('#'))
            self.assertEqual(listed, sorted('%s %s %d' % (slot, sha256, size) for slot in SLOTS
                                            for _variant, size, sha256 in profile.RADIO[slot]))
            checked += 1
        self.assertGreater(checked, 0, 'the device tree lists the files')


class GpuDriver(Case):
    """Fork: the Adreno user-space driver. No release carries its files; the installer fetches them from the
    build's pinned source, checks them against its profile, and has the phone put them, compressed, into the
    firmware area after BB10's own files. Removing bb2droid removes them with the area."""
    numbers = itertools.count(1)

    def source(self, change=None):
        """A fake source of its own (a folder), as the value of profile.GPU_DRIVER_SOURCE."""
        return fakephone.gpu_driver_source(os.path.join(W['work'], 'gpu-source-%d' % next(GpuDriver.numbers)), change)

    def env(self, source=None):
        return {'B2D_TEST_GPU_DRIVER': '1', 'B2D_TEST_GPU_SOURCE': source or self.source()}

    NOWHERE = 'file:///no/such/source/%s/%s'

    @staticmethod
    def driver_of(area):
        """{slot: bytes} of the driver in an area as read_area gives it: each slot unpacked."""
        return dict((slot, gzip.decompress(data)) for slot, data in (area or {}).items() if slot in GPU_SLOTS)

    def cache(self, phone):
        return os.path.join(phone.config, 'cache', 'gpu-driver')

    def test_fetched_checked_and_in_the_area(self):
        phone = self.phone()
        status, output = phone.install(env=self.env())
        self.assertEqual(status, 0, output)
        area = read_area(phone.root)
        self.assertEqual(dict((slot, area[slot]) for slot in SLOTS), radio(*SLOTS), "BB10's files are where they were")
        self.assertEqual(self.driver_of(area), fakephone.gpu_driver_files())
        self.assertEqual(list(area), list(SLOTS + GPU_SLOTS), 'the driver after BB10\'s files, in the order of the profile')
        self.assertIn('Fetching the GPU driver (10 files)', output)
        self.assertIn('GPU: the Adreno driver (10 files) was fetched from github.com/AdrianDC/proprietary_vendor_sony',
                      output)
        self.assertIn("its source states no licence that allows passing it on", output)
        log = [line.split(' ', 1)[1] for line in phone.logs()]
        text = '\n'.join(log)
        for slot in GPU_SLOTS:
            self.assertIn('fw-file name=%s state=offered' % slot, text)
            self.assertIn('fw-file name=%s state=ok' % slot, text)
        # the files are at hand before the first change on the phone
        steps = [line for line in log if line.startswith('step ') or line.startswith('lock ')]
        self.assertEqual(steps[0], 'step name=gpu-drv result=done', steps[:3])
        # kept on the computer, as fetched
        files = fakephone.gpu_driver_files()
        for slot, name, _path in fakephone.GPU_DRIVER:
            with open(os.path.join(self.cache(phone), name), 'rb') as kept:
                self.assertEqual(kept.read(), files[slot], name)
        self.assertFalse(os.path.exists(phone.path(ADDON + '/stage')), 'the uploads on the phone are gone')
        # again, with no source to fetch from: the cache serves, and nothing is to do
        status, output = phone.install(env=self.env(self.NOWHERE))
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output)
        self.assertNotIn('Fetching', output)
        self.assertEqual(self.driver_of(read_area(phone.root)), files)

    def emmc_phone(self):
        phone = self.phone()
        os.remove(phone.path('dev/emmc/sd0'))
        phone.knob('df-free-kb', '9000000\n')
        return phone

    def test_on_the_internal_storage(self):
        phone = self.emmc_phone()
        status, output = phone.install('--storage', 'emmc', stdin='', release='release-emmc', env=self.env())
        self.assertEqual(status, 0, output)
        area = read_area(phone.root, (EMMC_DIR + '/firmware.img', 0))
        self.assertEqual(self.driver_of(area), fakephone.gpu_driver_files())
        self.assertEqual(dict((slot, area[slot]) for slot in SLOTS), radio(*SLOTS))
        self.assertIn('written into the file firmware.img', output)

    def test_not_fetched_when_not_wanted(self):
        # --without-gpu-driver: no source is asked, the area holds BB10's files only, and the run says what that means
        phone = self.phone()
        status, output = phone.install('--without-gpu-driver', env=self.env(self.NOWHERE))
        self.assertEqual(status, 0, output)
        self.assertEqual(read_area(phone.root), radio(*SLOTS))
        self.assertIn('GPU: no driver was installed (--without-gpu-driver). Android renders in software', output)
        self.assertFalse(os.path.exists(self.cache(phone)))
        self.assertNotIn('gpu-drv', '\n'.join(phone.logs()))
        # a later run without the option adds the driver to the same area
        status, output = phone.install(env=self.env(), stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertEqual(self.driver_of(read_area(phone.root)), fakephone.gpu_driver_files())
        self.assertIn('wifi-bt   done', output)
        # the dev flavour, whose images usually carry the driver: nothing is fetched unless a folder is given
        phone = self.phone()
        status, output = phone.install('--flavour', 'dev', stdin='open to anyone with a cable\n' + ERASE,
                                       env=self.env(self.NOWHERE))
        self.assertEqual(status, 0, output)
        self.assertEqual(read_area(phone.root), radio(*SLOTS))
        self.assertNotIn('Adreno driver', output)
        self.assertNotIn('no driver was installed', output)
        self.assertNotIn('gpu-drv', output)
        # the two options together are a usage error
        status, output = phone.install('--without-gpu-driver', '--gpu-driver', W['work'], env=self.env())
        self.assertEqual(status, 2, output)

    def test_from_a_folder(self):
        files = fakephone.gpu_driver_files()
        for layout in ('names', 'source'):
            folder = os.path.join(W['work'], 'gpu-folder-%d' % next(GpuDriver.numbers))
            for slot, name, path in fakephone.GPU_DRIVER:
                target = os.path.join(folder, name if layout == 'names' else path)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, 'wb') as out:
                    out.write(files[slot])
            phone = self.phone()
            status, output = phone.install('--gpu-driver', folder, env=self.env(self.NOWHERE))
            self.assertEqual(status, 0, (layout, output))
            self.assertEqual(self.driver_of(read_area(phone.root)), files, layout)
            self.assertIn('GPU: the Adreno driver (10 files) was taken from %s' % folder, output)
            self.assertFalse(os.path.exists(self.cache(phone)), 'a folder given is not copied into the cache')
        # the dev flavour takes a folder too
        phone = self.phone()
        status, output = phone.install('--flavour', 'dev', '--gpu-driver', folder,
                                       stdin='open to anyone with a cable\n' + ERASE, env=self.env(self.NOWHERE))
        self.assertEqual(status, 0, output)
        self.assertEqual(self.driver_of(read_area(phone.root)), files)
        # a folder with a file that is not the expected one, or without one: refused, the phone untouched
        with open(os.path.join(folder, fakephone.GPU_DRIVER[3][2]), 'r+b') as out:
            out.write(b'x')
        phone = self.phone()
        before = phone.state()
        self.assertRefused(phone.install('--gpu-driver', folder, env=self.env(self.NOWHERE)),
                           'has no eglsubAndroid.so with the expected size and SHA-256')
        self.assertSame(before, phone.state(), 'a refused run changes nothing on the phone')

    def test_refused_before_the_phone_is_changed(self):
        def changed(files):
            files['adreno-sc'] = files['adreno-sc'][:-1] + b'!'

        def shorter(files):
            files['adreno-gsl'] = files['adreno-gsl'][:-10]

        def gone(files):
            del files['adreno-stl']
        cases = (('no source', self.NOWHERE, 'libEGL_adreno.so could not be fetched'),
                 ('a changed file', self.source(changed), 'libsc-a2xx.so fetched from'),
                 ('a shorter file', self.source(shorter), 'libgsl.so fetched from'),
                 ('a missing file', self.source(gone), 'libstlport.so could not be fetched'))
        for name, source, text in cases:
            with self.subTest(name):
                phone = self.phone()
                before = phone.state()
                result = phone.install(env=self.env(source))
                self.assertRefused(result, text)
                for advice in ('Nothing was changed on the phone', '--gpu-driver FOLDER', '--without-gpu-driver'):
                    self.assertIn(advice, result[1])
                self.assertSame(before, phone.state(), 'a refused run changes nothing on the phone')
                self.assertFalse(any(call.startswith('sh -s lock') or call.startswith('sh -s stage')
                                     for call in phone.calls()), 'no step that changes the phone began')
                kept = os.listdir(self.cache(phone)) if os.path.isdir(self.cache(phone)) else []
                self.assertFalse([entry for entry in kept if entry.endswith('.part')], kept)
                with open(os.path.join(phone.config, 'logs', sorted(os.listdir(os.path.join(phone.config, 'logs')))[-1])) as log:
                    self.assertIn('end result=refused why=gpu-driver', log.read())
        # a file that differs is not kept: the cache holds only files that match
        files = fakephone.gpu_driver_files()
        phone = self.phone()
        phone.install(env=self.env(self.source(changed)))
        for entry in os.listdir(self.cache(phone)):
            slot = next(slot for slot, name, _path in fakephone.GPU_DRIVER if name == entry)
            with open(os.path.join(self.cache(phone), entry), 'rb') as kept:
                self.assertEqual(kept.read(), files[slot], entry)
        self.assertNotIn('libsc-a2xx.so', os.listdir(self.cache(phone)))

    def test_dry_run_fetches_nothing(self):
        phone = self.phone()
        before = phone.state()
        status, output = phone.install('--dry-run', env=self.env())
        self.assertEqual(status, 0, output)
        self.assertIn('gpu-drv   would be done (dry run)', output)
        self.assertFalse(os.path.exists(self.cache(phone)), 'a dry run fetches nothing')
        self.assertSame(before, phone.state(), 'a dry run changes nothing')
        # on an installed phone whose area has no driver, a dry run says the firmware step would act
        phone = self.phone('installed')
        status, output = phone.install('--dry-run', env=self.env())
        self.assertEqual(status, 0, output)
        self.assertIn('gpu-drv   would be done (dry run)', output)
        self.assertIn('wifi-bt   would be done (dry run)', output)

    def test_uninstall_removes_the_driver(self):
        phone = self.phone()
        status, output = phone.install(env=self.env())
        self.assertEqual(status, 0, output)
        self.assertEqual(self.driver_of(read_area(phone.root)), fakephone.gpu_driver_files())
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIsNone(read_area(phone.root), 'the firmware area is cleared')
        with open(phone.path('dev/emmc/sd0'), 'rb') as card:
            card.seek(MIB)
            self.assertEqual(card.read(3 * MIB), bytes(3 * MIB), 'nothing of the driver is left on the card')
        self.assertNotIn('firmware', phone.read(ADDON + '/manifest').decode() if os.path.exists(phone.path(ADDON + '/manifest')) else '')
        # the internal storage: the file that held it is gone
        phone = self.emmc_phone()
        status, output = phone.install('--storage', 'emmc', stdin='', release='release-emmc', env=self.env())
        self.assertEqual(status, 0, output)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertFalse(os.path.exists(phone.path(EMMC_DIR + '/firmware.img')))

    def test_an_upload_that_is_not_the_file_stops_the_step(self):
        """The phone composes the area only from uploads that match the values the installer gave."""
        phone = self.phone('installed')
        slot = 'adreno-gsl'
        good = gzip.compress(fakephone.gpu_driver_files()[slot], 9, mtime=0)
        pin = '%s=%s:%d' % (slot, hashlib.sha256(good).hexdigest(), len(good))
        script = Sources('text').text('phone/common.sh') + Sources('text').text('phone/firmware.sh')

        def compose(upload):
            stage = phone.path(ADDON + '/stage')
            shutil.rmtree(stage, ignore_errors=True)
            os.makedirs(stage, mode=0o700)
            if upload is not None:
                with open(os.path.join(stage, 'gpu.' + slot), 'wb') as out:
                    out.write(upload)
            done = subprocess.run([sys.executable, os.path.join(HERE, 'fake-phone', 'ssh'), 'sh -s compose ' + pin],
                                  input=script.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, B2D_FAKE_ROOT=phone.root, B2D_FAKE_SH=SHELL))
            return done.stdout.decode('utf-8', 'replace'), os.path.exists(os.path.join(stage, 'firmware.area'))
        output, image = compose(good)
        self.assertIn('B2D fw-file name=%s state=ok' % slot, output)
        self.assertIn('B2D fw-compose result=ok', output)
        self.assertTrue(image)
        for name, upload in (('differs', good[:-1] + bytes([good[-1] ^ 1])), ('missing', None)):
            output, image = compose(upload)
            self.assertIn('B2D fw-file name=%s state=%s' % (slot, name), output, name)
            self.assertIn('B2D fw-compose result=fail why=staged-differs', output, name)
            self.assertFalse(image, 'no image is made: ' + name)

    def test_the_lists_agree(self):
        """One set of files and values: the installer's profile, the list Android checks the files against at
        boot (the device tree), the build's own list, and the build's pinned source."""
        tree = os.path.join(INSTALLER, '..', 'devices', 'classic')
        with open(os.path.join(tree, 'android-11', 'device', 'gpu-driver', 'q20-gpu-driver.txt'), encoding='utf-8') as source:
            listed = [line.split() for line in source if line.strip() and not line.startswith('#')]
        self.assertEqual([(slot, sha256, int(size), path) for slot, sha256, size, path in listed],
                         [(slot, sha256, size, path[len('vendor/'):]) for slot, _name, size, sha256, _commit, path
                          in profile.GPU_DRIVER])
        for slot, name, _size, _sha256, _commit, path in profile.GPU_DRIVER:
            self.assertEqual(name, os.path.basename(path), slot)
        with open(os.path.join(tree, 'android', 'graphics', 'proprietary-files-graphics.txt'), encoding='utf-8') as source:
            built = dict(line.strip().split('|') for line in source if '|' in line and not line.startswith('#'))
        for slot, _name, _size, sha256, _commit, path in profile.GPU_DRIVER:
            self.assertEqual(built.get(path), sha256, slot)
        # the source and its commits are those of fetch-blobs.sh; eglsubAndroid.so and libstlport.so come from
        # the later one, where the first is published with the build's own change already made
        with open(os.path.join(tree, 'android', 'graphics', 'fetch-blobs.sh'), encoding='utf-8') as source:
            fetch = source.read()
        self.assertEqual(profile.GPU_DRIVER_SOURCE,
                         '%s/%s/%%s/blue-common/proprietary/%%s' % (re.search(r'(?m)^RAW=(\S+)$', fetch).group(1),
                                                                   re.search(r'(?m)^SONY=(\S+)$', fetch).group(1)))
        original, later = (re.search(r'(?m)^%s=([0-9a-f]{40})$' % name, fetch).group(1) for name in ('C_ORIG', 'C_18'))
        for slot, name, _size, _sha256, commit, path in profile.GPU_DRIVER:
            want = later if name in ('eglsubAndroid.so', 'libstlport.so') else original
            self.assertEqual(commit, want, slot)
            if name != 'eglsubAndroid.so':
                self.assertIn('\n$%s %s\n' % ('C_18' if commit == later else 'C_ORIG', path), fetch, slot)
        self.assertIn('"$RAW/$SONY/$C_18/blue-common/proprietary/vendor/lib/egl/eglsubAndroid.so"', fetch)
        # the slots: the phone-side script, the log grammar and the fake phone name the same ones in the same order
        slots = tuple(entry[0] for entry in profile.GPU_DRIVER)
        self.assertIn('\nGPU_SLOTS="%s"\n' % ' '.join(slots), Sources('text').text('phone/firmware.sh'))
        self.assertEqual(slots, GPU_SLOTS)
        for slot in slots:
            self.assertTrue(b2dlog.valid('fw-file', {'name': slot, 'state': 'offered'}), slot)
        # the area holds them next to BB10's files: compressed as they are, within its 3 MiB with room to spare
        self.assertLess(sum(entry[2] for entry in profile.GPU_DRIVER), 4 * MIB)


class PhoneLock(Case):
    """The stock app installer answers no install job while the phone is locked; the app step asks first."""

    @staticmethod
    def lock(phone, state='passwordLocked'):
        phone.write('pps/services/navigator/state', (fakephone.NAVIGATOR % state).encode())

    def test_the_stock_installer_as_on_a_phone(self):
        phone = self.phone()
        self.lock(phone)
        bar = releaselib.Release(W['release'], 'standard').data('boot-chooser.bar')
        phone.write('var/rootdata/x.bar', bar)
        job = 'pps/system/installer/upd/current/job.boot-chooser.bar'
        phone.write(job, ('action::install\npackage_location::%s/var/rootdata/x.bar\nextras::\n' % phone.root).encode())
        self.assertEqual(phone.shell('/usr/bin/sleep 1')[0], 0)
        self.assertNotIn(b'result::', phone.read(job), 'no answer to an install while locked')
        self.lock(phone, 'notLocked')
        self.assertEqual(phone.shell('/usr/bin/sleep 1')[0], 0)
        self.assertIn(b'result::success', phone.read(job))
        self.lock(phone)
        phone.write(job, ('action::uninstall\npackage_id::%s\n' % make_fixture_release.PACKAGE_ID).encode())
        self.assertEqual(phone.shell('/usr/bin/sleep 1')[0], 0)
        self.assertIn(b'result::success', phone.read(job), 'an uninstall is answered while locked')

    def test_a_locked_phone_stops_before_the_app_and_continues(self):
        phone = self.phone()
        self.lock(phone)
        status, output = phone.install()
        self.assertRefused((status, output), 'The phone is locked')
        self.assertIn('run the same command again: it continues with the app', output)
        self.assertIn('Done so far:', output)
        self.assertIn('restart BB10', output)
        self.assertNotIn('sh -s app', phone.calls(), 'nothing was sent to the stock installer')
        self.assertFalse(os.path.exists(phone.path('apps/' + make_fixture_release.DNAME)))
        self.assertIn('\nstate=installing\n', phone.manifest())
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser stays off')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/lock')), 'the installer lock is released')
        self.assertEqual(card_differences(phone.root, W['release']), [])
        self.assertEqual(read_area(phone.root), radio(*SLOTS))
        self.assertIn('phone-lock result=ok state=locked', '\n'.join(phone.logs()))
        self.assertIn('end result=refused why=phone-locked', '\n'.join(phone.logs()))
        status, output = phone.run('status')
        self.assertEqual(status, 0, output)
        self.assertIn('phone lock:        LOCKED', output)
        self.lock(phone, 'notLocked')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('app       done', output)
        self.assertSame(W['installed-state'], phone.state(), 'unlocked and run again')

    def test_dry_run_on_a_locked_phone(self):
        phone = self.phone()
        self.lock(phone)
        before = phone.state()
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('The phone is locked: unlock it before you install', output)
        self.assertSame(before, phone.state(), 'dry run')

    def test_a_phone_that_locks_itself_during_the_app_step(self):
        phone = self.phone()
        phone.knob('lock-on-install', '')
        status, output = phone.install()
        self.assertEqual(status, 4, output)
        self.assertIn('locked itself while the Boot Chooser app was being installed', output)
        phone.knob('lock-on-install')
        self.lock(phone, 'notLocked')
        status, output = phone.install(stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(W['installed-state'], phone.state(), 'unlocked and run again')

    def test_lock_state_that_cannot_be_read(self):
        phone = self.phone()
        os.unlink(phone.path('pps/services/navigator/state'))
        status, output = phone.install()
        self.assertEqual(status, 0, output)
        self.assertIn('whether the phone is locked could not be read', output)
        expected = dict(W['installed-state'])
        del expected['pps/services/navigator/state']
        self.assertSame(expected, phone.state(), 'installed without the lock state')

    def test_an_installed_phone_is_removed_while_locked(self):
        phone = self.phone('installed')
        self.lock(phone)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing of bb2droid is left on the phone', output)
        self.lock(phone, 'notLocked')
        self.assertSame(W['fresh-state'], phone.state(card=False), 'phone after uninstall')


class Refusals(Case):
    """Each of these ends the run before anything on the phone or the card is changed."""

    def refused_unchanged(self, phone, text, *arguments):
        before = phone.state()
        calls = len(phone.calls())
        self.assertRefused(phone.install(*arguments), text)
        self.assertSame(before, phone.state(), 'refusal: ' + text)
        self.assertEqual(writing_calls(phone.calls()[calls:]), [])

    def test_old_hand_installed_layout(self):
        for relative in ('var/addons/q20boot/data', 'apps/org.q20porting.q20boot.testDev_x'):
            with self.subTest(layout=relative):
                phone = self.phone()
                os.makedirs(phone.path(relative))
                self.refused_unchanged(phone, 'before the project was renamed')
                before = phone.state()
                status, output = phone.run('uninstall')
                self.assertEqual(status, 0, output)
                self.assertSame(before, phone.state(), 'uninstall does not touch the old layout')

    def test_a_folder_of_the_older_tools_alone_is_not_the_older_layout(self):
        # /var/rootdata/q20t2 held the developer tools before the rename. By itself it starts nothing.
        phone = self.phone()
        os.makedirs(phone.path('var/rootdata/q20t2'))
        phone.write('var/rootdata/q20t2/left-over', b'x\n')
        before = phone.state()
        status, output = phone.run('status')
        self.assertEqual(status, 0, output)
        self.assertNotIn('older layout', output)
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(before, phone.state(), 'looked at only')

    def test_layout_placed_by_the_developer_scripts(self):
        phone = self.phone()
        phone.write(ADDON + '/data/boot-chooser.sh', b'#!/bin/sh\n', 0o755)
        self.refused_unchanged(phone, 'has no manifest')
        before = phone.state()
        self.assertRefused(phone.run('uninstall'), 'has no manifest')
        self.assertSame(before, phone.state(), 'uninstall without a manifest')

    def test_wrong_model_or_firmware(self):
        phone = self.phone()
        phone.write('proc/boot/bide-msm8x60', b'another build' * 10)
        self.refused_unchanged(phone, 'Unsupported phone or firmware')
        phone = self.phone()
        os.unlink(phone.path('proc/boot/trustzone-msm8x60'))
        self.refused_unchanged(phone, 'Unsupported phone or firmware')

    def test_firmware_of_the_same_size_with_other_content(self):
        phone = self.phone()
        data = bytearray(phone.read('proc/boot/bide-msm8x60'))
        data[100] ^= 1
        phone.write('proc/boot/bide-msm8x60', bytes(data))
        card = phone.state()['dev/emmc/sd0']
        self.assertRefused(phone.install(), 'Unsupported firmware')
        self.assertEqual(card, phone.state()['dev/emmc/sd0'], 'the card is not written')
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is off')
        self.assertIn('\nstate=installing\n', phone.manifest())
        self.assertEqual(phone.run('uninstall')[0], 0)
        self.assertFalse(os.path.exists(phone.path(ADDON)))

    def test_not_rooted(self):
        phone = self.phone()
        phone.knob('notroot', '')
        self.refused_unchanged(phone, 'not a root shell')
        phone = self.phone()
        os.unlink(phone.path('var/rootdata/install.sh'))
        self.refused_unchanged(phone, 'AutoRoot')

    def test_no_card(self):
        phone = self.phone()
        os.unlink(phone.path('dev/emmc/sd0'))
        self.refused_unchanged(phone, 'no microSD card')

    def test_small_card(self):
        phone = self.phone()
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            card.truncate(900 * MIB)
        card = phone.state()['dev/emmc/sd0']
        self.assertRefused(phone.install(stdin='erase card 900 MiB\n'), 'too small')
        self.assertEqual(card, phone.state()['dev/emmc/sd0'])
        self.assertFalse(any(' put ' in call or 'card-begin' in call for call in phone.calls()))
        self.assertEqual(phone.run('uninstall')[0], 0)
        self.assertFalse(os.path.exists(phone.path(ADDON)))

    def test_low_battery(self):
        phone = self.phone()
        phone.write('pps/services/BattMgr/status', (fakephone.BATTERY % (profile.MIN_BATTERY_PCT - 1)).encode())
        self.refused_unchanged(phone, 'Charge the phone')
        self.refused_unchanged(phone, 'Charge the phone', '--skip-check', 'space')
        os.unlink(phone.path('pps/services/BattMgr/status'))
        self.refused_unchanged(phone, '--skip-check battery')
        status, output = phone.install('--skip-check', 'battery', '--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        phone.write('pps/services/BattMgr/status', (fakephone.BATTERY % profile.MIN_BATTERY_PCT).encode())
        status, output = phone.install('--dry-run', stdin='')
        self.assertEqual(status, 0, output)

    def test_little_free_space(self):
        phone = self.phone()
        phone.knob('df-free-kb', '%d\n' % (profile.MIN_FREE_KB - 1))
        self.refused_unchanged(phone, 'Free space')
        phone.knob('df-fails', '')
        self.refused_unchanged(phone, '--skip-check space')
        status, output = phone.install('--skip-check', 'space', '--dry-run', stdin='')
        self.assertEqual(status, 0, output)

    def test_start_of_android_in_progress(self):
        phone = self.phone('installed')
        # the chooser records the process that runs a start; this process stands in for it
        phone.write(ADDON + '/state/run.pid', b'%d\n' % os.getpid(), 0o600)
        self.refused_unchanged(phone, 'in the middle of starting Android')

    def test_card_that_cannot_be_unmounted(self):
        phone = self.phone()
        phone.knob('umount-fails', '')
        card = phone.state()['dev/emmc/sd0']
        self.assertRefused(phone.install(), 'could not be unmounted')
        self.assertEqual(card, phone.state()['dev/emmc/sd0'], 'a mounted card is not written')
        phone.knob('umount-fails')
        status, output = phone.install()
        self.assertEqual(status, 0, output)
        self.assertSame(W['installed-state'], phone.state(), 'state after the card could be unmounted')


class ReleaseChecks(Case):
    """A release folder that does not match release.json is refused before the phone is contacted."""

    def broken(self, change):
        folder = os.path.join(W['work'], 'broken-%d' % id(change))
        shutil.copytree(W['release'], folder)
        self.addCleanup(shutil.rmtree, folder, True)
        change(folder)
        phone = self.phone()
        status, output = phone.run('install', '--release', folder, stdin=ERASE)
        self.assertEqual(status, 3, output)
        self.assertEqual(phone.calls(), [], 'the phone was not contacted')
        self.assertSame(W['fresh-state'], phone.state(), 'release refused')
        return output

    @staticmethod
    def edit_json(folder, change):
        import json
        path = os.path.join(folder, 'release.json')
        with open(path) as source:
            description = json.load(source)
        change(description)
        with open(path, 'w') as target:
            json.dump(description, target)

    def test_emmc_fence_entries(self):
        """Fork: release.json may say how many entries the write fence of the release's kernel takes. A number in
        range is taken and the release installs as before; anything else, and any other new key, refuses it."""
        self.assertIsNone(releaselib.Release(W['release'], 'standard').emmc_fence_entries, 'a release that does not say')
        for value in (1, 64, 256, releaselib.MAX_FENCE_ENTRIES):
            folder = os.path.join(W['work'], 'fence-%d' % value)
            shutil.copytree(W['release'], folder)
            self.addCleanup(shutil.rmtree, folder, True)
            self.edit_json(folder, lambda d, value=value: d.update(emmc_fence_entries=value))
            self.assertEqual(releaselib.Release(folder, 'standard').emmc_fence_entries, value)
            self.assertEqual(releaselib.Release(folder, 'dev').emmc_fence_entries, value)
        phone = self.phone()
        status, output = phone.install(release='release', stdin=ERASE)
        self.assertEqual(status, 0, output)
        W['fence-256'] = folder = os.path.join(W['work'], 'fence-256')
        status, output = phone.install(release='fence-256', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output, 'the same files: the new key changes nothing on a card')
        # (the changes are kept in a list: broken() names its folder after the function it is given)
        values = (0, -1, releaselib.MAX_FENCE_ENTRIES + 1, True, '256', 64.0, None, [64])
        changes = [lambda folder, value=value: self.edit_json(folder, lambda d: d.update(emmc_fence_entries=value))
                   for value in values]
        for value, change in zip(values, changes):
            self.assertIn('emmc_fence_entries is not a number of entries', self.broken(change), repr(value))
        output = self.broken(lambda folder: self.edit_json(folder, lambda d: d.update(emmc_fence=64)))
        self.assertIn('does not have exactly the keys of schema 1', output)

    def test_asset_hash_mismatch(self):
        def flip(folder):
            with open(os.path.join(folder, 'handoff-loader'), 'r+b') as asset:
                first = asset.read(1)
                asset.seek(0)
                asset.write(bytes([first[0] ^ 1]))
        self.assertIn('handoff-loader', self.broken(flip))

    def test_image_hash_mismatch(self):
        def flip(folder):
            with open(os.path.join(folder, 'system-standard.img'), 'r+b') as asset:
                asset.seek(MIB)
                asset.write(b'\xff')
        self.assertIn('system-standard.img', self.broken(flip))

    def test_asset_size_mismatch(self):
        def longer(folder):
            with open(os.path.join(folder, 'start.sh'), 'ab') as asset:
                asset.write(b'\n')
        self.assertIn('start.sh', self.broken(longer))

    def test_missing_asset(self):
        self.assertIn('boot.bundle', self.broken(lambda folder: os.unlink(os.path.join(folder, 'boot-standard.bundle'))))

    def test_missing_description(self):
        self.broken(lambda folder: os.unlink(os.path.join(folder, 'release.json')))

    def test_description_that_names_a_path(self):
        def outside(description):
            description['assets'][0]['file'] = '../release/sha256-file'
        self.broken(lambda folder: self.edit_json(folder, outside))

    def test_unknown_role(self):
        # The hardware test app is inside the images; a separate file for it is no role of a release,
        # whichever flavour names it.
        def app_file(description):
            hook = next(asset for asset in description['assets'] if asset['role'] == 'autostart-hook')
            description['assets'].append(dict(hook, role='hwtest-app', flavours=['dev']))
        self.assertIn('unknown role', self.broken(lambda folder: self.edit_json(folder, app_file)))

    def test_unknown_schema(self):
        self.broken(lambda folder: self.edit_json(folder, lambda description: description.update(schema=2)))

    def test_what_the_boot_bundle_opens(self):
        hardened, opened = make_fixture_release.HARDENED, make_fixture_release.OPEN
        for folder, flavour, facts, shell, is_open in (
                (W['release'], 'standard', None, False, False), (W['release'], 'dev', None, True, True),
                (W['hardened'], 'dev', hardened, False, False), (W['open'], 'dev', opened, True, True)):
            chosen = releaselib.Release(folder, flavour)
            self.assertEqual((chosen.boot, chosen.usb_root_shell(), chosen.open_on_usb()), (facts, shell, is_open))
        # the debug ramdisk alone leaves the phone open (adb as root without asking), without a serial port
        self.assertTrue(releaselib.open_on_usb('dev', dict(hardened, ramdisk_debug=True)))
        self.assertTrue(releaselib.open_on_usb('standard', dict(hardened, usb_root_shell=True)))
        for wrong in ({'dev': True}, {'dev': dict(hardened, usb_root_shell=0)}, {'dev': dict(hardened, more=1)},
                      {'dev': dict(hardened, selinux='off')}, {'other': hardened}, [hardened],
                      {'dev': {'usb_root_shell': False}}):
            change = lambda folder, wrong=wrong: self.edit_json(    # noqa: E731
                folder, lambda description: description.update(boot=wrong))
            self.assertIn('boot is malformed', self.broken(change))
            shutil.rmtree(os.path.join(W['work'], 'broken-%d' % id(change)))    # the next one may get the same name


class Manifest(Case):
    def tampered(self, change, mode=0o600):
        phone = self.phone('installed')
        text = phone.read(ADDON + '/manifest').decode()
        phone.write(ADDON + '/manifest', change(text, phone.root).encode(), mode)
        before = phone.state()
        calls = len(phone.calls())
        self.assertRefused(phone.run('uninstall'), 'not one this installer wrote')
        self.assertRefused(phone.install(stdin=''), 'not one this installer wrote')
        self.assertRefused(phone.run('uninstall', '--break-lock'), 'not one this installer wrote')
        self.assertSame(before, phone.state(), 'tampered manifest')
        self.assertEqual(writing_calls(phone.calls()[calls:]), [])

    def test_path_outside_the_installation(self):
        self.tampered(lambda text, root: text + 'file %s/var/rootdata/install.sh sha256=- mode=755 done=1\n' % root)
        self.tampered(lambda text, root: text + 'dir %s/var/addons created=1\n' % root)
        self.tampered(lambda text, root: text + 'dir %s/var/rootdata/bb2droid/../../addons created=1\n' % root)
        self.tampered(lambda text, root: text.replace('%s/var/rootdata/bb2droid-install' % root, '%s/accounts' % root))

    def test_unknown_line(self):
        self.tampered(lambda text, root: text + 'run rm -rf /\n')
        self.tampered(lambda text, root: text.replace('manifest=1', 'manifest=2'))
        self.tampered(lambda text, root: text.replace('state=installed', 'state=whatever'))

    def test_hook_record_pointing_elsewhere(self):
        self.tampered(lambda text, root: text + 'hook %s/var/rootdata/install.sh state=placed sha256=%s\n'
                      % (root, '0' * 64))

    def test_permissions(self):
        self.tampered(lambda text, root: text, 0o644)

    def test_empty(self):
        self.tampered(lambda text, root: '')


class Marked(Case):
    def marked(self):
        """An installed phone whose card holds a mark in the BB10 partition and one in the Android user data."""
        phone = self.phone('installed')
        layout = card_plan(W['release'])['layout']
        self.places = [part['start_mib'] * MIB + 2048 for part in parts_of(layout) if part['n'] in (1, 4)]
        self.assertEqual(len(self.places), 2)
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            for place in self.places:
                card.seek(place)
                card.write(b'kept across an update')
        return phone

    def marks(self, phone):
        with open(phone.path('dev/emmc/sd0'), 'rb') as card:
            found = []
            for place in self.places:
                card.seek(place)
                found.append(card.read(21) == b'kept across an update')
        return found


class Update(Marked):
    def test_update_keeps_user_data(self):
        phone = self.marked()
        card = phone.state()['dev/emmc/sd0']
        self.assertRefused(phone.install(release='release2', stdin=ERASE), 'Not confirmed')
        self.assertEqual(card, phone.state()['dev/emmc/sd0'], 'card untouched without the phrase')
        status, output = phone.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertIn('KEPT: the BB10 partition of the card and the Android user data', output)
        self.assertEqual(self.marks(phone), [True, True])
        differing = card_differences(phone.root, W['release2'])
        self.assertTrue(all(what.split()[0] in ('p1', 'p4') for what in differing), differing)
        puts = [call.split()[3] for call in phone.calls() if ' put ' in call]
        self.assertEqual(puts[len([c for c in W['installed-calls'] if ' put ' in c]):], ['264'], 'only vendor changed')
        self.assertIn('\nrelease=0.2.0-test\n', phone.manifest())
        self.assertIn('set armed 0', phone.read(ADDON + '/state/chooser-calls').decode(), 'back to rehearsal mode')
        self.assertIn('rehearsal', output)
        self.assertFalse(any(' put 0 ' in call for call in phone.calls()[len(W['installed-calls']):]),
                         'the table is not touched')
        after = phone.state()
        status, output = phone.install(release='release2', stdin='')
        self.assertEqual(status, 0, output)
        self.assertSame(after, phone.state(), 'second run of the update')

    def test_interrupted_update_still_keeps_user_data(self):
        def update(mode):
            phone = self.marked()
            phone.fail(r'card\.sh put 264 ', 1, mode)
            status, output = phone.install(release='release2', stdin=UPDATE)
            self.assertEqual(status, 4, output)
            phone.no_fail()
            self.assertRegex(phone.manifest(), r'(?m)^card - state=updating ')
            self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is off meanwhile')
            if mode != 'after':     # (after: the range is on the card, so nothing is left to confirm)
                self.assertRefused(phone.install(release='release2', stdin=ERASE), 'Not confirmed')
            status, output = phone.install(release='release2', stdin=UPDATE)
            self.assertEqual(status, 0, output)
            self.assertEqual(self.marks(phone), [True, True])
            self.assertRegex(phone.manifest(), r'(?m)^card - state=written ')
            self.assertFalse(os.path.exists(phone.path(ADDON + '/state/disable')))
        self.each(('before', 'half', 'after'), update)

    def test_wipe_data(self):
        phone = self.marked()
        status, output = phone.install('--wipe-data', stdin=ERASE)
        self.assertEqual(status, 0, output)
        self.assertEqual(self.marks(phone), [False, False])
        self.assertEqual(card_differences(phone.root, W['release']), [])

    def test_other_signing_certificate(self):
        phone = self.marked()
        before = phone.state()['dev/emmc/sd0']
        dev = 'open to anyone with a cable\n'
        self.assertRefused(phone.install('--flavour', 'dev', stdin=dev + UPDATE), 'another certificate')
        output = phone.install('--flavour', 'dev', stdin=dev + UPDATE)[1]
        self.assertIn('--wipe-android-data (erases only the Android user data', output)
        self.assertIn('--wipe-data (erases the whole card, the BB10 partition included)', output)
        self.assertEqual(before, phone.state()['dev/emmc/sd0'])
        status, output = phone.install('--flavour', 'dev', '--wipe-data', stdin=dev + ERASE)
        self.assertEqual(status, 0, output)
        self.assertEqual(card_differences(phone.root, W['release'], 'dev'), [])
        self.assertIn('\nflavour=dev\n', phone.manifest())

    def test_update_says_when_the_card_holds_user_data(self):
        note = 'different set of system apps'
        phone = self.marked()
        status, output = phone.install('--dry-run', release='release2', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn(note, output)
        status, output = phone.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertEqual(len([line for line in output.splitlines() if note in line]), 1, output)
        self.assertIn('--wipe-android-data', [line for line in output.splitlines() if note in line][0])
        blank = self.phone('installed')         # the user data of a card nothing has started from is blank
        status, output = blank.install(release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertNotIn(note, output)

    def test_dev_flavour_needs_its_own_confirmation(self):
        phone = self.phone()
        self.assertRefused(phone.install('--flavour', 'dev', stdin=ERASE), 'Not confirmed')
        self.assertEqual(phone.calls(), [], 'the phone was not contacted')

    def test_card_with_another_layout_or_foreign_content(self):
        phone = self.phone('installed')
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            card.seek(446 + 8)
            card.write(b'\x00\x10\x00\x00')     # the first partition starts elsewhere
        self.assertRefused(phone.install(stdin=UPDATE), 'Not confirmed')
        status, output = phone.install(stdin=ERASE)
        self.assertEqual(status, 0, output)
        self.assertEqual(card_differences(phone.root, W['release']), [])


class WipeAndroidData(Marked):
    """--wipe-android-data: the start of the user-data partition is zeroed, system and vendor are replaced as in
    an update, the partition table and the BB10 partition are not written."""

    def setUp(self):
        layout = card_plan(W['release'])['layout']
        (data,) = [part for part in parts_of(layout) if part['n'] == 4]
        (bb10,) = [part for part in parts_of(layout) if part['n'] == 1]
        self.data_start, self.bb10 = data['start_mib'], bb10
        self.phrase = 'erase android data %d MiB\n' % data['mib']
        self.assertLess(data['mib'], CARD_MIB)

    def kept(self, phone):
        """SHA-256 of the first MiB (partition table) and of the whole BB10 partition."""
        with open(phone.path('dev/emmc/sd0'), 'rb') as card:
            table = hashlib.sha256(card.read(MIB)).hexdigest()
            card.seek(self.bb10['start_mib'] * MIB)
            return table, hashlib.sha256(card.read(self.bb10['mib'] * MIB)).hexdigest()

    def puts(self, phone):
        """Where the card was written since the first installation: the MiB positions, in order."""
        return [call.split()[3] for call in phone.calls()[len(W['installed-calls']):] if ' put ' in call]

    def test_only_the_user_data_is_erased(self):
        phone = self.marked()
        card, kept = phone.state()['dev/emmc/sd0'], self.kept(phone)
        status, output = phone.install('--wipe-android-data', '--dry-run', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('1 MiB would be written; the Android user data', output)
        self.assertIn('would be erased', output)
        for wrong in (UPDATE, ERASE, 'erase android data\n', self.phrase.upper(), ''):
            self.assertRefused(phone.install('--wipe-android-data', stdin=wrong), 'Not confirmed')
            self.assertEqual(card, phone.state()['dev/emmc/sd0'], 'card untouched without the phrase')
        self.assertEqual(self.puts(phone), [])
        status, output = phone.install('--wipe-android-data', stdin=self.phrase)
        self.assertEqual(status, 0, output)
        self.assertIn('ERASED: the Android user data (partition 4, ', output)
        self.assertIn('KEPT: the partition table and the BB10 partition of the card', output)
        self.assertIn('To continue, type exactly:  ' + self.phrase.strip(), output)
        self.assertIn('the first start of Android formats it', output)
        self.assertNotIn('new partition table', output)
        self.assertEqual(self.puts(phone), [str(self.data_start)], 'one range: the start of the user data')
        self.assertEqual(self.marks(phone), [True, False], 'the BB10 partition keeps its files')
        self.assertEqual(self.kept(phone), kept, 'table and BB10 partition are byte for byte the same')
        self.assertEqual(card_differences(phone.root, W['release']), ['p1 fat32 metadata'],
                         'only the mark in the BB10 partition differs from a new card')
        with open(phone.path('dev/emmc/sd0'), 'rb') as data:
            data.seek(self.data_start * MIB)
            self.assertEqual(data.read(MIB), bytes(MIB))
        self.assertRegex(phone.manifest(), r'(?m)^card - state=written ')
        # nothing is left to erase: a second run asks nothing and writes nothing
        after = phone.state()
        status, output = phone.install('--wipe-android-data', stdin='')
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output)
        self.assertSame(after, phone.state(), 'second run')
        self.assertEqual(self.puts(phone), [str(self.data_start)])

    def test_with_an_update(self):
        phone = self.marked()
        kept = self.kept(phone)
        self.assertRefused(phone.install('--wipe-android-data', release='release2', stdin=UPDATE), 'Not confirmed')
        status, output = phone.install('--wipe-android-data', release='release2', stdin=self.phrase)
        self.assertEqual(status, 0, output)
        self.assertIn('REPLACED: the Android system and vendor partitions (4 MiB are written)', output)
        self.assertEqual(self.puts(phone), ['264', str(self.data_start)], 'vendor, then the start of the user data')
        self.assertEqual(self.marks(phone), [True, False])
        self.assertEqual(self.kept(phone), kept)
        self.assertEqual(card_differences(phone.root, W['release2']), ['p1 fat32 metadata'])
        self.assertIn('\nrelease=0.2.0-test\n', phone.manifest())

    def test_interrupted_and_run_again(self):
        def wipe(case):
            pattern, mode = case
            phone = self.marked()
            kept = self.kept(phone)
            phone.fail(pattern, 1, mode)
            status, output = phone.install('--wipe-android-data', release='release2', stdin=self.phrase)
            self.assertEqual(status, 4, output)
            phone.no_fail()
            self.assertRegex(phone.manifest(), r'(?m)^card - state=updating ')
            self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is off meanwhile')
            self.assertEqual(self.kept(phone), kept)
            status, output = phone.install('--wipe-android-data', '--break-lock', release='release2',
                                           stdin=self.phrase)
            self.assertEqual(status, 0, output)
            self.assertEqual(self.marks(phone), [True, False])
            self.assertEqual(self.kept(phone), kept)
            self.assertEqual(card_differences(phone.root, W['release2']), ['p1 fat32 metadata'])
            self.assertRegex(phone.manifest(), r'(?m)^card - state=written ')
            self.assertFalse(os.path.exists(phone.path(ADDON + '/state/disable')))
        cases = [(r'card\.sh put %s ' % place, mode) for place in ('264', str(self.data_start))
                 for mode in ('before', 'half', 'after')]
        self.each(cases, wipe, lambda case: '%s %s' % case)

    def test_a_run_without_the_option_erases_nothing(self):
        # interrupted before the user data was reached, then continued as a plain update
        phone = self.marked()
        phone.fail(r'card\.sh put %d ' % self.data_start, 1, 'before')
        status, output = phone.install('--wipe-android-data', release='release2', stdin=self.phrase)
        self.assertEqual(status, 4, output)
        phone.no_fail()
        status, output = phone.install('--break-lock', release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertEqual(self.marks(phone), [True, True])

    def test_other_certificate(self):
        phone = self.marked()
        kept = self.kept(phone)
        dev = 'open to anyone with a cable\n'
        status, output = phone.install('--flavour', 'dev', '--wipe-android-data', stdin=dev + self.phrase)
        self.assertEqual(status, 0, output)
        self.assertEqual(self.marks(phone), [True, False])
        self.assertEqual(self.kept(phone), kept)
        self.assertEqual(card_differences(phone.root, W['release'], 'dev'), ['p1 fat32 metadata'])
        self.assertIn('\nflavour=dev\n', phone.manifest())

    def test_a_card_without_the_layout_is_written_whole(self):
        phone = self.phone()
        self.assertRefused(phone.install('--wipe-android-data', stdin=self.phrase), 'Not confirmed')
        status, output = phone.install('--wipe-android-data', stdin=ERASE)
        self.assertEqual(status, 0, output)
        self.assertIn('ERASED: THE WHOLE CARD', output)
        self.assertSame(W['installed-state'], phone.state(), 'the same as an installation without the option')

    def test_the_two_erasing_options_exclude_each_other(self):
        phone = self.phone('installed')
        status, output = phone.install('--wipe-android-data', '--wipe-data', stdin=ERASE)
        self.assertEqual(status, 2, output)
        self.assertIn('exclude each other', output)
        self.assertEqual(phone.calls(), W['installed-calls'], 'the phone was not contacted')


class OneClick(Case):
    """`bb2droid go`: one run from a phone in BB10 to Android booting. The waits do not wait here, and what happens
    to the phone while `go` waits comes from an events file (fakephone.GO_TEST_SOURCE)."""
    DEV = 'open to anyone with a cable\n'
    MOUNTED = '/dev/emmc/sd0t12 on /accounts/1000/removable/sdcard type dos\n'

    def go(self, phone, *arguments, stdin='', release='release', events=(), cwd=None):
        """Run `go`. events: lines of the events file, with {root} and {aside} (a folder beside the phone)."""
        aside = phone.root + '-aside'
        os.makedirs(os.path.join(aside, 'dev'), exist_ok=True)
        self.addCleanup(shutil.rmtree, aside, True)
        for name, text in (('key', 'stand-in: never opened\n'), ('mounts', self.MOUNTED),
                           ('unlocked', fakephone.NAVIGATOR % 'notLocked')):
            with open(os.path.join(aside, name), 'w') as target:
                target.write(text)
        with open(os.path.join(aside, 'events'), 'w') as target:
            target.write(''.join(line.format(root=phone.root, aside=aside) + '\n' for line in events))
        words = ['go', '--ssh-key', os.path.join(aside, 'key')] + list(arguments)
        if release:
            words += ['--release', W[release]]
        return phone.run(*words, stdin=stdin, cwd=cwd,
                         env={'B2D_TEST_GO_EVENTS': os.path.join(aside, 'events'),
                              'B2D_TEST_SERIAL_GLOB': os.path.join(aside, 'dev', 'cu.usbmodem*')})

    # what happens to the phone while `go` waits
    RESTARTED = '{wait} 1 copy {{aside}}/mounts {{root}}/.fake/mounts'
    SERIAL = 'android 2 touch {aside}/dev/cu.usbmodemFAKE1'

    def phone(self, source='fresh'):
        phone = Case.phone(self, source)
        phone.had = len(phone.calls())      # a copy of the installed phone comes with the calls of its installation
        return phone

    @staticmethod
    def calls(phone):
        return phone.calls()[phone.had:]

    def chooser_calls(self, phone):
        if not os.path.exists(phone.path(ADDON + '/state/chooser-calls')):
            return []
        return phone.read(ADDON + '/state/chooser-calls').decode().split('\n')

    def armed(self, phone):
        return re.findall(r'(?m)^armed=(.*)$', phone.read(ADDON + '/state/settings').decode())[-1]

    def mount(self, phone):
        phone.knob('mounts', self.MOUNTED)

    # ---- the summary, and a dry run ----
    def test_dry_run_of_a_first_installation(self):
        phone = self.phone()
        before = phone.state()
        status, output = self.go(phone, '--dry-run')
        self.assertEqual(status, 0, output)
        for text in ('Release 0.1.0-test (standard flavour): ', 'This run:  FIRST INSTALLATION on this phone',
                     'steps of the installer that will act: tools, firmware, sticky, card, wifi-bt, app, finish',
                     'cannot be read before the installer\'s tools are on the phone',
                     'erase card <size> MiB', 'THE WHOLE CARD is erased', 'update card <size> MiB',
                     'Never touched: BB10 itself, the phone\'s boot areas, its OS partitions and the modem calibration',
                     'You restart the phone and unlock it', 'A rehearsal', 'Only if the rehearsal passed',
                     'BB10 STOPS', 'Dry run: nothing was changed on the phone or the card, and nothing was started.'):
            self.assertIn(text, output)
        self.assertNotIn(cardlib_prompt(), output)
        self.assertNotIn('open to anyone with a cable', output)
        self.assertSame(before, phone.state(), 'dry run of go')
        self.assertEqual(writing_calls(self.calls(phone)), [])

    def test_dry_run_of_an_update(self):
        phone = self.phone('installed')
        before = phone.state()
        status, output = self.go(phone, '--dry-run', release='release2')
        self.assertEqual(status, 0, output)
        for text in ('Release 0.2.0-test (standard flavour): ', 'This run:  UPDATE',
                     'steps of the installer that will act: tools, card',
                     'The microSD card in the phone: %d MiB, a bb2droid card with this layout.' % CARD_MIB,
                     'REPLACED: the Android system and vendor partitions (',
                     'KEPT: the BB10 partition of the card and the Android user data.',
                     'A rehearsal', 'Dry run: nothing was changed'):
            self.assertIn(text, output)
        self.assertNotIn('ERASED', output)
        self.assertNotIn(cardlib_prompt(), output, 'a dry run asks nothing')
        self.assertSame(before, phone.state(), 'dry run of go')
        self.assertEqual(writing_calls(self.calls(phone)), [])
        self.assertEqual([call for call in self.calls(phone) if re.search(r'sh -s (arm|chooser-go)', call)], [])

    def test_summary_of_the_dev_flavour_and_of_erasing(self):
        phone = self.phone('installed')
        status, output = self.go(phone, '--dry-run', '--wipe-data')
        self.assertEqual(status, 0, output)
        self.assertIn('ERASED: THE WHOLE CARD.', output)
        phone = self.phone()
        status, output = self.go(phone, '--dry-run', '--flavour', 'dev')
        self.assertEqual(status, 0, output)
        self.assertIn('the phone is then open to anyone with a cable.', output)
        self.assertNotIn(cardlib_prompt(), output, 'a dry run asks nothing')

    # ---- the whole way ----
    def test_update_with_one_typed_phrase(self):
        phone = self.phone('installed')
        status, output = self.go(phone, release='release2', stdin=UPDATE,
                                 events=(self.RESTARTED.format(wait='restart'),))
        self.assertEqual(status, 0, output)
        for text in ('This is the only confirmation.', '> (typed on the summary screen: update card %d MiB)' % CARD_MIB,
                     'Installed release 0.2.0-test (standard).', '== Restart the phone now', 'DECLINE',
                     'The phone answers.', '== Rehearsal', 'The rehearsal passed (',
                     'The boot chooser is armed (armed=1).', '== Starting Android', 'the phone was handed over.',
                     '== Android was started', 'This release has no root shell on the USB port',
                     'then up to about 7 until', 'Android shows on the phone\'s screen.'):
            self.assertIn(text, output)
        self.assertNotIn('Start Android from the Boot Chooser app', output, 'the advice for doing it by hand')
        self.assertIn('Back to BB10: restart Android from its power menu', output.partition('== Android was started')[2])
        self.assertNotIn('Power off in Android', output, 'Android on the card leaves no request to turn the phone off')
        self.assertEqual(card_differences(phone.root, W['release2']), [])
        calls = self.chooser_calls(phone)
        self.assertEqual([call for call in calls if call in ('go', 'set armed 1')], ['go', 'set armed 1', 'go'])
        self.assertEqual(self.armed(phone), '1')
        log = '\n'.join(phone.logs())
        for text in ('run command=go version=', 'step name=install result=done', 'step name=restart result=done',
                     'step name=rehearsal result=done', 'step name=arm result=done', 'step name=handoff result=done',
                     'end result=ok'):
            self.assertIn(text, log)

    def test_first_installation_of_the_dev_flavour_to_the_serial_port(self):
        phone = self.phone()
        status, output = self.go(phone, '--flavour', 'dev', stdin=self.DEV + ERASE,
                                 events=(self.RESTARTED.format(wait='restart'), self.SERIAL))
        self.assertEqual(status, 0, output)
        # the dev phrase was typed once, on the summary screen; the card could not be read then, so the card step
        # asked for its own phrase, under what it found
        self.assertIn('> (typed on the summary screen: open to anyone with a cable)', output)
        self.assertNotIn('> (typed on the summary screen: erase card', output)
        self.assertIn('ERASED: THE WHOLE CARD.', output)
        self.assertIn('== Android is up', output)
        self.assertRegex(output, r'Its USB serial port appeared \d+ min \d\d s after the start was asked for')
        self.assertEqual(card_differences(phone.root, W['release'], 'dev'), [])
        self.assertIn('step name=android result=ok seconds=', '\n'.join(phone.logs()))

    # ---- confirmations ----
    def test_anything_but_the_phrase_stops_with_nothing_changed(self):
        for typed in ('yes\n', 'update card\n', '\n', ''):
            phone = self.phone('installed')
            before = phone.state()
            status, output = self.go(phone, release='release2', stdin=typed)
            self.assertEqual(status, 3, output)
            self.assertIn('Stopped. Nothing was changed.', output)
            self.assertSame(before, phone.state(), 'not confirmed: %r' % typed)
            self.assertEqual(writing_calls(self.calls(phone)), [])

    def test_erasing_a_card_keeps_its_own_typed_phrase(self):
        # a first installation: the summary cannot name the card, `yes` there does not answer the card step
        phone = self.phone()
        card = fakephone.sparse_hash(phone.path('dev/emmc/sd0'))
        status, output = self.go(phone, stdin='yes\nyes\n')
        self.assertEqual(status, 3, output)
        self.assertIn('To continue, type exactly:  ' + ERASE.strip(), output)
        self.assertIn('Not confirmed. Nothing was written to the card.', output)
        self.assertIn('== Stopped at: the installation', output)
        self.assertEqual(fakephone.sparse_hash(phone.path('dev/emmc/sd0')), card)
        self.assertNotIn('go', self.chooser_calls(phone))
        # on a card with the layout, the summary names what is erased and the phrase typed there is the erasing one
        phone = self.phone('installed')
        status, output = self.go(phone, '--wipe-data', stdin=UPDATE)
        self.assertEqual(status, 3, output)
        self.assertIn('Stopped. Nothing was changed.', output)
        self.assertEqual(writing_calls(self.calls(phone)), [])

    def test_a_phrase_answers_only_the_question_that_asks_for_it(self):
        ui = unittest.mock.Mock()
        ui.ask.return_value = 'from the keyboard'
        typed = golib.Typed(ui)
        typed.phrases.add('update card 1536 MiB')
        typed.say('To continue, type exactly:  erase card 1536 MiB')
        self.assertEqual(typed.ask(), 'from the keyboard')
        typed.say('To continue, type exactly:  update card 1536 MiB')
        self.assertEqual(typed.ask(), 'update card 1536 MiB')
        typed.say('something else')
        self.assertEqual(typed.ask(), 'from the keyboard', 'a phrase answers no question that did not ask for it')
        self.assertEqual(ui.ask.call_count, 2)

    def test_dev_flavour_still_needs_its_phrase(self):
        phone = self.phone()
        before = phone.state()
        status, output = self.go(phone, '--flavour', 'dev', stdin='yes\n')
        self.assertEqual(status, 3, output)
        self.assertIn('To continue, type exactly:  open to anyone with a cable', output)
        self.assertSame(before, phone.state(), 'dev not confirmed')

    def test_there_is_no_option_that_answers_for_the_person(self):
        phone = self.phone('installed')
        for word in ('--yes', '-y', '--force', '--assume-yes'):
            status, output = self.go(phone, word, release='release2', stdin='')
            self.assertEqual(status, 2, (word, output))
        self.assertEqual(self.calls(phone), [])

    # ---- waiting for the phone ----
    def test_a_locked_phone_is_waited_for(self):
        phone = self.phone('installed')
        PhoneLock.lock(phone)
        status, output = self.go(phone, '--dry-run', release='release2',
                                 events=('phone 2 copy {aside}/unlocked {root}/pps/services/navigator/state',))
        self.assertEqual(status, 0, output)
        self.assertIn('The phone answers, but it is locked.', output)
        self.assertEqual(output.count('Unlock it now'), 1, 'said once, not at every look')
        self.assertIn('The phone answers.', output)
        self.assertEqual(len([call for call in self.calls(phone) if call.startswith('sh -s phone-lock')]), 3)

    def test_a_phone_that_does_not_answer_yet_is_waited_for(self):
        phone = self.phone('installed')
        phone.knob('gone', '')
        status, output = self.go(phone, '--dry-run', release='release2', events=('phone 3 remove {root}/.fake/gone',))
        self.assertEqual(status, 0, output)
        self.assertIn('does not answer yet', output)
        self.assertIn('Unlock the phone now.', output)
        self.assertIn('open BlackBerry World once', output)
        self.assertIn('This run:  UPDATE', output)

    def test_a_phone_that_never_answers(self):
        phone = self.phone('installed')
        PhoneLock.lock(phone)
        before = phone.state()
        status, output = self.go(phone, release='release2', stdin=UPDATE)
        self.assertEqual(status, 3, output)
        for text in ('== Stopped at: waiting for the phone', 'REFUSED: The phone did not answer unlocked within',
                     'Nothing was changed on the phone or the card. The phone is still in BB10.',
                     'To go on, run the same command again.', 'installer/bb2droid go --ssh-key'):
            self.assertIn(text, output)
        self.assertSame(before, phone.state(), 'never unlocked')
        self.assertIn('end result=refused why=no-phone', '\n'.join(phone.logs()))

    def test_an_interrupted_installation_is_continued_from_the_phone(self):
        phone = self.phone()
        status, output = self.go(phone, stdin='yes\n')         # stops at the card's own question, tools placed
        self.assertEqual(status, 3, output)
        self.assertIn('== Stopped at: the installation', output)
        PhoneLock.lock(phone)
        # now the card can be read before anything is written: its phrase is asked on the summary screen, under the
        # lines the card step shows, and the card step takes it from there
        status, output = self.go(phone, stdin=ERASE, events=(
            'phone 1 copy {aside}/unlocked {root}/pps/services/navigator/state',
            self.RESTARTED.format(wait='restart')))
        self.assertEqual(status, 0, output)
        self.assertIn('The phone answers, but it is locked.', output)
        self.assertIn('This run:  INSTALLATION, continued (an earlier run was interrupted)', output)
        self.assertEqual(output.count('ERASED: THE WHOLE CARD.'), 3, 'the summary, the question, the card step')
        self.assertIn('> (typed on the summary screen: erase card %d MiB)' % CARD_MIB, output)
        self.assertIn('app       done', output)
        self.assertIn('== Android was started', output)

    def test_a_phone_locked_at_the_app_step_is_waited_for(self):
        ui = unittest.mock.Mock()
        run = golib.Go(unittest.mock.Mock(skip_check=[], dry_run=False), W['work'], INSTALLER, ui, ['go'])
        run.acted, run.release, run.flavour, run.phone = ['app'], unittest.mock.Mock(id='0.1.0'), 'standard', None
        waits, runs = [], []

        class Installer:
            def __init__(self, *_arguments):
                self.followed = False

            def run(self):
                runs.append(self.followed)
                if len(runs) == 1:
                    raise Refusal('phone-locked', 'locked')
        run.wait_phone = waits.append
        with unittest.mock.patch.object(golib.install, 'Installer', Installer):
            run.install()
        self.assertEqual((waits, runs), (['unlock'], [True, True]))
        said = ' '.join(call.args[0] for call in ui.say.call_args_list)
        self.assertIn('stopped before the Boot Chooser app', said)

    # ---- the restart ----
    def test_restart_that_does_not_happen_and_the_next_run(self):
        phone = self.phone('installed')
        status, output = self.go(phone, release='release2', stdin=UPDATE)
        self.assertEqual(status, 3, output)
        for text in ('== Stopped at: waiting for the restart of BB10', 'BB10 still has not read the card again',
                     '--skip-check restart', 'The installation is complete and kept.', 'logs --collect'):
            self.assertIn(text, output)
        self.assertNotIn('go', self.chooser_calls(phone), 'nothing was started')
        self.assertEqual(self.armed(phone), '0')
        # the next run reads the phone: nothing to install, no phrase but yes, and it goes on from the restart
        self.mount(phone)
        status, output = self.go(phone, release='release2', stdin='yes\n')
        self.assertEqual(status, 0, output)
        self.assertIn('This run:  nothing to install', output)
        self.assertIn('Nothing is erased. To continue, type yes', output)
        self.assertNotIn('== Restart the phone now', output)
        self.assertNotIn('== Installing', output)
        self.assertIn('== Android was started', output)

    def test_a_restart_is_seen_by_the_time_bb10_started(self):
        phone = self.phone('installed')
        boot = phone.root + '-boot'
        with open(boot, 'w') as target:
            target.write('Feb 02 00:00:00 UTC 2000\n')
        self.addCleanup(os.unlink, boot)
        status, output = self.go(phone, release='release2', stdin=UPDATE,
                                 events=('restart 2 copy %s {root}/.fake/boot' % boot,))
        self.assertEqual(status, 0, output)
        self.assertIn('Waiting for the restart ...', output)

    def test_skip_check_restart(self):
        phone = self.phone('installed')
        status, output = self.go(phone, '--skip-check', 'restart', release='release2', stdin=UPDATE)
        self.assertEqual(status, 0, output)
        self.assertNotIn('== Restart the phone now', output)
        status, output = phone.install('--skip-check', 'restart', stdin='')
        self.assertEqual(status, 2, output)

    # ---- rehearsal and start ----
    def test_a_rehearsal_that_fails_arms_nothing_and_the_next_run_continues(self):
        phone = self.phone('installed')
        self.mount(phone)
        phone.knob('flow-fails', '')
        status, output = self.go(phone, stdin='yes\n')
        self.assertEqual(status, 4, output)
        for text in ('== Stopped at: the rehearsal', 'FAILED: The rehearsal did not pass', 'NOT armed',
                     'The phone is still in BB10', 'To go on, run the same command again.'):
            self.assertIn(text, output)
        self.assertEqual(self.armed(phone), '0')
        self.assertEqual(self.chooser_calls(phone).count('go'), 1)
        self.assertIn('end result=failed why=rehearsal', '\n'.join(phone.logs()))
        phone.knob('flow-fails')
        status, output = self.go(phone, stdin='yes\n')
        self.assertEqual(status, 0, output)
        self.assertIn('The rehearsal passed', output)
        self.assertEqual(self.armed(phone), '1')
        # armed already: the next run rehearses nothing
        phone.knob('gone')
        status, output = self.go(phone, stdin='yes\n')
        self.assertEqual(status, 0, output)
        self.assertIn('The boot chooser is armed: ', output)
        self.assertNotIn('== Rehearsal', output)
        self.assertEqual(self.chooser_calls(phone).count('go'), 4)
        self.assertEqual(self.chooser_calls(phone).count('set armed 1'), 1)

    def test_a_start_that_stops_before_the_handoff(self):
        phone = self.phone('installed')
        self.mount(phone)
        status, output = self.go(phone, stdin='yes\n')
        self.assertEqual(status, 0, output)
        phone.knob('gone')
        for knob, why in (('flow-fails', 'start'), ('go-stops', 'state')):
            phone.knob(knob, '')
            status, output = self.go(phone, stdin='yes\n')
            self.assertEqual(status, 4, output)
            self.assertIn('== Stopped at: ', output)
            self.assertIn('The phone is still in BB10', output)
            self.assertNotIn('Android is up', output)
            self.assertNotIn('Android was started', output)
            self.assertIn('end result=failed why=' + why, '\n'.join(phone.logs()))
            phone.knob(knob)

    def test_a_chooser_that_is_busy_is_waited_for(self):
        # after a start of BB10 the chooser's boot flow holds its lock for a while: run.pid names a process that lives
        phone = self.phone('installed')
        self.mount(phone)
        phone.write(ADDON + '/state/run.pid', b'%d boot\n' % os.getpid(), 0o600)
        status, output = self.go(phone, '--dry-run',
                                 events=('rehearsal 2 remove {root}/%s/state/run.pid' % ADDON,))
        self.assertEqual(status, 0, output)
        self.assertIn('The boot chooser is busy on the phone', output)
        self.assertIn('This run:  nothing to install', output)
        # and one that stays busy ends the run
        phone.write(ADDON + '/state/run.pid', b'%d boot\n' % os.getpid(), 0o600)
        status, output = self.go(phone, '--dry-run')
        self.assertEqual(status, 4, output)
        self.assertIn('The boot chooser was still at it after', output)
        self.assertIn('Nothing was changed on the phone or the card.', output)

    def test_dev_flavour_without_a_serial_port(self):
        phone = self.phone()
        status, output = self.go(phone, '--flavour', 'dev', stdin=self.DEV + ERASE,
                                 events=(self.RESTARTED.format(wait='restart'),))
        self.assertEqual(status, 4, output)
        for text in ('== Stopped at: waiting for Android', 'No USB serial port of Android appeared',
                     'BB10 has stopped and the phone was handed to Linux.', 'hold',
                     'the power key for about 15 seconds'):
            self.assertIn(text, output)
        self.assertIn('end result=failed why=no-android', '\n'.join(phone.logs()))

    def test_hardened_dev_release_asks_no_dev_phrase_and_waits_for_no_serial_port(self):
        # a dev release whose release.json says it has no root shell on USB and no debug ramdisk
        phone = self.phone()
        status, output = self.go(phone, '--dry-run', release='hardened')
        self.assertEqual(status, 0, output)
        self.assertIn('Release 0.1.0-test (dev flavour): ', output)
        self.assertIn('This is a dev release without a root shell on the USB port and without a debug ramdisk.', output)
        self.assertIn('SELinux is enforcing from boot', output)
        self.assertNotIn('open to anyone with a cable', output)
        status, output = self.go(phone, release='hardened', stdin='yes\n' + ERASE,
                                 events=(self.RESTARTED.format(wait='restart'),))
        self.assertEqual(status, 0, output)
        self.assertNotIn('open to anyone with a cable', output)
        self.assertNotIn('Waiting for the USB serial port', output)
        for text in ('Nothing is erased. To continue, type yes', 'ERASED: THE WHOLE CARD.',
                     'Installed release 0.1.0-test (dev).', 'the phone was handed over.', '== Android was started',
                     'This release has no root shell on the USB port', 'BB10 has not come back'):
            self.assertIn(text, output)
        self.assertEqual(output.count('This is a dev release without a root shell'), 1, 'said once, on the summary')
        self.assertEqual(card_differences(phone.root, W['hardened'], 'dev'), [])
        log = '\n'.join(phone.logs())
        self.assertIn('step name=android result=ok seconds=', log)
        self.assertIn('end result=ok', log)
        self.assertNotIn('no-android', log)
        # the text installer: no phrase either, and it says what the release is
        phone = self.phone()
        status, output = phone.install('--flavour', 'dev', release='hardened', stdin=ERASE)
        self.assertEqual(status, 0, output)
        self.assertIn('This is a dev release without a root shell on the USB port', output)
        self.assertNotIn('open to anyone with a cable', output)

    def test_dev_release_that_says_it_is_open_needs_the_phrase(self):
        phone = self.phone()
        before = phone.state()
        status, output = self.go(phone, release='open', stdin='yes\n')
        self.assertEqual(status, 3, output)
        self.assertIn('This release (dev flavour) starts Android with a root shell on the USB port and a debug '
                      'ramdisk', output)
        self.assertIn('To continue, type exactly:  open to anyone with a cable', output)
        self.assertSame(before, phone.state(), 'not confirmed')
        self.assertRefused(phone.install('--flavour', 'dev', release='open', stdin=ERASE), 'Not confirmed')
        status, output = self.go(phone, release='open', stdin=self.DEV + ERASE,
                                 events=(self.RESTARTED.format(wait='restart'), self.SERIAL))
        self.assertEqual(status, 0, output)
        self.assertIn('== Android is up', output)

    def test_a_chooser_the_user_turned_off_is_not_started(self):
        phone = self.phone('installed')
        self.mount(phone)
        phone.write(ADDON + '/state/disable', b'', 0o600)       # what the chooser's `disable` leaves
        status, output = self.go(phone, stdin='yes\n')
        self.assertEqual(status, 3, output)
        self.assertIn('The boot chooser is turned off on this phone', output)
        self.assertNotIn('go', self.chooser_calls(phone))

    # ---- the fork: the internal storage, and no app ----
    def emmc_phone(self):
        phone = self.phone()
        os.remove(phone.path('dev/emmc/sd0'))
        phone.knob('df-free-kb', '9000000\n')
        return phone

    def test_the_whole_way_on_the_internal_storage(self):
        phone = self.emmc_phone()
        before = phone.state(card=False)
        status, output = self.go(phone, '--storage', 'emmc', '--userdata-gib', '1', '--dry-run',
                                 release='release-emmc')
        self.assertEqual(status, 0, output)
        for text in ('Looking at the phone and the internal storage (read-only) ...',
                     'This run:  FIRST INSTALLATION on this phone',
                     'The internal storage: Android goes into five files in BB10\'s own data partition',
                     'NEW: the Android user data, 1024 MiB, empty', 'The microSD card is not touched.',
                     'into the file firmware.img', 'A rehearsal', '   Back to BB10: restart Android',
                     '   Power off in Android turns the phone off by way of BB10', 'Dry run: nothing was changed'):
            self.assertIn(text, output)
        for text in ('You restart the phone', 'erase card', 'ERASED'):
            self.assertNotIn(text, output)
        self.assertSame(before, phone.state(card=False), 'dry run of go on the internal storage')
        status, output = self.go(phone, '--storage', 'emmc', '--userdata-gib', '1', release='release-emmc',
                                 stdin='yes\n')
        self.assertEqual(status, 0, output)
        for text in ('Nothing is erased. To continue, type yes', 'emmc      done', 'bundle    done',
                     'The rehearsal passed (', 'The boot chooser is armed (armed=1).', '== Android was started'):
            self.assertIn(text, output)
        self.assertNotIn('== Restart the phone now', output, 'nothing for BB10 to read again')
        self.assertIn('Power off in Android turns the phone off by way of BB10',
                      output.partition('== Android was started')[2])
        self.assertIn(b'\nstorage=emmc\n', b'\n' + phone.read(ADDON + '/state/settings'))
        self.assertEqual([call for call in self.chooser_calls(phone) if call in ('go', 'set armed 1')],
                         ['go', 'set armed 1', 'go'])
        log = '\n'.join(phone.logs())
        for text in ('storage=emmc', 'step name=restart result=skip', 'step name=handoff result=done'):
            self.assertIn(text, log)
        # the erasing of Android's user data is said on the summary screen; nothing is written without yes
        phone.knob('gone')
        before = phone.state(card=False)
        status, output = self.go(phone, '--storage', 'emmc', '--wipe-android-data', release='release-emmc',
                                 stdin='no\n')
        self.assertEqual(status, 3, output)
        self.assertIn('ERASED: the Android user data on the internal storage (1024 MiB)', output)
        self.assertNotIn('Nothing is erased.', output)
        self.assertSame(before, phone.state(card=False), 'not confirmed')

    def test_a_phone_on_the_internal_storage_is_not_moved_to_the_card(self):
        phone = self.emmc_phone()
        status, output = phone.install('--storage', 'emmc', '--userdata-gib', '1', stdin='', release='release-emmc')
        self.assertEqual(status, 0, output)
        phone.had = len(phone.calls())
        before = phone.state(card=False)
        status, output = self.go(phone, release='release-emmc', stdin='yes\n' + ERASE)
        self.assertEqual(status, 3, output)
        self.assertIn('REFUSED: bb2droid is installed on the internal storage of this phone. Run the same command '
                      'with --storage emmc.', output)
        self.assertIn('Nothing was changed on the phone or the card.', output)
        self.assertSame(before, phone.state(card=False), 'refused')
        self.assertEqual(writing_calls(self.calls(phone)), [])
        self.assertIn('end result=refused why=other-storage', '\n'.join(phone.logs()))

    def test_without_the_app(self):
        phone = self.phone()
        status, output = self.go(phone, '--without-app', stdin='yes\n' + ERASE,
                                 events=(self.RESTARTED.format(wait='restart'),))
        self.assertEqual(status, 0, output)
        for text in ('The Boot Chooser app is left out (--without-app)', 'dialog    done',
                     'The boot chooser then shows its dialog', 'As root on the phone, boot-chooser.sh cancel',
                     '== Android was started'):
            self.assertIn(text, output)
        self.assertNotIn('In the Boot Chooser app', output)
        self.assertEqual(WithoutApp.dialog(phone.root), ['1'])
        self.assertFalse(os.path.exists(phone.path('apps/' + make_fixture_release.DNAME)), 'no app')

    # ---- the release ----
    def test_release_is_found_without_an_argument(self):
        phone = self.phone('installed')
        status, output = self.go(phone, '--dry-run', release=None, cwd=W['release2'])
        self.assertEqual(status, 0, output)
        self.assertIn('(found as the current folder; --release names another)', output)
        self.assertIn('Release 0.2.0-test (standard flavour)', output)
        several = tempfile.mkdtemp(dir=W['work'])
        os.symlink(W['release'], os.path.join(several, 'a-newer-name'))
        os.symlink(W['release2'], os.path.join(several, 'b'))
        os.makedirs(os.path.join(several, 'not-a-release'))
        status, output = self.go(phone, '--dry-run', release=None, cwd=several)
        self.assertEqual(status, 0, output)
        self.assertIn('(found as the newest release folder in the current folder; --release names another)', output)
        self.assertIn('Release 0.2.0-test (standard flavour)', output)
        self.assertIn('not taken, older: %s' % os.path.join(os.path.realpath(several), 'a-newer-name'), output)
        empty = tempfile.mkdtemp(dir=W['work'])
        calls = len(phone.calls())
        status, output = self.go(phone, '--dry-run', release=None, cwd=empty)
        self.assertEqual(status, 3, output)
        self.assertIn('No release found.', output)
        self.assertIn('Nothing is downloaded.', output)
        self.assertEqual(len(phone.calls()), calls, 'the phone is not contacted without a release')

    def test_where_a_release_is_looked_for(self):
        work = tempfile.mkdtemp(dir=W['work'])
        here = os.path.join(work, 'zip', 'installer')
        current = os.path.join(work, 'current')
        os.makedirs(here)
        os.makedirs(current)
        with self.assertRaises(Refusal):
            golib.find_release(here, current)
        shutil.copytree(W['release'], os.path.join(work, 'zip', 'release'))
        self.assertEqual(golib.find_release(here, current)[:2],
                         (os.path.join(work, 'zip', 'release'), 'the folder `release` beside the installer'))
        shutil.copytree(W['release2'], os.path.join(current, 'release'))
        self.assertEqual(golib.find_release(here, current)[:2],
                         (os.path.join(current, 'release'), 'the folder `release` in the current folder'))
        shutil.copy(os.path.join(W['release'], 'release.json'), current)
        self.assertEqual(golib.find_release(here, current)[:2], (current, 'the current folder'))

    def test_a_damaged_release_ends_before_the_phone(self):
        phone = self.phone('installed')
        bad = os.path.join(tempfile.mkdtemp(dir=W['work']), 'release')
        shutil.copytree(W['release2'], bad)
        with open(os.path.join(bad, 'start.sh'), 'ab') as target:
            target.write(b'#\n')
        status, output = self.go(phone, release=None, cwd=bad, stdin=UPDATE)
        self.assertEqual(status, 3, output)
        self.assertIn('The release is refused: the size of the file for start.sh differs from release.json', output)
        self.assertIn('== Stopped at: choosing and checking the release', output)
        self.assertEqual(self.calls(phone), [])

    # ---- the log ----
    def test_log_of_a_run_holds_only_allowed_records(self):
        phone = self.phone('installed')
        status, output = self.go(phone, release='release2', stdin=UPDATE,
                                 events=(self.RESTARTED.format(wait='restart'),))
        self.assertEqual(status, 0, output)
        self.assertRegex(output, r'Log: .*/logs/go-\d{8}-\d{6}(-\d+)?\.log')
        lines = phone.logs()
        self.assertGreater(len(lines), 40)
        for line in lines:
            _time, step, *pairs = line.split(' ')
            self.assertTrue(b2dlog.valid(step, dict(pair.split('=', 1) for pair in pairs)), line)
        self.assertNotIn(phone.root, '\n'.join(lines))


def cardlib_prompt():
    from lib import card
    return card.PROMPT


class Fidelity(Case):
    """The fake phone has what was seen on a phone, and lacks what a phone lacks. Each of these was a defect that
    the first run of the installer on a phone showed and the fake of that time had hidden."""

    def test_commands_bb10_does_not_have(self):
        phone = self.phone()
        os.mkdir(phone.path('tmp/empty'))
        for name in fakephone.ABSENT:
            status, _output, errors = phone.shell('%s /tmp/empty < /dev/null' % name)
            self.assertIn(status, (126, 127), name)
            self.assertRegex(errors, 'not found|cannot execute', name)
            # also for a script that arrives on standard input, and for one in a file
            status, _output, errors = phone.shell('sh -s', ('%s /tmp/empty\n' % name).encode())
            self.assertIn(status, (126, 127), name)
        self.assertTrue(os.path.isdir(phone.path('tmp/empty')), 'rmdir did not run')
        self.assertEqual(sorted(os.listdir(phone.path('bin'))), sorted(fakephone.TOOLS + ('sleep',)))
        self.assertEqual(set(fakephone.TOOLS) & set(fakephone.ABSENT), set())
        for name in ('sed', 'cut', 'sleep', 'awk', 'cat'):
            status, _output, errors = phone.shell('%s --version < /dev/null > /dev/null 2>&1; [ $? != 127 ]' % name)
            self.assertEqual(status, 0, name)

    def test_grep_date_and_cksum_as_on_bb10(self):
        phone = self.phone()
        phone.write('tmp/text', b'one two\nthree\n')
        for command in ('grep -o two /tmp/text', 'grep -A 1 one /tmp/text', 'grep -qo two /tmp/text',
                        "grep 'one\\|three' /tmp/text", "grep '' /tmp/text"):
            status, output, _errors = phone.shell(command)
            self.assertEqual((status, output), (2, ''), command)
        self.assertEqual(phone.shell('grep -c t /tmp/text')[:2], (0, '2\n'))
        self.assertEqual(phone.shell('date +%s')[:2], (0, '%s\n'))
        # /tmp is /dev/shmem on BB10: files, but no folders
        self.assertNotEqual(phone.shell('mkdir /tmp/folder')[0], 0)
        self.assertEqual(phone.shell(': > /tmp/file && echo ok')[:2], (0, 'ok\n'))
        self.assertRegex(phone.shell('date -t')[1], r'\A[0-9]{9,10}\n\Z')
        status, output, _errors = phone.shell('cksum < /tmp/text')
        self.assertEqual(status, 0)
        self.assertEqual(output.split(), [str(sdcard_import.cksum(b'one two\nthree\n')), '14', 'STDIN'])

    def test_objects_and_folders_as_on_a_phone(self):
        phone = self.phone()
        self.assertFalse(os.path.exists(phone.path('pps/services/power/battery')))
        self.assertEqual(sorted(os.listdir(phone.path('pps/services/power'))), ['control', 'shutdown', 'sleepstats'])
        self.assertIn(b'BatteryInfo:json:{"BatteryState":"READY","BatteryStatus":{"BatteryPresent":"YES",',
                      phone.read('pps/services/BattMgr/status'))
        self.assertIn(b'"StateOfBattery":"OK","StateOfCharge":80,"StateOfHealth":91}}',
                      phone.read('pps/services/BattMgr/status'))
        self.assertFalse(os.path.exists(phone.path('var/rootdata/bb2droid')), 'no run folder before an installation')
        (stock,) = [name for name in os.listdir(phone.path('apps')) if name.startswith('sys.smartcardnfcdriver.')]
        self.assertIn('.', stock[len('sys.smartcardnfcdriver.'):], 'the folder name of the stock app has dots')
        status, output = phone.run('status')
        self.assertEqual(status, 0, output)
        self.assertIn('battery:           80 %', output)

    def test_app_installer_and_the_length_of_the_path(self):
        phone = self.phone()
        bar = releaselib.Release(W['release'], 'standard').data('boot-chooser.bar')
        os.makedirs(phone.path('var/rootdata/bb2droid-install'))
        job = 'pps/system/installer/upd/current/job.boot-chooser.bar'
        for length, answered in ((24, True), (37, True), (48, True), (49, False), (61, False)):
            place = '/var/rootdata/bb2droid-install/'
            place = (place + 'x' * (length - len(place) - 4) + '.bar') if length > 37 else '/var/rootdata/%s.bar' % (
                'y' * (length - len('/var/rootdata/.bar')))
            self.assertEqual(len(place), length)
            phone.write(place[1:], bar)
            phone.write(job, ('action::install\npackage_location::%s%s\nextras::\n' % (phone.root, place)).encode())
            self.assertEqual(phone.shell('/usr/bin/sleep 1')[0], 0)
            self.assertEqual(b'result::success' in phone.read(job), answered, length)
        # the path the installer uses stays under the limit for every process number
        text = Sources('text').text('../bb10/boot-chooser/device-install.sh')
        (place,) = re.findall(r'(?m)^\tTB=(\S+)$', text)
        self.assertLessEqual(len(place.replace('$$', '9999999')), fakephone.PATH_LIMIT - 1, place)


class Transport(unittest.TestCase):
    """The ssh command line (no connection is made)."""

    def test_algorithms_the_phone_completes(self):
        from lib import transport
        folder = tempfile.mkdtemp(prefix='b2d-argv-')
        self.addCleanup(shutil.rmtree, folder, True)
        key = os.path.join(folder, 'not-a-key')
        with open(key, 'w') as stand_in:
            stand_in.write('stand-in: the installer never opens this file\n')
        with open(os.path.join(folder, 'config'), 'w') as config:
            config.write('host_address=127.0.0.1\nphone_address=192.0.2.1\n')
        os.chmod(os.path.join(folder, 'config'), 0o600)
        saved = os.environ.pop('BB2DROID_SSH', None)
        try:
            argv, kind = transport.ssh_command(folder, key)
        finally:
            if saved is not None:
                os.environ['BB2DROID_SSH'] = saved
        self.assertEqual(kind, 'ok')
        self.assertEqual(argv[0], 'ssh')
        self.assertEqual(argv[-1], 'root@192.0.2.1')
        self.assertEqual(argv[argv.index('-i') + 1], key)
        options = dict(argv[index + 1].split('=', 1) for index, word in enumerate(argv) if word == '-o')
        # The phone's sshd (2015) completes these and closes the connection on what a current ssh picks by itself.
        self.assertEqual(options['HostKeyAlgorithms'], 'ssh-rsa')
        self.assertEqual(options['PubkeyAcceptedKeyTypes'], 'ssh-rsa')
        self.assertEqual(options['KexAlgorithms'], 'diffie-hellman-group14-sha1')
        self.assertEqual(options['Ciphers'], 'aes128-ctr')
        self.assertEqual(options['MACs'], 'hmac-sha1')
        self.assertEqual(options['BatchMode'], 'yes')
        self.assertEqual(options['IdentitiesOnly'], 'yes')
        self.assertEqual(options['BindAddress'], '127.0.0.1')

    def test_cksum_answer_with_three_fields(self):
        from lib import transport

        class Answering(transport.Phone):
            def run(self, command, data=None):
                return 0, self.reply(data)

        phone = Answering([], b2dlog.Log(None, 'install'), INSTALLER)
        data = b'some bytes\n'
        good = '%d      %d STDIN\n' % (sdcard_import.cksum(data), len(data))
        phone.reply = lambda _data: good.encode()
        phone.upload('file', data)
        phone.reply = lambda _data: ('%d %d\n' % (sdcard_import.cksum(data), len(data))).encode()
        phone.upload('file', data)
        for bad in ('%d      %d STDIN\n' % (sdcard_import.cksum(data) ^ 1, len(data)),
                    '%d      %d STDIN\n' % (sdcard_import.cksum(data), len(data) + 1), ''):
            phone.reply = lambda _data, text=bad: text.encode()
            with self.assertRaises(transport.StepFailed):
                phone.upload('file', data)


def shaped_strings():
    """Strings with the shape of identifiers, made here so that the repository holds none."""
    seed = hashlib.sha256(b'identifier-shaped test strings').hexdigest()
    pairs = [seed[index:index + 2] for index in range(0, 12, 2)]
    digits = ''.join(str(int(char, 16) % 10) for char in seed[:15])
    return {
        'mac': ':'.join(pairs),
        'number': digits,
        'pin': seed[20:28].upper(),
        'network': 'Home-Network-' + seed[30:36],
        'address': '.'.join(str(int(seed[index:index + 2], 16)) for index in range(40, 48, 2)),
    }


class Log(Case):
    LINE = re.compile(r'\d\d:\d\d:\d\d ([a-z][a-z-]*)((?: [a-z][a-z0-9_]*=[^ ]+)+)\Z')

    def noisy(self):
        shaped = shaped_strings()
        noise = ('wlan0 address %(mac)s\nB2D probe-card node=%(mac)s\nB2D probe-battery pct=%(number)s\n'
                 'B2D note text=%(network)s\nPIN %(pin)s\nB2D probe-space free_kb=1 serial=%(number)s\n'
                 'ssid="%(network)s"\ninet %(address)s\nB2D end result=ok why=%(pin)s\n'
                 'B2D probe-card node=present extra\n B2D probe-card node=present\n' % shaped)
        return noise, shaped

    def check(self, phone, shaped):
        lines = phone.logs()
        self.assertTrue(lines)
        for line in lines:
            match = self.LINE.match(line)
            self.assertTrue(match, 'not a record line: %r' % line)
            fields = dict(pair.split('=', 1) for pair in match.group(2).split())
            self.assertTrue(b2dlog.valid(match.group(1), fields), 'not an allowed record: %r' % line)
        text = '\n'.join(lines)
        for value in shaped.values():
            self.assertNotIn(value, text)
            self.assertNotIn(value.lower(), text.lower())
        self.assertNotIn(phone.root, text)
        self.assertRegex(text, r'dropped lines=\d+')

    def test_log_holds_only_allowed_records(self):
        noise, shaped = self.noisy()
        phone = self.phone()
        phone.knob('noise', noise)
        status, output = phone.install('--with-autostart')
        self.assertEqual(status, 0, output)
        for value in shaped.values():
            self.assertNotIn(value, output, 'phone output is not shown unless asked for')
        self.assertSame({k: v for k, v in W['installed-state'].items() if not k.startswith(('.fake', 'apps/sys.'))
                         and k != ADDON + '/manifest'},
                        {k: v for k, v in phone.state().items() if not k.startswith(('.fake', 'apps/sys.'))
                         and k != ADDON + '/manifest'}, 'the installation is the same with a talkative phone')
        self.assertEqual(phone.run('status')[0], 0)
        self.assertEqual(phone.install('--dry-run', stdin='')[0], 0)
        self.assertRefused(phone.install('--flavour', 'dev', stdin='open to anyone with a cable\n' + UPDATE))
        phone.fail(r'^sh -s un-sticky', 1, 'before')
        self.assertEqual(phone.run('uninstall')[0], 4)
        phone.no_fail()
        self.assertEqual(phone.run('uninstall', '--break-lock')[0], 0)
        self.assertEqual(len([name for name in os.listdir(os.path.join(phone.config, 'logs'))]), 6)
        self.check(phone, shaped)

    def test_show_phone_output_reaches_the_terminal_only(self):
        noise, shaped = self.noisy()
        phone = self.phone('installed')
        phone.knob('noise', noise)
        status, output = phone.run('status', '--show-phone-output')
        self.assertEqual(status, 0, output)
        self.assertIn(shaped['mac'], output)
        self.check(phone, shaped)

    def test_log_files_are_private(self):
        phone = self.phone('installed')
        self.assertEqual(phone.run('status')[0], 0)
        folder = os.path.join(phone.config, 'logs')
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        for name in os.listdir(folder):
            self.assertEqual(os.stat(os.path.join(folder, name)).st_mode & 0o777, 0o600)

    def test_record_grammar(self):
        shaped = shaped_strings()
        log = b2dlog.Log(None, 'install')
        for step, fields in (('probe-card', {'node': shaped['mac']}), ('probe-battery', {'pct': shaped['number']}),
                             ('end', {'result': 'ok', 'why': shaped['pin']}), ('note', {'text': 'x'}),
                             ('step', {'name': shaped['network'], 'result': 'done'}),
                             ('card', {'bytes': shaped['number'] + '0' * 6}), ('probe-card', {})):
            self.assertFalse(b2dlog.valid(step, fields), (step, fields))
            with self.assertRaises(ValueError):
                log.record(step, **fields)

    def test_logs_command(self):
        phone = self.phone('installed')
        self.assertEqual(phone.run('status')[0], 0)
        status, output = phone.run('logs')
        self.assertEqual(status, 0, output)
        self.assertIn('probe-addon state=managed mstate=installed', output)
        shaped = shaped_strings()
        phone.write(ADDON + '/state/boot.log', ('boot one\nwlan %(mac)s up\nssid %(network)s\nserial %(number)s\n'
                                                'device %(number)s ready\naddr %(address)s\nPIN: %(pin)s\nboot two\n'
                                                % shaped).encode(), 0o600)
        status, output = phone.run('logs', '--collect')
        self.assertEqual(status, 0, output)
        self.assertIn('READ THE FILE', output)
        collected = [name for name in os.listdir(os.path.join(phone.config, 'logs')) if name.startswith('phone-logs-')]
        self.assertEqual(len(collected), 1)
        with open(os.path.join(phone.config, 'logs', collected[0])) as source:
            text = source.read()
        self.assertIn('boot one', text)
        self.assertIn('boot two', text)
        for value in shaped.values():
            self.assertNotIn(value, text)


class CommandLine(Case):
    def test_usage(self):
        phone = self.phone()
        for arguments in ((), ('frobnicate',), ('install',), ('install', '--release'), ('uninstall', '--flavour', 'x'),
                          ('install', '--release', W['release'], '--skip-check', 'firmware')):
            status, output = phone.run(*arguments)
            self.assertEqual(status, 2, (arguments, output))
        status, output = phone.run('--help')
        self.assertEqual(status, 0)
        self.assertIn('bb2droid uninstall', output)
        # the two options that erase say what each erases
        self.assertRegex(output, r'--wipe-android-data +on a card that already has this layout: erase the Android user')
        self.assertIn('The partition table and the BB10', output)
        self.assertRegex(output, r'--wipe-data +on a card that already has this layout: erase THE WHOLE CARD')
        self.assertEqual(phone.calls(), [])

    def test_status(self):
        status, output = self.phone().run('status')
        self.assertEqual(status, 0, output)
        self.assertIn('installation:      none', output)
        phone = self.phone('installed')
        before = phone.state()
        status, output = phone.run('status')
        self.assertEqual(status, 0, output)
        self.assertIn('manifest state installed', output)
        self.assertSame(before, phone.state(), 'status')

    def test_connection_failure(self):
        phone = self.phone()
        phone.fail(r'.', 1, 'before')
        status, output = phone.install()
        self.assertEqual(status, 4, output)
        self.assertIn('connection to the phone failed', output)

    def test_entry_point_needs_a_key_and_reads_none(self):
        config = os.path.join(W['work'], 'empty-config')
        environment = {key: value for key, value in os.environ.items() if key != 'BB2DROID_SSH'}
        environment['BB2DROID_CONFIG_DIR'] = config
        done = subprocess.run([sys.executable, os.path.join(INSTALLER, 'bb2droid'), 'status'], env=environment,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn(b'--ssh-key', done.stdout)


def shell_code(text):
    """The text of a shell script without its comments and without what is inside quotes (awk programs,
    messages), keeping the commands of $( ) also where they stand inside double quotes. What is left is
    command words, options and unquoted arguments."""
    out = []
    position, end = 0, len(text)

    def command(closer):
        """Copy code up to the `)` that closes a $( ) or ( ), or to the end of the text."""
        nonlocal position
        depth = 0
        while position < end:
            char = text[position]
            if char == '\\':
                out.append(text[position:position + 2])
                position += 2
            elif char == "'":
                position = text.find("'", position + 1)
                position = end if position < 0 else position + 1
                out.append("''")
            elif char == '"':
                position += 1
                quoted()
            elif char == '#' and (position == 0 or text[position - 1] in ' \t\n;(&|'):
                position = text.find('\n', position)
                position = end if position < 0 else position
            elif text.startswith('$(', position):
                out.append('$(')
                position += 2
                command(True)
                out.append(')')
            else:
                if char == '(':
                    depth += 1
                elif char == ')':
                    if depth == 0 and closer:
                        position += 1
                        return
                    depth = max(depth - 1, 0)
                out.append(char)
                position += 1

    def quoted():
        """Skip a double-quoted string, copying only the commands of the $( ) in it."""
        nonlocal position
        out.append('"')
        while position < end:
            char = text[position]
            if char == '\\':
                position += 2
            elif char == '"':
                position += 1
                break
            elif text.startswith('$(', position):
                out.append('$(')
                position += 2
                command(True)
                out.append(')')
            else:
                position += 1
        out.append('"')

    command(False)
    return ''.join(out)


EMMC_DIR = 'var/bb2droid/emmc'


class Emmc(Case):
    """The installation on the internal storage (fork; --storage emmc): Android's images as files in BB10's data
    partition, written through the phone, mapped by (a stand-in for) emmc-map, the map in the boot bundle."""

    def emmc_phone(self, card=False, free_kb=9000000):
        phone = self.phone()
        if not card:
            os.remove(phone.path('dev/emmc/sd0'))
        phone.knob('df-free-kb', '%d\n' % free_kb)
        return phone

    def emmc_install(self, phone, *arguments, release='release-emmc'):
        return phone.install('--storage', 'emmc', *arguments, stdin='', release=release)

    def assertInstalled(self, phone, userdata=1 << 30):
        chosen = releaselib.Release(W['release-emmc'], 'standard')
        cache = os.path.join(phone.config, 'cache')
        for name, role in (('system', 'system.img'), ('vendor', 'vendor-emmc.img')):
            with open(chosen.image(role, cache, lambda text: None), 'rb') as image:
                self.assertEqual(phone.read('%s/%s.img' % (EMMC_DIR, name)), image.read(), name)
        self.assertEqual(os.path.getsize(phone.path(EMMC_DIR + '/userdata.img')), userdata)
        with open(phone.path(EMMC_DIR + '/userdata.img'), 'rb') as data:
            self.assertEqual(data.read(MIB), bytes(MIB), 'the start of the user data is zero: Android formats it')
        area = read_area(phone.root, (EMMC_DIR + '/firmware.img', 0))
        self.assertEqual(area, radio(*SLOTS), 'the Wi-Fi, Bluetooth and GPU files are in firmware.img')
        text = phone.read(ADDON + '/state/emmc.map')
        self.assertTrue(text.startswith(b'BB2DROID-EMMC-MAP 1\ndevice /dev/emmc/user0 offset 2883584 size 27893760\n'))
        self.assertEqual(emmclib.map_sizes(text), {'system': len(phone.read(EMMC_DIR + '/system.img')),
                                                   'vendor': len(phone.read(EMMC_DIR + '/vendor.img')),
                                                   'userdata': userdata, 'firmware': 3 * MIB, 'marker': MIB})
        self.assertMarkerFile(phone)
        bundle = phone.read(ADDON + '/state/boot.bundle')
        self.assertEqual(bundle, emmclib.fill_slot(chosen.data('boot-emmc.bundle'), text))
        self.assertEqual(phone.read(ADDON + '/data/emmc-map'), chosen.data('emmc-map'))
        sums = dict(line.split('=', 1) for line in phone.read(ADDON + '/data/sums').decode().splitlines())
        for name, data in (('bundle', bundle), ('emmc.map', text), ('emmc-map', chosen.data('emmc-map'))):
            self.assertEqual(sums[name], '%s:%d' % (hashlib.sha256(data).hexdigest(), len(data)), name)
        self.assertIn('emmc-map', phone.read(ADDON + '/data/trusted').decode().split())
        self.assertIn(b'\nstorage=emmc\n', b'\n' + phone.read(ADDON + '/state/settings'))
        manifest = phone.manifest()
        self.assertIn('\nstate=installed\n', manifest)
        self.assertIn('emmc - state=written system=%s vendor=%s userdata=%d map=%s\n' % (
            chosen.assets['system.img'].get('unpacked_sha256', chosen.sha256('system.img')),
            chosen.assets['vendor-emmc.img']['unpacked_sha256'],
            userdata, hashlib.sha256(text).hexdigest()), manifest)
        self.assertIn('dir /var/bb2droid created=1\n', manifest)
        self.assertFalse(os.path.exists(phone.path(ADDON + '/stage')), 'the stage folder is gone')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/lock')), 'the lock is released')
        return text

    def assertMarkerFile(self, phone):
        """marker.img: the header with the key of state/marker.key; in the fourth sector the release that is installed,
        for Android's updater; zero bytes everywhere else to 1 MiB (Android writes its tokens there;
        bb10/boot-chooser/README.md, "Markers on the internal storage")."""
        key = phone.read(ADDON + '/state/marker.key').split()[0]
        self.assertRegex(key.decode(), r'\A[0-9a-f]{64}\Z')
        expected = bytearray(MIB)
        for sector, text in ((0, b'bb2droid-marker 1\nkey ' + key + b'\n'),
                             (3, b'b2dhave v1 release=0.1.0-test flavour=standard update=1 last=none\n')):
            expected[512 * sector:512 * sector + len(text)] = text
        self.assertEqual(phone.read(EMMC_DIR + '/marker.img'), bytes(expected))
        return key

    def test_installation_on_the_internal_storage(self):
        phone = self.emmc_phone()
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 0, output)
        self.assertInstalled(phone)
        for line in ('emmc      done', 'wifi-bt   done', 'emmc-map  done', 'bundle    done', 'finish    done'):
            self.assertIn(line, output)
        self.assertNotIn('ERASED', output, 'no card is erased')
        log = '\n'.join(phone.logs())
        self.assertIn(' emmc-extent name=userdata first=0 sector=', log)
        self.assertNotIn(phone.root, log)

    def test_second_run_changes_nothing(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        before = phone.state()
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        for name in ('tools', 'emmc', 'wifi-bt', 'emmc-map', 'bundle', 'app', 'finish'):
            self.assertIn('\n%-9s already in place\n' % name, output, name)
        self.assertIn('\nfinish    already in place\n', output)
        self.assertSame(before, phone.state(), 'a second run changes nothing')

    def test_the_other_emmc_chip(self):
        """Some Classics have an eMMC of 30535680 sectors, where BB10's data partition ends earlier: the map is taken as
        the phone gives it. A partition that would end past the kernel's write fence is refused."""
        phone = self.emmc_phone()
        phone.knob('emmc-user0-size', '27652096\n')
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 0, output)
        text = phone.read(ADDON + '/state/emmc.map')
        self.assertTrue(text.startswith(b'BB2DROID-EMMC-MAP 1\ndevice /dev/emmc/user0 offset 2883584 size 27652096\n'))
        chosen = releaselib.Release(W['release-emmc'], 'standard')
        self.assertEqual(phone.read(ADDON + '/state/boot.bundle'), emmclib.fill_slot(chosen.data('boot-emmc.bundle'), text))
        phone = self.emmc_phone()
        phone.knob('emmc-user0-size', '27893761\n')
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertNotEqual(status, 0, output)
        self.assertIn('another partition', output)
        for first, sectors, known in ((2883584, 27893760, True), (2883584, 27652096, True), (2883584, 27893761, False),
                                      (2883584, 0, False), (2883583, 27652096, False), (0, 30777344, False)):
            self.assertEqual(emmclib.user0_known(first, sectors), known, (first, sectors))

    def test_a_card_in_the_phone_is_not_touched(self):
        phone = self.emmc_phone(card=True)
        before = phone.state()['dev/emmc/sd0']
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 0, output)
        self.assertEqual(phone.state()['dev/emmc/sd0'], before)
        self.assertNotIn('card.sh', '\n'.join(phone.calls()))

    def test_dry_run_changes_nothing(self):
        phone = self.emmc_phone()
        before = phone.state()
        status, output = self.emmc_install(phone, '--userdata-gib', '1', '--dry-run')
        self.assertEqual(status, 0, output)
        self.assertSame(before, phone.state(), 'a dry run changes nothing')
        self.assertEqual(writing_calls(phone.calls()), [])
        self.assertIn('emmc      would be done (dry run)', output)

    def test_files_that_moved_give_a_new_map_and_bundle(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        old = phone.read(ADDON + '/state/emmc.map')
        phone.knob('emmc-map-shift', '8192\n')
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        self.assertIn('emmc-map  done', output)
        self.assertIn('bundle    done', output)
        self.assertIn('rehearsal mode', output)
        self.assertNotEqual(self.assertInstalled(phone), old)
        self.assertIn(b'armed=0', phone.read(ADDON + '/state/settings'))

    def test_a_map_that_does_not_read_back_is_not_used(self):
        phone = self.emmc_phone()
        phone.knob('emmc-verify-fails', '1\n')
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 4, output)
        self.assertIn('emmc-map', output)
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/boot.bundle')), 'no bundle without a proved map')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/emmc.map')))
        self.assertNotIn(b'storage=emmc', phone.read(ADDON + '/state/settings'))
        self.assertTrue(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser stays off')
        phone.knob('emmc-verify-fails')
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        self.assertInstalled(phone)

    def test_resume_after_a_lost_connection_while_writing(self):
        for mode in ('before', 'half', 'after'):
            phone = self.emmc_phone()
            phone.fail(r'emmc\.sh put system', 1, mode)
            status, output = self.emmc_install(phone, '--userdata-gib', '1')
            self.assertEqual(status, 4, (mode, output))
            phone.no_fail()
            status, output = self.emmc_install(phone)
            self.assertEqual(status, 0, (mode, output))
            self.assertInstalled(phone)

    def make_old_installation(self, phone):
        """Turn an installation made here into one from before the marker file: no marker.img, and the map of the four
        image files in state/emmc.map, in the boot bundle's slot, in data/sums and in the manifest. Returns that map."""
        text = phone.read(ADDON + '/state/emmc.map')
        bundle = phone.read(ADDON + '/state/boot.bundle')
        body = ''.join(line + '\n' for line in text.decode().splitlines()
                       if 'marker.img' not in line and not line.startswith('crc32 '))
        old = (body + 'crc32 %08x\n' % (zlib.crc32(body.encode()) & 0xffffffff)).encode()
        self.assertEqual(sorted(emmclib.map_sizes(old)), ['firmware', 'system', 'userdata', 'vendor'])
        old_bundle = emmclib.fill_slot(releaselib.Release(W['release-emmc'], 'standard').data('boot-emmc.bundle'), old)
        os.remove(phone.path(EMMC_DIR + '/marker.img'))
        sums, manifest = phone.read(ADDON + '/data/sums').decode(), phone.read(ADDON + '/manifest').decode()
        for name, new, now in (('state/emmc.map', old, text), ('state/boot.bundle', old_bundle, bundle)):
            phone.write(ADDON + '/' + name, new, 0o600)
            was, becomes = hashlib.sha256(now).hexdigest(), hashlib.sha256(new).hexdigest()
            self.assertIn(was, manifest)
            sums = sums.replace('%s:%d' % (was, len(now)), '%s:%d' % (becomes, len(new)))
            manifest = manifest.replace(was, becomes)
        for name, data in (('data/sums', sums), ('manifest', manifest)):
            phone.write(ADDON + '/' + name, data.encode(), os.stat(phone.path(ADDON + '/' + name)).st_mode & 0o777)
        return old

    def test_an_installation_without_the_marker_file_gets_one(self):
        """An installation made before the marker file existed (four files, a map of four): the next run makes
        marker.img with its header, maps the five files again and puts the new map into the boot bundle."""
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        old = self.make_old_installation(phone)
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        for line in ('emmc      done', 'emmc-map  done', 'bundle    done', 'rehearsal mode'):
            self.assertIn(line, output)
        new = self.assertInstalled(phone)
        self.assertNotEqual(new, old)
        self.assertIn(b'file marker.img bytes 1048576 inplace 1\n', new)

    def test_a_marker_header_that_differs_is_written_again(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        system = phone.read(EMMC_DIR + '/system.img')
        with open(phone.path(EMMC_DIR + '/marker.img'), 'r+b') as marker:
            marker.write(b'bb2droid-marker 1\nkey ' + b'0' * 64 + b'\n')
        phone.knob('calls', '')
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        self.assertIn('emmc      done', output)
        self.assertInstalled(phone)
        self.assertEqual(phone.read(EMMC_DIR + '/system.img'), system)
        self.assertNotIn('emmc.sh put', '\n'.join(phone.calls()), 'system and vendor were already in place')

    def test_the_marker_key_never_leaves_the_phone(self):
        """The key goes into marker.img on the phone: it is in no answer, no command and nothing on the computer,
        and no copy of it is left in the stage folder."""
        phone = self.emmc_phone()
        phone.knob('record-answers', '')
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 0, output)
        key = self.assertMarkerFile(phone)
        self.assertIn(b'B2D emmc-marker result=ok state=ok', phone.read('.fake/answers'))
        here = output.encode() + phone.read('.fake/answers') + '\n'.join(phone.calls()).encode()
        for folder, _dirs, names in os.walk(phone.config):
            for name in names:
                with open(os.path.join(folder, name), 'rb') as data:
                    here += data.read()
        self.assertNotIn(key, here)
        self.assertFalse(os.path.exists(phone.path(ADDON + '/stage')), 'no copy of the header is left')

    def test_userdata_grows_in_place_and_keeps_android_data(self):
        """A larger --userdata-gib on an installation: userdata.img is made bigger by emmc-map grow, what Android wrote
        stays, nothing is zeroed or written again, and the map is proved and put into the boot bundle anew."""
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        android = hashlib.shake_256(b'the files of Android').digest(3 * MIB)
        with open(phone.path(EMMC_DIR + '/userdata.img'), 'r+b') as data:
            data.seek(4 * MIB)
            data.write(android)
        old = phone.read(ADDON + '/state/emmc.map')
        phone.knob('calls', '')
        status, output = self.emmc_install(phone, '--userdata-gib', '2')
        self.assertEqual(status, 0, output)
        self.assertIn('Making Android\'s user data bigger: 1024 MiB -> 2048 MiB', output)
        for line in ('emmc      done', 'emmc-map  done', 'bundle    done', 'rehearsal mode',
                     'was made bigger, from 1024 MiB to 2048 MiB, and its files are kept'):
            self.assertIn(line, output)
        new = self.assertInstalled(phone, userdata=2 << 30)
        self.assertNotEqual(new, old)
        with open(phone.path(EMMC_DIR + '/userdata.img'), 'rb') as data:
            data.seek(4 * MIB)
            self.assertEqual(data.read(len(android)), android, 'what Android wrote is kept')
        calls = '\n'.join(phone.calls())
        self.assertIn('emmc.sh grow userdata %d' % (2 << 30), calls)
        for absent in ('emmc.sh put', 'emmc.sh zero', 'emmc.sh marker write', 'emmc.sh create userdata %d' % (2 << 30)):
            self.assertNotIn(absent, calls)
        status, output = self.emmc_install(phone, '--userdata-gib', '2')
        self.assertEqual(status, 0, output)
        self.assertIn('emmc      already in place', output)

    def test_a_smaller_userdata_is_refused(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '2')[0], 0)
        before = phone.state()
        self.assertRefused(self.emmc_install(phone, '--userdata-gib', '1'), 'it is never made smaller in place')
        self.assertSame(before, phone.state(), 'nothing changed')

    def test_more_user_data_than_the_fence_takes_is_refused_first(self):
        """The plan is counted before anything is written: a new installation and a growth that would need more
        entries in the kernel's write fence than it takes are refused with nothing changed."""
        phone = self.emmc_phone(free_kb=20000000)
        before = phone.state()
        self.assertRefused(self.emmc_install(phone, '--userdata-gib', '8'), 'the kernel\'s write fence takes 64')
        self.assertSame(before, phone.state(), 'nothing written for a new installation')
        self.assertNotIn('emmc.sh create', '\n'.join(phone.calls()))
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        installed = phone.state()
        self.assertRefused(self.emmc_install(phone, '--userdata-gib', '12'), 'would lie in about')
        self.assertSame(installed, phone.state(), 'nothing grown')

    def test_a_map_with_too_many_pieces_is_not_recorded(self):
        """A file system that cut userdata into more pieces than planned: the exact count of the map is over the
        fence's table, so the map is not recorded and no boot bundle is placed."""
        phone = self.emmc_phone()
        phone.knob('emmc-map-piece', '32768\n')
        self.assertRefused(self.emmc_install(phone, '--userdata-gib', '1'), 'needs 65 entries in the kernel\'s write fence')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/boot.bundle')), 'no bundle')
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/emmc.map')), 'no map')
        self.assertNotIn(b'storage=emmc', phone.read(ADDON + '/state/settings'))
        self.assertIn('emmc - state=written', phone.manifest())
        self.assertRegex(phone.manifest(), r'(?m)^emmc - .* map=none$')

    def test_an_interrupted_growth_resumes_or_is_left(self):
        for mode in ('before', 'half', 'after'):
            phone = self.emmc_phone()
            self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
            phone.fail(r'emmc\.sh grow userdata', 1, mode)
            status, output = self.emmc_install(phone, '--userdata-gib', '2')
            self.assertEqual(status, 4, (mode, output))
            phone.no_fail()
            status, output = self.emmc_install(phone, '--userdata-gib', '2')
            self.assertEqual(status, 0, (mode, output))
            self.assertInstalled(phone, userdata=2 << 30)
        # a run without --userdata-gib after a growth that never started keeps the size there is
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        phone.fail(r'emmc\.sh grow userdata', 1, 'before')
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '2')[0], 4)
        phone.no_fail()
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        self.assertInstalled(phone, userdata=1 << 30)

    def arm(self, phone):
        """The settings as `boot-chooser.sh set armed 1` leaves them."""
        path = ADDON + '/state/settings'
        lines = [line for line in phone.read(path).decode().split('\n') if line and not line.startswith('armed=')]
        phone.write(path, ('\n'.join(lines + ['armed=1']) + '\n').encode(), os.stat(phone.path(path)).st_mode & 0o777)

    def test_a_run_that_goes_on_after_an_interrupted_one_disarms_too(self):
        """An interrupted update leaves the manifest state `installing`. The run that goes on from there places a
        boot bundle that has not run on this phone (here the new map of a growth), so the chooser goes back to
        rehearsal mode as after any update, also when it was armed. Before, such a run left it armed (a phone on
        2026-12-11: a start meant as a rehearsal was the handoff)."""
        phone = self.emmc_phone()
        status, output = self.emmc_install(phone, '--userdata-gib', '1')
        self.assertEqual(status, 0, output)
        self.assertIn('A new installation is in rehearsal mode (armed=0)', output)
        self.arm(phone)
        phone.fail(r'emmc\.sh grow userdata', 1, 'before')
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '2')[0], 4)
        self.assertIn(b'\narmed=1\n', phone.read(ADDON + '/state/settings'), 'nothing was placed yet')
        phone.no_fail()
        status, output = self.emmc_install(phone, '--userdata-gib', '2')
        self.assertEqual(status, 0, output)
        for line in ('bundle    done', 'back to rehearsal mode (armed=0)', 'In rehearsal mode (armed=0) the first start'):
            self.assertIn(line, output)
        self.assertNotIn('A new installation is in rehearsal mode', output)
        settings = phone.read(ADDON + '/state/settings')
        self.assertIn(b'\narmed=0\n', settings)
        self.assertNotIn(b'armed=1', settings)
        self.assertInstalled(phone, userdata=2 << 30)

    def test_the_last_lines_say_rehearsal_mode_only_when_it_is_so(self):
        """A run that places nothing leaves the chooser's armed setting alone, and its last lines say that and not
        that the installation is in rehearsal mode."""
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        self.arm(phone)
        status, output = self.emmc_install(phone)
        self.assertEqual(status, 0, output)
        self.assertIn('Nothing to do', output)
        self.assertIn('This run left the chooser\'s armed setting as it was', output)
        self.assertNotIn('rehearsal mode (armed=0)', output)
        self.assertIn(b'\narmed=1\n', phone.read(ADDON + '/state/settings'))

    def test_the_fence_size_is_the_kernel_s(self):
        """emmc.FENCE_ENTRIES, what the installer assumes when a release does not say, is the table of patch 0081,
        the first and smallest of the series: no kernel of the series (Q20_EMMC_MAX_EXTENTS of every patch that sets
        it) takes fewer, so the assumption never lets a map through that a kernel refuses."""
        folder = os.path.join(os.path.dirname(INSTALLER), 'kernel', 'msm8960', 'patches')
        found = []
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as patch:
                for line in patch:
                    match = re.match(r'\+#define Q20_EMMC_MAX_EXTENTS\s+(\d+)', line)
                    if match:
                        found.append((name[:4], int(match.group(1))))
        self.assertEqual(found[0], ('0081', emmclib.FENCE_ENTRIES))
        self.assertEqual(min(value for _name, value in found), emmclib.FENCE_ENTRIES, found)

    def test_a_release_that_says_its_fence_size_is_believed(self):
        """A release whose kernel takes more entries (release.emmc_fence_entries) lets a larger userdata through;
        nonsense there falls back to emmc.FENCE_ENTRIES."""
        chosen = releaselib.Release(W['release-emmc'], 'standard')
        from lib import install as installlib, transport
        GIB = installlib.GIB
        options = __import__('types').SimpleNamespace(dry_run=False, storage='emmc')
        installer = installlib.Installer(None, None, None, chosen, options, None)
        self.assertEqual(installer.fence_entries(), emmclib.FENCE_ENTRIES)
        installer.fence_refuse(6 * GIB, emmclib.fence_estimate(6 * GIB))
        with self.assertRaises(transport.Refusal):
            installer.fence_refuse(8 * GIB, emmclib.fence_estimate(8 * GIB))
        for said, takes in ((256, 256), (0, 64), (True, 64), ('256', 64), (None, 64)):
            chosen.emmc_fence_entries = said
            self.assertEqual(installer.fence_entries(), takes, said)
        chosen.emmc_fence_entries = 256
        installer.fence_refuse(12 * GIB, emmclib.fence_estimate(12 * GIB))

    def test_uninstall_deletes_the_files(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('emmc      Android\'s image files on the internal storage deleted', output)
        self.assertFalse(os.path.exists(phone.path('var/bb2droid')))
        self.assertFalse(os.path.exists(phone.path(ADDON)))
        self.assertIn('Nothing of bb2droid is left on the phone.', output)

    def test_without_the_app(self):
        phone = self.emmc_phone()
        status, output = self.emmc_install(phone, '--userdata-gib', '1', '--without-app')
        self.assertEqual(status, 0, output)
        self.assertInstalled(phone)
        self.assertIn('app       left out (--without-app)', output)
        self.assertIn('boot-chooser.sh go', output)
        self.assertFalse(os.path.exists(phone.path('apps/' + make_fixture_release.DNAME)), 'no app')
        self.assertNotIn('job.boot-chooser.bar', '\n'.join(phone.calls()))
        self.assertIn('\nstate=installed\n', phone.manifest())
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is on')
        self.assertIn('\ndialog    done\n', output)
        self.assertEqual(WithoutApp.dialog(phone.root), ['1'], 'the dialog at boot is the way to start Android')

    def test_the_hook_added_later_to_an_installation_without_the_app(self):
        """A phone installed on the internal storage with --without-app gets the autostart hook from a later run with
        --with-autostart: only the hook and its manifest record are new, the chooser stays on, and uninstall takes
        the hook away with the rest."""
        phone = self.emmc_phone()
        fresh = phone.state(card=False)
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1', '--without-app')[0], 0)
        self.assertNotRegex(phone.manifest(), r'(?m)^hook ', 'no hook record without --with-autostart')
        installed = phone.state()
        status, output = self.emmc_install(phone, '--without-app', '--with-autostart')
        self.assertEqual(status, 0, output)
        self.assertIn('\nhook      done\n', output)
        self.assertEqual(hashlib.sha256(phone.read(HOOK)).hexdigest(),
                         releaselib.Release(W['release-emmc'], 'standard').sha256('autostart-hook'))
        self.assertRegex(phone.manifest(), r'(?m)^hook \S+ state=placed')
        # besides the hook: the run turns the chooser off while it works, and `disable` also leaves a cancel request,
        # which every flow of the chooser deletes before it starts
        allowed = (os.path.dirname(HOOK), ADDON + '/manifest:', ADDON + '/state/cancel:', '.fake/')
        changed = fakephone.difference(installed, phone.state())
        self.assertTrue(all(line.startswith(allowed) for line in changed), changed)
        self.assertFalse(os.path.exists(phone.path(ADDON + '/state/disable')), 'the chooser is on')
        self.assertIn('\nstate=installed\n', phone.manifest())
        self.assertEqual(phone.hook_start(), ('start', 1))
        status, output = phone.run('uninstall')
        self.assertEqual(status, 0, output)
        self.assertIn('autostart hook removed', output)
        self.assertFalse(os.path.exists(phone.path(HOOK_COUNT)), 'the start count goes with the hook')
        self.assertSame(fresh, phone.state(card=False), 'phone after uninstall')

    def test_status_names_the_internal_storage(self):
        phone = self.emmc_phone()
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '1')[0], 0)
        status, output = phone.run('status')
        self.assertEqual(status, 0, output)
        self.assertIn('Android storage:   internal storage, written by this installer', output)
        self.assertIn('Wi-Fi/BT files:    copied to the internal storage by this installer', output)

    def test_refusals(self):
        phone = self.emmc_phone()
        before = phone.state()
        self.assertRefused(self.emmc_install(phone, release='release'), 'no files for the internal storage')
        self.assertRefused(self.emmc_install(self.emmc_phone(free_kb=500000), '--userdata-gib', '1'), 'KiB free')
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '99')[0], 2)
        self.assertEqual(phone.install('--userdata-gib', '2', stdin=ERASE)[0], 2, '--userdata-gib needs emmc')
        self.assertSame(before, phone.state(), 'a refusal changes nothing')
        # userdata is made bigger in place (test_userdata_grows_in_place_and_keeps_android_data), never smaller
        self.assertEqual(self.emmc_install(phone, '--userdata-gib', '2')[0], 0)
        self.assertRefused(self.emmc_install(phone, '--userdata-gib', '1'), 'never made smaller')


class AndroidUpdate(Case):
    """An update that Android has prepared, put in place on the phone without a computer (fork; phone/update.sh, the
    worker the boot chooser runs): docs/update-from-android.md. The programs are the real ones, built for this
    computer; what Android does (the stage in its user data, the plan) is made here, by Prepared."""
    UPD = ADDON + '/update'
    TOOLS = ('sha256-file', 'boot-chooser.sh', 'start.sh', 'handoff-loader', 'pmem-object', 'tzwdt-state', 'physmem-read',
             'emmc-map', 'emmc-update')

    @classmethod
    def setUpClass(cls):
        tool = os.path.join(W['work'], 'sha256-file')
        cls.work = tempfile.mkdtemp(prefix='update-', dir=W['work'])
        W['release-old'] = os.path.join(cls.work, 'release-old')
        W['release-new'] = os.path.join(cls.work, 'release-new')
        make_fixture_release.make(W['release-old'], tool, release='0.3.7-test', emmc=True, flavours=('standard',))
        make_fixture_release.make(W['release-new'], tool, release='0.3.8-test', generation=2, emmc=True,
                                  flavours=('standard',), info=True, raw=True)
        # a system image that differs in two places, the new release's own loader and a newer sha256-file (another
        # program that does the same), so that every kind of file changes; the rest stays as it was
        with open(os.path.join(W['release-old'], 'system-standard.img'), 'rb') as image:
            system = bytearray(image.read())
        system[5:9], system[3 * MIB + 70000:3 * MIB + 70004] = b'new!', b'too!'
        change_release(W['release-new'], 'system.img', bytes(system))
        change_release(W['release-new'], 'handoff-loader', b'#!/bin/sh\n# the loader of the new release\n')
        newer = os.path.join(cls.work, 'sha256-file-newer')
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c17', '-O1', '-o', newer,
                        os.path.join(INSTALLER, '..', 'bb10', 'boot-chooser', 'sha256-file.c')], check=True)
        with open(newer, 'rb') as data:
            change_release(W['release-new'], 'sha256-file', data.read())
        phone = Phone()
        os.remove(phone.path('dev/emmc/sd0'))
        phone.knob('df-free-kb', '9000000\n')
        status, output = phone.install('--storage', 'emmc', '--userdata-gib', '1', stdin='', release='release-old')
        if status != 0:
            raise AssertionError('the installation of the old release failed:\n' + output)
        W['android'] = phone.root

    def updated(self, **how):
        """A phone with the old release, on which Android has left an update, up to where the worker begins."""
        return Prepared(self.phone('android'), W['release-new'], self.work, **how)

    def assertRelease(self, phone, folder, last):
        """Everything of the release in `folder` is in place, as an installation from the computer leaves it."""
        chosen = releaselib.Release(folder, 'standard')
        cache = os.path.join(W['work'], 'plan-cache')
        images = {}
        for name, role in (('system', 'system.img'), ('vendor', 'vendor-emmc.img')):
            with open(chosen.image(role, cache, lambda text: None), 'rb') as image:
                images[name] = image.read()
            self.assertTrue(phone.read('%s/%s.img' % (EMMC_DIR, name)) == images[name], name)
        for role in self.TOOLS:
            place = ADDON + ('/init/' if role == 'start.sh' else '/data/') + role
            self.assertTrue(phone.read(place) == chosen.data(role), role)
            self.assertEqual(os.stat(phone.path(place)).st_mode & 0o777, 0o755, role)
        text = phone.read(ADDON + '/state/emmc.map')
        bundle = emmclib.fill_slot(chosen.data('boot-emmc.bundle'), text)
        self.assertTrue(phone.read(ADDON + '/state/boot.bundle') == bundle, 'the bundle with this phone\'s map')
        sums = dict(line.split('=', 1) for line in phone.read(ADDON + '/data/sums').decode().splitlines())
        self.assertEqual(sorted(sums), sorted(['sha256-file', 'handoff-loader', 'pmem-object', 'tzwdt-state', 'physmem-read',
                                               'emmc-map', 'emmc-update', 'bundle', 'emmc.map']))
        self.assertEqual(sums['bundle'], '%s:%d' % (hashlib.sha256(bundle).hexdigest(), len(bundle)))
        self.assertEqual(sums['handoff-loader'], '%s:%d' % (chosen.sha256('handoff-loader'),
                                                            len(chosen.data('handoff-loader'))))
        self.assertEqual(phone.read(ADDON + '/data/trusted'), phone.read(ADDON + '/data/trusted.full'))
        manifest = phone.manifest()
        for line in ('release=%s' % chosen.id, 'flavour=standard', 'state=installed',
                     'emmc - state=written system=%s vendor=%s userdata=%d map=%s' % (
                         hashlib.sha256(images['system']).hexdigest(), hashlib.sha256(images['vendor']).hexdigest(),
                         1 << 30, hashlib.sha256(text).hexdigest())):
            self.assertIn('\n%s\n' % line, manifest)
        self.assertNotIn('done=0', manifest)
        self.assertEqual(read_area(phone.root, (EMMC_DIR + '/firmware.img', 0)), radio(*SLOTS))
        self.assertEqual(phone.read(EMMC_DIR + '/marker.img')[1536:2048].rstrip(b'\0').decode(),
                         'b2dhave v1 release=%s flavour=standard update=1 last=%s\n' % (chosen.id, last))
        for name in ('stage', 'lock', 'state/disable'):
            self.assertFalse(os.path.exists(phone.path(ADDON + '/' + name)), name)
        # the installer on the computer finds nothing left to do
        before = phone.state()
        (release,) = [name for name, path in W.items() if path == folder]
        status, output = phone.install('--storage', 'emmc', stdin='', release=release)
        self.assertEqual(status, 0, output)
        self.assertIn('finish    already in place', output)
        self.assertSame(before, phone.state(), 'the installer changes nothing after it')

    def test_an_update_and_the_way_back(self):
        update = self.updated()
        phone = update.phone
        settings, key = phone.read(ADDON + '/state/settings'), phone.read(ADDON + '/state/marker.key')
        status, output = update.work('run')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertEqual(update.state(), 'trial')
        phases = [line for line in output.splitlines() if line.startswith('UPDATE phase ')]
        self.assertEqual(phases, ['UPDATE phase 1 5 Checking the update', 'UPDATE phase 2 5 Writing Android 0.3.8-test',
                                  'UPDATE phase 3 5 Placing the tools', 'UPDATE phase 4 5 Placing the kernel',
                                  'UPDATE phase 5 5 Finishing'])
        self.assertRegex(output, r'(?m)^EMMCUPDATE progress write \d+ \d+$')
        self.assertEqual(phone.read(ADDON + '/state/settings'), settings, 'the settings stay, armed= too')
        self.assertEqual(phone.read(ADDON + '/state/marker.key'), key)
        self.assertNotIn(key.split()[0].decode(), output)
        userdata = phone.read(EMMC_DIR + '/userdata.img', update.reach)
        self.assertTrue(userdata == update.userdata, 'Android\'s user data is only read')
        after = self.clone(phone)
        self.assertRelease(phone, W['release-new'], 'ok')
        # the way back, from the same stage
        back = Prepared.again(after, update)
        status, output = back.work('undo')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertEqual(back.state(), 'undone')
        self.assertIn('UPDATE phase 2 5 Writing Android 0.3.7-test', output)
        self.assertRelease(after, W['release-old'], 'undone')

    def test_a_release_with_the_same_images(self):
        """Only the kernel and a tool of BB10 are new: no part of an image is written, there and on the way back."""
        W['release-kernel'] = folder = os.path.join(self.work, 'release-kernel')
        make_fixture_release.make(folder, os.path.join(W['work'], 'sha256-file'), release='0.3.9-test', generation=3,
                                  emmc=True, flavours=('standard',), info=True, raw=True)
        old = releaselib.Release(W['release-old'], 'standard')
        for role in ('system.img', 'vendor-emmc.img'):
            with open(old.image(role, os.path.join(W['work'], 'plan-cache'), lambda text: None), 'rb') as image:
                change_release(folder, role, image.read())
        change_release(folder, 'handoff-loader', b'#!/bin/sh\n# another loader\n')
        update = Prepared(self.phone('android'), folder, self.work)
        self.assertNotIn(b'\nrun ', update.plan)
        status, output = update.work('run')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        back = Prepared.again(self.clone(update.phone), update)
        self.assertRelease(update.phone, folder, 'ok')
        status, output = back.work('undo')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertRelease(back.phone, W['release-old'], 'undone')

    def test_back_to_a_release_from_before_the_updater(self):
        """The installer of this release puts an older one, without emmc-update, over a newer one and keeps Android's user
        data. (The older release's own installer refuses such a phone: it does not know every file of its manifest.)"""
        W['release-before'] = folder = os.path.join(self.work, 'release-before')
        make_fixture_release.make(folder, os.path.join(W['work'], 'sha256-file'), release='0.3.6-test', generation=2,
                                  emmc=True, flavours=('standard',))
        path = os.path.join(folder, 'release.json')
        with open(path, encoding='utf-8') as source:
            description = json.load(source)
        description['assets'] = [asset for asset in description['assets'] if asset['role'] != 'emmc-update']
        with open(path, 'w', encoding='utf-8') as target:
            json.dump(description, target, indent=1)
        phone = self.phone('android')
        with open(phone.path(EMMC_DIR + '/userdata.img'), 'r+b') as image:
            image.write(b'what the user has')
        status, output = phone.install('--storage', 'emmc', stdin='', release='release-before')
        self.assertEqual(status, 0, output)
        self.assertEqual(phone.read(EMMC_DIR + '/userdata.img', 17), b'what the user has')
        self.assertIn('\nrelease=0.3.6-test\n', phone.manifest())
        chosen = releaselib.Release(folder, 'standard')
        for role in self.TOOLS[:-1]:
            place = ADDON + ('/init/' if role == 'start.sh' else '/data/') + role
            self.assertTrue(phone.read(place) == chosen.data(role), role)
        before = phone.state()
        status, output = phone.install('--storage', 'emmc', stdin='', release='release-before')
        self.assertEqual(status, 0, output)
        self.assertIn('finish    already in place', output)
        self.assertSame(before, phone.state(), 'nothing is left to do')
        status, output = phone.install('--storage', 'emmc', stdin='', release='release-new')
        self.assertEqual(status, 0, output)
        self.assertEqual(phone.read(EMMC_DIR + '/userdata.img', 17), b'what the user has')
        self.assertRelease(phone, W['release-new'], 'none')

    def clone(self, phone):
        other = Phone.__new__(Phone)
        other.root = os.path.join(W['work'], 'phone-%d' % next(Phone.numbers))
        other.config, other.keep = other.root + '-config', False
        fakephone.clone(phone.root, other.root)
        self.addCleanup(other.remove)
        return other

    def test_cut_short_anywhere_and_run_again(self):
        """The battery gives up after any step of the installer's scripts, or while the images are written: the same
        worker, run again, ends in the same state."""
        update = self.updated()
        status, output = update.work('run')
        self.assertEqual(status, 0, output)
        steps = len(update.steps(output))
        self.assertGreater(steps, 15)

        def cut(number):
            one = self.updated()
            one.phone.knob('cut', '%d\n' % number)
            status, output = one.work('run')
            self.assertNotEqual(status, 0, (number, output))
            one.phone.knob('cut')
            one.restart()
            state = one.state()
            status, output = one.work('run')
            self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), (number, state, output))
            self.assertRelease(one.phone, W['release-new'], 'ok')
            return state
        with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
            states = list(pool.map(cut, range(1, steps + 1)))
        self.assertEqual(sorted(set(states)), ['place', 'ready', 'write'])

        # in the middle of a run of an image, and then on the way back as well
        one = self.updated()
        status, output = one.work('run', BB2DROID_FAKE_DIE_AFTER='5000000')
        self.assertNotEqual(status, 0, output)
        self.assertEqual(one.state(), 'write')
        one.restart()
        other = Prepared.again(self.clone(one.phone), one)
        status, output = one.work('run')
        self.assertEqual(status, 0, output)
        self.assertRelease(one.phone, W['release-new'], 'ok')
        status, output = other.work('undo', BB2DROID_FAKE_DIE_AFTER='1000000')
        self.assertNotEqual(status, 0, output)
        self.assertEqual(other.state(), 'undo-write')
        other.restart()
        status, output = other.work('undo')
        self.assertEqual(status, 0, output)
        self.assertRelease(other.phone, W['release-old'], 'undone')

    def test_the_installer_on_the_computer_ends_an_open_update(self):
        """The way out BB10 names when an update does not get done: the installer with the same release, however far the
        update was. A worker that failed has given its lock back; one that was cut short has not, and that run needs
        --break-lock."""
        whole = self.updated()
        steps = len(whole.steps(whole.work('run')[1]))
        for state, how in (('write', {'BB2DROID_FAKE_DIE_AFTER': '5000000'}), ('place', {})):
            with self.subTest(state=state):
                update = self.updated()
                phone = update.phone
                if state == 'place':
                    phone.knob('cut', '%d\n' % (steps - 3))
                status, output = update.work('run', **how)
                self.assertNotEqual(status, 0, output)
                phone.knob('cut')
                update.restart()
                self.assertEqual(update.state(), state)
                userdata = phone.read(EMMC_DIR + '/userdata.img', update.reach)
                more = ()
                self.assertEqual(os.path.exists(phone.path(ADDON + '/lock')), state == 'place')
                if state == 'place':
                    self.assertRefused(phone.install('--storage', 'emmc', stdin='', release='release-new'), '--break-lock')
                    self.assertEqual(update.state(), state)
                    more = ('--break-lock',)
                status, output = phone.install('--storage', 'emmc', *more, stdin='', release='release-new')
                self.assertEqual(status, 0, output)
                self.assertFalse(os.path.exists(phone.path(self.UPD)), 'the update is closed')
                self.assertTrue(phone.read(EMMC_DIR + '/userdata.img', update.reach) == userdata,
                                'Android\'s user data stays')
                self.assertRelease(phone, W['release-new'], 'none')

    def test_what_is_wrong_before_anything_is_changed(self):
        def damaged(update):
            with open(update.phone.path(EMMC_DIR + '/userdata.img'), 'r+b') as data:
                data.seek(update.pieces[0][1] + 5)
                data.write(b'?')

        def no_tool(update):
            os.remove(update.phone.path(self.UPD + '/emmc-update'))

        def not_private(update):
            os.chmod(update.phone.path(self.UPD), 0o755)
        for spoil, why in ((damaged, 'check'), (no_tool, 'tools'), (not_private, 'records')):
            update = self.updated()
            spoil(update)
            before = update.phone.state()
            status, output = update.work('run')
            self.assertEqual((status, output.splitlines()[-1]), (1, 'UPDATE result=fail why=' + why), output)
            after = update.phone.state()
            for path in set(before) | set(after):
                if not path.startswith((self.UPD, ADDON + '/stage')):
                    self.assertEqual(before.get(path), after.get(path), (why, path))

    def test_a_failure_after_the_images_were_changed(self):
        """The tools cannot be placed: the state says so, and the way back works from there."""
        update = self.updated()
        update.phone.knob('untrustable', 'handoff-loader\n')
        status, output = update.work('run')
        self.assertEqual((status, output.splitlines()[-1]), (1, 'UPDATE result=fail why=tools'), output)
        self.assertEqual(update.state(), 'place')
        self.assertFalse(os.path.exists(update.phone.path(ADDON + '/lock')), 'the lock is given back')
        update.phone.knob('untrustable')
        status, output = update.work('undo')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertRelease(update.phone, W['release-old'], 'undone')

    def test_the_app_channel_keeps_running(self):
        """start.sh starts the chooser's flow and its app channel in one process group, and a shell of BB10 that ends by
        SIGTERM sends the signal on to its whole group (seen on a phone: the flow and the worker ended as well, at every
        start of BB10 again). The channel played here does the same, so the worker must not restart it."""
        update = self.updated()
        place = ADDON + '/state/serve.pid'
        boot = update.phone.read(place).split()[1].decode()
        channel = ('"$B2D_FAKE_SH" -c \'trap "trap - TERM; kill -TERM 0" TERM; while :; do /bin/sleep 0.1; done\' '
                   '> /dev/null 2>&1 & print -r - "$! %s" > "%s"; ' % (boot, update.phone.path(place)))
        status, output = update.work('run', first=channel)
        pid = int(update.phone.read(place).split()[0])
        self.assertLess(pid, 2147483646, 'the channel is the one from before')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        os.kill(pid, signal.SIGKILL)        # fails when it has ended
        self.assertIn('CHOOSER install OK', output)
        self.assertEqual(update.state(), 'trial')

    def test_files_that_moved(self):
        update = self.updated()
        update.phone.knob('emmc-map-shift', '8192\n')
        status, output = update.work('run')
        self.assertEqual((status, output.splitlines()[-1]), (1, 'UPDATE result=fail why=map'), output)
        self.assertEqual(update.state(), 'write')

    def test_an_update_without_a_way_back(self):
        """Android had no space for the old parts: the plan has no undo.plan. The update works; going back says no."""
        update = self.updated(way_back=False)
        status, output = update.work('run')
        self.assertEqual(status, 0, output)
        status, output = update.work('undo')
        self.assertEqual((status, output.splitlines()[-1]), (1, 'UPDATE result=fail why=check'), output)
        self.assertEqual(update.state(), 'trial')
        self.assertRelease(update.phone, W['release-new'], 'ok')

    def test_a_leftover_lock_and_a_leftover_stage(self):
        update = self.updated()
        os.mkdir(update.phone.path(ADDON + '/lock'))
        os.makedirs(update.phone.path(ADDON + '/stage/old'))
        status, output = update.work('run')
        self.assertEqual(status, 0, output)
        self.assertRelease(update.phone, W['release-new'], 'ok')

    def test_other_firmware_files_in_the_new_release(self):
        """The new release knows another Bluetooth file: the firmware area is made anew on the phone, with the GPU
        driver's files of the area there is, since the plan does not carry them."""
        phone = self.phone('android')
        driver = {slot: gzip.compress(data, mtime=0) for slot, data in fakephone.gpu_driver_files().items()}
        area, record = firmware_area(phone, dict(radio(*SLOTS), **driver))
        phone.write(EMMC_DIR + '/firmware.img', area, 0o600)
        phone.write(ADDON + '/manifest', re.sub(r'(?m)^firmware .*$', record, phone.read(ADDON + '/manifest').decode())
                    .encode(), 0o600)
        update = Prepared(phone, W['release-new'], self.work, pins=[pin for pin in fixture_pins()
                                                                  if not pin.startswith('bt-patch=')])
        status, output = update.work('run')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertEqual(read_area(phone.root, (EMMC_DIR + '/firmware.img', 0)),
                         dict(radio(*[slot for slot in SLOTS if slot != 'bt-patch']), **driver))
        self.assertRegex(phone.manifest(), r'\nfirmware - state=written header=[0-9a-f]{64} area=%s\n'
                         % hashlib.sha256(phone.read(EMMC_DIR + '/firmware.img')).hexdigest())
        self.assertEqual(update.state(), 'trial')

    def test_the_boot_chooser_and_the_worker_together(self):
        """The real boot chooser finds the marker, takes the plan and runs the worker of the new release; then it hands
        over to the boot chooser that came with the update (here the stand-in, which records how it is called)."""
        update = self.updated(taken=False)
        phone = update.phone
        output = update.boot()
        self.assertIn('internal storage marker (next boot): update', output)
        self.assertIn('UPDATE result=ok', output)
        self.assertEqual(update.state(), 'trial', output)
        self.assertTrue(phone.read(ADDON + '/state/chooser-calls').decode().endswith('\nboot\n'), output)
        boot, lock = phone.read(ADDON + '/state/update.go').decode().split()
        self.assertEqual(lock, 'notLocked')
        self.assertIn('boot=%s ' % boot, phone.read(ADDON + '/state/last').decode())
        self.assertRelease(phone, W['release-new'], 'ok')

    def package(self, worker):
        """The new release's zip, as tools/release/package.py makes it. Two things in it are changed for the fake phone:
        the phone's folder in the scripts (Worker.unrooted), and the Wi-Fi files a phone has (radio-pins)."""
        target = os.path.join(self.work, 'package.zip')
        if os.path.exists(target):
            return target
        made = os.path.join(self.work, 'made.zip')
        done = subprocess.run([sys.executable, '-B', os.path.join(INSTALLER, '..', 'tools', 'release', 'package.py'),
                               '--release', W['release-new'], '--zip', made], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout.decode())
        with zipfile.ZipFile(made) as archive:
            data = {name: archive.read(name) for name in archive.namelist()}
        (listing,) = [name for name in data if name.endswith('/android-update.txt')]
        top, lines = listing.split('/')[0], data[listing].decode('ascii').splitlines()
        for n, line in enumerate(lines):
            word, name, path = (line.split() + ['', ''])[:3]
            if word != 'file' or path.startswith('release/') or path.endswith('/update-files'):
                continue
            new = ('# pins\n' + ''.join(pin + '\n' for pin in fixture_pins())).encode() if name == 'radio-pins' \
                else worker.unrooted(data[top + '/' + path].decode())
            data[top + '/' + path] = new
            lines[n] = 'file %s %s %d %s' % (name, path, len(new), hashlib.sha256(new).hexdigest())
        data[listing] = ''.join(line + '\n' for line in lines).encode('ascii')
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in data.items():
                archive.writestr(name, content)
        return target

    def from_android(self):
        """Android has prepared the new release and asked BB10 for it: (the BB10 side, the Android side)."""
        phone = self.phone('android')
        worker, android = Worker(phone, self.work), Android(phone, self.work)
        self.assertEqual([android.property('vendor.q20.' + name) for name in ('marker', 'release', 'flavour', 'update')],
                         ['ready', '0.3.7-test', 'standard', '1'])
        shutil.copyfile(self.package(worker), android.path('data/app/package.zip'))
        cert = hashlib.sha256(b'cert standard').hexdigest()
        status, output, answer = android.request('prepare ' + cert)
        self.assertEqual((status, answer['state'], answer.get('from'), answer.get('to')),
                         (0, 'ready', '0.3.7-test', '0.3.8-test'), output)
        self.assertRelease(phone, W['release-old'], 'none')
        status, output, answer = android.request('install')
        self.assertEqual((status, answer['state']), (0, 'asked'), output)
        worker.started()
        return worker, android

    def test_from_the_zip_to_the_new_release(self):
        """The whole way with the real part at every step: the zip, Android's updater and its marker script, the boot
        chooser, the worker, and Android again."""
        worker, android = self.from_android()
        output = worker.boot()
        self.assertIn('UPDATE result=ok', output)
        self.assertRelease(worker.phone, W['release-new'], 'ok')
        self.assertEqual(worker.state(), 'trial')
        android.marker('check')
        self.assertEqual(android.property('vendor.q20.release'), '0.3.8-test')
        for step, state in (('boot', 'installed'), ('confirm', 'done')):
            self.assertEqual(android.run([android.program, step])[0], 0)
            with open(android.path('data/status'), encoding='utf-8') as source:
                self.assertIn('state %s\n' % state, source.read())
            self.assertEqual(android.left(), [] if step == 'confirm' else ['plan', 'stage.img', 'package.zip'])

    def test_from_the_zip_and_back_again(self):
        """The plan of the way back is the one Android's updater wrote into its stage."""
        worker, android = self.from_android()
        self.assertIn('UPDATE result=ok', worker.boot())
        self.assertRelease(worker.phone, W['release-new'], 'ok')
        status, output = worker.work('undo')
        self.assertEqual((status, output.splitlines()[-1]), (0, 'UPDATE result=ok'), output)
        self.assertRelease(worker.phone, W['release-old'], 'undone')
        android.marker('check')
        self.assertEqual(android.property('vendor.q20.release'), '0.3.7-test')
        self.assertEqual(android.run([android.program, 'boot'])[0], 0)
        with open(android.path('data/status'), encoding='utf-8') as source:
            self.assertIn('state undone\n', source.read())
        self.assertEqual(android.left(), [])

    def test_the_lists_agree(self):
        """The names in the worker, in the boot chooser and in the list Android's updater reads."""
        with open(os.path.join(INSTALLER, 'phone', 'update-files'), encoding='ascii') as listing:
            listed = [line.split() for line in listing if not line.startswith('#')]
        for name, place in listed:
            if place.startswith('release:'):
                self.assertEqual(place, 'release:' + name)
                self.assertIn(name, releaselib.REQUIRED + releaselib.OPTIONAL)
            else:
                self.assertTrue(os.path.isfile(os.path.join(INSTALLER, '..', place)), place)
        names = [name for name, _place in listed]
        self.assertEqual(len(set(names)), len(names))
        self.assertLess(len(names), 32, 'undo.plan has a place in the plan as well')
        with open(os.path.join(INSTALLER, 'phone', 'update.sh'), encoding='utf-8') as source:
            worker = source.read()
        parts = re.search(r'(?m)^PARTS="(.*)"$', worker).group(1).split()
        tools = re.search(r'(?m)^TOOLS="(.*)"$', worker).group(1).split()
        self.assertEqual(tools, list(self.TOOLS))
        self.assertEqual(sorted(names), sorted(parts + tools + ['settings.example', 'boot-emmc.bundle', 'common.sh',
                                                                'update.sh']))
        with open(os.path.join(INSTALLER, '..', 'bb10', 'boot-chooser', 'boot-chooser.sh'), encoding='utf-8') as source:
            chooser = source.read()
        self.assertEqual(sorted(re.search(r'(?m)^UPF="(.*)"$', chooser).group(1).split()),
                         sorted(['plan', 'common.sh', 'update.sh', 'emmc-update', 'sha256-file', 'emmc-map', 'emmc.map']))

    def test_the_pins_are_the_profiles(self):
        with open(os.path.join(INSTALLER, 'phone', 'radio-pins'), encoding='ascii') as listing:
            self.assertEqual([line.strip() for line in listing if not line.startswith('#')], profile.radio_pins())


class Sources(Case):
    """Checks of the text of the scripts and modules."""
    SCRIPTS = ('phone/common.sh', 'phone/probe.sh', 'phone/step.sh', 'phone/card.sh', 'phone/firmware.sh',
               'phone/emmc.sh', 'phone/update.sh', '../bb10/autostart-hook/device-hook.sh')
    # Every script that runs in the phone's shell, whoever sends it there.
    PHONE_SCRIPTS = SCRIPTS + (
        '../bb10/boot-chooser/boot-chooser.sh', '../bb10/boot-chooser/start.sh',
        '../bb10/boot-chooser/device-install.sh', '../bb10/boot-chooser/device-remove.sh',
        '../bb10/loader/loader-logs.sh', '../bb10/loader/loader-stage.sh',
        '../tools/hardening/harden.sh', '../tools/register-dump/device-regdump.sh',
        '../tools/screen-timeout/keepon.sh', '../tools/modem-probe/modem-probe.sh')
    # Scripts of the computer that hand command lines to the phone's shell (the first argument of "$RSSH").
    SENDERS = ('../bb10/boot-chooser/install.sh', '../bb10/boot-chooser-app/install.sh', '../bb10/loader/push.sh',
               '../bb10/loader/push-blob.sh', '../tools/host-run/handoff.sh', '../tools/host-run/ramconsole.sh')
    # Commands BB10 does not have (fakephone.ABSENT: seen on a phone) and shell features its ksh lacks.
    ABSENT = re.compile(r'(?<![\w.$/{-])(%s|local|bash)(?![\w.=/-])|\[\[|<<' % '|'.join(fakephone.ABSENT))
    # For the installer's own scripts also: commands nobody has seen on a phone, and dd skip=, which on the phone
    # reads from the start of the card.
    UNSEEN = re.compile(r'(?<![\w.$/{-])(tail|stat|mktemp|readlink|basename|dirname|wc|sort|touch|expr|sha256sum|'
                        r'shasum|md5sum)(?![\w.=/-])|skip=[^0]')
    # Options and forms that fail on the phone, looked for in the text with its quotes: grep -o and -A, `\|` in a
    # grep pattern, an empty grep pattern, sed -E, date +%s (prints `%s`; the seconds are `date -t`).
    FORMS = re.compile(r"""\bgrep\s+(-[A-Za-z]*\s+)*-[A-Za-z]*[oA]|\bgrep\b[^|;]*\\\||\bgrep\s+(-[A-Za-z]+\s+)*(''|"")(\s|$)|"""
                       r"""\bsed\s+-[A-Za-z]*E|\bdate\s+["']?\+[^\s"']*%s""")

    def text(self, relative):
        with open(os.path.join(INSTALLER, relative), encoding='utf-8') as source:
            return source.read()

    def code(self, relative):
        return '\n'.join(line for line in self.text(relative).splitlines() if not line.lstrip().startswith('#'))

    def test_phone_scripts_parse(self):
        for relative in self.SCRIPTS[1:]:
            both = self.text(self.SCRIPTS[0]) + self.text(relative)
            done = subprocess.run([SHELL, '-n', '/dev/stdin'], input=both.encode(), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)
            # ksh93 -n also prints style warnings ("... is slower than ((...))"); the Linux runner's
            # ksh93 prints some the macOS one does not. Only errors count: the phone's shell is not ksh93.
            errors = [line for line in done.stdout.splitlines() if b': warning: ' not in line]
            self.assertEqual((done.returncode, errors), (0, []), relative)

    def absent_in(self, text, strict=False):
        """(line, what) for every use of something the phone does not have."""
        found = []
        for line in shell_code(text).splitlines():
            match = self.ABSENT.search(line) or (strict and self.UNSEEN.search(line))
            if match:
                found.append((line.strip(), match.group(0)))
        for line in text.splitlines():
            match = None if line.lstrip().startswith('#') else self.FORMS.search(line)
            if match:
                found.append((line.strip(), match.group(0)))
        return found

    def test_the_check_finds_what_the_phone_lacks(self):
        for line in ('rmdir "$LOCK" 2> /dev/null || fail unlock', 'x=$(printf "%s" "$y")', 'a | head -1',
                     'n=$(echo "$l" | tr -d x)', 'if [ "$(id -u)" = 0 ]; then', 'say "$(ls | xargs)"',
                     'grep -o "x" f', 'grep -qA 2 x f', "grep 'a\\|b' f", 'grep "" f', 't=$(date +%s)',
                     "sed -E 's/a/b/' f", 'find . -name x', 'seq 1 3', 'echo x | tee f',
                     'diff a b', 'od -An f', 'strings f', 'uniq f', 'paste a b', '( sleep 1; rmdir d ) &'):
            self.assertTrue(self.absent_in(line + '\n'), line)
        for line in ("awk '{ printf \"%s \", $0 }' f", 'say "no printf, head, tr here"', '# rmdir is not there',
                     'rm_empty_dir "$LOCK"', 'grep -q x f', 'id=$1; print -r - "$id"', 'date -t',
                     'dd if=x bs=512 skip=0 count=1', "print -r - \"it can't find $(awk '{ printf 1 }' f)\""):
            self.assertEqual(self.absent_in(line + '\n'), [], line)
        self.assertTrue(self.absent_in('dd if=x skip=4\n', strict=True))
        self.assertTrue(self.absent_in('n=$(wc -l < f)\n', strict=True))

    def test_phone_scripts_use_only_what_the_phone_has(self):
        for relative in self.PHONE_SCRIPTS:
            self.assertEqual(self.absent_in(self.text(relative), strict=relative in self.SCRIPTS), [], relative)
        for relative in self.SENDERS:
            sent = re.findall(r'"\$RSSH" ("(?:[^"\\]|\\.)*"|\'[^\']*\')', self.text(relative))
            self.assertTrue(sent, relative)
            for command in sent:
                self.assertEqual(self.absent_in(command[1:-1].replace('\\"', '"').replace('\\$', '$') + '\n'), [],
                                 '%s: %s' % (relative, command))

    def test_every_phone_script_is_checked(self):
        # a phone script is one that sets the phone's PATH
        root = os.path.dirname(INSTALLER)
        found = set()
        for folder, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name not in ('out', 'local', '.git', 'hosttest')]
            for name in files:
                if name.endswith('.sh'):
                    path = os.path.join(folder, name)
                    with open(path, encoding='utf-8', errors='replace') as source:
                        if any(re.match(r'\s*PATH=/proc/boot', line) for line in source):
                            found.add(os.path.relpath(path, root))
        listed = {os.path.normpath(os.path.join('installer', relative)) for relative in self.PHONE_SCRIPTS}
        self.assertEqual(sorted(found - listed - {'tools/register-dump/host-test.sh'}), [])
        # the fake phone gives a script the phone's commands by rewriting this line, so the scripts it runs have it
        for relative in ('phone/common.sh', '../bb10/boot-chooser/device-install.sh',
                         '../bb10/boot-chooser/device-remove.sh'):
            self.assertEqual(self.text(relative).count('\nPATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/base/bin\n'),
                             1, relative)

    def test_every_reason_is_in_the_grammar(self):
        reasons = set()
        for relative in self.SCRIPTS:
            reasons |= set(re.findall(r'(?<![=\w])fail ([a-z][a-z-]*)', self.code(relative)))
            reasons |= set(re.findall(r'why=([a-z][a-z-]*)', self.code(relative)))
        for name in os.listdir(os.path.join(INSTALLER, 'lib')):
            if name.endswith('.py'):
                reasons |= set(re.findall(r"(?:Refusal|StepFailed)\(\s*'([a-z-]+)'", self.text('lib/' + name)))
        self.assertGreater(len(reasons), 30)
        for reason in sorted(reasons):
            self.assertTrue(b2dlog.valid('end', {'result': 'failed', 'why': reason}), reason)

    def test_every_record_of_the_scripts_is_in_the_grammar(self):
        for relative in self.SCRIPTS:
            for step, rest in re.findall(r'\brec "([a-z][a-z-]*)((?: [a-z_0-9]+=[^ "]+)*)', self.code(relative)):
                self.assertIn(step, b2dlog.STEPS, '%s: %s' % (relative, step))
                for key in re.findall(r' ([a-z_0-9]+)=', rest):
                    self.assertIn(key, b2dlog.STEPS[step], '%s: %s %s' % (relative, step, key))

    def test_every_step_can_report_a_failure(self):
        # `fail` answers with the name of the step it was called as, so each of those names must be loggable
        steps = set()
        for relative in ('phone/step.sh',):
            for labels in re.findall(r'(?m)^([a-z][a-z |-]*)\)$', self.text(relative)):
                steps |= set(labels.split(' | '))
        self.assertGreater(len(steps), 20)
        for step in sorted(steps):
            self.assertTrue(b2dlog.valid(step, {'result': 'fail', 'why': 'usage'}), step)

    def test_profile_matches_the_firmware_header(self):
        header = self.text('../devices/classic/bb10/tzwdt-firmware-profile.h')
        digits = ''.join(re.findall(r'0x([0-9a-f]{2})\b', header))
        for name, (size, sha256) in profile.FIRMWARE.items():
            self.assertIn(sha256, digits, name)
            self.assertRegex(header, r'\b%du\b' % size, name)

    def test_installer_reads_no_key_and_asks_no_passcode(self):
        for name in sorted(os.listdir(os.path.join(INSTALLER, 'lib'))):
            if not name.endswith('.py'):
                continue
            code = self.code('lib/' + name)
            self.assertNotIn('getpass', code, name)
            self.assertNotIn('sshpass', code, name)
            self.assertNotRegex(code, r'open\([^)]*key', name)

    def test_fixture_release_is_reproducible(self):
        again = os.path.join(W['work'], 'release-again')
        make_fixture_release.make(again, os.path.join(W['work'], 'sha256-file'))
        for name in os.listdir(W['release']):
            with open(os.path.join(W['release'], name), 'rb') as one, open(os.path.join(again, name), 'rb') as two:
                self.assertEqual(one.read(), two.read(), name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
