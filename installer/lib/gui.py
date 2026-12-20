# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""`bb2droid gui`: the installation from a window.

One window: the release (of a folder that holds several, which one), where Android goes, the flavour,
what happens to the card, whether Android
is started afterwards, the SSH key, and the installer's other options; a button that looks at the
phone and changes nothing, a button that installs, and under them where the run is and what the
installer says.

The window installs nothing by itself. It runs `bb2droid go` or `bb2droid install` with the options
chosen (guiplan.py says which words), as a second process (guirun.py), so the window stays usable
while the card is written. When the installer asks for something, the window shows what the
installer said and a line to type the answer into: the phrases that confirm what is erased are typed
here as they are in a terminal, and the installer judges them, not the window.

It needs Python's tkinter module, which comes with most Pythons and is missing from some (run()
says what to do then). Nothing else is needed beyond what the installer needs.
"""
import os
import queue

from . import card as cardlib
from . import guide, guikeys, guiplan, guirun, release as releaselib

try:
    import tkinter
    from tkinter import filedialog, messagebox, ttk
except ImportError:         # this Python was built without Tk
    tkinter = None

NO_TKINTER = """\
The window needs Python's tkinter module with Tk 8.6 or later, and this Python %s.
- macOS: Python from python.org has it; for Homebrew's Python, install python-tk. The python3 of the
  command line developer tools (/usr/bin/python3) comes with Tk 8.5, whose windows hang on a current macOS.
