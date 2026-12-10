#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""msm_gesture_init_module (drivers/media/video/msm/msm_gesture.c) of a built test kernel under the
Unicorn emulator, booted the way a command line without q20_cam=stack boots it.

    python3 kernel/msm8960/gesture-initcall-test.py [out dir]     (needs the unicorn Python package)

The out dir is a build.sh result of q20_android_test_defconfig (its vmlinux and System.map are
read); default out/q20_android_test_defconfig. Only that configuration builds the camera core
(CONFIG_MSM_CAMERA); q20_android_defconfig has no such initcall, and the test says so and passes.

Why: the camera core's gesture subdevice registers itself from a plain initcall, in every kernel
that builds the core. Since patch 0130 the camera server refuses a subdevice while it has no
device (the Q20 board registers the server only with q20_cam=stack). The initcall ignored the
refusal and read gesture_subdev->devnode->num through a NULL pointer: on 2026-12-10 a phone
booted without the word panicked 0.29 s into the boot ("Unable to handle kernel NULL pointer
dereference at virtual address 000001f4", PC msm_gesture_init_module+0x100, then "Attempted to
kill init"). Patch 0149 makes the initcall take the refusal. No hardware is involved, so the
same machine code can run here.

What this is: the initcall's machine code as it is in vmlinux, with every allocated section at
its address and .bss zero, so g_server_dev.server_pdev is NULL as on that boot. It runs with the
kernel's own v4l2_subdev_init, snprintf, media_entity_init and msm_cam_register_subdev_node.
Replaced by stubs: the allocators (a zeroed bump allocator), kfree (recorded) and printk (the
format string is recorded). The table kmalloc_caches gets a placeholder in every slot, because
the kernel's inline kmalloc() returns ZERO_SIZE_PTR without calling anything while a slot is
empty, as before kmem_cache_init(); the stubs ignore the cache they are given. Checked:
  - the initcall returns 0 to its caller;
  - it touches no unmapped address (page 0 is not mapped: the NULL dereference shows up as a
    read of 0x000001f4);
  - the camera server refused the subdevice (its log line) and the initcall said so (its own);
  - the subdevice it allocated is freed once, and no word the run wrote into the kernel's data
    or .bss holds its address afterwards.

What this is not: the path with a camera server (q20_cam=stack), which registers a V4L2 device
node and needs the driver core; the slab allocator; the phone. A kernel without patch 0149
fails the second check at msm_gesture_init_module+0x100, as the phone did.
"""
import os
import struct
import sys

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_FETCH_UNMAPPED, UC_HOOK_MEM_READ_UNMAPPED,
                     UC_HOOK_MEM_WRITE, UC_HOOK_MEM_WRITE_UNMAPPED, UC_MODE_ARM, Uc, UcError)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_SP)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'out', 'q20_android_test_defconfig')
INITCALL = 'msm_gesture_init_module'
HEAP, HEAP_SIZE = 0xD0000000, 0x200000
STACK, STACK_SIZE = 0xCF000000, 0x4000       # the stack's 8 KiB block holds a zeroed thread_info
RETURN = 0xCE000000                          # where the initcall returns to; nothing runs there
PAGE = 0x1000
LIMIT = 2000000                              # instructions
fails = 0


def check(cond, text):
    global fails
    print('%s  %s' % ('ok  ' if cond else 'FAIL', text))
    fails += 0 if cond else 1


def symbols():
    by_name, funcs = {}, []
    for line in open(os.path.join(OUT, 'System.map')):
        address, kind, name = line.split()
        by_name.setdefault(name, int(address, 16))
        if kind in 'tT':
            funcs.append((int(address, 16), name))
    return by_name, sorted(funcs)


def sections(data):
    """The allocated sections of an ELF32 little-endian file: (name, address, size, bytes or None for NOBITS)."""
    if data[:6] != b'\x7fELF\x01\x01':
        raise SystemExit('%s is not a 32-bit little-endian ELF file' % os.path.join(OUT, 'vmlinux'))
    shoff, = struct.unpack_from('<I', data, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 0x2e)
    headers = [struct.unpack_from('<IIIIIIIIII', data, shoff + i * shentsize) for i in range(shnum)]
    names = headers[shstrndx]
    out = []
    for name, kind, flags, address, offset, size, _link, _info, _align, _entsize in headers:
        if not flags & 2 or not size or address < 0xC0000000:       # SHF_ALLOC, in the kernel's address space
            continue
        end = data.index(b'\0', names[4] + name)
        out.append((data[names[4] + name:end].decode(), address, size, None if kind == 8 else data[offset:offset + size]))
    return out


def where(address, funcs):
    best = None
    for start, name in funcs:
        if start > address:
            break
        best = (start, name)
    return '0x%08x' % address if best is None else '%s+0x%x' % (best[1], address - best[0])


def run():
    sym, funcs = symbols()
    if INITCALL not in sym:
        print('%s has no %s: a kernel without the camera core (CONFIG_MSM_CAMERA) has nothing to test' % (OUT, INITCALL))
        return
    data = open(os.path.join(OUT, 'vmlinux'), 'rb').read()
    secs = sections(data)
    low = min(s[1] for s in secs) & ~(PAGE - 1)
    high = (max(s[1] + s[2] for s in secs) + PAGE - 1) & ~(PAGE - 1)
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(low, high - low)
    for _name, address, _size, content in secs:
        if content is not None:
            uc.mem_write(address, content)
    uc.mem_map(HEAP, HEAP_SIZE)
    uc.mem_map(STACK, STACK_SIZE)
    uc.mem_map(RETURN, PAGE)
    kernel_data = (sym['_sdata'], sym['_end'])
    # kmalloc_caches[]: a placeholder in every slot (see the head of this file). Its size is the distance to the
    # next symbol; the placeholder is an address inside the test heap that nothing else uses.
    if 'kmalloc_caches' in sym:
        table = sym['kmalloc_caches']
        following = min(a for a in sym.values() if a > table)
        for slot in range(table, min(following, table + 64), 4):
            uc.mem_write(slot, struct.pack('<I', HEAP + HEAP_SIZE - PAGE))

    state = {'heap': HEAP, 'allocated': [], 'freed': [], 'log': [], 'fault': None, 'data_writes': set()}

    def string(address):
        raw = bytes(uc.mem_read(address, 200)) if low <= address < high - 200 else b''
        return raw.split(b'\0')[0].decode('latin-1')

    def leave(result):
        uc.reg_write(UC_ARM_REG_R0, result & 0xffffffff)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) & ~1)

    def allocate(size):
        address = state['heap']
        state['heap'] += (max(size, 1) + 63) & ~63
        if state['heap'] > HEAP + HEAP_SIZE:
            raise SystemExit('the test heap is too small')
        state['allocated'].append((address, size))
        leave(address)

    stubs = {
        'printk': lambda: (state['log'].append(string(uc.reg_read(UC_ARM_REG_R0))), leave(0)),
        '__kmalloc': lambda: allocate(uc.reg_read(UC_ARM_REG_R0)),
        '__kmalloc_track_caller': lambda: allocate(uc.reg_read(UC_ARM_REG_R0)),
        'kmem_cache_alloc_trace': lambda: allocate(uc.reg_read(UC_ARM_REG_R2)),
        'kmem_cache_alloc': lambda: allocate(PAGE),
        'kmalloc_order_trace': lambda: allocate(uc.reg_read(UC_ARM_REG_R0)),
        'kfree': lambda: (state['freed'].append(uc.reg_read(UC_ARM_REG_R0)), leave(0)),
    }
    at = {sym[name]: (name, action) for name, action in stubs.items() if name in sym}

    def code(_uc, address, _size, _user):
        if address in at:
            at[address][1]()

    def unmapped(_uc, access, address, size, _value, _user):
        kind = {UC_HOOK_MEM_READ_UNMAPPED: 'read', UC_HOOK_MEM_WRITE_UNMAPPED: 'write'}.get(access, 'access')
        state['fault'] = '%s of %d byte(s) at 0x%08x, PC %s' % (
            {19: 'read', 20: 'write', 21: 'fetch'}.get(access, kind), size, address, where(uc.reg_read(UC_ARM_REG_PC), funcs))
        return False

    def data_write(_uc, _access, address, _size, _value, _user):
        state['data_writes'].add(address & ~3)

    for address in at:
        uc.hook_add(UC_HOOK_CODE, code, begin=address, end=address)
    uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED | UC_HOOK_MEM_FETCH_UNMAPPED, unmapped)
    uc.hook_add(UC_HOOK_MEM_WRITE, data_write, begin=kernel_data[0], end=kernel_data[1])

    server = sym.get('g_server_dev')
    uc.reg_write(UC_ARM_REG_SP, STACK + STACK_SIZE - 64)
    uc.reg_write(UC_ARM_REG_LR, RETURN)
    uc.reg_write(UC_ARM_REG_R0, 0)
    uc.reg_write(UC_ARM_REG_R1, 0)
    error = None
    try:
        uc.emu_start(sym[INITCALL], RETURN, count=LIMIT)
    except UcError as caught:
        error = str(caught)
    pc = uc.reg_read(UC_ARM_REG_PC)
    result = uc.reg_read(UC_ARM_REG_R0)
    if result & 0x80000000:
        result -= 1 << 32

    print('# %s of %s; .bss zero, so the camera server has no device%s' % (
        INITCALL, os.path.join(OUT, 'vmlinux'), '' if server is None else ' (g_server_dev at 0x%08x)' % server))
    for line in state['log']:
        print('# printk: %s' % line.rstrip('\n').lstrip('\x01<0123456789>'))
    check(state['fault'] is None, 'no unmapped address is touched%s' % (
        '' if state['fault'] is None else ': ' + state['fault'] + ' (the NULL dereference of a kernel without patch 0149)'))
    check(error is None and pc == RETURN, 'the initcall returns to its caller%s' % (
        '' if error is None and pc == RETURN else ' (stopped at %s%s)' % (where(pc, funcs), ', ' + error if error else '')))
    check(pc == RETURN and result == 0, 'it returns 0 (got %d)' % result if pc == RETURN else 'it returns 0 (it did not return)')
    check(any('no camera server yet' in line for line in state['log']),
          'the camera server refused the subdevice (msm_cam_register_subdev_node, patch 0130)')
    check(any('no gesture device' in line for line in state['log']), 'the initcall logged that there is no gesture device')
    subdevice = state['allocated'][0][0] if state['allocated'] else None
    check(subdevice is not None and state['freed'].count(subdevice) == 1,
          'the subdevice it allocated (%s) is freed once (kfree calls: %s)' % (
              'none' if subdevice is None else '0x%08x, %d bytes' % state['allocated'][0],
              ', '.join('0x%08x' % a for a in state['freed']) or 'none'))
    kept = []
    if subdevice is not None and state['fault'] is None:
        size = state['allocated'][0][1]
        for address in sorted(state['data_writes']):
            value, = struct.unpack('<I', bytes(uc.mem_read(address, 4)))
            if subdevice <= value < subdevice + max(size, 1):
                kept.append('%s = 0x%08x' % (where(address, sorted((a, n) for n, a in sym.items())), value))
    check(subdevice is not None and state['fault'] is None and not kept,
          'no word written into the kernel\'s data or .bss points at the freed subdevice (%d words written%s)' % (
              len(state['data_writes']), '' if not kept else '; kept: ' + ', '.join(kept[:4])))


run()
print('gesture-initcall-test: %s' % ('PASS' if not fails else '%d FAILED' % fails))
sys.exit(1 if fails else 0)
