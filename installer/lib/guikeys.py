# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""What the "Signing keys" window of `bb2droid gui` (gui.py) knows, apart from the window itself. No tkinter here.

A `standard` image is signed with keys of the builder's own (android/README.md, "Signing keys"). The script
android/build/make-keys.py makes them in an encrypted disk image; it is part of a checkout of the repository and
not of a release zip, so the window offers this only where the script is. The window makes no key itself: it runs
that script as a second process (guirun.py), gives it the passphrase on its standard input, and shows what it
says.

The passphrase is in the two fields of the window and in the one line written to the script, nowhere else: it is
no word of the command, it is not put into the environment, and no line the window shows or keeps holds it (the
script never says it).
"""
import os
import sys

IMAGE = os.path.join('~', '.bb2droid-private', 'bb2droid-keys.dmg')
SHORTEST = 8        # as android/build/make-keys.py asks of a new image
NOTE = ('The keys a standard build is signed with, in an encrypted disk image (macOS). A new image is made with '
        'this passphrase; an image that is there is opened with it, and only keys that are missing are made. No '
        'key is ever replaced. Without the passphrase the keys are lost, and phones that run images signed with '
        'them must erase their Android user data to take images signed with other keys.')
_SHA = 'platform_cert_sha256='
_STOPPED = ('REFUSED: ', 'FAILED: ', 'INTERRUPTED: ')


def script(here):
    """The key script of the checkout this installer is in, or None (a release zip has none). here: the installer
    folder."""
    path = os.path.join(os.path.dirname(os.path.abspath(here)), 'android', 'build', 'make-keys.py')
    return path if os.path.isfile(path) else None


def image_path(text):
    return os.path.abspath(os.path.expanduser(text.strip() or IMAGE))


def problems(passphrase, repeat, image):
    """What keeps the script from being started, as lines for the person. None of them holds the passphrase."""
    found = []
    path = image_path(image)
    new = not os.path.lexists(path)
    if not path.endswith('.dmg'):
        found.append('The image must be named *.dmg.')
    if not passphrase:
        found.append('Type the passphrase of the key image.')
    elif '\n' in passphrase or '\r' in passphrase or '\0' in passphrase:
        found.append('The passphrase must be one line.')
    elif new and len(passphrase) < SHORTEST:
        found.append('The passphrase of a new image must have at least %d characters.' % SHORTEST)
    elif new and passphrase != repeat:
        found.append('The two passphrases differ. For a new image, type the same one twice.')
    return found


def command_words(script_path, image, leave_attached):
    """The command the window runs. The passphrase is not among its words: it is written to its standard input."""
    words = [sys.executable, '-B', script_path, '--image', image_path(image)]
    if leave_attached:
        words.append('--leave-attached')
    return words


def result(lines, status):
    """What the window says when the script has ended."""
    sha = [line[len(_SHA):] for line in lines if line.startswith(_SHA)]
    if status == 0 and sha:
        return 'Done. Platform certificate SHA-256 (release.json carries it):\n%s' % sha[-1]
    stopped = [line for line in lines if line.startswith(_STOPPED)]
    if stopped:
        return stopped[-1]
    return 'Done.' if status == 0 else 'The key script ended with status %d.' % status
