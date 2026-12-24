#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Static host test of the torch-only camera HAL camera.q20 (Q20_CAMERA_HAL=torch). Run by run.sh.

  camera.c          the characteristics: one back-facing camera (facing and orientation with one value each, which
                    the camera service needs when an app opens it), a flash unit, no capability at all (so no
                    BACKWARD_COMPATIBLE: API 1 and CameraX list no camera; no SYSTEM_CAMERA, which would hide the
                    torch from SystemUI), a stream map with an IMPLEMENTATION_DEFINED output and both duration
                    tables for the same streams (else reading it throws in an app), every key listed in the
                    characteristics key list; module API 2.4, device API 3.3 to 3.5 (3.2 crashes the wrapper
                    without CONTROL_AVAILABLE_SCENE_MODES); set_torch_mode() returns 0, -EINVAL or -EUSERS only
                    (anything else becomes an IllegalArgumentException that SystemUI does not catch); open() switches
                    the torch off and fails with -ENODEV; no vendor tags, no open_legacy.
  torch.h, torch.c, torch_node.c
                    the only path any source names is /sys/class/leds/torch/brightness; the node is never created or
                    truncated and only 0 or 1 is written; q20_torch_set() fails with -EUSERS only.
  init.q20.camera.rc, sepolicy/, manifest_camera.xml, q20-camera-flash.xml, camera.prop, Android.bp
                    the node's owner becomes cameraserver with no group or other write; it gets a type of its own
                    that only the camera HAL may write; the provider is declared as ICameraProvider 2.4 legacy/0;
                    the feature file declares the flash alone; hw_get_module finds camera.q20.
  device.mk, BoardConfig.mk, flavours.json, the boot configurations
                    built only with Q20_CAMERA_HAL=torch; both flavours build upstream's camera HAL3 instead, which has
                    the torch too (camera/v4l2/, its own host test), and standard fixes that; product and board
                    configuration agree; the boot configurations switch the kernel's torch on.

Q20_CAMERA_HAL=donor (camera/donor/, the Motorola HAL1 stack fetched at build time):
  fetch-donor.sh    39 files over https from TheMuppets at the pinned commit, each with a sha256; none of the files
                    left out; libmmcamera_frameproc.so patched at 0x8a42 and 0x8e82 (0x80 -> 0x98) with its own sha256;
                    --verify does not reach the network; the script run on a list of its own (no network) patches,
                    verifies, keeps verified files and refuses a mismatch
  donor.mk, BoardConfigDonor.mk, Android.bp
                    every fetched library is installed and nothing else; the chromatix under the ov8835 names; the
                    standard flavour refused; the checked set required; the passthrough provider without its service;
                    target SDK 22 for cameraserver and the daemon; the shims named in TARGET_LD_SHIM_LIBS exist and
                    are installed; the wrapper uses the torch sources of camera/
  CameraWrapper.cpp, shims, qc-opt.c
                    module API 2.4 with set_torch_mode() on the torch node and only 0, -EINVAL, -EBUSY or -EUSERS;
                    every camera device API 1.0; the old symbols the shims must define; the GraphicBuffer size the
                    shim asserts is the patched allocation; the perf lock stub returns 0
  init.q20.camera-donor.rc, flavours.json, gralloc-ion
                    the camera nodes system:camera 0660; the daemon as user camera, started after the boot with the
                    camera server present, cameraserver restarted when it runs; every donor file forbidden in the
                    standard flavour and listed as not for publication; camera buffers from ION heap 25, the fd first
                    in the buffer handle

Every check is also run against altered copies, which it must refuse. No phone, no Android source tree, no network.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CAMERA = os.path.dirname(HERE)
DEVICE = os.path.dirname(CAMERA)
ROOT = os.path.abspath(os.path.join(DEVICE, '..', '..', '..', '..'))
NODE = '/sys/class/leds/torch/brightness'
REAL_NODE = '/sys/devices/platform/q20-torch/leds/torch/brightness'
SOURCES = ('camera.c', 'torch.c', 'torch_node.c', 'torch.h')
# Keys the framework or the apps that only look need, with the values they must have (None: any one value).
REQUIRED = {
    'ANDROID_LENS_FACING': ['ANDROID_LENS_FACING_BACK'],
    'ANDROID_SENSOR_ORIENTATION': None,
    'ANDROID_FLASH_INFO_AVAILABLE': ['ANDROID_FLASH_INFO_AVAILABLE_TRUE'],
    'ANDROID_INFO_SUPPORTED_HARDWARE_LEVEL': None,
}
KEY_LISTS = ('ANDROID_REQUEST_AVAILABLE_CHARACTERISTICS_KEYS', 'ANDROID_REQUEST_AVAILABLE_REQUEST_KEYS',
             'ANDROID_REQUEST_AVAILABLE_RESULT_KEYS')
STREAM_TAGS = ('ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS', 'ANDROID_SCALER_AVAILABLE_MIN_FRAME_DURATIONS',
               'ANDROID_SCALER_AVAILABLE_STALL_DURATIONS')


class Refused(Exception):
    pass


def text(*path):
    with open(os.path.join(*path), encoding='utf-8') as source:
        return source.read()


def strip_c_comments(source):
    return re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', ' ', source, flags=re.S))


def function(source, name):
    """The body of a C function defined in source."""
    found = re.search(r'\b%s\([^)]*\)\s*\{' % re.escape(name), source)
    if not found:
        raise Refused('no function %s' % name)
    depth, i = 1, found.end()
    while depth:
        if i >= len(source):
            raise Refused('unbalanced function %s' % name)
        depth += {'{': 1, '}': -1}.get(source[i], 0)
        i += 1
    return source[found.end():i - 1]


# ---------------------------------------------------------------- camera.c

def arrays(code):
    """name -> list of value words of every static const array."""
    out = {}
    for name, body in re.findall(r'static const \w+ (k_\w+)\[\] = \{(.*?)\};', code, re.S):
        out[name] = [word.strip() for word in body.replace('\n', ' ').split(',') if word.strip()]
    return out


def characteristics(code):
    """tag -> list of value words ([] for an empty entry), in table order."""
    values = arrays(code)
    table = re.search(r'\} k_characteristics\[\] = \{(.*?)\};', code, re.S)
    if not table:
        raise Refused('no characteristics table')
    out = {}
    for kind, args in re.findall(r'Q20_(ENTRY|EMPTY)\(([^)]*)\)', table.group(1)):
        args = [arg.strip() for arg in args.split(',')]
        tag = args[0]
        if tag in out:
            raise Refused('%s given twice' % tag)
        if kind == 'EMPTY':
            out[tag] = []
        else:
            if args[1] not in values:
                raise Refused('%s names no array %s' % (tag, args[1]))
            out[tag] = values[args[1]]
    return out


