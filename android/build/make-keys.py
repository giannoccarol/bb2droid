#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Make the signing keys of a `standard` build, in an encrypted disk image (android/README.md, "Signing keys").

    android/build/make-keys.py [--image FILE.dmg] [--leave-attached] [--openssl PROGRAM] [--subject SUBJECT]
    android/build/make-keys.py --keys-folder FOLDER [--openssl PROGRAM] [--subject SUBJECT]

Without --keys-folder (macOS only: it uses hdiutil):

  - no image at FILE (default ~/.bb2droid-private/bb2droid-keys.dmg): makes the folder (mode 700) and an
    encrypted APFS image of 64 MiB with the volume name bb2droid-keys, attaches it, makes the folder `keys` on
    it with the six key pairs, checks them and detaches the volume again (--leave-attached: leaves it attached)
  - an image at FILE: never written anew. It is attached (unless it already is), the key pairs that are missing
    are made, all are checked, and the volume is left as it was found (--leave-attached: attached)

With --keys-folder: the same key pairs in a folder that exists, on any system with openssl. Where that folder
is, and what protects it, is then yours to decide.

The key pairs: releasekey, platform, shared, media, networkstack and testkey, each as <name>.x509.pem (a
self-signed certificate, SHA-256, valid 10000 days) and <name>.pk8 (the private key, PKCS#8 DER, not encrypted),
RSA 2048 with the exponent 65537: what AOSP's development/tools/make_key writes when its password is left
empty. A pair that is there is never replaced; a name with one file of its pair is refused.

The passphrase of the image is read from standard input and handed to hdiutil on its standard input
(-stdinpass). It is never an argument, never in the environment, never printed. At a terminal it is asked for
without echo (twice for a new image); otherwise one line is read.

The private keys are written on the volume (or in the folder) only, their working copies too.

Exit status: 0 done and checked, 1 refused or failed (the line says why), 2 wrong usage.
"""
import getpass
import os
import plistlib
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ('releasekey', 'platform', 'shared', 'media', 'networkstack', 'testkey')
SUBJECT = '/CN=bb2droid/O=bb2droid'
VOLUME = 'bb2droid-keys'
SIZE = '64m'
DEFAULT_IMAGE = os.path.join('~', '.bb2droid-private', 'bb2droid-keys.dmg')
SHORTEST = 8
# What `openssl req` reads in place of the system's openssl.cnf: the extensions a self-signed certificate made
# with the default file has. The subject comes from -subj, so nothing is asked. (No "prompt = no": with it
# LibreSSL wants the name in this file.)
REQ_CONFIG = """\
[ req ]
distinguished_name = name
x509_extensions = extensions
[ name ]
[ extensions ]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always
basicConstraints = CA:true
"""


class Refused(Exception):
    pass


def say(text):
    print(text, flush=True)


def tool(name):
    path = shutil.which(name)
    if not path:
        raise Refused('%s was not found (PATH)' % name)
    return path


def last_line(output):
    lines = [line.strip() for line in output.decode('utf-8', 'replace').splitlines() if line.strip()]
    return lines[-1] if lines else 'it said nothing'


# ---------------------------------------------------------------- the passphrase

def read_passphrase(new):
    """The passphrase of the image. new: the image is being made, so a mistyped one cannot be found out later."""
    if sys.stdin.isatty():
        first = getpass.getpass('Passphrase of the key image%s: ' % (' (new; at least %d characters)' % SHORTEST if new else ''))
        if new and getpass.getpass('The same passphrase again: ') != first:
            raise Refused('the two passphrases differ; nothing was made')
    else:
        first = sys.stdin.readline()
        if first.endswith('\n'):
            first = first[:-1]
    if not first:
        raise Refused('no passphrase was given; nothing was made')
    if '\0' in first or '\n' in first or '\r' in first:
        raise Refused('the passphrase holds a character that cannot be handed on (an end of line or a zero byte)')
    if new and len(first) < SHORTEST:
        raise Refused('the passphrase of a new image must have at least %d characters; nothing was made' % SHORTEST)
    return first


# ---------------------------------------------------------------- the disk image

def hdiutil(words, what, secret=None):
    """Run hdiutil. secret: the passphrase, given on standard input and nowhere else."""
    done = subprocess.run([tool('hdiutil')] + words, input=None if secret is None else secret.encode('utf-8') + b'\0',
                          stdin=subprocess.DEVNULL if secret is None else None,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        raise Refused('hdiutil could not %s: %s' % (what, last_line(done.stderr)))
    return done.stdout


def mount_points(listing):
    return [entity['mount-point'] for entity in listing.get('system-entities', []) if entity.get('mount-point')]


def attached_at(image):
    """Where the image's volume is mounted now, or None."""
    try:
        listing = plistlib.loads(hdiutil(['info', '-plist'], 'list the attached images'))
    except (plistlib.InvalidFileException, ValueError) as problem:
        raise Refused('the list of attached images could not be read (%s)' % type(problem).__name__)
    for entry in listing.get('images', []):
        path = entry.get('image-path')
        if path and os.path.realpath(path) == os.path.realpath(image):
            found = mount_points(entry)
            if found:
                return found[0]
    return None


def attach(image, secret):
    try:
        found = mount_points(plistlib.loads(hdiutil(['attach', '-stdinpass', '-plist', image],
                                                    'attach the image (is the passphrase right?)', secret)))
    except (plistlib.InvalidFileException, ValueError) as problem:
        raise Refused('what hdiutil said about the attached image could not be read (%s)' % type(problem).__name__)
    if not found:
        raise Refused('hdiutil attached the image and named no mounted volume')
    return found[0]


def create(image, secret):
    folder = os.path.dirname(image)
    if not os.path.isdir(folder):
        os.makedirs(folder, mode=0o700)
        os.chmod(folder, 0o700)
        say('made the folder %s (mode 700)' % folder)
    elif os.stat(folder).st_mode & 0o077:
        say('NOTE: others on this computer can look into %s (chmod 700 closes it)' % folder)
    hdiutil(['create', '-size', SIZE, '-fs', 'APFS', '-encryption', 'AES-256', '-volname', VOLUME, '-stdinpass',
             image], 'make the image', secret)
    if not os.path.isfile(image):
        raise Refused('hdiutil made no file at %s' % image)
    os.chmod(image, 0o600)
    say('made the encrypted image %s (APFS, AES-256, %s, volume %s)' % (image, SIZE.replace('m', ' MiB'), VOLUME))


# ---------------------------------------------------------------- the keys

def openssl(program, words, what):
    done = subprocess.run([program] + words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        raise Refused('openssl could not %s: %s' % (what, last_line(done.stderr)))
    return done.stdout


def place(new, final):
    """Give a finished file its name; never over a file that is there."""
    try:
        os.link(new, final)
    except FileExistsError:
        raise Refused('%s appeared meanwhile; it was not replaced' % final)
    except OSError:                     # a file system without hard links
        if os.path.lexists(final):
            raise Refused('%s appeared meanwhile; it was not replaced' % final)
        os.rename(new, final)
        return
    os.unlink(new)


def make_keys(folder, program, subject):
    """Make the pairs that are missing in the folder. Returns (the names made, the names kept)."""
    made, kept = [], []
    pairs = dict((name, (os.path.join(folder, name + '.x509.pem'), os.path.join(folder, name + '.pk8'))) for name in NAMES)
    for name in NAMES:
        there = [os.path.lexists(path) for path in pairs[name]]
        if any(there) and not all(there):
            raise Refused('%s holds one file of the pair %s and not the other; nothing is replaced. Move that file '
                          'away if it is not needed' % (folder, name))
    old = os.umask(0o077)
    try:
        config = os.path.join(folder, '.make-keys.cnf')
        for name in NAMES:
            certificate, key = pairs[name]
            if os.path.lexists(certificate):
                kept.append(name)
                continue
            working = [os.path.join(folder, '.%s.%s.new' % (name, part)) for part in ('key', 'x509.pem', 'pk8')]
            try:
                with open(config, 'w') as target:
                    target.write(REQ_CONFIG)
                openssl(program, ['genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-pkeyopt',
                                  'rsa_keygen_pubexp:65537', '-out', working[0]], 'make the key %s' % name)
                openssl(program, ['req', '-new', '-x509', '-sha256', '-config', config, '-key', working[0], '-out',
                                  working[1], '-days', '10000', '-subj', subject], 'make the certificate %s' % name)
                openssl(program, ['pkcs8', '-topk8', '-nocrypt', '-inform', 'PEM', '-outform', 'DER', '-in', working[0],
                                  '-out', working[2]], 'write the key %s as PKCS#8' % name)
                for path in working[1:]:
                    if not os.path.isfile(path) or os.path.getsize(path) == 0:
                        raise Refused('openssl wrote nothing for %s' % name)
                os.chmod(working[1], 0o644)
                os.chmod(working[2], 0o600)
                place(working[2], key)
                place(working[1], certificate)
            finally:
                for path in working + [config]:
                    if os.path.lexists(path):
                        os.unlink(path)
            made.append(name)
            say('made %s.x509.pem and %s.pk8' % (name, name))
    finally:
        os.umask(old)
    return made, kept


def check(root, keys):
    """What the build checks about the folder (flavour.py check-keys); its lines are passed on."""
    done = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'flavour.py'), 'check-keys', 'standard', keys,
                           '--root', root], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = done.stdout.decode('utf-8', 'replace').strip()
    if done.returncode != 0:
        raise Refused('the keys do not pass the check of the build: %s' % (text.splitlines()[-1] if text else 'no reason given'))
    for line in text.splitlines():
        say(line)


