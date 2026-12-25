#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Host check of what the kernel does with what BB10 left at work (patches 0212, 0213 and 0216).

    handoff-quiet-test.py            run every item; exit status 1 if one fails
    handoff-quiet-test.py -v         also print the items that pass

q20_gpu_quiet() of board-q20-gpu.c, q20_usb_quiet() of board-q20-usb.c and board-q20-a2-reserve.c (taken from the
patch series, see series_files.py) are compiled as they are with the host's cc against stand-ins for the kernel's
helpers.  A small model answers their register reads, or stands for the phone's memory.  Nothing here touches or
describes a device.

  1. A GPU that is stopped (clock branch off, clock halted, domain off or clamped, core in reset) is not read and
     nothing is written.
  2. One that is idle, or gets idle by itself, is only read.
  3. One that does not get idle has its micro engine halted, once, and is read until nothing but the command
     processor is busy; one that never gets there ends the wait at the bound.
  4. With the interface clock off, or its reset on, no register of the GPU is read.
  5. In no case is a reset or clock register written: a core reset with reads on their way blocks the fabric.
  6. A running USB controller loses its run bit and nothing else; a stopped one is left; one without its clocks, as
     BB10 leaves it without a cable, is not read either.
  7. The modem's queue is found in memory, wherever BB10 stopped in it, and every buffer still posted there and the
     queue's page are kept from Linux; nothing else is.
  8. Pages that only look a little like it are not taken for it.
  9. Pages the boot allocator, the area for contiguous buffers or the kernel have are dealt with as such.
 10. No register of the modem's data block is read: without a cable it does not answer, and the boot ends there.
"""
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, 'out', 'work', 'handoff-quiet-test')
VERBOSE = '-v' in sys.argv[1:]

sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract        # noqa: E402

MSM = os.path.join(extract(['arch/arm/mach-msm/' + f for f in ('board-q20-gpu.c', 'board-q20-usb.c', 'board-q20-a2-reserve.c',
                                                              'board-q20-a2.h')],
                           os.path.join(WORK, 'kernel')), 'arch', 'arm', 'mach-msm')

fails = []
count = 0


def ok(cond, what):
    global count
    count += 1
    if not cond:
        fails.append(what)
        print('FAIL', what)
    elif VERBOSE:
        print('ok  ', what)


def text(name):
    with open(os.path.join(MSM, name), encoding='utf-8') as f:
        return f.read()


def defines(src, names):
    """The #define lines of these names, as they stand in the source."""
    out = []
    for name in names:
        m = re.search(r'(?m)^#define[ \t]+%s(?:\([^)]*\))?[ \t].*$' % re.escape(name), src)
        if not m:
            raise SystemExit('no #define of %s' % name)
        out.append(m.group(0))
    return '\n'.join(out)


def between(src, first, last):
    i = src.index(first)
    return src[i:src.index(last, i)]


GPU = text('board-q20-gpu.c')
USB = text('board-q20-usb.c')
gpu_code = between(GPU, 'static struct {\n\tu32 cc, gfs, status0, status;', '/* ---- step: found ---')
usb_code = between(USB, 'void __init q20_usb_quiet(void)', '\n}\n') + '\n}\n'
A2 = text('board-q20-a2-reserve.c')
a2_code = '\n'.join(line for line in A2.splitlines() if not line.startswith('#include'))
A2_H = text('board-q20-a2.h')
a2_head = between(A2_H, '/* What q20_a2_init_early() found', '#endif')

