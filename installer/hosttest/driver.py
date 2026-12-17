#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Runs the installer for the host tests with the firmware profile of the fake phone.

The real profile (installer/lib/profile.py) names the SHA-256 of two stock programs and of
BB10's Wi-Fi, Bluetooth and GPU files, which a fake phone cannot hold. This driver replaces those
values with the ones of the fake's stand-in files and then calls the installer's command line
unchanged. B2D_TEST_CAL_VARIANTS (comma-separated, default classicrow_7) names the Wi-Fi
calibration variants the profile knows. installer/bb2droid itself has no way to change the
profile.

Fork, the Adreno user-space driver: the profile's files are fetched from the network, which a host
test must not touch. Without B2D_TEST_GPU_DRIVER the profile here names no driver file, and the
installer runs as it did before it knew of one. With it the profile names the fake's stand-ins,
fetched from B2D_TEST_GPU_SOURCE, a file URL with the two places for commit and path
(fakephone.gpu_driver_source makes the folder).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import fakephone  # noqa: E402
from lib import cli, go, profile  # noqa: E402

profile.FIRMWARE = fakephone.firmware_profile()
profile.RADIO = fakephone.radio_profile(tuple(os.environ.get('B2D_TEST_CAL_VARIANTS', 'classicrow_7').split(',')))
profile.GPU_DRIVER = fakephone.gpu_driver_profile() if os.environ.get('B2D_TEST_GPU_DRIVER') else ()
profile.GPU_DRIVER_SOURCE = os.environ.get('B2D_TEST_GPU_SOURCE', 'file:///nowhere/%s/%s')
exec(fakephone.GO_TEST_SOURCE, go.__dict__)     # the waits of `go` do not wait (fakephone.py says what else)
sys.exit(cli.main())
