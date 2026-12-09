#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks what is tracked, apart from its text.

    python3 -I tools/ci/check-tree.py

  - nothing is tracked under local/ (inputs that cannot be redistributed) or in an out/
    folder (build and test outputs), and no Python byte code or folder metadata;
  - every tracked *.xml file is well-formed;
  - in every tracked init *.rc file, each '$' outside a comment starts ${name} or $$. Android 11's
    init refuses anything else in a vendor file (system/core/init/util.cpp ExpandProps), and a
    service whose arguments it cannot expand aborts when it starts: shell variables and $(...)
    belong in a script that the service runs;
  - in every tracked init *.rc file, no backslash inside double quotes and no quote left open.
    init's tokenizer (system/core/init/tokenizer.cpp) does not escape inside quotes, so \" closes
    the string, and a quote left open swallows the rest of the file: on release-all5 the
    animation service did that, and nothing after it in init.classic.rc ran.
"""

import os
import sys
import xml.parsers.expat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402


def bare_dollars(text):
    """Line numbers of '$' that init would not expand (comment lines left out)."""
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith('#'):
            continue
        i = 0
        while i < len(line):
            if line[i] == '$':
                following = line[i + 1:i + 2]
                if following == '$':
                    i += 2
                    continue
                if following != '{':
                    lines.append(number)
                    break
            i += 1
    return lines


def quote_problems(text):
    """(line, reason) for what init's tokenizer reads otherwise than a shell would."""
    problems = []
    opened = None
    for number, line in enumerate(text.splitlines(), 1):
        if opened is None and line.lstrip().startswith('#'):
            continue
        i = 0
        while i < len(line):
            c = line[i]
            if opened is not None:
                if c == '\\':
                    problems.append((number, 'a backslash inside double quotes stays as it is'
                                     ' (init does not escape there)'))
                elif c == '"':
                    opened = None
            elif c == '\\':
                i += 1
            elif c == '"':
                opened = number
            i += 1
    if opened is not None:
        problems.append((opened, 'this double quote is never closed: init reads the rest of the'
                         ' file as one word'))
    return problems


def main():
    result = cilib.Result('tree')
    files = cilib.tracked_files()
    documents = 0
    init_files = 0
    for path in files:
        parts = path.split('/')
        if parts[0] == 'local' or 'out' in parts[:-1] or '__pycache__' in parts \
                or path.endswith('.pyc') or parts[-1] == '.DS_Store':
            result.fail('%s: must not be tracked (see .gitignore)' % path)
        if path.endswith('.xml'):
            documents += 1
            try:
                xml.parsers.expat.ParserCreate().Parse(cilib.read(path), True)
            except xml.parsers.expat.ExpatError as error:
                result.fail('%s:%d: XML is not well-formed (column %d)'
                            % (path, error.lineno, error.offset))
        if path.endswith('.rc'):
            init_files += 1
            text = cilib.read(path).decode('utf-8', 'replace')
            for number in bare_dollars(text):
                result.fail('%s:%d: a $ that is not ${name} or $$; init will not expand it'
                            ' (put the shell code in a script)' % (path, number))
            for number, reason in quote_problems(text):
                result.fail('%s:%d: %s' % (path, number, reason))
    result.finish('%d files, %d XML documents, %d init files' % (len(files), documents, init_files))


if __name__ == '__main__':
    main()