STUBS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
#define __init
#define __initdata
#define __iomem
#define BIT(n) (1u << (n))
#define MT_DEVICE 0
#define SZ_4K 0x1000
#define __phys_to_pfn(p) ((unsigned long)(p) >> 12)
struct map_desc { unsigned long virtual, pfn, length; unsigned int type; };
#define MSM_MMSS_CLK_CTL_BASE ((void *)0x10000000ul)
#define MSM_CLK_CTL_BASE ((void *)0x20000000ul)
#define machine_is_bb_classic() 1
#define mb() do { } while (0)
#define pr_info(...) printf(__VA_ARGS__)
static unsigned long mapped[4], mapped_len[4]; static int nmapped;
static void iotable_init(struct map_desc *d, int n)
{
	(void)n; mapped[nmapped] = d->virtual; mapped_len[nmapped++] = d->length;
	printf("map 0x%lx <- 0x%lx\n", d->virtual, d->pfn << 12);
}
static u32 reg_read(unsigned long a);
static void reg_write(u32 v, unsigned long a);
static void check(unsigned long a)
{
	int i;
	if (a < 0x30000000ul)
		return;
	for (i = 0; i < nmapped; i++)
		if (a >= mapped[i] && a < mapped[i] + mapped_len[i])
			return;
	printf("UNMAPPED 0x%lx\n", a);
	exit(9);
}
#define readl_relaxed(p) (check((unsigned long)(p)), reg_read((unsigned long)(p)))
#define writel_relaxed(v, p) (check((unsigned long)(p)), reg_write((v), (unsigned long)(p)))
'''

GPU_NAMES = ['Q20_GPU_PHYS', 'Q20_GPU_MAP', 'MM_GFX3D_CC', 'MM_GFX3D_GFS_CTL', 'MM_VEC_A', 'MM_VEC_F',
             'MM_SW_RESET_AHB', 'MM_SW_RESET_CORE', 'HALT_A_GFX3D', 'HALT_F_GFX3D_P', 'RST_AHB_GFX3D',
             'RST_CORE_GFX3D', 'GFS_ENABLE', 'GFS_CLAMP', 'CC_BRANCH', 'A2_RBBM_STATUS', 'A2_RBBM_STATUS_IDLE',
             'A2_RBBM_STATUS_WORK', 'A2_CP_ME_CNTL', 'A2_CP_ME_HALT', 'Q20_GPU_QUIET_VIRT', 'Q20_GPU_QUIET_READS']

# busy: reads until the GPU is idle by itself (-1: never); drain: reads after the halt until only the command
# processor is busy (-1: never)
GPU_MODEL = r'''
static u32 cc, gfs, va, vf, ra, rc; static long busy, drain; static bool halted; static unsigned long reads;
static u32 reg_read(unsigned long a)
{
	if (a >= 0x30000000ul) {
		if (a != Q20_GPU_QUIET_VIRT + A2_RBBM_STATUS) { printf("GPU READ 0x%lx\n", a); return 0; }
		reads++;
		if (halted)
			return drain >= 0 && drain-- <= 0 ? 0x80010110 : 0x80050110;
		if (busy >= 0 && busy-- <= 0)
			return A2_RBBM_STATUS_IDLE;
		return 0x80050110;
	}
	switch (a - 0x10000000ul) {
	case MM_GFX3D_CC: return cc;
	case MM_GFX3D_GFS_CTL: return gfs;
	case MM_VEC_A: return va;
	case MM_VEC_F: return vf;
	case MM_SW_RESET_AHB: return ra;
	case MM_SW_RESET_CORE: return rc;
	}
	printf("READ 0x%lx\n", a);
	return 0;
}
static void reg_write(u32 v, unsigned long a)
{
	if (a == Q20_GPU_QUIET_VIRT + A2_CP_ME_CNTL) {
		printf("halt 0x%x\n", v);
		halted = v == 0x10000000;
	} else {
		printf("WRITE 0x%lx 0x%x\n", a, v);
	}
}
int main(int argc, char **argv)
{
	cc = strtoul(argv[1], 0, 0); gfs = strtoul(argv[2], 0, 0); va = strtoul(argv[3], 0, 0); vf = strtoul(argv[4], 0, 0);
	ra = strtoul(argv[5], 0, 0); rc = strtoul(argv[6], 0, 0); busy = atol(argv[7]); drain = atol(argv[8]);
	(void)argc;
	q20_gpu_quiet();
	printf("reads %lu counted %u word %s\n", reads, q20_gpu_handoff.reads, q20_gpu_handoff_word());
	return 0;
}
'''

USB_NAMES = ['Q20_HSUSB_VIRT', 'Q20_HSUSB_PHYS', 'Q20_HSUSB_SIZE', 'Q20_HSUSB_USBCMD', 'Q20_HSUSB_ENDPTSTAT',
             'Q20_GCC_HALT_DFAB']
USB_MODEL = r'''
static u32 halt, cmd, armed;
static u32 reg_read(unsigned long a)
{
	if (a == 0x20000000ul + Q20_GCC_HALT_DFAB) return halt;
	if (a == Q20_HSUSB_VIRT + Q20_HSUSB_USBCMD) return cmd;
	if (a == Q20_HSUSB_VIRT + Q20_HSUSB_ENDPTSTAT) return armed;
	printf("READ 0x%lx\n", a);
	return 0;
}
static void reg_write(u32 v, unsigned long a)
{
	if (a == Q20_HSUSB_VIRT + Q20_HSUSB_USBCMD) { cmd = v; printf("usbcmd 0x%x\n", v); }
	else printf("WRITE 0x%lx 0x%x\n", a, v);
}
int main(int argc, char **argv)
{
	(void)argc;
	halt = strtoul(argv[1], 0, 0); cmd = strtoul(argv[2], 0, 0); armed = strtoul(argv[3], 0, 0);
	q20_usb_quiet();
	return 0;
}
'''

# Memory for board-q20-a2-reserve.c: Linux has 0x90000000-0xBF0FFFFF (up to there the boot allocator has it) and
# 0xC0000000-0xFFFFEFFF, as on the phone. The pages that are not zero come from standard input, "<address> <word> ...";
# "used <address>" is a page something has already, "cma <start> <end>" the area for contiguous buffers.
A2_STUBS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
#define __init
#define __initdata
#define __iomem
#define PAGE_SHIFT 12
#define PAGE_SIZE 0x1000u
#define PAGE_MASK (~(PAGE_SIZE - 1))
#define PAGE_ALIGN(a) (((a) + PAGE_SIZE - 1) & PAGE_MASK)
#define __phys_to_pfn(p) ((unsigned long)(u32)(p) >> 12)
#define __pfn_to_phys(p) ((u32)((p) << 12))
#define PHYS_PFN_OFFSET 0x90000ul
#define swap(a, b) do { __typeof__(a) t_ = (a); (a) = (b); (b) = t_; } while (0)
#define max(a, b) ((a) > (b) ? (a) : (b))
#define machine_is_bb_classic() 1
#define pr_info(...) printf(__VA_ARGS__)
#define pr_err(...) printf("ERR " __VA_ARGS__)
#define core_initcall_sync(f)
#define MSM_RPM_MPM_BASE ((uintptr_t)0x40000000)
#define BOOTMEM_EXCLUSIVE 1
static unsigned long max_low_pfn = 0xBF100 - 0x90000;
static unsigned regs;
static u32 readl_relaxed(uintptr_t a)
{
	if (a != MSM_RPM_MPM_BASE + 0x24) { printf("REGISTER 0x%lx\n", (unsigned long)a); exit(9); }
	return 1000 + 328 * regs++;
}
struct memblock_region { u32 base, size; };
static struct memblock_region mem_[] = { { 0x90000000, 0x2F100000 }, { 0xC0000000, 0x3FFFF000 } };
#define for_each_memblock(type, r) for (r = mem_; r < mem_ + 2; r++)
#define memblock_region_memory_base_pfn(r) ((unsigned long)(r)->base >> 12)
#define memblock_region_memory_end_pfn(r) ((unsigned long)(((uint64_t)(r)->base + (r)->size) >> 12))
static struct { u32 pa; u32 w[1024]; } pages[64]; static int npages;
static u32 used[64], cma0, cma1; static int nused;
static unsigned char taken[1u << 20];
static bool memblock_is_memory(u32 a)
{
	int i;
	for (i = 0; i < 2; i++)
		if (a >= mem_[i].base && a - mem_[i].base < mem_[i].size)
			return true;
	return false;
}
static bool in_use(u32 a)
{
	int i;
	for (i = 0; i < nused; i++)
		if (used[i] == a)
			return true;
	return (a >= cma0 && a < cma1) || taken[a >> 12];
}
static bool memblock_is_reserved(u32 a) { return in_use(a); }
static int memblock_reserve(u32 a, u32 n)
{
	if (n != PAGE_SIZE || (a & 0xfff) || !memblock_is_memory(a) || a < 0xC0000000u) { printf("WRONG memblock 0x%x\n", a); exit(9); }
	taken[a >> 12] = 1; printf("keep 0x%08x\n", a); return 0;
}
static int reserve_bootmem(u32 a, u32 n, int f)
{
	if (n != PAGE_SIZE || (a & 0xfff) || a < 0x90000000u || a >= 0xBF100000u || f != BOOTMEM_EXCLUSIVE) { printf("WRONG bootmem 0x%x\n", a); exit(9); }
	if (in_use(a)) return -16;
	taken[a >> 12] = 1; printf("keep 0x%08x\n", a); return 0;
}
static int dma_contiguous_take_out(u32 a, u32 n)
{
	if (a < cma0 || a + n > cma1) return -22;
	printf("out 0x%08x 0x%x\n", a, n); return 0;
}
static int mapped;
static void *kmap_atomic_pfn(unsigned long pfn)
{
	static u32 zero[1024];
	int i;
	if (mapped++) { printf("TWO MAPPED\n"); exit(9); }
	if (!memblock_is_memory(pfn << 12)) { printf("NOT OURS 0x%lx\n", pfn); exit(9); }
	for (i = 0; i < npages; i++)
		if (pages[i].pa == (u32)(pfn << 12))
			return pages[i].w;
	return zero;
}
static void kunmap_atomic(const void *p) { (void)p; mapped--; }
'''
A2_MAIN = r'''
int main(void)
{
	static char line[16384];
	char *p; int k;

	while (fgets(line, sizeof(line), stdin)) {
		if (!strncmp(line, "used ", 5)) { used[nused++] = strtoul(line + 5, 0, 0); continue; }
		if (!strncmp(line, "cma ", 4)) { cma0 = strtoul(line + 4, &p, 0); cma1 = strtoul(p, 0, 0); continue; }
		pages[npages].pa = strtoul(line, &p, 0);
		for (k = 0; k < 1024 && *p && *p != '\n'; k++)
			pages[npages].w[k] = strtoul(p, &p, 0);
		npages++;
	}
	q20_a2_init_early();
	printf("state1 %d inuse %u\n", q20_a2_rsv.state, q20_a2_rsv.inuse);
	q20_a2_from_cma();
	printf("state %d queues %u posted %u reserved %u cma %u inuse %u fifo 0x%08x\n", q20_a2_rsv.state, q20_a2_rsv.queues,
	       q20_a2_rsv.posted, q20_a2_rsv.reserved, q20_a2_rsv.cma, q20_a2_rsv.inuse, q20_a2_rsv.fifo);
	return 0;
}
'''


