# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""`bb2droid install`: the steps, in order.

Every step has the same shape: a read-only check of whether the phone already is as the step
would leave it (then the step is skipped, which is what makes a second run change nothing and
lets an interrupted run be continued), the action, a verification, and a record in the log and
in the manifest on the phone. The first step that has to act takes the lock, writes
`state=installing` and makes the off file; the last sets `state=installed`.

    probe      read-only: root shell, AutoRoot, firmware file sizes, card present, battery, free
               space, state of an earlier installation. Any refusal ends the run before a write.
    tools      the BB10 tools, the boot chooser scripts and the boot bundle (device-install.sh),
               then the secret key of the card markers, made on the phone
    firmware   SHA-256 of the two stock programs against the profile (needs sha256-file)
    sticky     the sticky bit on /var/rootdata
    card       partition and write the microSD card, after a typed confirmation. A card that
               already has the layout is updated: system and vendor are replaced, the partition
               table, the BB10 partition and the Android user data stay (--wipe-android-data
               also zeroes the start of the user data, which Android then formats at its next
               start; --wipe-data writes the whole card anew)
    wifi-bt    BB10's own Wi-Fi firmware, Wi-Fi calibration file, Bluetooth patch file and GPU
               microcode for chips of patch level 5, copied on the phone into the card's firmware
               area (MiB 1 to 3, outside every partition). They are checked against the profile
               there and never pass through the computer; one that is missing or differs is left
               out and said. The area's last slot is the boot chooser's marker key, copied there
               from the phone's own file for Android to take at its next start; an installation
               whose area lacks it, or holds another key, gets the area written again
    app        the Boot Chooser app (device-install.sh app). Not while the phone is locked: the
               stock app installer answers no install job then, so the run stops and says so
    hook       the autostart hook: an existing file is recorded and left alone; one is placed
               only with --with-autostart and only where there is none (a start count left by an
               earlier hook is deleted then)
    finish     state=installed; the chooser is turned back on (armed=0, so the first start from
               the app is a rehearsal) and its app service is started; then the chooser's own
               status is asked whether the service runs and the run folder is accepted
