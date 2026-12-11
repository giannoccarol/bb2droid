#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host test of the telephony switch of the Android 11 device tree (Q20_WITH_TELEPHONY, off).

    python3 -I devices/classic/android-11/device/telephony/hosttest/test_telephony.py

Reads the device tree's files only; builds nothing and needs no Android source tree. Checks that
every telephony piece sits behind the switch, so that a build without it does not change; that the
init script gives the ten QMUX nodes, and nothing else, to the radio user and only with
androidboot.q20.modem=on; that the VINTF fragment declares IRadio 1.1 slot1 and nothing more; that
the policy labels only those nodes and grants only the listed rules; that mobile data and data
roaming are off by default, and voice and SMS stay off.
"""
import os
import re
import unittest
import xml.etree.ElementTree as ElementTree

HERE = os.path.dirname(os.path.abspath(__file__))
TELEPHONY = os.path.dirname(HERE)
DEVICE = os.path.dirname(TELEPHONY)
NODES = ['/dev/smdcntl%d' % n for n in range(10)]
LIBRARY = '/vendor/lib/libril-q20.so'


def text(*path):
    with open(os.path.join(DEVICE, *path), encoding='utf-8') as source:
        return source.read()


def code_lines(name):
    """Lines without comments, with continuation lines joined."""
    joined, current = [], ''
    for line in text(name).splitlines():
        if line.lstrip().startswith('#'):
            continue
        if line.endswith('\\'):
            current += line[:-1] + ' '
            continue
        joined.append(current + line)
        current = ''
    return [line for line in joined if line.strip()]


def under_switch(name, wanted):
    """For each code line containing one of the wanted words: whether an enclosing conditional is the
    telephony switch."""
    found, stack = [], []
    for line in code_lines(name):
        word = line.split()[0]
        if word in ('ifeq', 'ifneq', 'ifdef', 'ifndef'):
            stack.append(line.strip() == 'ifeq ($(Q20_WITH_TELEPHONY),true)')
            continue
        if word == 'endif':
            stack.pop()
            continue
        if word == 'else':
            stack[-1] = False
            continue
        if any(item in line for item in wanted):
            found.append((line.strip(), any(stack)))
    return found


class Switch(unittest.TestCase):
    def test_off_by_default(self):
        for name in ('lineage_classic.mk', 'BoardConfig.mk'):
            self.assertIn('\nQ20_WITH_TELEPHONY ?= false\n', text(name), name)
        self.assertNotIn('Q20_WITH_TELEPHONY ?= true', text('device.mk'))

    def test_every_piece_behind_the_switch(self):
        words = ('telephony/', 'manifest_telephony.xml', 'libril-q20', 'android.hardware.telephony.gsm.xml',
                 'DISABLE_RILD_OEM_HOOK', 'ro.com.android.mobiledata', 'ro.com.android.dataroaming', 'Q20_RIL_DIR')
        counts = {}
        for name in ('device.mk', 'BoardConfig.mk'):
            found = under_switch(name, words)
            for line, inside in found:
                self.assertTrue(inside, '%s: %s' % (name, line))
            counts[name] = len(found)
        self.assertEqual(counts, {'device.mk': 5, 'BoardConfig.mk': 4})

    def test_board_additions(self):
        board = text('BoardConfig.mk')
        self.assertIn('ifeq ($(Q20_WITH_TELEPHONY),true)\nDEVICE_MANIFEST_FILE += $(DEVICE_PATH)/manifest_telephony.xml\nendif',
                      board)
        self.assertIn('ifeq ($(Q20_WITH_TELEPHONY),true)\nBOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/telephony/sepolicy\n'
                      'TARGET_VENDOR_PROP += $(DEVICE_PATH)/telephony/telephony.prop\nDISABLE_RILD_OEM_HOOK := true\nendif',
                      board)

    def test_the_build_stops_without_the_ril(self):
        device = text('device.mk')
        start = device.index('ifeq ($(Q20_WITH_TELEPHONY),true)\nQ20_RIL_DIR')
        block = device[start:device.index('\nendif\nPRODUCT_PACKAGES', start)]
        self.assertIn('Q20_RIL_DIR ?= $(LOCAL_PATH)/ril', block)
        self.assertIn('ifeq ($(wildcard $(Q20_RIL_DIR)/Android.bp $(Q20_RIL_DIR)/Android.mk),)\n$(error Q20:', block)
        self.assertFalse(os.path.exists(os.path.join(DEVICE, 'ril')), 'the RIL is ported: update this test and the docs')

    def test_copies_and_defaults(self):
        lines = [line for line, _ in under_switch('device.mk', ('$(TARGET_COPY_OUT_VENDOR)', 'ro.com.android'))]
        copies = ' '.join(lines)
        self.assertIn('frameworks/native/data/etc/android.hardware.telephony.gsm.xml:$(TARGET_COPY_OUT_VENDOR)/etc/'
                      'permissions/android.hardware.telephony.gsm.xml', copies)
        self.assertIn('$(LOCAL_PATH)/telephony/init.q20.telephony.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/'
                      'init.q20.telephony.rc', copies)
        defaults = [line for line in lines if line.startswith('PRODUCT_SYSTEM_PROPERTIES')]
        self.assertEqual(len(defaults), 1)
        self.assertEqual(defaults[0].split()[2:], ['ro.com.android.mobiledata=false', 'ro.com.android.dataroaming=false'])

    def test_voice_and_sms_stay_off(self):
        overlay = text('overlay', 'frameworks', 'base', 'core', 'res', 'res', 'values', 'config.xml')
        self.assertIn('<bool name="config_voice_capable">false</bool>', overlay)
        self.assertIn('<bool name="config_sms_capable">false</bool>', overlay)

    def test_ueventd_keeps_the_modem_closed(self):
        active = [line for line in text('rootdir', 'etc', 'ueventd.classic.rc').splitlines()
                  if line.startswith('/dev/smd') or line.startswith('/dev/qmi') or line.startswith('/dev/diag')]
        self.assertEqual(active, [])


class InitScript(unittest.TestCase):
    def test_nodes_only_with_the_boot_word(self):
        blocks, current = {}, None
        for line in text('telephony', 'init.q20.telephony.rc').splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            if not line.startswith(' '):
                current = line.strip()
                self.assertNotIn(current, blocks)
                blocks[current] = []
            else:
                blocks[current].append(line.strip())
        self.assertEqual(list(blocks), ['on post-fs && property:ro.boot.q20.modem=on'])
        want = []
        for node in NODES:
            want += ['chown radio radio %s' % node, 'chmod 0660 %s' % node]
        self.assertEqual(blocks['on post-fs && property:ro.boot.q20.modem=on'], want)


class Manifest(unittest.TestCase):
    def test_radio_hal_only(self):
        root = ElementTree.fromstring(text('manifest_telephony.xml'))
        self.assertEqual((root.tag, root.get('type'), root.get('version')), ('manifest', 'device', '1.0'))
        hals = root.findall('hal')
        self.assertEqual(len(hals), 1)
        hal = hals[0]
        self.assertEqual((hal.get('format'), hal.findtext('name'), hal.findtext('transport'), hal.findtext('version')),
                         ('hidl', 'android.hardware.radio', 'hwbinder', '1.1'))
        interfaces = [(i.findtext('name'), [x.text for x in i.findall('instance')]) for i in hal.findall('interface')]
        self.assertEqual(interfaces, [('IRadio', ['slot1'])])


class Properties(unittest.TestCase):
    def test_vendor_properties(self):
        props = {}
        for line in text('telephony', 'telephony.prop').splitlines():
            if line.strip() and not line.startswith('#'):
                key, value = line.split('=', 1)
                self.assertNotIn(key, props)
                props[key] = value
        self.assertEqual(props, {'rild.libpath': LIBRARY, 'ro.vendor.q20.telephony': '1'})
        self.assertEqual(os.path.basename(LIBRARY), 'libril-q20.so')


class Policy(unittest.TestCase):
    def entries(self, name):
        return [line.split() for line in text('telephony', 'sepolicy', name).splitlines()
                if line.strip() and not line.startswith('#')]

    def test_labels_only_the_qmux_nodes(self):
        entries = self.entries('file_contexts')
        self.assertEqual(entries, [['/dev/smdcntl[0-9]', 'u:object_r:radio_device:s0']])
        pattern = re.compile(entries[0][0])
        for node in NODES:
            self.assertTrue(pattern.fullmatch(node), node)
        for other in ('/dev/smdcntl10', '/dev/smd0', '/dev/smdcntl', '/dev/smd_pkt_loopback', '/dev/smdcntl0x'):
            self.assertIsNone(pattern.fullmatch(other), other)

    def test_property_contexts(self):
        self.assertEqual(self.entries('property_contexts'),
                         [['rild.libpath', 'u:object_r:vendor_rild_libpath_prop:s0'],
                          ['rild.libargs', 'u:object_r:vendor_rild_libpath_prop:s0']])

    def test_rules(self):
        rules = [' '.join(entry) for entry in self.entries('q20_telephony.te')]
        self.assertEqual(rules, [
            'get_prop(rild, vendor_rild_libpath_prop)',
            'set_prop(vendor_init, vendor_rild_libpath_prop)',
            'allow vendor_init radio_device:chr_file { getattr setattr };'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
