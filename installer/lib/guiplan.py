# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""What the window of `bb2droid gui` (gui.py) knows, apart from the window itself. No tkinter here.

The window installs nothing by itself. It turns what the person chose into the words of a command
of this same installer (`go`, or `install`), runs that command as a second process (guirun.py), shows
what the command says and passes on what the person answers. So every check, every step and every
confirmation is the text installer's.

  Choices        what the window offers, and command_words(): the command line it stands for
  problems()     what keeps a run from starting (said in the window; nothing is run)
  inspect()      a release folder or zip, read only: its id, its flavours, and what its
                 release-info.txt says about Google apps. A folder that holds several releases
                 gives one such answer for each (Inspection.offers), and picked() is the one of
                 them the person chose
  Tracker        reads the lines the installer says: where it is, how far the card is, the phrase
                 it asks for, the line that says why it stopped

Two things the window shows and cannot change:

  - where Android goes. It is the microSD card in the phone. The installer has no way to write the
    phone's internal storage (installer/phone/card.sh names one device, the card), and the kernel
    never registers it. The window shows the internal storage as a choice that cannot be taken.
  - Google apps. The installer adds none and removes none: they are in the Android images of a
    release or they are not, and that is decided when the images are built (android/gapps/README.md).
    The window shows what the chosen release says about itself. The one choice there is, is between
    releases: a folder that holds several (say one built with Google apps and one built without)
    is offered as a list, each release under what it says about itself. Nothing is fetched and
    nothing is added to a release.