"""
import hashlib

from . import card as cardlib
from . import profile, release as releaselib, sdcard_import
from .transport import Refusal, StepFailed

STEP = ('phone/common.sh', 'phone/step.sh')
PROBE = ('phone/common.sh', 'phone/probe.sh')
RADIO = ('phone/common.sh', 'phone/firmware.sh')
AREA = (sdcard_import.sdcard.FIRMWARE_AREA_START, sdcard_import.sdcard.FIRMWARE_AREA_MIB)
AREA_ZERO_SHA256 = hashlib.sha256(bytes(AREA[1] * cardlib.MIB)).hexdigest()
LOCKED = ('The phone is locked. Its app installer installs nothing while the phone is locked, so the installation '
          'stopped before the Boot Chooser app; everything done so far is kept. Unlock the phone, keep it unlocked '
          'until the installer has finished, and run the same command again: it continues with the app.')
RESTART = ('The card was written with its BB10 partition unmounted: restart BB10 before the first start of Android. '
           'If BB10 offers to format the card, decline.')
# What a file that is not copied means for Android, per slot and state.
_RADIO_FILES = {'wifi-fw': 'the Wi-Fi firmware (/lib/firmware/bcm/firmware_bcm4334.bin)',
                'wifi-cal': 'the Wi-Fi calibration file (/lib/firmware/bcm/bcm_cfg_bcm4334_*.ini)',
                'bt-patch': 'the Bluetooth patch file (/lib/firmware/bluetooth/BCM_BCM4334_R044_Nevada.hcd)',
                'gpu-pm4p5': 'the GPU microcode for Adreno 225 chips of patch level 5 '
                             '(/usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw)'}
KEY_COPIED = ('The boot chooser\'s marker key was copied on the phone into the card\'s firmware area. Android takes '
              'it from there at its next start and can then confirm its starts to the boot chooser. The key did '
              'not pass through this computer.')
KEY_LOST = ('The boot chooser\'s marker key was not copied to the card: /var/addons/bb2droid/state/marker.key %s. '
            'Android cannot confirm its starts without it, so automatic start stops after max_fails starts.')
_KEY_STATES = {'missing': 'is not on the phone', 'differs': 'is not one line of 64 hex digits'}
_RADIO_STATES = {'missing': 'is not on the phone',
                 'differs': 'on the phone is not the one of BB10 10.3.3.3216 that the installer knows',
                 'unknown': 'could not be chosen: BB10 has no link, or links to more than one, in /var/wlan/'}
HOOK = ('phone/common.sh', '../bb10/autostart-hook/device-hook.sh')
DEVICE_INSTALL = '../bb10/boot-chooser/device-install.sh'
DEV_PHRASE = 'open to anyone with a cable'
DEV_LINES = ['The dev flavour starts Android with a root shell on the USB port, a debug ramdisk and input logging: '
             'the phone is then open to anyone with a cable.']


def access_lines(flavour, boot):
    """What a release opens on the USB port, as lines for the person; none for a standard release that opens
    nothing. flavour, boot: of a release.Release. The phrase DEV_PHRASE is asked for under these lines when its
    open_on_usb() holds."""
    if boot is None:        # a release from before release.json said it: by the flavour
        return list(DEV_LINES) if flavour == 'dev' else []
    opened = [text for said, text in (
        (boot['usb_root_shell'], 'a root shell on the USB port'),
        (boot['ramdisk_debug'], 'a debug ramdisk (adb as root, without asking for the computer\'s key)')) if said]
    if opened:
        return ['This release (%s flavour) starts Android with %s: the phone is then open to anyone with a cable.'
                % (flavour, ' and '.join(opened))]
    if flavour != 'dev':
        return []
    return ['This is a dev release without a root shell on the USB port and without a debug ramdisk. It has the dev '
            'flavour\'s hardware support (userdebug images, test hardware drivers); adb asks for each computer\'s '
            'key. SELinux is %s from boot, as its boot configuration says.' % boot['selinux']]

SHOW_MORE = ('Everything the phone answers is shown with --show-phone-output (in the window: More options, "Show '
             'what the phone answers"); run the same command again with it.')
LOCK_LEFT = 'The lock on the phone could not be released; the next run needs --break-lock.'
DATA_NOTE = ('Note: user data from a build with a different set of system apps (for example one that had Google '
             'apps) may keep Android from starting; --wipe-android-data erases only the Android user data.')


def release_lock(phone, ui):
    """Give the lock back; say so when it stays (the connection is gone, or the phone could not remove it)."""
    try:
        left = phone.script(STEP, 'unlock').failure() is not None
    except StepFailed:
        left = True
    if left:
        ui.say(LOCK_LEFT)


def probe(phone, purpose, options):
    """Run the read-only probe and refuse what cannot be installed on (or removed from). Returns the answers."""
    records = phone.script(PROBE)
    why = records.failure()
    if why == 'not-root':
        raise Refusal('not-root', 'The shell on the phone is not a root shell.')
    if why is not None:
        raise StepFailed(why, 'The probe failed on the phone: %s.' % why)
    answers = {name: fields for name, fields in records.all if name != 'probe-firmware'}
    answers['firmware'] = {fields['name']: int(fields['size']) for fields in records.each('probe-firmware')}
    for name in ('probe', 'probe-card', 'probe-battery', 'probe-space', 'probe-addon', 'probe-legacy'):
        if name not in answers:
            raise StepFailed('phone-script', 'The probe did not answer completely (%s).' % name)
    addon = answers['probe-addon']
    if addon['state'] == 'managed' and purpose != 'status' and phone.script(STEP, 'manifest-check').failure():
        raise Refusal('bad-manifest', 'The manifest on the phone is not one this installer wrote (a line or a path in '
                                      'it is not the installer\'s, or its permissions changed). Installation and '
                                      'removal follow the manifest, so nothing was changed. docs/removal.md lists '
                                      'what to remove by hand.')
    if purpose == 'install':
        if answers['probe'].get('autoroot') != '1':
            raise Refusal('autoroot', 'This phone does not look rooted with AutoRoot: /var/rootdata/install.sh, '
                                      '/proc/boot/pathtrust or /var/addons is missing.')
        for name, (size, _sha256) in profile.FIRMWARE.items():
            if answers['firmware'].get(name) != size:
                raise Refusal('firmware', 'Unsupported phone or firmware: /proc/boot/%s is not the file of BB10 '
                                          '10.3.3.3216 on a Classic SQC100-1. Nothing was changed.' % name)
        if answers['probe-legacy']['found'] != '0':
            raise Refusal('legacy', 'This phone carries an installation made by hand before the project was renamed '
                                    '(/var/addons/q20boot or the old app). The installer does '
                                    'not touch it and does not install next to it. Remove it with the scripts it '
                                    'was installed with, restart the phone, then run this command again.')
    if addon['state'] == 'unmanaged':
        raise Refusal('unmanaged', '/var/addons/bb2droid exists but has no manifest: it was placed by the developer '
                                   'scripts, not by this installer. Remove it with bb10/boot-chooser/device-remove.sh '
                                   '(docs/removal.md), then run this command again.')
    if addon['mstate'] == 'bad':
        raise Refusal('bad-manifest', 'The manifest on the phone is not one this installer wrote. Nothing was changed.')
    if purpose == 'install' and addon['flow'] == '1':
        raise Refusal('flow', 'The boot chooser is in the middle of starting Android. Cancel it in the app, or wait, '
                              'then run this command again.')
    if addon['lock'] == '1' and not options.break_lock and not options.dry_run and purpose != 'status':
        raise Refusal('locked', 'Another run of the installer holds the lock on the phone, or an earlier run was '
                                'interrupted. If no other run is active, add --break-lock.')
    if purpose == 'install':
        if answers['probe-card']['node'] != 'present':
            raise Refusal('no-card', 'There is no microSD card in the phone.')
        battery = answers['probe-battery']['pct']
        if 'battery' not in options.skip_check and (battery == 'unknown' or int(battery) < profile.MIN_BATTERY_PCT):
            raise Refusal('battery', 'The battery is at %s%%; the installer wants at least %d%%. Charge the phone. (If '
                                     'the level cannot be read and you know it is high: --skip-check battery.)'
                          % (battery, profile.MIN_BATTERY_PCT))
        free = answers['probe-space']['free_kb']
        if 'space' not in options.skip_check and (free == 'unknown' or int(free) < profile.MIN_FREE_KB):
            raise Refusal('space', 'Free space on the phone is %s KiB; the installer wants at least %d. (If it cannot '
                                   'be read and you know there is room: --skip-check space.)'
                          % (free, profile.MIN_FREE_KB))
    return answers


class Installer:
    def __init__(self, phone, log, ui, release, options, cache):
        self.phone = phone
        self.log = log
        self.ui = ui
        self.release = release
        self.options = options
        self.cache = cache
        self.dry = options.dry_run
        self.begun = False
        self.locked = False
        self.notes = []
        self.acted = []
        self.chooser = None         # what chooser-check answered, when finish ran
        self.radio = None           # Wi-Fi, Bluetooth and GPU files: {slot: state} as the phone answered
        self.unmounted = False      # this run unmounted the card's BB10 partition
        self.card_phrase = None     # the phrase the card step asks for (also known after a dry run that saw the card)
        self.card_lines = None      # what the card step shows before it asks for that phrase (known when the phrase is)
        self.followed = False       # `bb2droid go` goes on after this run: the advice on what to do next is left out

    # ---- bookkeeping ----
    def outcome(self, name, result):
        self.log.record('step', name=name, result=result)
        text = {'skip': 'already in place', 'done': 'done', 'would-act': 'would be done (dry run)'}[result]
        if name == 'firmware' and result == 'skip':
            text = 'is the supported build'
        self.ui.say('%-9s %s' % (name, text))
        if result != 'skip':
            self.acted.append(name)

    def begin(self):
        """The first change of a run: lock, manifest state=installing, off file."""
        if self.begun:
            return
        arguments = ('lock', 'break') if self.options.break_lock else ('lock',)
        records = self.phone.script(STEP, *arguments)
        why = records.failure()
        if why == 'locked':
            raise Refusal('locked', 'Another run of the installer holds the lock on the phone. If none is active, '
                                    'add --break-lock.')
        if why is not None:
            raise StepFailed(why, 'Could not take the lock on the phone: %s.' % why)
        self.locked = True
        self.phone.must(STEP, 'prepare', self.release.id, self.release.flavour)
        self.begun = True

    def unlock(self):
        if self.locked:
            self.locked = False
            release_lock(self.phone, self.ui)

    def pairs(self):
        return ['%s=%s' % (role, self.release.sha256(role)) for role in releaselib.PLACED]

    # ---- the run ----
    def run(self):
        ui = self.ui
        if not self.dry:
            if self.release.open_on_usb():
                cardlib.confirm(ui, access_lines(self.release.flavour, self.release.boot), DEV_PHRASE)
            elif not self.followed:     # `bb2droid go` has said it on its summary screen
                for line in access_lines(self.release.flavour, self.release.boot):
                    ui.say(line)
        ui.say('Looking at the phone (read-only) ...')
        self.answers = probe(self.phone, 'install', self.options)
        self.update = self.answers['probe-addon']['mstate'] == 'installed'
        others = self.answers.get('probe-others', {}).get('count', '0')
        if others != '0':
            ui.say('Note: %s other add-on(s) in /var/addons also run as root at every boot. They are not touched.'
                   % others)
        try:
            self.hook_precheck()
            for step in (self.step_tools, self.step_firmware, self.step_sticky, self.step_card, self.step_radio,
                         self.step_app, self.step_hook):
                step()
            if self.begun or self.answers['probe-addon']['mstate'] != 'installed':
                if self.dry:
                    self.outcome('finish', 'would-act')
                else:
                    self.begin()
                    self.phone.must(STEP, 'finish')
                    self.chooser = self.phone.must(STEP, 'chooser-check').first('chooser') or {}
                    self.outcome('finish', 'done')
            else:
                self.outcome('finish', 'skip')
        except Refusal as problem:
            if problem.why == 'phone-locked' and self.notes:
                ui.say('')
                ui.say('Done so far:')
                for note in self.notes:
                    ui.say('- ' + note)
            raise
        finally:
            self.unlock()
        self.report()

    # ---- tools ----
    def step_tools(self):
        records = self.phone.script(STEP, 'check-files', *self.pairs())
        states = [fields['state'] for fields in records.each('file')]
        if records.failure() is None and len(states) == len(releaselib.PLACED) and set(states) == {'ok'} \
                and records.first('check-files').get('state') == 'ok':
            return self.outcome('tools', 'skip')
        if self.dry:
            return self.outcome('tools', 'would-act')
        self.begin()
        phone, release = self.phone, self.release
        phone.must(STEP, 'stage')
        lines = []
        for role in releaselib.PLACED + ('settings.example',):
            data = release.data(role)
            phone.upload(role, data)
            lines.append('%s=%s:%d' % (role, release.sha256(role), len(data)))
            if role == 'sha256-file':
                lines.append('sha256-file.cksum=%d:%d' % (sdcard_import.cksum(data), len(data)))
        phone.upload('manifest', ('\n'.join(lines) + '\n').encode('ascii'))
        phone.must(STEP, 'pre-files', *self.pairs())
        if not phone.legacy(DEVICE_INSTALL, 'install', 'CHOOSER install OK'):
            raise StepFailed('phone-script', 'Placing the boot chooser failed on the phone. %s %s'
                             % (phone.reason(), SHOW_MORE))
        phone.must(STEP, 'done-files', *self.pairs())
        phone.must(STEP, 'marker-key')
        if self.update:
            # New tools or a new bundle have never run on this phone: the next start is a rehearsal again.
            phone.must(STEP, 'disarm')
            self.notes.append('The tools or the boot bundle changed, so the chooser is back to rehearsal mode '
                              '(armed=0). Rehearse once from the app, then arm it again.')
        self.outcome('tools', 'done')

    # ---- firmware ----
    def step_firmware(self):
        records = self.phone.script(STEP, 'firmware')
        why = records.failure()
        if why == 'no-tool' and self.dry:
            return self.outcome('firmware', 'would-act')
        if why is not None:
            raise StepFailed(why, 'The firmware files could not be hashed on the phone: %s.' % why)
        found = {fields['name']: (int(fields['size']), fields['sha256'])
                 for fields in records.each('firmware') if 'name' in fields}
        if found != profile.FIRMWARE:
            raise Refusal('firmware', 'Unsupported firmware: the stock programs under /proc/boot are not those of '
                                      'BB10 10.3.3.3216 on a Classic SQC100-1. The chooser was left turned off; '
                                      '`bb2droid uninstall` removes what was placed.')
        self.outcome('firmware', 'skip')

    # ---- sticky bit ----
    def step_sticky(self):
        records = self.phone.must(STEP, 'sticky-check')
        if records.first('sticky').get('state') == 'set':
            return self.outcome('sticky', 'skip')
        if self.dry:
            return self.outcome('sticky', 'would-act')
        self.begin()
        self.phone.must(STEP, 'sticky')
        self.outcome('sticky', 'done')

    # ---- card ----
    def step_card(self):
        ui, release = self.ui, self.release
        card = cardlib.Card(self.phone, self.log, ui)
        size = card.info()
        if size is None:
            if self.dry:
                return self.outcome('card', 'would-act')
            raise StepFailed('no-tool', 'sha256-file is not usable on the phone.')
        ui.say('Reading the release images to plan the card (%d MiB card) ...' % (size // cardlib.MIB))
        plan = sdcard_import.build_plan(size, release.image('system.img', self.cache, ui.say),
                                        release.image('vendor.img', self.cache, ui.say))
        if plan is None:
            raise Refusal('small-card', 'The card (%d MiB) is too small: the layout needs the BB10 partition, system, '
                                        'vendor and at least 1 GiB for user data.' % (size // cardlib.MIB))
        runs = plan['runs']
        table = runs[0]
        self.log.record('card-plan', runs=len(runs), mib=sum(run['mib'] for run in runs))
        card.first_sector()
        found = card.classify(sdcard_import.sdcard.make_mbr(plan['layout']))
        self.log.record('card-found', **{'class': found, 'bytes': size})
        recorded = self.phone.must(STEP, 'card-state').first('card-manifest')
        hashes = (table['sha256'], plan['sources']['system']['sha256'], plan['sources']['vendor']['sha256'])
        # A card that already has this layout keeps its partition table and its BB10 partition. System and vendor
        # are compared and, where they differ, replaced. The Android user data stays too, unless
        # --wipe-android-data asks for its first MiB to be zeroed (the last run of the plan; Android formats a
        # user-data partition that starts with zeros at its next start).
        keep_table = found == 'same' and recorded['state'] != 'writing' and not self.options.wipe_data
        keep_data = keep_table and not self.options.wipe_android_data
        if keep_data and recorded.get('cert', 'none') not in ('none', release.cert):
            raise Refusal('cert', 'The Android images of this release are signed with another certificate than the '
                                  'ones on the card. Android cannot use the existing user data with them. To install '
                                  'anyway, add --wipe-android-data (erases only the Android user data; the BB10 '
                                  'partition of the card and its files are kept) or --wipe-data (erases the whole '
                                  'card, the BB10 partition included).')
        (data_run,) = [run for run in runs if run['what'].split()[0] == 'p4']
        (data_part,) = [part for part in plan['layout']['partitions'] if part['n'] == 4]
        if keep_table:
            candidates = [run for run in runs if run['what'].split()[0] in ('mbr', 'system', 'vendor')]
            if not keep_data:
                candidates.append(data_run)
        else:
            candidates = runs
        holds_data = False
        if keep_table or recorded['state'] == 'writing':
            ui.say('Reading the card back to see what is already on it ...')
            on_card = card.hashes(candidates + ([data_run] if keep_data else []))
            need = [run for run in candidates if on_card.get(run['id']) != run['sha256']]
            holds_data = keep_data and on_card.get(data_run['id']) != data_run['sha256']
        else:
            need = candidates
        if not need:
            if recorded['state'] == 'written' and (recorded['mbr'], recorded['system'], recorded['vendor']) == hashes \
                    and recorded.get('cert') == release.cert:
                return self.outcome('card', 'skip')
            if self.dry:
                return self.outcome('card', 'would-act')
            self.begin()
            self.phone.must(STEP, 'card-done', *(hashes + (release.cert,)))
            return self.outcome('card', 'done')
        erase_data = keep_table and data_run in need
        replaced = sum(run['mib'] for run in need if run is not data_run)
        mib = size // cardlib.MIB
        if erase_data:
            self.card_phrase = 'erase android data %d MiB' % data_part['mib']
        elif keep_table:
            self.card_phrase = 'update card %d MiB' % mib
        else:
            self.card_phrase = 'erase card %d MiB' % mib
        if erase_data:
            self.card_lines = [
                'The microSD card in the phone: %d MiB, %s.' % (mib, card.describe(found)),
                'ERASED: the Android user data (partition 4, %d MiB): the apps installed in Android, their data, '
                'accounts and settings, and the files kept in Android. Android formats the partition at its next '
                'start.' % data_part['mib'],
                'REPLACED: the Android system and vendor partitions (%d MiB are written).' % replaced,
                'KEPT: the partition table and the BB10 partition of the card with the files BB10 stored there.']
        elif keep_table:
            self.card_lines = [
                'The microSD card in the phone: %d MiB, %s.' % (mib, card.describe(found)),
                'REPLACED: the Android system and vendor partitions (%d MiB are written).' % replaced,
                'KEPT: the BB10 partition of the card and the Android user data.'] + ([DATA_NOTE] if holds_data else [])
        else:
            self.card_lines = [
                'The microSD card in the phone: %d MiB, %s.' % (mib, card.describe(found)),
                'ERASED: THE WHOLE CARD. Every partition and every file on it is lost, including photos and '
                'other files BB10 stored there and the user data of an earlier Android installation.',
                'Copy anything you need off the card before you continue.']
        if self.dry:
            ui.say('  card: %s; %d MiB would be written%s' % (
                card.describe(found), sum(run['mib'] for run in need),
                '; the Android user data (%d MiB) would be erased' % data_part['mib'] if erase_data else ''))
            if holds_data:
                ui.say('  ' + DATA_NOTE)
            return self.outcome('card', 'would-act')
        cardlib.confirm(ui, self.card_lines, self.card_phrase)
        self.begin()
        card.stage()
        self.phone.must(STEP, 'card-begin', *(hashes + (('update',) if keep_table else ())))
        self.unmounted = True
        card.write(plan, need, keep_table=keep_table)
        self.phone.must(STEP, 'card-done', *(hashes + (release.cert,)))
        self.phone.must(STEP, 'unstage')
        if not keep_table or table in need:
            self.notes.append('The card has a new partition table: restart BB10 before the first start of Android. '
                              'If BB10 offers to format the card, decline.')
        else:
            self.notes.append(RESTART)
        if not keep_table or data_run in need:
            self.notes.append('The Android user data is blank: the first start of Android formats it, which makes '
                              'that start longer, and ends in the setup wizard.')
        self.outcome('card', 'done')

    # ---- Wi-Fi, Bluetooth and GPU files ----
    def step_radio(self):
        """BB10's own Wi-Fi, Bluetooth and GPU files, and the boot chooser's marker key, into the card's firmware
        area, copied on the phone."""
        pins = profile.radio_pins()
        records = self.phone.script(RADIO, 'check', *pins)
        why = records.failure()
        if why == 'no-tool' and self.dry:
            return self.outcome('wifi-bt', 'would-act')
        if why is not None:
            raise StepFailed(why, 'The Wi-Fi, Bluetooth and GPU files could not be checked on the phone: %s.' % why)
        self.radio = dict((fields['name'], fields['state']) for fields in records.each('fw-file'))
        found = records.first('fw-check') or {}
        recorded = self.phone.must(STEP, 'fw-state').first('fw-manifest') or {}
        # The image is made only of files that match the profile and of the marker key, whose hash is in the header,
        # so equal headers mean equal images; the card's area read back now must still be the image written then.
        # An area written before the key had a slot, or for another key, has another header and is written again.
        if recorded.get('state') == 'written' and recorded.get('header') == found.get('header') \
                and recorded.get('area') == found.get('area'):
            return self.outcome('wifi-bt', 'skip')
        if self.dry:
            return self.outcome('wifi-bt', 'would-act')
        self.begin()
        card = cardlib.Card(self.phone, self.log, self.ui)
        sd = sdcard_import.sdcard
        sector = card.first_sector()
        table = sd.parse_mbr(sector) or []
        starts = [part['start_lba'] for part in table if part['sectors']]
        if sector[0x1B8:0x1BC] != sd.DISK_SIGNATURE.to_bytes(4, 'little') or not starts \
                or min(starts) < (AREA[0] + AREA[1]) * 2048:
            raise StepFailed('not-bb2droid-card', 'The card does not have the bb2droid layout, so its firmware area '
                                                  'was not written. Run the command again.')
        card.stage()
        composed = self.phone.must(RADIO, 'compose', *pins)
        self.radio = dict((fields['name'], fields['state']) for fields in composed.each('fw-file'))
        image = composed.first('fw-compose')
        self.phone.must(STEP, 'fw-begin', image['header'], image['area'])
        self.unmounted = True
        if card.staged('area ' + image['area']).first('card-area') is None:
            raise StepFailed('readback', 'The firmware area of the card could not be written.')
        self.phone.must(STEP, 'fw-done', image['header'], image['area'])
        self.phone.must(STEP, 'unstage')
        if self.radio.get(profile.KEY_SLOT) == 'ok':
            self.notes.append(KEY_COPIED)
        if RESTART not in self.notes and not any('new partition table' in note for note in self.notes):
            self.notes.append(RESTART)
        self.outcome('wifi-bt', 'done')

    def radio_notes(self, acted):
        """What the states of the Wi-Fi, Bluetooth and GPU files mean for Android."""
        states = self.radio or {}
        if not states:
            return []
        lost = [(slot, states.get(slot, 'missing')) for slot in profile.RADIO_SLOTS if states.get(slot) != 'ok']
        notes = []
        if acted and not lost:
            notes.append('Wi-Fi, Bluetooth and GPU: BB10\'s own firmware files were copied on the phone into the '
                         'card\'s firmware area. They did not pass through this computer.')
        for slot, state in lost:
            if slot == 'gpu-pm4p5':
                # used only with a chip id of patch level 5 (a test aid), never with the Classic's default
                text = '%s %s, so it was not copied.' % (_RADIO_FILES[slot], _RADIO_STATES[state])
                notes.append(text[0].upper() + text[1:] + ' This has no effect on this phone\'s GPU unless the '
                             'kernel switch board_q20_gpu.chipid is changed from its default to give patch level 5.')
                continue
            effect = ('Wi-Fi will not work in Android' if slot != 'bt-patch' else
                      'Bluetooth in Android runs without its patch file, on the chip\'s own firmware (how well that '
                      'works is not known)')
            text = '%s: %s %s.' % (effect, _RADIO_FILES[slot], _RADIO_STATES[state])
            if slot == 'wifi-cal' and state == 'differs':
                text += (' This phone may be another hardware variant, which needs a calibration file the installer '
                         'does not know yet; please report it (docs/install.md, "Filing an issue").')
            notes.append(text)
        # (a dry run reads the phone before the tools step has made the key)
        key = states.get(profile.KEY_SLOT, 'ok')
        if key != 'ok' and not self.dry:
            notes.append(KEY_LOST % _KEY_STATES.get(key, 'could not be read'))
        return notes

    # ---- app ----
    def phone_lock(self):
        """locked, unlocked or unknown: the phone's own lock, which the stock app installer waits for."""
        return (self.phone.must(STEP, 'phone-lock').first('phone-lock') or {}).get('state', 'unknown')

    def step_app(self):
        asset = self.release.assets['boot-chooser.bar']
        identity = '%s:%d' % (asset['sha256'], asset['size'])
        records = self.phone.must(STEP, 'app-check', identity)
        state = records.first('app').get('state')
        if state == 'current':
            return self.outcome('app', 'skip')
        phone = self.phone
        if state == 'unrecorded':
            # an earlier run installed this app and was interrupted before it wrote the record
            if self.dry:
                return self.outcome('app', 'would-act')
            self.begin()
            phone.must(STEP, 'app-record')
            return self.outcome('app', 'done')
        # The stock app installer answers no install job while the phone is locked (seen on a phone: no result in
        # 180 s, twice; the same file installed within seconds once the phone was unlocked). Ask before anything is
        # sent, so that a locked phone ends the run with a clear message and nothing half done.
        lock = self.phone_lock()
        if self.dry:
            if lock == 'locked':
                self.notes.append('The phone is locked: unlock it before you install, or the installation stops '
                                  'before the app.')
            return self.outcome('app', 'would-act')
        if lock == 'locked':
            raise Refusal('phone-locked', LOCKED)
        if lock == 'unknown':
            self.ui.say('  (whether the phone is locked could not be read; if this step fails, unlock the phone)')
        self.begin()
        phone.must(STEP, 'stage')
        phone.upload('boot-chooser.bar', self.release.data('boot-chooser.bar'))
        phone.upload('manifest', ('boot-chooser.bar=%s\napp.dname=%s\napp.pkgid=%s\n'
                                  % (identity, asset['dname'], asset['package_id'])).encode('ascii'))
        if not phone.legacy(DEVICE_INSTALL, 'app', 'CHOOSER app OK'):
            if self.phone_lock() == 'locked':
                raise StepFailed('phone-locked', 'The phone locked itself while the Boot Chooser app was being '
                                                 'installed, and its app installer gave no answer. ' + LOCKED)
            raise StepFailed('phone-script', 'Installing the Boot Chooser app failed on the phone (the stock '
                                             'installer accepts an unsigned app only on a phone rooted with '
                                             'AutoRoot). %s %s' % (phone.reason(), SHOW_MORE))
        phone.must(STEP, 'app-record')
        self.outcome('app', 'done')

    # ---- autostart hook ----
    def hook_precheck(self):
        if not self.options.with_autostart:
            return
        if 'autostart-hook' not in self.release.assets:
            raise Refusal('no-hook-asset', 'This release has no autostart hook for the chosen flavour; run without '
                                           '--with-autostart.')
        if self.phone.must(HOOK, 'hook-probe').first('hook').get('found') == 'noapp':
            raise Refusal('noapp', 'The stock app the autostart hook lives in (sys.smartcardnfcdriver) was not '
                                   'found exactly once on this phone; run without --with-autostart.')

    def step_hook(self):
        state = self.phone.must(HOOK, 'hook-probe').first('hook')
        found, record, same = state.get('found'), state.get('record'), state.get('same')
        without = ('No autostart hook was placed. After every restart of the phone, open BlackBerry World once: '
                   'that starts the root boot chain and with it the boot chooser.')
        if found == 'file':
            if record == 'placed' and same != '0':
                return self.outcome('hook', 'skip')
            if record == 'placed':
                self.notes.append('The autostart hook file is not the one this installer placed any more. It was '
                                  'left alone and will also be left alone by uninstall.')
                return self.outcome('hook', 'skip')
            if record == 'external':
                self.notes.append('An autostart hook that this installer did not place is on the phone. It was left '
                                  'alone and uninstall will leave it too.')
                return self.outcome('hook', 'skip')
            if record == 'placing':
                # an earlier run was interrupted while it placed this file: finish that
                if 'autostart-hook' in self.release.assets:
                    return self.place_hook()
                return self.outcome('hook', 'skip')
            action = ('hook-note',)
            self.notes.append('An autostart hook that this installer did not place is on the phone. It was left '
                              'alone and uninstall will leave it too.')
        elif self.options.with_autostart and found == 'absent':
            return self.place_hook()
        else:
            self.notes.append(without)
            if record == 'none':
                return self.outcome('hook', 'skip')
            action = ('hook-note',)
        if self.dry:
            return self.outcome('hook', 'would-act')
        self.begin()
        self.phone.must(HOOK, *action)
        self.outcome('hook', 'done')

    def place_hook(self):
        if self.dry:
            return self.outcome('hook', 'would-act')
        self.begin()
        self.phone.must(STEP, 'stage')
        self.phone.upload('libslog2.so.1', self.release.data('autostart-hook'))
        self.phone.must(HOOK, 'hook-place', self.release.sha256('autostart-hook'))
        self.phone.must(STEP, 'unstage')
        self.notes.append('The autostart hook was placed. After three starts of BB10 in a row that did not keep '
                          'running for ten minutes, it stops starting the boot chooser; holding Volume Down while '
                          'BB10 comes up skips it once (bb10/autostart-hook/README.md). This failsafe has not yet '
                          'run on a phone. Leave the chooser dialog at boot and automatic start of Android off (the default).')
        self.outcome('hook', 'done')

    # ---- end ----
    def report(self):
        ui = self.ui
        ui.say('')
        if self.dry:
            for note in self.radio_notes(False) + self.notes:
                ui.say('- ' + note)
            ui.say('Dry run: nothing was changed on the phone or the card.')
            return
        if not self.acted:
            ui.say('Nothing to do: release %s (%s) is installed and unchanged.' % (self.release.id, self.release.flavour))
        else:
            ui.say('Installed release %s (%s).' % (self.release.id, self.release.flavour))
        for note in self.radio_notes('wifi-bt' in self.acted) + self.notes:
            ui.say('- ' + note)
        chooser = self.chooser or {}
        if chooser.get('rundir') == 'bad':
            ui.say('- WARNING: the boot chooser does not accept its run folder /var/rootdata/bb2droid, so a start of '
                   'Android would stop before the handoff. As root on the phone, see what it says:')
            ui.say('    sh /var/addons/bb2droid/data/boot-chooser.sh status')
        if chooser.get('serve') == 'off':
            ui.say('- The boot chooser was turned off before this run and was left off; the Boot Chooser app cannot '
                   'reach it. To turn it on, as root on the phone, then restart the phone:')
            ui.say('    sh /var/addons/bb2droid/data/boot-chooser.sh enable')
        elif chooser.get('serve') == 'stopped':
            ui.say('- The service the Boot Chooser app talks to did not start now. It starts at every start of BB10: '
                   'restart the phone before you use the app.')
        if self.followed:
            return
        ui.say('- Start Android from the Boot Chooser app on the BB10 home screen%s. A new installation is in '
               'rehearsal mode (armed=0): the first start does everything except the handoff and undoes it. When '
               'the rehearsal passed, arm it as root on the phone:'
               % (' (its service is running)' if chooser.get('serve') == 'running' else ''))
        ui.say('    sh /var/addons/bb2droid/data/boot-chooser.sh set armed 1')
        ui.say('- To keep the phone on BB10: sh /var/addons/bb2droid/data/boot-chooser.sh disable')
        ui.say('- To remove everything: bb2droid uninstall')
