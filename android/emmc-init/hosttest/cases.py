# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Maps for q20-emmc-init's reader, each with the verdict and the lines it must print."""
import os
import subprocess
import sys
import zlib

USER0, USER0_SIZE, MIB = 2883584, 27893760, 2048          # sectors
SMALL_SIZE = 27652096                                     # user0 on the smaller of the two eMMC chips seen
FIRMWARE = 3145728
MARKER = 1048576


def build(files, extents, crc=None, first='BB2DROID-EMMC-MAP 1', device=(USER0, USER0_SIZE), pad=0):
    lines = [first, 'device /dev/emmc/user0 offset %d size %d' % device]
    lines += ['file %s bytes %d inplace 1' % item for item in files]
    lines += ['extent %s %d %d %d' % item for item in extents]
    text = ''.join(line + '\n' for line in lines)
    text += 'crc32 %08x\n' % (zlib.crc32(text.encode()) if crc is None else crc)
    return text.encode() + bytes(pad)


SYS, VEN, DATA = 1200 * MIB, 128 * MIB, 512 * MIB
BASE_FILES = [('system.img', SYS * 512), ('vendor.img', VEN * 512), ('userdata.img', DATA * 512)]
at = USER0 + 1000 * MIB
BASE_EXT = [('system.img', 0, at, 600 * MIB), ('system.img', 600 * MIB, at + 700 * MIB, 600 * MIB),
            ('vendor.img', 0, at + 1400 * MIB, VEN), ('userdata.img', 0, at + 1600 * MIB, DATA)]
