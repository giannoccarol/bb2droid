#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks what is tracked, apart from its text.

    python3 -I tools/ci/check-tree.py

  - nothing is tracked under local/ (inputs that cannot be redistributed) or in an out/
    folder (build and test outputs), and no Python byte code or folder metadata;
  - every tracked *.xml file is well-formed.
"""

import os
import sys
import xml.parsers.expat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cilib  # noqa: E402


def main():
    result = cilib.Result('tree')
    files = cilib.tracked_files()
    documents = 0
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
    result.finish('%d files, %d XML documents' % (len(files), documents))


if __name__ == '__main__':
    main()
