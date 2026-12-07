# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Gives the installer the card layout tool installer/sdcard/sdcard.py as a module."""
import contextlib
import io
import os
import sys

_folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sdcard')
if _folder not in sys.path:
    sys.path.insert(0, _folder)
import sdcard  # noqa: E402


def cksum(data):
    """POSIX cksum of bytes: the number the phone's cksum command prints."""
    crc = sdcard.PosixCksum()
    crc.update(data)
    return crc.value()


def build_plan(card_bytes, system, vendor):
    """The write plan, or None when the card is too small for the layout (sdcard.py ends the program for that)."""
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return sdcard.build_plan(card_bytes, system, vendor)
    except SystemExit:
        return None