FW_FILE = [('firmware.img', FIRMWARE)]
FW_EXT = [('firmware.img', 0, at + 2200 * MIB, FIRMWARE // 512)]
# the boot chooser's marker file, written by Android: in two extents here, so that both must reach the fence
MK_FILE = [('marker.img', MARKER)]
MK_EXT = [('marker.img', 0, at + 2300 * MIB, 1024), ('marker.img', 1024, at + 2400 * MIB, MARKER // 512 - 1024)]
ALL_FILES, ALL_EXT = BASE_FILES + FW_FILE + MK_FILE, BASE_EXT + FW_EXT + MK_EXT
# userdata after the installer made it bigger in place (emmc-map grow): its first extent where it was, then 74 more
# pieces of 124 MiB with gaps between them, after the marker file
PIECE = 124 * MIB
GROWN = DATA + 74 * PIECE
GROWN_FILES = BASE_FILES[:2] + [('userdata.img', GROWN * 512)] + FW_FILE + MK_FILE
GROWN_EXT = BASE_EXT[:3] + [('userdata.img', 0, at + 1600 * MIB, DATA)] + \
    [('userdata.img', DATA + n * PIECE, at + 2500 * MIB + n * (PIECE + MIB), PIECE) for n in range(74)] + FW_EXT + MK_EXT
# what fence() writes for ALL_EXT: the extents of userdata and of marker, nothing else, then the seal
FENCE_ALL = ''.join('allow %d %d\n' % (e[2], e[3]) for e in ALL_EXT
                    if e[0] in ('userdata.img', 'marker.img')) + 'seal\n'

CASES = [
    ('three files', build(BASE_FILES, BASE_EXT), 0, ['map ok: 4 extents', 'firmware 0 bytes']),
    ('with the firmware area', build(BASE_FILES + FW_FILE, BASE_EXT + FW_EXT), 0,
     ['map ok: 5 extents', 'firmware %d bytes' % FIRMWARE]),
    ('padded with zero bytes, as in the slot', build(BASE_FILES + FW_FILE, BASE_EXT + FW_EXT, pad=12000), 0,
     ['map ok: 5 extents']),
    ('an empty slot', b'BB2DROID-EMMC-MAP-SLOT 1\n' + bytes(16000), -1, ['empty map slot']),
    ('a firmware file of another size', build(BASE_FILES + [('firmware.img', FIRMWARE + 512)],
                                              BASE_EXT + [('firmware.img', 0, at + 2200 * MIB, FIRMWARE // 512 + 1)]),
     -1, ['file line refused: file firmware.img']),
    ('a wrong crc32', build(BASE_FILES, BASE_EXT, crc=0x12345678), -1, ['crc32 wrong']),
    ('no vendor', build([BASE_FILES[0], BASE_FILES[2]], [e for e in BASE_EXT if e[0] != 'vendor.img']), -1,
     ['the map has no vendor']),
    ('overlapping extents', build(BASE_FILES, BASE_EXT[:3] + [('userdata.img', 0, at + 1400 * MIB, DATA)]), -1,
     ['overlap']),
    ('an extent past user0', build(BASE_FILES, BASE_EXT[:3] + [('userdata.img', 0, USER0 + USER0_SIZE - 10, DATA)]),
     -1, ['extent line refused']),
    ('a gap in a file', build(BASE_FILES, [BASE_EXT[0], ('system.img', 601 * MIB, at + 700 * MIB, 599 * MIB)]
                              + BASE_EXT[2:]), -1, ['system: extent at file sector']),
    ('another user0', build(BASE_FILES, BASE_EXT, device=(0, USER0_SIZE)), -1, ['user0 in the map is 0+']),
    ('another end of user0', build(BASE_FILES, BASE_EXT, device=(USER0, USER0_SIZE - 8)), -1,
     ['not %d+%d: not the map of this eMMC' % (USER0, USER0_SIZE)]),
    ('an unknown file', build(BASE_FILES + [('other.img', 512)], BASE_EXT), -1, ['file line refused']),
    ('a line after the crc32 line', build(BASE_FILES, BASE_EXT) + b'extent x 0 0 1\n', -1,
     ['a line after the crc32 line']),
    ('with the firmware area and the marker file', build(ALL_FILES, ALL_EXT), 0,
     ['map ok: 7 extents', 'marker %d bytes' % MARKER, 'marker=%d' % MARKER]),
    ('the marker file without the firmware area', build(BASE_FILES + MK_FILE, BASE_EXT + MK_EXT), 0,
     ['map ok: 6 extents', 'firmware 0 bytes, marker %d bytes' % MARKER]),
    ('a marker file of another size', build(BASE_FILES + [('marker.img', MARKER * 2)],
                                            BASE_EXT + [('marker.img', 0, at + 2300 * MIB, MARKER // 256)]),
     -1, ['file line refused: file marker.img']),
    ('a marker file not covered to its end', build(BASE_FILES + MK_FILE, BASE_EXT + MK_EXT[:1]), -1,
     ['marker: extents cover 1024 sectors']),
    ('a marker extent overlapping userdata', build(BASE_FILES + MK_FILE,
                                                   BASE_EXT + [('marker.img', 0, at + 1600 * MIB, MARKER // 512)]),
     -1, ['overlap']),
    ('a marker extent past user0', build(BASE_FILES + MK_FILE,
                                         BASE_EXT + [('marker.img', 0, USER0 + USER0_SIZE - 100, MARKER // 512)]),
     -1, ['extent line refused: extent marker.img']),
    ('two marker files', build(ALL_FILES + MK_FILE, ALL_EXT), -1, ['file line refused: file marker.img']),
    ('a grown userdata in 75 extents', build(GROWN_FILES, GROWN_EXT), 0,
     ['map ok: 81 extents', 'userdata=%d' % (GROWN * 512)]),
]

# The same reader on a phone with the smaller chip (30535680 sectors): its own map is read, the map of a phone with
# the larger one is not, and neither is an extent that ends past the chip.
SMALL_CASES = [
    ('the smaller eMMC', build(ALL_FILES, ALL_EXT, device=(USER0, SMALL_SIZE)), 0, ['map ok: 7 extents']),
    ('the map of a phone with the larger eMMC', build(ALL_FILES, ALL_EXT), -1, ['not the map of this eMMC']),
    ('an extent past the end of the smaller eMMC',
     build(BASE_FILES, BASE_EXT[:3] + [('userdata.img', 0, USER0 + SMALL_SIZE - DATA + 8, DATA)],
           device=(USER0, SMALL_SIZE)), -1, ['extent line refused']),
    ('an extent up to the end of the smaller eMMC',
     build(BASE_FILES, BASE_EXT[:3] + [('userdata.img', 0, USER0 + SMALL_SIZE - DATA, DATA)],
           device=(USER0, SMALL_SIZE)), 0, ['map ok: 4 extents']),
]

# The write fence: the lines fence() writes for a map that was read (it then finds no sealed fence on the computer).
FENCE_CASES = [
    ('the fence gets userdata and marker only', build(ALL_FILES, ALL_EXT), FENCE_ALL),
    ('without a marker file the fence gets userdata only', build(BASE_FILES + FW_FILE, BASE_EXT + FW_EXT),
     ''.join('allow %d %d\n' % (e[2], e[3]) for e in BASE_EXT if e[0] == 'userdata.img') + 'seal\n'),
    # every extent of a grown userdata reaches the fence, in the map's order; how many it takes is the kernel's
    # limit (Q20_EMMC_MAX_EXTENTS), which the installer counts before it records a map
    ('a grown userdata: all 77 writable extents (75 of userdata, 2 of marker)', build(GROWN_FILES, GROWN_EXT),
     ''.join('allow %d %d\n' % (e[2], e[3]) for e in GROWN_EXT if e[0] in ('userdata.img', 'marker.img')) + 'seal\n'),
]


def main():
    tool, work = sys.argv[1], sys.argv[2]
    failed = 0
    runs = [case + (USER0 + USER0_SIZE,) for case in CASES] + [case + (USER0 + SMALL_SIZE,) for case in SMALL_CASES]
    for n, (name, data, rc, wanted, sectors) in enumerate(runs):
        path = os.path.join(work, 'map%d' % n)
        with open(path, 'wb') as out:
            out.write(data)
        done = subprocess.run([tool, path, str(sectors)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        text = done.stdout.decode() + done.stderr.decode()
        good = done.returncode == 0 and ('rc=%d ' % rc) in text and all(w in text for w in wanted)
        print('%s %s' % ('PASS' if good else 'FAIL', name))
        if not good:
            failed += 1
            print('  ' + text.replace('\n', '\n  '))
    for n, (name, data, lines) in enumerate(FENCE_CASES):
        path, fence = os.path.join(work, 'fmap%d' % n), os.path.join(work, 'fence%d' % n)
        with open(path, 'wb') as out:
            out.write(data)
        open(fence, 'w').close()
        done = subprocess.run([tool, path, str(USER0 + USER0_SIZE), fence], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        text = done.stdout.decode() + done.stderr.decode()
        with open(fence) as written:
            got = written.read()
        good = done.returncode == 0 and 'rc=0 ' in text and got == lines and 'fence=-1' in text
        print('%s %s' % ('PASS' if good else 'FAIL', name))
        if not good:
            failed += 1
            print('  ' + text.replace('\n', '\n  ') + '  written to the fence:\n  ' + got.replace('\n', '\n  '))
    print('emmc-init map reader: %d cases, %d failed' % (len(runs) + len(FENCE_CASES), failed))
    sys.exit(1 if failed else 0)


main()