def check_camera_c(source):
    code = strip_c_comments(source)
    chars = characteristics(code)
    for tag, want in REQUIRED.items():
        if tag not in chars or len(chars[tag]) != 1:
            raise Refused('%s must be there with exactly one value, not %s' % (tag, chars.get(tag)))
        if want is not None and chars[tag] != want:
            raise Refused('%s is %s, not %s' % (tag, chars[tag], want))
    if chars.get('ANDROID_REQUEST_AVAILABLE_CAPABILITIES') != []:
        raise Refused('the camera declares capabilities %s: none (no BACKWARD_COMPATIBLE: it takes no pictures; '
                      'no SYSTEM_CAMERA: the flashlight tile would lose it)' % chars.get('ANDROID_REQUEST_AVAILABLE_CAPABILITIES'))
    if re.search(r'REQUEST_AVAILABLE_CAPABILITIES_\w+', code):
        raise Refused('a capability value appears in camera.c')
    streams = [chars.get(tag) for tag in STREAM_TAGS]
    if any(not value or len(value) % 4 for value in streams):
        raise Refused('the stream map needs all of %s in groups of four' % (STREAM_TAGS,))
    configs = [tuple(streams[0][i:i + 4]) for i in range(0, len(streams[0]), 4)]
    if not any(c[0] == 'HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED' and c[3] == 'ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT'
               for c in configs):
        raise Refused('no IMPLEMENTATION_DEFINED output in the stream map (StreamConfigurationMap throws)')
    for value in streams[1:]:
        if sorted(tuple(value[i:i + 3]) for i in range(0, len(value), 4)) != sorted(c[:3] for c in configs):
            raise Refused('the duration tables do not cover exactly the configured streams')
    listed = chars.get('ANDROID_REQUEST_AVAILABLE_CHARACTERISTICS_KEYS') or []
    if sorted(listed) != sorted(tag for tag in chars if tag not in KEY_LISTS):
        raise Refused('the characteristics key list %s does not match the keys given' % listed)
    for tag in KEY_LISTS[1:]:
        if tag not in chars:
            raise Refused('%s missing (CameraCharacteristics asserts it is there)' % tag)
    if not re.search(r'\.module_api_version = CAMERA_MODULE_API_VERSION_2_4,', code):
        raise Refused('module API must be 2.4 (set_torch_mode)')
    version = re.findall(r'device_version = CAMERA_DEVICE_API_VERSION_(\d_\d);', code)
    if len(version) != 1 or version[0] not in ('3_3', '3_4', '3_5'):
        raise Refused('device API %s: 3.3 to 3.5 (3.2 crashes the wrapper, 3.6 needs module API 2.5)' % version)
    for field in ('get_number_of_cameras', 'get_camera_info', 'set_callbacks', 'set_torch_mode'):
        if not re.search(r'\.%s = q20_\w+,' % field, code):
            raise Refused('%s must be set (the wrapper calls it without a check)' % field)
    for field in ('get_vendor_tag_ops', 'open_legacy'):
        if not re.search(r'\.%s = NULL,' % field, code):
            raise Refused('%s must be NULL' % field)
    if not re.search(r'conflicting_devices = NULL;\s*info->conflicting_devices_length = 0;', code):
        raise Refused('conflicting devices must be NULL with length 0')
    body = function(code, 'q20_set_torch_mode')
    returns = re.findall(r'return ([^;]*);', body)
    if returns != ['-EINVAL', 'q20_torch_set(g_torch, enabled) == 0 ? 0 : -EUSERS']:
        raise Refused('set_torch_mode returns %s: only 0, -EINVAL and -EUSERS' % returns)
    body = function(code, 'q20_open')
    if re.findall(r'return ([^;]*);', body) != ['-ENODEV'] or 'q20_torch_set(g_torch, 0)' not in body:
        raise Refused('open must switch the torch off and fail with -ENODEV')
    if not re.search(r'q20_torch_open\(&g_torch, Q20_TORCH_NODE,', code):
        raise Refused('the torch must be opened at Q20_TORCH_NODE')


def check_sources(sources):
    """sources: file name -> text of camera.c, torch.c, torch_node.c, torch.h."""
    if not re.search(r'#define Q20_TORCH_NODE "%s"\n' % re.escape(NODE), sources['torch.h']):
        raise Refused('Q20_TORCH_NODE must be %s' % NODE)
    for name, source in sources.items():
        for literal in re.findall(r'"([^"\n]*)"', strip_c_comments(source)):
            if re.match(r'/(sys|dev|proc|data|vendor|system)\b', literal) and literal != NODE:
                raise Refused('%s names the path %s; the HAL opens the torch node only' % (name, literal))
        if re.search(r'\b(limit_s|q20_torch_proc)\b', strip_c_comments(source)):
            raise Refused('%s touches limit_s or /proc/q20_torch, which stay root\'s' % name)
    node = re.sub(r'#include [^\n]*', '', strip_c_comments(sources['torch_node.c']))
    if re.search(r'O_CREAT|O_TRUNC|O_APPEND|creat\(', node):
        raise Refused('torch_node.c may create or truncate the node')
    if re.findall(r'"([^"]*)"', node) != ['1\\n', '0\\n']:
        raise Refused('torch_node.c writes %s: only "1\\n" and "0\\n"' % re.findall(r'"([^"]*)"', node))
    body = function(strip_c_comments(sources['torch.c']), 'q20_torch_set')
    if sorted(set(re.findall(r'rc = (-E\w+);', body))) != ['-EUSERS']:
        raise Refused('q20_torch_set fails with %s: -EUSERS only' % re.findall(r'rc = (-E\w+);', body))


# ---------------------------------------------------------------- init, SELinux, VINTF, feature, property

def check_rc(source):
    lines = [line.strip() for line in source.splitlines() if line.strip() and not line.strip().startswith('#')]
    if lines != ['on early-boot', 'chown cameraserver cameraserver %s' % NODE, 'chmod 0644 %s' % NODE]:
        raise Refused('init.q20.camera.rc: %s; the owner of the node and mode 0644 only' % lines)


def check_sepolicy(file_contexts, te):
    labels = [line.split() for line in file_contexts.splitlines() if line.strip() and not line.startswith('#')]
    if labels != [[REAL_NODE, 'u:object_r:q20_sysfs_torch:s0']]:
        raise Refused('file_contexts %s: the brightness node alone gets q20_sysfs_torch' % labels)
    rules = [line.strip() for line in te.splitlines() if line.strip() and not line.strip().startswith('#')]
    if 'type q20_sysfs_torch, sysfs_type, fs_type;' not in rules:
        raise Refused('the type q20_sysfs_torch is not defined as a sysfs type')
    for rule in rules:
        if rule.startswith('type '):
            if rule != 'type q20_sysfs_torch, sysfs_type, fs_type;':
                raise Refused('another type: %s' % rule)
            continue
        found = re.match(r'allow (\S+) (\S+):(\S+) ([\w{} ]+);$', rule)
        if not found or found.group(1) != 'hal_camera_default':
            raise Refused('rule %r: only hal_camera_default gets rules here' % rule)
        target, cls = found.group(2), found.group(3)
        if target == 'q20_sysfs_torch':
            if (cls, found.group(4)) != ('file', 'rw_file_perms'):
                raise Refused('rule %r' % rule)
        elif (target, cls, found.group(4)) not in (('sysfs_leds', 'dir', 'search'), ('sysfs_leds', 'lnk_file', 'read')):
            raise Refused('rule %r: the way to the node only (search, read of the link)' % rule)
    if 'allow hal_camera_default q20_sysfs_torch:file rw_file_perms;' not in rules:
        raise Refused('the camera HAL cannot write the node')


def check_manifest(root):
    hals = root.findall('hal')
    if root.tag != 'manifest' or root.get('type') != 'device' or len(hals) != 1:
        raise Refused('one HAL in a device manifest fragment')
    hal = hals[0]
    got = (hal.get('format'), hal.findtext('name'), hal.findtext('transport'), hal.findtext('version'),
           hal.findtext('interface/name'), [i.text for i in hal.iter('instance')])
    if got != ('hidl', 'android.hardware.camera.provider', 'hwbinder', '2.4', 'ICameraProvider', ['legacy/0']):
        raise Refused('manifest_camera.xml declares %s' % (got,))


def check_feature(root):
    if root.tag != 'permissions' or [(child.tag, dict(child.attrib)) for child in root] != [
            ('feature', {'name': 'android.hardware.camera.flash'})]:
        raise Refused('q20-camera-flash.xml must declare android.hardware.camera.flash alone')


def check_prop_and_bp(prop, bp):
    if [line for line in prop.splitlines() if line and not line.startswith('#')] != ['ro.hardware.camera=q20']:
        raise Refused('camera.prop must set ro.hardware.camera=q20 alone')
    for needed in ('name: "camera.q20",', 'vendor: true,', 'relative_install_path: "hw",', '"-Werror",', 'c_std: "gnu11",',
                   '"camera.c",', '"torch.c",', '"torch_node.c",', '"libcamera_metadata",'):
        if needed not in bp:
            raise Refused('Android.bp lacks %s' % needed)


# ---------------------------------------------------------------- build switches and boot configurations

