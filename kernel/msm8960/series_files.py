# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Kernel files that exist only in the patch series, for the host tests in this folder.

The board code of the BlackBerry Classic is not checked in as files: it is the sum of
patches/*.patch on the base commit.  A host test that wants to compile or read one of the
files the series creates (a header, a driver) gets it from here:

    from series_files import extract
    tree = extract(['arch/arm/mach-msm/include/mach/q20_tz_proto.h'], 'out/work/my-test')
    # -> out/work/my-test/arch/arm/mach-msm/include/mach/q20_tz_proto.h

Only files created by the series can be extracted (their first patch is a "new file");
the parts of every patch that touch the wanted files are applied in order with patch(1).
PATCHES_DIR=<folder> selects another patch folder (default: patches/ next to this file).
"""
import glob
import os
import re
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))


def patch_dir():
    return os.environ.get('PATCHES_DIR') or os.path.join(HERE, 'patches')


def _sections(text):
    """(path, diff text) for every file section of one git format-patch mail."""
    out = []
    parts = re.split(r'(?m)^(?=diff --git a/)', text)
    for part in parts[1:]:
        m = re.match(r'diff --git a/(\S+) b/(\S+)\n', part)
        if not m:
            continue
        # The mail ends with the "-- \n<git version>" signature after the last section.
        part = re.split(r'(?m)^-- $', part)[0]
        out.append((m.group(2), part))
    return out


def extract(paths, dest):
    """Rebuild the given series-created kernel files under dest; returns dest."""
    patches = sorted(glob.glob(os.path.join(patch_dir(), '*.patch')))
    if not patches:
        raise SystemExit('no patches in %s' % patch_dir())
    wanted = set(paths)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    seen = set()
    for p in patches:
        with open(p, encoding='utf-8', errors='surrogateescape') as f:
            text = f.read()
        for path, diff in _sections(text):
            if path not in wanted:
                continue
            if path not in seen and 'new file mode' not in diff.split('\n@@', 1)[0]:
                raise SystemExit('%s is not created by the patch series (first touched in %s)'
                                 % (path, os.path.basename(p)))
            seen.add(path)
            r = subprocess.run(['patch', '-p1', '-s', '-N', '-d', dest],
                               input=diff.encode('utf-8', 'surrogateescape'),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if r.returncode != 0:
                raise SystemExit('patch(1) failed on %s from %s:\n%s'
                                 % (path, os.path.basename(p), r.stdout.decode('utf-8', 'replace')))
    missing = wanted - seen
    if missing:
        raise SystemExit('not in the patch series (%s): %s' % (patch_dir(), ', '.join(sorted(missing))))
    return dest