def keys_in(folder, program, subject):
    say('openssl: %s (%s)' % (program, last_line(openssl(program, ['version'], 'say its version'))))
    made, kept = make_keys(folder, program, subject)
    if kept:
        say('kept as they are: %s' % ', '.join(kept))
    if not made:
        say('no key was missing; nothing was made')
    check(os.path.dirname(folder), os.path.basename(folder))


# ---------------------------------------------------------------- the command

def with_image(image, leave_attached, program, subject):
    if not image.endswith('.dmg'):
        raise Refused('the image must be named *.dmg (got %s)' % image)
    tool('hdiutil')
    new = not os.path.lexists(image)
    if not new and not os.path.isfile(image):
        raise Refused('%s is there and is no file' % image)
    mount = None if new else attached_at(image)
    was_attached = mount is not None
    if was_attached:
        say('the image %s is attached already, at %s' % (image, mount))
    else:
        secret = read_passphrase(new)
        try:
            if new:
                create(image, secret)
            else:
                say('the image %s is there: it is attached, and only missing keys are made' % image)
            mount = attach(image, secret)
        finally:
            del secret
        say('attached at %s' % mount)
    try:
        folder = os.path.join(mount, 'keys')
        if not os.path.isdir(folder):
            os.mkdir(folder, 0o700)
        keys_in(folder, program, subject)
    finally:
        if leave_attached or was_attached:
            say('The volume stays attached at %s. Detach it with: hdiutil detach %s' % (mount, mount))
        else:
            try:
                hdiutil(['detach', mount], 'detach the volume')
                say('The volume is detached again. For a build, attach it read-only: hdiutil attach -readonly %s' % image)
            except Refused as problem:
                say('NOTE: %s. It is still attached at %s' % (problem, mount))


