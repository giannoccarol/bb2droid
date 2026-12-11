# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""The Adreno 225 user-space driver, for a release whose images do not carry it (fork).

No published image holds the driver's files: their source states no licence that allows passing them on. The
build fetches them from a pinned source for the builder's own phone
(devices/classic/android/graphics/fetch-blobs.sh); for a published release the installer does the same on the
user's computer, so that a release installs without anyone building from source:

  - the files are those of profile.GPU_DRIVER, each from the same source and commit as the build's, and each is
    taken only when its size and SHA-256 are the ones listed there. Nothing else decides what is accepted: not the
    source, not the folder given, not the cache;
  - they are kept in <configuration folder>/cache/gpu-driver/, so a later run needs no network;
  - --gpu-driver FOLDER takes them from a folder instead (files by their names, or in the layout of the source,
    vendor/lib/...; local/gpu-driver/patched of a build is such a folder), and nothing is fetched;
  - --without-gpu-driver takes none: Android then renders in software;
  - without either option the files are fetched for the standard flavour, whose images never carry them, and not
    for the dev flavour, whose images usually do.

Each file is then compressed with gzip. The firmware step uploads the compressed files to the phone, where
installer/phone/firmware.sh puts them into the firmware area after BB10's own Wi-Fi and Bluetooth files; Android
unpacks them at every boot and checks each against the list in its vendor image. Removing bb2droid clears the
area, and the driver with it.

A file that cannot be fetched, or that differs, refuses the installation before anything on the phone is changed;
a dry run fetches nothing.
"""
import gzip
import hashlib
import os
import urllib.error
import urllib.request

from . import profile
from .transport import Refusal

CACHE = 'gpu-driver'
TIMEOUT_S = 60
NONE, FOLDER, FETCH = 'none', 'folder', 'fetch'
HOW = ('Run the command again when this computer is online; or fetch the files on another computer and give their '
       'folder with --gpu-driver FOLDER; or install without the driver, --without-gpu-driver: Android then renders '
       'in software (slow), and the driver can be added by a later run.')


def wanted(options, flavour):
    """Where the driver comes from for this run: NONE, FOLDER or FETCH."""
    if getattr(options, 'without_gpu_driver', False):
        return NONE
    if getattr(options, 'gpu_driver', None):
        return FOLDER
    return FETCH if flavour == 'standard' else NONE


def matches(entry, data):
    _slot, _name, size, sha256, _commit, _path = entry
    return len(data) == size and hashlib.sha256(data).hexdigest() == sha256


def _read(path, entry):
    """The bytes of a file when it is one of the right size (nothing larger is read), else None."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) != entry[2]:
            return None
        with open(path, 'rb') as source:
            return source.read()
    except OSError:
        return None


def from_folder(folder):
    """Every file from a folder, by name or in the layout of the source. Raises Refusal."""
    files = []
    for entry in profile.GPU_DRIVER:
        _slot, name, _size, _sha256, _commit, path = entry
        data = None
        for candidate in (os.path.join(folder, name), os.path.join(folder, path)):
            data = _read(candidate, entry)
            if data is not None and matches(entry, data):
                break
            data = None
        if data is None:
            raise Refusal('gpu-driver', 'The GPU driver folder %s has no %s with the expected size and SHA-256 (also '
                                        'looked for %s there). Nothing was changed on the phone.' % (folder, name, path))
        files.append((entry, data))
    return files


def cached(cache):
    """The files of the cache when all of them are there and match, else None."""
    files = []
    for entry in profile.GPU_DRIVER:
        data = _read(os.path.join(cache, CACHE, entry[1]), entry)
        if data is None or not matches(entry, data):
            return None
        files.append((entry, data))
    return files


def _fetch(entry):
    """One file from the source. Raises Refusal."""
    _slot, name, size, _sha256, commit, path = entry
    url = profile.GPU_DRIVER_SOURCE % (commit, path)
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as answer:
            data = answer.read(size + 1)
    except (OSError, ValueError, urllib.error.URLError) as problem:
        raise Refusal('gpu-driver', 'The GPU driver file %s could not be fetched from %s (%s). Nothing was changed on '
                                    'the phone. %s' % (name, url, problem, HOW))
    if not matches(entry, data):
        raise Refusal('gpu-driver', 'The GPU driver file %s fetched from %s is not the expected file (size or '
                                    'SHA-256 differ). It was not kept. Nothing was changed on the phone. %s'
                      % (name, url, HOW))
    return data


def fetch(cache, say):
    """Every file: from the cache when it is there and matches, else from the source, and then kept in the cache."""
    folder = os.path.join(cache, CACHE)
    files, fetched = [], 0
    for entry in profile.GPU_DRIVER:
        name = entry[1]
        data = _read(os.path.join(folder, name), entry)
        if data is None or not matches(entry, data):
            say('  fetching %s' % name)
            data = _fetch(entry)
            os.makedirs(folder, mode=0o700, exist_ok=True)
            part = os.path.join(folder, name + '.part')
            with open(part, 'wb') as target:
                target.write(data)
            os.replace(part, os.path.join(folder, name))
            fetched += 1
        files.append((entry, data))
    return files, fetched


def packed(files):
    """[(slot, gzip-compressed bytes)] for the firmware area. The same bytes for the same file on one computer."""
    return [(entry[0], gzip.compress(data, compresslevel=9, mtime=0)) for entry, data in files]


def pins(slots):
    """The pins of the compressed files as arguments for the phone-side script: <slot>=<sha256>:<size>."""
    return ['%s=%s:%d' % (slot, hashlib.sha256(data).hexdigest(), len(data)) for slot, data in slots]
