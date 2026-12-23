# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Reaching the phone's root shell, and running phone-side scripts in it.

The installer runs `ssh` and nothing more: it is given the path of the user's own key and
passes it on with -i. It never opens the key file, never asks for or handles a passcode
(BatchMode: a key that needs a passphrase must be in the user's agent), keeps the phone's
host key in a known_hosts file of its own (every Classic answers at the same link-local
address, so the user's own file would collide), and binds the connection to the address the
computer has on the phone's USB network.

Two ways into the root shell, chosen in the configuration file:
  - root SSH (the default): `ssh root@phone <command>`, with the key AutoRoot's image accepts
    for root;
  - Development Mode with a root helper (login_user=devuser, root_helper=/base/bin/__root):
    `ssh devuser@phone /base/bin/__root`, the key authorised for devuser by the Development
    Mode connection, and a helper that starts a root shell reading its commands from standard
    input. The command goes first on standard input, as one line, and the data follows it: a
    POSIX shell reading commands from a pipe reads them one byte at a time, so the command
    finds the rest of standard input untouched. The line ends by printing the command's exit
    status, which is taken out of the output again: whether the helper passes the status of its
    shell on is not known. Its last word is `exit`: a command that fails before it has read its
    data (a script that refuses its arguments, a redirection into a folder that is not there)
    leaves that data on standard input, and a root shell that went on reading would take it,
    a piece of an image or the rest of a script, for commands.

BB2DROID_SSH replaces all of that: when it is set, its value is a program that is called with
one argument, a command for the phone's root shell, and passes standard input and output
through. The host tests use it to put a fake phone in place of the real one.
"""
import os
import re
import socket
import subprocess

from . import b2dlog, profile, sdcard_import


class Refusal(Exception):
    """A precondition does not hold. Nothing more is done. `why` is a word of the log's grammar."""

    def __init__(self, why, message):
        Exception.__init__(self, message)
        self.why = why


class StepFailed(Exception):
    """A step did not do what it should. `why` is a word of the log's grammar."""

    def __init__(self, why, message):
        Exception.__init__(self, message)
        self.why = why


_FAIL_LINE = re.compile(r'CHOOSER [a-z-]* ?FAIL ')
_ARGUMENT = re.compile(r'[A-Za-z0-9._=:-]+\Z')
_LOGIN = re.compile(r'[a-z_][a-z0-9_-]{0,31}\Z')
_HELPER = re.compile(r'/[A-Za-z0-9._/-]{1,200}\Z')
STAGE = '/var/addons/bb2droid/stage'
# No console window for every ssh started by the desktop installer on Windows (CREATE_NO_WINDOW).
_QUIET = {'creationflags': 0x08000000} if os.name == 'nt' else {}
_EXIT = re.compile(rb'BB2DROID-ROOT-EXIT ([0-9]{1,3})\r?\n?\Z')
# What follows a command on its line for the root helper's shell: the status line, then the end of that shell,
# so that it reads nothing more from standard input.
HELPER_TAIL = '; echo "BB2DROID-ROOT-EXIT $?"; exit'


def read_config(folder):
    """key=value lines of <folder>/config. Keys: ssh_key, ssh_option (may repeat), phone_address, host_address,
    login_user, root_helper."""
    values = {'ssh_option': []}
    path = os.path.join(folder, 'config')
    if not os.path.exists(path):
        return values
    # Windows keeps access rights in ACLs, which st_mode does not show (a file reads as 0o666 there).
    if os.name != 'nt' and os.stat(path).st_mode & 0o022:
        raise Refusal('key', 'The configuration file must not be writable by others: chmod 600 the file `config` '
                             'in the configuration folder.')
    with open(path, encoding='utf-8') as config:
        for line in config:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = (part.strip() for part in line.split('=', 1))
            if key == 'ssh_option':
                values['ssh_option'].append(value)
            elif key in ('ssh_key', 'phone_address', 'host_address', 'login_user', 'root_helper'):
                values[key] = value
    return values


def _ssh_path(path):
    """A path as the value of an ssh -o option: ssh splits option values at spaces unless they are quoted."""
    return '"%s"' % path if ' ' in path else path


def root_helper(config_dir):
    """The root helper of the Development Mode way in, or None for root SSH (and for BB2DROID_SSH)."""
    if os.environ.get('BB2DROID_SSH'):
        return None
    helper = read_config(config_dir).get('root_helper')
    if not helper:
        return None
    if not _HELPER.match(helper):
        raise Refusal('key', 'root_helper in the file `config` must be an absolute path on the phone, such as '
                             '/base/bin/__root.')
    return helper


def usb_network(host):
    """Does this computer have the address BB10 gives it on the phone's USB network. The address is the same
    whatever name the computer gives that network interface, so no interface is named or listed."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind((host, 0))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def ssh_command(config_dir, key=None):
    """The argument list that, with one more argument, runs a command in the phone's root shell.

    Returns (argv, 'override' or 'ok').
    """
    override = os.environ.get('BB2DROID_SSH')
    if override:
        if not (os.path.isfile(override) and os.access(override, os.X_OK)):
            raise Refusal('transport', 'BB2DROID_SSH does not name an executable file.')
        return [override], 'override'
    config = read_config(config_dir)
    key = key or config.get('ssh_key')
    if not key:
        raise Refusal('key', 'No SSH key. Give the path of the private key that the phone\'s root account accepts: '
                             '--ssh-key PATH, or a line ssh_key=PATH in the file `config` of the configuration '
                             'folder. The installer passes the path to ssh and never reads the file.')
    key = os.path.expanduser(key)
    if not os.path.isfile(key):
        raise Refusal('key', 'The SSH key file given does not exist.')
    phone = config.get('phone_address', profile.PHONE_ADDRESS)
    host = config.get('host_address', profile.HOST_ADDRESS)
    login = config.get('login_user', 'root')
    if not _LOGIN.match(login):
        raise Refusal('key', 'login_user in the file `config` is not a user name.')
    if not usb_network(host):
        raise Refusal('usb', 'This computer has no address on the phone\'s USB network. Connect the phone with a '
                             'data cable and wait until BB10 has started. On macOS also check: the "Allow accessory to '
                             'connect" prompt was accepted; the terminal program has the "Local Network" permission; '
                             'another USB port.')
    os.makedirs(config_dir, mode=0o700, exist_ok=True)
    argv = ['ssh', '-i', key,
            '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
            '-o', 'BindAddress=' + host,
            '-o', 'HostKeyAlias=bb2droid-phone',
            '-o', 'UserKnownHostsFile=' + _ssh_path(os.path.join(config_dir, 'known_hosts')),
            '-o', 'GlobalKnownHostsFile=' + os.devnull,
            '-o', 'StrictHostKeyChecking=accept-new',
            '-o', 'LogLevel=ERROR', '-o', 'ConnectTimeout=20', '-o', 'ServerAliveInterval=15',
            # The phone's sshd is from 2015. It offers only an ssh-rsa host key, and it closes the
            # connection during the key exchange a current ssh picks by default (seen on a phone:
            # ecdh-sha2-nistp256 with aes128-gcm). These are the algorithms it completes.
            # PubkeyAcceptedKeyTypes is the name of PubkeyAcceptedAlgorithms before OpenSSH 8.5: a current
            # ssh takes both, an older one (Windows 10, Ubuntu 20.04) stops at the new name.
            '-o', 'HostKeyAlgorithms=ssh-rsa', '-o', 'PubkeyAcceptedKeyTypes=ssh-rsa',
            '-o', 'KexAlgorithms=diffie-hellman-group14-sha1',
            '-o', 'Ciphers=aes128-ctr', '-o', 'MACs=hmac-sha1']
    for option in config['ssh_option']:
        argv += ['-o', option]
    return argv + ['%s@%s' % (login, phone)], 'ok'


class Records:
    """What a phone-side script answered: the valid records, in order."""

    def __init__(self, records, status):
        self.all = records
        self.status = status

    def first(self, step):
        for name, fields in self.all:
            if name == step:
                return fields
        return None

    def each(self, step):
        return [fields for name, fields in self.all if name == step]

    def failure(self):
        """The `why` of the first result=fail record, or None."""
        for _name, fields in self.all:
            if fields.get('result') == 'fail':
                return fields.get('why', 'phone-script')
        return None


class Phone:
    def __init__(self, argv, log, here, show=False, helper=None):
        self.argv = argv
        self.log = log
        self.here = here            # the installer folder: phone/ and ../bb10 are found from it
        self.show = show            # print what the phone answers on the terminal (never into the log)
        self.helper = helper        # the root helper of the Development Mode way in, or None
        self.said = ''              # why the last legacy() script said it failed, or ''
        self._texts = {}

    def _remote(self, command):
        """The ssh arguments and what goes in front of standard input, for one command."""
        if self.helper is None:
            return self.argv + [command], b''
        if '\n' in command:
            raise ValueError('a command for the root helper is one line')
        return self.argv + [self.helper], (command + HELPER_TAIL + '\n').encode()

    def _status(self, status, output):
        """The command's exit status and output: through the helper, the status is the last line of the output."""
        if self.helper is None or status == 255:
            return status, output
        found = _EXIT.search(output)
        if not found:
            return 255, output
        return int(found.group(1)), output[:found.start()]

    # ---- plain commands ----
    def run(self, command, data=None):
        """Run a command in the phone's root shell. Returns (exit status, standard output)."""
        argv, head = self._remote(command)
        try:
            done = subprocess.run(argv, input=head + (data if data is not None else b''),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_QUIET)
        except OSError:
            raise StepFailed('transport', 'Could not run ssh.')
        returncode, stdout = self._status(done.returncode, done.stdout)
        if self.show:
            self._echo(stdout)
            self._echo(done.stderr)
        if returncode == 255:
            raise StepFailed('transport', 'The connection to the phone failed. Is it connected, started and unlocked? '
                                          'After a restart the phone answers only once it has been unlocked (and, '
                                          'without an autostart hook, once BlackBerry World has been opened).')
        return returncode, stdout

    def stream(self, command, chunks):
        """Run a command and feed it the chunks on standard input. Returns (exit status, standard output)."""
        argv, head = self._remote(command)
        try:
            process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, **_QUIET)
        except OSError:
            raise StepFailed('transport', 'Could not run ssh.')
        try:
            if head:
                process.stdin.write(head)
            for chunk in chunks:
                process.stdin.write(chunk)
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        output = process.stdout.read()
        process.stdout.close()
        status, output = self._status(process.wait(), output)
        if self.show:
            self._echo(output)
        if status == 255:
            raise StepFailed('transport', 'The connection to the phone failed while data was being sent.')
        return status, output

    def _echo(self, data):
        for line in data.decode('utf-8', 'replace').splitlines():
            print('    phone: ' + line)

    # ---- phone-side scripts ----
    def text(self, *relative):
        """The concatenation of script files, paths relative to the installer folder."""
        if relative not in self._texts:
            parts = []
            for name in relative:
                with open(os.path.join(self.here, name), 'rb') as script:
                    parts.append(script.read())
            self._texts[relative] = b''.join(parts)
        return self._texts[relative]

    def answer(self, status, output):
        records, dropped = b2dlog.parse(output)
        self.log.phone(records, dropped)
        return Records(records, status)

    def script(self, files, *arguments):
        """Send script files to `sh -s <arguments>` and return the Records. Raises StepFailed when the script
        neither succeeded nor said why it failed."""
        for argument in arguments:
            if not _ARGUMENT.match(argument):
                raise ValueError('not a safe argument for the phone shell')
        status, output = self.run(' '.join(('sh', '-s') + arguments), self.text(*files))
        records = self.answer(status, output)
        if status != 0 and records.failure() is None:
            raise StepFailed('phone-script', 'A phone-side script ended without an answer (step %s).' % arguments[0])
        return records

    def must(self, files, *arguments):
        """script(), and a failure it reports becomes StepFailed."""
        records = self.script(files, *arguments)
        why = records.failure()
        if why is not None:
            raise StepFailed(why, 'The step `%s` failed on the phone: %s.' % (arguments[0], why))
        return records

    def legacy(self, relative, mode, success):
        """Run one of the boot chooser's own phone scripts (they answer in prose, which is not logged).
        Success is their last `CHOOSER` line starting with `success`. After a failure, `said` holds the reason the
        script itself gave (its `CHOOSER <mode> FAIL <reason>` line: a text of the script with paths, modes and
        hashes), for the terminal; it is not logged either."""
        status, output = self.run('sh -s ' + mode, self.text(relative))
        _records, dropped = b2dlog.parse(output)
        self.log.phone([], dropped)
        lines = [line for line in output.decode('utf-8', 'replace').splitlines() if line.startswith('CHOOSER ')]
        done = status == 0 and bool(lines) and lines[-1].startswith(success)
        self.said = ''
        if not done:
            reasons = [line.split(' FAIL ', 1)[1] for line in lines if _FAIL_LINE.match(line)]
            if reasons:
                self.said = ''.join(c for c in reasons[-1] if ' ' <= c <= '~')[:300]
        return done

    def reason(self):
        """A sentence that gives the reason of the legacy() script that just failed, or how to see its output."""
        if self.said:
            return 'The phone-side script said: %s' % self.said
        return 'The phone-side script gave no reason.'

    def upload(self, name, data):
        """Put bytes into the stage folder as `name` and compare the cksum the phone computes."""
        if not re.match(r'[A-Za-z0-9._-]+\Z', name):
            raise ValueError('not a file name for the stage folder')
        path = '%s/%s' % (STAGE, name)
        status, output = self.run('umask 077; cat > %s && cksum < %s' % (path, path), data)
        self.log.phone([], 0)
        want = ('%d %d' % (sdcard_import.cksum(data), len(data))).encode()
        # BB10's cksum of standard input prints "<sum> <size> STDIN" (seen on a phone): compare the first two fields.
        if status != 0 or want not in [b' '.join(line.split()[:2]) for line in output.splitlines()]:
            raise StepFailed('transport', 'A file arrived on the phone with a different checksum: %s.' % name)