def main(argv):
    options = {'--image': None, '--keys-folder': None, '--openssl': None, '--subject': SUBJECT}
    leave_attached = False
    words = list(argv)
    while words:
        word = words.pop(0)
        if word == '--leave-attached':
            leave_attached = True
        elif word in options and words:
            options[word] = words.pop(0)
        elif word in ('-h', '--help'):
            print(__doc__.strip())
            return 0
        else:
            print('usage: make-keys.py [--image FILE.dmg] [--leave-attached] | --keys-folder FOLDER   '
                  '[--openssl PROGRAM] [--subject SUBJECT]', file=sys.stderr)
            return 2
    if options['--keys-folder'] is not None and (options['--image'] is not None or leave_attached):
        print('make-keys.py: --keys-folder goes without --image and --leave-attached', file=sys.stderr)
        return 2
    try:
        program = options['--openssl'] or tool('openssl')
        if not options['--subject'].startswith('/') or '=' not in options['--subject']:
            raise Refused('the subject must look like %s' % SUBJECT)
        if options['--keys-folder'] is not None:
            folder = os.path.abspath(os.path.expanduser(options['--keys-folder']))
            if not os.path.isdir(folder):
                raise Refused('there is no folder at %s' % folder)
            keys_in(folder, program, options['--subject'])
        else:
            with_image(os.path.abspath(os.path.expanduser(options['--image'] or DEFAULT_IMAGE)), leave_attached, program,
                       options['--subject'])
    except Refused as problem:
        say('REFUSED: %s' % problem)
        return 1
    except KeyboardInterrupt:
        say('INTERRUPTED: stopped; a key pair that was finished stays, an unfinished one was removed')
        return 1
    except OSError as problem:
        say('FAILED: %s' % problem)
        return 1
    say('Done: the keys are there and checked.%s' % ('' if options['--keys-folder'] is not None else
                                                      ' Keep two copies of the image on separate offline media.'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
