#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of the audio configuration of the CAF audio HAL (Q20_AUDIO_HAL=caf). Run by run.sh.

Checks the files of ../ against the mixer controls of the kernel's sound card q20-classic-snd, kept in
q20-classic-snd-controls.txt (made from `audio-tone ctl list` on a phone, see --controls-from below):

  mixer_paths.xml   every control name exists on the card; every enumerated value is one of the
                    control's items; every integer is inside the control's range and a boolean is 0 or
                    1; every value is given for every channel of the control (no id= attribute);
                    the top-level values switch everything off (first item, 0, lowest gain) and cover
                    every control a path uses; a gain may be raised only in a path and only up to its
                    cap (RX5 Digital Volume 84 = 0 dB, LINEOUT2/4 Volume 8, the value BB10 leaves);
                    only the paths "speaker" and "deep-buffer-playback" exist, with the settings that
                    played on the phone; no voice, Bluetooth, FM or other DSP port control appears.
  audio_platform_info.xml
                    only the primary output's use case may open a PCM device, and only device 0; an
                    alias names an output device and a path that exists.
  primary_audio_policy_configuration.xml
                    the primary module offers the speaker only, one 48 kHz stereo 16-bit output, no
                    input.
  device.mk, BoardConfig.mk, android/patches
                    the dev flavour builds the CAF HAL and installs the three files, standard builds
                    the stub; the voice-call switch is set, no feature switch or low-latency primary
                    output is, and the patch that provides the switch is in the series.

Every check is also run against altered copies, which it must refuse.

  python3 -I test_audio.py --controls-from <audio-tone ctl list output>
prints the control list in the format of q20-classic-snd-controls.txt (header lines not included).

