<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Shared pieces of the BB10-side builds

| File | What it is |
|---|---|
| `start.S`, `start-libc.c` | the project's own start-up code, linked first into every BB10 executable |
| `build-start.sh` | compiles the start-up code into a component's work folder |
| `check-no-sdk-code.py` | build check: fails when a link map shows anything taken from the BB10 SDK other than a reference to a shared library |
| `toolio.h` | output, signal guard, argument parsing and the read-only physical mapping shared by the command-line tools |
| `qnxsyms.py` | lists the dynamic symbols of a QNX ELF file that has no section headers (used for the optional import check against the phone's `libc.so.3`) |
| `Dockerfile` | the image `bb2droid-bb10-build`: GNU ld for ARM and what the host tests need |
| `hosttest/` | host tests of the start-up code and of the link-map check |

## Start-up code

A BB10 executable begins at `_start`, not at `main`. The BB10 SDK supplies that code as object
files (`crt1S.o`, `crti.o`, `crtn.o`) which a normal build copies into the program. bb2droid does
not use them: `start.S` and `start-libc.c` take their place, so an executable built here contains
only code compiled from this repository. The phone's C library, `libc.so.3`, is referred to and
loaded at run time; nothing of it is copied.

### How a component uses it

```sh
"$root/bb10/common/build-start.sh" "$ndk" "$work"      # bb2droid-start.o, bb2droid-start-libc.o
# link: the two start-up objects first, then the component's objects, then the shared library
arm-linux-gnueabi-ld.bfd -pie ... -Map tool.map -o tool \
    bb2droid-start.o bb2droid-start-libc.o tool.o /sdk/libc.so.3
python3 -I "$root/bb10/common/check-no-sdk-code.py" "$work/tool.map" /sdk "$qnx/armle-v7/lib"
```

The linker is called directly, so there is nothing like `-nostartfiles` to pass: the SDK's
start-up objects are simply not on the link line, and the check fails the build if one returns.
The executables use no compiler support library either. The one helper the loader needs for
64-bit division (`__aeabi_uldivmod`) is imported from the phone's `libc.so.3` like any other
function.

### What it does

1. `_start` (`start.S`) keeps the stack pointer and `r0` as they were on entry, clears the frame
   pointer and the link register, aligns the stack to 8 bytes and calls `bb2droid_start_libc`.
2. `bb2droid_start_libc` (`start-libc.c`) reads `argc`, `argv`, the environment and the auxiliary
   vector from the initial stack block and calls
   `_init_libc(argc, argv, envp, auxv, exit_function)`, where `exit_function` is the entry value
   of `r0`.
3. It runs the functions of `.preinit_array`, registers a function with `atexit` that runs
   `.fini_array` in reverse order (only when that array is not empty), and runs `.init_array`.
4. It sets `errno` to 0 and calls `exit(main(argc, argv, envp, auxv))`.

`start.S` also defines `_init` and `_fini` (they return at once; the dynamic section names them
as `DT_INIT` and `DT_FINI`) and the QNX stack note.

### Design note: the facts this code relies on, and where each comes from

The code was written from the facts below. No SDK start-up object was disassembled, and no SDK
source or header is read when the start-up code is compiled (`-nostdinc`).

| Fact | Source |
|---|---|
| A process starts with `sp` pointing at `argc`, the `argv` pointers, a null, the environment pointers, a null, then the auxiliary vector, which ends with an `AT_NULL` entry | System V ABI, process initialisation; the SDK's public header `sys/auxv.h` declares the same `auxv_t` entries and `AT_*` types; `libc.so.3` exports `_auxv`, `_argc`, `_argv` and `environ` |
| The run-time linker passes, in the register the ABI assigns for it (`r0` on ARM), a function to be called at exit | System V ABI convention for dynamically linked programs; confirmed by observation (below) |
| The C library is set up by `_init_libc`, which takes `argc`, `argv`, `envp`, the auxiliary vector and that exit function, in this order; the fifth argument goes on the stack | The symbol tables of the SDK's start-up objects and of `libc.so.3` name `_init_libc` (`nm`, `readelf -r`); the argument list was established by observation (below). No SDK header declares it |
| `main` receives `argc`, `argv`, `envp` and the auxiliary vector; `errno` is 0 when it starts; its result goes to `exit` | ISO C (`errno` is zero at program start, `exit(main(...))`); the fourth argument by observation |
| The start-up code of the executable, not the run-time linker, runs the executable's own `.preinit_array`, `.init_array` and `.fini_array` | The SDK's start-up object refers to `__preinit_array_start/end`, `__init_array_start/end`, `__fini_array_start/end` (`nm`); order and direction are those of the ELF gABI ("Initialization and Termination Functions") |
| Functions registered with `atexit` run at `exit` in reverse order of registration | ISO C |
| The stack must be 8-byte aligned at a call to a public function, and arguments beyond the fourth go on the stack | Procedure Call Standard for the Arm Architecture (AAPCS32) |
| `DT_INIT` and `DT_FINI` are optional and name a function without arguments | ELF gABI, dynamic section |
| The QNX stack note: owner `QNX`, type 3, descriptor of two 32-bit words, stack size (0 means the default) and bytes allocated at start | `QNT_STACK` in the SDK's public header `sys/elf_notes.h`; the field layout as GNU ld writes it for QNX targets (`ld/emultempl/nto.em` in GNU Binutils); the two values (0 and 4096) are the ones `readelf -n` shows in the executables built before |

"By observation" means: an executable that had been linked with the SDK's start-up objects was
run from its entry point under a CPU emulator with every import replaced by a recording stand-in,
a known stack block and known register values. The recorded calls and their arguments are the
interface described above. The start-up code here was then written to that interface, and
`hosttest/start-emu.py` checks it the same way.

Two things differ on purpose from what was observed. This code aligns the stack before the first
call (the entry value was passed through unaligned), and it runs the three arrays itself and uses
`atexit` instead of calling the library's `_preinit_array`, `_init_array` and `_fini_array`
helpers, whose behaviour is not documented. For an executable without constructors and
destructors, which is every executable of this project, the calls into the library are the same:
`_init_libc`, then `main`, then `exit`.

### What only a phone can show

The host test proves that the start-up code does what the table says. Whether the phone's
`libc.so.3` and run-time linker accept this hand-over is shown only by running the executables on
a phone.

## Tests

```sh
BB2DROID_EMU_PYTHON=<python with unicorn> bash bb10/common/hosttest/run.sh
```

1. `check-no-sdk-code.py` against link maps written by the test: a clean link passes; an SDK
   start-up object, a section from an SDK archive, an included archive member, a toolchain
   library, a linker script named like a shared library and a shared library that is not on the
   allowed list each fail.
2. `start-emu.py full`: `start-test.c` (one pre-initialiser, two constructors, two destructors, a
   `main` that registers a function with `atexit`) is linked with the start-up code against a
   stand-in library, so the BB10 SDK is not needed, and run from `_start` under the Unicorn CPU
   emulator, with the stack aligned and 4 bytes off, with and without an exit function in `r0`.
   Checked: the arguments of `_init_libc` and `main`, stack alignment at every call into the
   library, `errno`, the order of every function called, and the exit status.
3. `start-emu.py handover`: each BB10 executable already built under `bb10/*/out` and
   `tools/ram-map/out`, from `_start` to the call of `main` (which is not run).

Needs the Android NDK r23c, the image `bb2droid-bb10-build` and a Python with the Unicorn package.
Intermediates go to `bb10/common/out/work/`.