"""
import json
import os
import re
import sys

from . import card as cardlib
from . import install, package, release as releaselib, transport
from .transport import Refusal

# Where Android can be installed: (name, what the window shows, why it cannot be chosen or None).
TARGETS = (
    ('sdcard', 'The microSD card in the phone', None),
    ('emmc', 'The phone\'s internal storage',
     'Not available: Android runs from the microSD card only. The installer cannot write the internal storage '
     '(BB10 and the boot chain are there), and Android\'s kernel never registers it.'),
)
# What happens to a card that already has the bb2droid layout: (name, option of install, what the window shows).
CARD = (
    ('keep', None, 'Update: replace Android\'s system and vendor, keep the BB10 partition and the Android user data'),
    ('wipe-android-data', '--wipe-android-data',
     'Also erase the Android user data (apps, their data, accounts, settings)'),
    ('wipe-data', '--wipe-data', 'Erase the whole card and write it anew (the BB10 partition and its files too)'),
)
CARD_NOTE = ('A card that does not have the bb2droid layout yet is erased whole in every case. Before anything is '
             'erased, the installer shows what is on the card and what is lost, and asks you to type a phrase.')
GOOGLE = {
    'yes': 'This release says it holds Google apps (release-info.txt); it is for your own phone.',
    'no': 'This release says it holds no Google apps (release-info.txt).',
    'unknown': 'This release does not say whether its images hold Google apps.',
    None: 'No release chosen yet.',
}
# The same statements as part of the line that offers one release of several.
GOOGLE_SHORT = {
    'yes': 'with Google apps',
    'no': 'without Google apps',
    'unknown': 'does not say whether it holds Google apps',
}
GOOGLE_SEVERAL = 'This folder holds several releases. Choose one: each line is what that release says about itself.'
# How many releases of one folder are offered; a folder with more is not what this is for.
MOST_OFFERS = 8
GOOGLE_NOTE = ('The installer adds and removes none: they are built into the Android images or not '
               '(android/gapps/README.md). To have them, choose a release you built with them.')
# The value tools/release/assemble.py writes into not_for_publication= of release-info.txt for such images
# (devices/classic/android/flavours.json, not_for_publication).
GOOGLE_WORD = 'Google apps'
# The steps of `install`, as install.py names them in the lines it says.
STEPS = ('tools', 'firmware', 'sticky', 'card', 'wifi-bt', 'app', 'hook', 'finish')
_STEP_LINE = re.compile(r'(%s) +(already in place|done|would be done \(dry run\)|is the supported build)\Z'
                        % '|'.join(STEPS))
_CARD_LINE = re.compile(r'  card: ([0-9]+) of ([0-9]+) MiB written and read back\Z')
_CARD_TABLE = '  card: partition table written'    # the last MiB of a card that is written whole
# A question that is answered with the word yes (confirm() of go.py, plan() of guide.py): the installer says "type
# yes" in the line before it reads. The window then offers Yes and No and sends this word, or an empty line.
YES = 'yes'
_YES_LINE = re.compile(r'\btype yes\b', re.I)
_STOPPED = ('REFUSED: ', 'FAILED: ', 'INTERRUPTED: ')


class Choices:
    """What the person chose in the window. Every value has the default of the text installer."""
    DEFAULTS = (('release', ''), ('pick', ''), ('target', 'sdcard'), ('flavour', 'standard'), ('card', 'keep'),
                ('start_android', True), ('with_autostart', False), ('ssh_key', ''), ('skip_battery', False),
                ('skip_space', False), ('skip_restart', False), ('break_lock', False), ('show_phone_output', False))

    def __init__(self, **changes):
        unknown = set(changes) - set(name for name, _value in self.DEFAULTS)
        if unknown:
            raise TypeError('not a choice: %s' % ', '.join(sorted(unknown)))
        for name, value in self.DEFAULTS:
            setattr(self, name, changes.get(name, value))

    @classmethod
    def from_options(cls, options):
        """The choices the window starts with, from the options given to `bb2droid gui`."""
        card = 'wipe-data' if options.wipe_data else 'wipe-android-data' if options.wipe_android_data else 'keep'
        return cls(release=options.release or '', flavour=options.flavour or 'standard', card=card,
                   with_autostart=options.with_autostart, ssh_key=options.ssh_key or '',
                   skip_battery='battery' in options.skip_check, skip_space='space' in options.skip_check,
                   skip_restart='restart' in options.skip_check, break_lock=options.break_lock,
                   show_phone_output=options.show_phone_output)


class Inspection:
    """A release folder or zip as the window shows it."""

    def __init__(self, path=None, kind=None, release=None, flavours=(), google=None, problem=None, offers=(),
                 left_out=(), boot=None):
        self.path = path            # the folder or zip to give to --release
        self.kind = kind            # folder, zip, several (a folder of releases), or None when it is none of them
        self.release = release      # the release id
        self.flavours = list(flavours)
        self.google = google        # yes, no, unknown (a key of GOOGLE)
        self.boot = dict(boot or {})    # {flavour: what release.json says its boot bundle opens}; none: it does not say
        self.problem = problem      # why it cannot be installed from, as the installer says it
        self.name = None            # as one of several: the name of its folder or zip in the folder given
        self.offers = list(offers)  # several: the releases in the folder, each an Inspection with a name
        self.left_out = list(left_out)  # several: the names in the folder that look like a release and are refused

    def text(self):
        if self.problem:
            return self.problem
        if self.kind is None:
            return 'Choose a release folder (one with release.json) or a release zip.'
        if self.kind == 'several':
            said = ('A folder with %d release%s: choose one under "Google apps".'
                    % (len(self.offers), '' if len(self.offers) == 1 else 's'))
            if self.left_out:
                said += ' Left out, because the installer refuses them: %s.' % ', '.join(self.left_out)
            return said
        return 'Release %s, %s: %s' % (self.release, 'a release zip' if self.kind == 'zip' else 'a release folder',
                                       ' and '.join('the %s flavour' % name for name in self.flavours))


def google_statement(text):
    """What a release-info.txt says about Google apps in the images: yes, no or unknown.

    tools/release/assemble.py writes `not_for_publication=<reasons>` (or `none`) when it was given the build
    record of the images, and no such line when it was not."""
    for line in text.splitlines():
        if line.startswith('not_for_publication='):
            reasons = [reason.strip() for reason in line.split('=', 1)[1].split(';')]
            return 'yes' if GOOGLE_WORD in reasons else 'no'
    return 'unknown'


FLAVOUR_NOTE = ('The dev flavour is for development. What a release opens on the USB port is said here once a release '
                'is chosen, and by the installer before anything is changed.')


def flavour_text(release, flavour):
    """What the window says under the flavours. release: the Inspection of the one release chosen, or None."""
    if release is None or flavour not in release.flavours:
        return FLAVOUR_NOTE
    boot = release.boot.get(flavour)
    lines = install.access_lines(flavour, boot)
    if releaselib.open_on_usb(flavour, boot):
        lines.append('The installer asks you to type: %s' % install.DEV_PHRASE)
    return ' '.join(lines) or 'This release (%s flavour) opens nothing on the USB port.' % flavour


def _boot_facts(data, flavours):
    return dict((name, releaselib.boot_facts(data, name)) for name in flavours)


def default_flavour(flavours):
    """The flavour `go` and `guided` take when none is named: the release's only one, else standard."""
    return flavours[0] if flavours else 'standard'


def offer_label(offer):
    """The line that offers one release of several: its name in the folder, then what it says about itself."""
    return '%s: %s (release %s, %s)' % (offer.name, GOOGLE_SHORT[offer.google], offer.release,
                                        ' and '.join(offer.flavours))


def picked(choices, inspection):
    """The release the choices stand for, or None: what was inspected when that is one release; of several, the
    one whose name is chosen, as long as it has the chosen flavour."""
    if inspection.kind != 'several':
        return inspection if inspection.kind else None
    for offer in inspection.offers:
        if offer.name == choices.pick and choices.flavour in offer.flavours:
            return offer
    return None


