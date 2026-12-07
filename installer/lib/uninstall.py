# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""`bb2droid uninstall` and `bb2droid status`.

Removal is driven by the manifest on the phone and by nothing else: without a manifest, or with
one that has a line this installer does not write, nothing is removed. In order:

    begin     state=removing; a running start of Android is cancelled, the chooser turned off
    hook      removed only when the manifest says the installer placed it and the file still has
              the recorded SHA-256; any other hook is left and named in the output
    card      kept as it is, unless --blank-card: then, after a typed confirmation, the partition
              table and the first MiB of each partition are overwritten with zeros
    sticky    the sticky bit on /var/rootdata is cleared only when the installer set it
    remove    the boot chooser, its tools, the app and the PPS channel (device-remove.sh)
    dirs      folders outside the add-on that did not exist before the installation
    final     /var/addons/bb2droid, with the manifest, last

Each step is safe to repeat, and the manifest goes last, so an interrupted removal is simply run
again. Nothing needed for removal is kept on the computer.
"""
from . import card as cardlib
from . import install, profile, sdcard_import
from .transport import Refusal, StepFailed

STEP = install.STEP
HOOK = install.HOOK
DEVICE_REMOVE = '../bb10/boot-chooser/device-remove.sh'
_LEFT = {
    'external': 'it was not placed by this installer',
    'not-placed': 'it was not placed by this installer',
    'changed': 'the file is not the one the installer placed any more',
    'moved': 'the stock app folder is not the one recorded',
    'unverifiable': 'sha256-file is not usable, so the file could not be compared',
}
_NAMES = {
    'addon': '/var/addons/bb2droid',
    'channel': '/pps/services/bb2droid (gone after the next restart)',
    'rundir': '/var/rootdata/bb2droid (existed before the installation, or holds developer-tool files)',
    'appdir': '/var/rootdata/bb2droid-install (existed before the installation)',
    'app': 'the Boot Chooser app (delete it from the BB10 home screen by holding its icon)',
    'hook': 'an autostart hook (libslog2.so.1 in the stock app sys.smartcardnfcdriver)',
    'sticky': 'the sticky bit on /var/rootdata (it was set before the installation)',
}


def leftovers(phone):
    records = phone.must(STEP, 'leftovers')
    return [fields['name'] for fields in records.each('leftover') if fields['present'] == '1']


class Uninstaller:
    def __init__(self, phone, log, ui, options):
        self.phone = phone
        self.log = log
        self.ui = ui
        self.options = options
        self.locked = False

    def outcome(self, name, result, text):
        self.log.record('step', name=name, result=result)
        self.ui.say('%-9s %s' % (name, text))

    def run(self):
        ui, phone = self.ui, self.phone
        ui.say('Looking at the phone (read-only) ...')
        answers = install.probe(phone, 'uninstall', self.options)
        state = answers['probe-addon']['state']
        if state in ('absent', 'empty'):
            if state == 'empty' and not self.options.dry_run:
                phone.must(STEP, 'un-empty')
                ui.say('An empty /var/addons/bb2droid, left by an interrupted run, was removed.')
            left = leftovers(phone)
            ui.say('Nothing on this phone was installed by this installer.')
            for name in left:
                if name not in ('addon', 'sticky'):
                    ui.say('- left as it is: ' + _NAMES[name])
            return
        if self.options.dry_run:
            hook = phone.must(HOOK, 'hook-probe').first('hook')
            ui.say('Would remove: the boot chooser, its tools and the app; /var/addons/bb2droid.')
            if hook.get('record') in ('placed', 'placing') and hook.get('same') != '0' and not self.options.keep_hook:
                ui.say('Would remove: the autostart hook the installer placed.')
            elif hook.get('found') == 'file':
                ui.say('Would leave: the autostart hook (not placed by this installer, changed, or --keep-hook).')
            ui.say('The card would be %s.' % ('blanked (after a typed confirmation)' if self.options.blank_card
                                              else 'left as it is'))
            ui.say('Dry run: nothing was changed on the phone or the card.')
            return
        arguments = ('lock', 'break') if self.options.break_lock else ('lock',)
        if phone.script(STEP, *arguments).failure() is not None:
            raise Refusal('locked', 'Another run of the installer holds the lock on the phone. If none is active, '
                                    'add --break-lock.')
        self.locked = True
        try:
            phone.must(STEP, 'un-begin')
            self.outcome('begin', 'done', 'the chooser is turned off')
            self.hook()
            self.card()
            action = phone.must(STEP, 'un-sticky').first('sticky').get('action')
            self.outcome('sticky', 'done', 'sticky bit on /var/rootdata cleared' if action == 'cleared'
                         else 'sticky bit on /var/rootdata left (the installer did not set it)')
            if not phone.legacy(DEVICE_REMOVE, '', 'CHOOSER remove OK'):
                raise StepFailed('phone-script', 'Removing the boot chooser failed on the phone. Run the command '
                                                 'again with --show-phone-output to see what the phone-side script '
                                                 'said.')
            self.outcome('remove', 'done', 'boot chooser, tools and app removed')
            phone.must(STEP, 'un-dirs')
            self.outcome('dirs', 'done', 'folders outside the add-on removed')
            phone.must(STEP, 'un-final')
            self.locked = False
            self.outcome('final', 'done', '/var/addons/bb2droid removed')
        finally:
            if self.locked:
                self.locked = False
                install.release_lock(phone, ui)
        ui.say('')
        left = leftovers(phone)
        if left:
            ui.say('Still on the phone:')
            for name in left:
                ui.say('- ' + _NAMES[name])
        else:
            ui.say('Nothing of bb2droid is left on the phone.')
        ui.say('Restart the phone: files registered as trusted during this boot stay registered until then.')
        ui.say('The phone is still rooted; removal does not change that.')

    def hook(self):
        if self.options.keep_hook:
            return self.outcome('hook', 'skip', 'autostart hook left (--keep-hook)')
        fields = self.phone.must(HOOK, 'hook-remove').first('hook')
        if fields.get('action') == 'removed':
            self.outcome('hook', 'done', 'autostart hook removed')
        elif fields.get('action') == 'left':
            why = fields.get('why', 'external')
            if why == 'not-placed':
                self.outcome('hook', 'skip', 'no autostart hook was placed by this installer')
            else:
                self.outcome('hook', 'skip', 'AUTOSTART HOOK LEFT IN PLACE: %s. To remove it by hand see '
                                             'docs/removal.md.' % _LEFT.get(why, why))
        else:
            self.outcome('hook', 'skip', 'no autostart hook to remove')

    def card(self):
        ui = self.ui
        if not self.options.blank_card:
            return self.outcome('card', 'skip', 'card left as it is (Android stays on it; --blank-card clears it)')
        card = cardlib.Card(self.phone, self.log, ui)
        try:
            size = card.info()
        except Refusal:
            return self.outcome('card', 'skip', 'no card in the phone')
        if size is None:
            raise Refusal('no-tool', 'The card cannot be blanked: sha256-file is not on the phone any more. Run '
                                     'without --blank-card and erase the card in a computer or let BB10 format it.')
        sector = card.first_sector()
        sd = sdcard_import.sdcard
        table = sd.parse_mbr(sector)
        if not table or sector[0x1B8:0x1BC] != sd.DISK_SIGNATURE.to_bytes(4, 'little'):
            raise Refusal('not-bb2droid-card', 'The card in the phone is not a bb2droid card; it is left alone. Run '
                                               'without --blank-card.')
        mib = size // cardlib.MIB
        starts = sorted({0} | {part['start_lba'] // 2048 for part in table
                               if part['sectors'] and part['start_lba'] % 2048 == 0
                               and part['start_lba'] // 2048 < mib})
        cardlib.confirm(ui, [
            'The microSD card in the phone: %d MiB, a bb2droid card.' % mib,
            'ERASED: the partition table and the start of every partition. Android, its user data and the files '
            'in the BB10 partition become unreachable. The rest of the card is not overwritten: data blocks stay '
            'readable with recovery tools until the card is formatted and filled.',
            'Afterwards the card is unformatted: let BB10 format it, or format it in a computer.'],
            'blank card %d MiB' % mib)
        card.stage()
        card.staged('unmount')
        for start in starts:
            card.zero(start)
        self.phone.must(STEP, 'unstage')
        self.outcome('card', 'done', 'card blanked (%d places zeroed)' % len(starts))


def status(phone, log, ui, options):
    """Read-only summary of what is on the phone."""
    answers = install.probe(phone, 'status', options)
    addon = answers['probe-addon']
    ui.say('root shell:        yes')
    ui.say('AutoRoot:          %s' % ('found' if answers['probe']['autoroot'] == '1' else 'NOT FOUND'))
    sizes_ok = all(answers['firmware'].get(name) == size for name, (size, _hash) in profile.FIRMWARE.items())
    ui.say('firmware files:    %s' % ('sizes of BB10 10.3.3.3216' if sizes_ok else 'NOT the supported build'))
    ui.say('card:              %s' % answers['probe-card']['node'])
    ui.say('battery:           %s %%' % answers['probe-battery']['pct'])
    ui.say('free space:        %s KiB' % answers['probe-space']['free_kb'])
    ui.say('installation:      %s' % {
        'absent': 'none', 'empty': 'none',
        'unmanaged': 'placed by the developer scripts (no manifest)',
        'managed': 'by this installer, manifest state %s' % addon['mstate']}[addon['state']])
    if addon['flow'] == '1':
        ui.say('                   a start of Android is in progress')
    if addon['lock'] == '1':
        ui.say('                   the installer lock is held (a run is active or was interrupted)')
    if answers['probe-legacy']['found'] == '1':
        ui.say('older layout:      PRESENT (hand-installed before the rename; the installer refuses to install)')
    hook = phone.must(HOOK, 'hook-probe').first('hook')
    ui.say('autostart hook:    %s' % {
        'noapp': 'stock app not found', 'absent': 'none',
        'file': {'placed': 'placed by this installer' + (' but CHANGED since' if hook.get('same') == '0' else ''),
                 'placing': 'being placed by this installer (interrupted)'}.get(
                     hook.get('record'), 'present, not placed by this installer')}[hook.get('found')])
    sticky = phone.must(STEP, 'sticky-check').first('sticky')
    ui.say('/var/rootdata:     sticky bit %s' % sticky.get('state'))
    left = leftovers(phone)
    ui.say('on the phone:      %s' % (', '.join(left) if left else 'nothing of bb2droid'))
    ui.say('other add-ons:     %s' % answers.get('probe-others', {}).get('count', '0'))
