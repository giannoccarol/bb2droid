#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Static check of the priv-app permission allow-lists in a built system image folder.

Runs inside the build container (it needs aapt2):
  python3 -I /bb2droid/android/gapps/check-privapp.py /lineage/out/target/product/classic \\
      /lineage/out/host/linux-x86/bin/aapt2 [package ...]

Why: LineageOS sets ro.control_privapp_permissions=enforce. When a priv-app of the system
image requests a signature|privileged permission defined by the platform (package android)
that is not in an allow-list under etc/permissions/*.xml of the same partition,
PackageManager throws IllegalStateException("Signature|privileged permissions not in
privapp-permissions allowlist") during boot and system_server dies again and again. This
script reproduces that decision (PermissionManagerService: platform permissions only,
priv-apps only, packages other than the platform only, updated system apps excluded, one
list per partition).

Output: per app the number of platform privileged permissions it requests and how many
are allowed (permission), denied (deny-permission) or missing. Exit code 1 if anything is
missing.
"""
import glob
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

PRIVILEGED = 0x10

def xmltree(aapt2, apk):
    return subprocess.run([aapt2, 'dump', 'xmltree', '--file', 'AndroidManifest.xml', apk],
                          check=True, capture_output=True, text=True).stdout

def parse_manifest(text):
    """(package, [element]): of each element only android:name and protectionLevel are kept."""
    pkg = None
    elems = []
    cur = None
    for line in text.splitlines():
        m = re.match(r'\s*E: (\S+) \(line=', line)
        if m:
            cur = {'tag': m.group(1)}
            elems.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r'\s*A: (?:http://schemas.android.com/apk/res/android:)?(\w+)\(0x[0-9a-f]+\)=(.*)$', line)
        if not m:
            m = re.match(r'\s*A: (package)=(.*)$', line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if key == 'package' and cur['tag'] == 'manifest':
            pkg = re.match(r'"([^"]*)"', val).group(1)
        elif key == 'name':
            mm = re.match(r'"([^"]*)"', val)
            if mm:
                cur['name'] = mm.group(1)
        elif key == 'protectionLevel':
            mm = re.search(r'0x([0-9a-f]+)$', val)
            if mm:
                cur['prot'] = int(mm.group(1), 16)
    return pkg, elems

def platform_privileged(aapt2, product_out):
    fw = os.path.join(product_out, 'system/framework/framework-res.apk')
    _, elems = parse_manifest(xmltree(aapt2, fw))
    return {e['name'] for e in elems if e['tag'] == 'permission' and 'name' in e and e.get('prot', 0) & PRIVILEGED}

def allowlists(perm_dir):
    allow, deny = {}, {}
    for f in sorted(glob.glob(os.path.join(perm_dir, '*.xml'))):
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError as e:
            print('warning: could not read %s: %s' % (f, e))
            continue
        for pp in root.iter('privapp-permissions'):
            p = pp.get('package')
            for x in pp.iter('permission'):
                allow.setdefault(p, set()).add(x.get('name'))
            for x in pp.iter('deny-permission'):
                deny.setdefault(p, set()).add(x.get('name'))
    return allow, deny

def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    product_out, aapt2 = sys.argv[1], sys.argv[2]
    plat = platform_privileged(aapt2, product_out)
    print('privileged permissions in framework-res: %d' % len(plat))
    # priv-app folder and allow-list folder per partition (system-as-root; product and
    # system_ext live under system)
    parts = {
        'system': ('system/priv-app', 'system/etc/permissions'),
        'system_ext': ('system/system_ext/priv-app', 'system/system_ext/etc/permissions'),
        'product': ('system/product/priv-app', 'system/product/etc/permissions'),
    }
    only = set(sys.argv[3:])  # package names: check only these
    bad = 0
    for part, (appdir, permdir) in parts.items():
        allow, deny = allowlists(os.path.join(product_out, permdir))
        for apk in sorted(glob.glob(os.path.join(product_out, appdir, '*', '*.apk'))):
            pkg, elems = parse_manifest(xmltree(aapt2, apk))
            if pkg == 'android' or (only and pkg not in only):
                continue
            req = {e['name'] for e in elems if e['tag'] in ('uses-permission', 'uses-permission-sdk-23') and 'name' in e}
            need = sorted(req & plat)
            a, d = allow.get(pkg, set()), deny.get(pkg, set())
            miss = [p for p in need if p not in a and p not in d]
            print('%-10s %-45s requested %2d  allowed %2d  denied %2d  missing %d  (%s)' % (
                part, pkg, len(need), len([p for p in need if p in a]), len([p for p in need if p in d]),
                len(miss), os.path.relpath(apk, product_out)))
            for p in miss:
                print('    missing: %s' % p)
            bad += len(miss)
    print('result: %s' % ('pass (no allow-list entry missing)' if bad == 0 else 'FAIL (%d missing)' % bad))
    sys.exit(1 if bad else 0)

if __name__ == '__main__':
    main()
