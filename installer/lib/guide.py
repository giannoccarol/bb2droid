# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""`bb2droid guided`: the installation as the macOS launcher of a release zip runs it.

It adds explanations and questions around the commands of the installer and changes none of
them. In order:

  1. the release: a zip is checked and unpacked (package.py); in an unzipped release zip the
     installer's own files are compared with SHA256SUMS. The flavour is the release's only one
     unless --flavour says otherwise.
  2. the key: the path of the user's SSH key is asked once and written as ssh_key= into the file
     `config` of the configuration folder (mode 600). The key file is never opened; it only has
     to exist. A path remembered there is used without asking.
  3. the phone: `status`, then `install --dry-run`. A refusal is explained by the installer;
     the user fixes the cause and presses Return to look again.
  4. the plan: the phrases the run will ask to be typed (the card's exact phrase when the dry run
     could read the card), how long the card takes, and that the app step needs the phone
     unlocked with its screen on. Nothing is changed until the user types yes.
  5. `install`. When it stops before the app because the phone is locked, the user unlocks it and
     presses Return, and `install` runs again; it continues with the app.
  6. what to do next: restart BB10 when the card was written, rehearse and arm, how to go back to
     BB10 and how to uninstall.

Exit status as for install: 0 done (or nothing to do), 3 stopped or refused, 4 a step failed.
"""
import os
import re
import shlex
import sys
import textwrap

from . import cli, package, release as releaselib, transport
from .transport import Refusal

ARM = 'sh /var/addons/bb2droid/data/boot-chooser.sh set armed 1'
ATTEMPTS = 20


def clean_path(text):
    """A path as typed, pasted or dropped into a terminal window: blanks around it, quotes around it, and the
    backslashes a terminal puts before blanks and other special characters are taken away."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '\'"':
        return text[1:-1]
    return re.sub(r'\\(.)', r'\1', text)


def remember_key(config_dir, path):
    """Write ssh_key=<path> into the file `config`, keeping its other lines. Mode 600, folder 700."""
    os.makedirs(config_dir, mode=0o700, exist_ok=True)
    config_path = os.path.join(config_dir, 'config')
    lines = []
    if os.path.exists(config_path):
        with open(config_path, encoding='utf-8') as old:
            lines = [line.rstrip('\n') for line in old if line.split('=', 1)[0].strip() != 'ssh_key']
    lines.append('ssh_key=' + path)
    part = config_path + '.part'
    if os.path.lexists(part):
        os.unlink(part)
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as new:
        new.write('\n'.join(lines) + '\n')
    os.replace(part, config_path)
    return config_path


def run(options, config_dir, here, ui):
    try:
        # Fork: the guided installation knows the microSD card only (its questions and its last words are about
        # the card). The internal storage is installed with `go --storage emmc`, `install --storage emmc` or the
        # desktop installer.
        if getattr(options, 'storage', 'sd') != 'sd' or getattr(options, 'userdata_gib', None) is not None:
            raise Refusal('usage', 'guided installs on the microSD card only; for the internal storage use '
                          '`bb2droid go --storage emmc`, `bb2droid install --storage emmc` or the desktop installer '
                          '(docs/emmc-install-guide.md)')
        return Guide(options, config_dir, here, ui).run()
    except Refusal as problem:
        ui.say('')
        ui.say('REFUSED: %s' % problem)
        return 3