def build(name, parts):
    src, exe = os.path.join(WORK, name + '.c'), os.path.join(WORK, name)
    with open(src, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu99', '-Wall', '-Wno-unused-function', '-O1', '-o', exe, src],
                   check=True)
    return exe


def run(exe, *args, stdin=''):
    done = subprocess.run([exe] + [str(a) for a in args], input=stdin, stdout=subprocess.PIPE, universal_newlines=True, check=False)
    return done.returncode, done.stdout


gpu = build('gpu', [STUBS, defines(GPU, GPU_NAMES), gpu_code, GPU_MODEL])
usb = build('usb', [STUBS, defines(USB, USB_NAMES), usb_code, USB_MODEL])
a2 = build('a2', [A2_STUBS, a2_head, a2_code, A2_MAIN])
BOUND = int(re.search(r'#define\s+Q20_GPU_QUIET_READS\s+(\d+)', GPU).group(1))

# clock controller words of recorded handoffs: a GPU at work, and a stopped one
ON = dict(cc=0x80ff08a5, gfs=0x31f, va=0x1f7b0c63, vf=0x1591f6e0, ra=0x4087, rc=0x28244)


def hold(busy=-1, drain=-1, **change):
    v = dict(ON, **change)
    code, out = run(gpu, v['cc'], v['gfs'], v['va'], v['vf'], v['ra'], v['rc'], busy, drain)
    ok(code == 0 and 'WRITE' not in out and 'UNMAPPED' not in out and 'READ' not in out.replace('reads', ''),
       'gpu %s: no other register is touched: %s' % (change or 'on', out.replace('\n', ' | ')))
    m = re.search(r'reads (\d+) counted (\d+) word (.*)', out)
    return out, int(m.group(1)), int(m.group(2)), m.group(3)


