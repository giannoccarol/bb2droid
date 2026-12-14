# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Writing the microSD card through the phone. The card never leaves the phone and no disk of the
computer is ever named: the only device is the constant in installer/phone/card.sh.

Order of a write, chosen so that an interruption at any point leaves a card that nothing takes
for a finished one:
  1. the manifest on the phone records `card state=writing`;
  2. the card's BB10 partition is unmounted;
  3. the first MiB (which holds the partition table) is overwritten with zeros (not when the card
     already has this table and its user data is kept: see Card.write);
  4. every range of the plan that the card does not hold yet is sent, lowest position first,
     each as one sequential stream; the phone reads each range back and compares its SHA-256;
  5. the first MiB with the partition table is written last;
  6. the manifest records `card state=written`.
A second run reads the ranges back first and sends only those that differ, so it continues
where the first one stopped.

Nothing is written before the user has typed a phrase that states what is erased.
"""
import hashlib

from . import sdcard_import
from .transport import STAGE, Refusal, StepFailed

MIB = 1 << 20
CARD_SCRIPT = ('phone/common.sh', 'phone/card.sh')
STEP_SCRIPT = ('phone/common.sh', 'phone/step.sh')
ZERO_MIB_SHA256 = hashlib.sha256(bytes(MIB)).hexdigest()
PROMPT = 'To continue, type exactly:  '      # what confirm() says before it reads; `bb2droid go` looks for it
_STAGED = 'sh %s/card.sh ' % STAGE


def confirm(ui, lines, phrase):
    """Show what is about to be erased and read the phrase. No option and no variable skips this."""
    for line in lines:
        ui.say(line)
    ui.say(PROMPT + phrase)
    if ui.ask() != phrase:
        raise Refusal('not-confirmed', 'Not confirmed. Nothing was written to the card.')


class Card:
    def __init__(self, phone, log, ui):
        self.phone = phone
        self.log = log
        self.ui = ui
        self.bytes = None
        self.sector = None

    # ---- reading (nothing is written, nothing is staged) ----
    def info(self):
        """Size of the card in bytes, or None when sha256-file is not on the phone yet."""
        records = self.phone.script(CARD_SCRIPT, 'info')
        why = records.failure()
        if why == 'no-tool':
            return None
        if why == 'no-card':
            raise Refusal('no-card', 'There is no microSD card in the phone.')
        if why is not None:
            raise StepFailed(why, 'The card could not be read: %s.' % why)
        self.bytes = int(records.first('card')['bytes'])
        return self.bytes

    def first_sector(self):
        status, output = self.phone.run('sh -s mbr', self.phone.text(*CARD_SCRIPT))
        start = output.find(b'B2D-SECTOR\n')
        sector = output[start + 11:start + 523]
        if status != 0 or start < 0 or len(sector) != 512 or not output[start + 523:].startswith(b'\nB2D-SECTOR-END'):
            raise StepFailed('read', 'The first sector of the card could not be read.')
        self.sector = sector
        return sector

    def classify(self, expected_mbr):
        """same: our table for this card size; other-layout: our signature, another table; blank; foreign."""
        sector = self.sector
        if sector == expected_mbr:
            return 'same'
        if sector == bytes(512):
            return 'blank'
        if sector[510:512] == b'\x55\xaa' and sector[0x1B8:0x1BC] == sdcard_import.sdcard.DISK_SIGNATURE.to_bytes(4, 'little'):
            return 'other-layout'
        return 'foreign'

    def describe(self, found):
        text = {'same': 'a bb2droid card with this layout',
                'other-layout': 'a bb2droid card with another layout',
                'blank': 'no partition table',
                'foreign': 'a card that was not made by bb2droid'}[found]
        table = sdcard_import.sdcard.parse_mbr(self.sector)
        if table and found != 'same':
            text += ' (partition types: %s)' % ' '.join('%02x' % part['type'] for part in table)
        return text

    def hashes(self, runs):
        """{run id: SHA-256 of what the card holds there}."""
        found = {}
        for start in range(0, len(runs), 40):
            arguments = []
            for run in runs[start:start + 40]:
                arguments += [str(run['id']), str(run['dev_mib']), str(run['mib'])]
            records = self.phone.must(CARD_SCRIPT, 'hash', *arguments)
            for fields in records.each('card-range'):
                found[int(fields['id'])] = fields['sha256']
        return found

    # ---- writing ----
    def stage(self):
        self.phone.must(STEP_SCRIPT, 'stage')
        self.phone.upload('card.sh', self.phone.text(*CARD_SCRIPT))
        self.phone.must(STEP_SCRIPT, 'trust-stage', 'card.sh')

    def staged(self, operation):
        status, output = self.phone.run(_STAGED + operation)
        records = self.phone.answer(status, output)
        why = records.failure()
        if why == 'mounted':
            raise Refusal('mounted', 'The card is in use by BB10 and could not be unmounted. Close what uses it '
                                     '(file manager, camera, media) and run the command again.')
        if why is not None or status != 0:
            raise StepFailed(why or 'phone-script', 'The card writer failed on the phone: %s.' % (why or 'no answer'))
        return records

    def put(self, dev_mib, mib, sha256, chunks):
        status, output = self.phone.stream('%sput %d %d %s' % (_STAGED, dev_mib, mib, sha256), chunks)
        records = self.phone.answer(status, output)
        why = records.failure()
        done = records.first('card-put')
        if why is not None or status != 0 or not done or done.get('result') != 'ok':
            raise StepFailed(why or 'phone-script', 'Writing the card failed at MiB %d: %s. Run the command again: '
                                                    'it continues with the ranges that are not on the card yet.'
                             % (dev_mib, why or 'no answer'))

    def zero(self, dev_mib):
        self.put(dev_mib, 1, ZERO_MIB_SHA256, [bytes(MIB)])

    def write(self, plan, runs, keep_table=False):
        """Steps 2 to 5 of the order above. `runs`: the runs of the plan to send.

        keep_table: the card already has this partition table and its BB10 partition and user data are being
        kept. The table is then not zeroed first (a card without a table would be taken for an empty one by
        the next run, which would then offer to erase it), and it is written only if it is among `runs`."""
        sd = sdcard_import.sdcard
        table = plan['runs'][0]
        body = sorted((run for run in runs if run['id'] != 0), key=lambda run: run['dev_mib'])
        with_table = not keep_table or any(run['id'] == 0 for run in runs)
        total = sum(run['mib'] for run in body) + (0 if keep_table else 1) + (1 if with_table else 0)
        self.staged('unmount')
        sent = 0
        if not keep_table:
            self.zero(0)
            sent = 1
        files = {}
        try:
            for run in body:
                self.put(run['dev_mib'], run['mib'], run['sha256'], sd.run_bytes(plan, run, files))
                sent += run['mib']
                self.ui.say('  card: %d of %d MiB written and read back' % (sent, total))
        finally:
            for image in files.values():
                image.close()
        if with_table:
            self.put(0, 1, table['sha256'], sd.run_bytes(plan, table, {}))
            self.ui.say('  card: partition table written')
