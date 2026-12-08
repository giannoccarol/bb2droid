#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Packs the desktop installer into one zip for Windows, Linux and macOS.

    installer/gui/package.py [--out FOLDER]        default: installer/gui/out

Writes bb2droid-desktop-<version>.zip and its .sha256. The zip holds the installer (command line and window),
the phone-side scripts it sends, the licence texts, and two starters at the top: bb2droid-desktop.pyw (Windows:
double click; Linux and macOS: run it) and bb2droid (the command line). It holds no release: the files to
install come from a release folder, as with the command line. Python 3.8 or later and OpenSSH are needed on
the computer, nothing else.

The zip is reproducible: the same tree gives the same bytes (fixed times and modes, sorted names).
"""
import argparse
import hashlib
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
from lib import VERSION  # noqa: E402

# Paths relative to the repository root. A folder takes every file in it, without caches and outputs.
CONTENT = (
    'LICENSE',
    'THIRD-PARTY-NOTICES.md',
    'installer/bb2droid',
    'installer/README.md',
    'installer/lib',
    'installer/phone',
    'installer/sdcard/sdcard.py',
    'installer/gui/README.md',
    'installer/gui/bb2droid-desktop.pyw',
    'installer/gui/server.py',
    'installer/gui/static',
    'bb10/boot-chooser/device-install.sh',
    'bb10/boot-chooser/device-remove.sh',
    'bb10/autostart-hook/device-hook.sh',
)
EXECUTABLE = ('installer/bb2droid', 'installer/gui/bb2droid-desktop.pyw', 'bb2droid', 'bb2droid-desktop.pyw')
STARTER = '''#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Starts %(what)s of this folder (%(path)s)."""
import os
import runpy
import sys

here = os.path.dirname(os.path.realpath(__file__))
sys.argv[0] = os.path.join(here, %(path)r)
runpy.run_path(sys.argv[0], run_name='__main__')
'''
README = '''bb2droid desktop installer %(version)s

Windows: install Python 3 from python.org (it brings what the window needs), then double-click
bb2droid-desktop.pyw. Windows 10 and 11 have OpenSSH; if `ssh` is missing, add "OpenSSH Client"
in Settings, Apps, Optional features.

Linux and macOS: run ./bb2droid-desktop.pyw (python3 and ssh are needed).

The window opens in Edge or Chrome as an app, or in your browser. The same installer runs from a
terminal: ./bb2droid --help

Read installer/gui/README.md and installer/README.md before you install anything.
bb2droid: https://github.com/meowingwhitey/bb2droid
This fork: https://github.com/giannoccarol/bb2droid
'''
STAMP = (2020, 1, 1, 0, 0, 0)


def files():
    found = []
    for relative in CONTENT:
        path = os.path.join(ROOT, relative)
        if os.path.isdir(path):
            for folder, folders, names in os.walk(path):
                folders[:] = sorted(name for name in folders if name not in ('__pycache__', 'out', 'hosttest'))
                for name in sorted(names):
                    if not name.endswith(('.pyc', '.pyo')):
                        found.append(os.path.relpath(os.path.join(folder, name), ROOT).replace(os.sep, '/'))
        elif os.path.isfile(path):
            found.append(relative)
        else:
            raise SystemExit('missing: %s' % relative)
    return sorted(set(found))


def add(archive, name, data):
    info = zipfile.ZipInfo(name, STAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3      # Unix, so that the modes below are kept
    info.external_attr = (0o100755 if name.split('/', 1)[-1] in EXECUTABLE else 0o100644) << 16
    archive.writestr(info, data)


def main():
    parser = argparse.ArgumentParser(prog='package.py')
    parser.add_argument('--out', default=os.path.join(HERE, 'out'))
    options = parser.parse_args()
    top = 'bb2droid-desktop-%s' % VERSION
    os.makedirs(options.out, exist_ok=True)
    target = os.path.join(options.out, top + '.zip')
    with zipfile.ZipFile(target + '.new', 'w') as archive:
        for relative in files():
            with open(os.path.join(ROOT, relative), 'rb') as data:
                add(archive, '%s/%s' % (top, relative), data.read())
        add(archive, top + '/bb2droid-desktop.pyw',
            STARTER % {'what': 'the desktop installer', 'path': 'installer/gui/bb2droid-desktop.pyw'})
        add(archive, top + '/bb2droid', STARTER % {'what': 'the command-line installer', 'path': 'installer/bb2droid'})
        add(archive, top + '/README.txt', README % {'version': VERSION})
    os.replace(target + '.new', target)
    with open(target, 'rb') as data:
        digest = hashlib.sha256(data.read()).hexdigest()
    with open(target + '.sha256', 'w') as text:
        text.write('%s  %s\n' % (digest, os.path.basename(target)))
    print('%s  %s' % (digest, target))
    return 0


if __name__ == '__main__':
    sys.exit(main())