def default_pick(inspection, flavour, pick=''):
    """Which of several releases is chosen when the folder or the flavour changes: the one that was, while it has
    the flavour; else the only one that has it; else none, and the person chooses."""
    fitting = [offer.name for offer in inspection.offers if flavour in offer.flavours]
    return pick if pick in fitting else fitting[0] if len(fitting) == 1 else ''


def inspect(path):
    """Look at what the person gave as the release. Reads release.json and release-info.txt; checks no file's
    contents (the installer does that when it runs). A folder that holds the folder `release` of an unzipped release
    zip stands for that folder. A folder that is no release and holds releases, as folders or zips directly in it,
    stands for that one when it is one, and is `several` when there are more."""
    path = os.path.expanduser(path.strip())
    if not path:
        return Inspection()
    path = os.path.abspath(path)
    found = _inspect_one(path)
    if found.kind is None and os.path.isdir(path):
        offers, left_out = _releases_in(path)
        if len(offers) == 1 and not left_out:
            return offers[0]
        if offers:
            flavours = [name for name in releaselib.FLAVOURS if any(name in offer.flavours for offer in offers)]
            return Inspection(path, 'several', flavours=flavours, offers=offers, left_out=left_out)
    return found


def _releases_in(folder):
    """The releases directly in a folder, by name: (those that can be installed from, the names of those that look
    like a release and are refused). Looks at folders that hold a release.json (or the folder `release` with one)
    and at zips; opens nothing else."""
    offers, left_out = [], []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return offers, left_out
    for name in names:
        child = os.path.join(folder, name)
        if name.startswith('.'):
            continue
        if os.path.isdir(child):
            if not any(os.path.isfile(os.path.join(child, *below, 'release.json')) for below in ((), (package.RELEASE,))):
                continue
        elif not (os.path.isfile(child) and name.lower().endswith('.zip')):
            continue
        if len(offers) + len(left_out) == MOST_OFFERS:
            left_out.append('every later one (more than %d)' % MOST_OFFERS)
            break
        one = _inspect_one(child)
        if one.kind is None:
            left_out.append(name)
        else:
            one.name = name
            offers.append(one)
    return offers, left_out


def _inspect_one(path):
    """inspect() for a path that is one release or none. path: absolute."""
    if os.path.isfile(path):
        try:
            archive = package.Package(path)
        except Refusal as problem:
            return Inspection(path, problem=str(problem))
        try:
            info = archive.entries.get(package.RELEASE + '/release-info.txt')
            google = 'unknown'
            if info is not None and info.file_size <= 1 << 16:
                google = google_statement(archive.zip.read(info).decode('utf-8', 'replace'))
            return Inspection(path, 'zip', archive.release, archive.flavours, google,
                              boot=_boot_facts(json.loads(archive.manifest.decode('utf-8')), archive.flavours))
        finally:
            archive.close()
    if not os.path.isdir(path):
        return Inspection(path, problem='There is no folder and no file at %s.' % path)
    inside = os.path.join(path, package.RELEASE)
    if not os.path.isfile(os.path.join(path, 'release.json')) and os.path.isfile(os.path.join(inside, 'release.json')):
        path = inside
    flavours, problem = package.release_flavours(path)
    if not flavours:
        return Inspection(path, problem=str(problem))
    google = 'unknown'
    try:
        with open(os.path.join(path, 'release-info.txt'), encoding='utf-8', errors='replace') as info:
            google = google_statement(info.read(1 << 16))
    except OSError:
        pass
    boot = dict((name, releaselib.Release(path, name).boot) for name in flavours)
    return Inspection(path, 'folder', releaselib.Release(path, flavours[0]).id, flavours, google, boot=boot)


def wants_yes(lines):
    """Does the question under these lines (Tracker.question) ask for the word yes."""
    said = [line for line in lines if line.strip()]
    return bool(said) and not said[-1].startswith(cardlib.PROMPT) and bool(_YES_LINE.search(said[-1]))


def remembered_key(config_dir):
    """The path `guided` or `go` wrote as ssh_key= into the file `config`, or None. The file it names is not opened."""
    try:
        return transport.read_config(config_dir).get('ssh_key') or None
    except (Refusal, OSError):
        return None


