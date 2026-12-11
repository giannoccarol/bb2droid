# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""A fake phone and a fixture release for the desktop installer, made with the installer's own host-test tools
(installer/hosttest): the same fake, the same release, the same firmware profile the command line is tested with."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(os.path.dirname(HERE))
TESTS = os.path.join(INSTALLER, 'hosttest')
for folder in (TESTS, INSTALLER, os.path.dirname(HERE)):
    if folder not in sys.path:
        sys.path.insert(0, folder)
import fakephone  # noqa: E402
import make_fixture_release  # noqa: E402
from lib import profile  # noqa: E402

CARD_MIB = 1536
PHRASE = 'erase card %d MiB' % CARD_MIB


def shell():
    found = os.environ.get('B2D_FAKE_SH')
    for name in ('ksh', 'ksh93', 'mksh', 'loksh', 'oksh'):
        found = found or shutil.which(name)
    if not found:
        raise SystemExit('the fake phone needs a ksh (ksh, ksh93, mksh, loksh, oksh)')
    return found


def make(work):
    """Build the fixture release and a fresh fake phone under `work`, point the installer at them, and give the
    installer the fake's firmware profile. Returns (release folder, phone folder, configuration folder)."""
    os.makedirs(work, exist_ok=True)
    tool = os.path.join(work, 'sha256-file')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c17', '-O2', '-o', tool,
                    os.path.join(INSTALLER, '..', 'bb10', 'boot-chooser', 'sha256-file.c')], check=True)
    release = os.path.join(work, 'release')
    make_fixture_release.make(release, tool)
    phone = fakephone.create(os.path.join(work, 'phone'), shell(), CARD_MIB)
    config = os.path.join(work, 'config')
    os.environ.update(B2D_FAKE_ROOT=phone, B2D_FAKE_SH=shell(), BB2DROID_CONFIG_DIR=config,
                      BB2DROID_SSH=os.path.join(TESTS, 'fake-phone', 'ssh'))
    profile.FIRMWARE = fakephone.firmware_profile()
    profile.RADIO = fakephone.radio_profile()
    # No GPU driver file: the real ones are fetched from the network, which a host test does not touch
    # (installer/hosttest tests the fetch with stand-ins).
    profile.GPU_DRIVER = ()
    return release, phone, config