# Upstream's camera HAL3, with the torch in it, for both flavours since the release kernel has the capture driver (kernel
# patch 0205); before, the torch HAL (kernel patch 0150).
CAMERA_DEFAULT = '\nQ20_CAMERA_HAL ?= camera\n'


def check_build(device_mk, board, flavours):
    for name, makefile in (('device.mk', device_mk), ('BoardConfig.mk', board)):
        if CAMERA_DEFAULT not in makefile or len(re.findall(r'(?m)^Q20_CAMERA_HAL \?=', makefile)) != 1:
            raise Refused('%s must set the default once, camera for both flavours (the same in device.mk and BoardConfig.mk)' % name)
    start = device_mk.index('ifeq ($(Q20_CAMERA_HAL),torch)\n')
    block = device_mk[start:device_mk.index('\nendif\n', start)]
    for needed in ('android.hardware.camera.provider@2.4-impl', 'android.hardware.camera.provider@2.4-service',
                   'camera.q20', '$(LOCAL_PATH)/camera/init.q20.camera.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.q20.camera.rc',
                   '$(LOCAL_PATH)/camera/q20-camera-flash.xml:$(TARGET_COPY_OUT_VENDOR)/etc/permissions/q20-camera-flash.xml'):
        if needed not in block:
            raise Refused('the torch block of device.mk lacks %s' % needed)
    code = '\n'.join(line for line in device_mk.splitlines() if not line.lstrip().startswith('#'))
    # The block of upstream's camera HAL3 (Q20_CAMERA_HAL=camera, camera/v4l2/, checked by its own host test) has
    # the provider too: it ends where the donor's block starts.
    hal3 = device_mk.index('ifeq ($(Q20_CAMERA_HAL),camera)\n')
    hal3_block = device_mk[hal3:device_mk.index('\nendif\nifeq ($(Q20_CAMERA_HAL),donor)\n', hal3)]
    hal3_code = '\n'.join(line for line in hal3_block.splitlines() if not line.lstrip().startswith('#'))
    if re.search(r'camera\.provider|camera\.q20|android\.hardware\.camera[\w.-]*\.xml',
                 code.replace(block, '').replace(hal3_code, '')):
        raise Refused('device.mk adds camera pieces outside the torch block')
    for needed in ('DEVICE_MANIFEST_FILE += $(DEVICE_PATH)/manifest_camera.xml',
                   'TARGET_VENDOR_PROP += $(DEVICE_PATH)/camera/camera.prop',
                   'BOARD_VENDOR_SEPOLICY_DIRS += $(DEVICE_PATH)/camera/sepolicy'):
        found = board.find(needed)
        if found < 0 or board.rfind('ifeq ($(Q20_CAMERA_HAL),torch)\n', 0, found) < 0 or \
                board.rfind('endif', board.rfind('ifeq ($(Q20_CAMERA_HAL),torch)\n', 0, found), found) >= 0:
            raise Refused('BoardConfig.mk must add %s under Q20_CAMERA_HAL=torch only' % needed)
    data = json.loads(flavours)
    if data['flavours']['standard']['fixed_switches'].get('Q20_CAMERA_HAL') != 'camera':
        raise Refused('the standard flavour must fix Q20_CAMERA_HAL=camera (cameras and torch; never the donor HAL)')
    if 'Q20_CAMERA_HAL' in data['flavours']['dev']['fixed_switches']:
        raise Refused('the dev flavour must not fix Q20_CAMERA_HAL')


def check_boot(development, default):
    dev = json.loads(development)['cmdline'].split()
    std = json.loads(default)['cmdline'].split()
    # Both: the release kernel has the torch since kernel patch 0150, and the standard flavour carries the HAL.
    for name, words in (('development.json', dev), ('default.json', std)):
        if [w for w in words if w.startswith('q20_torch=')] != ['q20_torch=on']:
            raise Refused('%s must switch the torch on once (q20_torch=on)' % name)
        # The kernel refuses every switch-on without these readings.
        for prefix in ('q20_batt=on', 'q20_thermal=on', 'q20_tft=pet'):
            if not any(w == prefix or w.startswith(prefix + ',') for w in words):
                raise Refused('%s lacks %s, without which the kernel refuses the torch' % (name, prefix))


# ---------------------------------------------------------------- Q20_CAMERA_HAL=donor

DONOR = os.path.join(CAMERA, 'donor')
GRALLOC = os.path.join(DEVICE, 'gralloc-ion')
DONOR_COMMIT = 'a4cfd5bd2147cba254e986d109063ec712070a99'
# Kept out of the fetch (fetch-donor.sh says why); libqc-opt.so is our stub.
LEFT_OUT = ('libmmipl.so', 'libmmjps.so', 'libmmmpo.so', 'libmmcamera_imx091.so', 'libVdlFaceDetection.so',
            'VdlData.dat', 'libqc-opt.so')
OV8820_MODES = ('preview', 'default_video', 'video_hd', 'zsl', 'hfr_60fps')
OV8835_MODES = ('preview', 'default_video', 'video_hd', 'zsl')
FRAMEPROC = 'lib/libmmcamera_frameproc.so'
FRAMEPROC_EDITS = ['8a42:80:98', '8e82:80:98']
OPEN_MODULES = ('camera.msm8960', 'libqc-opt', 'libshim_q20_graphicbuffer', 'libshim_q20_sensorlistener')
DONOR_PACKAGES = ('android.hardware.camera.provider@2.4-impl', 'camera.device@1.0-impl') + OPEN_MODULES
# The Android 5.1 symbols each shim must define (from the donor libraries' undefined symbols).
SHIM_SYMBOLS = {
    'shim_sensorlistener.cpp': ('_ZN7android13SensorManagerC1Ev', '_ZN7android13SensorManager16createEventQueueEv'),
    'shim_graphicbuffer.cpp': ('_ZN7android13GraphicBufferC1Ejjij', '_ZN7android13GraphicBuffer4lockEjPPv'),
}
CAMERA_NODES = (['video0', 'video1', 'video100'] + ['v4l-subdev%d' % i for i in range(16)] +
                ['media0', 'media1', 'config0'])


def make_code(source):
    """A makefile without its comment lines."""
    return '\n'.join(line for line in source.splitlines() if not line.lstrip().startswith('#'))


def make_list(code, name, op=':='):
    """The words of a multi-line make assignment "NAME op \\ word \\ ... word"."""
    found = re.search(r'^%s %s \\\n((?:[ \t]+\S+ \\\n)*[ \t]+\S+)\n' % (re.escape(name), re.escape(op)), code, re.M)
    if not found:
        raise Refused('no list %s %s' % (name, op))
    return [line.strip().rstrip('\\').strip() for line in found.group(1).splitlines()]


def fetch_lists(script):
    """([(sha256, path)], {path: (patched sha256, [edits])}) of fetch-donor.sh."""
    def heredoc(name):
        found = re.search(r"\n%s\(\) \{\n    cat <<'EOF'\n(.*?)\nEOF\n\}" % name, script, re.S)
        if not found:
            raise Refused('fetch-donor.sh has no %s() list' % name)
        return [line for line in found.group(1).splitlines() if line.strip() and not line.startswith('#')]
    files = [tuple(line.split()) for line in heredoc('files')]
    patches = {}
    for line in heredoc('patches'):
        words = line.split()
        patches[words[0]] = (words[1], words[2:])
    return files, patches


