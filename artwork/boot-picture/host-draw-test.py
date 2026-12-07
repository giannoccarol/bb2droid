# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Run the kernel's picture-drawing code on the build host (no build container, no phone).
#
#   python3 host-draw-test.py                      files taken from the kernel patch series
#   python3 host-draw-test.py <board-q20-display.c> <board-q20-display-logo.h> <png> [out.png]
#
# q20_fb_logo_cells() and q20_fb_step_logo() are cut out of board-q20-display.c as they are and
# compiled with cc (q20_fb_rect is a stand-in with the same behaviour), and the 720x720 buffer
# they fill is compared pixel by pixel with the PNG.  Deliberately damaged data (one byte more,
# one byte less, a colour index out of range) must take the "bad" path and leave only the
# background.  Without arguments the C file and the header are rebuilt from
# kernel/msm8960/patches, the PNG is q20_logo.png next to this script, and the header of the
# series is also compared with what gen-logo-header.py makes from that PNG today.
from __future__ import print_function

import io
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
gen = __import__('gen-logo-header')

from_series = len(sys.argv) < 4
if from_series:
    KDIR = os.path.join(HERE, '..', '..', 'kernel', 'msm8960')
    sys.path.insert(0, KDIR)
    from series_files import extract
    tree = extract(['arch/arm/mach-msm/board-q20-display.c', 'arch/arm/mach-msm/board-q20-display-logo.h'],
                   os.path.join(HERE, 'out', 'work', 'host-draw-test'))
    c_path = os.path.join(tree, 'arch/arm/mach-msm/board-q20-display.c')
    h_path = os.path.join(tree, 'arch/arm/mach-msm/board-q20-display-logo.h')
    png = os.path.join(HERE, 'q20_logo.png')
    out_png = None
else:
    c_path, h_path, png = sys.argv[1:4]
    out_png = sys.argv[4] if len(sys.argv) > 4 else None
src = io.open(c_path, encoding='utf-8').read()
m = re.search(r'\nstatic void q20_fb_logo_cells\(.*?\nstatic int q20_fb_step_logo\(void\)\n\{.*?\n\}\n', src, re.S)
if not m:
    sys.exit('host-draw-test: q20_fb_step_logo() not found in %s' % c_path)
fn = m.group(0)
header = io.open(h_path, encoding='ascii').read()

if from_series:
    class _Args(object):
        cell = 0
        source_name = None
    fresh = gen.header_text(png, _Args())[0]
    code = lambda t: t.split('*/', 1)[1]
    if code(fresh) != code(header):
        sys.exit('host-draw-test: the header in the patch series was not made from %s' % png)
    print('series header: palette and data are what gen-logo-header.py makes from q20_logo.png' +
          ('' if fresh == header else ' (only the leading comment differs)'))

PRELUDE = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define BUILD_BUG_ON(c) ((void)sizeof(char[1 - 2 * !!(c)]))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define pr_info(...) fprintf(stderr, "info: " __VA_ARGS__)
#define pr_err(...) fprintf(stderr, "err: " __VA_ARGS__)
#define Q20_XRES 720
#define Q20_YRES 720
static u32 fb[Q20_XRES * Q20_YRES];
static void q20_fb_rect(int x, int y, int w, int h, u32 rgb)
{
	int i, j;
	if (x < 0 || y < 0 || x + w > Q20_XRES || y + h > Q20_YRES) {
		fprintf(stderr, "rect out of range %d %d %d %d\n", x, y, w, h);
		return;
	}
	for (j = y; j < y + h; j++)
		for (i = x; i < x + w; i++)
			fb[j * Q20_XRES + i] = rgb;
}
'''
MAIN = r'''
int main(void)
{
	int i;
	q20_fb_step_logo();
	for (i = 0; i < Q20_XRES * Q20_YRES; i++) {
		putchar(fb[i] >> 16 & 0xff);
		putchar(fb[i] >> 8 & 0xff);
		putchar(fb[i] & 0xff);
	}
	return 0;
}
'''


def run(hdr):
    d = tempfile.mkdtemp(prefix='q20logo-')
    c = os.path.join(d, 't.c')
    exe = os.path.join(d, 't')
    with io.open(c, 'w', encoding='utf-8') as f:
        f.write(PRELUDE + hdr + fn + MAIN)
    subprocess.check_call(['cc', '-O1', '-Wall', '-Wno-unused-function', '-o', exe, c])
    p = subprocess.Popen([exe], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.communicate()
    return bytearray(out), err.decode('utf-8', 'replace')


buf, log = run(header)
rows = [[tuple(buf[(y * 720 + x) * 3:(y * 720 + x) * 3 + 3]) for x in range(720)] for y in range(720)]
w, h, ref = gen.read_png(png)
if (w, h) == (720, 720):
    bad = sum(1 for y in range(720) for x in range(720) if ref[y][x] != rows[y][x])
    print('kernel draw vs %s: %d of 518400 pixels differ' % (png, bad))
    if bad:
        sys.exit(1)
else:
    print('kernel draw: %s is not 720x720, pixel compare skipped' % png)
print('kernel log: ' + log.strip())
if out_png:
    gen.write_png(out_png, 720, 720, rows)
    print('wrote %s' % out_png)

# damaged data: must take the bad path and leave only the background
d, pal, data = gen.parse_header(header)


def with_data(newdata):
    body = ',\n'.join('0x%02x' % b for b in newdata)
    return re.sub(r'static const u8 q20_logo_rle\[\d+\] = \{.*?\};',
                  'static const u8 q20_logo_rle[%d] = {\n%s\n};' % (len(newdata), body), header, flags=re.S)


cases = [('extra byte', data + bytearray([0x01])),
         ('one byte short', data[:-1]),
         ('colour out of range', bytearray([(d['COLORS'] << 4) | 1]) + data[1:])]
for name, nd in cases:
    b2, l2 = run(with_data(nd))
    uniform = len(set(bytes(b2[i:i + 3]) for i in range(0, len(b2), 3))) == 1
    ok = 'bad picture data' in l2 and uniform
    print('corrupt %-20s -> %s (%s)' % (name, 'bad path, background only' if ok else 'NOT CAUGHT', l2.strip()))
    if not ok:
        sys.exit(1)
print('host-draw-test OK')
