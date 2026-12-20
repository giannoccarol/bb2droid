# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""One run of the installer's command line as a second process, for the window (gui.py). No tkinter here.

The window must stay usable while the card is written, which takes a quarter of an hour, and it must
be possible to stop a run. So the command runs as a process of its own, and a thread reads what it
says and puts it into a queue the window empties:

    ('line', text)      one line the installer said
    ('ask', None)       the installer waits for an answer: answer() gives it
    ('end', status)     the installer ended with this exit status (negative: ended by a signal)

The installer asks by writing `> ` without an end of line (Ui.ask in cli.py, Guide.ask in guide.py)
and then reads a line. Everything else it says ends with an end of line, so text that stops at
exactly `> ` is a question.

stop() does what Ctrl-C does in a terminal: the interrupt signal to the installer and to the ssh it
runs. `go` then says where it stopped and what is kept. An installer that was started with that
signal ignored (from a script, in the background) does not hear it; stop(force=True) ends it.
"""
import codecs
import os
import signal
import subprocess
import threading

ASK = '> '


class Run:
    def __init__(self, words, events, env=None, cwd=None):
        """words: the whole command. events: a queue.Queue (anything with put)."""
        self.events = events
        self.process = subprocess.Popen(words, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, env=env, cwd=cwd, start_new_session=True)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        decoder = codecs.getincrementaldecoder('utf-8')('replace')
        source = self.process.stdout.fileno()
        rest = ''
        while True:
            try:
                data = os.read(source, 1 << 16)
            except OSError:
                break
            if not data:
                break
            lines = (rest + decoder.decode(data)).split('\n')
            rest = lines.pop()
            for line in lines:
                self.events.put(('line', line.rstrip('\r')))
            if rest == ASK:
                rest = ''
                self.events.put(('ask', None))
        if rest:
            self.events.put(('line', rest))
        status = self.process.wait()
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        self.events.put(('end', status))

    def answer(self, text):
        """Give the installer the line it waits for."""
        try:
            self.process.stdin.write(text.encode('utf-8') + b'\n')
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass            # it has ended; the `end` event says how

    def stop(self, force=False):
        """Interrupt the installer, as Ctrl-C does. force: end it and the ssh it runs at once instead; the installer
        then cannot give back its lock on the phone, and the next run needs --break-lock."""
        if self.process.poll() is not None:
            return
        try:
            os.killpg(self.process.pid, signal.SIGTERM if force else signal.SIGINT)
        except (AttributeError, OSError):
            self.process.terminate()
