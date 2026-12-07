#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Fails when a link put anything from the BB10 SDK into the output file.

    check-no-sdk-code.py MAP SDK_PREFIX SDK_DIR [SHARED_LIBRARY ...]

MAP             link map written by GNU ld (-Map)
SDK_PREFIX      path under which the linker saw the SDK's library folder (for example /sdk)
SDK_DIR         the same folder on this machine (local/bb10-sysroot/armle-v7/lib)
SHARED_LIBRARY  file names under SDK_PREFIX that the link may name; default libc.so.3

An executable may only REFER to the phone's shared libraries: the linker reads their symbol
tables and copies no code or data from them. The check therefore accepts, from the SDK, nothing
but the listed shared libraries, and verifies that each really is an ELF shared object (a file
named like one can also be a linker script that pulls in a static archive). It fails when
  * an input file comes from the SDK and is not one of those shared libraries,
  * an input file is an absolute path outside the SDK (a toolchain's own start-up object or
    compiler support library, for instance),
  * an archive member was included from anywhere,
  * any section of the output is attributed to a file under the SDK.
Every other input is a relative path, that is, an object compiled from this repository into the
build folder. Prints one PASS line, or the reasons and exit status 1.
"""
import os
import re
import struct
import sys

ET_DYN = 3


def is_shared_object(path):
    try:
        with open(path, "rb") as handle:
            header = handle.read(18)
    except OSError:
        return False
    return len(header) == 18 and header[:4] == b"\x7fELF" and struct.unpack_from("<H", header, 16)[0] == ET_DYN


def check(map_text, prefix, sdk_dir, allowed):
    prefix = prefix.rstrip("/") + "/"
    problems = []
    own = []
    shared = []
    lines = map_text.splitlines()
    if not any(line.startswith("Linker script and memory map") for line in lines):
        return ["not a GNU ld link map (no 'Linker script and memory map' heading)"], own, shared

    # 1. Archive members: the section between its heading and the next heading.
    in_archives = False
    for line in lines:
        if line.startswith("Archive member included"):
            in_archives = True
            continue
        if in_archives:
            if line and not line[0].isspace() and re.search(r"\.a\(.*\)", line):
                problems.append("archive member included: " + line.strip())
            elif line and not line[0].isspace() and not line.startswith("/") and "(" not in line:
                in_archives = False

    # 2. Input files.
    for line in lines:
        match = re.match(r"LOAD (.+)$", line)
        if not match:
            continue
        path = match.group(1).strip()
        if path == "linker stubs":
            continue
        if path.startswith(prefix):
            name = path[len(prefix):]
            if name not in allowed:
                problems.append("input from the SDK that is not an allowed shared library: " + path)
            elif not is_shared_object(os.path.join(sdk_dir, name)):
                problems.append("not an ELF shared object: %s (%s)" % (path, os.path.join(sdk_dir, name)))
            else:
                shared.append(name)
        elif path.startswith("/"):
            problems.append("input from outside the build folder: " + path)
        elif re.search(r"\.(a|so)(\.|$)", os.path.basename(path)):
            problems.append("library among the project's inputs: " + path)
        else:
            own.append(path)
    if not own:
        problems.append("no object of the project on the link line")

    # 3. Output sections attributed to a file of the SDK (any line that ends with such a path,
    #    with or without an archive member in brackets).
    attributed = re.compile(r"\s(" + re.escape(prefix) + r"\S+)$")
    for line in lines:
        if line.startswith("LOAD "):
            continue
        match = attributed.search(line)
        if match:
            problems.append("output section attributed to the SDK: " + " ".join(line.split()))
    return problems, own, shared


def main(argv):
    if len(argv) < 4:
        sys.stderr.write(__doc__)
        return 2
    map_path, prefix, sdk_dir = argv[1:4]
    allowed = argv[4:] or ["libc.so.3"]
    with open(map_path, encoding="utf-8", errors="replace") as handle:
        problems, own, shared = check(handle.read(), prefix, sdk_dir, allowed)
    if problems:
        for problem in problems:
            sys.stderr.write("FAIL check: no-sdk-code: %s\n" % problem)
        return 1
    print("PASS check: no-sdk-code: %d input objects, all built here (%s); from the SDK only shared-library references (%s)"
          % (len(own), " ".join(own), " ".join(shared) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
