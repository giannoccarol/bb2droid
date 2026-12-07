# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Builds the folder that fake-phone/ssh treats as a phone, and compares two states of it.

The folder holds the phone's paths as the installer's scripts know them (var/addons,
var/rootdata, apps, pps, proc/boot, dev/emmc/sd0 as a sparse file, accounts).

What a phone-side script can run is what a phone has, and nothing else: its PATH is proc/boot
and bin, where bin holds links to the computer's programs of TOOLS only. BB10 has no rmdir,
printf, head, tr, uniq, paste, id, strings, xargs, find, od, tee, diff or seq (seen on a
phone), so none of them is there and a script that calls one fails here as it does on the
phone. In proc/boot are stand-ins for the commands whose real behaviour needs a phone, or
differs from the computer's:

  ls         numeric owner and group come from .fake/owners (default 0 0, as for root); the card
             file is shown as a block device; /proc/<pid>/as is owned by root unless .fake/notroot
  chown      records the owner in .fake/owners
  pathtrust  `!path` registers, `-t path` asks (.fake/trusted)
  mount, umount   .fake/mounts; umount fails while .fake/umount-fails exists
  df         free space from .fake/df-free-kb; no output while .fake/df-fails exists
  dd         refuses skip= on the card (on BB10 that reads from the start of the card, so no code
             path may depend on it) and keeps the card file's length when writing into it
  sync       nothing
  date       a fixed time, so that two runs leave identical files. `date -t` prints the seconds
             since 1970, as on BB10; `date +%s` prints `%s`, as on BB10
  cksum      of standard input prints three fields, `<sum>      <size> STDIN`, as on BB10
  grep       has no -o and no -A, takes a backslash and bar in a pattern for an error and refuses an empty
             pattern, as on BB10
  pidin      `pidin info` with the BootTime of .fake/boot
  sh         the shell under test
  sleep      (fakebin/sleep, also bin/sleep) does not wait: it plays the stock installer service,
             answering job objects under pps/system/installer/upd/current. Like the real one it
             gives no result for a package_location longer than PATH_LIMIT characters;
             .fake/installer-fails makes it fail