class Guide:
    def __init__(self, options, config_dir, here, ui):
        self.options = options
        self.config_dir = config_dir
        self.here = here            # the installer folder
        self.ui = ui

    def say(self, *lines):
        for line in lines:
            self.ui.say(line)

    def heading(self, text):
        self.say('', '== ' + text, '')

    def ask(self):
        """One line from the user, or None when the input has ended."""
        sys.stdout.write('> ')
        sys.stdout.flush()
        line = sys.stdin.readline()
        return None if not line else line.rstrip('\r\n')

    def extra(self):
        """The options of the guided command that install and status take as they are."""
        options, words = self.options, []
        if options.ssh_key:
            words += ['--ssh-key', options.ssh_key]
        for name in options.skip_check:
            words += ['--skip-check', name]
        for flag, word in ((options.show_phone_output, '--show-phone-output'), (options.break_lock, '--break-lock')):
            if flag:
                words.append(word)
        return words

    def install_words(self):
        options, words = self.options, ['install', '--release', self.folder, '--flavour', self.flavour]
        for flag, word in ((options.with_autostart, '--with-autostart'), (options.wipe_data, '--wipe-data'),
                           (options.wipe_android_data, '--wipe-android-data'),
                           (getattr(options, 'without_gpu_driver', False), '--without-gpu-driver')):
            if flag:
                words.append(word)
        if getattr(options, 'gpu_driver', None):
            words += ['--gpu-driver', options.gpu_driver]
        return words + self.extra()

    # ---- 1. the release ----
    def choose_release(self):
        path = self.options.release
        if os.path.isfile(path):
            self.folder = package.unpack(path, os.path.join(self.config_dir, 'cache'), self.ui.say)
        else:
            self.folder = os.path.abspath(path)
            if os.path.basename(self.folder) == package.RELEASE:
                package.check_folder(os.path.dirname(self.folder), self.ui.say)
        flavours, problem = package.release_flavours(self.folder)
        if self.options.flavour:
            self.flavour = self.options.flavour
        elif len(flavours) == 1 or 'standard' in flavours:
            self.flavour = flavours[0]
        else:
            raise problem
        self.release = releaselib.Release(self.folder, self.flavour)

    # ---- 2. the key ----
    def key(self):
        config_path = os.path.join(self.config_dir, 'config')
        if self.options.ssh_key:
            self.say('SSH key: %s (given with --ssh-key)' % self.options.ssh_key)
            return True
        known = transport.read_config(self.config_dir).get('ssh_key')
        if known and os.path.isfile(os.path.expanduser(known)):
            self.say('SSH key: %s' % known,
                     '(remembered in %s; change that line to use another key)' % config_path)
            return True
        if known:
            self.say('The SSH key remembered in %s is not there any more: %s' % (config_path, known))
        self.say('The installer reaches the phone with SSH, as root, with the key you put on the phone when you',
                 'rooted it. Give the path of that private key: type it, or drag the key file into this window,',
                 'then press Return. The path is remembered in %s.' % config_path,
                 'The installer never opens the key file; it only passes its path to ssh.')
        for _attempt in range(3):
            answer = self.ask()
            if answer is None or not answer.strip():
                self.say('No key given. Nothing was changed.')
                return False
            path = os.path.abspath(os.path.expanduser(clean_path(answer)))
            if path.endswith('.pub'):
                self.say('That is the public key (.pub). Give the private key: the same path without .pub.')
            elif not os.path.isfile(path):
                self.say('There is no file at %s. Try again, or press Return to stop.' % path)
            else:
                self.say('Remembered: ssh_key=%s in %s' % (path, remember_key(self.config_dir, path)))
                return True
        self.say('No usable key path given. Nothing was changed.')
        return False

    # ---- 3. the phone ----
    def look(self):
        """status, then a dry run, until both pass or the user stops. Returns the dry run's outcome or None."""
        for _attempt in range(ATTEMPTS):
            self.heading('The phone (read-only)')
            if cli.main(['status'] + self.extra(), ui=self.ui) == 0:
                self.heading('What the installation would do (dry run: nothing is changed)')
                dry = {}
                if cli.main(self.install_words() + ['--dry-run'], ui=self.ui, outcome=dry) == 0:
                    return dry
            self.say('', 'Fix what is said above, then press Return to look at the phone again,',
                     'or type q and press Return to stop. Nothing was changed.')
            answer = self.ask()
            if answer is None or answer.strip().lower() == 'q':
                return None
        return None

    # ---- 4. the plan ----
    def plan(self, dry):
        acted = dry.get('acted', [])
        self.heading('Before you type yes')
        card = 'card' in acted
        if self.flavour == 'dev' or card:
            self.say('The installer stops and asks you to type a phrase, exactly as it shows it:')
            if self.flavour == 'dev':
                self.say('  - at the start, because this is the dev flavour:',
                         '        open to anyone with a cable')
            if card and dry.get('phrase'):
                self.say('  - before it writes the card, the phrase that says what is erased:',
                         '        ' + dry['phrase'])
            elif card:
                self.say('  - before it writes the card, one of these (it cannot read the card yet; it shows which',
                         '    one, with the card\'s size, before it writes anything):',
                         '        erase card <size> MiB    a card without the bb2droid layout: THE WHOLE CARD is',
                         '                                 erased, the files BB10 keeps on it included',
                         '        update card <size> MiB   a card that has the layout: system and vendor are',
                         '                                 replaced, the rest of the card is kept')
            self.say('Anything else ends the run there, with the card untouched.', '')
        if card:
            self.say('Writing the card goes through the phone and is slow. On the one phone it was measured on,',
                     'an update took about 13 minutes (19 minutes in an earlier run); a first installation writes',
                     'a few MiB more. Keep the phone connected the whole time.', '')
        if 'app' in acted:
            self.say(*textwrap.wrap(
                'The Boot Chooser app is installed last%s. BB10\'s app installer does nothing while the phone is '
                'locked or its screen is off. So keep the phone unlocked, with its screen on, until this window says '
                'the installation has finished%s. If it locks anyway, the installer stops before the app and keeps '
                'everything done so far; this window then asks you to unlock the phone, and goes on with the app.'
                % ((', after the card', '; while the card is written, touch the screen now and then') if card
                   else ('', '')), 96))
            self.say('')
        self.say('Type yes and press Return to install, or just press Return to stop.')
        answer = self.ask()
        return answer is not None and answer.strip().lower() == 'yes'

    # ---- 5. install ----
    def install(self):
        """Run install until it is done, the user stops, or it ends for another reason than a locked phone.
        Returns (exit status, whether the card was written)."""
        written = False
        for _attempt in range(ATTEMPTS):
            self.heading('Installing')
            outcome = {}
            status = cli.main(self.install_words(), ui=self.ui, outcome=outcome)
            written = written or bool(outcome.get('restart'))
            if status == 0 or outcome.get('why') != 'phone-locked':
                return status, written
            self.heading('Unlock the phone now')
            self.say('The phone is locked, so the installer stopped before the Boot Chooser app. Everything before',
                     'it is done and kept. Unlock the phone now and keep its screen on, then press Return: the',
                     'installation goes on with the app%s.'
                     % (' (it asks for the dev phrase again first)' if self.flavour == 'dev' else ''),
                     'Or type q and press Return to stop; starting this again later goes on from there.')
            answer = self.ask()
            if answer is None or answer.strip().lower() == 'q':
                return status, written
        return status, written

    # ---- 6. what next ----
    def uninstall_command(self):
        return '%s uninstall' % shlex.quote(os.path.join(self.here, 'bb2droid'))

    def arm_command(self):
        try:
            argv, _kind = transport.ssh_command(self.config_dir, self.options.ssh_key)
        except Refusal:
            return None
        return ' '.join(shlex.quote(word) for word in argv + [ARM])

    def next_steps(self, restart):
        self.heading('What to do now')
        number = 1
        if restart:
            self.say('%d. Restart the phone now. The card was written, and BB10 has to read it anew before Android'
                     % number,
                     '   starts the first time. If BB10 offers to format the card, decline.')
            number += 1
        self.say('%d. %s the phone. Without an autostart hook, open BlackBerry World once:'
                 % (number, 'After the restart, unlock' if restart else 'Unlock'),
                 '   that starts the root boot chain and with it the boot chooser (about three minutes after',
                 '   the phone was switched on).')
        number += 1
        self.say('%d. Open Boot Chooser on the BB10 home screen and tap Rehearse. A new installation is in' % number,
                 '   rehearsal mode: it runs every step except the switch to Android and undoes them. A start',
                 '   waits up to about 8 minutes for the stock software to service the TrustZone watchdog;',
                 '   the app shows the steps and the time left. That is not a hang.')
        number += 1
        self.say('%d. When the app says the rehearsal passed, arm the boot chooser. As root on the phone:' % number,
                 '       ' + ARM)
        command = self.arm_command()
        if command:
            self.say('   or from this computer, with your key and the options the installer uses:',
                     '       ' + command)
        self.say('   Then tap Start Android. The first start of Android formats its user data and ends in the',
                 '   setup wizard.')
        number += 1
        self.say('%d. Back to BB10: restart Android from its power menu. If Android hangs, hold the power key' % number,
                 '   for about 15 seconds.',
                 '',
                 'To remove bb2droid from the phone again:',
                 '    ' + self.uninstall_command(),
                 'More, also on what to do when something fails: docs/install.md of the bb2droid repository.')

    def run(self):
        self.heading('bb2droid')
        self.choose_release()
        self.say('Release %s (%s flavour), from %s' % (self.release.id, self.flavour, self.folder),
                 '',
                 'This installs bb2droid on a rooted BlackBerry Classic (SQC100-1, BB10 10.3.3.3216) connected to',
                 'this computer by USB. It looks at the phone first and changes nothing until you type yes.')
        if self.flavour == 'dev':
            self.say('', 'This is the dev flavour: Android starts with a root shell on the USB port, a debug ramdisk',
                     'and input logging, so the phone is then open to anyone with a cable. It is for development.')
        self.heading('Your SSH key')
        if not self.key():
            return 3
        self.heading('Before you go on')
        self.say('- The phone is rooted with AutoRoot.',
                 '- The microSD card is in the phone. A first installation ERASES THE WHOLE CARD: copy off',
                 '  anything you need first.',
                 '- The battery is at 30 % or more.',
                 '- BB10 has started, the phone is unlocked, and it is connected to this computer with a USB',
                 '  cable that carries data. After a restart of the phone, open BlackBerry World once (unless an',
                 '  autostart hook is installed): the phone answers SSH only after that.',
                 '- If macOS asks whether your terminal program may find devices on your local network, allow',
                 '  it: the phone is reached over a network on the USB cable.',
                 '',
                 'Press Return to look at the phone (this only reads), or type q and press Return to stop.')
        answer = self.ask()
        if answer is None or answer.strip().lower() == 'q':
            return 3
        dry = self.look()
        if dry is None:
            self.say('Stopped. Nothing was changed.')
            return 3
        if not dry.get('acted'):
            self.say('', 'Release %s (%s) is already installed on this phone and unchanged: nothing to do.'
                     % (self.release.id, self.flavour))
            self.next_steps(False)
            return 0
        if not self.plan(dry):
            self.say('Stopped. Nothing was changed.')
            return 3
        status, written = self.install()
        if status != 0:
            self.heading('Stopped')
            self.say('The installation did not finish (see the lines above). What was done so far is kept on the',
                     'phone. Fix the cause and start this again: it goes on from where it stopped.',
                     'To remove what was placed instead:',
                     '    ' + self.uninstall_command())
            return status
        self.say('', 'The installation has finished.')
        self.next_steps(written)
        return 0
