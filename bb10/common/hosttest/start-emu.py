#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Runs the start-up code of a BB10 executable under the Unicorn CPU emulator.

    start-emu.py full ELF          the test program (start-test.c): everything up to the last
                                   function called at exit
    start-emu.py handover ELF...   built executables: from _start to the call of main(), which is
                                   not run; its result is made up

The executable is loaded as the run-time linker would load it (segments mapped, relocations
applied) with every import replaced by a model:
  _init_libc   records its five arguments and registers the fifth, as the C library does
  atexit       records the function
  exit         calls the recorded functions, last registered first, then stops
  errno        a word of memory; writes are recorded
  anything else returns 0 (mark, of the test program, is recorded)
_start is entered with a stack block (argc, argv, NULL, envp, NULL, auxiliary vector), a value in
r0 standing for the run-time linker's exit function, and junk in every other register. Each case
runs with the stack pointer 8-byte aligned and 4 off, and with r0 set and zero.

Checked: the arguments of _init_libc and of main, the stack alignment at every call into the
library, that errno is cleared before main, the order pre-initialisers, constructors, main,
functions registered by main, destructors (reverse order), the linker's exit function, and the
exit status. For built executables also that nothing is registered with atexit when there is no
destructor.

A pass says the start-up code does what the design note in ../README.md says. It cannot say that
the phone's C library accepts the hand-over; only a run on a phone can.
"""
import struct
import sys

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as arm

BASE, STUBS, DATA, STACK = 0x10000000, 0x30000000, 0x31000000, 0x7FF00000
LINKER_EXIT = STUBS + 0x8000          # stands for the run-time linker's exit function
RETURN_TO_EXIT = STUBS + 0x8010       # where a function called at exit returns to
BX_LR = 0xE12FFF1E
PT_LOAD, PT_DYNAMIC = 1, 2
R_ARM_ABS32, R_ARM_GLOB_DAT, R_ARM_JUMP_SLOT, R_ARM_RELATIVE = 2, 21, 22, 23
ARGV = ["tool", "one", "two"]
ENVP = ["A=1", "B=2"]
REGISTERS = [getattr(arm, "UC_ARM_REG_R%d" % number) for number in range(13)]


class Elf:
    def __init__(self, path):
        self.data = data = open(path, "rb").read()
        if data[:4] != b"\x7fELF" or data[4] != 1 or struct.unpack_from("<H", data, 18)[0] != 40:
            raise SystemExit("%s: not a 32-bit ARM ELF file" % path)
        self.entry, phoff, shoff = struct.unpack_from("<III", data, 24)
        phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", data, 42)
        self.segments = [struct.unpack_from("<8I", data, phoff + index * phentsize) for index in range(phnum)]
        sections = [struct.unpack_from("<10I", data, shoff + index * shentsize) for index in range(shnum)]
        self.symbols = {}
        for section in sections:
            if section[1] != 2:                                  # SHT_SYMTAB
                continue
            strings = sections[section[6]][4]
            for offset in range(section[4], section[4] + section[5], 16):
                name, value, _size, _info, _other, shndx = struct.unpack_from("<IIIBBH", data, offset)
                if shndx and name:
                    self.symbols[self.string(strings + name)] = value
        dynamic = next(segment for segment in self.segments if segment[0] == PT_DYNAMIC)
        self.tags = {}
        for offset in range(dynamic[1], dynamic[1] + dynamic[4], 8):
            tag, value = struct.unpack_from("<II", data, offset)
            self.tags.setdefault(tag, value)

    def string(self, offset):
        return self.data[offset:self.data.index(b"\0", offset)].decode()

    def offset(self, address):
        for segment in self.segments:
            if segment[0] == PT_LOAD and segment[2] <= address < segment[2] + segment[4]:
                return address - segment[2] + segment[1]
        raise SystemExit("address 0x%x is in no segment" % address)

    def dynamic_symbol(self, index):
        name, value, _size, info, _other, shndx = struct.unpack_from(
            "<IIIBBH", self.data, self.offset(self.tags[6]) + 16 * index)
        return self.string(self.offset(self.tags[5]) + name), value, shndx, info & 15

    def relocations(self):
        for table, size in ((self.tags.get(17), self.tags.get(18, 0)), (self.tags.get(23), self.tags.get(2, 0))):
            if table:
                for offset in range(self.offset(table), self.offset(table) + size, 8):
                    place, info = struct.unpack_from("<II", self.data, offset)
                    yield place, info & 0xFF, info >> 8


class Run:
    """One run of an executable from _start. `events` is what happened, in order."""

    def __init__(self, elf, mode, odd_stack, linker_exit):
        self.elf, self.mode, self.events, self.status = elf, mode, [], None
        self.at_exit, self.pending, self.names = [], None, {}
        self.mu = mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        top = max(segment[2] + segment[5] for segment in elf.segments if segment[0] == PT_LOAD)
        mu.mem_map(BASE, (top + 0xFFF) & ~0xFFF)
        for segment in elf.segments:
            if segment[0] == PT_LOAD:
                mu.mem_write(BASE + segment[2], elf.data[segment[1]:segment[1] + segment[4]])
        mu.mem_map(STUBS, 0x10000)
        mu.mem_write(STUBS, struct.pack("<I", BX_LR) * 0x4000)
        mu.mem_map(DATA, 0x1000)
        mu.mem_map(STACK, 0x100000)
        self.names[LINKER_EXIT] = "linker-exit"
        imports = {}
        for place, kind, index in elf.relocations():
            current = self.word(BASE + place)
            if kind == R_ARM_RELATIVE:
                value = current + BASE
            elif kind in (R_ARM_ABS32, R_ARM_GLOB_DAT, R_ARM_JUMP_SLOT):
                name, address, shndx, symbol_type = elf.dynamic_symbol(index)
                if shndx:
                    value = BASE + address
                else:
                    if name not in imports:
                        region = DATA if symbol_type == 1 else STUBS      # STT_OBJECT
                        imports[name] = region + 0x100 + 16 * len(imports)
                        self.names[imports[name]] = name
                    value = imports[name]
                if kind == R_ARM_ABS32:
                    value += current
            else:
                raise SystemExit("relocation type %d is not modelled" % kind)
            mu.mem_write(BASE + place, struct.pack("<I", value & 0xFFFFFFFF))
        self.imports = imports
        self.main = BASE + elf.symbols["main"]
        self.arrays = {}
        for array in ("preinit", "init", "fini"):
            start = elf.symbols["__%s_array_start" % array]
            end = elf.symbols["__%s_array_end" % array]
            self.arrays[array] = [self.word(BASE + address) for address in range(start, end, 4)]
            for position, function in enumerate(self.arrays[array]):
                self.names[function] = "%s[%d]" % (array, position)
        if "run_fini_array" in elf.symbols:
            self.names[BASE + elf.symbols["run_fini_array"]] = "run_fini_array"

        # The initial stack block.
        sp = STACK + 0xFF000
        pointers = []
        for group in (ARGV, ENVP):
            addresses = []
            for text in group:
                sp -= len(text) + 1
                mu.mem_write(sp, text.encode() + b"\0")
                addresses.append(sp)
            pointers.append(addresses)
        auxv = [3, BASE + 52, 6, 4096, 9, BASE + elf.entry, 0, 0]      # AT_PHDR, AT_PAGESZ, AT_ENTRY, AT_NULL
        words = [len(ARGV)] + pointers[0] + [0] + pointers[1] + [0] + auxv
        sp = ((sp - 4 * len(words)) & ~7) - (4 if odd_stack else 0)
        mu.mem_write(sp, struct.pack("<%dI" % len(words), *words))
        self.argc, self.argv = len(ARGV), sp + 4
        self.envp = self.argv + 4 * (len(ARGV) + 1)
        self.auxv = self.envp + 4 * (len(ENVP) + 1)
        self.linker_exit = LINKER_EXIT if linker_exit else 0
        for number, register in enumerate(REGISTERS):
            mu.reg_write(register, 0xA5A50000 + number)
        mu.reg_write(arm.UC_ARM_REG_R0, self.linker_exit)
        mu.reg_write(arm.UC_ARM_REG_SP, sp)
        mu.reg_write(arm.UC_ARM_REG_LR, 0xA5A5FFFC)
        mu.hook_add(UC_HOOK_CODE, self.on_code)
        mu.hook_add(UC_HOOK_MEM_WRITE, self.on_write, begin=DATA, end=DATA + 0xFFF)
        try:
            mu.emu_start(BASE + elf.entry, 0, count=200000)
        except UcError as error:
            self.events.append(("fault", str(error), mu.reg_read(arm.UC_ARM_REG_PC)))

    def word(self, address):
        return struct.unpack("<I", self.mu.mem_read(address, 4))[0]

    def on_write(self, _mu, _access, address, _size, value, _data):
        if self.names.get(address) == "errno":
            self.events.append(("errno", value))

    def next_at_exit(self):
        mu = self.mu
        if self.pending:
            mu.reg_write(arm.UC_ARM_REG_LR, RETURN_TO_EXIT)
            mu.reg_write(arm.UC_ARM_REG_PC, self.pending.pop())
        else:
            mu.emu_stop()

    def on_code(self, mu, address, _size, _data):
        name = self.names.get(address)
        r0, r1, r2, r3 = (mu.reg_read(register) for register in REGISTERS[:4])
        sp = mu.reg_read(arm.UC_ARM_REG_SP)
        if address == RETURN_TO_EXIT:
            self.next_at_exit()
        elif address == self.main:
            self.events.append(("main", r0, r1, r2, r3, sp % 8))
            if self.mode == "handover":
                mu.reg_write(arm.UC_ARM_REG_R0, 42)
                mu.reg_write(arm.UC_ARM_REG_PC, mu.reg_read(arm.UC_ARM_REG_LR))
        elif name is None:
            return
        elif name == "_init_libc":
            self.events.append((name, r0, r1, r2, r3, self.word(sp), sp % 8))
            if self.word(sp):
                self.at_exit.append(self.word(sp))
        elif name == "atexit":
            self.events.append((name, self.names.get(r0, "main's"), sp % 8))
            self.at_exit.append(r0)
            mu.reg_write(arm.UC_ARM_REG_R0, 0)
        elif name == "exit":
            if self.status is not None:
                self.events.append(("exit called twice",))
                mu.emu_stop()
                return
            self.events.append((name, r0, sp % 8))
            self.status = r0
            self.pending = list(self.at_exit)
            self.next_at_exit()
        elif name == "mark":
            self.events.append((name, r0))
        elif address in self.imports.values() or address == LINKER_EXIT:
            self.events.append((name,))
            mu.reg_write(arm.UC_ARM_REG_R0, 0)
        else:
            self.events.append((name,))                         # an entry of one of the arrays


failures = 0


def check(condition, text):
    global failures
    if not condition:
        failures += 1
    print("%s %s" % ("PASS" if condition else "FAIL", text))


def common_checks(run, label):
    events = run.events
    check(not any(event[0] == "fault" for event in events), "%s: no fault (%s)" % (
        label, next((event for event in events if event[0] == "fault"), "none")))
    first = events[0] if events else ()
    check(first == ("_init_libc", run.argc, run.argv, run.envp, run.auxv, run.linker_exit, 0),
          "%s: the first call is _init_libc(argc, argv, envp, auxv, the linker's exit function), stack 8-byte aligned" % label)
    mains = [event for event in events if event[0] == "main"]
    check(mains == [("main", run.argc, run.argv, run.envp, run.auxv, 0)],
          "%s: main is called once with argc, argv, envp and the auxiliary vector, stack 8-byte aligned" % label)
    names = [event[0] for event in events]
    check("errno" in names and "main" in names and names.index("errno") < names.index("main")
          and [event for event in events if event[0] == "errno"][-1] == ("errno", 0),
          "%s: errno is cleared before main" % label)
    check(all(event[-1] == 0 for event in events if event[0] in ("atexit", "exit")),
          "%s: the stack is 8-byte aligned at atexit and exit" % label)
    return names


def full(path):
    elf = Elf(path)
    for odd_stack in (False, True):
        for linker_exit in (True, False):
            run = Run(elf, "full", odd_stack, linker_exit)
            label = "test program (stack %s, linker exit function %s)" % (
                "4 off" if odd_stack else "aligned", "set" if linker_exit else "null")
            common_checks(run, label)
            check(len(run.arrays["preinit"]) == 1 and len(run.arrays["init"]) == 2 and len(run.arrays["fini"]) == 2,
                  "%s: the program has 1 pre-initialiser, 2 constructors, 2 destructors" % label)
            argument_marks = ([("mark", 100 + len(ARGV))] + [("mark", 1000 + ord(text[0])) for text in ARGV]
                              + [("mark", 200)] + [("mark", 2000 + ord(text[0])) for text in ENVP])
            # Marks: 1 pre-initialiser, 2 and 3 constructors, 4 and 5 destructors, 6 main's atexit function.
            want = ([("_init_libc",), ("preinit[0]",), ("mark", 1), ("atexit", "run_fini_array"),
                     ("init[0]",), ("mark", 2), ("init[1]",), ("mark", 3), ("errno", 0), ("main",)]
                    + argument_marks
                    + [("atexit", "main's"), ("exit", 40 + len(ARGV)), ("mark", 6),
                       ("run_fini_array",), ("fini[1]",), ("mark", 5), ("fini[0]",), ("mark", 4)]
                    + ([("linker-exit",)] if linker_exit else []))
            got = []
            for event in run.events:
                if event[0] in ("_init_libc", "main"):
                    got.append((event[0],))
                elif event[0] == "atexit":
                    got.append(("atexit", "main's" if event[1] == "main's" else "run_fini_array"))
                elif event[0] == "exit":
                    got.append(("exit", event[1]))
                else:
                    got.append(event)
            check(got == want, "%s: order: _init_libc, pre-initialiser, constructors in array order, main with its "
                  "arguments intact, exit(main's result), main's atexit function, destructors in reverse array "
                  "order, the linker's exit function last" % label)
            if got != want:
                print("  wanted %s\n  got    %s" % (want, got))
            check(run.status == 40 + len(ARGV), "%s: exit status is main's result (%s)" % (label, run.status))


def handover(paths):
    for path in paths:
        elf = Elf(path)
        for odd_stack in (False, True):
            run = Run(elf, "handover", odd_stack, True)
            label = "%s (stack %s)" % (path.rsplit("/", 1)[-1], "4 off" if odd_stack else "aligned")
            names = common_checks(run, label)
            arrays = sum(len(entries) for entries in run.arrays.values())
            if arrays == 0:
                check(names == ["_init_libc", "errno", "main", "exit", "linker-exit"],
                      "%s: no constructor or destructor: _init_libc, errno, main, exit and nothing else (%s)" % (
                          label, " ".join(names)))
            check(run.status == 42, "%s: exit status is main's result" % label)
            check("_start" in elf.symbols and elf.entry == elf.symbols["_start"],
                  "%s: the entry point is _start" % label)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "full":
        full(sys.argv[2])
    elif len(sys.argv) >= 3 and sys.argv[1] == "handover":
        handover(sys.argv[2:])
    else:
        sys.stderr.write(__doc__)
        sys.exit(2)
    print("start-emu: %s" % ("all checks passed" if failures == 0 else "%d check(s) FAILED" % failures))
    sys.exit(1 if failures else 0)