def check_fetch(script):
    for needed in ('COMMIT=%s\n' % DONOR_COMMIT, 'RAW=https://raw.githubusercontent.com\n',
                   'REPO=TheMuppets/proprietary_vendor_motorola\n', 'DIR=msm8960dt-common/proprietary\n',
                   "--proto '=https' --tlsv1.2"):
        if needed not in script:
            raise Refused('fetch-donor.sh lacks %r: the files come over https from the pinned commit' % needed)
    files, patches = fetch_lists(script)
    for entry in files:
        if len(entry) != 2 or not re.fullmatch(r'[0-9a-f]{64}', entry[0]):
            raise Refused('fetch-donor.sh: %s is not "<sha256> <path>"' % (entry,))
    paths = [path for _, path in files]
    if len(paths) != 39 or len(set(paths)) != len(paths):
        raise Refused('fetch-donor.sh lists %d files (%d distinct): 39' % (len(paths), len(set(paths))))
    for path in paths:
        if os.path.basename(path) in LEFT_OUT or '..' in path or path.startswith('/'):
            raise Refused('fetch-donor.sh fetches %s' % path)
    if sorted(p for p in paths if 'chromatix' in p) != sorted('lib/libchromatix_ov8820_%s.so' % m for m in OV8820_MODES):
        raise Refused('the chromatix must be the five OV8820 files')
    if sorted(patches) != [FRAMEPROC] or patches[FRAMEPROC][1] != FRAMEPROC_EDITS:
        raise Refused('the patch must be %s at %s, not %s' % (FRAMEPROC, FRAMEPROC_EDITS, patches))
    patched = patches[FRAMEPROC][0]
    if not re.fullmatch(r'[0-9a-f]{64}', patched) or patched in [s for s, _ in files]:
        raise Refused('the patched file needs a sha256 of its own')
    verify, fetch = script.index('if [ "$mode" = verify ]'), script.index('command -v curl')
    if not verify < fetch or 'curl' in script[verify:fetch]:
        raise Refused('--verify must finish before the script looks at curl')
    return files, patches


def donor_libs(mk):
    return make_list(make_code(mk), 'Q20_CAMERA_DONOR_LIBS')


def donor_install_paths(mk):
    """The /vendor paths of every donor file an image of donor.mk holds, for both sensor names."""
    paths = ['/vendor/bin/mm-qcamera-daemon', '/vendor/lib/hw/camera.vendor.msm8960.so']
    paths += ['/vendor/lib/' + lib for lib in donor_libs(mk)]
    paths += ['/vendor/lib/libchromatix_ov8835_%s.so' % m for m in OV8835_MODES]
    paths += ['/vendor/lib/libchromatix_ov8820_%s.so' % m for m in OV8820_MODES]
    return paths


def check_donor_mk(mk, script):
    files, _ = fetch_lists(script)
    code = make_code(mk)
    fetched = sorted(os.path.basename(p) for _, p in files
                     if p.startswith('lib/') and not p.startswith('lib/hw/') and 'chromatix' not in p)
    if sorted(donor_libs(mk)) != fetched:
        raise Refused('Q20_CAMERA_DONOR_LIBS %s must be the fetched libraries %s' % (sorted(donor_libs(mk)), fetched))
    for needed in ('ifeq ($(BB2DROID_FLAVOUR),standard)\n$(error ',
                   'fetch-donor.sh --verify $(Q20_CAMERA_BLOBS) >/dev/null 2>&1 && echo ok),ok)\n$(error ',
                   'Q20_CAMERA_SENSOR ?= ov8835\n',
                   '$(Q20_CAMERA_BLOBS)/bin/mm-qcamera-daemon:$(TARGET_COPY_OUT_VENDOR)/bin/mm-qcamera-daemon',
                   '$(Q20_CAMERA_BLOBS)/lib/hw/camera.vendor.msm8960.so:$(TARGET_COPY_OUT_VENDOR)/lib/hw/camera.vendor.msm8960.so',
                   '$(foreach f,$(Q20_CAMERA_DONOR_LIBS),$(Q20_CAMERA_BLOBS)/lib/$(f):$(TARGET_COPY_OUT_VENDOR)/lib/$(f))',
                   '$(foreach m,%s,\\\n        $(Q20_CAMERA_BLOBS)/lib/libchromatix_ov8820_$(m).so:'
                   '$(TARGET_COPY_OUT_VENDOR)/lib/libchromatix_ov8835_$(m).so)' % ' '.join(OV8835_MODES)):
        if needed not in code:
            raise Refused('donor.mk lacks %r' % needed)
    if sorted(make_list(code, 'PRODUCT_PACKAGES', '+=')) != sorted(DONOR_PACKAGES):
        raise Refused('donor.mk packages %s, not %s' % (make_list(code, 'PRODUCT_PACKAGES', '+='), DONOR_PACKAGES))
    if 'provider@2.4-service' in code or re.search(r'\bSnap\b', code):
        raise Refused('donor.mk adds the provider service (the provider is passthrough) or a second Snap')


def check_board_donor(board, bp, mk, prop, manifest):
    code = make_code(board)
    if make_list(code, 'TARGET_PROCESS_SDK_VERSION_OVERRIDE', '+=') != ['/system/bin/cameraserver=22',
                                                                         '/vendor/bin/mm-qcamera-daemon=22']:
        raise Refused('target SDK 22 for /system/bin/cameraserver and /vendor/bin/mm-qcamera-daemon, nothing else')
    modules = re.findall(r'^cc_library_shared \{\n    name: "([^"]+)"', bp, re.M)
    libs = donor_libs(mk)
    shims = make_list(code, 'TARGET_LD_SHIM_LIBS', '+=')
    if len(shims) != 2:
        raise Refused('two shims, not %s' % shims)
    for entry in shims:
        found = re.fullmatch(r'/vendor/lib/([\w.-]+)\|([\w.-]+)\.so', entry)
        if not found or found.group(1) not in libs or found.group(2) not in modules or \
                found.group(2) not in make_list(make_code(mk), 'PRODUCT_PACKAGES', '+='):
            raise Refused('shim entry %s: a donor library in /vendor/lib and an installed shim module' % entry)
    for needed in ('DEVICE_MANIFEST_FILE += $(DEVICE_PATH)/camera/donor/manifest_camera_donor.xml',
                   'TARGET_VENDOR_PROP += $(DEVICE_PATH)/camera/donor/camera-donor.prop',
                   '    $(DEVICE_PATH)/camera/sepolicy \\\n    $(DEVICE_PATH)/camera/donor/sepolicy\n'):
        if needed not in code:
            raise Refused('BoardConfigDonor.mk lacks %r' % needed)
    if re.search(r'TARGET_HAS_LEGACY_CAMERA_HAL1|BOARD_USES_LEGACY_MMAP|USE_DEVICE_SPECIFIC_CAMERA', code):
        raise Refused('BoardConfigDonor.mk sets a switch that is not used here or that 18.1 no longer reads')
    lines = [line for line in prop.splitlines() if line and not line.startswith('#')]
    for needed in ('ro.hardware.camera=msm8960', 'camera2.portability.force_api=1'):
        if needed not in lines:
            raise Refused('camera-donor.prop lacks %s' % needed)
    if 'ro.hardware.camera=q20' in lines:
        raise Refused('camera-donor.prop must not pick the torch module')
    root = ET.fromstring(manifest)
    hal = root.find('hal')
    got = (hal.findtext('name'), hal.findtext('transport'), hal.find('transport').get('arch'), hal.findtext('version'),
           [i.text for i in hal.iter('instance')])
    if len(root.findall('hal')) != 1 or got != ('android.hardware.camera.provider', 'passthrough', '32', '2.4', ['legacy/0']):
        raise Refused('manifest_camera_donor.xml declares %s' % (got,))


def check_donor_bp(bp, camera_bp):
    for name in OPEN_MODULES:
        if not re.search(r'^cc_library_shared \{\n    name: "%s",\n    defaults: \["q20_camera_donor_defaults"\],' %
                         re.escape(name), bp, re.M):
            raise Refused('donor/Android.bp lacks the module %s (with the defaults)' % name)
    if not re.search(r'cc_defaults \{\n    name: "q20_camera_donor_defaults",\n    vendor: true,', bp) or '"-Werror",' not in bp:
        raise Refused('the donor modules must be vendor modules built with -Werror')
    wrapper = bp[bp.index('name: "camera.msm8960"'):]
    wrapper = wrapper[:wrapper.index('\n}\n')]
    for needed in ('relative_install_path: "hw",', '":q20_torch_srcs",', '"q20_torch_headers",', '"CameraWrapper.cpp",'):
        if needed not in wrapper:
            raise Refused('camera.msm8960 lacks %s' % needed)
    for needed in ('filegroup {\n    name: "q20_torch_srcs",\n    srcs: [\n        "torch.c",\n        "torch_node.c",\n    ],\n}',
                   'cc_library_headers {\n    name: "q20_torch_headers",\n    vendor: true,'):
        if needed not in camera_bp:
            raise Refused('camera/Android.bp lacks %r' % needed)


