<!--
SPDX-License-Identifier: Apache-2.0
Copyright The bb2droid Authors
-->

# TrustZone watchdog state reader (`tzwdt-state`)

On stock BB10 the daemon `bide-msm8x60` pets the TrustZone watchdog every 480 s through the resource manager `trustzone-msm8x60`. Each pet carries a token, `SHA-256(LE32(counter) ‖ H)`, where the counter goes up by one with every pet and H is a hash over the daemon's own read-only memory. After the handoff nothing of BB10 runs any more, so the payload and then Linux have to send the same pets, or TrustZone resets the phone.

`tzwdt-state` runs on BB10 before the handoff. It reads the counter, recomputes H, checks both against the token the daemon really sent last, and exports the counter and the next tokens to a file the loader (`bb10/loader`) reads. It only reads: it never calls TrustZone and never writes to a process or a device.

| Path | Contents |
|---|---|
| `tzwdt-state.c` | The tool (includes its own SHA-256; depends on libc only) |
| [`devices/classic/bb10/tzwdt-firmware-profile.h`](../../devices/classic/bb10/) | The per-firmware profile: everything that is specific to one phone and firmware build. The build takes it from `devices/$DEVICE/bb10` (`DEVICE` defaults to `classic`) |
| `build.sh` | Build for BB10 (QNX armle-v7, PIE) and checks on the linked image |
| `hosttest/` | Logic test on the host against fake `/proc` trees |

## Per-firmware profile

`tzwdt-firmware-profile.h` is written for the **BlackBerry Classic on BB10 10.3.3.3216**. It holds the size and SHA-256 of the two stock executables and the offsets inside their loaded images where the watchdog state is kept (the counter, the token buffer, the pet timer id, the address of the buffer shared with TrustZone), plus the pet period and the pet command id.

The tool cannot work without these values, and they stop it from running against anything else: it hashes both files under `/proc/boot`, compares the mapped program text of both processes with the files, and exits with status 6 without interpreting anything if either differs. A different firmware needs its own profile.

## Usage

```
tzwdt-state [-l /var/rootdata/bb2droid/<log>] [--full] [--verified-h <file>] <command>
  status                            pid, watchdog on or off, counter, timer, H, token checks
  maps                              status plus every address range that goes into H
  watch <period s> [<duration s>]   poll; report each stock pet with the checks at that moment
  export /var/rootdata/bb2droid/<file> [<tokens>]
                                    write the state the loader needs (default 16 tokens)
  selftest                          SHA-256 standard vectors only; reads nothing
```

- Every line starts with `TZWDT `; the last one is `TZWDT RESULT rc=<n> <verdict>`.
- Hashes and tokens are printed as their first 8 bytes unless `--full` is given. The export file always holds them in full; keep it on the phone.
- Exit status: 0 ok, 1 usage, 2 a call failed, 3 negative result (watchdog off, mismatch, state moved while reading), 6 refused (other firmware build, output path outside the output folder).

What the output means:

| Line | Meaning |
|---|---|
| `wdt active=1` | The daemon has registered with TrustZone and created its pet timer |
| `timer … period_s=480.000 left_s=…` | The pet timer and the time to the next stock pet |
| `H … stable=1` | H computed twice with the same result |
| `check tzbuf: MATCH c=counter+0` | The token computed here equals the one the daemon sent last: H and the counter are right |
| `check tzbuf: UNAVAILABLE` | Another TrustZone command has used the shared buffer since the last pet. Not a failure; `watch` catches the moment of a pet |
| `check tzbuf: MISMATCH` | The buffer holds a pet token that differs from the computed one. Do not hand off with tokens from this state |
| `export: verified H file …: H equal` | Fork, `--verified-h`: the buffer was unavailable, and H equals the one in the file; the export says `tzbuf_check=VERIFIED-H` |

