#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""A BB2DROID_SSH program for a phone reached through Development Mode and rooted with a root helper.

    BB2DROID_SSH=tools/host-run/devmode-root.py tools/host-run/handoff.sh ...
    tools/host-run/devmode-root.py '<command for the root shell>' < data

The scripts in tools/host-run and bb10/*/push*.sh call BB2DROID_SSH with one argument, a command for
the phone's root shell, and pass standard input and output through. On a phone whose root comes from
a helper such as /base/bin/__root (a root shell that reads its commands from standard input) and whose
SSH login is devuser with the key Development Mode authorised, this program does that the way
installer/lib/transport.py does: `ssh devuser@phone /base/bin/__root`, the command as the first line
of standard input followed by the data, and the command's exit status read back from a marker line
that is taken out of the output.

Environment (no defaults are secrets; the key file is only passed to ssh):
  BB2DROID_PHONE        phone address on the USB network (default 169.254.0.1)
  BB2DROID_KEY          private key authorised for devuser (default ~/.ssh/id_rsa)
  BB2DROID_LOGIN        login (default devuser)
  BB2DROID_ROOT_HELPER  root helper on the phone (default /base/bin/__root)
Development Mode must be on and blackberry-connect running. Not part of the installer; a developer
tool like the rest of tools/host-run.
"""
import os
import re
import subprocess
import sys
import threading

MARK = re.compile(rb'BB2DROID-ROOT-EXIT ([0-9]{1,3})\r?\n?\Z')
HOLD = 64       # bytes kept back until the end, so that the marker never reaches the caller


def main():
    if len(sys.argv) != 2 or '\n' in sys.argv[1]:
        sys.stderr.write("usage: devmode-root.py '<one line: command for the phone's root shell>'\n")
        return 2
    phone = os.environ.get('BB2DROID_PHONE', '169.254.0.1')
    key = os.path.expanduser(os.environ.get('BB2DROID_KEY', '~/.ssh/id_rsa'))
    login = os.environ.get('BB2DROID_LOGIN', 'devuser')
    helper = os.environ.get('BB2DROID_ROOT_HELPER', '/base/bin/__root')
    argv = ['ssh', '-i', key, '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20',
            '-o', 'ServerAliveInterval=15', '-o', 'LogLevel=ERROR',
            # BB10's OpenSSH 6.2 closes the connection during the key exchange a current client picks by default.
            '-o', 'HostKeyAlgorithms=ssh-rsa', '-o', 'PubkeyAcceptedAlgorithms=ssh-rsa',
            '-o', 'KexAlgorithms=diffie-hellman-group14-sha1', '-o', 'Ciphers=aes128-ctr', '-o', 'MACs=hmac-sha1',
            '%s@%s' % (login, phone), helper]
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def feed():
        try:
            # In a subshell, so that an `exit` in the command does not skip the status line. The `exit` at the end
            # is the root shell's own: input that the command left unread (it failed before reading its data) must
            # not be taken for commands.
            process.stdin.write(('( %s ); echo "BB2DROID-ROOT-EXIT $?"; exit\n' % sys.argv[1]).encode())
            process.stdin.flush()
            while not os.isatty(0):
                block = os.read(0, 1 << 16)
                if not block:
                    break
                process.stdin.write(block)
                process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    threading.Thread(target=feed, daemon=True).start()
    out = sys.stdout.buffer
    held = b''
    while True:
        block = os.read(process.stdout.fileno(), 1 << 16)
        if not block:
            break
        held += block
        if len(held) > HOLD:
            out.write(held[:-HOLD])
            out.flush()
            held = held[-HOLD:]
    process.stdout.close()
    ssh_status = process.wait()
    found = MARK.search(held)
    if not found:
        out.write(held)
        out.flush()
        return 255 if ssh_status in (0, 255) else ssh_status
    out.write(held[:found.start()])
    out.flush()
    return int(found.group(1))


if __name__ == '__main__':
    status = main()
    sys.stdout.flush()
    # os._exit: the thread that copies standard input may still wait in a read that never ends.
    os._exit(status)