def check_wrapper(source):
    code = strip_c_comments(source)
    if not re.search(r'\.module_api_version = CAMERA_MODULE_API_VERSION_2_4,', code):
        raise Refused('the wrapper must be module API 2.4 (set_torch_mode)')
    if re.findall(r'(?:device_version|common\.version) = (CAMERA_DEVICE_API_VERSION_\w+);', code) != \
            ['CAMERA_DEVICE_API_VERSION_1_0'] * 2:
        raise Refused('every device of the wrapper is device API 1.0 (camera info and opened device)')
    if 'info->static_camera_characteristics = nullptr;' not in code:
        raise Refused('a HAL1 device has no static characteristics')
    if not re.search(r'\.set_torch_mode = setTorchMode,', code) or not re.search(r'\.set_callbacks = setCallbacksModule,', code):
        raise Refused('set_torch_mode and set_callbacks must be the wrapper\'s')
    returns = re.findall(r'return ([^;]*);', function(code, 'setTorchMode'))
    if returns != ['-EINVAL', '-EBUSY', 'q20_torch_set(gTorch, enabled) == 0 ? 0 : -EUSERS']:
        raise Refused('setTorchMode returns %s: only 0, -EINVAL, -EBUSY and -EUSERS' % returns)
    for needed in ('hw_get_module_by_class("camera", "vendor",', 'q20_torch_open(&gTorch, Q20_TORCH_NODE,',
                   'CameraParameters::KEY_VIDEO_STABILIZATION, CameraParameters::FALSE',
                   'reportTorch(TORCH_MODE_STATUS_NOT_AVAILABLE);', 'reportTorch(TORCH_MODE_STATUS_AVAILABLE_OFF);'):
        if needed not in code:
            raise Refused('CameraWrapper.cpp lacks %s' % needed)
    for literal in re.findall(r'"([^"\n]*)"', code):
        if re.match(r'/(sys|dev|proc|data|vendor|system)\b', literal):
            raise Refused('CameraWrapper.cpp names the path %s; the torch node comes from torch.h' % literal)


def check_shims(shims, qcopt, script):
    for name, symbols in SHIM_SYMBOLS.items():
        code = strip_c_comments(shims[name])
        for symbol in symbols:
            if not re.search(r'extern "C" __attribute__\(\(visibility\("default"\)\)\)[^;{]*\b%s\(' % symbol, code):
                raise Refused('%s does not define %s' % (name, symbol))
    code = strip_c_comments(shims['shim_sensorlistener.cpp'])
    for needed in ('template <>\nMutex Singleton<SensorManager>::sLock(Mutex::PRIVATE);',
                   'template <>\nSensorManager* Singleton<SensorManager>::sInstance = presetInstance();',
                   'getInstanceForPackage(', 'createEventQueue(android::String8(""), 0)'):
        if needed not in code:
            raise Refused('shim_sensorlistener.cpp lacks %r' % needed)
    size = re.search(r'static_assert\(sizeof\(android::GraphicBuffer\) == 0x([0-9a-f]+),',
                     strip_c_comments(shims['shim_graphicbuffer.cpp']))
    _, patches = fetch_lists(script)
    if not size or {edit.split(':')[2] for edit in patches[FRAMEPROC][1]} != {size.group(1)}:
        raise Refused('the GraphicBuffer size the shim asserts must be the patched allocation')
    code = strip_c_comments(qcopt)
    for name in ('perf_lock_acq(int handle, int duration, int list[], int numArgs)', 'perf_lock_rel(int handle)'):
        found = re.search(r'\nint %s\n\{(.*?)\n\}' % re.escape(name), code, re.S)
        if not found or re.findall(r'return ([^;]*);', found.group(1)) != ['0']:
            raise Refused('qc-opt.c: %s must return 0' % name)


def check_donor_rc(source):
    lines = [line.strip() for line in source.splitlines() if line.strip() and not line.strip().startswith('#')]
    def block(head):
        if head not in lines:
            raise Refused('init.q20.camera-donor.rc lacks %r' % head)
        out = []
        for line in lines[lines.index(head) + 1:]:
            if line.startswith(('on ', 'service ')):
                break
            out.append(line)
        return out
    service = block('service vendor.qcamerasvr /vendor/bin/mm-qcamera-daemon')
    groups = [line for line in service if line.startswith('group ')]
    if 'user camera' not in service or 'disabled' not in service or len(groups) != 1 or \
            not {'camera', 'system'} <= set(groups[0].split()[1:]) or any(l.startswith(('seclabel', 'user root')) for l in service):
        raise Refused('the daemon runs as user camera with the camera and system groups, disabled until started: %s' % service)
    if block('on property:sys.boot_completed=1 && property:vendor.q20.camera.server=1') != ['start vendor.qcamerasvr']:
        raise Refused('the daemon starts after the boot, with the camera server present, and nothing else there')
    if block('on property:init.svc.vendor.qcamerasvr=running') != ['restart cameraserver']:
        raise Refused('cameraserver must be restarted when the daemon runs')
    boot = block('on boot')
    for node in CAMERA_NODES:
        if 'chown system camera /dev/%s' % node not in boot or 'chmod 0660 /dev/%s' % node not in boot:
            raise Refused('/dev/%s must become system:camera 0660' % node)
    for line in boot:
        if line.startswith('chmod') and not line.startswith('chmod 0660 '):
            raise Refused('%r: the camera nodes are 0660' % line)
    if 'symlink /dev/config0 /dev/msm_camera/config0' not in boot:
        raise Refused('the daemon opens /dev/msm_camera/config0')
    if 'start vendor.qcamerasvr' in boot or any('class_start' in line for line in lines):
        raise Refused('the daemon must not start at boot')


def check_flavours_donor(flavours, mk):
    data = json.loads(flavours)
    forbidden = [entry['path'] for entry in data['flavours']['standard']['forbidden_files']]
    unpublishable = [entry['path'] for entry in data['not_for_publication']]
    for path in donor_install_paths(mk):
        if path not in forbidden or path not in unpublishable:
            raise Refused('%s must be forbidden in the standard flavour and listed as not for publication' % path)
    for path in forbidden + unpublishable:
        if re.search(r'camera\.msm8960\.so|libqc-opt|libshim_q20_', path):
            raise Refused('%s is ours (open source) and may be published' % path)
    if data['flavours']['standard']['fixed_switches'].get('Q20_CAMERA_HAL') != 'camera':
        raise Refused('the standard flavour fixes Q20_CAMERA_HAL=camera, so never the donor HAL')


def check_device_hooks(device_mk, board):
    for needed, where in (('ifeq ($(filter torch camera none donor,$(Q20_CAMERA_HAL)),)\n', 'device.mk'),
                          ('ifeq ($(Q20_CAMERA_HAL),donor)\ninclude $(LOCAL_PATH)/camera/donor/donor.mk\nendif\n', 'device.mk')):
        if needed not in device_mk:
            raise Refused('%s lacks %r' % (where, needed))
    if 'ifeq ($(Q20_CAMERA_HAL),donor)\ninclude $(DEVICE_PATH)/camera/donor/BoardConfigDonor.mk\nendif\n' not in board:
        raise Refused('BoardConfig.mk must include camera/donor/BoardConfigDonor.mk under donor only')
    if make_code(device_mk).count('camera/donor/') != 1 or make_code(board).count('camera/donor/') != 1:
        raise Refused('the donor pieces are named once, under the switch')


