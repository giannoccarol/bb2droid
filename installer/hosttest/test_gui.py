#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host tests of `bb2droid gui` against the fake phone of test_installer.py. Run by run-gui.sh.

Nothing here runs on a phone. Three groups:

  Plan     what the window's choices stand for (lib/guiplan.py): the words of the installer's command,
           what keeps a run from starting, what a release says about itself, how the installer's lines
           are read. No window, no phone.
  Runs     the installer as the window runs it (lib/guirun.py): as a second process, with its questions
           answered through the pipe, against the fake phone. No window.
  Window   the window itself (lib/gui.py), with the fake phone behind it. Skipped where this Python has
           no tkinter with Tk 8.6 or later, or where no window can be opened.

As in test_installer.py, the tests wait for nothing and measure nothing. The one time limit is how long
a test waits for the next thing the installer says before it gives up.
"""
import contextlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)
ROOT = os.path.dirname(INSTALLER)
sys.path.insert(0, HERE)
sys.path.insert(0, INSTALLER)
import make_fixture_release  # noqa: E402
import test_installer as base  # noqa: E402
from lib import card as cardlib, cli, guikeys, guiplan, guirun, install  # noqa: E402

W = base.W
ENGINE = [sys.executable, os.path.join(HERE, 'driver.py')]      # the installer with the fake phone's profile
PATIENCE = 600      # seconds without a word from the installer after which a test gives up
UPDATE = base.UPDATE.strip()
ERASE = base.ERASE.strip()
MOUNTED = '/dev/emmc/sd0t12 on /accounts/1000/removable/sdcard type dos\n'


def setUpModule():
    base.setUpModule()
    tool = os.path.join(W['work'], 'sha256-file')
    W['only-standard'] = os.path.join(W['work'], 'gui-standard')
    make_fixture_release.make(W['only-standard'], tool, flavours=('standard',), info=True)
    W['with-google'] = os.path.join(W['work'], 'gui-google')
    make_fixture_release.make(W['with-google'], tool, flavours=('standard',), info=True)
    path = os.path.join(W['with-google'], 'release-info.txt')
    with open(path) as info:
        text = info.read()
    with open(path, 'w') as info:
        info.write(text.replace('not_for_publication=none',
                                'not_for_publication=%s; Wi-Fi firmware taken from a BB10 image' % guiplan.GOOGLE_WORD))
    W['gui-zip'] = os.path.join(W['work'], 'gui-zip', 'bb2droid.zip')
    os.makedirs(os.path.dirname(W['gui-zip']))
    subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'release', 'package.py'), '--release',
                    W['only-standard'], '--zip', W['gui-zip']], check=True, stdout=subprocess.DEVNULL)
    # Folders that hold several releases. pair: one built with Google apps and one built without. several: those
    # two, one with both flavours that says nothing, a zip, and three things that are no release.
    W['pair'] = os.path.join(W['work'], 'gui-pair')
    W['several'] = os.path.join(W['work'], 'gui-several')
    for folder, inside in ((W['pair'], {'with-gapps': 'with-google', 'without-gapps': 'only-standard'}),
                           (W['several'], {'with-gapps': 'with-google', 'without-gapps': 'only-standard',
                                           'both-flavours': 'release', 'zipped.zip': 'gui-zip'})):
        os.makedirs(folder)
        for name, release in inside.items():
            os.symlink(W[release], os.path.join(folder, name))
    os.makedirs(os.path.join(W['several'], 'notes'))
    os.makedirs(os.path.join(W['several'], 'broken'))
    for name, text in (('broken/release.json', '{'), ('readme.txt', 'no release\n'), ('.hidden.zip', 'no zip\n')):
        with open(os.path.join(W['several'], name), 'w') as target:
            target.write(text)
    W['gui-file'] = os.path.join(W['work'], 'gui-stand-in')
    with open(W['gui-file'], 'w') as target:
        target.write('stand-in: never opened\n')


def tearDownModule():
    base.tearDownModule()


def choices(release='release', **changes):
    """Choices for a release of W with the stand-in key file, and the inspection of that release."""
    changes.setdefault('ssh_key', W['gui-file'])
    chosen = guiplan.Choices(release=W[release], **changes)
    return chosen, guiplan.inspect(chosen.release)


def words(release='release', dry_run=False, **changes):
    chosen, found = choices(release, **changes)
    return guiplan.command_words(chosen, found, dry_run)


class Plan(unittest.TestCase):
    maxDiff = None

    def test_the_defaults_are_one_go(self):
        self.assertEqual(words(), ['go', '--release', W['release'], '--flavour', 'standard', '--ssh-key',
                                   W['gui-file']])
        self.assertEqual(words(dry_run=True)[-1], '--dry-run')

    def test_every_choice_is_an_option_of_the_installer(self):
        self.assertEqual(
            words(flavour='dev', card='wipe-android-data', with_autostart=True, skip_battery=True, skip_space=True,
                  skip_restart=True, break_lock=True, show_phone_output=True),
            ['go', '--release', W['release'], '--flavour', 'dev', '--wipe-android-data', '--with-autostart',
             '--skip-check', 'battery', '--skip-check', 'space', '--skip-check', 'restart', '--break-lock',
             '--show-phone-output', '--ssh-key', W['gui-file']])
        self.assertEqual(words(card='wipe-data', start_android=False, skip_restart=True),
                         ['install', '--release', W['release'], '--flavour', 'standard', '--wipe-data', '--ssh-key',
                          W['gui-file']], 'install has no restart to wait for')
        # the installer's own command line takes every one of them
        for chosen in (words(flavour='dev', card='wipe-android-data', with_autostart=True, skip_battery=True,
                             skip_space=True, skip_restart=True, break_lock=True, show_phone_output=True, dry_run=True),
                       words(card='wipe-data', start_android=False)):
            options = cli._parser().parse_args(chosen)
            self.assertIn(options.command, ('go', 'install'))
            self.assertFalse(options.wipe_data and options.wipe_android_data)

    def test_the_options_of_gui_are_what_the_window_starts_with(self):
        options = cli._parser().parse_args(['gui', '--release', 'somewhere', '--flavour', 'dev', '--wipe-data',
                                            '--with-autostart', '--skip-check', 'space', '--break-lock'])
        chosen = guiplan.Choices.from_options(options)
        self.assertTrue(guiplan.Choices.from_options(
            cli._parser().parse_args(['gui', '--skip-check', 'restart'])).skip_restart)
        self.assertEqual((chosen.release, chosen.flavour, chosen.card, chosen.with_autostart, chosen.skip_space,
                          chosen.skip_battery, chosen.break_lock, chosen.start_android, chosen.target),
                         ('somewhere', 'dev', 'wipe-data', True, True, False, True, True, 'sdcard'))
        plain = guiplan.Choices.from_options(cli._parser().parse_args(['gui']))
        self.assertEqual(vars(plain), dict(guiplan.Choices.DEFAULTS))
        with self.assertRaises(TypeError):
            guiplan.Choices(emmc=True)

    def test_what_a_release_opens_on_usb_is_said_by_the_release(self):
        # a release from before release.json said it: by the flavour
        found = guiplan.inspect(W['release'])
        self.assertEqual(found.boot, {'standard': None, 'dev': None})
        self.assertIn('the phone is then open to anyone with a cable.', guiplan.flavour_text(found, 'dev'))
        self.assertIn('The installer asks you to type: ' + install.DEV_PHRASE, guiplan.flavour_text(found, 'dev'))
        self.assertEqual(guiplan.flavour_text(found, 'standard'),
                         'This release (standard flavour) opens nothing on the USB port.')
        # a hardened dev release: said plainly, and no phrase
        found = guiplan.inspect(W['hardened'])
        self.assertEqual(found.boot, {'dev': make_fixture_release.HARDENED})
        said = guiplan.flavour_text(found, 'dev')
        self.assertIn('This is a dev release without a root shell on the USB port and without a debug ramdisk.', said)
        self.assertIn('SELinux is enforcing from boot', said)
        self.assertNotIn(install.DEV_PHRASE, said)
        self.assertIn(install.DEV_PHRASE, guiplan.flavour_text(guiplan.inspect(W['open']), 'dev'))
        # no release, or one without the flavour
        self.assertEqual(guiplan.flavour_text(None, 'dev'), guiplan.FLAVOUR_NOTE)
        self.assertEqual(guiplan.flavour_text(found, 'standard'), guiplan.FLAVOUR_NOTE)
        # a zip says the same as its folder
        self.assertEqual(guiplan.inspect(W['gui-zip']).boot, {'standard': None})

    def test_the_internal_storage_cannot_be_chosen(self):
        self.assertEqual([name for name, _label, reason in guiplan.TARGETS if reason is None], ['sdcard'])
        chosen, found = choices(target='emmc')
        said = guiplan.problems(chosen, found, W['work'])
        self.assertEqual(len(said), 1, said)
        self.assertIn('Not available in this window: it installs on the microSD card only.', said[0])
        with self.assertRaises(ValueError):
            guiplan.command_words(chosen, found)
        chosen, found = choices(target='boot0')
        self.assertTrue(guiplan.problems(chosen, found, W['work']))
        with self.assertRaises(ValueError):
            guiplan.command_words(chosen, found)
        # and no option of the installer names a device: the words for the card never do
        self.assertFalse([word for word in words(card='wipe-data') if 'emmc' in word or '/dev/' in word])

    def test_what_keeps_a_run_from_starting(self):
        empty = os.path.join(W['work'], 'gui-no-config')
        chosen, found = choices()
        self.assertEqual(guiplan.problems(chosen, found, empty), [])
        for changes, text in (({'release': ''}, 'Choose a release folder'),
                              ({'release': os.path.join(W['work'], 'not-there')}, 'There is no folder and no file'),
                              ({'release': W['fresh']}, 'The release is refused'),
                              ({'release': W['only-standard'], 'flavour': 'dev'}, 'has no dev flavour'),
                              ({'ssh_key': W['gui-file'] + '.pub'}, 'That is the public key'),
                              ({'ssh_key': os.path.join(W['work'], 'no-such-file')}, 'There is no file at'),
                              ({'card': 'format'}, 'Choose what happens to the card')):
            values = dict(release=W['release'], ssh_key=W['gui-file'])
            values.update(changes)
            chosen = guiplan.Choices(**values)
            said = guiplan.problems(chosen, guiplan.inspect(chosen.release), empty)
            self.assertEqual(len(said), 1, (changes, said))
            self.assertIn(text, said[0])

    def test_a_key_is_needed_or_remembered(self):
        folder = os.path.join(W['work'], 'gui-config')
        os.makedirs(folder, exist_ok=True)
        chosen, found = choices(ssh_key='')
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop('BB2DROID_SSH', None)
            self.assertIn('Give the path of your SSH key', guiplan.problems(chosen, found, folder)[0])
            with open(os.path.join(folder, 'config'), 'w') as config:
                config.write('ssh_key=%s\n' % W['gui-file'])
            os.chmod(os.path.join(folder, 'config'), 0o600)
            self.assertEqual(guiplan.remembered_key(folder), W['gui-file'])
            self.assertEqual(guiplan.problems(chosen, found, folder), [])
            self.assertNotIn('--ssh-key', guiplan.command_words(chosen, found), 'the installer reads the config itself')
            os.chmod(os.path.join(folder, 'config'), 0o666)
            self.assertIsNone(guiplan.remembered_key(folder), 'a config others can write is not believed')

    def test_what_a_release_says_about_itself(self):
        found = guiplan.inspect(W['release'])
        self.assertEqual((found.kind, found.release, found.flavours, found.google, found.problem),
                         ('folder', '0.1.0-test', ['standard', 'dev'], 'unknown', None))
        self.assertEqual(found.text(), 'Release 0.1.0-test, a release folder: the standard flavour and the dev flavour')
        found = guiplan.inspect(W['only-standard'])
        self.assertEqual((found.flavours, found.google), (['standard'], 'no'))
        self.assertEqual(guiplan.default_flavour(found.flavours), 'standard')
        self.assertEqual(guiplan.default_flavour(['dev']), 'dev')
        self.assertEqual(guiplan.inspect(W['with-google']).google, 'yes')
        found = guiplan.inspect(W['gui-zip'])
        self.assertEqual((found.kind, found.release, found.flavours, found.google, found.path),
                         ('zip', '0.1.0-test', ['standard'], 'no', W['gui-zip']))
        self.assertIn('is refused', guiplan.inspect(W['gui-file']).problem)
        # the top folder of an unzipped release zip stands for its folder `release`
        top = os.path.join(W['work'], 'gui-unzipped')
        os.makedirs(top)
        os.symlink(W['only-standard'], os.path.join(top, 'release'))
        self.assertEqual(guiplan.inspect(top).path, os.path.join(top, 'release'))

    def test_google_apps_are_read_and_never_chosen(self):
        for text, said in (('not_for_publication=none\n', 'no'), ('release=1.0\n', 'unknown'), ('', 'unknown'),
                           ('build_record=none\n', 'unknown'),
                           ('a=b\nnot_for_publication=Google apps\n', 'yes'),
                           ('not_for_publication=Bluetooth firmware patch taken from a BB10 image; Google apps\n', 'yes'),
                           ('not_for_publication=No Google apps here\n', 'no')):
            self.assertEqual(guiplan.google_statement(text), said, text)
        self.assertEqual(set(guiplan.GOOGLE), {'yes', 'no', 'unknown', None})
        # whatever the release says, the command is the same: nothing about Google apps is an option
        self.assertEqual(words('with-google')[3:], words('only-standard')[3:])
        self.assertNotIn('google', ' '.join(name for name, _value in guiplan.Choices.DEFAULTS))
        # the word is the one the release assembly writes
        with open(os.path.join(ROOT, 'devices', 'classic', 'android', 'flavours.json')) as flavours:
            self.assertIn('"why": "%s"' % guiplan.GOOGLE_WORD, flavours.read())

    def test_a_folder_of_releases_is_a_choice_between_them(self):
        found = guiplan.inspect(W['pair'])
        self.assertEqual((found.kind, found.flavours, found.release, found.google, found.problem, found.left_out),
                         ('several', ['standard'], None, None, None, []))
        self.assertEqual(found.text(), 'A folder with 2 releases: choose one under "Google apps".')
        self.assertEqual([guiplan.offer_label(offer) for offer in found.offers],
                         ['with-gapps: with Google apps (release 0.1.0-test, standard)',
                          'without-gapps: without Google apps (release 0.1.0-test, standard)'])
        empty = os.path.join(W['work'], 'gui-no-config')
        # nothing is chosen for the person while more than one fits
        chosen = guiplan.Choices(release=W['pair'], ssh_key=W['gui-file'])
        self.assertEqual(guiplan.default_pick(found, 'standard'), '')
        self.assertIsNone(guiplan.picked(chosen, found))
        self.assertEqual(guiplan.problems(chosen, found, empty),
                         ['Choose one of the releases in the folder (under "Google apps").'])
        with self.assertRaises(ValueError):
            guiplan.command_words(chosen, found)
        said = {}
        for name in ('with-gapps', 'without-gapps'):
            chosen = guiplan.Choices(release=W['pair'], pick=name, ssh_key=W['gui-file'])
            self.assertEqual(guiplan.problems(chosen, found, empty), [])
            said[name] = guiplan.command_words(chosen, found)
            self.assertEqual(said[name][:3], ['go', '--release', os.path.join(W['pair'], name)])
            self.assertEqual(guiplan.default_pick(found, 'standard', name), name, 'a choice made is kept')
        # the releases differ in the folder that is installed from and in nothing else
        self.assertEqual(said['with-gapps'][3:], said['without-gapps'][3:])
        self.assertEqual((guiplan.picked(chosen, found).google, found.offers[0].google), ('no', 'yes'))
        for changes, text in (({'pick': 'neither'}, 'Choose one of the releases'),
                              ({'pick': 'with-gapps', 'flavour': 'dev'}, 'None of the releases in the folder has a dev flavour')):
            chosen = guiplan.Choices(release=W['pair'], ssh_key=W['gui-file'], **changes)
            self.assertEqual(len(guiplan.problems(chosen, found, empty)), 1, changes)
            self.assertIn(text, guiplan.problems(chosen, found, empty)[0])

    def test_which_releases_of_a_folder_are_offered(self):
        found = guiplan.inspect(W['several'])
        self.assertEqual((found.kind, found.flavours, found.left_out), ('several', ['standard', 'dev'], ['broken']))
        self.assertEqual(found.text(), 'A folder with 4 releases: choose one under "Google apps". Left out, because '
                                       'the installer refuses them: broken.')
        self.assertEqual([(offer.name, offer.kind, offer.google, offer.flavours) for offer in found.offers],
                         [('both-flavours', 'folder', 'unknown', ['standard', 'dev']),
                          ('with-gapps', 'folder', 'yes', ['standard']),
                          ('without-gapps', 'folder', 'no', ['standard']),
                          ('zipped.zip', 'zip', 'no', ['standard'])])
        self.assertIn('does not say whether it holds Google apps', guiplan.offer_label(found.offers[0]))
        self.assertEqual(set(guiplan.GOOGLE_SHORT), set(guiplan.GOOGLE) - {None})
        # only those with the flavour: the single one that has dev is taken, and a choice that has no dev is dropped
        self.assertEqual(guiplan.default_pick(found, 'dev'), 'both-flavours')
        self.assertEqual(guiplan.default_pick(found, 'dev', 'with-gapps'), 'both-flavours')
        self.assertEqual(guiplan.default_pick(found, 'standard', 'zipped.zip'), 'zipped.zip')
        chosen = guiplan.Choices(release=W['several'], pick='with-gapps', flavour='dev', ssh_key=W['gui-file'])
        self.assertIsNone(guiplan.picked(chosen, found))
        chosen = guiplan.Choices(release=W['several'], pick='zipped.zip', ssh_key=W['gui-file'])
        self.assertEqual(guiplan.command_words(chosen, found)[2], os.path.join(W['several'], 'zipped.zip'))
        # a folder with one release in it stands for that release, as before a folder with `release` did
        top = os.path.join(W['work'], 'gui-one-inside')
        os.makedirs(top)
        os.symlink(W['with-google'], os.path.join(top, 'my-build'))
        found = guiplan.inspect(top)
        self.assertEqual((found.kind, found.path, found.google, found.offers), ('folder', os.path.join(top, 'my-build'), 'yes', []))
        # a folder with no release in it is refused as before, and so is one with more than the window offers
        self.assertIsNone(guiplan.inspect(os.path.join(W['several'], 'notes')).kind)
        many = os.path.join(W['work'], 'gui-many')
        os.makedirs(many)
        for number in range(guiplan.MOST_OFFERS + 2):
            os.symlink(W['only-standard'], os.path.join(many, 'r%02d' % number))
        found = guiplan.inspect(many)
        self.assertEqual(len(found.offers), guiplan.MOST_OFFERS)
        self.assertEqual(found.left_out, ['every later one (more than %d)' % guiplan.MOST_OFFERS])
        # the window and its plan fetch nothing: no module that opens a connection is loaded by them
        for name in ('guiplan.py', 'gui.py'):
            with open(os.path.join(INSTALLER, 'lib', name)) as source:
                self.assertIsNone(re.search(r'(?m)^\s*(import|from)\s+(urllib|http|socket|ssl|ftplib)\b', source.read()), name)

    def test_the_lines_of_the_installer_are_read(self):
        tracker = guiplan.Tracker()
        for line in ('', '== Installing', '', 'Looking at the phone (read-only) ...', 'tools     done',
                     'firmware  is the supported build', 'sticky    already in place',
                     'Reading the release images to plan the card (1536 MiB card) ...'):
            tracker.line(line)
        self.assertEqual((tracker.stage, tracker.detail), ('Installing', 'Reading the release images to plan the card '
                                                                         '(1536 MiB card) ...'))
        self.assertEqual(tracker.steps, {'tools': 'done', 'firmware': 'is the supported build',
                                         'sticky': 'already in place'})
        for line in ('The microSD card in the phone: 1536 MiB, no partition table.', 'ERASED: THE WHOLE CARD.',
                     cardlib.PROMPT + ERASE):
            tracker.line(line)
        lines, phrase = tracker.question()
        self.assertEqual(phrase, ERASE)
        self.assertEqual(lines[0], '== Installing')
        self.assertIn('ERASED: THE WHOLE CARD.', lines)
        tracker.line('  card: 3 of 12 MiB written and read back')
        self.assertEqual(tracker.card, (3, 12))
        self.assertEqual(tracker.where(), 'Installing - card: 3 of 12 MiB written and read back')
        tracker.line('  card: 11 of 12 MiB written and read back')
        tracker.line('  card: partition table written')
        self.assertEqual(tracker.card, (12, 12))
        tracker.line('card      done')
        self.assertIsNone(tracker.card)
        tracker.line('Type yes and press Return to install, or just press Return to stop.')
        self.assertEqual(tracker.question(), (['  card: 3 of 12 MiB written and read back',
                                               '  card: 11 of 12 MiB written and read back',
                                               '  card: partition table written', 'card      done',
                                               'Type yes and press Return to install, or just press Return to stop.'],
                                              None), 'only what was said since the last question')
        tracker.line('FAILED: The connection to the phone failed.')
        tracker.line('Log: /somewhere/logs/install.log')
        self.assertEqual(tracker.ended(4), 'FAILED: The connection to the phone failed.')
        self.assertEqual(tracker.log_path, '/somewhere/logs/install.log')
        fresh = guiplan.Tracker()
        self.assertEqual([fresh.ended(status) for status in (0, 3, 4, -15, 2)],
                         ['Finished.', 'Stopped. Nothing more was changed.', 'A step failed.',
                          'The installer was stopped.', 'The installer ended with exit status 2.'])

    def test_the_plan_and_the_runner_load_no_tkinter(self):
        done = subprocess.run([sys.executable, '-B', '-c',
                               'import sys; sys.path.insert(0, sys.argv[1]); from lib import guikeys, guiplan, guirun; '
                               'sys.exit(1 if [name for name in sys.modules if "tkinter" in name] else 0)', INSTALLER])
        self.assertEqual(done.returncode, 0)
        for name in ('guiplan.py', 'guirun.py', 'guikeys.py'):
            with open(os.path.join(INSTALLER, 'lib', name)) as source:
                self.assertNotRegex(source.read(), r'(?m)^\s*(import|from)\s+tkinter', name)

    def test_the_key_script_gets_the_passphrase_on_standard_input_only(self):
        secret = 'a passphrase of the tests'
        # the script is the one of the checkout the installer is in; a release zip has none
        self.assertEqual(guikeys.script(INSTALLER), os.path.join(ROOT, 'android', 'build', 'make-keys.py'))
        self.assertIsNone(guikeys.script(os.path.join(W['work'], 'unzipped', 'installer')))
        new = os.path.join(W['work'], 'gui-keys', 'not-there.dmg')
        words = guikeys.command_words(guikeys.script(INSTALLER), new, True)
        self.assertEqual(words[1:], ['-B', guikeys.script(INSTALLER), '--image', new, '--leave-attached'])
        self.assertNotIn('--leave-attached', guikeys.command_words('s', new, False))
        with unittest.mock.patch.dict(os.environ, HOME=os.path.join(W['work'], 'gui-keys-home')):
            self.assertEqual(guikeys.command_words('s', '', False)[-1],
                             os.path.join(W['work'], 'gui-keys-home', '.bb2droid-private', 'bb2droid-keys.dmg'))
        self.assertEqual(guikeys.problems(secret, secret, new), [])
        for passphrase, repeat, image, why in (('', '', new, 'Type the passphrase'), ('short', 'short', new, 'at least 8'),
                                               (secret, secret + 'x', new, 'The two passphrases differ'),
                                               (secret, secret, new[:-4], 'must be named *.dmg'),
                                               (secret + '\nmore', secret + '\nmore', new, 'must be one line')):
            said = guikeys.problems(passphrase, repeat, image)
            self.assertEqual(len(said), 1, said)
            self.assertIn(why, said[0])
            self.assertNotIn(secret, said[0])
        # an image that is there is opened: one field is enough, and its length is not judged
        there = os.path.join(W['work'], 'gui-keys-there.dmg')
        with open(there, 'w') as target:
            target.write('stand-in')
        self.assertEqual(guikeys.problems('short', '', there), [])
        sha = 'ab' * 32
        self.assertEqual(guikeys.result(['kind=folder', 'platform_cert_sha256=' + sha, 'Done: ...'], 0),
                         'Done. Platform certificate SHA-256 (release.json carries it):\n' + sha)
        self.assertEqual(guikeys.result(['attached', 'REFUSED: hdiutil could not attach the image'], 1),
                         'REFUSED: hdiutil could not attach the image')
        self.assertEqual(guikeys.result([], 9), 'The key script ended with status 9.')

    def test_without_tkinter_gui_says_so_and_ends(self):
        done = subprocess.run([sys.executable, '-B', '-c',
                               'import sys; sys.modules["tkinter"] = None; sys.path.insert(0, sys.argv[1]); '
                               'from lib import cli; sys.exit(cli.main(["gui", "--skip-check", "restart"]))', INSTALLER],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn(b'needs Python\'s tkinter module', done.stdout)
        self.assertIn(b'installer/bb2droid go', done.stdout)

    def test_the_engine_is_the_text_installer(self):
        self.assertEqual(guiplan.engine(INSTALLER)[-1], os.path.join(INSTALLER, 'bb2droid'))
        events = queue.Queue()
        guirun.Run(guiplan.engine(INSTALLER) + ['--version'], events)
        said = [events.get(timeout=PATIENCE) for _count in range(2)]
        self.assertEqual(said, [('line', 'bb2droid installer %s' % cli.VERSION), ('end', 0)])


class Engine:
    """What Runs and Window share: the installer as the window runs it, against a fake phone."""

    def engine_env(self, phone, events=()):
        """The environment of a run against this fake phone, as OneClick.go of test_installer.py makes it."""
        aside = phone.root + '-aside'
        os.makedirs(os.path.join(aside, 'dev'), exist_ok=True)
        self.addCleanup(shutil.rmtree, aside, True)
        for name, text in (('mounts', MOUNTED), ('events', ''.join(
                line.format(root=phone.root, aside=aside) + '\n' for line in events))):
            with open(os.path.join(aside, name), 'w') as target:
                target.write(text)
        return dict(os.environ, B2D_FAKE_ROOT=phone.root, B2D_FAKE_SH=base.SHELL, PYTHONDONTWRITEBYTECODE='1',
                    BB2DROID_SSH=os.path.join(HERE, 'fake-phone', 'ssh'), BB2DROID_CONFIG_DIR=phone.config,
                    B2D_TEST_GO_EVENTS=os.path.join(aside, 'events'),
                    B2D_TEST_SERIAL_GLOB=os.path.join(aside, 'dev', 'cu.usbmodem*'))

    def drive(self, phone, command, answers=(), events=(), at_question=None):
        """Run the command as the window does and answer its questions in order. at_question: called with the run
        in place of an answer when the answers have run out. Returns (exit status, tracker, [(lines, phrase)],
        every line, the most the card progress showed)."""
        said = queue.Queue()
        run = guirun.Run(ENGINE + command, said, env=self.engine_env(phone, events))
        tracker, questions, lines, card = guiplan.Tracker(), [], [], None
        answers = list(answers)
        while True:
            kind, value = said.get(timeout=PATIENCE)
            if kind == 'line':
                lines.append(value)
                tracker.line(value)
                card = tracker.card or card
            elif kind == 'ask':
                questions.append(tracker.question())
                if answers:
                    run.answer(answers.pop(0))
                elif at_question:
                    at_question(run)
                else:
                    run.answer('')
            else:
                return value, tracker, questions, lines, card

    RESTARTED = 'restart 1 copy {aside}/mounts {root}/.fake/mounts'

    def marked(self):
        """An installed phone whose card holds something in the Android user data (as Marked of test_installer.py)."""
        phone = self.phone('installed')
        (data,) = [part for part in base.parts_of(base.card_plan(W['release'])['layout']) if part['n'] == 4]
        with open(phone.path('dev/emmc/sd0'), 'r+b') as card:
            card.seek(data['start_mib'] * base.MIB + 2048)
            card.write(b'kept across an update')
        return phone


class Runs(Engine, base.Case):
    """The installer run the way the window runs it. No window."""

    def test_check_looks_and_changes_nothing(self):
        phone = self.phone()
        before = phone.state()
        status, tracker, questions, lines, _card = self.drive(phone, words(dry_run=True))
        self.assertEqual(status, 0, lines)
        self.assertEqual(questions, [], 'a dry run asks nothing')
        self.assertEqual(tracker.stage, 'What will happen')
        self.assertIn('This run:  FIRST INSTALLATION on this phone', lines)
        self.assertIsNone(tracker.stopped)
        self.assertTrue(tracker.log_path)
        self.assertSame(before, phone.state(), 'check from the window')
        self.assertEqual(base.writing_calls(phone.calls()), [])

    def test_update_with_the_phrase_typed_once(self):
        phone = self.phone('installed')
        status, tracker, questions, lines, card = self.drive(phone, words('release2'), answers=[UPDATE],
                                                             events=(self.RESTARTED,))
        self.assertEqual(status, 0, lines)
        self.assertEqual([phrase for _lines, phrase in questions], [UPDATE], 'one question, the card\'s phrase')
        shown = questions[0][0]
        self.assertEqual(shown[0], '== What will happen')
        self.assertIn('KEPT: the BB10 partition of the card and the Android user data.', shown)
        self.assertEqual(tracker.stage, 'Android was started')
        self.assertEqual(tracker.steps['card'], 'done')
        self.assertEqual(card[0], card[1], 'the card progress reached its end')
        self.assertEqual(tracker.ended(status), 'Finished.')
        self.assertEqual(base.card_differences(phone.root, W['release2']), [])
        self.assertIn('end result=ok', '\n'.join(phone.logs()))

    def test_a_question_without_a_phrase_is_yes_or_no(self):
        phone = self.phone('installed')
        before = phone.state()
        status, _tracker, questions, lines, _card = self.drive(phone, words())
        self.assertEqual(status, 3, lines)
        self.assertIn('This run:  nothing to install', lines)
        (shown, phrase), = questions
        self.assertIsNone(phrase)
        self.assertTrue(guiplan.wants_yes(shown), shown)
        self.assertSame(before, phone.state(), 'No')
        # a question that asks for a phrase is never a yes or no
        self.assertFalse(guiplan.wants_yes(['ERASED: THE WHOLE CARD.', cardlib.PROMPT + ERASE]))
        self.assertFalse(guiplan.wants_yes(['type yes', cardlib.PROMPT + 'yes']))
        self.assertFalse(guiplan.wants_yes(['Give the path of that private key: type it, then press Return.']))
        self.assertFalse(guiplan.wants_yes([]))
        self.assertTrue(guiplan.wants_yes(['Type yes and press Return to install, or just press Return to stop.', '']))

    def test_stop_here_and_a_wrong_phrase_change_nothing(self):
        for answer in ('', 'update card 1 MiB', 'yes'):
            phone = self.phone('installed')
            before = phone.state()
            status, tracker, questions, lines, _card = self.drive(phone, words('release2'), answers=[answer])
            self.assertEqual(status, 3, lines)
            self.assertEqual(len(questions), 1)
            self.assertEqual(lines[-2], 'Stopped. Nothing was changed.')
            self.assertEqual(tracker.ended(status), 'Stopped. Nothing more was changed.')
            self.assertSame(before, phone.state(), 'answer %r' % answer)
            self.assertEqual(base.writing_calls(phone.calls()[len(W['installed-calls']):]), [])

    def test_erasing_is_asked_for_with_what_is_lost(self):
        for card, phrase, text in (('wipe-data', ERASE, 'ERASED: THE WHOLE CARD.'),
                                   ('wipe-android-data', 'erase android data ', 'ERASED: the Android user data')):
            phone = self.marked()
            before = phone.state()
            status, _tracker, questions, lines, _card = self.drive(phone, words(card=card))
            self.assertEqual(status, 3, lines)
            self.assertEqual(len(questions), 1, lines)
            shown, asked = questions[0]
            self.assertTrue(asked.startswith(phrase), asked)
            self.assertTrue([line for line in shown if line.startswith(text)], shown)
            self.assertSame(before, phone.state(), card)

    def test_first_installation_without_the_start_asks_twice(self):
        phone = self.phone()
        status, tracker, questions, lines, card = self.drive(
            phone, words(flavour='dev', start_android=False), answers=[install.DEV_PHRASE, ERASE])
        self.assertEqual(status, 0, lines)
        self.assertEqual([phrase for _lines, phrase in questions], [install.DEV_PHRASE, ERASE])
        self.assertIn('ERASED: THE WHOLE CARD. Every partition and every file on it is lost, including photos and '
                      'other files BB10 stored there and the user data of an earlier Android installation.',
                      questions[1][0])
        self.assertEqual(sorted(tracker.steps), sorted(guiplan.STEPS), 'every step of install was read')
        self.assertEqual(card[0], card[1])
        self.assertEqual(base.card_differences(phone.root, W['release'], 'dev'), [])
        self.assertIn('Installed release 0.1.0-test (dev).', lines)

    def test_a_failure_shows_its_last_line(self):
        phone = self.phone()
        phone.fail(r'.', 1, 'before')
        status, tracker, _questions, lines, _card = self.drive(phone, words(start_android=False))
        self.assertEqual(status, 4, lines)
        self.assertTrue(tracker.stopped.startswith('FAILED: The connection to the phone failed.'), tracker.stopped)
        self.assertEqual(tracker.ended(status), tracker.stopped)
        phone = self.phone()
        os.unlink(phone.path('pps/services/BattMgr/status'))
        status, tracker, _questions, lines, _card = self.drive(phone, words(dry_run=True))
        self.assertEqual(status, 3, lines)
        self.assertTrue(tracker.stopped.startswith('REFUSED: The battery is at unknown%'), tracker.stopped)
        self.assertEqual(tracker.stage, 'Stopped at: looking at the phone (read-only)')

    @contextlib.contextmanager
    def heard(self):
        """The interrupt signal is not ignored in a process started here, however this test was started."""
        before = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            yield
        finally:
            signal.signal(signal.SIGINT, before)

    def test_stop_interrupts_and_says_where(self):
        phone = self.phone('installed')
        before = phone.state()
        with self.heard():
            status, tracker, questions, lines, _card = self.drive(phone, words('release2'),
                                                                  at_question=lambda run: run.stop())
        self.assertEqual(status, 3, lines)
        self.assertEqual(len(questions), 1)
        self.assertEqual(tracker.stopped, 'INTERRUPTED: Stopped from the keyboard.')
        self.assertEqual(tracker.stage, 'Stopped at: the confirmation')
        self.assertIn('Nothing was changed on the phone or the card. The phone is still in BB10.', lines)
        self.assertSame(before, phone.state(), 'stopped at the question')

    def test_forced_stop_ends_the_run(self):
        phone = self.phone('installed')
        before = phone.state()
        status, tracker, _questions, lines, _card = self.drive(phone, words('release2'),
                                                               at_question=lambda run: run.stop(force=True))
        self.assertEqual(status, -signal.SIGTERM, lines)
        self.assertEqual(tracker.ended(status), 'The installer was stopped.')
        self.assertSame(before, phone.state(), 'ended at the question')


class Window(Engine, base.Case):
    """The window, with the fake phone behind it. What the tests press is what a person would."""

    def setUp(self):
        from lib import gui
        if gui.tkinter is None or gui.tkinter.TkVersion < 8.6:
            self.skipTest('this Python has no tkinter with Tk 8.6 or later')
        try:
            self.root = gui.tkinter.Tk()
        except gui.tkinter.TclError as problem:
            self.skipTest('no window can be opened here: %s' % problem)
        self.addCleanup(self.close)
        self.gui = gui

    def close(self):
        try:
            self.root.update()      # what Tk still has to do for the windows, before they go
            self.root.destroy()
        except self.gui.tkinter.TclError:
            pass

    def window(self, phone, chosen, events=()):
        return self.gui.Window(self.root, chosen, phone.config, INSTALLER, engine=ENGINE,
                               env=self.engine_env(phone, events))

    def until_the_end(self, window, answers=()):
        """Let the window work until its run has ended. The questions it opens are answered by typing into them
        and pressing Continue. Returns the exit status and the phrases asked for."""
        answers, asked, ended = list(answers), [], []
        ask, end = window.ask, window.end

        def answering():
            ask()
            dialog = window.dialog
            found = {}

            def walk(widget):
                for child in widget.winfo_children():
                    if child.winfo_class() == 'TEntry':
                        found['entry'] = child
                    elif child.winfo_class() == 'TButton':
                        found[str(child.cget('text'))] = child
                    elif child.winfo_class() == 'TLabel' and str(child.cget('text')).startswith(cardlib.PROMPT):
                        asked.append(str(child.cget('text'))[len(cardlib.PROMPT):])
                    walk(child)
            walk(dialog)
            if 'Yes' in found:
                asked.append('Yes or No')
                self.assertEqual(found['entry'].winfo_manager(), '', 'nothing to type')
                found['Yes' if answers and answers.pop(0) == guiplan.YES else 'No'].invoke()
            elif answers:
                found['entry'].insert(0, answers.pop(0))
                found['Continue'].invoke()
            else:
                found['Stop here'].invoke()

        def ending(status):
            ended.append(status)
            with unittest.mock.patch.object(self.gui.messagebox, 'showwarning'):
                end(status)
            self.root.quit()
        window.ask, window.end = answering, ending
        self.root.mainloop()
        return ended[0], asked

    def test_the_internal_storage_and_google_apps_are_shown_not_offered(self):
        phone = self.phone()
        window = self.window(phone, guiplan.Choices(release=W['with-google'], target='emmc'))
        self.assertTrue(window.google.get())
        self.assertIn('says it holds Google apps', window.google_text.get())
        self.assertEqual(str(window.flavours['dev'].state()[0]), 'disabled', 'the release has no dev flavour')
        self.assertEqual(window.flavour_text.get(), 'This release (standard flavour) opens nothing on the USB port.')
        window.release.set(W['hardened'])
        window.look_at_release()
        self.assertEqual(window.flavour.get(), 'dev')
        self.assertIn('This is a dev release without a root shell on the USB port', window.flavour_text.get())
        self.assertNotIn(install.DEV_PHRASE, window.flavour_text.get())
        window.release.set(W['with-google'])
        window.look_at_release()
        with unittest.mock.patch.object(self.gui.messagebox, 'showerror') as shown:
            window.start(False)
        self.assertIsNone(window.run, 'nothing was started')
        self.assertIn('Not available in this window: it installs on the microSD card only.', shown.call_args[0][1])
        self.assertEqual(phone.calls(), [])

    def test_a_folder_of_releases_is_offered_line_by_line(self):
        phone = self.phone()
        window = self.window(phone, guiplan.Choices(release=W['pair'], ssh_key=W['gui-file']))
        self.root.update_idletasks()
        self.assertEqual(sorted(window.offers), ['with-gapps', 'without-gapps'])
        self.assertEqual(str(window.offers['with-gapps'].cget('text')),
                         'with-gapps: with Google apps (release 0.1.0-test, standard)')
        self.assertEqual(window.google_shown.winfo_manager(), '', 'the box that only shows is not there')
        self.assertEqual((window.pick.get(), window.google.get()), ('', False))
        self.assertIn('This folder holds several releases. Choose one', window.google_text.get())
        self.assertLessEqual(self.root.winfo_reqheight(), 700)
        with unittest.mock.patch.object(self.gui.messagebox, 'showerror') as shown:
            window.start(True)
        self.assertIsNone(window.run, 'nothing was started')
        self.assertIn('Choose one of the releases in the folder', shown.call_args[0][1])
        self.assertEqual(phone.calls(), [])
        window.offers['with-gapps'].invoke()
        self.assertEqual((window.pick.get(), window.google.get()), ('with-gapps', True))
        self.assertIn('says it holds Google apps', window.google_text.get())
        self.assertEqual(guiplan.command_words(window.choices(), window.inspection)[2], os.path.join(W['pair'], 'with-gapps'))
        window.offers['without-gapps'].invoke()
        self.assertFalse(window.google.get())
        self.assertIn('says it holds no Google apps', window.google_text.get())
        self.assertEqual(guiplan.command_words(window.choices(), window.inspection)[2], os.path.join(W['pair'], 'without-gapps'))
        # looking again (the field loses the focus, a run starts) keeps the choice
        window.look_at_release()
        self.assertEqual(window.pick.get(), 'without-gapps')
        # the flavour decides which lines can be taken
        window.release.set(W['several'])
        window.look_at_release()
        self.assertEqual(sorted(window.offers), ['both-flavours', 'with-gapps', 'without-gapps', 'zipped.zip'])
        self.assertEqual(window.pick.get(), 'without-gapps')
        self.assertIn('Left out, because the installer refuses them: broken.', window.release_text.get())
        window.flavours['dev'].invoke()
        self.assertEqual(window.pick.get(), 'both-flavours', 'the only one with the dev flavour')
        self.assertEqual([name for name, line in sorted(window.offers.items()) if 'disabled' in map(str, line.state())],
                         ['with-gapps', 'without-gapps', 'zipped.zip'])
        self.assertIn('does not say whether its images hold Google apps', window.google_text.get())
        window.flavours['standard'].invoke()
        self.assertEqual(window.pick.get(), 'both-flavours')
        self.assertFalse([name for name, line in window.offers.items() if 'disabled' in map(str, line.state())])
        self.root.update_idletasks()
        self.assertLessEqual(self.root.winfo_reqheight(), 700)
        # one release again: the lines go, and the box shows what that release says
        window.release.set(W['with-google'])
        window.look_at_release()
        self.assertEqual((window.offers, window.pick.get(), window.google.get()), ({}, '', True))
        self.assertEqual(window.google_shown.winfo_manager(), 'pack')
        self.assertEqual(window.offer_box.winfo_manager(), '')
        self.assertEqual(guiplan.command_words(window.choices(), window.inspection)[2], W['with-google'])

    def test_a_chosen_release_of_a_folder_is_checked_by_the_installer(self):
        phone = self.phone()
        window = self.window(phone, guiplan.Choices(release=W['pair'], pick='without-gapps', ssh_key=W['gui-file']))
        self.assertEqual(window.pick.get(), 'without-gapps')
        window.start(True)
        self.assertIsNotNone(window.run)
        self.assertEqual([str(line.state()[0]) for line in window.offers.values()], ['disabled', 'disabled'],
                         'no other release while the installer runs')
        status, _asked = self.until_the_end(window)
        self.assertIn('--release %s ' % os.path.join(W['pair'], 'without-gapps'), window.log.get('1.0', 'end'))
        self.assertEqual(status, 0, window.log.get('1.0', 'end'))
        self.assertFalse([name for name, line in window.offers.items() if 'disabled' in map(str, line.state())])

    def keys_stand_in(self, name, status=0):
        """A stand-in for android/build/make-keys.py: it records its words, its environment and the line it is
        given, and says what the real one says at the end."""
        folder = os.path.join(W['work'], 'gui-keys-%s' % name)
        os.makedirs(folder)
        path = os.path.join(folder, 'make-keys.py')
        with open(path, 'w') as target:
            target.write('import json, os, sys\n'
                         'given = sys.stdin.readline()\n'
                         'json.dump({"words": sys.argv[1:], "given": given, "env": dict(os.environ)},\n'
                         '          open(os.path.join(os.path.dirname(__file__), "seen"), "w"))\n'
                         'print("attached at /somewhere")\n'
                         + ('print("platform_cert_sha256=%s")\nprint("Done: the keys are there and checked.")\n' % ('cd' * 32)
                            if status == 0 else 'print("REFUSED: hdiutil could not attach the image (is the passphrase right?): no")\n')
                         + 'sys.exit(%d)\n' % status)
        return folder, path

    def keys_window(self, window, folder, passphrase, repeat=None):
        """Open the window of the keys, type, press Make and wait for the script's end."""
        window.keys_button.invoke()
        keys = window.keys
        keys.image.set(os.path.join(folder, 'keys.dmg'))
        keys.passphrase.set(passphrase)
        keys.repeat.set(passphrase if repeat is None else repeat)
        end = keys.end

        def ending(status):
            end(status)
            self.root.quit()
        keys.end = ending
        keys.make_button.invoke()
        if keys.run is not None or not keys.events.empty():
            self.root.mainloop()
        return keys

    def test_signing_keys_from_the_window(self):
        secret = 'typed into the window 123'
        window = self.window(self.phone(), guiplan.Choices())
        self.assertEqual(str(window.keys_button.cget('text')), 'Signing keys ...')
        folder, window.keys_script = self.keys_stand_in('made')
        keys = self.keys_window(window, folder, secret)
        self.assertEqual([str(field.cget('show')) for field in keys.fields[:3]], ['*', '*', ''], 'both are masked')
        with open(os.path.join(folder, 'seen')) as seen:
            seen = json.load(seen)
        self.assertEqual(seen['given'], secret + '\n', 'on standard input')
        self.assertEqual(seen['words'], ['--image', os.path.join(folder, 'keys.dmg')])
        self.assertFalse([name for name, value in seen['env'].items() if secret in value])
        self.assertEqual(keys.result.get(), 'Done. Platform certificate SHA-256 (release.json carries it):\n' + 'cd' * 32)
        self.assertIn('platform_cert_sha256=', keys.said.get('1.0', 'end'))
        # the passphrase is nowhere afterwards: not in the fields, not in what either window shows
        self.assertEqual((keys.passphrase.get(), keys.repeat.get()), ('', ''))
        for text in (keys.said.get('1.0', 'end'), keys.result.get(), window.log.get('1.0', 'end'), window.result.get(),
                     '\n'.join(keys.lines)):
            self.assertNotIn(secret, text)
        self.assertEqual(window.log.get('1.0', 'end').strip(), '', 'nothing of it is in the log of the installer window')
        self.assertIsNone(window.run, 'no installer ran')
        # leaving the volume attached is an option of the script; and a second press opens no second window
        keys.leave_attached.set(True)
        window.keys_button.invoke()
        self.assertIs(window.keys, keys)
        keys.passphrase.set(secret)
        keys.repeat.set(secret)
        keys.make_button.invoke()
        self.root.mainloop()
        with open(os.path.join(folder, 'seen')) as seen:
            self.assertEqual(json.load(seen)['words'][-1], '--leave-attached')
        keys.close()
        self.assertIsNone(window.keys)

    def test_signing_keys_refused_in_the_window(self):
        secret = 'typed into the window 456'
        window = self.window(self.phone(), guiplan.Choices())
        folder, window.keys_script = self.keys_stand_in('refused', status=1)
        # the window's own checks: nothing is started
        keys = self.keys_window(window, folder, secret, repeat=secret + ' ')
        self.assertIsNone(keys.run)
        self.assertEqual(keys.result.get(), 'The two passphrases differ. For a new image, type the same one twice.')
        self.assertFalse(os.path.exists(os.path.join(folder, 'seen')))
        # the script's refusal is its last line; the passphrase is in none of them
        keys.repeat.set(secret)
        keys.make_button.invoke()
        self.root.mainloop()
        self.assertEqual(keys.result.get(), 'REFUSED: hdiutil could not attach the image (is the passphrase right?): no')
        self.assertNotIn(secret, keys.said.get('1.0', 'end') + keys.result.get())
        self.assertEqual(str(keys.make_button.state()), '()', 'it can be tried again')
        # an installer folder without the build script beside it (a release zip): no button
        window.keys_script = None
        other = self.gui.Window(self.gui.tkinter.Toplevel(self.root), guiplan.Choices(), self.phone().config,
                                os.path.join(W['work'], 'unzipped', 'installer'), engine=ENGINE)
        self.assertIsNone(other.keys_button)

    def test_the_window_fits_a_small_screen(self):
        window = self.window(self.phone(), guiplan.Choices(break_lock=True))
        self.root.update_idletasks()
        self.assertLessEqual(self.root.winfo_reqheight(), 700,
                             'an 800 pixel screen less a menu bar, a title bar and some room')
        # the remaining options are in a window of their own, and the button says how many are chosen
        self.assertEqual(self.root.tk.call('wm', 'state', window.more), 'withdrawn')
        self.assertEqual(str(window.more_button.cget('text')), 'More options (1 chosen) ...')
        window.more_button.invoke()
        self.assertNotEqual(self.root.tk.call('wm', 'state', window.more), 'withdrawn')
        window.break_lock.set(False)
        self.assertEqual(str(window.more_button.cget('text')), 'More options ...')
        window.skip_space.set(True)
        self.assertIn('--skip-check space', ' '.join(guiplan.command_words(window.choices(), guiplan.inspect(W['release']))))

    def test_yes_and_no_are_buttons(self):
        phone = self.phone('installed')
        before = phone.state()
        chosen, _found = choices()
        window = self.window(phone, chosen)
        window.start(False)
        status, asked = self.until_the_end(window)
        self.assertEqual((status, asked), (3, ['Yes or No']))
        self.assertIn('This run:  nothing to install', window.log.get('1.0', 'end'))
        self.assertSame(before, phone.state(), 'No')

    def test_check_from_the_window(self):
        phone = self.phone()
        before = phone.state()
        chosen, _found = choices()
        window = self.window(phone, chosen)
        window.start(True)
        status, asked = self.until_the_end(window)
        self.assertEqual((status, asked), (0, []))
        text = window.log.get('1.0', 'end')
        self.assertIn('bb2droid go --release', text)
        self.assertIn('Dry run: nothing was changed on the phone or the card, and nothing was started.', text)
        self.assertEqual(window.where.get(), 'Finished.')
        self.assertTrue(window.result.get().startswith('Finished.\nLog: '))
        self.assertSame(before, phone.state(), 'check from the window')

    def test_update_from_the_window(self):
        phone = self.phone('installed')
        chosen, _found = choices('release2')
        window = self.window(phone, chosen, events=(self.RESTARTED,))
        window.start(False)
        status, asked = self.until_the_end(window, answers=[UPDATE])
        self.assertEqual((status, asked), (0, [UPDATE]))
        self.assertIn('> ' + UPDATE, window.log.get('1.0', 'end'))
        self.assertEqual(base.card_differences(phone.root, W['release2']), [])

    def test_stop_here_in_the_window(self):
        phone = self.phone('installed')
        before = phone.state()
        chosen, _found = choices('release2', card='wipe-data')
        window = self.window(phone, chosen)
        window.start(False)
        status, asked = self.until_the_end(window)
        self.assertEqual((status, asked), (3, [ERASE]))
        self.assertEqual(window.result.get().split('\n')[0], 'Stopped. Nothing more was changed.')
        self.assertEqual(window.where.get(), 'Stopped at: What will happen')
        self.assertSame(before, phone.state(), 'Stop here')


if __name__ == '__main__':
    unittest.main(verbosity=2)
