#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""bb2droid desktop installer: installer/bb2droid in a window, for Linux, Windows and macOS.

    installer/gui/bb2droid-desktop.pyw [--no-browser] [--port N]

On Windows a double click starts it without a console (.pyw). It opens its window in Edge or
Chrome as an app when one is installed, otherwise in the default browser; --no-browser only
prints the address. It needs Python 3.8 or later (standard library only) and OpenSSH (`ssh`),
like the command line. See installer/gui/README.md.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import server  # noqa: E402


def main():
    parser = argparse.ArgumentParser(prog='bb2droid-desktop', description='bb2droid desktop installer')
    parser.add_argument('--no-browser', action='store_true', help='print the address, open no window')
    parser.add_argument('--port', type=int, default=0, help='port on 127.0.0.1 (default: any free port)')
    options = parser.parse_args()
    return server.serve(options.port, not options.no_browser)


if __name__ == '__main__':
    sys.exit(main())
