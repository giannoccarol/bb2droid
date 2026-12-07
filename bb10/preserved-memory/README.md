<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# pmem-object: preserved-memory objects

BB10 keeps a 14 MiB region of RAM (physical 0xBF1F7000, size 0xE00000) whose contents survive a warm
reset. The stock `preservedmem` daemon hands out named objects inside it. `pmem-object` is a BB10 (QNX
armle-v7) command-line tool that reserves objects there, writes markers into its own objects, and
reads objects back, also after a reset.

## How it fits the handoff

Preserved memory is the one piece of RAM that both sides of the handoff can agree on in advance and
that still holds its contents after the phone resets. At each BB10 boot the boot chooser reserves two
objects with this tool and passes their physical addresses on:

| Object | Size | Use |
|---|---|---|
| `bb2droid_trace` | 0x80000 | trace window: the loader and the payload record how far the handoff got, so a failed attempt can be read after the reset |
| `bb2droid_park` | 0x1000 | the page the parked core runs from while the first core leaves QNX |

`pmem-object` only reserves and inspects. It does not perform the handoff.

## Commands

```
pmem-object [-l logfile] <command>
```

All numbers (sizes, offsets, lengths) are hexadecimal. The last output line is always
`PMEM RESULT rc=<exit code> <verdict>`. With `-l` every line also goes to the log file, opened
`O_APPEND|O_SYNC`.

| Command | What it does |
|---|---|
| `list` | Reads the text `/dev/preservedmem` prints (read-only open) and shows the objects and the free space (`PMEM free pa=… size=…`) |
| `toc` | Dumps the table of contents (first page of the region, 32 entries of 0x60 bytes) through a read-only physical mapping, with a checksum comparison per entry |
| `reserve <name> <size>` | Sends the same request the stock client library sends. Prints `PMEM reserve name=… pa=0x… size=0x… existing=0\|1`. An existing object of that name is reused, not recreated |
| `write <name> <offset> <text>` | Writes 1 to 256 bytes of text into an object and reads them back through a read-only mapping |
| `read <source> <offset> <length>` | Hex dump (at most 0x1000 bytes) and CRC-32 of the range |
| `info <source> [<offset> <length>]` | Address, size, first 64 bytes, CRC-32 and count of non-zero bytes of the object or range |

Names for `reserve` and `write`: `bb2droid_` followed by `[a-z0-9_]`, 10 to 31 characters. Reserve size: 1 to
0x100000.

| Source | Meaning |
|---|---|
| `<name>` | The object the daemon reports for that name, read through physical memory |
| `shm:<name>` | `/dev/shmem/<name>`, the copy the daemon exports after a reset |
| `file:<path>` | Any file, for example a saved copy of the whole region |
| `pa:<address>:<size>` | Physical memory, read-only |

The CRC-32 is the IEEE one (not the algorithm of the phone's `cksum`).

| Exit code | Meaning |
|---|---|
| 0 | success |
| 1 | usage error |
| 2 | a call failed (open, devctl, mapping, file read) |
| 3 | negative result (no such object, no space, read-back mismatch, no such file) |
| 4 | a signal was caught during a guarded access |
| 5 | a signal outside a guarded access |
| 6 | refused by a guard (name rule, out of range, unexpected region) |

There is no `release`: the daemon accepts only reserve and lookup.

## What the tool may touch

- One devctl call site (`pmem_call`), limited to the two commands the stock daemon accepts:
  0xC0980501 (reserve) and 0xC0980502 (lookup).
- One writable physical mapping (`map_rw_object`), limited to a byte range inside an object whose
  name starts with `bb2droid_` and which the daemon itself reported, and only inside 0xBF1F8000–0xBFFF6FFF.
  The table-of-contents page is only ever read.
- Every other physical access goes through `tio_map_ro()` in `../common/toolio.h`
  (`PROT_READ|PROT_NOCACHE`).
- If the daemon reports a region other than 0xBF1F7000/0xE00000, every command refuses to go on.
- No `ThreadCtl`, no I/O privilege, no `dlopen` of the stock client library.

`build.sh` re-checks this on the linked image at every build: an allow list of imported symbols, no
privileged or coprocessor instruction anywhere, exactly two `mmap64` call sites with the expected
protection constants, exactly one `devctl` call site, and no devctl command word other than the two
above.

The executable is linked with the project's own start-up code ([`bb10/common`](../common/README.md)), and the build
fails if its link map shows anything taken from the BB10 SDK other than the reference to `libc.so.3`.

## The daemon as this tool understands it

Request and reply share one 0x98-byte payload:

| Offset | Field |
|---|---|
| 0x00 | `char name[0x40]` (in) |
| 0x40 | `u64` physical address of the object (out) |
| 0x48 | `u64` size (in for reserve, out for lookup) |
| 0x50 | `u64` physical address of the whole region (out) |
| 0x58 | `char[0x40]` typed-memory name (out) |

The daemon's own result comes back as the devctl status: 0, or 12 for "no such object" or "no room".
The device must be opened read-write for a devctl to be accepted.

Behaviour that callers have to plan for:

- **Reservations do not outlive a boot.** At the first reservation of each boot the daemon clears the
  table of contents. Every boot has to reserve again.
- **Reserving does not clear the contents.** Only the table of contents is written. Reserving the same
  name and size again at the next boot finds the old bytes still in place, provided the object lands
  at the same address.
- **The address is positional.** Objects are placed one after another, each rounded up to a page,
  starting at 0xBF1F8000. With the five objects stock BB10 reserves at boot and nothing else before
  it, the first object reserved by this tool lands at 0xBFEFB000. A stock object reserved earlier
  than usual moves it, so always use the `pa=` that `reserve` prints.
- **Free space is small.** After the five stock objects 0xFC000 bytes (1008 KiB) are left, and the
  table holds at most 32 entries. Stock components reserve further objects on some events; whoever
  comes second may not fit.
- **After a reset the old objects are exported.** When the daemon starts it writes every valid object
  of the previous boot's table to `/dev/shmem/<name>` and removes those files about 15 minutes
  later. Read `shm:<name>` first after a reset: it is a snapshot taken before anything could reuse
  the memory.
- Names are at most 63 characters and only the part after the last `/` counts.

## Build

```
bb10/preserved-memory/build.sh
```

Inputs, all git-ignored under `local/` at the repository root (each can be overridden, see the header
of `build.sh`):

- `local/android-ndk-r23c`: Android NDK r23c (its clang is the compiler)
- `local/bb10-sysroot`: BB10 NDK target sysroot (`usr/include`, `armle-v7/lib`)
- `local/stock/libc.so.3`: optional; if present, the build checks that every imported symbol exists
  in the phone's libc (uses `../common/qnxsyms.py`)
- Docker image `bb2droid-bb10-build` (GNU ld and objdump for ARM) (built once with `docker build -t bb2droid-bb10-build bb10/common`)

Output: `out/pmem-object` and `out/pmem-object.sha256`. Intermediates and listings go to `out/work/`. The build
is reproducible: the same inputs give the same file.

## Test

```
bb10/preserved-memory/hosttest/build-and-run.sh
```

Builds the same source natively for Linux against `hosttest/shim/shim.h` inside a container (image
`bb2droid-bb10-build`, any Linux image with gcc will do) and runs `hosttest/cases.sh`: 70 checks, last line
`HOSTTEST pass=70 fail=0`. In the shim, physical memory is a sparse file and `/dev/preservedmem` is a
model of the daemon as described above, including what happens across four simulated boots. The
test covers the tool's logic and guards. It is not evidence of how the phone behaves.
