#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks the language of the tracked files.

    python3 -I tools/ci/check-wording.py [--list]

  hangul   Hangul characters. The repository is English only; the Android localisation
           resources under a res/values-ko/ folder are the exception and are not searched.
  word:*   words and paths that belong to the private notes the project was developed
           with and say nothing to a reader of this repository (the list is WORDS below).
           Describe the thing itself instead.

A file fails when it holds more matches than .github/check-allow.txt grants it
(`<path> <key> <count>`). The output is path, key, count and line numbers.
--list prints every path and key that has matches, in the allow-list's format.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402

# Hangul Jamo, Hangul Compatibility Jamo, Hangul Syllables.
HANGUL = '[%s-%s%s-%s%s-%s]' % tuple(chr(c) for c in (0x1100, 0x11FF, 0x3131, 0x318E, 0xAC00, 0xD7A3))
WORDS = [
    ('hangul', re.compile(HANGUL)),
    ('word:track', re.compile(r'\btrack ?[12]\b', re.I)),
    ('word:route', re.compile(r'\broute[- ][abc]\b', re.I)),
    ('word:reports', re.compile(r'\breports/')),
    ('word:notes', re.compile(r'HANDOFF\.md|WORKBOARD')),
    ('word:backup', re.compile(r'\bbackup/')),
    ('word:autoroot', re.compile(r'firmware/autoroot')),
    ('word:agent', re.compile(r'\bsub-?agents?\b', re.I)),
    ('word:session', re.compile(r'\bsessions?\b', re.I)),
]
# This file and the allow-list have to name the words, so they are not searched.
NOT_SEARCHED = ('tools/ci/check-wording.py', '.github/check-allow.txt')

def main():
    listing = '--list' in sys.argv[1:]
    allow = cilib.AllowList('.github/check-allow.txt')
    result = cilib.Result('wording')
    for error in allow.errors:
        result.fail(error)
    files = cilib.tracked_files()
    for path in files:
        text = cilib.text_of(cilib.read(path))
        if text is None or path in NOT_SEARCHED:
            continue
        for key, pattern in WORDS:
            if key == 'hangul' and '/res/values-ko/' in '/' + path:
                continue
            lines = [cilib.line_of(text, match.start()) for match in pattern.finditer(text)]
            if not lines:
                continue
            if listing:
                print('%s %s %d' % (path, key, len(lines)))
                continue
            granted = allow.allowed(path, key)
            if len(lines) > granted:
                result.fail('%s %s count=%d allowed=%d lines=%s'
                            % (path, key, len(lines), granted, cilib.lines_text(lines)))
    if not listing:
        result.finish('%d files' % len(files))


if __name__ == '__main__':
    main()
