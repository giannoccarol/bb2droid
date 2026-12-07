#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Runs the masked sections of the built handoff-loader image under the Unicorn CPU emulator.

    emu.py <out/handoff-loader> <loader-crit.h> <tabletest binary> [seed-count]

What this is: the real machine code of loader-crit.S (taken from the linked image) executed on an
emulated ARMv7-A core (QEMU's Cortex-A15 model inside Unicorn) in SYS mode, with an emulated MMU
(TTBCR.N=1, a process table for the lower 2 GiB, a kernel table for the upper 2 GiB), two cores
sharing one RAM for the rally, and the full table built by the tool's own tbl_build().

What this is not: QNX, Krait, real caches, real interrupts or TrustZone. Cache and TLB operations
are no-ops in the emulator, CPSR.F is always maskable, both emulated cores report MPIDR 0x80000000
(so T1 is told to expect core 0), and timing means nothing. It checks control flow, register and
argument-block use, the two-thread protocol and that every address the code touches stays mapped.
"""
import ctypes
import random
import re
import struct
import subprocess
import sys
import tempfile

from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ,
                     UC_MEM_WRITE, UC_MODE_ARM, UC_PROT_ALL, Uc, UcError)
from unicorn.arm_const import (UC_ARM_REG_CP_REG, UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A15)

RAM, RAM_SIZE = 0x80000000, 0x01000000
IMAGE_VA, IMAGE_PA = 0x00100000, 0x80100000
L2_POOL = 0x80200000
PROC_L1, KERN_L1 = 0x80210000, 0x80254000
ARGS_VA, ARGS_PA = 0x00300000, 0x80300000
STACK_VA, STACK_PA = 0x00400000, 0x80400000      # one page per core
TIMER_VA, TIMER_PA = 0x00500000, 0x80500000
BUF_VA, BUF_PA, BUF_LEN = 0x00600000, 0x80901000, 0x10000  # deliberately not 16 KiB aligned
SENTINEL_VA, SENTINEL_PA = 0x00700000, 0x80700000
KERNEL_VA, KERNEL_PA = 0xFE000000, 0x80800000
VECTORS_VA, VECTORS_PA = 0xFFFF0000, 0x80810000
SCTLR_DEVICE = 0x10C5787D      # value read on the device
TTBR_FLAGS = 0x2B
PROBE_MAGIC = 0x51C0FFEE
REGION, SHARED = 7, 1
PAGE_ATTR = 0x47E | 0x800      # small page: AP=11, TEX0/C/B = region 7, S, nG

failures = []
passed = 0


def check(condition, text):
    global passed
    if condition:
        passed += 1
    else:
        failures.append(text)
        print("  FAIL " + text)


def load_defs(path):
    defs = {}
    for line in open(path):
        match = re.match(r"#define\s+([A-Z][A-Z0-9_]*)\s+(0x[0-9A-Fa-f]+|\d+)\b", line)
        if match:
            defs[match.group(1)] = int(match.group(2), 0)
    return defs


class Elf:
    def __init__(self, path):
        data = open(path, "rb").read()
        self.data = data
        assert data[:4] == b"\x7fELF" and data[4] == 1 and data[5] == 1
        (phoff, shoff) = struct.unpack_from("<II", data, 0x1C)
        (phentsize, phnum, shentsize, shnum, _) = struct.unpack_from("<HHHHH", data, 0x2A)
        self.segments = []
        for i in range(phnum):
            p_type, offset, vaddr, _, filesz, memsz = struct.unpack_from("<IIIIII", data, phoff + i * phentsize)
            if p_type == 1:
                self.segments.append((vaddr, data[offset:offset + filesz], memsz))
        self.symbols = {}
        sections = [struct.unpack_from("<IIIIIIIIII", data, shoff + i * shentsize) for i in range(shnum)]
        for section in sections:
            if section[1] == 2:  # SHT_SYMTAB
                strtab = sections[section[6]]
                for at in range(section[4], section[4] + section[5], 16):
                    name, value, size, info, _, shndx = struct.unpack_from("<IIIBBH", data, at)
                    end = data.index(b"\0", strtab[4] + name)
                    text = data[strtab[4] + name:end].decode()
                    if text and shndx:
                        self.symbols[text] = (value, size)

    def address(self, name):
        return IMAGE_VA + self.symbols[name][0]


class World:
    """One physical RAM shared by every emulated core, with QNX-like translation tables."""

    def __init__(self, elf, defs):
        self.elf, self.defs = elf, defs
        self.ram = (ctypes.c_ubyte * RAM_SIZE)()
        self.pages = {}
        self.next_l2 = L2_POOL
        self.l2_of = {}
        self.timer = 1000
        self.timer_step = 10
        self.timer_period = 0         # > 0: a clear-on-match timer that wraps at this count
        self.timer_wraps = 0
        self.timer_reads = 0
        for vaddr, blob, memsz in elf.segments:
            self.write(IMAGE_PA + vaddr, blob)
            for page in range(vaddr & ~0xFFF, vaddr + memsz, 0x1000):
                self.map_page(IMAGE_VA + page, IMAGE_PA + page)
        self.map_page(ARGS_VA, ARGS_PA)
        self.map_page(STACK_VA, STACK_PA)
        self.map_page(STACK_VA + 0x1000, STACK_PA + 0x1000)
        self.map_page(TIMER_VA, TIMER_PA)
        self.map_page(SENTINEL_VA, SENTINEL_PA)
        for page in range(0, BUF_LEN, 0x1000):
            self.map_page(BUF_VA + page, BUF_PA + page)
        for i in range(4):  # kernel image: sections, PL1 only
            self.w32(KERN_L1 + 4 * ((KERNEL_VA >> 20) + i), (KERNEL_PA + (i << 20)) & 0xFFF00000 | 0x40E)
        vectors_l2 = self.new_l2()
        self.w32(KERN_L1 + 4 * 0xFFF, vectors_l2 | 1)
        self.w32(vectors_l2 + 4 * 0xF0, VECTORS_PA | 0x41E)
        for i in range(0, 0x1000, 4):
            self.w32(VECTORS_PA + i, 0xEAFFFFFE)   # b . : an exception parks here and is detected
            self.w32(SENTINEL_PA + i, 0xEAFFFFFE)
        for i in range(0, 0x2000, 4):              # junk in the kernel table's lower half
            self.w32(KERN_L1 + i, 0xDEAD0002)

    def write(self, pa, blob):
        ctypes.memmove(ctypes.addressof(self.ram) + pa - RAM, bytes(blob), len(blob))

    def read(self, pa, size):
        return bytes(self.ram[pa - RAM:pa - RAM + size])

    def w32(self, pa, value):
        struct.pack_into("<I", self.ram, pa - RAM, value & 0xFFFFFFFF)

    def r32(self, pa):
        return struct.unpack_from("<I", self.ram, pa - RAM)[0]

    def new_l2(self):
        self.next_l2 += 0x1000
        return self.next_l2 - 0x1000

    def map_page(self, va, pa):
        slot = va >> 20
        if slot not in self.l2_of:
            self.l2_of[slot] = self.new_l2()
            self.w32(PROC_L1 + 4 * slot, self.l2_of[slot] | 1)
        self.w32(self.l2_of[slot] + 4 * ((va >> 12) & 0xFF), (pa & ~0xFFF) | PAGE_ATTR)
        self.pages[va & ~0xFFF] = pa & ~0xFFF

    def to_pa(self, address):
        page = address & ~0xFFF
        if page in self.pages:
            return self.pages[page] | (address & 0xFFF)
        return address

    # ---- argument block
    def clear_args(self, **fields):
        self.write(ARGS_PA, bytes(0x1000))
        for name, value in fields.items():
            self.set(name, value)

    def set(self, name, value):
        self.w32(ARGS_PA + self.defs["A_" + name.upper()], value)

    def get(self, name):
        return self.r32(ARGS_PA + self.defs["A_" + name.upper()])


class Cpu:
    def __init__(self, world, index, dry):
        self.world, self.index, self.dry = world, index, dry
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A15)
        uc.mem_map_ptr(RAM, RAM_SIZE, UC_PROT_ALL, world.ram)
        self.cp(2, 0, 0, 0, PROC_L1 | TTBR_FLAGS)
        self.cp(2, 0, 0, 1, KERN_L1 | TTBR_FLAGS)
        self.cp(2, 0, 0, 2, 1)
        self.cp(3, 0, 0, 0, 1)
        self.cp(1, 0, 0, 0, SCTLR_DEVICE)
        uc.reg_write(UC_ARM_REG_CPSR, 0x6000001F)
        elf = world.elf
        suffix = "_dry" if dry else "_real"
        self.code = (elf.address("__dry_begin" if dry else "__crit_begin"),
                     elf.address("__dry_end" if dry else "__crit_end"))
        self.tramp_len = elf.symbols["crit_tramp_end" + suffix][0] - elf.symbols["crit_tramp" + suffix][0]
        self.extra_code = []          # other ranges this core may execute (trampoline copies)
        self.stack = STACK_VA + 0x1000 * index + 0xF00
        self.reset_trace()
        uc.hook_add(UC_HOOK_CODE, self.on_code)
        uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.on_mem)

    def cp(self, crn, crm, op1, op2, value=None):
        key = (15, 0, 0, crn, crm, op1, op2)
        if value is None:
            return self.uc.reg_read(UC_ARM_REG_CP_REG, key)
        self.uc.reg_write(UC_ARM_REG_CP_REG, key + (value,))
        return value

    def reset_trace(self):
        self.count = 0
        self.violations = []
        self.mcr = []                 # (name, value) of every executed mcr
        self.ever_masked = False
        self.mmu_off_insns = 0
        self.ident_insns = 0
        self.pcs_masked = 0

    def masked(self):
        return bool(self.uc.reg_read(UC_ARM_REG_CPSR) & 0x80)

    MCR_NAMES = {(2, 0, 0, 0): "TTBR0", (2, 0, 0, 2): "TTBCR", (1, 0, 0, 0): "SCTLR",
                 (0, 0, 2, 0): "CSSELR", (7, 14, 0, 2): "DCCISW", (7, 10, 0, 2): "DCCSW",
                 (7, 10, 0, 1): "DCCMVAC", (7, 5, 0, 0): "ICIALLU", (7, 5, 0, 6): "BPIALL",
                 (8, 7, 0, 0): "TLBIALL"}

    def on_code(self, uc, address, size, user):
        if address == SENTINEL_VA:    # the function returned: stop before executing the sentinel
            uc.emu_stop()
            return
        self.count += 1
        world = self.world
        inside = self.code[0] <= address < self.code[1] or \
            SENTINEL_VA <= address < SENTINEL_VA + 0x1000 or \
            any(low <= address < high for low, high in self.extra_code)
        if not inside:
            self.violations.append("executed outside the section: pc=0x%08x" % address)
        if BUF_PA <= address < BUF_PA + BUF_LEN:
            self.ident_insns += 1
        sctlr = self.cp(1, 0, 0, 0)
        if not sctlr & 1:
            self.mmu_off_insns += 1
        if self.masked():
            self.ever_masked = True
            self.pcs_masked += 1
        word = world.r32(world.to_pa(address)) if RAM <= world.to_pa(address) < RAM + RAM_SIZE else 0
        if (word & 0x0F100F10) == 0x0E000F10 and (word >> 28) != 0xF:  # mcr p15
            key = ((word >> 16) & 0xF, word & 0xF, (word >> 21) & 7, (word >> 5) & 7)
            value = uc.reg_read(UC_ARM_REG_R0 + ((word >> 12) & 0xF)) if ((word >> 12) & 0xF) < 13 else 0
            self.mcr.append((self.MCR_NAMES.get(key, "c%d,c%d,%d,%d" % key), value))
        if (word & 0x0F000000) == 0x0F000000 and (word >> 28) != 0xF:
            self.violations.append("svc executed at 0x%08x" % address)

    def on_mem(self, uc, access, address, size, value, user):
        world = self.world
        pa = world.to_pa(address)
        sctlr = self.cp(1, 0, 0, 0)
        if not sctlr & 1:
            self.violations.append("data access while the MMU is off: 0x%08x" % address)
        if TIMER_PA <= pa < TIMER_PA + 0x1000:
            if access != UC_MEM_READ:
                self.violations.append("write to the timer page")
            world.timer_reads += 1
            world.timer = (world.timer + world.timer_step) & 0xFFFFFFFF
            if world.timer_period and world.timer >= world.timer_period:
                world.timer -= world.timer_period
                world.timer_wraps += 1
            if world.timer_reads == getattr(world, "timer_reset_at", -1):
                world.timer = 3
            world.w32(TIMER_PA + 0x28, world.timer)
        elif ARGS_PA <= pa < ARGS_PA + self.world.defs["A_SIZE"]:
            pass
        elif STACK_PA <= pa < STACK_PA + 0x2000:
            if self.masked():
                self.violations.append("stack access while masked: 0x%08x" % address)
        elif BUF_PA <= pa < BUF_PA + BUF_LEN:
            if size != 4 or access != UC_MEM_READ:
                self.violations.append("unexpected access to the buffer: 0x%08x" % address)
        else:
            self.violations.append("access outside the argument block/timer/stack: 0x%08x" % address)

    # ---- running
    def begin(self, function, argument=ARGS_VA):
        uc = self.uc
        self.saved = [uc.reg_read(UC_ARM_REG_R4 + i) for i in range(8)]
        for i in range(8):
            uc.reg_write(UC_ARM_REG_R4 + i, 0x44440000 + i + self.index * 0x100)
        self.saved = [0x44440000 + i + self.index * 0x100 for i in range(8)]
        uc.reg_write(UC_ARM_REG_R0, argument)
        uc.reg_write(UC_ARM_REG_SP, self.stack)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL_VA)
        self.cpsr0 = uc.reg_read(UC_ARM_REG_CPSR)
        self.pc = self.world.elf.address(function + ("_dry" if self.dry else "_real"))
        self.done = False
        self.fault = None

    def step(self, instructions):
        """Runs up to `instructions`. Returns True when the function has returned."""
        if self.done:
            return True
        try:
            self.uc.emu_start(self.pc, 0xFFFFFFF0, 0, instructions)
        except UcError as error:
            self.fault = str(error)
            self.done = True
            return True
        self.pc = self.uc.reg_read(UC_ARM_REG_PC)
        if VECTORS_VA <= self.pc < VECTORS_VA + 0x1000:
            self.fault = "exception vector 0x%08x" % self.pc
            self.done = True
        elif self.pc == SENTINEL_VA:
            self.done = True
        return self.done

    def run(self, function, limit=3000000):
        self.begin(function)
        self.step(limit)
        return self.finish()

    def finish(self, label=""):
        """Common post-conditions. Returns r0."""
        uc = self.uc
        check(self.fault is None, "%s no fault (%s)" % (label, self.fault))
        check(self.pc == SENTINEL_VA, "%s returned to the caller (pc=0x%08x)" % (label, self.pc))
        check(uc.reg_read(UC_ARM_REG_SP) == self.stack, label + " sp restored")
        check([uc.reg_read(UC_ARM_REG_R4 + i) for i in range(8)] == self.saved, label + " r4-r11 preserved")
        check(uc.reg_read(UC_ARM_REG_CPSR) & 0x1FF == self.cpsr0 & 0x1FF, label + " CPSR A/I/F/mode restored")
        check(not self.violations, "%s no violations %s" % (label, self.violations[:3]))
        if self.dry:
            check(not self.ever_masked and not self.mcr, label + " dry: never masked, no mcr executed")
        return uc.reg_read(UC_ARM_REG_R0)


def machine(world, dry, index=0):
    cpu = Cpu(world, index, dry)
    return cpu


def names(cpu):
    return [name for name, _ in cpu.mcr]


# ------------------------------------------------------------------ tests

def test_irqoff(elf, defs, dry):
    tag = "irqoff/%s" % ("dry" if dry else "real")
    print("== " + tag)
    world = World(elf, defs)
    cpu = machine(world, dry)
    timer = TIMER_VA + 0x28

    world.clear_args(expect_cpu=0, timer_va=timer, hold_iters=100000, hold_ticks=50)
    rc = cpu.run("crit_irqoff")
    check(rc == defs["CRIT_OK"], tag + " timer case rc")
    check(world.get("exit_reason") == defs["WAIT_TIMER"], tag + " ends by the timer")
    check(world.get("t_end") - world.get("t_start") >= 50, tag + " waited at least the target ticks")
    check(world.get("iters_left") == 100000 - 100000 % 256 - 4 * 256,
          tag + " five timer polls (iters_left=%d)" % world.get("iters_left"))
    check(world.get("ticks_left") == 0, tag + " ticks_left is 0 after a timer exit")
    check(world.get("mpidr") == 0x80000000, tag + " MPIDR stored")
    if not dry:
        check(world.get("cpsr_masked") & 0x1C0 == 0x1C0 and not world.get("cpsr_before") & 0x1C0,
              tag + " cpsid set A, I and F")
        check(world.get("cpsr_end") & 0x1C0 == 0x1C0, tag + " still masked at the end of the wait")
        check(world.get("cpsr_after") & 0x1FF == world.get("cpsr_before") & 0x1FF, tag + " restored")
        check(cpu.ever_masked and not cpu.mcr, tag + " masked, and no mcr in irqoff")

    cpu.reset_trace()
    world.clear_args(expect_cpu=0, timer_va=0, hold_iters=1000, hold_ticks=0xFFFFFFFF)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_COUNT"] and world.get("iters_left") == 0,
          tag + " count case ends by the cap")
    check(world.get("t_start") == 0 and world.get("t_end") == 0, tag + " no timer: samples are 0")

    cpu.reset_trace()
    world.clear_args(expect_cpu=0, timer_va=0, hold_iters=0, hold_ticks=0)
    count_before = cpu.count
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and cpu.count - count_before < 200, tag + " hold_iters=0 is one iteration, not 2^32")

    cpu.reset_trace()
    world.clear_args(expect_cpu=1, timer_va=timer, hold_iters=100000, hold_ticks=50)
    rc = cpu.run("crit_irqoff")
    check(rc == defs["CRIT_E_WRONGCPU"] and world.get("exit_reason") == 0, tag + " wrong core is refused")

    cpu.reset_trace()
    world.timer_reads, world.timer_reset_at = 0, 4   # a periodic timer that falls back to 0
    world.clear_args(expect_cpu=0, timer_va=timer, hold_iters=100000, hold_ticks=5000)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_TIMER"] and world.get("iters_left") > 90000,
          tag + " a timer that steps backwards ends the wait early")
    world.timer_reset_at = -1

    # a clear-on-match timer (the device: ENABLE = 3): the wraps are counted with A_TIMER_PERIOD
    for period, step in ((700, 10), (64, 10), (143998, 1000), (33, 32)):
        cpu.reset_trace()
        world.timer, world.timer_step, world.timer_period, world.timer_wraps = 5, step, period, 0
        polls = -(-5000 // step)
        world.clear_args(expect_cpu=0, timer_va=timer, timer_period=period, hold_iters=1000000, hold_ticks=5000)
        rc = cpu.run("crit_irqoff", limit=12000000)
        check(rc == 0 and world.get("exit_reason") == defs["WAIT_TIMER"] and world.get("ticks_left") == 0,
              tag + " periodic %d/%d ends by the timer" % (period, step))
        check(world.get("iters_left") == 1000000 - 1000000 % 256 - (polls - 1) * 256,
              tag + " periodic %d/%d: exactly %d polls (iters_left=%d, wraps=%d)"
              % (period, step, polls, world.get("iters_left"), world.timer_wraps))
        check(world.timer_wraps >= 5000 // period - 1, tag + " periodic %d/%d wrapped" % (period, step))
    # the iteration cap comes first: ticks_left tells how far the timer got
    cpu.reset_trace()
    world.timer, world.timer_step, world.timer_period = 5, 10, 700
    world.clear_args(expect_cpu=0, timer_va=timer, timer_period=700, hold_iters=256 * 20 + 7, hold_ticks=1000000)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_COUNT"] and world.get("iters_left") == 0 and
          world.get("ticks_left") == 1000000 - 20 * 10,
          tag + " periodic: cap first, ticks_left=%d" % world.get("ticks_left"))
    # a period of 0 for a timer that does wrap: the first wrap ends the wait early (never late)
    cpu.reset_trace()
    world.timer, world.timer_step, world.timer_period = 5, 10, 700
    world.clear_args(expect_cpu=0, timer_va=timer, timer_period=0, hold_iters=1000000, hold_ticks=5000)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_TIMER"] and
          world.get("iters_left") > 1000000 - 80 * 256, tag + " periodic with period 0 ends early at the first wrap")
    # a period larger than the real one: the difference goes huge at the first wrap, early again
    cpu.reset_trace()
    world.timer, world.timer_step, world.timer_period = 5, 10, 700
    world.clear_args(expect_cpu=0, timer_va=timer, timer_period=100000, hold_iters=1000000, hold_ticks=5000)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_TIMER"] and
          world.get("iters_left") > 1000000 - 80 * 256, tag + " a period that is too large ends early")
    world.timer, world.timer_step, world.timer_period = 1000, 10, 0

    cpu.reset_trace()
    world.clear_args(expect_cpu=0, timer_va=timer, hold_iters=100000, hold_ticks=50, never=1)
    rc = cpu.run("crit_irqoff")
    check(rc == 0 and world.get("exit_reason") == defs["WAIT_CHANGED"], tag + " a changed word ends the wait")

    cpu.reset_trace()                                 # a damaged saved CPSR cannot change the mode
    world.clear_args(expect_cpu=0, timer_va=0, hold_iters=10, hold_ticks=0)
    cpu.begin("crit_irqoff")
    while not cpu.step(1):
        if world.get("cpsr_masked") and world.get("cpsr_before") != 0x12345610:
            world.set("cpsr_before", 0x12345610)      # garbage with I=F=0 and another mode
    cpu.finish(tag + " damaged block")
    check(cpu.uc.reg_read(UC_ARM_REG_CPSR) & 0x1F == 0x1F, tag + " mode bits survive a damaged argument block")


def cache_geometry(cpu):
    saved = cpu.cp(0, 0, 2, 0)
    values = []
    for level in range(3):
        cpu.cp(0, 0, 2, 0, level)
        values.append(cpu.cp(0, 0, 1, 0))
    cpu.cp(0, 0, 2, 0, saved)
    return values


def expected_setway(cpu):
    clidr = cpu.cp(0, 0, 1, 1)
    loc = (clidr >> 24) & 7
    saved = cpu.cp(0, 0, 2, 0)
    expected = []
    for level in range(loc):
        if (clidr >> (3 * level)) & 7 < 2:
            continue
        cpu.cp(0, 0, 2, 0, level << 1)
        ccsidr = cpu.cp(0, 0, 1, 0)
        line = (ccsidr & 7) + 4
        ways = ((ccsidr >> 3) & 0x3FF) + 1
        sets = ((ccsidr >> 13) & 0x7FFF) + 1
        shift = 32 - (ways - 1).bit_length()
        for index in range(sets):
            for way in range(ways):
                expected.append(((way << shift) & 0xFFFFFFFF) | (index << line) | (level << 1))
    cpu.cp(0, 0, 2, 0, saved)
    return expected


def test_cache_flush(elf, defs, dry):
    tag = "cache+flush/%s" % ("dry" if dry else "real")
    print("== " + tag)
    world = World(elf, defs)
    cpu = machine(world, dry)
    cpu.cp(0, 0, 2, 0, 1)                             # CSSELR left at 1, as seen on the device
    geometry = cache_geometry(cpu)
    world.clear_args(expect_cpu=0)
    rc = cpu.run("crit_cache")
    check(rc == 0 and world.get("csselr_save") == 1 and world.get("csselr_after") == 1 and
          cpu.cp(0, 0, 2, 0) == 1, tag + " CSSELR saved and restored")
    check(world.get("clidr") == cpu.cp(0, 0, 1, 1), tag + " CLIDR stored")
    got = [world.get("ccsidr0"), world.get("ccsidr1"), world.get("ccsidr2")]
    if dry:
        check(got == [geometry[1]] * 3, tag + " dry reads the current selection three times")
    else:
        check(got == geometry, tag + " CCSIDR of L1D, L1I, L2 %s" % [hex(v) for v in got])
        check(cpu.mcr == [("CSSELR", 0), ("CSSELR", 1), ("CSSELR", 2), ("CSSELR", 1)],
              tag + " exactly four CSSELR writes")

    for clean_only in (0, 1):
        cpu.reset_trace()
        world.clear_args(expect_cpu=0, flags=defs["F_CLEAN_ONLY"] if clean_only else 0,
                         timer_va=TIMER_VA + 0x28)
        expected = expected_setway(cpu)
        rc = cpu.run("crit_flush", limit=20000000)
        operation = "DCCSW" if clean_only else "DCCISW"
        check(rc == 0 and world.get("csselr_after") == 1 and cpu.cp(0, 0, 2, 0) == 1,
              "%s %s CSSELR restored" % (tag, operation))
        if dry:
            check(world.get("setway_ops") > 0, tag + " dry walks the loop")
            continue
        values = [value for name, value in cpu.mcr if name == operation]
        other = "DCCISW" if clean_only else "DCCSW"
        check(world.get("setway_ops") == len(expected) == len(values),
              "%s %s operation count %d (expected %d)" % (tag, operation, len(values), len(expected)))
        check(sorted(values) == sorted(expected) and len(set(values)) == len(values),
              "%s %s covers every level/set/way exactly once" % (tag, operation))
        check(other not in names(cpu), "%s no %s" % (tag, other))
        check(names(cpu)[-3:] == ["CSSELR", "ICIALLU", "BPIALL"], tag + " ends with CSSELR restore, ICIALLU, BPIALL")
        print("  %s: %d set/way operations, %d instructions" % (operation, len(values), cpu.count))


def rally_pair(elf, defs, dry, **fields):
    world = World(elf, defs)
    t0, t1 = machine(world, dry, 0), machine(world, dry, 1)
    base = dict(expect_cpu=0, t1_expect_cpu=0, timer_va=0, hold_iters=600, hold_ticks=0xFFFFFFFF,
                poll_iters=3000, t1_go_iters=200000, t1_rel_iters=200000)
    base.update(fields)
    world.clear_args(**base)
    return world, t0, t1


def run_until(cpu, condition, limit=2000000):
    steps = 0
    while not condition() and not cpu.done and steps < limit:
        cpu.step(1)
        steps += 1
    return condition()


def test_rally(elf, defs, dry, seeds):
    tag = "rally/%s" % ("dry" if dry else "real")
    print("== " + tag)
    D = defs

    # 1. the ordinary run
    world, t0, t1 = rally_pair(elf, defs, dry)
    t1.begin("crit_rally_t1")
    check(run_until(t1, lambda: world.get("t1_state") == D["T1_READY"]), tag + " T1 reaches READY")
    check(not t1.masked(), tag + " T1 waits for GO with interrupts enabled")
    t0.begin("crit_rally_t0")
    both_masked = released_while_parked = False
    while not (t0.done and t1.done):
        t0.step(7)
        t1.step(5)
        if t0.masked() and t1.masked():
            both_masked = True
        if world.get("t0_cmd") == D["CMD_RELEASE"] and not released_while_parked:
            released_while_parked = world.get("t1_state") in (D["T1_PARKED"], D["T1_DONE"])
    rc0, rc1 = t0.finish(tag + " T0"), t1.finish(tag + " T1")
    check(rc0 == 0 and rc1 == 0, tag + " both return OK (%d, %d)" % (rc0, rc1))
    check(world.get("t1_state") == D["T1_DONE"] and world.get("t1_seen") == D["T1_PARKED"], tag + " T1 PARKED then DONE")
    check(world.get("t1_exit_reason") == D["WAIT_CHANGED"], tag + " T1 left the park because of RELEASE")
    check(world.get("exit_reason") == D["WAIT_COUNT"] and world.get("t0_cmd") == D["CMD_RELEASE"], tag + " T0 held, then RELEASE")
    check(released_while_parked, tag + " T1 was parked when T0 released")
    if not dry:
        check(both_masked, tag + " both cores were masked at the same time")
        check(world.get("t1_cpsr_masked") & 0x80 and world.get("cpsr_masked") & 0x80, tag + " both recorded I=1")

    # 2. CPU1 never runs after READY: T0 gives up, T1 later sees ABORT and never masks
    world, t0, t1 = rally_pair(elf, defs, dry, poll_iters=500)
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    t0.begin("crit_rally_t0")
    t0.step(1000000)
    rc0 = t0.finish(tag + " T0(no T1)")
    check(rc0 == D["CRIT_E_NOPARK"] and world.get("t0_cmd") == D["CMD_ABORT"] and world.get("poll_left") == 0,
          tag + " T0 aborts after the poll cap")
    t1.reset_trace()
    t1.step(1000000)
    rc1 = t1.finish(tag + " T1(aborted)")
    check(rc1 == D["CRIT_E_T1_ABORTED"] and world.get("t1_state") == D["T1_ABORTED"] and not t1.ever_masked,
          tag + " T1 sees ABORT and never masks")

    # 3. T1 stalls between seeing GO and masking; T0 aborts; T1 then parks, sees ABORT at once, leaves
    world, t0, t1 = rally_pair(elf, defs, dry, poll_iters=500)
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    t0.begin("crit_rally_t0")
    run_until(t0, lambda: world.get("t0_cmd") == D["CMD_GO"])
    run_until(t1, lambda: world.get("t1_go_left") != 0)       # T1 has left its GO wait
    t1.step(9)                                                # ...and has read GO: next is cpsid
    t0.step(1000000)
    rc0 = t0.finish(tag + " T0(T1 late)")
    t1.step(1000000)
    rc1 = t1.finish(tag + " T1(late)")
    check(rc0 == D["CRIT_E_NOPARK"] and rc1 == 0 and world.get("t1_state") == D["T1_DONE"] and
          world.get("t1_exit_reason") == D["WAIT_CHANGED"] and world.get("t1_rel_left") > 199990,
          tag + " late T1 parks, sees ABORT immediately and unmasks")

    # 4. T0 never releases (stuck): T1 leaves by its own cap
    world, t0, t1 = rally_pair(elf, defs, dry, t1_rel_iters=800, hold_iters=10000000)
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    t0.begin("crit_rally_t0")
    run_until(t0, lambda: world.get("t0_cmd") == D["CMD_GO"])
    t1.step(1000000)
    rc1 = t1.finish(tag + " T1(T0 stuck)")
    check(rc1 == 0 and world.get("t1_exit_reason") == D["WAIT_COUNT"] and world.get("t1_state") == D["T1_DONE"],
          tag + " T1 unparks by its cap when T0 never releases")

    # 5. GO never comes
    world, t0, t1 = rally_pair(elf, defs, dry, t1_go_iters=700)
    t1.begin("crit_rally_t1")
    t1.step(1000000)
    rc1 = t1.finish(tag + " T1(no GO)")
    check(rc1 == D["CRIT_E_T1_TIMEOUT"] and world.get("t1_state") == D["T1_TIMEOUT"] and not t1.ever_masked,
          tag + " T1 times out without masking when GO never comes")

    # 6. T0 on the wrong core: ABORT before GO
    world, t0, t1 = rally_pair(elf, defs, dry, expect_cpu=1)
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    rc0 = t0.run("crit_rally_t0")
    t1.step(1000000)
    rc1 = t1.finish(tag + " T1(T0 wrong core)")
    check(rc0 == D["CRIT_E_WRONGCPU"] and rc1 == D["CRIT_E_T1_ABORTED"] and not t1.ever_masked,
          tag + " T0 on the wrong core aborts the rally")

    # 7. T1 on the wrong core: it reports WRONGCPU, T0 aborts
    world, t0, t1 = rally_pair(elf, defs, dry, t1_expect_cpu=1)
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    t0.begin("crit_rally_t0")
    while not (t0.done and t1.done):
        t0.step(3)
        t1.step(3)
    rc0, rc1 = t0.finish(tag + " T0(T1 wrong core)"), t1.finish(tag + " T1(wrong core)")
    check(rc0 == D["CRIT_E_NOPARK"] and rc1 == D["CRIT_E_WRONGCPU"] and world.get("t1_state") == D["T1_WRONGCPU"]
          and world.get("t1_seen") == D["T1_WRONGCPU"], tag + " T1 on the wrong core is reported and T0 aborts")

    # 8. random schedules
    outcomes = {}
    for seed in range(seeds):
        rng = random.Random(seed)
        world, t0, t1 = rally_pair(elf, defs, dry, hold_iters=rng.choice([1, 50, 400]),
                                   poll_iters=rng.choice([40, 300, 3000]),
                                   t1_go_iters=rng.choice([300, 100000]),
                                   t1_rel_iters=rng.choice([200, 100000]))
        t1.begin("crit_rally_t1")
        if rng.random() < 0.8:
            run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
        t0_started = False
        delay = rng.choice([0, 0, 200, 3000])
        guard = 0
        while not ((t0_started and t0.done) and t1.done) and guard < 400000:
            guard += 1
            if not t0_started and t1.count >= delay:
                t0.begin("crit_rally_t0")
                t0_started = True
            if t0_started and rng.random() < rng.choice([0.2, 0.5, 0.8]):
                t0.step(rng.randint(1, 40))
            else:
                t1.step(rng.randint(1, 40))
            if t1.done and not t0_started:
                t0.begin("crit_rally_t0")
                t0_started = True
        rc0, rc1 = t0.finish("%s seed %d T0" % (tag, seed)), t1.finish("%s seed %d T1" % (tag, seed))
        state = world.get("t1_state")
        check(guard < 400000, "%s seed %d terminates" % (tag, seed))
        check(not t0.masked() and not t1.masked(), "%s seed %d both cores end unmasked" % (tag, seed))
        check(rc0 in (0, D["CRIT_E_NOPARK"]) and state in (D["T1_DONE"], D["T1_ABORTED"], D["T1_TIMEOUT"]),
              "%s seed %d legal end states (rc0=%d state=%d)" % (tag, seed, rc0, state))
        if rc0 == 0:
            check(world.get("t1_seen") == D["T1_PARKED"] and state == D["T1_DONE"],
                  "%s seed %d T0 OK implies T1 parked" % (tag, seed))
        outcomes[(rc0, state)] = outcomes.get((rc0, state), 0) + 1
    print("  random schedules: %s" % sorted(outcomes.items()))
    check(len(outcomes) >= 2, tag + " the random schedules reached more than one outcome")


def build_full_table(world, tablegen, tramp_pa):
    with tempfile.TemporaryDirectory() as folder:
        open(folder + "/p.bin", "wb").write(world.read(PROC_L1, 0x2000))
        open(folder + "/k.bin", "wb").write(world.read(KERN_L1, 0x4000))
        text = subprocess.run([tablegen, "gen", folder + "/p.bin", folder + "/k.bin", "%x" % tramp_pa,
                               str(REGION), str(SHARED), folder + "/f.bin"], check=True,
                              capture_output=True, text=True).stdout
        table = open(folder + "/f.bin", "rb").read()
    match = re.match(r"place=(-?\d+) section=0x([0-9a-f]+) verify=(\d+)", text)
    return table, int(match.group(1)), int(match.group(2), 16), int(match.group(3))


def test_ttbr(elf, defs, dry):
    tag = "ttbr/%s" % ("dry" if dry else "real")
    print("== " + tag)
    world = World(elf, defs)
    cpu = machine(world, dry)
    copy_pa = BUF_PA + ((0x2000 - (BUF_PA & 0x1FFF)) & 0x1FFF)
    world.write(copy_pa, world.read(PROC_L1, 0x2000))
    orig = PROC_L1 | TTBR_FLAGS
    copy_va = BUF_VA + (copy_pa - BUF_PA)
    fields = dict(expect_cpu=0, timer_va=TIMER_VA + 0x28, exp_ttbr0=orig, exp_ttbcr=1,
                  new_ttbr0=copy_pa | TTBR_FLAGS, probe=PROBE_MAGIC, clean_va=copy_va + 8, clean_len=0x2000 - 8)
    world.clear_args(**fields)
    rc = cpu.run("crit_ttbr")
    check(rc == 0 and world.get("probe_got") == PROBE_MAGIC, tag + " probe read through the table")
    check(world.get("ttbr0_seen") == orig and world.get("ttbr0_after") == orig and cpu.cp(2, 0, 0, 0) == orig,
          tag + " TTBR0 is the original again")
    crumbs = sum(defs[name] for name in ("CR_MASKED", "CR_CHECKED", "CR_TRAMP_PREP", "CR_TTBR0_SW", "CR_TLB1",
                                          "CR_PROBE", "CR_TTBR0_RS", "CR_TLB2", "CR_UNMASKED"))
    check(world.get("crumb") == crumbs, tag + " breadcrumbs 0x%x" % world.get("crumb"))
    if not dry:
        check(world.get("ttbr0_inside") == copy_pa | TTBR_FLAGS, tag + " TTBR0 inside is the copy")
        clean = [("DCCMVAC", copy_va + 32 * i) for i in range(0x2000 // 32)]
        check(cpu.mcr[:len(clean)] == clean, tag + " the whole copy is cleaned to memory first (%d DCCMVAC)" % len(clean))
        check(cpu.mcr[len(clean):] == [("TTBR0", copy_pa | TTBR_FLAGS), ("TLBIALL", 0), ("BPIALL", 0),
                                       ("TTBR0", orig), ("TLBIALL", 0), ("BPIALL", 0)],
              tag + " mcr sequence %s" % names(cpu)[len(clean):])
        cpu.reset_trace()
        world.clear_args(**dict(fields, clean_va=0, clean_len=0))
        rc = cpu.run("crit_ttbr")
        check(rc == 0 and names(cpu)[0] == "TTBR0", tag + " a clean length of 0 cleans nothing")

    cpu.reset_trace()
    world.clear_args(**dict(fields, exp_ttbr0=orig ^ 0x4000))
    rc = cpu.run("crit_ttbr")
    check(rc == defs["CRIT_E_TTBR0"] and not cpu.mcr and cpu.cp(2, 0, 0, 0) == orig, tag + " unexpected TTBR0: nothing written")
    cpu.reset_trace()
    world.clear_args(**dict(fields, exp_ttbcr=0))
    rc = cpu.run("crit_ttbr")
    check(rc == defs["CRIT_E_TTBCR"] and not cpu.mcr, tag + " unexpected TTBCR: nothing written")

    if not dry:  # the emulator must notice a bad copy, otherwise the test above proves nothing
        world = World(elf, defs)
        cpu = machine(world, dry)
        world.write(copy_pa, world.read(PROC_L1, 0x2000))
        world.w32(copy_pa + 4 * (ARGS_VA >> 20), 0)
        world.clear_args(**fields)
        cpu.begin("crit_ttbr")
        cpu.step(100000)
        check(cpu.fault is not None or cpu.pc != SENTINEL_VA,
              tag + " sensitivity: a copy without the argument page faults in the emulator (%s)" % cpu.fault)


def mmucycle_world(elf, defs, dry, tablegen, with_identity=True):
    world = World(elf, defs)
    suffix = "_dry" if dry else "_real"
    table_pa = BUF_PA + ((0x4000 - (BUF_PA & 0x3FFF)) & 0x3FFF)
    tramp_pa = table_pa + 0x4000
    tramp_va = BUF_VA + (tramp_pa - BUF_PA)
    table, place, section, verify = build_full_table(world, tablegen, tramp_pa)
    if not with_identity:
        table = bytearray(table)
        struct.pack_into("<I", table, 4 * (tramp_pa >> 20), 0)
    world.write(table_pa, table)
    start, _ = elf.symbols["crit_tramp" + suffix]
    end, _ = elf.symbols["crit_tramp_end" + suffix]
    code = world.read(IMAGE_PA + start, end - start)
    world.write(tramp_pa, code)
    return world, table_pa, tramp_pa, tramp_va, code, (place, section, verify)


def test_mmucycle(elf, defs, dry, tablegen):
    tag = "mmucycle/%s" % ("dry" if dry else "real")
    print("== " + tag)
    D = defs
    orig = PROC_L1 | TTBR_FLAGS
    world, table_pa, tramp_pa, tramp_va, code, built = mmucycle_world(elf, defs, dry, tablegen)
    check(built[0] == 0 and built[2] == 0 and built[1] == (tramp_pa & 0xFFF00000) | 0x1140E,
          tag + " tbl_build placed the identity section in a free slot %s" % (built,))
    check(table_pa % 0x4000 == 0 and tramp_pa >> 20 >= 0x800, tag + " table aligned, trampoline above 2 GiB")
    first_word = struct.unpack_from("<I", code, 0)[0]

    def fields(stage, solo=True):
        return dict(expect_cpu=0, t1_expect_cpu=0, flags=D["F_SOLO"] if solo else 0, stage=stage,
                    timer_va=TIMER_VA + 0x28, poll_iters=3000, t1_go_iters=200000, t1_rel_iters=2000000,
                    exp_ttbr0=orig, exp_ttbcr=1, new_ttbr0=table_pa | TTBR_FLAGS, probe=PROBE_MAGIC,
                    tramp_entry=tramp_va if dry else tramp_pa, tramp_va=tramp_va, tramp_len=len(code),
                    clean_va=table_va, clean_len=0x4000 + len(code))

    table_va = BUF_VA + (table_pa - BUF_PA)
    base = ["CR_MASKED", "CR_CHECKED", "CR_TRAMP_PREP", "CR_TTBR0_SW", "CR_TTBCR_SW", "CR_TLB1", "CR_PROBE",
            "CR_TTBCR_RS", "CR_TTBR0_RS", "CR_TLB2", "CR_UNMASKED"]
    tramp_crumbs = ["CR_IDENT_READ", "CR_TRAMP_IN", "CR_TRAMP_OUT", "CR_BACK"]
    for stage in (2, 3, 4, 5):
        label = "%s stage %d" % (tag, stage)
        cpu = machine(world, dry)
        cpu.extra_code = [(tramp_va, tramp_va + len(code))] if dry else [(tramp_pa, tramp_pa + len(code))]
        world.clear_args(**fields(stage))
        cpu.begin("crit_mmucycle")
        cpu.step(20000000)
        rc = cpu.finish(label)
        want = list(base)
        if stage >= 3:
            want += tramp_crumbs
        if stage >= 4:
            want += ["CR_M_OFF_NEXT", "CR_M_BACK"]
        if stage >= 5:
            want += ["CR_CLEAN_DONE"]
        check(rc == 0 and world.get("crumb") == sum(D[name] for name in want),
              "%s rc and breadcrumbs 0x%x" % (label, world.get("crumb")))
        check(world.get("probe_got") == PROBE_MAGIC, label + " probe through the full table")
        check(cpu.cp(2, 0, 0, 0) == orig and cpu.cp(2, 0, 0, 2) == 1 and cpu.cp(1, 0, 0, 0) == SCTLR_DEVICE,
              label + " TTBR0, TTBCR, SCTLR are the originals again")
        check(world.get("ttbr0_after") == orig and world.get("ttbcr_after") == 1 and
              world.get("sctlr_after") == SCTLR_DEVICE, label + " read-back after the restore")
        if stage >= 3:
            check(world.get("probe_ident") == first_word, label + " read through the trampoline entry")
        if dry:
            check(cpu.mmu_off_insns == 0 and cpu.ident_insns == 0, label + " dry: MMU never off, no identity execution")
            continue
        sequence = names(cpu)
        check(world.get("ttbr0_inside") == table_pa | TTBR_FLAGS and world.get("ttbcr_inside") == 0,
              label + " TTBR0/TTBCR inside")
        cleaned = [v for n, v in cpu.mcr if n == "DCCMVAC"]
        check(cleaned == [table_va + 32 * i for i in range((0x4000 + len(code) + 31) // 32)],
              label + " table and trampoline cleaned to memory before the switch (%d DCCMVAC)" % len(cleaned))
        head = ["DCCMVAC"] * len(cleaned) + ["ICIALLU", "BPIALL"]
        head += ["TTBR0", "TTBCR", "TLBIALL", "BPIALL"]
        tail = ["TTBCR", "TTBR0", "TLBIALL", "BPIALL"]
        middle = sequence[len(head):len(sequence) - len(tail)]
        check(sequence[:len(head)] == head and sequence[-len(tail):] == tail,
              "%s switch order: TTBR0 before TTBCR, restore TTBCR before TTBR0 (%s ... %s)"
              % (label, sequence[:len(head)][-4:], sequence[-4:]))
        values = dict((i, v) for i, (n, v) in enumerate(cpu.mcr))
        check(cpu.mcr[len(head) - 4] == ("TTBR0", table_pa | TTBR_FLAGS) and cpu.mcr[len(head) - 3] == ("TTBCR", 0)
              and cpu.mcr[-4] == ("TTBCR", 1) and cpu.mcr[-3] == ("TTBR0", orig), label + " values written")
        if stage == 2:
            check(middle == [] and cpu.ident_insns == 0, label + " no trampoline")
        if stage == 3:
            check(middle == [] and cpu.ident_insns > 0 and cpu.mmu_off_insns == 0,
                  label + " trampoline ran at the identity address, SCTLR untouched")
        if stage >= 4:
            check(middle[-2:] == ["SCTLR", "SCTLR"] and
                  [v for n, v in cpu.mcr if n == "SCTLR"] == [SCTLR_DEVICE & ~1, SCTLR_DEVICE],
                  label + " SCTLR.M cleared then restored")
            check(cpu.mmu_off_insns == 11, label + " %d instructions ran with the MMU off (isb, 8 nop, mrc, mcr)"
                  % cpu.mmu_off_insns)
            check(world.get("sctlr_before") == SCTLR_DEVICE and world.get("sctlr_offval") == SCTLR_DEVICE & ~1
                  and world.get("sctlr_read_off") == SCTLR_DEVICE & ~1, label + " SCTLR trace in the block")
        if stage == 4:
            check(middle == ["SCTLR", "SCTLR"], label + " nothing but the two SCTLR writes in the trampoline")
        if stage == 5:
            clean = [v for n, v in cpu.mcr if n == "DCCSW"]
            expected = expected_setway(cpu)
            check(sorted(clean) == sorted(expected) and "DCCISW" not in sequence,
                  label + " set/way clean covers every level/set/way (%d)" % len(clean))
            check(middle[0] == "CSSELR" and middle[-3] == "CSSELR" and cpu.cp(0, 0, 2, 0) == 0,
                  label + " CSSELR restored before SCTLR.M goes off")
        print("  stage %d: %d instructions, %d at the identity address, %d with the MMU off"
              % (stage, cpu.count, cpu.ident_insns, cpu.mmu_off_insns))

    # refusals: nothing may be written
    cpu = machine(world, dry)
    world.clear_args(**dict(fields(5), exp_ttbcr=0))
    rc = cpu.run("crit_mmucycle")
    check(rc == D["CRIT_E_TTBCR"] and not cpu.mcr and world.get("t0_cmd") == D["CMD_ABORT"], tag + " unexpected TTBCR refused")
    cpu = machine(world, dry)
    world.clear_args(**dict(fields(5), exp_ttbr0=orig + 0x4000))
    rc = cpu.run("crit_mmucycle")
    check(rc == D["CRIT_E_TTBR0"] and not cpu.mcr, tag + " unexpected TTBR0 refused")
    cpu = machine(world, dry)
    world.clear_args(**dict(fields(5), expect_cpu=1))
    rc = cpu.run("crit_mmucycle")
    check(rc == D["CRIT_E_WRONGCPU"] and not cpu.mcr, tag + " wrong core refused")

    # stage 5 with the rally: T1 parked on the second core for the whole switch
    world, table_pa, tramp_pa, tramp_va, code, built = mmucycle_world(elf, defs, dry, tablegen)
    t0, t1 = machine(world, dry, 0), machine(world, dry, 1)
    t0.extra_code = [(tramp_va, tramp_va + len(code))] if dry else [(tramp_pa, tramp_pa + len(code))]
    world.clear_args(**fields(5, solo=False))
    t1.begin("crit_rally_t1")
    run_until(t1, lambda: world.get("t1_state") == D["T1_READY"])
    t0.begin("crit_mmucycle")
    parked_during_switch = True
    while not (t0.done and t1.done):
        t0.step(50)
        t1.step(5)
        if not dry and t0.cp(2, 0, 0, 2) == 0 and not t1.masked():
            parked_during_switch = False
    rc0, rc1 = t0.finish(tag + " rally T0"), t1.finish(tag + " rally T1")
    check(rc0 == 0 and rc1 == 0 and world.get("t1_state") == D["T1_DONE"] and
          world.get("t1_exit_reason") == D["WAIT_CHANGED"] and world.get("crumb") & D["CR_RALLIED"] and
          world.get("crumb") & D["CR_RELEASED"], tag + " stage 5 with CPU1 parked")
    check(parked_during_switch, tag + " T1 stayed masked while T0 ran on the full table")

    # no T1 at all: the section must abort before touching anything
    world, table_pa, tramp_pa, tramp_va, code, built = mmucycle_world(elf, defs, dry, tablegen)
    cpu = machine(world, dry)
    world.clear_args(**dict(fields(5, solo=False), poll_iters=400))
    world.set("t1_state", D["T1_READY"])
    rc = cpu.run("crit_mmucycle")
    check(rc == D["CRIT_E_NOPARK"] and not cpu.mcr and world.get("t0_cmd") == D["CMD_ABORT"],
          tag + " T1 never parks: abort before any register write")

    if not dry:  # sensitivity: without the identity section the emulator must fault at stage 3
        world, table_pa, tramp_pa, tramp_va, code, built = mmucycle_world(elf, defs, dry, tablegen, with_identity=False)
        cpu = machine(world, dry)
        cpu.extra_code = [(tramp_pa, tramp_pa + len(code))]
        world.clear_args(**fields(3))
        cpu.begin("crit_mmucycle")
        cpu.step(1000000)
        check(cpu.fault is not None or cpu.pc != SENTINEL_VA,
              tag + " sensitivity: no identity section -> the emulator faults (%s)" % cpu.fault)
        world, table_pa, tramp_pa, tramp_va, code, built = mmucycle_world(elf, defs, dry, tablegen, with_identity=False)
        cpu = machine(world, dry)
        world.clear_args(**fields(2))
        rc = cpu.run("crit_mmucycle")
        check(rc == 0, tag + " stage 2 does not need the identity section")


def main():
    image, header, tablegen = sys.argv[1:4]
    seeds = int(sys.argv[4]) if len(sys.argv) > 4 else 150
    elf, defs = Elf(image), load_defs(header)
    for name in ("__crit_begin", "__crit_end", "__dry_begin", "__dry_end"):
        assert name in elf.symbols, name
    print("image %s: crit 0x%x..0x%x dry 0x%x..0x%x" % (image, elf.symbols["__crit_begin"][0],
          elf.symbols["__crit_end"][0], elf.symbols["__dry_begin"][0], elf.symbols["__dry_end"][0]))
    for dry in (False, True):
        test_irqoff(elf, defs, dry)
        test_cache_flush(elf, defs, dry)
        test_rally(elf, defs, dry, seeds)
        test_ttbr(elf, defs, dry)
        test_mmucycle(elf, defs, dry, tablegen)
    print("emu: %d checks passed, %d failed" % (passed, len(failures)))
    for text in failures[:40]:
        print("FAILED: " + text)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