- Linux: install your distribution's package (python3-tk on Debian and Ubuntu, python3-tkinter on Fedora).
The text installer does the same without a window: installer/bb2droid go
Nothing was changed on the phone."""
WRAP = 400
POLL_MS = 100


def run(options, config_dir, here):
    """Open the window and stay until it is closed. Returns the exit status of `bb2droid gui`."""
    if tkinter is None or tkinter.TkVersion < 8.6:
        print(NO_TKINTER % ('does not have it' if tkinter is None else 'has Tk %s' % tkinter.TkVersion))
        return 3
    try:
        root = tkinter.Tk()
    except tkinter.TclError as problem:
        print('The window could not be opened (%s). The text installer does the same without a window: '
              'installer/bb2droid go' % problem)
        return 3
    Window(root, guiplan.Choices.from_options(options), config_dir, here)
    root.mainloop()
    return 0


class Window:
    def __init__(self, root, choices, config_dir, here, engine=None, env=None):
        """engine: the words that run the installer's command line (the host tests give the one with the fake
        phone's profile)."""
        self.root = root
        self.config_dir = config_dir
        self.engine = engine or guiplan.engine(here)
        self.env = env
        self.run = None             # the installer while it runs
        self.tracker = guiplan.Tracker()
        self.events = queue.Queue()
        self.dialog = None          # the question that is open
        self.closing = False
        self.interrupted = False    # Stop was pressed in this run
        self.inspection = guiplan.Inspection()
        self.inputs = []            # what is greyed out while the installer runs
        self.keys_script = guikeys.script(here)     # None in a release zip: no "Signing keys ..." button then
        self.keys_env = None        # the environment of the key script (the host tests give one)
        self.keys = None            # the "Signing keys" window while it is open
        root.title('bb2droid installer')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.build(choices)
        self.look_at_release()

    # ---- the window ----
    def build(self, choices):
        root = self.root
        Var, Flag = tkinter.StringVar, tkinter.BooleanVar
        self.release = Var(value=choices.release)
        self.pick = Var(value=choices.pick)     # of several releases in one folder: the name of the chosen one
        self.target = Var(value=choices.target)
        self.flavour = Var(value=choices.flavour)
        self.card = Var(value=choices.card)
        self.start_android = Flag(value=choices.start_android)
        self.with_autostart = Flag(value=choices.with_autostart)
        self.ssh_key = Var(value=choices.ssh_key or guiplan.remembered_key(self.config_dir) or '')
        self.remember = Flag(value=False)
        self.skip_battery = Flag(value=choices.skip_battery)
        self.skip_space = Flag(value=choices.skip_space)
        self.skip_restart = Flag(value=choices.skip_restart)
        self.break_lock = Flag(value=choices.break_lock)
        self.show_phone_output = Flag(value=choices.show_phone_output)
        self.google = Flag(value=False)
        self.release_text = Var()
        self.google_text = Var()
        self.flavour_text = Var(value=guiplan.FLAVOUR_NOTE)
        self.where = Var(value='Not started.')
        self.result = Var()

        outer = ttk.Frame(root, padding=10)
        outer.grid(sticky='nsew')
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(3, weight=1)
        left = ttk.Frame(outer)
        right = ttk.Frame(outer)
        left.grid(row=0, column=0, sticky='new', padx=(0, 8))
        right.grid(row=0, column=1, sticky='new')

        box = self.group(left, 'Release')
        line = ttk.Frame(box)
        line.pack(fill='x')
        entry = ttk.Entry(line, textvariable=self.release, width=34)
        entry.pack(side='left', fill='x', expand=True)
        entry.bind('<Return>', lambda _event: self.look_at_release())
        entry.bind('<FocusOut>', lambda _event: self.look_at_release())
        self.inputs.append(entry)
        self.button(line, 'Folder ...', self.choose_folder).pack(side='left', padx=(4, 0))
        self.button(line, 'Zip ...', self.choose_zip).pack(side='left', padx=(4, 0))
        self.note(box, textvariable=self.release_text)

        box = self.group(left, 'Install to')
        for name, label, reason in guiplan.TARGETS:
            choice = ttk.Radiobutton(box, text=label, value=name, variable=self.target)
            choice.pack(anchor='w')
            if reason:
                choice.state(['disabled'])      # stays greyed out: see guiplan.py
                self.note(box, text=reason)
            else:
                self.inputs.append(choice)

        box = self.group(left, 'Flavour')
        self.flavours = {}
        for name in releaselib.FLAVOURS:
            label = name + (': for development (userdebug images, test hardware drivers)' if name == 'dev' else '')
            self.flavours[name] = ttk.Radiobutton(box, text=label, value=name, variable=self.flavour)
            self.flavours[name].pack(anchor='w')
        # what the chosen release opens on the USB port: by what its release.json says, not by the flavour's name
        self.note(box, textvariable=self.flavour_text)

        box = self.group(left, 'After the installation')
        self.check(box, 'Rehearse a start, arm the boot chooser and start Android', self.start_android)
        self.check(box, 'Place the autostart hook when the phone has none', self.with_autostart)

        box = self.group(right, 'The card, when it already has the bb2droid layout')
        for name, _option, label in guiplan.CARD:
            self.inputs.append(ttk.Radiobutton(box, text=label, value=name, variable=self.card))
            self.inputs[-1].pack(anchor='w')
        self.note(box, text=guiplan.CARD_NOTE)

        box = self.group(right, 'SSH key of the phone\'s root account')
        line = ttk.Frame(box)
        line.pack(fill='x')
        entry = ttk.Entry(line, textvariable=self.ssh_key, width=34)
        entry.pack(side='left', fill='x', expand=True)
        self.inputs.append(entry)
        self.button(line, 'Choose ...', self.choose_ssh_file).pack(side='left', padx=(4, 0))
        self.check(box, 'Remember this path for the installer', self.remember)
        self.note(box, text='The file is never opened; its path is passed to ssh.')

        box = self.group(right, 'Google apps')
        self.google_shown = ttk.Checkbutton(box, text='In the images of this release', variable=self.google)
        self.google_shown.state(['disabled'])   # shows what the release says; it is not a choice
        self.google_shown.pack(anchor='w')
        # A folder with several releases: one line for each, in place of the box above. The choice is between
        # releases that exist; nothing is added to one (guiplan.py).
        self.offer_box = ttk.Frame(box)
        self.offers = {}                        # the name of a release in the folder: its line
        self.offered = []
        self.google_note = self.note(box, textvariable=self.google_text)
        self.flavour.trace_add('write', lambda *_change: self.offer_states())
        self.pick.trace_add('write', lambda *_change: self.say_google())

        # The installer's remaining options are in a small window of their own, so that this one fits a small
        # screen; the button says how many of them are chosen.
        self.more = tkinter.Toplevel(root)
        self.more.title('More options')
        self.more.transient(root)
        self.more.withdraw()
        self.more.protocol('WM_DELETE_WINDOW', self.more.withdraw)
        box = ttk.Frame(self.more, padding=10)
        box.pack(fill='both', expand=True)
        self.check(box, 'Go on although the battery level is low or cannot be read', self.skip_battery)
        self.check(box, 'Go on although the free space is low or cannot be read', self.skip_space)
        self.check(box, 'Do not wait for a restart of BB10 after the card was written', self.skip_restart)
        self.check(box, 'Take over the lock an interrupted run left on the phone', self.break_lock)
        self.check(box, 'Show what the phone answers (it is never written to the log)', self.show_phone_output)
        ttk.Button(box, text='Close', command=self.more.withdraw).pack(anchor='e', pady=(8, 0))

        buttons = ttk.Frame(outer)
        buttons.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(10, 4))
        self.button(buttons, 'Check (changes nothing)', lambda: self.start(True)).pack(side='left')
        self.button(buttons, 'Install', lambda: self.start(False)).pack(side='left', padx=8)
        self.stop_button = ttk.Button(buttons, text='Stop', command=self.stop)
        self.stop_button.state(['disabled'])
        self.stop_button.pack(side='left')
        self.more_button = ttk.Button(buttons, command=self.show_more)
        self.more_button.pack(side='right')
        self.keys_button = None
        if self.keys_script:        # a checkout of the repository: the build's key script is there
            self.keys_button = ttk.Button(buttons, text='Signing keys ...', command=self.show_keys)
            self.keys_button.pack(side='right', padx=8)
        for variable in self.more_options():
            variable.trace_add('write', lambda *_change: self.count_more())
        self.count_more()

        status = ttk.Frame(outer)
        status.grid(row=2, column=0, columnspan=2, sticky='ew')
        ttk.Label(status, textvariable=self.where).pack(anchor='w')
        self.bar = ttk.Progressbar(status, mode='indeterminate')
        self.bar.pack(fill='x', pady=2)
        self.result_label = ttk.Label(status, textvariable=self.result, wraplength=2 * WRAP + 40, justify='left')
        self.result_label.pack(anchor='w')

        frame = ttk.Frame(outer)
        frame.grid(row=3, column=0, columnspan=2, sticky='nsew', pady=(4, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.log = tkinter.Text(frame, height=7, width=100, wrap='word', state='disabled')
        scroll = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.grid(row=0, column=0, sticky='nsew')
        scroll.grid(row=0, column=1, sticky='ns')

    def more_options(self):
        return (self.skip_battery, self.skip_space, self.skip_restart, self.break_lock, self.show_phone_output)

    def show_more(self):
        self.more.deiconify()
        self.more.lift()

    def count_more(self):
        chosen = sum(1 for variable in self.more_options() if variable.get())
        self.more_button.configure(text='More options (%d chosen) ...' % chosen if chosen else 'More options ...')

    def group(self, parent, title):
        box = ttk.LabelFrame(parent, text=title, padding=6)
        box.pack(fill='x', pady=(0, 6))
        return box

    def note(self, parent, **text):
        label = ttk.Label(parent, wraplength=WRAP, justify='left', **text)
        label.pack(anchor='w', padx=(18, 0))
        return label

    def check(self, parent, text, variable):
        box = ttk.Checkbutton(parent, text=text, variable=variable)
        box.pack(anchor='w')
        self.inputs.append(box)
        return box

    def button(self, parent, text, command):
        made = ttk.Button(parent, text=text, command=command)
        self.inputs.append(made)
        return made

    # ---- the release ----
    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root, title='The release folder')
        if path:
            self.release.set(path)
            self.look_at_release()

    def choose_zip(self):
        path = filedialog.askopenfilename(parent=self.root, title='The release zip', filetypes=[('Release zip', '*.zip')])
        if path:
            self.release.set(path)
            self.look_at_release()

    def choose_ssh_file(self):
        path = filedialog.askopenfilename(parent=self.root, title='Your private SSH file for the phone',
                                          initialdir=os.path.expanduser('~'))
        if path:
            self.ssh_key.set(path)

    def look_at_release(self):
        self.inspection = found = guiplan.inspect(self.release.get())
        self.release_text.set(found.text())
        self.show_offers()
        if found.flavours and self.flavour.get() not in found.flavours:
            self.flavour.set(guiplan.default_flavour(found.flavours))
        self.flavour_states()

    def show_offers(self):
        """The lines for the releases of a folder that holds several; none for one release."""
        lines = [(offer.name, guiplan.offer_label(offer)) for offer in self.inspection.offers]
        if lines != self.offered:
            for line in self.offers.values():
                line.destroy()
            self.offers = {}
            for name, label in lines:
                self.offers[name] = ttk.Radiobutton(self.offer_box, text=label, value=name, variable=self.pick)
                self.offers[name].pack(anchor='w')
            self.offered = lines
            if lines:
                self.google_shown.pack_forget()
                self.offer_box.pack(anchor='w', before=self.google_note)
            else:
                self.offer_box.pack_forget()
                self.google_shown.pack(anchor='w', before=self.google_note)
        self.offer_states()

    def offer_states(self):
        """Of several releases, those with the chosen flavour can be chosen."""
        flavour = self.flavour.get()
        for offer in self.inspection.offers:
            fits = self.run is None and flavour in offer.flavours
            self.offers[offer.name].state(['!disabled'] if fits else ['disabled'])
        pick = guiplan.default_pick(self.inspection, flavour, self.pick.get())
        if pick != self.pick.get():
            self.pick.set(pick)
        self.say_google()

    def say_google(self):
        if self.inspection.kind == 'several':
            release = guiplan.picked(self.choices(), self.inspection)
            said = guiplan.GOOGLE[release.google] if release else guiplan.GOOGLE_SEVERAL
        else:
            release, said = self.inspection, guiplan.GOOGLE[self.inspection.google]
        self.google.set(release is not None and release.google == 'yes')
        self.flavour_text.set(guiplan.flavour_text(release if release is not None and release.kind else None,
                                                   self.flavour.get()))
        self.google_text.set('%s %s' % (said, guiplan.GOOGLE_NOTE))

    def flavour_states(self):
        for name, choice in self.flavours.items():
            offered = self.run is None and (not self.inspection.flavours or name in self.inspection.flavours)
            choice.state(['!disabled'] if offered else ['disabled'])
        self.offer_states()

    def choices(self):
        return guiplan.Choices(
            release=self.release.get(), pick=self.pick.get(), target=self.target.get(), flavour=self.flavour.get(),
            card=self.card.get(),
            start_android=self.start_android.get(), with_autostart=self.with_autostart.get(),
            ssh_key=self.ssh_key.get(), skip_battery=self.skip_battery.get(), skip_space=self.skip_space.get(),
            skip_restart=self.skip_restart.get(), break_lock=self.break_lock.get(),
            show_phone_output=self.show_phone_output.get())

    # ---- a run ----
    def start(self, dry_run):
        if self.run is not None:
            return
        self.look_at_release()
        choices = self.choices()
        found = guiplan.problems(choices, self.inspection, self.config_dir)
        if found:
            messagebox.showerror('bb2droid installer', '\n\n'.join(found), parent=self.root)
            return
        words = guiplan.command_words(choices, self.inspection, dry_run)
        if self.remember.get() and choices.ssh_key.strip():
            try:
                guide.remember_key(self.config_dir, words[words.index('--ssh-key') + 1])
            except OSError as problem:
                messagebox.showerror('bb2droid installer', 'The path could not be remembered: %s' % problem,
                                     parent=self.root)
                return
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')
        self.say('bb2droid ' + ' '.join(words))
        self.tracker = guiplan.Tracker()
        self.events = queue.Queue()
        self.result.set('')
        self.where.set('Starting ...')
        try:
            self.run = guirun.Run(self.engine + words, self.events, env=self.env)
        except OSError as problem:
            self.result.set('The installer could not be started: %s' % problem)
            return
        self.running(True)
        self.root.after(POLL_MS, self.poll)

    def running(self, yes):
        for widget in self.inputs:
            widget.state(['disabled'] if yes else ['!disabled'])
        self.stop_button.state(['!disabled'] if yes else ['disabled'])
        self.stop_button.configure(text='Stop')
        self.interrupted = False
        self.flavour_states()
        if yes:
            self.bar.configure(mode='indeterminate')
            self.bar.start(80)
        else:
            self.bar.stop()
            self.bar.configure(mode='determinate', value=0)

    def say(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text + '\n')
        self.log.configure(state='disabled')
        self.log.see('end')

    def poll(self):
        """Take what the installer said since the last look. Runs in the window's own thread."""
        ended = None
        for _count in range(500):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'line':
                self.tracker.line(value)
                self.say(value)
            elif kind == 'ask':
                self.ask()
            else:
                ended = value
                break
        self.show_progress()
        if ended is not None:
            self.end(ended)
        elif self.run is not None:
            self.root.after(POLL_MS, self.poll)

    def show_progress(self):
        tracker = self.tracker
        self.where.set(tracker.where() or 'Running ...')
        if tracker.card:
            done, total = tracker.card
            self.bar.stop()
            self.bar.configure(mode='determinate', maximum=max(total, 1), value=done)
        elif str(self.bar.cget('mode')) == 'determinate' and self.run is not None:
            self.bar.configure(mode='indeterminate')
            self.bar.start(80)

    def end(self, status):
        self.run = None
        if self.dialog is not None:
            self.dialog.destroy()
            self.dialog = None
        self.running(False)
        text = self.tracker.ended(status)
        if self.tracker.log_path:
            text += '\nLog: ' + self.tracker.log_path
        where = self.tracker.where() or 'the start'
        # `go` says where it stopped in a heading of its own
        self.where.set('Finished.' if status == 0 else where if where.startswith('Stopped at: ')
                       else 'Stopped at: ' + where)
        self.result.set(text)
        if self.closing:
            self.root.destroy()
        elif status != 0:
            messagebox.showwarning('bb2droid installer', text, parent=self.root)

    # ---- questions of the installer ----
    def ask(self):
        lines, phrase = self.tracker.question()
        self.dialog = dialog = tkinter.Toplevel(self.root)
        dialog.title('The installer asks')
        dialog.transient(self.root)
        frame = ttk.Frame(dialog, padding=10)
        frame.pack(fill='both', expand=True)
        said = tkinter.Text(frame, height=min(max(len(lines) + 2, 6), 26), width=100, wrap='word')
        said.insert('end', '\n'.join(lines))
        said.configure(state='disabled')
        said.see('end')
        said.pack(fill='both', expand=True)
        yes = phrase is None and guiplan.wants_yes(lines)
        answer = tkinter.StringVar()
        entry = ttk.Entry(frame, textvariable=answer, width=60)
        if phrase:
            ttk.Label(frame, text=cardlib.PROMPT + phrase).pack(anchor='w', pady=(8, 0))
            ttk.Label(frame, text='Anything else stops the run here.').pack(anchor='w')
        elif not yes:
            ttk.Label(frame, text='Type your answer:').pack(anchor='w', pady=(8, 0))
        if not yes:             # a phrase that says what is erased is always typed
            entry.pack(anchor='w', fill='x', pady=4)
        buttons = ttk.Frame(frame)
        buttons.pack(anchor='e', pady=(8, 0))

        def give(text):
            if self.dialog is dialog:
                self.dialog = None
                dialog.destroy()
                self.say(guirun.ASK + text)
                if self.run is not None:
                    self.run.answer(text)

        dialog.protocol('WM_DELETE_WINDOW', lambda: give(''))
        if yes:
            ttk.Button(buttons, text='No', command=lambda: give('')).pack(side='left', padx=4)
            ttk.Button(buttons, text='Yes', command=lambda: give(guiplan.YES)).pack(side='left')
            return
        ttk.Button(buttons, text='Stop here', command=lambda: give('')).pack(side='left', padx=4)
        ttk.Button(buttons, text='Continue', command=lambda: give(answer.get())).pack(side='left')
        entry.bind('<Return>', lambda _event: give(answer.get()))
        entry.focus_set()

    # ---- the signing keys of a build (guikeys.py) ----
    def show_keys(self):
        """The window that runs android/build/make-keys.py. What that script says is shown there and nowhere else:
        not in the log of this window, and no installer runs."""
        if self.keys is not None:
            self.keys.window.lift()
            return
        self.keys = KeysWindow(self)

    # ---- stopping ----
    def stop(self):
        """The Stop button. The first time it interrupts the installer; while that run still goes on, it ends it."""
        if self.run is None:
            return False
        if self.interrupted:
            text = ('The installer was interrupted and has not ended yet. End it now?\n\nIt then cannot give back '
                    'its lock on the phone: tick "Take over the lock an interrupted run left on the phone" for the '
                    'next run.')
        else:
            text = ('Stop the installer now?\n\nIt is interrupted as with Ctrl-C in a terminal. What it did so far '
                    'is recorded on the phone and kept; started again, it goes on from there. A card that was being '
                    'written is not complete until then.')
        if not messagebox.askyesno('bb2droid installer', text, parent=self.root):
            return False
        if self.run is not None:
            self.run.stop(force=self.interrupted)
            self.interrupted = True
            self.stop_button.configure(text='End now')
        return True

    def close(self):
        if self.keys is not None and self.keys.run is not None:
            self.keys.run.stop()        # the key script hears it as Ctrl-C and detaches what it attached
        if self.run is None:
            self.root.destroy()
        elif self.stop():
            self.closing = True


class KeysWindow:
    """Passphrase, image, and a button that runs the key script with the passphrase on its standard input."""

    def __init__(self, owner):
        self.owner = owner
        self.run = None
        self.lines = []
        self.events = queue.Queue()
        self.window = window = tkinter.Toplevel(owner.root)
        window.title('Signing keys')
        window.transient(owner.root)
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.passphrase = tkinter.StringVar()
        self.repeat = tkinter.StringVar()
        self.image = tkinter.StringVar(value=guikeys.IMAGE)
        self.leave_attached = tkinter.BooleanVar(value=False)
        self.result = tkinter.StringVar()
        frame = ttk.Frame(window, padding=10)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text=guikeys.NOTE, wraplength=WRAP + 120, justify='left').pack(anchor='w')
        self.fields = []
        for label, variable, masked in (('Passphrase of the key image', self.passphrase, True),
                                        ('The same passphrase again (for a new image)', self.repeat, True),
                                        ('The image', self.image, False)):
            ttk.Label(frame, text=label).pack(anchor='w', pady=(8, 0))
            self.fields.append(ttk.Entry(frame, textvariable=variable, width=60, show='*' if masked else ''))
            self.fields[-1].pack(anchor='w', fill='x')
        self.fields.append(ttk.Checkbutton(frame, text='Leave the key volume attached afterwards',
                                           variable=self.leave_attached))
        self.fields[-1].pack(anchor='w', pady=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.pack(anchor='e', pady=(8, 4))
        self.make_button = ttk.Button(buttons, text='Make', command=self.make)
        self.make_button.pack(side='left', padx=4)
        ttk.Button(buttons, text='Close', command=self.close).pack(side='left')
        self.said = tkinter.Text(frame, height=12, width=90, wrap='word', state='disabled')
        self.said.pack(fill='both', expand=True)
        ttk.Label(frame, textvariable=self.result, wraplength=WRAP + 120, justify='left').pack(anchor='w', pady=(4, 0))
        self.fields[0].focus_set()

    def make(self):
        if self.run is not None:
            return
        passphrase = self.passphrase.get()
        found = guikeys.problems(passphrase, self.repeat.get(), self.image.get())
        if found:
            self.result.set('\n'.join(found))
            return
        words = guikeys.command_words(self.owner.keys_script, self.image.get(), self.leave_attached.get())
        self.lines = []
        self.events = queue.Queue()
        self.said.configure(state='normal')
        self.said.delete('1.0', 'end')
        self.said.configure(state='disabled')
        try:
            self.run = guirun.Run(words, self.events, env=self.owner.keys_env)
        except OSError as problem:
            self.result.set('The key script could not be started: %s' % problem)
            return
        # The one place the passphrase goes: the script's standard input. The fields are emptied at once.
        self.run.answer(passphrase)
        self.passphrase.set('')
        self.repeat.set('')
        self.result.set('Working ...')
        for field in self.fields + [self.make_button]:
            field.state(['disabled'])
        self.window.after(POLL_MS, self.poll)

    def poll(self):
        ended = None
        while ended is None:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'line':
                self.lines.append(value)
                self.said.configure(state='normal')
                self.said.insert('end', value + '\n')
                self.said.see('end')
                self.said.configure(state='disabled')
            elif kind == 'ask':
                self.run.answer('')         # the script asks nothing when it is not at a terminal
            else:
                ended = value
        if ended is None:
            self.window.after(POLL_MS, self.poll)
        else:
            self.end(ended)

    def end(self, status):
        self.run = None
        self.result.set(guikeys.result(self.lines, status))
        for field in self.fields + [self.make_button]:
            field.state(['!disabled'])

    def close(self):
        if self.run is not None:
            if not messagebox.askyesno('Signing keys', 'The key script is still working. Stop it?\n\nA key pair '
                                       'that is finished stays; the volume may stay attached.', parent=self.window):
                return
            self.run.stop()
        self.owner.keys = None
        self.window.destroy()