# 1. stopped
for what, change in (('clock branch off (recorded)', dict(cc=0x80ff0880, gfs=0x3f, rc=0x2f244)),
                     ('clock branch off', dict(cc=ON['cc'] & ~1)), ('clock halted', dict(va=ON['va'] | 1 << 4)),
                     ('domain off', dict(gfs=ON['gfs'] & ~(1 << 8))), ('domain clamped', dict(gfs=ON['gfs'] | 1 << 5)),
                     ('core in reset', dict(rc=ON['rc'] | 1 << 12))):
    out, reads, _, _ = hold(**change)
    ok(reads == 0 and 'map' not in out and 'halt 0x' not in out and 'the GPU is stopped' in out,
       'gpu, %s: neither read nor written' % what)

# 2. idle, or idle by itself
for busy in (0, 1, 7, 5000, BOUND):
    out, reads, counted, word = hold(busy=busy)
    ok(word == 'idle' and reads == busy + 1 and counted == busy and 'halt 0x' not in out,
       'gpu, idle after %d reads: only read (%d, %s)' % (busy, reads, word))

# 3. the halt
for drain in (0, 1, 300, BOUND - 1):
    out, reads, counted, word = hold(drain=drain)
    ok(out.count('halt 0x10000000') == 1 and word == 'drained' and counted == BOUND + drain + 1,
       'gpu, drained %d reads after the halt (%d, %s)' % (drain, counted, word))