**Verified H (fork).** With `--verified-h <file>` (an absolute path; the file is one line `h=<64 lowercase
hex digits>`, the `h=` of an earlier export whose check was `MATCH`), an export made while the buffer is
`UNAVAILABLE` writes `tzbuf_check=VERIFIED-H` when the H it computes equals the file's, and the verdict is
`EXPORTED token=VERIFIED-H`. A `MATCH` stays a `MATCH`, a `MISMATCH` is never completed, and an H that
differs or a file that is missing or not in that form leaves the export `UNAVAILABLE` (`UNVERIFIED`). It
rests on what the phone showed: on the Classic with 10.3.3.3216, H was the same in all seven BB10 boots
whose exports were looked at (2026-12-08 and 09, every one `MATCH`), while the counter starts elsewhere at
each boot and is read again at the export ([docs/boot-time.md](../../docs/boot-time.md)). The file is read
with the tool's only read-only open; nothing else changes.

The export file is `key=value` lines between `tzwdt_export=1` and `end=1`: the counter, the address of the counter word in the daemon's address space (the loader reads it again right before the handoff), H, the pet timer's period and next expiry, the physical address of the buffer shared with TrustZone, the result of the token check, and one `token.0x<counter>=<64 hex digits>` line per token. Nothing is written when the counter or H changes between two reads.

## What it touches

| Target | How |
|---|---|
| `/proc` | Directory listing; each `/proc/<pid>/as` opened read-only to find the two processes by name |
| `/proc/<pid>/as` of the two processes | Read-only: the address-space list, the timer list, `lseek` and `read` |
| `/proc/boot/bide-msm8x60`, `/proc/boot/trustzone-msm8x60` | Read, for the SHA-256 comparison |
| `/var/rootdata/bb2droid/` | The `-l` log and the export file. Any other path, `..`, or anything that is not a regular file is refused |

The daemon's hash covers only pages already marked as referenced. A read that brought a new page in could change what the daemon hashes next, so the tool reads another process's memory only where the address-space list already shows the page as present.

## Build

```sh
bb10/tz-watchdog-state/build.sh
```

Inputs, under `local/` at the repository root (each can be overridden, see the header of `build.sh`): the Android NDK r23c (`local/android-ndk-r23c`), the BB10 NDK target sysroot (`local/bb10-sysroot`), and the Docker image `bb2droid-bb10-build` for the ARM linker. If the phone's stock `libc.so.3` is in `local/stock/`, the build also checks that every imported symbol exists in it.

Output: `out/tzwdt-state`. The executable is linked with the project's own start-up code ([`bb10/common`](../common/README.md)), and the build fails if its link map shows anything taken from the BB10 SDK other than the reference to `libc.so.3`. The build also fails unless the linked image passes these checks: imports on an allow list (no `mmap`, no signals, no message passing, no `ioctl`); no privileged or coprocessor instruction; two `open` call sites (one with constant read-only flags, one for the output files) and one `devctl` call site that lets only three query commands through; no `/dev/` path among the strings.

## Test

```sh
BB2DROID_STOCK_DIR=<folder> bb10/tz-watchdog-state/hosttest/build-and-run.sh
```

`mkfake.py` builds fake address spaces from the stock `bide-msm8x60`, `trustzone-msm8x60` and `libc.so.3`, and computes the expected values with a separate hashlib model. The tool is compiled for Linux against `shim/shim.h`, which redirects `/proc`, `devctl`, `lseek` and `read` to the fake tree, and `cases.sh` runs it inside the `bb2droid-kernel-build` container.

The three stock files are BlackBerry's and are not in this repository. Copy them from `/proc/boot` of your own phone into `local/stock/`, or point `BB2DROID_STOCK_DIR` at the folder that holds them. Without them the test prints a notice and is skipped.

The test covers the SHA-256 vectors, H and the tokens against the model, the states the two buffers can be in, every refusal, and `watch` seeing a simulated pet. It says nothing about QNX procfs on the phone or about TrustZone.
