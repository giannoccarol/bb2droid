#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Compare the NEEDED libraries and undefined symbols of the Adreno driver files with the
ARM32 system libraries of Android 12L.

Usage:
  python3 -I check-blob-symbols.py --blobs <driver root> --syslib <12L system/lib> \
      [--syslib <bionic folder> ...] --llvm-bin <NDK llvm bin> [--json out.json]

- Every *.so under the driver root is examined (vendor/lib, vendor/lib/egl).
- The NEEDED entries of each file are looked up (1) among the driver files, (2) in the
  --syslib folders in the order given.
- Undefined (UND) dynamic symbols are looked up in the transitive closure of NEEDED. For a
  symbol that is not found there, the report says where else in the 12L libraries it is
  defined, to tell apart symbols that moved to another library.
- TEXTREL, DT_FLAGS, SONAME and the hash style (DT_HASH/DT_GNU_HASH) are reported too.
The output is a Markdown table. This is static analysis: nothing is executed.
"""
import argparse
import json
import os
import re
import subprocess
import sys


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False).stdout


class Elf:
    def __init__(self, path, llvm):
        self.path = path
        self.name = os.path.basename(path)
        dyn = run([os.path.join(llvm, "llvm-readelf"), "-d", "-W", path])
        self.needed = re.findall(r"\(NEEDED\)\s+Shared library: \[(.+?)\]", dyn)
        m = re.search(r"\(SONAME\)\s+Library soname: \[(.+?)\]", dyn)
        self.soname = m.group(1) if m else self.name
        self.textrel = "(TEXTREL)" in dyn or re.search(r"\(FLAGS\).*TEXTREL", dyn) is not None
        self.has_gnu_hash = "(GNU_HASH)" in dyn
        self.has_sysv_hash = re.search(r"\(HASH\)", dyn) is not None
        m = re.search(r"\(FLAGS\)\s+(.*)", dyn)
        self.flags = m.group(1).strip() if m else ""
        self.undef = set()
        self.weak_undef = set()
        self.defined = set()
        nm = run([os.path.join(llvm, "llvm-nm"), "-D", "--format=posix", path])
        for line in nm.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            sym, typ = parts[0], parts[1]
            sym = sym.split("@")[0]
            if typ == "U":
                self.undef.add(sym)
            elif typ in ("w", "v"):
                self.weak_undef.add(sym)
            else:
                self.defined.add(sym)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blobs", required=True)
    ap.add_argument("--syslib", action="append", required=True)
    ap.add_argument("--llvm-bin", required=True)
    ap.add_argument("--json")
    ap.add_argument("--skip", action="append", default=[], help="name of a driver file to leave out")
    args = ap.parse_args()

    blobs = {}
    for root, _dirs, files in os.walk(args.blobs):
        for f in sorted(files):
            if f.endswith(".so") and f not in args.skip:
                e = Elf(os.path.join(root, f), args.llvm_bin)
                blobs[e.name] = e

    syscache = {}
    sysindex = {}  # name -> path

    for d in args.syslib:
        for f in sorted(os.listdir(d)):
            if f.endswith(".so") and f not in sysindex:
                p = os.path.realpath(os.path.join(d, f))
                if not os.path.exists(p):
                    # libc.so and others in an extracted system image are absolute links into /apex.
                    # They are found through a later --syslib.
                    continue
                sysindex[f] = os.path.join(d, f) if os.path.exists(os.path.join(d, f)) else p

    def syslib(name):
        if name in syscache:
            return syscache[name]
        p = sysindex.get(name)
        e = Elf(p, args.llvm_bin) if p else None
        syscache[name] = e
        return e

    def lookup(name):
        return blobs.get(name) or syslib(name)

    def closure(e):
        seen, order, todo = set(), [], list(e.needed)
        while todo:
            n = todo.pop(0)
            if n in seen:
                continue
            seen.add(n)
            lib = lookup(n)
            order.append((n, lib))
            if lib:
                todo.extend(lib.needed)
        return order

    # Index of the symbols defined anywhere in the 12L libraries (for the hints). Slow, so
    # it is only built when there is an unresolved symbol.
    global_index = None

    def where(sym):
        nonlocal global_index
        if global_index is None:
            global_index = {}
            for n in sorted(sysindex):
                lib = syslib(n)
                if lib:
                    for s in lib.defined:
                        global_index.setdefault(s, []).append(n)
        return global_index.get(sym, [])

    result = {}
    print("| File | NEEDED (direct) | NEEDED missing in 12L | TEXTREL | Hash | Unresolved / undefined symbols |")
    print("|---|---|---|---|---|---|")
    details = []
    for name, e in sorted(blobs.items()):
        clo = closure(e)
        missing_libs = [n for n in e.needed if lookup(n) is None]
        missing_trans = sorted({n for n, lib in clo if lib is None} - set(missing_libs))
        provided = set()
        for _n, lib in clo:
            if lib:
                provided |= lib.defined
        unresolved = sorted(s for s in e.undef if s not in provided and s not in e.defined)
        weak_unres = sorted(s for s in e.weak_undef if s not in provided and s not in e.defined)
        hints = {s: where(s) for s in unresolved}
        from_blob = [n for n in e.needed if n in blobs]
        from_sys = [n for n in e.needed if n not in blobs and lookup(n) is not None]
        result[name] = {
            "needed": e.needed, "needed_from_blobs": from_blob, "needed_from_system": from_sys,
            "missing_needed": missing_libs, "missing_transitive": missing_trans,
            "textrel": e.textrel, "gnu_hash": e.has_gnu_hash, "sysv_hash": e.has_sysv_hash,
            "flags": e.flags, "unresolved": hints, "weak_unresolved": weak_unres,
            "undef_count": len(e.undef),
        }
        hashk = "/".join(k for k, v in (("sysv", e.has_sysv_hash), ("gnu", e.has_gnu_hash)) if v)
        print("| `%s` | %s | %s | %s | %s | %d / %d |" % (
            name, " ".join(e.needed), " ".join(missing_libs) or "—",
            "yes" if e.textrel else "no", hashk, len(unresolved), len(e.undef)))
        if unresolved or missing_libs:
            details.append((name, missing_libs, hints))

    print()
    for name, missing_libs, hints in details:
        print("### `%s`" % name)
        if missing_libs:
            print("- NEEDED missing in 12L: %s" % ", ".join("`%s`" % m for m in missing_libs))
        for s, locs in sorted(hints.items()):
            print("- `%s` → %s" % (s, ("elsewhere in 12L: " + ", ".join(locs[:4])) if locs else "nowhere in 12L"))
        print()

    if args.json:
        with open(args.json, "w") as f:
            json.dump(result, f, indent=1, ensure_ascii=False, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