out, reads, counted, word = hold()
ok(out.count('halt 0x10000000') == 1 and word == 'NOT idle' and counted == 2 * BOUND,
   'gpu, never idle: the wait ends (%d, %s)' % (counted, word))

# 4. no interface clock
for what, change in (('interface clock off', dict(vf=ON['vf'] | 1 << 4)), ('interface in reset', dict(ra=ON['ra'] | 1 << 10))):
    out, reads, _, word = hold(**change)
    ok(reads == 0 and 'map' not in out and 'halt 0x' not in out and word == 'not read', 'gpu, %s: not read' % what)

# 5. the source has no write to the clock controller there
ok(not re.search(r'writel\w*\([^;]*\bmm\b', gpu_code), 'gpu: no write to the clock and reset controller in the source')

# 6. USB
code, out = run(usb, 0, 0x00000001, 0x3c8)
ok(code == 0 and 'usbcmd 0x0' in out and 'running, stopped now' in out and 'WRITE' not in out, 'usb, running: stopped')
code, out = run(usb, 0, 0x00080b01, 0)
ok('usbcmd 0x80b00' in out, 'usb, running: only the run bit goes')
code, out = run(usb, 0, 0x00080b00, 0)
ok('usbcmd' not in out and 'WRITE' not in out and 'not running' in out, 'usb, not running: nothing written')
# the halt word read in BB10 on 2026-12-25: with a cable to a computer b0 (core clock) and b1 (interface clock) are clear.
# Without one b0 is set and b1 is not, the interface clock is left to the hardware's gating, and USBCMD read as 0x40000000
code, out = run(usb, 0x178df7bc, 1, 0x3c8)
ok('running, stopped now' in out, 'usb, the recorded clocks with a cable: stopped')
for what, halt in (('no cable (recorded)', 0x178df7bd), ('interface clock stopped', 2), ('both stopped', 3)):
    code, out = run(usb, halt, 1, 1)
    ok(code == 0 and 'usbcmd' not in out and 'map' not in out and 'clocks are stopped' in out,
       'usb, %s: not touched' % what)

