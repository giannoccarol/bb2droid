# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""`bb2droid go`: from a phone that is plugged in, running BB10 and unlocked, to Android booting.

One command that needs no arguments in the common case. It runs the commands and phone-side steps
the installer already has, in the order docs/install.md gives them by hand, and adds waiting where
a person would otherwise have to look and run the next command:

  release    the folder or zip given with --release; without it the current folder, its folder
             `release`, the folder `release` beside the installer (an unzipped release zip), or the
             newest release folder in the current folder. Every file is checked against
             release.json, as `install` does. Nothing is downloaded.
  key        as `guided`: --ssh-key, the remembered path, or asked once.
  phone      waits until the phone answers and is unlocked, and says what to do meanwhile: after a
             start of BB10 the phone answers SSH only once it has been unlocked.
  plan       `install --dry-run`, quietly: whether this is a first installation or an update is
             read from the phone and the card, never from a file on the computer.
  summary    ONE screen: what is written, what is erased, what is kept, what happens after the
             installation, and how long it takes. --dry-run ends here.
  confirm    on that screen. Every phrase `install` asks for is still typed by the person, once:
             the phrase of a release that leaves the phone open on USB (a root shell there or the
             debug ramdisk, as release.json says; of a release that does not say, the dev
             flavour), and the card's phrase (`update card <N> MiB`, `erase card
             <N> MiB` or `erase android data <N> MiB`) under the same lines the card step shows.
             The card step then finds the phrase already typed and does not ask a second time. A
             phrase is taken as typed only for a question that asks for exactly that phrase; when
             the card turns out to need another one (or could not be read before the tools were
             on the phone), the card step asks as it always does. When no phrase is due, `yes`.
  install    `install`. A phone that locked itself before the app step is waited for.
  restart    when BB10 has not read the card again since it was written (its BB10 partition is
             not mounted): the person restarts and unlocks the phone, and this waits for it.
  rehearsal  while the chooser is in rehearsal mode (armed=0, as after every installation that
             placed new tools or a new boot bundle): the chooser's `go`, which then runs every step
             except the handoff and undoes it. Only a rehearsal that passed is followed by
  arm        armed=1, and
  start      the chooser's `go` again: the handoff. BB10 stops answering.
  android    waits for the USB serial port of Android's root shell and reports the time taken. A
             release without that shell (the standard flavour, and a dev release whose
             release.json says it has none) shows nothing on USB; there it only watches that BB10
             does not come back.

Nothing about the run is kept on the computer except its log: started again after a stop, it reads
the phone and goes on from what it finds (the installer's steps skip what is in place, a card that
BB10 has read again needs no restart, an armed chooser needs no rehearsal).

Fork: go takes the options of `install` and passes them on, the fork's among them. --storage sd
(the default, as for install) or emmc: with emmc Android goes to the internal storage (install.py),
nothing is written to the card, no phrase is asked (`yes`, under the lines that say what the emmc
step writes, erases and keeps) and no restart is waited for. A phone whose installation is on the
internal storage is refused without --storage emmc: go does not move an installation between the
card and the internal storage. --without-app: the chooser's dialog at boot is turned on by install
(the dialog step), and what go says names no app. The phone is reached the way the installer
reaches it, the Development Mode way in (login_user, root_helper) included.

Exit status: 0 Android is up (or the dry run ended), 3 stopped or refused, 4 a step failed.
"""
import argparse
import glob
import os
import shlex
import time

from . import VERSION, b2dlog, card as cardlib, guide, install, package, profile, release as releaselib, transport
from .transport import Refusal, StepFailed

STEP = install.STEP
# seconds between two looks, and how long a wait may last, per wait
POLL = {'phone': 5, 'unlock': 5, 'restart': 10, 'rehearsal': 10, 'handoff': 10, 'android': 5}
LIMIT = {'phone': 15 * 60, 'unlock': 15 * 60, 'restart': 20 * 60, 'rehearsal': 30 * 60, 'handoff': 30 * 60,
         'android': 15 * 60, 'watch': 10 * 60}
# Where the serial port of Android's root shell shows (macOS, Linux). Only the names are listed: no port is opened.
SERIAL_GLOBS = ('/dev/cu.usbmodem*', '/dev/ttyACM*')
LOST = 3            # looks in a row without an answer after which the phone counts as gone
STAGES = {
    'release': 'choosing and checking the release',
    'key': 'the SSH key',
    'phone': 'waiting for the phone',
    'plan': 'looking at the phone (read-only)',
    'confirm': 'the confirmation',
    'install': 'the installation',
    'restart': 'waiting for the restart of BB10',
    'rehearsal': 'the rehearsal',
    'arm': 'arming the boot chooser',
    'start': 'starting Android',
    'handoff': 'the handoff',
    'android': 'waiting for Android',
}


def pause(tag, seconds):
    """Wait between two looks at the phone. `tag` names the wait (the host tests replace this function)."""
    del tag
    time.sleep(seconds)


def clock():
    return time.monotonic()


def minutes(seconds):
    seconds = int(seconds)
    return '%d min %02d s' % (seconds // 60, seconds % 60)


def serial_ports():
    return set(name for pattern in SERIAL_GLOBS for name in glob.glob(pattern))


def _order(folder):
    """Newer releases sort higher: by the numbers of the release id, then by the time release.json was written."""
    flavours, _problem = package.release_flavours(folder)
    numbers = ()
    if flavours:
        identity = releaselib.Release(folder, flavours[0]).id
        numbers = tuple(int(part) for part in identity.split('-')[0].split('.'))
    return (numbers, os.path.getmtime(os.path.join(folder, 'release.json')))


def find_release(here, start):
    """The release to take when --release was not given. Returns (folder, how it was found, other folders seen).

    here: the installer folder. start: the current folder."""
    def described(folder):
        return os.path.isfile(os.path.join(folder, 'release.json'))
    for folder, how in ((start, 'the current folder'),
                        (os.path.join(start, package.RELEASE), 'the folder `release` in the current folder'),
                        (os.path.join(os.path.dirname(here), package.RELEASE),
                         'the folder `release` beside the installer')):
        if described(folder):
            return os.path.abspath(folder), how, []
    found = []
    for name in sorted(os.listdir(start)):
        for folder in (os.path.join(start, name), os.path.join(start, name, package.RELEASE)):
            if os.path.isdir(folder) and described(folder) and package.release_flavours(folder)[0]:
                found.append(os.path.abspath(folder))
    if not found:
        raise Refusal('release', 'No release found. Give one: --release FOLDER or --release ZIP. Without it, a '
                                 'release folder (one with release.json) is looked for as the current folder, its '
                                 'folder `release`, the folder `release` beside the installer, and the folders in '
                                 'the current folder. Nothing is downloaded.')
    newest = max(found, key=_order)
    return newest, 'the newest release folder in the current folder', [folder for folder in found if folder != newest]


class Quiet:
    """Takes what the dry run says; the summary is made from what it found, not from its lines."""

    def __init__(self, ui):
        self.ui = ui
        self.lines = []

    def say(self, text):
        self.lines.append(text)
        if text.endswith(' ...'):       # what takes time on a phone (reading the card back) is said as it starts
            self.ui.say('  ' + text.strip())

    def ask(self):
        return ''


class Typed:
    """The installer's questions, answered with what the person typed on the summary screen.

    confirm() of card.py says the phrase it wants and reads a line. A phrase the person typed on the summary screen,
    under the same facts, answers a question that asks for exactly that phrase. Any other question is passed on to
    the person."""

    def __init__(self, ui):
        self.ui = ui
        self.phrases = set()
        self.asked = None

    def say(self, text):
        self.asked = text[len(cardlib.PROMPT):] if text.startswith(cardlib.PROMPT) else None
        self.ui.say(text)

    def ask(self):
        if self.asked is not None and self.asked in self.phrases:
            self.ui.say('> (typed on the summary screen: %s)' % self.asked)
            return self.asked
        return self.ui.ask()


def run(options, config_dir, here, ui, words):
    return Go(options, config_dir, here, ui, words).run()


class Go:
    def __init__(self, options, config_dir, here, ui, words):
        self.options = options
        self.config_dir = config_dir
        self.here = here                # the installer folder
        self.ui = ui
        self.words = words              # the arguments of this run, for the line that says how to run it again
        self.cache = os.path.join(config_dir, 'cache')
        self.log = b2dlog.Log(None, 'go')
        self.stage = 'release'
        self.phone = None
        self.handed = False             # the chooser was asked for the handoff and BB10 stopped answering
        self.typed = Typed(ui)
        self.began = clock()
        self.storage = getattr(options, 'storage', 'sd') or 'sd'        # fork: sd (the card) or emmc
        self.without_app = bool(getattr(options, 'without_app', False))  # fork: no Boot Chooser app

    # ---- saying ----
    def say(self, *lines):
        for line in lines:
            self.ui.say(line)

    def heading(self, text):
        self.say('', '== ' + text, '')

    def way_back(self):
        """How to leave Android again. Fork: on the internal storage Android asks BB10 to turn the phone off."""
        lines = ['Back to BB10: restart Android from its power menu, or hold the power key for about 15 seconds.']
        if self.storage == 'emmc':
            lines += ['Power off in Android turns the phone off by way of BB10, which takes about 4 minutes. With a',
                      'cable plugged in BB10 stays on and turns the phone off when you unplug it.']
        return lines

    def enter(self, stage):
        self.stage = stage

    def again(self):
        return ' '.join(shlex.quote(word) for word in [os.path.join(self.here, 'bb2droid')] + list(self.words))

    # ---- the run, and what is said when it stops ----
    def run(self):
        status, why = 0, None
        try:
            status = self.steps()
            if status != 0:
                why = 'not-confirmed'
        except Refusal as problem:
            status, why = 3, problem.why
            self.stopped('REFUSED', problem)
        except StepFailed as problem:
            status, why = 4, problem.why
            self.stopped('FAILED', problem)
        except KeyboardInterrupt:
            status, why = 3, 'interrupted'
            self.stopped('INTERRUPTED', 'Stopped from the keyboard.')
        if why is None:
            self.log.record('end', result='ok')
        else:
            self.log.record('end', result='refused' if status == 3 else 'failed', why=why)
        if self.log.path:
            self.say('Log: %s' % self.log.path)
        self.log.close()
        return status

    def stopped(self, word, problem):
        self.heading('Stopped at: %s' % STAGES[self.stage])
        self.say('%s: %s' % (word, problem), '')
        if self.handed:
            self.say('BB10 has stopped and the phone was handed to Linux. If Android does not show on its screen, hold',
                     'the power key for about 15 seconds: the phone resets and starts BB10. From a running Android,',
                     'restarting it from its power menu brings BB10 back.')
        elif self.stage in ('release', 'key', 'phone', 'plan', 'confirm'):
            self.say('Nothing was changed on the phone or the card. The phone is still in BB10.')
        elif self.stage == 'install':
            self.say('The phone is still in BB10. What the installation did so far is recorded on the phone and kept.')
        else:
            self.say('The phone is still in BB10 (if it shows nothing, hold the power key for about 15 seconds: it',
                     'resets and starts BB10). The installation is complete and kept.')
        self.say('To go on, run the same command again. It reads the phone and continues from what it finds:',
                 '    ' + self.again())
        if self.stage not in ('release', 'key', 'phone', 'plan', 'confirm'):
            self.say('What the boot chooser logged on the phone: %s logs --collect'
                     % shlex.quote(os.path.join(self.here, 'bb2droid')))

    def steps(self):
        options = self.options
        self.heading('bb2droid')
        self.enter('release')
        self.choose_release()
        self.enter('key')
        self.heading('Your SSH key')
        if not self.guide.key():
            return 3
        self.log = b2dlog.Log(os.path.join(self.config_dir, 'logs'), 'go')
        self.log.record('run', command='go', version=VERSION, dry=int(options.dry_run), flavour=self.flavour,
                        storage=self.storage)
        self.log.record('release', result='ok', release=self.release.id, flavour=self.flavour, assets=self.assets)
        self.enter('phone')
        self.heading('The phone')
        self.wait_phone('phone')
        self.enter('plan')
        self.say('Looking at the phone and %s (read-only) ...'
                 % ('the internal storage' if self.storage == 'emmc' else 'the card'))
        self.check_storage()
        self.look()
        self.enter('confirm')
        self.summary()
        if options.dry_run:
            self.say('', 'Dry run: nothing was changed on the phone or the card, and nothing was started.')
            return 0
        if not self.confirm():
            self.say('', 'Stopped. Nothing was changed.')
            return 3
        self.enter('install')
        self.install()
        self.enter('restart')
        self.restart()
        self.enter('rehearsal')
        self.rehearse()
        self.enter('start')
        self.start()
        self.enter('android')
        return self.android()

    # ---- release ----
    def choose_release(self):
        options = self.options
        if options.release:
            self.say('Release: %s (given with --release)' % options.release)
        else:
            options.release, how, others = find_release(self.here, os.getcwd())
            self.say('Release: %s' % options.release, '(found as %s; --release names another)' % how)
            for folder in others:
                self.say('  not taken, older: %s' % folder)
        self.guide = guide.Guide(options, self.config_dir, self.here, self.ui)
        self.guide.choose_release()
        self.release, self.flavour, self.folder = self.guide.release, self.guide.flavour, self.guide.folder
        self.say('Checking the release files ...')
        self.assets = self.release.verify(self.ui.say)
        self.say('Release %s (%s flavour): %d files are the ones release.json describes.'
                 % (self.release.id, self.flavour, self.assets))

    # ---- the phone ----
    def phone_state(self):
        """no-usb, no-answer, locked, unlocked or unknown (it answers; its lock cannot be read)."""
        try:
            argv, _kind = transport.ssh_command(self.config_dir, self.options.ssh_key)
        except Refusal as problem:
            if problem.why != 'usb':
                raise
            return 'no-usb'
        self.phone = transport.Phone(argv, self.log, self.here, self.options.show_phone_output,
                                     transport.root_helper(self.config_dir))
        try:
            records = self.phone.script(STEP, 'phone-lock')
        except StepFailed as problem:
            if problem.why != 'transport':
                raise
            return 'no-answer'
        return (records.first('phone-lock') or {}).get('state', 'unknown')

    def wait_phone(self, tag, ready=None, waiting=None):
        """Look until the phone answers, is unlocked and, when given, ready() holds. What to do is said once per
        state, not at every look."""
        help_text = {
            'no-usb': ('This computer has no address on the phone\'s USB network yet.',
                       '- Connect the phone with a USB cable that carries data, and let BB10 start.',
                       '- macOS: accept "Allow accessory to connect"; the terminal program needs the "Local Network"',
                       '  permission; try another USB port.'),
            'no-answer': ('The phone is connected but does not answer yet. After a start of BB10 it answers only once',
                          'it has been unlocked.',
                          '- Unlock the phone now.',
                          '- Without an autostart hook, also open BlackBerry World once: that starts the root boot',
                          '  chain (about three minutes after the phone was switched on).'),
            'locked': ('The phone answers, but it is locked.',
                       '- Unlock it now and keep it unlocked, with its screen on.'),
        }
        said = None
        looks = LIMIT[tag] // POLL[tag]
        for look in range(looks + 1):
            state = self.phone_state()
            if state in ('unlocked', 'unknown'):
                if ready is None or ready():
                    if said is not None:
                        self.say('The phone answers.')
                    self.log.record('step', name='phone', result='ok')
                    return
                state = 'not-ready'
            if state != said:
                if state == 'not-ready':
                    self.say(*(waiting or ()))
                else:
                    self.say(*help_text[state])
                self.say('Waiting (up to %d minutes; it goes on by itself; Ctrl-C stops) ...' % (LIMIT[tag] // 60))
                said = state
            if look < looks:
                pause(tag, POLL[tag])
        raise Refusal('no-phone', 'The phone did not %s within %d minutes.'
                      % ('get ready' if said == 'not-ready' else 'answer unlocked', LIMIT[tag] // 60))

    def chooser_state(self):
        return self.phone.must(STEP, 'chooser-state').first('chooser-state') or {}

    def check_storage(self):
        """Fork: refuse to put Android on the card of a phone whose installation is on the internal storage (the
        chooser's setting storage=emmc, or a record of the image files in the manifest). install would write the card
        and place the card's boot bundle while the chooser stays on the internal storage."""
        if self.storage == 'emmc':
            return
        setting = (self.phone.must(STEP, 'storage-state').first('storage') or {}).get('storage', 'sd')
        record = (self.phone.must(STEP, 'emmc-state').first('emmc-manifest') or {}).get('state', 'none')
        if setting == 'emmc' or record != 'none':
            raise Refusal('other-storage', 'bb2droid is installed on the internal storage of this phone. Run the same '
                                           'command with --storage emmc. go does not move an installation to the '
                                           'card: `bb2droid uninstall` first.')

    def app_text(self, with_app, without_app):
        """What to say about the Boot Chooser app, or in its place when --without-app left it out."""
        return without_app if self.without_app else with_app

    # ---- the plan ----
    def copy_options(self, **changes):
        values = dict(vars(self.options))
        values.update(changes)
        return argparse.Namespace(**values)

    def look(self, again=False):
        quiet = Quiet(self.ui)
        self.dry = install.Installer(self.phone, self.log, quiet, self.release, self.copy_options(dry_run=True),
                                     self.cache)
        try:
            self.dry.run()
        except (Refusal, StepFailed) as problem:
            if problem.why != 'flow' or again:
                for line in quiet.lines:
                    if not line.endswith(' ...'):       # those were said as they came
                        self.say(line)
                raise
            # the installer refuses while the chooser runs a flow; right after a start of BB10 that is its boot flow
            self.ready_to_start()
            return self.look(again=True)
        self.acted = list(self.dry.acted)
        self.mstate = self.dry.answers['probe-addon']['mstate']
        self.before = self.chooser_state() if self.mstate == 'installed' else {}

    def kind(self):
        if not self.acted:
            return 'nothing to install'
        if self.mstate == 'installed' and self.storage == 'emmc' and set(self.acted) <= {'emmc-map', 'bundle'}:
            # a dry run cannot read the map of the image files (the phone writes it), so these two always would act
            return 'nothing to install, as far as a dry run can tell (the map of the image files is checked again)'
        if self.mstate == 'installed':
            return 'UPDATE'
        if self.mstate == 'installing':
            return 'INSTALLATION, continued (an earlier run was interrupted)'
        return 'FIRST INSTALLATION on this phone'

    def phrases(self):
        """The phrases to type on the summary screen: [(lines shown above it, phrase)]."""
        wanted = []
        if self.release.open_on_usb() and self.acted:
            wanted.append((install.access_lines(self.flavour, self.release.boot), install.DEV_PHRASE))
        if 'card' in self.acted and self.dry.card_phrase:
            wanted.append((self.dry.card_lines, self.dry.card_phrase))
        return wanted

    def summary(self):
        dry, acted = self.dry, self.acted
        self.heading('What will happen')
        self.say('Release:   %s (%s flavour)' % (self.release.id, self.flavour),
                 '           from %s' % self.folder,
                 'This run:  %s' % self.kind())
        if acted:
            self.say('           steps of the installer that will act: %s' % ', '.join(acted))
        self.say('')
        if self.storage == 'emmc':
            if 'emmc' in acted and dry.emmc_lines:
                self.say(*dry.emmc_lines)
                self.say('The image files are written through the phone and each run is read back; then every sector',
                         'of system, vendor, firmware and marker is read back once more to prove the map. Keep the',
                         'phone connected.')
            else:
                self.say('The internal storage: Android\'s image files are in place. Android\'s user data is kept.',
                         'The microSD card is not touched.')
        elif 'card' in acted and dry.card_phrase:
            self.say(*dry.card_lines)
            self.say('Writing the card goes through the phone, at about 1 MiB a second: an update took 13 to 19',
                     'minutes on the one phone it was measured on. Keep the phone connected.')
        elif 'card' in acted:
            self.say('The microSD card in the phone cannot be read before the installer\'s tools are on the phone. The',
                     'installer will stop before it writes the card, show what is on it, and ask for one of:',
                     '    erase card <size> MiB    a card without the bb2droid layout: THE WHOLE CARD is erased, the',
                     '                             files BB10 keeps on it included',
                     '    update card <size> MiB   a card that has the layout: system and vendor are replaced, the',
                     '                             BB10 partition and the Android user data are kept',
                     'Anything else typed there ends the run with the card untouched.')
        else:
            self.say('The microSD card: nothing is written to its partitions. Everything on it is kept.')
        area = ('the file firmware.img' if self.storage == 'emmc'
                else 'the card\'s firmware area (outside every partition)')
        if 'gpu-drv' in acted:
            self.say('The Adreno GPU driver (%d files), which no release carries, is fetched to this computer from the'
                     % len(profile.GPU_DRIVER),
                     'source the build uses (github.com/AdrianDC/proprietary_vendor_sony) and checked against the',
                     'installer\'s SHA-256 values before the phone is changed; it goes into %s.' % area)
        if 'wifi-bt' in acted:
            self.say('BB10\'s own Wi-Fi, Bluetooth and GPU files are copied on the phone into %s, and with them' % area,
                     'the boot chooser\'s marker key. They do not pass through this computer.')
        if set(acted) - {'card', 'wifi-bt', 'gpu-drv', 'emmc', 'emmc-map'}:
            self.say(*self.app_text(
                ('On the phone: the boot chooser, its tools, the boot bundle and the Boot Chooser app, under',
                 '/var/addons/bb2droid and as a BB10 app; `bb2droid uninstall` removes them.'),
                ('On the phone: the boot chooser, its tools and the boot bundle, under /var/addons/bb2droid;',
                 '`bb2droid uninstall` removes them. The Boot Chooser app is left out (--without-app): the',
                 'chooser\'s dialog at every start of BB10 is turned on instead.')))
        self.say('Never touched: BB10 itself, the phone\'s boot areas, its OS partitions and the modem calibration',
                 'data.')
        for note in dry.radio_notes(False) + dry.gpu_notes(False) + dry.notes:
            self.say('- ' + note)
        self.say('')
        access = install.access_lines(self.flavour, self.release.boot)
        if access:
            self.say(*access)
            self.say('')
        self.say('Then, without another question:')
        number = 1
        if self.storage != 'emmc' and ('card' in acted or 'wifi-bt' in acted):
            self.say('%d. You restart the phone and unlock it (BB10 has to read the card again; if BB10 offers'
                     % number,
                     '   to format the card, decline). This waits for the phone and goes on by itself.')
            number += 1
        # new tools, or (fork) new image files on the internal storage and with them a new map in the boot bundle,
        # put the chooser back to rehearsal mode
        if self.before.get('armed') != '1' or 'tools' in acted or 'emmc' in acted or self.mstate != 'installed':
            self.say('%d. A rehearsal: the boot chooser runs every step of a start except the handoff and undoes them.'
                     % number,
                     '   It waits for the stock software to service the TrustZone watchdog, up to about 8 minutes.',
                     '%d. Only if the rehearsal passed: the boot chooser is armed (armed=1).' % (number + 1))
            number += 2
        self.say('%d. Android is started: BB10 STOPS (without a clean shutdown, as with every start of Android) and'
                 % number,
                 '   the phone is handed to Linux. Up to about 8 minutes until the handoff, then up to about 7 until',
                 '   Android shows %s.' % ('on USB' if self.release.usb_root_shell() else 'on the phone\'s screen'),
                 *['   ' + line for line in self.way_back()])

    def confirm(self):
        wanted = self.phrases()
        self.say('')
        if not wanted and self.storage == 'emmc' and 'emmc' in self.acted and self.dry.emmc_erases:
            self.say('To continue, type yes and press Return; anything else stops here.')
            answer = self.guide.ask()
            return answer is not None and answer.strip().lower() == 'yes'
        if not wanted:
            self.say('Nothing is erased. To continue, type yes and press Return; anything else stops here.')
            answer = self.guide.ask()
            return answer is not None and answer.strip().lower() == 'yes'
        self.say('This is the only confirmation. Type %s exactly as shown; anything else stops here with nothing'
                 % ('the phrase' if len(wanted) == 1 else 'each phrase'),
                 'changed.')
        for lines, phrase in wanted:
            self.say('')
            self.say(*lines)
            self.say(cardlib.PROMPT + phrase)
            if self.guide.ask() != phrase:
                return False
            self.typed.phrases.add(phrase)
        return True

    # ---- install ----
    def install(self):
        if not self.acted:
            self.say('', 'Release %s (%s) is installed and unchanged: nothing to install.'
                     % (self.release.id, self.flavour))
            self.log.record('step', name='install', result='skip')
            return
        for _attempt in range(5):
            self.heading('Installing')
            installer = install.Installer(self.phone, self.log, self.typed, self.release, self.copy_options(),
                                          self.cache)
            installer.followed = True
            try:
                installer.run()
                self.log.record('step', name='install', result='done')
                return
            except Refusal as problem:
                if problem.why != 'phone-locked':
                    raise
            self.heading('Unlock the phone')
            self.say('The phone locked itself, so the installer stopped before the Boot Chooser app (BB10\'s app',
                     'installer does nothing while the phone is locked). Everything before it is done and kept.')
            self.wait_phone('unlock')
        raise Refusal('phone-locked', install.LOCKED)

    # ---- restart ----
    def card_mounted(self):
        return (self.phone.must(cardlib.CARD_SCRIPT, 'info').first('card') or {}).get('mounted') == '1'

    def restart(self):
        # the internal storage: the card is not written, so BB10 has nothing to read again (fork)
        if self.storage == 'emmc' or 'restart' in self.options.skip_check or self.card_mounted():
            self.log.record('step', name='restart', result='skip')
            return
        boot = self.chooser_state().get('boot')
        self.heading('Restart the phone now')
        self.say('The card was written with its BB10 partition unmounted, and BB10 has to read the card again before',
                 'Android starts.',
                 '1. Restart the phone: hold the power key and choose Restart.',
                 '2. If BB10 offers to format the card, DECLINE.',
                 '3. When BB10 is back, unlock the phone. Without an autostart hook, also open BlackBerry World once.',
                 *self.app_text((), ('4. The boot chooser then shows its dialog (the Boot Chooser app is left out):',
                                     '   choose BB10 there, or let its countdown end on BB10.')),
                 'This waits for the phone and goes on by itself.')

        def ready():
            return self.card_mounted() or self.chooser_state().get('boot') != boot
        try:
            self.wait_phone('restart', ready, ('Waiting for the restart ...',))
        except Refusal as problem:
            raise Refusal('restart', '%s BB10 still has not read the card again (its BB10 partition is not mounted). '
                                     'If the phone was restarted since the card was written and this is said anyway, '
                                     'add --skip-check restart.' % problem)
        self.log.record('step', name='restart', result='done')

    # ---- rehearsal, arm, start ----
    def follow(self, tag, text, before=None):
        """Look at the chooser until its flow has ended. Returns its state then, or None when the phone stopped
        answering (LOST looks in a row). before: the chooser's state when the flow was started; once the chooser
        has recorded a result that is not the handoff, it only holds its notice on the phone's screen (up to five
        minutes), and that is said."""
        lost, began, told = 0, clock(), False
        looks = LIMIT[tag] // POLL[tag]
        for look in range(looks + 1):
            try:
                state = self.chooser_state()
                lost = 0
                if state.get('flow') != '1':
                    return state
                if before and not told and state.get('seq') != before.get('seq') and state.get('last') != 'launch':
                    told = True
                    self.say('  The boot chooser has ended and shows a notice on the phone: tap its button, or wait '
                             '(it closes by itself within five minutes).')
            except StepFailed as problem:
                if problem.why != 'transport':
                    raise
                lost += 1
                if lost >= LOST:
                    return None
            if look and look % 6 == 0:
                self.say('  %s: %s so far' % (text, minutes(clock() - began)))
            if look < looks:
                pause(tag, POLL[tag])
        raise StepFailed(tag if tag == 'rehearsal' else 'start',
                         'The boot chooser was still at it after %d minutes.' % (LIMIT[tag] // 60))

    def ready_to_start(self):
        state = self.chooser_state()
        if state.get('serve') == 'off':
            raise Refusal('chooser-off', 'The boot chooser is turned off on this phone (somebody ran its `disable`), '
                                         'and this command does not turn it on. As root on the phone: sh '
                                         '/var/addons/bb2droid/data/boot-chooser.sh enable ; then restart the phone.')
        if state.get('flow') == '1':
            # After a start of BB10 the chooser's own boot flow runs for a while: its settle pause, and with
            # boot_dialog=1 (not the default) the wait for the unlock and its dialog; a start or a rehearsal asked
            # for on the phone looks the same from here.
            self.say('', 'The boot chooser is busy on the phone: its flow after the start of BB10, or a start or a',
                     'rehearsal asked for on the phone. If its dialog is open (it is shown only when the chooser at',
                     'boot is turned on), choose BB10 there. Waiting for it to end ...')
            state = self.follow('rehearsal', 'the boot chooser is busy')
            if state is None:
                raise StepFailed('no-phone', 'The phone stopped answering while the boot chooser was busy.')
        return state

    def rehearse(self):
        state = self.ready_to_start()
        if state.get('armed') == '1':
            self.say('', 'The boot chooser is armed: this release\'s tools and boot bundle have passed a rehearsal on '
                     'this phone.')
            self.log.record('step', name='rehearsal', result='skip')
            return
        self.heading('Rehearsal')
        self.say('The boot chooser is in rehearsal mode (armed=0). It now runs every step of a start except the',
                 'handoff and undoes them; BB10 stays on. Keep the phone unlocked with its screen on. The wait for the',
                 'TrustZone watchdog takes up to about 8 minutes and is not a hang.')
        began = clock()
        self.phone.must(STEP, 'chooser-go')
        end = self.follow('rehearsal', 'rehearsal', state)
        if end is None:
            raise StepFailed('rehearsal', 'The phone stopped answering during the rehearsal. The chooser was not '
                                          'armed.')
        if end.get('last') != 'rehearsal-ok' or end.get('seq') == state.get('seq'):
            raise StepFailed('rehearsal', 'The rehearsal did not pass, so the boot chooser was NOT armed and Android '
                                          'was not started. %s' % self.app_text(
                                              'The Boot Chooser app on the phone shows the step that failed and what '
                                              'to do.', 'The boot chooser\'s log says which step failed.'))
        self.log.record('step', name='rehearsal', result='done', seconds=int(clock() - began))
        self.say('The rehearsal passed (%s).' % minutes(clock() - began))
        self.enter('arm')
        self.phone.must(STEP, 'arm')
        self.log.record('step', name='arm', result='done')
        self.say('The boot chooser is armed (armed=1).')

    def start(self):
        state = self.ready_to_start()
        if state.get('armed') != '1':
            raise StepFailed('armed', 'The boot chooser is not armed.')
        self.heading('Starting Android')
        self.say('BB10 stops at the handoff: up to about 8 minutes from now. Keep the phone connected, unlocked and',
                 'with its screen on. %s' % self.app_text(
                     'In the Boot Chooser app on the phone, Cancel stops the start.',
                     'As root on the phone, boot-chooser.sh cancel stops the start.'))
        self.ports = serial_ports()
        self.started = clock()
        self.phone.must(STEP, 'chooser-go')
        self.enter('handoff')
        end = self.follow('handoff', 'waiting for the handoff', state)
        if end is not None:
            raise StepFailed('start', 'The boot chooser ended the start before the handoff, and BB10 is still '
                                      'running. %s' % self.app_text(
                                          'The Boot Chooser app on the phone shows the step that stopped it and what '
                                          'to do.', 'The boot chooser\'s log says which step stopped it.'))
        self.handed = True
        self.gone = clock()
        self.log.record('step', name='handoff', result='done', seconds=int(self.gone - self.started))
        self.say('BB10 stopped answering after %s: the phone was handed over.' % minutes(self.gone - self.started))

    # ---- Android ----
    def bb10_back(self):
        """Does the computer have its address on BB10's USB network again (None: not known with BB2DROID_SSH)."""
        if os.environ.get('BB2DROID_SSH'):
            return None
        config = transport.read_config(self.config_dir)
        return transport.usb_network(config.get('host_address', profile.HOST_ADDRESS))

    def android(self):
        # Only a release with the root shell on the USB port shows a serial port; a dev release can be without it.
        serial = self.release.usb_root_shell()
        tag = 'android' if serial else 'watch'
        self.heading('Waiting for Android')
        if serial:
            self.say('Waiting for the USB serial port of Android\'s root shell (up to %d minutes) ...'
                     % (LIMIT[tag] // 60))
        else:
            self.say('This release has no root shell on the USB port, so this computer cannot see Android start. It',
                     'watches for %d minutes that BB10 does not come back. Look at the phone\'s screen.'
                     % (LIMIT[tag] // 60))
        away, back = False, 0
        looks = LIMIT[tag] // POLL['android']
        for look in range(looks + 1):
            new = sorted(serial_ports() - self.ports)
            if new:
                now = clock()
                self.log.record('step', name='android', result='ok', seconds=int(now - self.started))
                self.heading('Android is up')
                self.say('Its USB serial port appeared %s after the start was asked for (%s after BB10 stopped).'
                         % (minutes(now - self.started), minutes(now - self.gone)),
                         'Port: %s' % new[0],
                         'The first screens can take a few minutes more; a first start formats the user data and ends',
                         'in the setup wizard.',
                         *self.way_back())
                return 0
            present = self.bb10_back()
            if present is False:
                away, back = True, 0
            elif present and away:
                back += 1
                if back >= LOST:
                    self.handed = False
                    raise StepFailed('no-android', 'BB10\'s USB network is back: the phone reset and started BB10 '
                                                   'again, so the handoff or the start of Android failed. Unlock the '
                                                   'phone; %s' % self.app_text(
                                                       'the Boot Chooser app says what it recorded.',
                                                       'the boot chooser\'s log says what it recorded.'))
            if look < looks:
                pause('android', POLL['android'])
        if serial:
            raise StepFailed('no-android', 'No USB serial port of Android appeared within %d minutes of the handoff, '
                                           'and BB10 did not come back either. Look at the phone\'s screen.'
                             % (LIMIT[tag] // 60))
        self.log.record('step', name='android', result='ok', seconds=int(clock() - self.started))
        self.heading('Android was started')
        self.say('The handoff was %s ago and BB10 has not come back. This release has no root shell on the USB port, so'
                 % minutes(clock() - self.gone),
                 'nothing shows here: look at the phone\'s screen. A first start formats the user data and ends in the',
                 'setup wizard.',
                 *self.way_back())
        return 0
