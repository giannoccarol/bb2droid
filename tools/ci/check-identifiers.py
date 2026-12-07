#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Counts strings that have the shape of a personal or device identifier in tracked files.

    python3 -I tools/ci/check-identifiers.py [--allow .github/identifier-allow.txt] [--list]

Shapes:
  imei      15 decimal digits that pass the Luhn check and are not part of a longer number
  mac       six hexadecimal pairs joined by ":" or "-"
  bb-pin    the word PIN followed by eight hexadecimal digits
  home-path /Users/<name> or /home/<name>
  email     <name>@<host>, except Android service names (@<version>-...), reserved example
            domains and GitHub's noreply form
  serial    the name serialno, imei or bsn, an equals sign and a value

A file fails when it holds more matches of a shape than the allow-list grants it. The output
is path, shape, count and line numbers, never the matched text. This check knows shapes
only. It cannot recognise the identifiers of a particular person or phone; search for your
own values before you push.

--list prints every path and shape that has matches in the allow-list's format (for
reviewing or rebuilding the list) and always succeeds.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402

HEX = '0-9A-Fa-f'
SHAPES = [
    ('imei', re.compile(r'(?<![%s])\d{15}(?![%s])' % (HEX, HEX))),
    ('mac', re.compile(r'(?<![%s:-])(?:[%s]{2}[:-]){5}[%s]{2}(?![%s:-])' % (HEX, HEX, HEX, HEX))),
    ('bb-pin', re.compile(r'\bPIN\b[\s:=#"\']{0,4}(?:0x)?[%s]{8}\b' % HEX, re.I)),
    ('home-path', re.compile(r'/(?:Users|home)/[A-Za-z0-9._-]+')),
    ('email', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')),
    ('serial', re.compile(r'\b(?:serialno|imei|bsn)\s*=\s*[0-9A-Za-z]{4,}', re.I)),
]
EMAIL_NOT_PERSONAL = re.compile(
    r'@(?:\d+\.\d+'                                   # Android service name: name@1.0-service
    r'|(?:[A-Za-z0-9-]+\.)*example(?:\.(?:org|com|net))?$'
    r'|users\.noreply\.github\.com$)', re.I)


def luhn(digits):
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def counts(text):
    found = {}
    for shape, pattern in SHAPES:
        for match in pattern.finditer(text):
            if shape == 'imei' and not luhn(match.group()):
                continue
            if shape == 'email' and EMAIL_NOT_PERSONAL.search(match.group()):
                continue
            found.setdefault(shape, []).append(cilib.line_of(text, match.start()))
    return found


def main():
    args = sys.argv[1:]
    listing = '--list' in args
    allow_path = '.github/identifier-allow.txt'
    if '--allow' in args:
        allow_path = args[args.index('--allow') + 1]
    allow = cilib.AllowList(allow_path)
    result = cilib.Result('identifiers')
    for error in allow.errors:
        result.fail(error)
    files = cilib.tracked_files()
    total = 0
    for path in files:
        text = cilib.text_of(cilib.read(path))
        if text is None:
            continue
        for shape, lines in sorted(counts(text).items()):
            total += len(lines)
            if listing:
                print('%s %s %d' % (path, shape, len(lines)))
                continue
            granted = allow.allowed(path, shape)
            if len(lines) > granted:
                result.fail('%s %s count=%d allowed=%d lines=%s'
                            % (path, shape, len(lines), granted, cilib.lines_text(lines)))
    if listing:
        return
    for entry in allow.unused():
        result.note('allow-list entry matches nothing any more: %s' % entry)
    result.finish('%d files, %d matches of identifier shapes' % (len(files), total))


if __name__ == '__main__':
    main()