# The modem's queue read in BB10 on 2026-12-25, with a cable to a computer and no SIM: 11 descriptors the modem had used
# (8 bytes each, flags 0x6000) and 32 posted ones, the rest of the 128 never written. Without a cable a read of the
# registers that say where it is did not come back, in BB10 as in Linux.
FIFO = 0xef535000
USED = [
    0xefb2c800, 0xefb2e000, 0xefa09800, 0xefb2c000, 0xefa09000, 0xef85d800, 0xef85d000, 0xef533800, 0xef533000,
    0xef532800, 0xef532000,
]
POSTED = [
    0xef531800, 0xef531000, 0xef530800, 0xef530000, 0xef52f800, 0xef52f000, 0xef52e800, 0xef52e000, 0xef52d800,
    0xef52d000, 0xef52c800, 0xef52c000, 0xef52b800, 0xef52b000, 0xef52a800, 0xef52a000, 0xef529800, 0xef529000,
    0xef528800, 0xef528000, 0xef527800, 0xef526800, 0xef526000, 0xefb2c800, 0xefb2e000, 0xefa09800, 0xefb2c000,
    0xefa09000, 0xef85d800, 0xef85d000, 0xef533800, 0xef533000,
]
OK, NONE, IN_USE = 1, 2, 3


def page(at, desc):
    return '0x%x %s\n' % (at, ' '.join('0x%x 0x%x' % d for d in desc))


def look(stdin):
    code, out = run(a2, stdin=stdin)
    m = re.search(r'state (\d+) queues (\d+) posted (\d+) reserved (\d+) cma (\d+) inuse (\d+) fifo (\w+)', out)
    ok(code == 0 and m, 'queue: the search ends as it should: %s' % out.strip().replace('\n', ' | ')[-300:])
    r = dict(zip(('state', 'queues', 'posted', 'reserved', 'cma', 'inuse'), (int(x) for x in m.groups()[:6]))) if m else {}
    r['fifo'] = int(m.group(7), 16) if m else 0
    r['kept'] = set(int(x, 16) for x in re.findall(r'(?m)^keep (\w+)', out))
    return r, out


def pages_of(*addresses):
    return set(a & ~0xfff for a in addresses)


def ring(first, posted, laps=True):
    """128 descriptors: <posted> of the 32 buffers waiting from <first> on, the others used; or zero beyond the first lap."""
    bufs = [0xefa00000 + 0x800 * i for i in range(32)]
    out = []
    for i in range(128):
        if (i - first) % 128 < posted:
            out.append((bufs[i % 32], 0x800))
        else:
            out.append((bufs[i % 32], 0x60000000 | (40 + i)) if laps or i < first else (0, 0))
    return out, set(bufs[i % 32] for i in range(first, first + posted))


# 7. found, and exactly what is posted is kept
r, out = look(page(FIFO, [(a, 0x60000008) for a in USED] + [(a, 0x800) for a in POSTED]))
ok(r['state'] == OK and r['queues'] == 1 and r['posted'] == 32 and r['fifo'] == FIFO, 'queue, recorded: found: %s' % out.strip())
ok(r['kept'] == pages_of(FIFO, *POSTED) and r['reserved'] == 4096 * len(r['kept']), 'queue, recorded: its 32 buffers and its page, nothing else')
ok('reservation done' in out and 'looked for 10 ms' in out, 'queue, recorded: the line in the log')
for first, posted, laps in ((0, 32, False), (1, 32, False), (96, 32, False), (0, 32, True), (5, 32, True), (100, 32, True),
                            (127, 32, True), (17, 31, True), (120, 9, True), (64, 1, True)):
    desc, bufs = ring(first, posted, laps)
    r, out = look(page(0xef3bb000, desc))
    ok(r['state'] == OK and r['posted'] == posted and r['kept'] == pages_of(0xef3bb000, *bufs),
       'queue, %d posted from %d%s: %s' % (posted, first, '' if laps else ', first lap', out.strip().split('\n')[-1]))
desc, _ = ring(40, 0)
r, out = look(page(0xef3bb000, desc))
ok(r['state'] == NONE and not r['kept'], 'queue, every buffer used: the modem has nowhere to write, nothing is kept')
r, out = look('')
ok(r['state'] == NONE and not r['kept'] and 'no such queue' in out, 'queue, none: said so, nothing is kept')
both = page(0xef3bb000, ring(5, 32)[0]) + page(FIFO, [(a, 0x800) for a in POSTED])
r, out = look(both)
ok(r['queues'] == 2 and r['posted'] == 64 and r['kept'] == pages_of(0xef3bb000, *ring(5, 32)[1]) | pages_of(FIFO, *POSTED),
   'queue, two pages like it: both are kept')

