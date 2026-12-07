#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""q20_secondary_entry (arch/arm/mach-msm/headsmp-q20.S) of a built kernel under the Unicorn emulator.

    python3 kernel/msm8960/smp-entry-test.py [out dir]     (needs the unicorn Python package)

The out dir is a build.sh result of an Android configuration (its Image and System.map are
read); default out/q20_android_defconfig. Both Android configurations have the second-core code,
and so does a build with the fragment no-gpu-firmware.config, which needs no GPU microcode.

What this is: the machine code of the entry as it is in the built Image, loaded at its physical
address and entered the way the loader's park stub leaves the parked core (MMU off, SYS mode,
A and I masked, r0 = entry, r7 = park page).  It checks the mode switch, the position
independent access to q20_smp_boot, the words recorded in the trace block, the pen, the go
word, the branch to secondary_startup, the wrong-core path, and that every store lands in the
trace block.

What this is not: Krait, caches, a GIC, wfe/sev timing, TrustZone or the kernel behind
secondary_startup.  wfe is skipped by the test, MPIDR is patched in after the mrc (Unicorn's core
reports 0x80000000), GICC is a page of RAM.  It says nothing about the device.
"""
import os
import struct
import sys

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_ARM, Uc
from unicorn.arm_const import (UC_ARM_REG_CPSR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R3,
                               UC_ARM_REG_R7, UC_CPU_ARM_CORTEX_A15)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
from series_files import extract     # noqa: E402
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'out', 'q20_android_defconfig')
PHYS, VIRT, TEXT_OFF = 0x90000000, 0xC0000000, 0x8000
PARK = 0xBFF7B000
GICC = 0x02002000
WFE, MRC_MPIDR_R3 = 0xE320F002, 0xEE103FB0
fails = 0


def check(cond, text):
    global fails
    print('%s  %s' % ('ok  ' if cond else 'FAIL', text))
    fails += 0 if cond else 1


def defs():
    d = {}
    # The header with the offsets exists only in the patch series.
    tree = extract(['arch/arm/mach-msm/platsmp-q20.h'], os.path.join(HERE, 'out', 'work', 'smp-entry-test'))
    for line in open(os.path.join(tree, 'arch/arm/mach-msm/platsmp-q20.h')):
        p = line.split()
        if len(p) >= 3 and p[0] == '#define':
            try:
                d[p[1]] = int(p[2], 0)
            except ValueError:
                pass
    return d


def symbols():
    s = {}
    for line in open(os.path.join(OUT, 'System.map')):
        a, _t, n = line.split()
        s.setdefault(n, int(a, 16))
    return s


def run(core1):
    D, S = defs(), symbols()
    pa = lambda name: S[name] - VIRT + PHYS
    image = open(os.path.join(OUT, 'Image'), 'rb').read()
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A15)
    uc.mem_map(PHYS, 0x02000000)
    uc.mem_write(PHYS + TEXT_OFF, image)
    uc.mem_map(PARK, 0x1000)
    uc.mem_map(GICC, 0x1000)
    uc.mem_write(GICC, struct.pack('<II', 1, 0xF0))
    r32 = lambda a: struct.unpack('<I', uc.mem_read(a, 4))[0]
    w32 = lambda a, v: uc.mem_write(a, struct.pack('<I', v))
    trace = PARK + D['Q20S_OFFSET']
    boot = pa('q20_smp_boot')
    entry, target = pa('q20_secondary_entry'), pa('secondary_startup')
    w32(boot + D['Q20B_TRACE_PA'], trace)
    w32(boot + D['Q20B_GO'], 0)
    w32(trace + D['Q20S_MAGIC'], D['Q20S_MAGIC_VALUE'])
    st = dict(wfes=0, patch=False, stray=[], open_at=5 if core1 else None)

    def code(u, address, size, _):
        if st['patch']:
            u.reg_write(UC_ARM_REG_R3, 0x80000001)
            st['patch'] = False
        word = r32(address)
        if word == MRC_MPIDR_R3 and core1:
            st['patch'] = True
        if word == WFE:
            st['wfes'] += 1
            if st['open_at'] is not None and st['wfes'] == st['open_at']:
                st['snap'] = dict(stage=r32(trace + D['Q20S_STAGE']), looks=r32(trace + D['Q20S_PEN_LOOKS']),
                                  cpsr=u.reg_read(UC_ARM_REG_CPSR))
                w32(boot + D['Q20B_GO'], D['Q20B_GO_WORD'])
            if st['wfes'] >= 50:
                u.emu_stop()
            else:
                u.reg_write(UC_ARM_REG_PC, address + 4)     # the emulator stops at a wfe: step over it

    def write(u, access, address, size, value, _):
        if not trace <= address < trace + D['Q20S_BYTES']:
            st['stray'].append(address)

    uc.hook_add(UC_HOOK_CODE, code)
    uc.hook_add(UC_HOOK_MEM_WRITE, write)
    uc.reg_write(UC_ARM_REG_CPSR, 0x0000019F)       # SYS, A and I masked, F not
    uc.reg_write(UC_ARM_REG_R0, entry)
    uc.reg_write(UC_ARM_REG_R7, PARK)
    try:
        uc.emu_start(entry, target, count=20000)
    except Exception as e:      # say where, then let the checks fail
        at = uc.reg_read(UC_ARM_REG_PC)
        print('emulator stopped: %s at pc 0x%08x (word 0x%08x)' % (e, at, r32(at)))
    pc, cpsr = uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_CPSR)
    tag = 'core 1' if core1 else 'core 0'
    check(not st['stray'], '%s: every store is inside the trace block (%d outside)' % (tag, len(st['stray'])))
    check(cpsr & 0x1DF == 0x1D3, '%s: SVC mode, A, I and F masked (cpsr 0x%08x)' % (tag, cpsr))
    check(r32(trace + D['Q20S_CPSR']) & 0x1FF == 0x19F, '%s: recorded the CPSR it was entered with' % tag)
    check(r32(trace + D['Q20S_R7']) == PARK and r32(trace + D['Q20S_R0']) == entry, '%s: recorded r7 and r0' % tag)
    check(r32(trace + D['Q20S_GICC_CTLR']) == 1 and r32(trace + D['Q20S_GICC_PMR']) == 0xF0,
          '%s: recorded GICC_CTLR and GICC_PMR' % tag)
    check(r32(trace + D['Q20S_SCTLR']) & 5 == 0, '%s: recorded an SCTLR with M and C off' % tag)
    if core1:
        snap = st.get('snap', {})
        check(snap.get('stage') == D['Q20S_ST_PEN'] and snap.get('looks') == 5,
              'core 1: waits in the pen at stage 2 while the go word is 0 (looks %r)' % snap.get('looks'))
        check(r32(trace + D['Q20S_MPIDR']) == 0x80000001, 'core 1: recorded MPIDR')
        check(pc == target, 'core 1: goes to secondary_startup (0x%08x) once the go word is written, pc 0x%08x' % (target, pc))
        check(r32(trace + D['Q20S_STAGE']) == D['Q20S_ST_GO'], 'core 1: stage 3 before the branch')
    else:
        check(r32(trace + D['Q20S_STAGE']) == D['Q20S_ST_WRONG_CORE'], 'core 0: stage 0xE1')
        check(pc != target and st['wfes'] >= 50, 'core 0: stays in wfe, never reaches secondary_startup')


run(True)
run(False)
print('smp-entry-test: %s' % ('PASS' if not fails else '%d FAILED' % fails))
sys.exit(1 if fails else 0)