The battery object, the stock app folder with dots in its name and the absence of
/var/rootdata/bb2droid and of /pps/services/power/battery are as seen on a phone.
"""
import hashlib
import os
import shutil
import stat
import sys

MIB = 1 << 20
# the folder name of a stock app has dots after the package name
STOCK_APP = 'apps/sys.smartcardnfcdriver.testDev_card.nfc.driver_fake0'
# The programs of the computer a phone-side script may run: the ones BB10 has among those the scripts use.
TOOLS = ('awk', 'cat', 'chmod', 'cp', 'cut', 'mkdir', 'mv', 'rm', 'sed')
# Absent on BB10 (seen on a phone). The tests check that the fake has none of them.
ABSENT = ('rmdir', 'printf', 'head', 'tr', 'uniq', 'paste', 'id', 'strings', 'xargs', 'find', 'od', 'tee', 'diff',
          'seq')
# The stock app installer answers for a package_location of 24, 37 and 48 characters and never for one of 61.
PATH_LIMIT = 48
BATTERY = ('@status\nBatteryInfo:json:{"BatteryState":"READY","BatteryStatus":{"BatteryPresent":"YES","BatteryId":346,'
           '"StateOfBattery":"OK","StateOfCharge":%d,"StateOfHealth":91}}\n')
BOOT_TIME = 'Jan 01 00:00:00 UTC 2000'
# The stand-ins are programs of the computer: they find its tools themselves, whatever PATH the phone script has.
_HOST = 'PATH=/usr/bin:/bin:/usr/sbin:/sbin\n'

_COMMANDS = {
    'ls': r'''#!/bin/sh
@HOST@R='@ROOT@'
last=; flags=
for a in "$@"; do case $a in -*) flags="$flags$a" ;; *) last=$a ;; esac; done
case $last in "$R"/proc/*/as)
	if [ -f "$R/.fake/notroot" ]; then u=100; else u=0; fi
	echo "-rw------- 1 $u 0 0 Jan 1 00:00 $last"; exit 0 ;;
esac
case $flags in *n*) ;; *) exec /bin/ls "$@" ;; esac
single=0
case $flags in *d*) single=1 ;; esac
[ -f "$last" ] && single=1
/bin/ls "$@" 2>/dev/null | awk -v p="$last" -v db="$R/.fake/owners" -v dev="$R/dev/emmc/" -v single="$single" '
	BEGIN { while ((getline l < db) > 0) { split(l, f, " "); u[f[1]] = f[2]; g[f[1]] = f[3] } }
	NF >= 8 && $1 ~ /^[-dbcl]/ {
		o = 0; q = 0
		if (single == 1 && (p in u)) { o = u[p]; q = g[p] }
		sub(/[@+.]$/, "", $1)
		$3 = o; $4 = q
		if (index(p, dev) == 1 && substr($1, 1, 1) == "-") $1 = "b" substr($1, 2)
	}
	{ print }'
''',
    'chown': r'''#!/bin/sh
@HOST@R='@ROOT@'
own=$1; shift
for p in "$@"; do
	[ -e "$p" ] || exit 1
	awk -v p="$p" '$1 != p' "$R/.fake/owners" > "$R/.fake/owners.new"
	case $own in 0:0) ;; *) echo "$p ${own%%:*} ${own#*:}" >> "$R/.fake/owners.new" ;; esac
	mv "$R/.fake/owners.new" "$R/.fake/owners"
done
''',
    'pathtrust': r'''#!/bin/sh
@HOST@R='@ROOT@'
case $1 in
-t) grep -qxF -- "$2" "$R/.fake/trusted" ;;
!*) echo "${1#!}" >> "$R/.fake/trusted" ;;
*) exit 2 ;;
esac
''',
    'mount': r'''#!/bin/sh
@HOST@R='@ROOT@'
awk -v r="$R" '{ print r $0 }' "$R/.fake/mounts"
''',
    'umount': r'''#!/bin/sh
@HOST@R='@ROOT@'
[ -f "$R/.fake/umount-fails" ] && exit 1
: > "$R/.fake/mounts"
''',
    'df': r'''#!/bin/sh
@HOST@R='@ROOT@'
[ -f "$R/.fake/df-fails" ] && exit 1
echo "Filesystem 1k-blocks Used Available Capacity Mounted"
echo "/dev/fake0 4000000 1000 $(cat "$R/.fake/df-free-kb") 1% /"
''',
    'dd': r'''#!/bin/sh
@HOST@R='@ROOT@'
extra=; rd=0; sk=0
for a in "$@"; do
	case $a in
	if="$R"/dev/emmc/*) rd=1 ;;
	skip=0) ;;
	skip=*) sk=1 ;;
	of="$R"/dev/emmc/*) extra=conv=notrunc ;;
	esac
done
if [ $rd$sk = 11 ]; then echo "fake dd: skip= on the card" >&2; exit 1; fi
exec /bin/dd "$@" $extra
''',
    'sync': '#!/bin/sh\nexit 0\n',
    'date': r'''#!/bin/sh
case ${1:-} in
-t) echo 946684800 ;;
+%s) echo %s ;;
*) echo "2000-01-01 00:00:00" ;;
esac
''',
    'cksum': r'''#!/bin/sh
@HOST@[ $# = 0 ] || exec cksum "$@"
cksum | awk '{ print $1 "      " $2 " STDIN" }'
''',
    'grep': r'''#!/bin/sh
@HOST@pattern=; seen=0; next=0
for a in "$@"; do
	if [ $next = 1 ]; then pattern=$a; seen=1; next=0; continue; fi
	case $a in
	-e) next=1 ;;
	--*) echo "grep: illegal option -- -" >&2; exit 2 ;;
	-*) case $a in *[oA]*) echo "grep: illegal option ($a)" >&2; exit 2 ;; esac ;;
	*) if [ $seen = 0 ]; then pattern=$a; seen=1; fi ;;
	esac
done
case $pattern in
"") echo "grep: empty pattern" >&2; exit 2 ;;
*'\|'*) echo "grep: no alternation in a basic pattern" >&2; exit 2 ;;
esac
exec grep "$@"
''',
    'pidin': r'''#!/bin/sh
@HOST@R='@ROOT@'
[ "${1:-}" = info ] || exit 1
echo "CPU:ARM Release:8.0.0 FreeMem:1311MB/2048MB BootTime:$(cat "$R/.fake/boot")"
''',
    'sh': '#!/bin/sh\nexec "@SHELL@" "$@"\n',
}

_SLEEP = r'''#!@PYTHON@
import glob, os, shutil, zipfile
R = '@ROOT@'
LIMIT = @LIMIT@
for job in glob.glob(R + '/pps/system/installer/upd/current/job.*'):
    with open(job) as f:
        fields = dict(line.rstrip('\n').split('::', 1) for line in f if '::' in line)
    if 'result' in fields:
        continue
    if len(fields.get('package_location', '').replace(R, '')) > LIMIT:
        continue        # the stock installer never answers for a long path
    result = 'success'
    if os.path.exists(R + '/.fake/installer-fails'):
        result = 'failure'
    elif fields.get('action') == 'install':
        with zipfile.ZipFile(fields['package_location']) as bar:
            head = dict(line.split(': ', 1) for line in bar.read('META-INF/MANIFEST.MF').decode().splitlines() if ': ' in line)
        folder = '%s/apps/%s.%s' % (R, head['Package-Name'], head['Package-Id'])
        os.makedirs(folder + '/native', exist_ok=True)
        with open(R + '/.fake/owners', 'a') as owners:
            owners.write('%s 89 950\n' % folder)
    elif fields.get('action') == 'uninstall':
        for folder in glob.glob('%s/apps/*.%s' % (R, fields.get('package_id', '-'))):
            shutil.rmtree(folder)
            with open(R + '/.fake/owners') as owners:
                kept = [line for line in owners if not line.startswith(folder + ' ')]
            with open(R + '/.fake/owners', 'w') as owners:
                owners.writelines(kept)
    with open(job, 'a') as f:
        f.write('result::%s\n' % result)
'''


def firmware_files():
    """Stand-ins for the two stock programs: {name: bytes}."""
    return {name: hashlib.shake_256(('firmware ' + name).encode()).digest(size)
            for name, size in (('bide-msm8x60', 1500), ('trustzone-msm8x60', 700))}


def firmware_profile():
    return {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in firmware_files().items()}


def _write(path, text, mode=0o644):
    with open(path, 'w') as target:
        target.write(text)
    os.chmod(path, mode)


def create(root, shell, card_mib=1536):
    """A rooted Classic with an empty, unpartitioned card and nothing of bb2droid on it."""
    for folder in ('.fake', 'proc/boot', 'bin', 'fakebin', 'var/addons', 'var/rootdata', 'apps',
                   STOCK_APP + '/native', 'pps/services/BattMgr', 'pps/services/power',
                   'pps/system/installer/upd/current', 'pps/system/navigator', 'dev/emmc',
                   'accounts/1000/shared/downloads', 'accounts/1000/removable/sdcard', 'tmp', 'base/bin'):
        os.makedirs(os.path.join(root, folder))
    os.chmod(os.path.join(root, 'var/rootdata'), 0o777)
    shell = shutil.which(shell) or shell
    for name, text in _COMMANDS.items():
        _write(os.path.join(root, 'proc/boot', name),
               text.replace('@HOST@', _HOST).replace('@ROOT@', root).replace('@SHELL@', shell), 0o755)
    _write(os.path.join(root, 'fakebin/sleep'),
           _SLEEP.replace('@ROOT@', root).replace('@PYTHON@', sys.executable).replace('@LIMIT@', str(PATH_LIMIT)),
           0o755)
    os.symlink(os.path.join(root, 'fakebin/sleep'), os.path.join(root, 'bin/sleep'))
    for name in TOOLS:
        program = shutil.which(name, path='/usr/bin:/bin')
        if program is None:
            raise RuntimeError('the fake phone needs %s in /usr/bin or /bin' % name)
        os.symlink(program, os.path.join(root, 'bin', name))
    for name in ('control', 'shutdown', 'sleepstats'):      # what /pps/services/power holds: no battery object
        _write(os.path.join(root, 'pps/services/power', name), '@%s\n' % name)
    _write(os.path.join(root, '.fake/boot'), BOOT_TIME + '\n')
    for name, data in firmware_files().items():
        with open(os.path.join(root, 'proc/boot', name), 'wb') as target:
            target.write(data)
    _write(os.path.join(root, 'var/rootdata/install.sh'), '# stand-in for the root boot chain\n')
    _write(os.path.join(root, 'pps/services/BattMgr/status'), BATTERY % 80)
    _write(os.path.join(root, '.fake/owners'), '%s 89 950\n' % os.path.join(root, STOCK_APP))
    _write(os.path.join(root, '.fake/trusted'), '')
    _write(os.path.join(root, '.fake/calls'), '')
    _write(os.path.join(root, '.fake/mounts'), '/dev/emmc/sd0t12 on /accounts/1000/removable/sdcard type dos\n')
    _write(os.path.join(root, '.fake/df-free-kb'), '500000\n')
    if card_mib:
        with open(os.path.join(root, 'dev/emmc/sd0'), 'wb') as card:
            card.truncate(card_mib * MIB)
    return root


def knob(root, name, text=None):
    """Set a file in .fake (text), or remove it (None)."""
    path = os.path.join(root, '.fake', name)
    if text is None:
        if os.path.exists(path):
            os.unlink(path)
    else:
        _write(path, text)


def calls(root):
    with open(os.path.join(root, '.fake/calls')) as log:
        return log.read().splitlines()


def _data_blocks(path, block=1 << 16):
    """(position, bytes) of every block of the file that is not all zeros. Holes are skipped where the
    system can tell where they are."""
    zero = bytes(block)
    size = os.path.getsize(path)
    seek_data = getattr(os, 'SEEK_DATA', None)
    with open(path, 'rb') as data:
        position = 0
        while position < size:
            if seek_data is not None:
                try:
                    position = os.lseek(data.fileno(), position, seek_data)
                except OSError:
                    break           # only a hole is left
                position -= position % block
            data.seek(position)
            piece = data.read(block)
            if not piece:
                break
            if piece != zero[:len(piece)]:
                yield position, piece
            position += block


def sparse_hash(path):
    """SHA-256 over the length and (position, block) of every 64 KiB block that is not all zeros."""
    digest = hashlib.sha256(b'%d' % os.path.getsize(path))
    for position, piece in _data_blocks(path):
        digest.update(b'%d:' % position)
        digest.update(piece)
    return digest.hexdigest()


def sparse_copy(source, target):
    with open(target, 'wb') as copy:
        copy.truncate(os.path.getsize(source))
        for position, piece in _data_blocks(source):
            copy.seek(position)
            copy.write(piece)


def clone(source, target):
    """Copy a phone folder (the card as a sparse file) and point its stand-in commands at the copy."""
    for folder, _dirs, files in os.walk(source):
        relative = os.path.relpath(folder, source)
        here = os.path.normpath(os.path.join(target, relative))
        os.makedirs(here, exist_ok=True)
        shutil.copystat(folder, here)
        for name in files:
            old, new = os.path.join(folder, name), os.path.join(here, name)
            if os.path.islink(old):
                os.symlink(os.readlink(old).replace(source, target), new)
            elif relative == os.path.join('dev', 'emmc'):
                sparse_copy(old, new)
            else:
                shutil.copy2(old, new)
    for folder in ('proc/boot', 'fakebin', '.fake'):
        for name in os.listdir(os.path.join(target, folder)):
            path = os.path.join(target, folder, name)
            with open(path, 'rb') as data:
                content = data.read()
            if source.encode() in content:
                with open(path, 'wb') as data:
                    data.write(content.replace(source.encode(), target.encode()))
    # manifests and trust lists hold absolute paths of the phone
    for folder, _dirs, files in os.walk(os.path.join(target, 'var')):
        for name in files:
            path = os.path.join(folder, name)
            with open(path, 'rb') as data:
                content = data.read()
            if source.encode() in content:
                mode = os.stat(path).st_mode
                with open(path, 'wb') as data:
                    data.write(content.replace(source.encode(), target.encode()))
                os.chmod(path, stat.S_IMODE(mode))
    return target


# Not part of the state that is compared: the stand-in commands, what the fake records about calls, things that are
# gone at the next restart of a real phone (trust registrations, mounts, /tmp, the navigator's control object), the
# secret key (random), the stand-in chooser's call record and the text of the chooser's log.
_IGNORED = ('.fake/calls', '.fake/trusted', '.fake/mounts', '.fake/fail', '.fake/fail-count', '.fake/noise',
            '.fake/staged-run.sh', '.fake/owners.new', 'pps/system/navigator/control',
            'var/addons/bb2droid/state/chooser-calls')
_IGNORED_FOLDERS = ('proc/boot', 'bin', 'fakebin', 'tmp')
_CONTENT_IGNORED = ('var/addons/bb2droid/state/marker.key', 'var/addons/bb2droid/state/boot.log')


def snapshot(root, card=True):
    """{relative path: (kind, mode, content hash)}. Paths inside files are made relative to the root."""
    state = {}
    for folder, dirs, files in os.walk(root):
        relative = os.path.relpath(folder, root)
        if relative == '.':
            relative = ''
        dirs[:] = sorted(name for name in dirs if os.path.join(relative, name) not in _IGNORED_FOLDERS)
        if relative:
            state[relative] = ('dir', stat.S_IMODE(os.stat(folder).st_mode), '')
        for name in sorted(files):
            path = os.path.join(relative, name)
            if path in _IGNORED:
                continue
            full = os.path.join(folder, name)
            mode = stat.S_IMODE(os.stat(full).st_mode)
            if path.startswith('dev/emmc/'):
                if card:
                    state[path] = ('card', mode, sparse_hash(full))
            elif path in _CONTENT_IGNORED:
                state[path] = ('file', mode, 'not compared')
            else:
                with open(full, 'rb') as data:
                    content = data.read().replace(root.encode(), b'')
                if path == '.fake/owners':
                    # entries of files that are gone say nothing about the phone
                    content = b'\n'.join(sorted(line for line in content.split(b'\n')
                                                if line and os.path.exists(root + line.split(b' ')[0].decode())))
                if path.startswith('.fake/'):
                    mode = 0
                state[path] = ('file', mode, hashlib.sha256(content).hexdigest())
    return state


def difference(before, after):
    """Readable list of what differs between two snapshots."""
    lines = []
    for path in sorted(set(before) | set(after)):
        if before.get(path) != after.get(path):
            lines.append('%s: %s -> %s' % (path, before.get(path, 'absent'), after.get(path, 'absent')))
    return lines