# 8. not a queue
GOOD = [(a, 0x800) for a in POSTED]


def without(i, desc):
    return GOOD[:i] + [desc] + GOOD[i + 1:]


for what, desc in (('31 descriptors', GOOD[:31]), ('a buffer not at 2 KiB', without(9, (0xef530400, 0x800))),
                   ('an address below memory', without(9, (0x7ffff800, 0x800))), ('no address', without(9, (0, 0x800))),
                   ('another length without a flag', without(9, (0xef530800, 0x400))),
                   ('a length above the buffer', without(9, (0xef530800, 0x60000801))),
                   ('nothing in the first descriptor', [(0, 0)] + GOOD), ('a word behind the last one', GOOD + [(0, 0)] * 40 + [(1, 0)])):
    r, out = look(page(0xef3bb000, desc))
    ok(r['state'] == NONE and not r['kept'], 'queue, %s: not taken for it' % what)
rnd = random.Random(216)
noise = [[(rnd.getrandbits(32), rnd.getrandbits(32)) for _ in range(128)] for _ in range(8)]                    # anything
noise += [[(0x90000000 + 0x1000 * rnd.getrandbits(18), 0x800 * rnd.getrandbits(3)) for _ in range(128)] for _ in range(8)]  # lists
noise += [[(0x90000000 + 0x2000 * i, 0x90001000 + 0x2000 * i) for i in range(128)]]                             # page addresses
noise += [[(0xffffffff, 0xffffffff)] * 128, [(0x800, 0x800)] * 128, [(0x80000000, 0)] * 128]
r, out = look(''.join(page(0xe0000000 + 0x1000 * i, d) for i, d in enumerate(noise)))
ok(r['state'] == NONE and not r['kept'], 'queue, %d pages of other things: none is taken for it' % len(noise))

# 9. whose the pages are
desc = [(0xbf200000 + 0x800 * i, 0x800) for i in range(4)] + GOOD[4:]        # BB10's own area, which Linux does not get
r, out = look(page(FIFO, desc))
ok(r['state'] == OK and r['kept'] == pages_of(FIFO, *POSTED[4:]), 'queue, buffers outside Linux memory: left, the others kept')
desc = [(0xa0000000 + 0x800 * i, 0x800) for i in range(4)] + GOOD[4:]
r, out = look(page(FIFO, desc))
ok(r['state'] == OK and r['kept'] == pages_of(FIFO, 0xa0000000, 0xa0001000, *POSTED[4:]), 'queue, buffers in low memory: kept from the boot allocator')
desc = [(0xbb000000 + 0x800 * i, 0x800) for i in range(4)] + GOOD[4:]
r, out = look('cma 0xbb000000 0xbf000000\n' + page(FIFO, desc))
ok('state1 3 inuse 8192' in out and 'out 0xbb000000 0x2000' in out and r['state'] == OK and r['cma'] == 8192 and r['inuse'] == 0 and
   r['kept'] == pages_of(FIFO, *POSTED[4:]), 'queue, buffers in the area for contiguous buffers: taken out of it')
desc = [(0x90100000, 0x800)] + GOOD[1:]
r, out = look('used 0x90100000\n' + page(FIFO, desc))
ok(r['state'] == IN_USE and r['inuse'] == 4096 and 'ERR' in out and 'is in use' in out, 'queue, a buffer in memory in use: said so')

# 10. memory alone
ok(not re.search(r'ioremap|iotable_init|map_desc|Q20_A2_PHYS|BAM_|P_CTRL|smem_get_entry|writel', a2_code.split('#define pr_fmt')[1]) and
   len(re.findall(r'readl', a2_code)) == 2, 'queue: no register is mapped or read but the sleep clock')

print('%d checks, %d failed' % (count, len(fails)))
sys.exit(1 if fails else 0)
