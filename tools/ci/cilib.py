# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Shared helpers of the checks in tools/ci: the file list, allow-lists, result lines.

The checks print paths, line numbers and counts. They never print the text they matched,
because their output ends up in a public job log.
"""

import fnmatch
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# What .gitignore excludes, for a tree that is not a git checkout (an unpacked archive).
_IGNORED_DIRS = {'.git', 'out', '__pycache__'}
_IGNORED_FILES = {'.DS_Store'}


def tracked_files():
    """Paths of the files git tracks, relative to the repository root, sorted.

    In a git checkout this is `git ls-files`. Elsewhere the tree is walked and the entries
    of .gitignore are left out.
    """
    try:
        top = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, check=True).stdout.strip()
        if os.path.realpath(top) == os.path.realpath(ROOT):
            out = subprocess.run(['git', '-C', ROOT, 'ls-files', '-z'],
                                 capture_output=True, check=True).stdout
            names = [n.decode('utf-8', 'surrogateescape') for n in out.split(b'\0') if n]
            return sorted(n for n in names if os.path.isfile(os.path.join(ROOT, n)))
    except (OSError, subprocess.CalledProcessError):
        pass
    print('note: not a git checkout; every file outside local/ and out/ is checked', file=sys.stderr)
    names = []
    for folder, dirs, files in os.walk(ROOT):
        rel = os.path.relpath(folder, ROOT)
        dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS and not (rel == '.' and d == 'local')]
        for name in files:
            if name in _IGNORED_FILES or name.endswith('.pyc'):
                continue
            names.append(os.path.normpath(os.path.join(rel, name)).replace(os.sep, '/'))
    return sorted(names)


def read(path):
    with open(os.path.join(ROOT, path), 'rb') as f:
        return f.read()


def text_of(data):
    """The file as text, or None for a binary file.

    NUL bytes are dropped first so that UTF-16 text is still searched; what is left must be
    mostly printable.
    """
    data = data.replace(b'\0', b'')
    sample = data[:8192]
    odd = sum(1 for b in sample if b < 9 or 13 < b < 32)
    if sample and odd * 20 > len(sample):
        return None
    return data.decode('utf-8', 'replace')


def line_of(text, offset):
    return text.count('\n', 0, offset) + 1


class AllowList:
    """Lines of `<path or glob> <key> <count>`; `#` starts a comment.

    A file may hold up to <count> matches of <key>. The list holds no matched text.
    """

    def __init__(self, path):
        self.path = path
        self.entries = []
        self.errors = []
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            return
        with open(full, encoding='utf-8') as f:
            for number, line in enumerate(f, 1):
                line = line.split('#', 1)[0].split()
                if not line:
                    continue
                if len(line) != 3 or not line[2].isdigit():
                    self.errors.append('%s:%d: expected "<path> <key> <count>"' % (path, number))
                    continue
                self.entries.append([line[0], line[1], int(line[2]), False])

    def allowed(self, path, key):
        best = 0
        for entry in self.entries:
            if entry[1] == key and (entry[0] == path or fnmatch.fnmatchcase(path, entry[0])):
                entry[3] = True
                best = max(best, entry[2])
        return best

    def unused(self):
        return ['%s %s' % (e[0], e[1]) for e in self.entries if not e[3]]


class Result:
    def __init__(self, name):
        self.name = name
        self.failures = 0

    def fail(self, message):
        self.failures += 1
        print('FAIL %s: %s' % (self.name, message))

    def note(self, message):
        print('note %s: %s' % (self.name, message))

    def finish(self, summary):
        print('%s: %s, %d failure%s' % (self.name, summary, self.failures,
                                        '' if self.failures == 1 else 's'))
        sys.exit(1 if self.failures else 0)


def lines_text(numbers, limit=8):
    numbers = sorted(set(numbers))
    shown = ','.join(str(n) for n in numbers[:limit])
    return shown + (',...' if len(numbers) > limit else '')
