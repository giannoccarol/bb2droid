#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks the licence header of every tracked file.

    python3 -I tools/ci/check-spdx.py [--list]

A file passes when one of its first five lines holds `SPDX-License-Identifier: <expression>`,
every licence named in the expression has its text in LICENSES/<name>.txt, and the line
`Copyright The bb2droid Authors` follows within the first six lines.

Files that legitimately differ are granted in .github/check-allow.txt:
  <path or glob> no-header 1      no header at all: data without a comment syntax, binary
                                  files, patch files, licence texts, files that keep the
                                  complete notice of the code they were adapted from
  <path or glob> no-copyright 1   an SPDX line but another copyright notice
A binary file needs a `no-header` entry too, so that a new one is noticed.
--list prints the files that have no complete header, in the allow-list's format.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402

SPDX = re.compile(r'SPDX-License-Identifier:\s*([A-Za-z0-9 .()+-]+)')
COPYRIGHT = 'Copyright The bb2droid Authors'


def problem(path, known):
    """None, or (allow-list key, message)."""
    text = cilib.text_of(cilib.read(path))
    if text is None:
        return 'no-header', 'binary file'
    head = text.split('\n')[:6]
    match = None
    for line in head[:5]:
        match = SPDX.search(line)
        if match:
            break
    if not match:
        return 'no-header', 'no SPDX-License-Identifier in the first five lines'
    expression = re.sub(r'\s*(--|\*/)?\s*$', '', match.group(1))
    names = [word.strip('()') for word in expression.split()]
    for name in names:
        if name and name not in ('WITH', 'AND', 'OR') and 'LICENSES/%s.txt' % name not in known:
            return 'unknown', 'licence without a text in LICENSES/: %s' % name
    if not any(COPYRIGHT in line for line in head):
        return 'no-copyright', 'no "%s" line after the SPDX line' % COPYRIGHT
    return None


def main():
    listing = '--list' in sys.argv[1:]
    allow = cilib.AllowList('.github/check-allow.txt')
    result = cilib.Result('licence-headers')
    for error in allow.errors:
        result.fail(error)
    files = cilib.tracked_files()
    known = set(files)
    exempt = 0
    for path in files:
        found = problem(path, known)
        if found is None:
            continue
        key, message = found
        if listing:
            print('%s %s 1' % (path, key))
        elif key != 'unknown' and (allow.allowed(path, key) or allow.allowed(path, 'no-header')):
            exempt += 1
        else:
            result.fail('%s: %s' % (path, message))
    if not listing:
        result.finish('%d files, %d exempt by the allow-list' % (len(files), exempt))


if __name__ == '__main__':
    main()
