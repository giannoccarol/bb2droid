#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""The desktop installer against a fake phone, to look at and click through without a phone.

    installer/gui/hosttest/fake-desktop.py [--port N] [--work FOLDER] [--browser]

Prints the address of the window, the fixture release folder to choose, and the phrase the fake card asks for.
Nothing here can reach a phone: BB2DROID_SSH points the installer at the fake.
"""
import argparse
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakesetup  # noqa: E402
import server  # noqa: E402  (installer/gui, put on the path by fakesetup)


def main():
    parser = argparse.ArgumentParser(prog='fake-desktop')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--work', default=None)
    parser.add_argument('--browser', action='store_true', help='open a window as bb2droid-desktop does')
    options = parser.parse_args()
    work = options.work or tempfile.mkdtemp(prefix='b2d-desktop-')
    release, phone, _config = fakesetup.make(work)
    print('fake phone:      %s' % phone)
    print('release folder:  %s' % release)
    print('card phrase:     %s' % fakesetup.PHRASE)
    sys.stdout.flush()
    return server.serve(options.port, options.browser, idle=3600)


if __name__ == '__main__':
    sys.exit(main())