def check_gralloc(ion_h, priv_h, gralloc):
    if '#define Q20_ION_CAMERA_HEAP_ID 25\n' not in ion_h:
        raise Refused('the camera heap is ION heap 25')
    for needed in ('#define Q20_GRALLOC_USAGE_PRIVATE_IOMMU_HEAP 0x40000000u', '#define Q20_GRALLOC_USAGE_PRIVATE_MM_HEAP 0x80000000u'):
        if needed not in priv_h:
            raise Refused('gralloc_priv.h lacks %s' % needed)
    fields = re.search(r'// file-descriptors\n\s+int\s+(\w+);', priv_h)
    if not fields or fields.group(1) != 'fd':
        raise Refused('the buffer fd must be the handle\'s first field (native_handle data[0], which the HAL imports)')
    code = strip_c_comments(gralloc)
    usage = function(code, 'q20_camera_usage')
    # The camera heap by GRALLOC_USAGE_HW_CAMERA_WRITE alone: the qcom private heap bits may come with buffers the
    # camera never writes, and those must stay on the system heap.
    if 'GRALLOC_USAGE_HW_CAMERA_WRITE' not in usage:
        raise Refused('camera buffers are recognised by GRALLOC_USAGE_HW_CAMERA_WRITE')
    for bit in ('Q20_GRALLOC_USAGE_PRIVATE_IOMMU_HEAP', 'Q20_GRALLOC_USAGE_PRIVATE_MM_HEAP'):
        if bit in usage:
            raise Refused('the camera heap must not be chosen by %s alone' % bit)
    alloc = function(code, 'gralloc_alloc')
    # An image with upstream's camera HAL3 (hal3) keeps its camera buffers on the system heap.
    if not re.search(r'if \(!scanout && !hal3 && q20_camera_usage\(usage\)\) \{\s*err = ion_alloc_mapped\(size, cached, &fd, &base, '
                     r'Q20_ION_HEAP\(Q20_ION_CAMERA_HEAP_ID\), true\);\s*contiguous = err == 0;', alloc):
        raise Refused('camera buffers must be allocated from Q20_ION_CAMERA_HEAP_ID')
    if 'if (!scanout && !contiguous) flags |= private_handle_t::PRIV_FLAGS_NONCONTIGUOUS_MEM;' not in alloc:
        raise Refused('a camera-heap buffer must not be marked non-contiguous')
    if alloc.count('Q20_ION_HEAP(Q20_ION_CAMERA_HEAP_ID)') != 1:
        raise Refused('only camera buffers come from the camera heap')


def run_fetch_script(script_text, work):
    """Runs fetch-donor.sh with its lists replaced by a file of our own, with curl replaced by a stub that fails (so
    nothing is downloaded). Returns (status of the first run, of a second run, of --verify, the file's bytes)."""
    original = bytearray(range(256)) * 160
    for offset in (0x8a42, 0x8e82):
        original[offset] = 0x80
    original = bytes(original)
    patched = bytearray(original)
    for offset in (0x8a42, 0x8e82):
        patched[offset] = 0x98
    import hashlib
    sums = hashlib.sha256(original).hexdigest(), hashlib.sha256(bytes(patched)).hexdigest()
    files, _ = fetch_lists(script_text)
    text_ = script_text
    body = re.search(r"\nfiles\(\) \{\n    cat <<'EOF'\n(.*?)\nEOF\n\}", text_, re.S).group(1)
    text_ = text_.replace(body, '%s %s' % (sums[0], FRAMEPROC))
    body = re.search(r"\npatches\(\) \{\n    cat <<'EOF'\n(.*?)\nEOF\n\}", text_, re.S).group(1)
    text_ = text_.replace(body, '%s %s %s' % (FRAMEPROC, sums[1], ' '.join(FRAMEPROC_EDITS)))
    script = os.path.join(work, 'fetch.sh')
    with open(script, 'w') as out:
        out.write(text_)
    stub = os.path.join(work, 'bin')
    os.makedirs(stub)
    with open(os.path.join(stub, 'curl'), 'w') as out:
        out.write('#!/bin/sh\nexit 22\n')
    os.chmod(os.path.join(stub, 'curl'), 0o755)
    env = dict(os.environ, PATH=stub + os.pathsep + os.environ.get('PATH', ''))
    dest = os.path.join(work, 'out')
    os.makedirs(os.path.join(dest, 'lib'))
    target = os.path.join(dest, FRAMEPROC)
    with open(target, 'wb') as out:
        out.write(original)
    run = lambda *a: subprocess.run(['sh', script] + list(a), env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL).returncode
    first = run(dest)
    second = run(dest)
    verify = run('--verify', dest)
    with open(target, 'rb') as source:
        got = source.read()
    with open(target, 'wb') as out:
        out.write(original[:-1] + b'x')
    mismatch = run(dest)
    with open(target, 'rb') as source:
        kept = source.read()
    return first, second, verify, got == bytes(patched), mismatch, kept == original[:-1] + b'x'


# ---------------------------------------------------------------- tests

class Base(unittest.TestCase):
    def refused(self, check, args, index, old, new, count=1):
        args = list(args)
        self.assertEqual(args[index].count(old), count, old)
        args[index] = args[index].replace(old, new)
        with self.assertRaises(Refused, msg=new):
            check(*args)


class CameraC(Base):
    def setUp(self):
        self.source = text(CAMERA, 'camera.c')

    def bad(self, old, new, count=1):
        self.refused(check_camera_c, [self.source], 0, old, new, count)

    def test_repository_file(self):
        check_camera_c(self.source)
        chars = characteristics(strip_c_comments(self.source))
        self.assertEqual(chars['ANDROID_LENS_FACING'], ['ANDROID_LENS_FACING_BACK'])
        self.assertEqual(chars['ANDROID_FLASH_INFO_AVAILABLE'], ['ANDROID_FLASH_INFO_AVAILABLE_TRUE'])

    def test_facing_and_flash(self):
        self.bad('{ANDROID_LENS_FACING_BACK}', '{ANDROID_LENS_FACING_FRONT}')
        self.bad('{ANDROID_FLASH_INFO_AVAILABLE_TRUE}', '{ANDROID_FLASH_INFO_AVAILABLE_FALSE}')
        self.bad('    Q20_ENTRY(ANDROID_SENSOR_ORIENTATION, k_orientation),\n', '')
        self.bad('{Q20_CAMERA_ORIENTATION}', '{Q20_CAMERA_ORIENTATION, 0}')

    def test_no_capability(self):
        self.bad('Q20_EMPTY(ANDROID_REQUEST_AVAILABLE_CAPABILITIES)',
                 'Q20_ENTRY(ANDROID_REQUEST_AVAILABLE_CAPABILITIES, k_caps)')
        self.bad('static const float k_max_zoom', 'static const uint8_t k_caps[] = '
                 '{ANDROID_REQUEST_AVAILABLE_CAPABILITIES_SYSTEM_CAMERA};\nstatic const float k_max_zoom')

    def test_stream_map(self):
        self.bad('    HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED, 640, 480, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT,\n', '')
        self.bad('    Q20_ENTRY(ANDROID_SCALER_AVAILABLE_STALL_DURATIONS, k_stall_durations),\n', '')
        self.bad('    HAL_PIXEL_FORMAT_YCbCr_420_888, 640, 480, 33333333,\n', '')

    def test_key_lists(self):
        self.bad('    ANDROID_SENSOR_INFO_PIXEL_ARRAY_SIZE,\n', '')
        self.bad('    Q20_EMPTY(ANDROID_REQUEST_AVAILABLE_REQUEST_KEYS),\n', '')

    def test_versions(self):
        self.bad('CAMERA_DEVICE_API_VERSION_3_3;', 'CAMERA_DEVICE_API_VERSION_3_2;')
        self.bad('CAMERA_DEVICE_API_VERSION_3_3;', 'CAMERA_DEVICE_API_VERSION_3_6;')
        self.bad('CAMERA_MODULE_API_VERSION_2_4,', 'CAMERA_MODULE_API_VERSION_2_3,')

    def test_module_fields(self):
        self.bad('.set_callbacks = q20_set_callbacks,', '.set_callbacks = NULL,')
        self.bad('.get_vendor_tag_ops = NULL,', '.get_vendor_tag_ops = q20_vendor_tags,')
        self.bad('info->conflicting_devices_length = 0;', 'info->conflicting_devices_length = 1;')

    def test_torch_return_values(self):
        self.bad('== 0 ? 0 : -EUSERS;', '== 0 ? 0 : -EIO;')
        self.bad('== 0 ? 0 : -EUSERS;', '== 0 ? 0 : -ENOSYS;')
        self.bad('        return -EINVAL;\n    return q20_torch_set', '        return -ENODEV;\n    return q20_torch_set')

    def test_open(self):
        self.bad('        q20_torch_set(g_torch, 0);\n', '')
        self.bad('    return -ENODEV;\n}', '    return 0;\n}')