No phone, no Android source tree, no network.
"""
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIO = os.path.dirname(HERE)
DEVICE = os.path.dirname(AUDIO)
ROOT = os.path.abspath(os.path.join(DEVICE, '..', '..', '..', '..'))
CONTROLS = os.path.join(HERE, 'q20-classic-snd-controls.txt')
MIXER_PATHS = os.path.join(AUDIO, 'mixer_paths.xml')
PLATFORM_INFO = os.path.join(AUDIO, 'audio_platform_info.xml')
POLICY = os.path.join(AUDIO, 'primary_audio_policy_configuration.xml')
PATCH = 'hardware_qcom-caf_msm8960_audio-q20-voice-call-switch.patch'

# The highest value a path may set; every other gain stays at its lowest.
GAIN_CAPS = {'RX5 Digital Volume': 84, 'LINEOUT2 Volume': 8, 'LINEOUT4 Volume': 8}
GAIN = re.compile(r'(Volume|Gain)$')
# The paths, and the settings that played tones on the phone (gains are checked against the caps).
PATHS = {
    'deep-buffer-playback': {'SLIMBUS_0_RX Audio Mixer MultiMedia1': '1'},
    'speaker': {'RX5 MIX1 INP1': 'RX1', 'RX6 DSM MUX': 'DSM_INV'},
}
# The one control on the audio DSP side this file may name; everything else is the codec's.
DSP_CONTROL = 'SLIMBUS_0_RX Audio Mixer MultiMedia1'
DSP_SIDE = re.compile(r'Audio Mixer|Port Mixer|Voice|VoLTE|Voip|Stub|_Tx Mixer|^MultiMedia\d|^HDMI|RX Volume|'
                      r'EQ |SRS|EC_REF|VOC_EXT|_HL Switch|Slowtalk|TTY|INTERNAL|AFE|AUX_PCM|SEC_|PRI_|MI2S|'
                      r'SLIMBUS_[1-9]')
# Use cases of hal/msm8960/platform.c that audio_platform_info.xml can name (usecase_name_index).
USE_CASES = (
    'USECASE_AUDIO_PLAYBACK_DEEP_BUFFER USECASE_AUDIO_PLAYBACK_LOW_LATENCY USECASE_AUDIO_PLAYBACK_MULTI_CH '
    'USECASE_AUDIO_PLAYBACK_OFFLOAD USECASE_AUDIO_RECORD USECASE_AUDIO_RECORD_COMPRESS '
    'USECASE_AUDIO_RECORD_LOW_LATENCY USECASE_AUDIO_PLAYBACK_FM USECASE_AUDIO_HFP_SCO USECASE_AUDIO_HFP_SCO_WB '
    'USECASE_VOICE_CALL USECASE_VOICE2_CALL USECASE_VOLTE_CALL USECASE_QCHAT_CALL USECASE_VOWLAN_CALL '
    'USECASE_COMPRESS_VOIP_CALL USECASE_INCALL_REC_UPLINK USECASE_INCALL_REC_DOWNLINK '
    'USECASE_INCALL_REC_UPLINK_AND_DOWNLINK USECASE_INCALL_REC_UPLINK_COMPRESS '
    'USECASE_INCALL_REC_DOWNLINK_COMPRESS USECASE_INCALL_REC_UPLINK_AND_DOWNLINK_COMPRESS '
    'USECASE_INCALL_MUSIC_UPLINK USECASE_INCALL_MUSIC_UPLINK2 USECASE_AUDIO_SPKR_CALIB_RX '
    'USECASE_AUDIO_SPKR_CALIB_TX USECASE_AUDIO_PLAYBACK_AFE_PROXY USECASE_AUDIO_RECORD_AFE_PROXY').split()
PRIMARY_USE_CASE = 'USECASE_AUDIO_PLAYBACK_DEEP_BUFFER'
# Output devices the HAL can pick for the codec, as the alias table may name them.
OUTPUT_DEVICES = ('SND_DEVICE_OUT_HANDSET', 'SND_DEVICE_OUT_SPEAKER_REVERSE', 'SND_DEVICE_OUT_HEADPHONES',
                  'SND_DEVICE_OUT_SPEAKER_AND_HEADPHONES')


class Refused(Exception):
    pass


# ---------------------------------------------------------------- the card's controls

class Control:
    def __init__(self, kind, name, count, low=None, high=None, items=()):
        self.kind, self.name, self.count = kind, name, count
        self.low, self.high, self.items = low, high, tuple(items)

    def check(self, value):
        """The value as the HAL would write it, or Refused."""
        if self.kind == 'ENUMERATED':
            if value not in self.items:
                raise Refused('%r is not an item of %r (%s)' % (value, self.name, ', '.join(self.items)))
            return value
        if not re.fullmatch(r'-?\d+', value):
            raise Refused('%r: %r is not an integer' % (self.name, value))
        number = int(value)
        low, high = (0, 1) if self.kind == 'BOOLEAN' else (self.low, self.high)
        if not low <= number <= high:
            raise Refused('%r: %d is outside %d..%d' % (self.name, number, low, high))
        return number

    def off(self):
        return self.items[0] if self.kind == 'ENUMERATED' else (0 if self.kind == 'BOOLEAN' else self.low)


def load_controls(path=CONTROLS):
    controls = {}
    with open(path, encoding='utf-8') as source:
        for number, line in enumerate(source, 1):
            line = line.rstrip('\n')
            if not line or line.startswith('#'):
                continue
            fields = line.split('\t')
            kind = fields[0]
            try:
                if kind == 'BOOLEAN' and len(fields) == 3:
                    control = Control(kind, fields[1], int(fields[2]))
                elif kind == 'INTEGER' and len(fields) == 5:
                    control = Control(kind, fields[1], int(fields[2]), int(fields[3]), int(fields[4]))
                elif kind == 'ENUMERATED' and len(fields) == 4:
                    control = Control(kind, fields[1], int(fields[2]), items=fields[3].split('|'))
                else:
                    raise ValueError(line)
            except ValueError:
                raise Refused('%s:%d: malformed line' % (path, number))
            if control.name in controls:
                raise Refused('%s:%d: %r listed twice' % (path, number, control.name))
            controls[control.name] = control
    return controls


LISTING = re.compile(r"^AUDIOTONE ctl numid=\d+ iface=MIXER name='([^'\t]*)' index=0 device=\d+ subdevice=\d+ "
                     r"type=(BOOLEAN|INTEGER|ENUMERATED) access=\S+ count=(\d+) (.*)$")


def controls_from_listing(text):
    """Lines of the control list from the output of `audio-tone ctl list`."""
    out = []
    for line in text.splitlines():
        if not line.startswith('AUDIOTONE ctl numid='):
            continue
        found = LISTING.match(line)
        if not found:
            raise Refused('unexpected listing line: %s' % line)
        name, kind, count, rest = found.groups()
        if kind == 'ENUMERATED':
            items = re.fullmatch(r"items=\d+ names=(.*)", rest)
            names = re.findall(r"'([^'|]*)'", items.group(1)) if items else []
            if not names:
                raise Refused('no items: %s' % line)
            out.append('\t'.join((kind, name, count, '|'.join(names))))
        elif kind == 'INTEGER':
            ranges = re.match(r'min=(-?\d+) max=(-?\d+)', rest)
            if not ranges:
                raise Refused('no range: %s' % line)
            out.append('\t'.join((kind, name, count) + ranges.groups()))
        else:
            out.append('\t'.join((kind, name, count)))
    return out


# ---------------------------------------------------------------- mixer_paths.xml

def check_mixer_paths(root, controls):
    """Refused for the first problem of a parsed mixer_paths.xml; else the paths as {name: {control: value}}."""
    if root.tag != 'mixer':
        raise Refused('the root element is %r, not mixer' % root.tag)

    def setting(element, where):
        if element.tag != 'ctl':
            raise Refused('%s: unexpected element %r' % (where, element.tag))
        if set(element.attrib) != {'name', 'value'}:
            raise Refused('%s: a ctl has the attributes %s (name and value only; a value is for every channel)'
                          % (where, sorted(element.attrib)))
        name = element.get('name')
        if name not in controls:
            raise Refused('%s: the card has no control %r' % (where, name))
        control = controls[name]
        value = control.check(element.get('value'))
        if name != DSP_CONTROL and DSP_SIDE.search(name):
            raise Refused('%s: %r is a control of the audio DSP or of voice, not of the speaker' % (where, name))
        return name, value

    defaults, paths = {}, {}
    for element in root:
        if element.tag == 'path':
            path = element.get('name')
            if path in paths:
                raise Refused('path %r defined twice' % path)
            paths[path] = {}
            for child in element:
                name, value = setting(child, 'path %r' % path)
                if name in paths[path]:
                    raise Refused('path %r sets %r twice' % (path, name))
                paths[path][name] = value
        else:
            name, value = setting(element, 'top level')
            if name in defaults:
                raise Refused('top level sets %r twice' % name)
            defaults[name] = value

    for name, value in defaults.items():
        control = controls[name]
        if value != control.off():
            raise Refused('top level: %r = %r; everything starts off (%r)' % (name, value, control.off()))
    for name, control in controls.items():
        if control.kind == 'INTEGER' and GAIN.search(name) and name in defaults and defaults[name] != control.low:
            raise Refused('top level: gain %r is not at its lowest' % name)

    if sorted(paths) != sorted(PATHS):
        raise Refused('paths %s; expected exactly %s' % (sorted(paths), sorted(PATHS)))
    for path, settings in paths.items():
        for name, value in settings.items():
            if name not in defaults:
                raise Refused('path %r sets %r, which has no top-level value to return to' % (path, name))
            control = controls[name]
            if control.kind == 'INTEGER' and GAIN.search(name):
                cap = GAIN_CAPS.get(name)
                if cap is None:
                    raise Refused('path %r raises %r, which has no cap and must stay at its lowest' % (path, name))
                if value > cap:
                    raise Refused('path %r sets %r to %d, above its cap %d' % (path, name, value, cap))
        for name, value in PATHS[path].items():
            if str(settings.get(name)) != value:
                raise Refused('path %r: %r must be %r (the setting that played on the phone), not %r'
                              % (path, name, value, settings.get(name)))
    for name in GAIN_CAPS:
        if name not in paths['speaker']:
            raise Refused('the speaker path does not set %r' % name)
    if paths['speaker']['LINEOUT2 Volume'] != paths['speaker']['LINEOUT4 Volume']:
        raise Refused('LINEOUT2 and LINEOUT4 drive the two ends of the speaker and must have the same gain')
    return paths


# ---------------------------------------------------------------- audio_platform_info.xml

def check_platform_info(root, path_names):
    if root.tag != 'audio_platform_info':
        raise Refused('the root element is %r' % root.tag)
    sections = [child.tag for child in root]
    if any(tag not in ('pcm_ids', 'device_names') for tag in sections) or len(set(sections)) != len(sections):
        raise Refused('sections %s: only one pcm_ids and one device_names (no acdb_ids, no backend_names)' % sections)
    ids = {}
    for usecase in root.iter('usecase'):
        if list(usecase.attrib) != ['name', 'type', 'id']:
            raise Refused('usecase attributes %s: the HAL reads name, type, id in this order' % list(usecase.attrib))
        name, kind, number = usecase.get('name'), usecase.get('type'), usecase.get('id')
        if name not in USE_CASES or kind not in ('in', 'out') or not re.fullmatch(r'-?\d+', number):
            raise Refused('bad usecase entry %s' % dict(usecase.attrib))
        if (name, kind) in ids:
            raise Refused('%s %s given twice' % (name, kind))
        ids[(name, kind)] = int(number)
    for name in USE_CASES:
        for kind in ('in', 'out'):
            want = 0 if (name, kind) == (PRIMARY_USE_CASE, 'out') else -1
            if ids.get((name, kind)) != want:
                raise Refused('%s %s has PCM id %s; only the primary output opens a PCM device (0), every other '
                              'use case must be -1' % (name, kind, ids.get((name, kind))))
    for device in root.iter('device'):
        if list(device.attrib) != ['name', 'alias']:
            raise Refused('device attributes %s' % list(device.attrib))
        if device.get('name') not in OUTPUT_DEVICES:
            raise Refused('alias for %r: only the codec output devices %s' % (device.get('name'), OUTPUT_DEVICES))
        if device.get('alias') not in path_names:
            raise Refused('alias %r is not a path of mixer_paths.xml' % device.get('alias'))


# ---------------------------------------------------------------- primary_audio_policy_configuration.xml

def check_policy(root):
    if root.tag != 'module' or root.get('name') != 'primary' or root.get('halVersion') != '2.0':
        raise Refused('not the primary module with halVersion 2.0: %s %s' % (root.tag, dict(root.attrib)))
    attached = [item.text for item in root.iter('item')]
    if attached != ['Speaker'] or root.findtext('defaultOutputDevice') != 'Speaker':
        raise Refused('attached devices %s; the speaker only, and it is the default' % attached)
    ports = [(port.get('tagName'), port.get('type'), port.get('role')) for port in root.iter('devicePort')]
    if ports != [('Speaker', 'AUDIO_DEVICE_OUT_SPEAKER', 'sink')]:
        raise Refused('device ports %s; the speaker only' % ports)
    mixes = list(root.iter('mixPort'))
    if [(mix.get('role'), mix.get('flags')) for mix in mixes] != [('source', 'AUDIO_OUTPUT_FLAG_PRIMARY')]:
        raise Refused('mix ports %s; one primary output, no input' % [dict(mix.attrib) for mix in mixes])
    profiles = [dict(profile.attrib) for profile in mixes[0].iter('profile')]
    if profiles != [{'name': '', 'format': 'AUDIO_FORMAT_PCM_16_BIT', 'samplingRates': '48000',
                     'channelMasks': 'AUDIO_CHANNEL_OUT_STEREO'}]:
        raise Refused('profiles %s; 16-bit stereo at 48 kHz only' % profiles)
    links = [(link.get('type'), link.get('sink'), link.get('sources')) for link in root.iter('route')]
    if links != [('mix', 'Speaker', 'primary output')]:
        raise Refused('connections %s' % links)


def parse(path):
    return ET.parse(path).getroot()


def text(*path):
    with open(os.path.join(*path), encoding='utf-8') as source:
        return source.read()


def code_lines(makefile):
    return [line for line in makefile.splitlines() if line.strip() and not line.lstrip().startswith('#')]


# ---------------------------------------------------------------- tests

class Controls(unittest.TestCase):
    def test_list(self):
        controls = load_controls()
        self.assertEqual(len(controls), 440)
        kinds = [control.kind for control in controls.values()]
        self.assertEqual((kinds.count('BOOLEAN'), kinds.count('INTEGER'), kinds.count('ENUMERATED')), (277, 94, 69))
        self.assertEqual((controls['RX5 Digital Volume'].low, controls['RX5 Digital Volume'].high), (0, 124))
        self.assertEqual((controls['LINEOUT2 Volume'].low, controls['LINEOUT4 Volume'].high), (0, 12))
        self.assertEqual(controls['RX6 DSM MUX'].items, ('CIC_OUT', 'DSM_INV'))

    def test_listing_conversion(self):
        listing = '\n'.join([
            "AUDIOTONE card card=0 id='x' driver='q20-classic-snd'",
            "AUDIOTONE ctl numid=1 iface=MIXER name='EAR PA Gain' index=0 device=0 subdevice=0 type=ENUMERATED "
            "access=rw count=1 items=2 names='POS_6_DB','POS_2_DB'",
            "AUDIOTONE ctl numid=2 iface=MIXER name='LINEOUT1 Volume' index=0 device=0 subdevice=0 type=INTEGER "
            "access=rw+tlv count=1 min=0 max=12 step=0",
            "AUDIOTONE ctl numid=3 iface=MIXER name='DAC1 Switch' index=0 device=0 subdevice=0 type=BOOLEAN "
            "access=rw count=1 min=0 max=1 step=0",
            "AUDIOTONE ctl_count controls=3 listed=3"])
        self.assertEqual(controls_from_listing(listing), [
            'ENUMERATED\tEAR PA Gain\t1\tPOS_6_DB|POS_2_DB', 'INTEGER\tLINEOUT1 Volume\t1\t0\t12',
            'BOOLEAN\tDAC1 Switch\t1'])
        with self.assertRaises(Refused):
            controls_from_listing("AUDIOTONE ctl numid=4 iface=CARD name='x' index=0 device=0 subdevice=0 "
                                  "type=BOOLEAN access=rw count=1 min=0 max=1 step=0")


class MixerPaths(unittest.TestCase):
    def setUp(self):
        self.controls = load_controls()
        with open(MIXER_PATHS, encoding='utf-8') as source:
            self.source = source.read()

    def refused(self, old, new, count=1):
        self.assertEqual(self.source.count(old), count, old)
        changed = self.source.replace(old, new)
        with self.assertRaises(Refused, msg=new):
            check_mixer_paths(ET.fromstring(changed), self.controls)

    def test_repository_file(self):
        paths = check_mixer_paths(parse(MIXER_PATHS), self.controls)
        speaker = paths['speaker']
        self.assertLessEqual(speaker['RX5 Digital Volume'], 84)
        self.assertLessEqual(speaker['LINEOUT2 Volume'], 8)

    def test_unknown_control(self):
        self.refused('<ctl name="RX5 MIX1 INP1" value="RX1" />', '<ctl name="RX5 MIX1 INP 1" value="RX1" />')

    def test_enumerated_value_not_an_item(self):
        self.refused('<ctl name="RX6 DSM MUX" value="DSM_INV" />', '<ctl name="RX6 DSM MUX" value="DSM_INVERT" />')

    def test_integer_outside_range(self):
        self.refused('<ctl name="LINEOUT4 Volume" value="6" />', '<ctl name="LINEOUT4 Volume" value="13" />')
        self.refused('<ctl name="SLIMBUS_0_RX Audio Mixer MultiMedia1" value="1" />',
                     '<ctl name="SLIMBUS_0_RX Audio Mixer MultiMedia1" value="2" />')
        self.refused('<ctl name="RX5 Digital Volume" value="74" />', '<ctl name="RX5 Digital Volume" value="7x" />')

    def test_gain_above_cap(self):
        self.refused('<ctl name="RX5 Digital Volume" value="74" />', '<ctl name="RX5 Digital Volume" value="85" />')
        self.refused('<ctl name="LINEOUT2 Volume" value="6" />\n        <ctl name="LINEOUT4 Volume" value="6" />',
                     '<ctl name="LINEOUT2 Volume" value="9" />\n        <ctl name="LINEOUT4 Volume" value="9" />')

    def test_unequal_speaker_halves(self):
        self.refused('<ctl name="LINEOUT4 Volume" value="6" />', '<ctl name="LINEOUT4 Volume" value="5" />')

    def test_uncapped_gain_raised(self):
        self.refused('<ctl name="LINEOUT4 Volume" value="6" />',
                     '<ctl name="LINEOUT4 Volume" value="6" />\n        <ctl name="RX6 Digital Volume" value="40" />')

    def test_defaults_off(self):
        self.refused('<ctl name="LINEOUT2 Volume" value="0" />', '<ctl name="LINEOUT2 Volume" value="1" />')
        self.refused('<ctl name="RX6 DSM MUX" value="CIC_OUT" />', '<ctl name="RX6 DSM MUX" value="DSM_INV" />')
        self.refused('<ctl name="SLIMBUS_0_RX Audio Mixer MultiMedia1" value="0" />',
                     '<ctl name="SLIMBUS_0_RX Audio Mixer MultiMedia1" value="1" />')

    def test_path_control_without_default(self):
        self.refused('    <ctl name="RX6 DSM MUX" value="CIC_OUT" />\n', '')

    def test_tested_settings(self):
        self.refused('<ctl name="RX5 MIX1 INP1" value="RX1" />', '<ctl name="RX5 MIX1 INP1" value="RX2" />')

    def test_voice_and_dsp_controls(self):
        for name, value in (('Voice Stub Tx Mixer SLIM_1_TX', '1'), ('SLIMBUS_0_RX_Voice Mixer CSVoice', '1'),
                            ('INTERNAL_BT_SCO_RX Audio Mixer MultiMedia1', '1'), ('LPA RX Volume', '0')):
            self.refused('<ctl name="LINEOUT4 Volume" value="6" />',
                         '<ctl name="LINEOUT4 Volume" value="6" />\n        <ctl name="%s" value="%s" />' % (name, value))

    def test_extra_or_missing_path(self):
        self.refused('</mixer>', '<path name="voice-call"><ctl name="DAC1 Switch" value="0" /></path>\n</mixer>')
        self.refused('<path name="deep-buffer-playback">', '<path name="low-latency-playback">')

    def test_channel_index(self):
        self.refused('<ctl name="RX5 Digital Volume" value="74" />', '<ctl name="RX5 Digital Volume" id="0" value="74" />')


class PlatformInfo(unittest.TestCase):
    def setUp(self):
        with open(PLATFORM_INFO, encoding='utf-8') as source:
            self.source = source.read()
        self.paths = sorted(PATHS)

    def refused(self, old, new):
        self.assertEqual(self.source.count(old), 1, old)
        with self.assertRaises(Refused, msg=new):
            check_platform_info(ET.fromstring(self.source.replace(old, new)), self.paths)

    def test_repository_file(self):
        check_platform_info(parse(PLATFORM_INFO), self.paths)

    def test_other_use_case_opens_a_device(self):
        self.refused('<usecase name="USECASE_VOICE_CALL" type="out" id="-1" />',
                     '<usecase name="USECASE_VOICE_CALL" type="out" id="2" />')
        self.refused('<usecase name="USECASE_AUDIO_PLAYBACK_DEEP_BUFFER" type="out" id="0" />',
                     '<usecase name="USECASE_AUDIO_PLAYBACK_DEEP_BUFFER" type="out" id="15" />')

    def test_use_case_left_out(self):
        self.refused('        <usecase name="USECASE_AUDIO_RECORD" type="in" id="-1" />\n', '')

    def test_aliases(self):
        self.refused('<device name="SND_DEVICE_OUT_HANDSET" alias="speaker" />',
                     '<device name="SND_DEVICE_OUT_HANDSET" alias="handset" />')
        self.refused('<device name="SND_DEVICE_OUT_HANDSET" alias="speaker" />',
                     '<device name="SND_DEVICE_IN_HANDSET_MIC" alias="speaker" />')

    def test_no_calibration_table(self):
        self.refused('</audio_platform_info>',
                     '<acdb_ids><device name="SND_DEVICE_OUT_SPEAKER" acdb_id="14" /></acdb_ids>\n</audio_platform_info>')


class Policy(unittest.TestCase):
    def setUp(self):
        with open(POLICY, encoding='utf-8') as source:
            self.source = source.read()

    def refused(self, old, new):
        self.assertEqual(self.source.count(old), 1, old)
        with self.assertRaises(Refused, msg=new):
            check_policy(ET.fromstring(self.source.replace(old, new).split('?>', 1)[1]))

    def test_repository_file(self):
        check_policy(parse(POLICY))

    def test_refusals(self):
        self.refused('samplingRates="48000"', 'samplingRates="44100,48000"')
        self.refused('flags="AUDIO_OUTPUT_FLAG_PRIMARY"', 'flags="AUDIO_OUTPUT_FLAG_PRIMARY|AUDIO_OUTPUT_FLAG_FAST"')
        self.refused('<item>Speaker</item>', '<item>Speaker</item>\n        <item>Built-In Mic</item>')
        self.refused('    </mixPorts>', '        <mixPort name="primary input" role="sink">\n'
                                         '        </mixPort>\n    </mixPorts>')
        self.refused('halVersion="2.0"', 'halVersion="3.0"')


class Build(unittest.TestCase):
    def test_device_makefile(self):
        device = text(DEVICE, 'device.mk')
        self.assertIn('ifeq ($(BB2DROID_FLAVOUR),dev)\nQ20_AUDIO_HAL ?= caf\nelse\nQ20_AUDIO_HAL ?= stub\nendif\n', device)
        start = device.index('ifeq ($(Q20_AUDIO_HAL),caf)\n')
        caf = device[start:device.index('\nelse\n', start)]
        self.assertIn('audio.primary.msm8960', caf)
        for name in ('mixer_paths.xml', 'audio_platform_info.xml', 'primary_audio_policy_configuration.xml'):
            self.assertIn('$(LOCAL_PATH)/audio/%s:$(TARGET_COPY_OUT_VENDOR)/etc/%s' % (name, name), caf)
        self.assertNotIn('audio.primary.default', caf)
        self.assertEqual('\n'.join(code_lines(device)).count('audio.primary.msm8960'), 1)

    def test_board_switches(self):
        board = code_lines(text(DEVICE, 'BoardConfig.mk'))
        self.assertIn('AUDIO_FEATURE_DISABLED_VOICE_CALL := true', board)
        self.assertEqual([line for line in board if re.match(
            r'\s*(AUDIO_FEATURE_ENABLED_|AUDIO_USE_LL_AS_PRIMARY_OUTPUT|BOARD_USES_LEGACY_ALSA_AUDIO|DOLBY_|'
            r'BOARD_HAVE_\w*CSDCLIENT|USE_CUSTOM_AUDIO_POLICY)', line)], [])

    def test_patch_in_the_series(self):
        series = [line.split('|') for line in code_lines(text(ROOT, 'android', 'patches', 'series.txt'))]
        entries = [[field.strip() for field in line] for line in series if line[1].strip() == 'hardware/qcom-caf/msm8960/audio']
        self.assertEqual(len(entries), 1)
        grade, _, action, _, name, subject = entries[0]
        self.assertEqual((grade, action, name), ('required', 'patch', PATCH))
        patch = text(ROOT, 'android', 'patches', PATCH)
        self.assertIn('Subject: [PATCH] %s\n' % subject, patch)
        self.assertIn('+ifeq ($(strip $(AUDIO_FEATURE_DISABLED_VOICE_CALL)),true)\n+    LOCAL_CFLAGS += -DVOICE_CALL_DISABLED\n', patch)
        self.assertEqual(patch.count('+#ifdef VOICE_CALL_DISABLED\n'), 6)
        self.assertNotIn('Signed-off-by:', patch)


def main():
    if sys.argv[1:2] == ['--controls-from']:
        if len(sys.argv) != 3:
            sys.exit('usage: test_audio.py --controls-from <audio-tone ctl list output>')
        with open(sys.argv[2], encoding='utf-8') as source:
            print('\n'.join(controls_from_listing(source.read())))
        return
    unittest.main(verbosity=1)


if __name__ == '__main__':
    main()