def problems(choices, inspection, config_dir):
    """What keeps a run from starting, as lines for the person. Empty: command_words() may be used."""
    found = []
    for name, _label, reason in TARGETS:
        if name == choices.target and reason:
            found.append(reason)
    if choices.target not in [name for name, _label, _reason in TARGETS]:
        found.append('Choose where to install.')
    if inspection.kind is None:
        found.append(inspection.text())
    elif inspection.kind == 'several':
        if choices.flavour not in inspection.flavours:
            found.append('None of the releases in the folder has a %s flavour.' % choices.flavour)
        elif picked(choices, inspection) is None:
            found.append('Choose one of the releases in the folder (under "Google apps").')
    elif choices.flavour not in inspection.flavours:
        found.append('Release %s has no %s flavour.' % (inspection.release, choices.flavour))
    if choices.flavour not in releaselib.FLAVOURS:
        found.append('Choose a flavour.')
    if choices.card not in [name for name, _option, _label in CARD]:
        found.append('Choose what happens to the card.')
    path = os.path.expanduser(choices.ssh_key.strip())
    if path.endswith('.pub'):
        found.append('That is the public key (.pub). Give the private key: the same path without .pub.')
    elif path and not os.path.isfile(path):
        found.append('There is no file at %s.' % path)
    elif not path and not os.environ.get('BB2DROID_SSH'):
        known = remembered_key(config_dir)
        if not known or not os.path.isfile(os.path.expanduser(known)):
            found.append('Give the path of your SSH key: the private key that the phone\'s root account accepts. '
                         'The installer never opens the file; it only passes the path to ssh.')
    return found


def command_words(choices, inspection, dry_run=False):
    """The words of the installer's command that the choices stand for: `go` (install, rehearse, arm, start
    Android) or `install`. Only for choices that problems() accepts."""
    release = picked(choices, inspection)
    if choices.target != 'sdcard' or release is None or choices.flavour not in release.flavours:
        raise ValueError('these choices cannot be installed')
    words = ['go' if choices.start_android else 'install', '--release', release.path, '--flavour', choices.flavour]
    (option,) = [option for name, option, _label in CARD if name == choices.card]
    if option:
        words.append(option)
    if choices.with_autostart:
        words.append('--with-autostart')
    for chosen, name in ((choices.skip_battery, 'battery'), (choices.skip_space, 'space'),
                         (choices.skip_restart and choices.start_android, 'restart')):
        if chosen:
            words += ['--skip-check', name]
    if choices.break_lock:
        words.append('--break-lock')
    if choices.show_phone_output:
        words.append('--show-phone-output')
    if choices.ssh_key.strip():
        words += ['--ssh-key', os.path.abspath(os.path.expanduser(choices.ssh_key.strip()))]
    if dry_run:
        words.append('--dry-run')
    return words


def engine(here):
    """The words that run this installer's command line with the Python that runs the window. here: the installer
    folder."""
    return [sys.executable, '-I', '-B', os.path.join(here, 'bb2droid')]


class Tracker:
    """Reads the lines the installer says, in order, and keeps what the window shows beside the log."""

    def __init__(self):
        self.stage = ''             # the last heading (`go` says one per stage)
        self.detail = ''            # the last step that ended, or what takes time now
        self.steps = {}             # {step of install: what it said}
        self.card = None            # (MiB written and read back, MiB to write) while the card is written
        self.stopped = None         # the line that says why the run stopped
        self.log_path = None        # the installer's own log file of the run
        self._context = []

    def line(self, text):
        if text.startswith('== '):
            self.stage, self.detail, self.card = text[3:], '', None
            self._context = []
        self._context.append(text)
        step = _STEP_LINE.match(text)
        card = _CARD_LINE.match(text)
        if step:
            self.steps[step.group(1)] = step.group(2)
            self.detail = '%s: %s' % step.groups()
            if step.group(1) == 'card':
                self.card = None
        elif card:
            self.card = (int(card.group(1)), int(card.group(2)))
            self.detail = text.strip()
        elif text == _CARD_TABLE and self.card:
            self.card = (self.card[1], self.card[1])
            self.detail = text.strip()
        elif text.endswith(' ...'):
            self.detail = text.strip()
        elif text.startswith(_STOPPED):
            self.stopped = text
        elif text.startswith('Log: '):
            self.log_path = text[5:]

    def question(self):
        """The installer waits for an answer. Returns (the lines it said since its last heading or question, the
        phrase it asks for or None when it asks for something else)."""
        lines, self._context = self._context, []
        while lines and not lines[0].strip():
            lines = lines[1:]
        phrase = None
        if lines and lines[-1].startswith(cardlib.PROMPT):
            phrase = lines[-1][len(cardlib.PROMPT):]
        return lines, phrase

    def where(self):
        return ' - '.join(part for part in (self.stage, self.detail) if part)

    def ended(self, status):
        """One line for the end of a run with this exit status."""
        if status == 0:
            return 'Finished.'
        if status == 3:
            return self.stopped or 'Stopped. Nothing more was changed.'
        if status == 4:
            return self.stopped or 'A step failed.'
        if status < 0:
            return 'The installer was stopped.'
        return 'The installer ended with exit status %d.' % status