class Sources(Base):
    def setUp(self):
        self.sources = dict((name, text(CAMERA, name)) for name in SOURCES)

    def bad(self, name, old, new):
        sources = dict(self.sources)
        self.assertEqual(sources[name].count(old), 1, old)
        sources[name] = sources[name].replace(old, new)
        with self.assertRaises(Refused, msg=new):
            check_sources(sources)

    def test_repository_files(self):
        check_sources(self.sources)

    def test_node(self):
        self.bad('torch.h', '#define Q20_TORCH_NODE "%s"' % NODE, '#define Q20_TORCH_NODE "/sys/class/leds/flash/brightness"')
        self.bad('camera.c', 'rc = q20_torch_open(&g_torch, Q20_TORCH_NODE,',
                 'rc = q20_torch_open(&g_torch, "/sys/class/leds/torch/limit_s",')
        self.bad('torch_node.c', 'int fd = open(node, O_WRONLY | O_CLOEXEC);',
                 'int fd = open(node, O_WRONLY | O_CLOEXEC | O_CREAT, 0644);')
        self.bad('torch_node.c', 'on ? "1\\n" : "0\\n";', 'on ? "255\\n" : "0\\n";')
        self.bad('torch.c', '        rc = -EUSERS;\n        goto out;', '        rc = -EIO;\n        goto out;')


class Configuration(Base):
    def test_rc(self):
        source = text(CAMERA, 'init.q20.camera.rc')
        check_rc(source)
        self.refused(check_rc, [source], 0, 'chmod 0644', 'chmod 0666')
        self.refused(check_rc, [source], 0, 'chown cameraserver cameraserver', 'chown cameraserver camera')
        self.refused(check_rc, [source], 0, NODE, '/sys/class/leds/torch/limit_s', count=2)

    def test_sepolicy(self):
        args = [text(CAMERA, 'sepolicy', 'file_contexts'), text(CAMERA, 'sepolicy', 'q20_camera.te')]
        check_sepolicy(*args)
        self.refused(check_sepolicy, args, 0, REAL_NODE + ' ', '/sys/devices/platform/q20-torch/leds/torch(/.*)? ')
        self.refused(check_sepolicy, args, 1, 'allow hal_camera_default q20_sysfs_torch:file rw_file_perms;',
                     'allow hal_camera_default q20_sysfs_torch:file rw_file_perms;\n'
                     'allow hal_light_default q20_sysfs_torch:file rw_file_perms;')
        self.refused(check_sepolicy, args, 1, 'allow hal_camera_default sysfs_leds:lnk_file read;',
                     'allow hal_camera_default sysfs_leds:file rw_file_perms;')
        self.refused(check_sepolicy, args, 1, 'type q20_sysfs_torch, sysfs_type, fs_type;', 'type q20_sysfs_torch, fs_type;')

    def test_manifest(self):
        source = text(DEVICE, 'manifest_camera.xml')
        check_manifest(ET.fromstring(source))
        for old, new in (('<instance>legacy/0</instance>', '<instance>external/0</instance>'),
                         ('<version>2.4</version>', '<version>2.5</version>'),
                         ('<transport>hwbinder</transport>', '<transport>passthrough</transport>')):
            self.refused(lambda s: check_manifest(ET.fromstring(s)), [source], 0, old, new)

    def test_feature(self):
        source = text(CAMERA, 'q20-camera-flash.xml')
        check_feature(ET.fromstring(source.split('?>', 1)[1]))
        self.refused(lambda s: check_feature(ET.fromstring(s.split('?>', 1)[1])), [source], 0,
                     '<feature name="android.hardware.camera.flash" />',
                     '<feature name="android.hardware.camera.flash" />\n    <feature name="android.hardware.camera" />')

    def test_prop_and_build_file(self):
        args = [text(CAMERA, 'camera.prop'), text(CAMERA, 'Android.bp')]
        check_prop_and_bp(*args)
        self.refused(check_prop_and_bp, args, 0, 'ro.hardware.camera=q20', 'ro.hardware.camera=classic')
        self.refused(check_prop_and_bp, args, 1, '"-Werror",', '')

    def test_build_switches(self):
        args = [text(DEVICE, 'device.mk'), text(DEVICE, 'BoardConfig.mk'), text(ROOT, 'devices', 'classic', 'android', 'flavours.json')]
        check_build(*args)
        self.refused(check_build, args, 0, '\nQ20_CAMERA_HAL ?= camera\n', '\nQ20_CAMERA_HAL ?= torch\n')
        self.refused(check_build, args, 1, '\nQ20_CAMERA_HAL ?= camera\n', '\nQ20_CAMERA_HAL ?= none\n')
        self.refused(check_build, args, 0, '\nQ20_CAMERA_HAL ?= camera\n',
                     '\nifeq ($(BB2DROID_FLAVOUR),dev)\nQ20_CAMERA_HAL ?= camera\nelse\nQ20_CAMERA_HAL ?= none\nendif\n')
        self.refused(check_build, args, 0, '    camera.q20\n', '    camera.default\n')
        self.refused(check_build, args, 2, '"Q20_CAMERA_HAL": "camera",', '"Q20_CAMERA_HAL": "none",')
        self.refused(check_build, args, 2, '"Q20_CAMERA_HAL": "camera",', '"Q20_CAMERA_HAL": "donor",')
        self.refused(check_build, args, 1, 'ifeq ($(Q20_CAMERA_HAL),torch)\nBOARD_VENDOR_SEPOLICY_DIRS',
                     'ifeq ($(Q20_CAMERA_HAL),torch)\nendif\nBOARD_VENDOR_SEPOLICY_DIRS')

    def test_boot_configurations(self):
        boot = os.path.join(ROOT, 'devices', 'classic', 'boot')
        args = [text(boot, 'development.json'), text(boot, 'default.json')]
        check_boot(*args)
        self.refused(check_boot, args, 0, ' q20_torch=on', '')
        self.refused(check_boot, args, 0, ' q20_torch=on', ' q20_torch=on q20_torch=off')
        self.refused(check_boot, args, 1, '"cmdline": "', '"cmdline": "q20_torch=on ')
        self.refused(check_boot, args, 0, 'q20_thermal=on ', '')


