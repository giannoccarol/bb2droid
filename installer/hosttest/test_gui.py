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
import os
import queue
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
from lib import card as cardlib, cli, guiplan, guirun, install  # noqa: E402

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

    def test_the_internal_storage_cannot_be_chosen(self):
        self.assertEqual([name for name, _label, reason in guiplan.TARGETS if reason is None], ['sdcard'])
        chosen, found = choices(target='emmc')
        said = guiplan.problems(chosen, found, W['work'])
        self.assertEqual(len(said), 1, said)
        self.assertIn('Not available: Android runs from the microSD card only.', said[0])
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
                               'import sys; sys.path.insert(0, sys.argv[1]); from lib import guiplan, guirun; '
                               'sys.exit(1 if [name for name in sys.modules if "tkinter" in name] else 0)', INSTALLER])
        self.assertEqual(done.returncode, 0)
        for name in ('guiplan.py', 'guirun.py'):
            with open(os.path.join(INSTALLER, 'lib', name)) as source:
                self.assertNotRegex(source.read(), r'(?m)^\s*(import|from)\s+tkinter', name)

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
        with unittest.mock.patch.object(self.gui.messagebox, 'showerror') as shown:
            window.start(False)
        self.assertIsNone(window.run, 'nothing was started')
        self.assertIn('Not available: Android runs from the microSD card only.', shown.call_args[0][1])
        self.assertEqual(phone.calls(), [])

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