class Donor(Base):
    def setUp(self):
        self.script = text(DONOR, 'fetch-donor.sh')
        self.mk = text(DONOR, 'donor.mk')
        self.board = text(DONOR, 'BoardConfigDonor.mk')
        self.bp = text(DONOR, 'Android.bp')

    def test_fetch_list(self):
        check_fetch(self.script)
        self.refused(check_fetch, [self.script], 0, ' lib/libmmjpeg.so\n', ' lib/libmmjpeg.so\n'
                     'd47003330221d3ddcd22087c569c9f65b0a47b5e6df85844388d55ee7dc9f622 lib/libmmipl.so\n')
        self.refused(check_fetch, [self.script], 0, 'c2c7f831427467b9884a87d9c91ce69158090589ffc8786d8760bb09951119ea lib/libmercury.so\n', '')
        self.refused(check_fetch, [self.script], 0, ' 8a42:80:98 8e82:80:98', ' 8a42:80:98')
        self.refused(check_fetch, [self.script], 0, 'COMMIT=a4cfd5bd', 'COMMIT=b4cfd5bd')
        self.refused(check_fetch, [self.script], 0, "--proto '=https' --tlsv1.2", '--insecure')

    def test_fetch_script_runs(self):
        if shutil.which('sh') is None or shutil.which('od') is None or shutil.which('dd') is None:
            self.skipTest('needs sh, od and dd')
        work = tempfile.mkdtemp(prefix='b2d-donor-')
        try:
            first, second, verify, patched, mismatch, kept = run_fetch_script(self.script, work)
        finally:
            shutil.rmtree(work)
        self.assertEqual((first, second, verify), (0, 0, 0))
        self.assertTrue(patched, 'the file is patched at 0x8a42 and 0x8e82')
        self.assertNotEqual(mismatch, 0, 'a file that matches neither sha256 needs a download, and the stub fails it')
        self.assertTrue(kept, 'a failed download leaves the file in place untouched')

    def test_verify_without_files(self):
        work = tempfile.mkdtemp(prefix='b2d-donor-')
        try:
            status = subprocess.run(['sh', os.path.join(DONOR, 'fetch-donor.sh'), '--verify', work],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        finally:
            shutil.rmtree(work)
        self.assertEqual(status, 1)

    def test_product(self):
        args = [self.mk, self.script]
        check_donor_mk(*args)
        self.refused(check_donor_mk, args, 0, '    libgemini.so \\\n', '')
        self.refused(check_donor_mk, args, 0, 'ifeq ($(BB2DROID_FLAVOUR),standard)\n$(error ', 'ifeq ($(BB2DROID_FLAVOUR),none)\n$(error ')
        self.refused(check_donor_mk, args, 0, '    camera.device@1.0-impl \\\n', '    camera.device@1.0-impl \\\n'
                     '    android.hardware.camera.provider@2.4-service \\\n')
        self.refused(check_donor_mk, args, 0, '    libqc-opt \\\n', '')
        self.refused(check_donor_mk, args, 0, 'libchromatix_ov8835_$(m).so)', 'libchromatix_ov8820_$(m).so)')

    def test_board(self):
        args = [self.board, self.bp, self.mk, text(DONOR, 'camera-donor.prop'), text(DONOR, 'manifest_camera_donor.xml')]
        check_board_donor(*args)
        self.refused(check_board_donor, args, 0, '/system/bin/cameraserver=22', '/system/vendor/bin/cameraserver=22')
        self.refused(check_board_donor, args, 0, '    /vendor/bin/mm-qcamera-daemon=22\n',
                     '    /vendor/bin/mm-qcamera-daemon=22 \\\n    /system/bin/mediaserver=22\n')
        self.refused(check_board_donor, args, 0, '|libshim_q20_graphicbuffer.so', '|libshim_graphicbuffer.so')
        self.refused(check_board_donor, args, 3, 'ro.hardware.camera=msm8960', 'ro.hardware.camera=q20')
        self.refused(check_board_donor, args, 4, '<transport arch="32">passthrough</transport>', '<transport>hwbinder</transport>')

    def test_build_files(self):
        args = [self.bp, text(CAMERA, 'Android.bp')]
        check_donor_bp(*args)
        self.refused(check_donor_bp, args, 0, '        ":q20_torch_srcs",\n', '        "../torch.c",\n')
        self.refused(check_donor_bp, args, 1, '        "torch_node.c",\n    ],\n}', '    ],\n}')

    def test_wrapper(self):
        source = text(DONOR, 'CameraWrapper.cpp')
        check_wrapper(source)
        self.refused(check_wrapper, [source], 0, 'CAMERA_MODULE_API_VERSION_2_4,', 'CAMERA_MODULE_API_VERSION_1_0,')
        self.refused(check_wrapper, [source], 0, '            return -EBUSY;', '            return -EIO;')
        self.refused(check_wrapper, [source], 0, 'info->device_version = CAMERA_DEVICE_API_VERSION_1_0;',
                     'info->device_version = CAMERA_DEVICE_API_VERSION_3_2;')
        self.refused(check_wrapper, [source], 0, '        reportTorch(TORCH_MODE_STATUS_NOT_AVAILABLE);\n', '')

    def test_shims(self):
        args = [dict((name, text(DONOR, name)) for name in SHIM_SYMBOLS), text(DONOR, 'qc-opt.c'), self.script]
        check_shims(*args)
        for name, old in (('shim_graphicbuffer.cpp', '_ZN7android13GraphicBuffer4lockEjPPv('),
                          ('shim_sensorlistener.cpp', '_ZN7android13SensorManager16createEventQueueEv(')):
            shims = dict(args[0])
            shims[name] = shims[name].replace(old, old[:-1] + 'X(')
            with self.assertRaises(Refused):
                check_shims(shims, args[1], args[2])
        shims = dict(args[0])
        shims['shim_graphicbuffer.cpp'] = shims['shim_graphicbuffer.cpp'].replace('== 0x98,', '== 0xa0,')
        with self.assertRaises(Refused):
            check_shims(shims, args[1], args[2])
        self.refused(check_shims, args, 1, '    (void)handle;\n    return 0;\n}', '    return handle;\n}')

    def test_rc(self):
        source = text(DONOR, 'init.q20.camera-donor.rc')
        check_donor_rc(source)
        self.refused(check_donor_rc, [source], 0, '    chmod 0660 /dev/video100\n', '    chmod 0666 /dev/video100\n')
        self.refused(check_donor_rc, [source], 0, '    chown system camera /dev/v4l-subdev15\n', '')
        self.refused(check_donor_rc, [source], 0, '    user camera\n', '    user root\n')
        self.refused(check_donor_rc, [source], 0, '    restart cameraserver\n', '')
        self.refused(check_donor_rc, [source], 0, 'on property:sys.boot_completed=1 && property:vendor.q20.camera.server=1',
                     'on property:vendor.q20.camera.server=1')

    def test_hooks_and_flavours(self):
        device_mk, board = text(DEVICE, 'device.mk'), text(DEVICE, 'BoardConfig.mk')
        check_device_hooks(device_mk, board)
        self.refused(check_device_hooks, [device_mk, board], 0, 'filter torch camera none donor,', 'filter torch camera none,')
        self.refused(check_device_hooks, [device_mk, board], 1, 'ifeq ($(Q20_CAMERA_HAL),donor)\ninclude',
                     'ifeq ($(Q20_CAMERA_HAL),torch)\ninclude')
        flavours = text(ROOT, 'devices', 'classic', 'android', 'flavours.json')
        check_flavours_donor(flavours, self.mk)
        self.refused(check_flavours_donor, [flavours, self.mk], 0, '{"path": "/vendor/lib/libmmjpeg.so", ',
                     '{"path": "/vendor/lib/x", ', count=2)
        self.refused(check_flavours_donor, [flavours, self.mk], 0, '"Q20_CAMERA_HAL": "camera",', '"Q20_CAMERA_HAL": "donor",')

    def test_gralloc(self):
        args = [text(GRALLOC, 'q20_ion.h'), text(GRALLOC, 'gralloc_priv.h'), text(GRALLOC, 'gralloc.cpp')]
        check_gralloc(*args)
        self.refused(check_gralloc, args, 0, '#define Q20_ION_CAMERA_HEAP_ID 25\n', '#define Q20_ION_CAMERA_HEAP_ID 8\n')
        self.refused(check_gralloc, args, 2, 'return ((unsigned int)usage & GRALLOC_USAGE_HW_CAMERA_WRITE) != 0;',
                     'return ((unsigned int)usage & 0x20000) != 0;')
        self.refused(check_gralloc, args, 2, 'return ((unsigned int)usage & GRALLOC_USAGE_HW_CAMERA_WRITE) != 0;',
                     'return ((unsigned int)usage & (GRALLOC_USAGE_HW_CAMERA_WRITE | Q20_GRALLOC_USAGE_PRIVATE_IOMMU_HEAP)) != 0;')
        self.refused(check_gralloc, args, 2, 'if (!scanout && !contiguous) flags |=', 'if (!scanout) flags |=')
        self.refused(check_gralloc, args, 1, '    int     fd;\n    int     fd_metadata;', '    int     fd_metadata;\n    int     fd;')


if __name__ == '__main__':
    unittest.main(verbosity=1, argv=sys.argv[:1] + sys.argv[1:])
