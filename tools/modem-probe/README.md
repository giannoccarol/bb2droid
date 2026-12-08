<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# modem-probe: is the modem still alive after the handoff?

A developer tool, published as is and unsupported. It answers one question: after the loader has
stopped QNX and Linux runs, does the phone's built-in modem keep running, has it crashed, or has
it stopped?

The Classic's modem is part of the MSM8960 (two QDSP6 cores). BB10 starts it, and the handoff
leaves it running; Linux does not talk to it. What the modem and the application processor share
lives in shared memory (SMEM) at `0x80000000`: the SMSM state word of each processor, the table
of SMD channels with the read and write indexes of each channel, error items, and the smem log.
This tool reads those words, read-only, once on BB10 as a reference and several times after the
handoff, and a host program decodes and compares them.

It never writes shared memory, a register, the modem's partitions or its calibration, and it
sends nothing to the modem. It is a check, not a step towards using the modem.

It also gathers evidence for the telephony study
([docs/hardware/telephony.md](../../docs/hardware/telephony.md)): `decode.py inventory` lists all
shared-memory channels over a series of snapshots (what each is for, which side used it, which
ones QNX left open), and with `--headers` the probe reads, without consuming anything, the framing
of the packets the modem wrote and nobody read: QMUX, IPC router or something else, and which QMI
services and messages they carry. Upstream's `tools/modem-sim` (upstream commit ce4a40c, not yet
merged into this fork) has `qmi-query channels`, the state of BB10's QMUX channels, and a query
client that writes to a channel; the GNSS probe of the `hw/gps` branch (`tools/gnss-probe`) reads
these snapshots to find the location channel.

| File | Purpose |
|---|---|
| `modem-probe.sh` | Runs on the phone as root, under BB10 (reads with `physmem-read peek`) or under the Linux test shell (reads with busybox `devmem`). Prints the words it read in a compact form |
| `decode.py` | Runs on the host (Python 3, standard library). Decodes that output into tables and JSON, compares decoded snapshots (`compare`) and lists the channels over a series of snapshots (`inventory`) |
| `serial-run.py` | Runs on the host. Copies `modem-probe.sh` to the Linux test shell over the USB serial port and runs it at set uptimes, passing only its output on |
| `hosttest/` | Host test: synthetic SMEM images, fake readers, static checks |

## Identifiers: what is printed and what is never kept

Shared memory can hold values that identify a phone: serial numbers, hardware identifiers,
IMEI-like items, and whatever the modem passes through a channel. The rule:

1. **Only an allow-list of structure fields is printed**, each one a field of the msm-3.4 kernel's
   own structures (`smd_private.h`, `msm_smsm.h`, `smd.c`, `smem_log.c`, `pil-q6v4.c`,
   `remote_spinlock.c`): SMEM version words and heap info; allocation-table entries (allocated,
   offset, size) of the items listed below; SMSM sizes and state words; the SMD channel table
   (number, edge, transfer type, reference count, and the name only if it is one the kernel's
   own drivers use); both half-channel headers (state, flags, FIFO indexes); whether the error
   items are empty; of a subsystem failure reason only a leading `<file>.c:<line>`; the smem
   log index and the processor, event number and time tick of its four newest entries; the
   modem's clock and reset words; its interrupt lines; the SFPB mutex owners. With `--headers`
   only: of the unread packets from the modem, the framing fields listed under "What is read".
2. **No raw dump.** The phone-side script reads only the words the decoder needs. Without
   `--headers` it never reads a FIFO; it never reads an item that is not on the list or the data
   words of a log entry, and it creates no file. Its output goes into a pipe to `decode.py` (BB10: straight from your SSH helper; Linux:
   from `serial-run.py`, which keeps it in memory). Do not save that output; save the decoded
   JSON instead.
3. **Enforced in code.** `decode.py` drops every word outside SMEM and the register list as it
   reads it, decodes only the fields above, checks every number against its range, prints
   channel names only from a fixed list, and before printing or writing anything stops if the
   text contains nine or more decimal digits in a row (the shape of an IMEI, a serial or a phone
   number). The phone-side script checks every address against its list before reading.
4. **Tested.** The host test plants identifier-shaped values (a fifteen-digit number with a valid
   check digit, an eight-digit hex word, a ten-digit number, marker text) in unknown items, FIFO
   data, log data words, channel names, bytes after a channel name, failure-reason text, the
   unused version words, in words outside the address list, and in the payloads, port numbers
   and AT text of unread packets, and fails if any of them appears in the decoder's text or JSON
   output (snapshots and inventory) in any form.

Even so, read a decoded file before you share it.

## What is read

All reads are 32-bit, uncached and read-only.

| Where | What |
|---|---|
| SMEM `0x80000040`-`0x800000CF` | version words and heap info |
| SMEM allocation table | entries of items 6, 13-79, 85, 338-401, 405, 407, 408, 419, 421, 423 |
| item 13 | the SMD channel table, 64 entries of 32 bytes |
| items 14-77 | the two half-channel headers of each channel the table lists, only if the item has the size of those headers (40 or 88 bytes) and the channel has a FIFO item (338-401) |
| items 85, 419 | SMSM state words, SMSM sizes |
| items 421, 423 | failure reason of the modem and of the audio DSP, up to 80 bytes |
| items 6, 408 | error message, crash log: first word only |
| items 78/79, 405/407 | smem log index; identifier and time tick of the four newest entries |
| `0x00902040`, `0x00902044`, `0x00902340`, `0x00902C00`, `0x00902C60`, `0x00902C64`, `0x00902C70` | clock controller: the modem's clock enables and `MSS_RESET` (always clocked) |
| `0x02000108`, `0x02000208`, `0x02000C10` | interrupt distributor: enable, pending and configuration of lines 67-70 (modem watchdogs, modem SMD and SMSM interrupts) |
| FIFO items 338-401, only with `--headers` | in channels of the applications-modem edges (edge 0 and 10) whose modem half has bytes nobody read, at most 16 channels: of a packet channel the first 80 bytes of each of the first four unread packets, walking from the modem half's read index by the SMD packet lengths; of a stream channel the first 64 unread bytes. Only words that hold bytes between the modem half's read and write indexes, in the modem-to-applications half of the FIFO; no index is moved, so nothing is consumed. The decoder keeps the SMD packet length and the framing: QMUX interface type, service, client, message type and identifier; IPC router version, message type, node numbers, the QMI message type and identifier inside a data message, the service and instance of a server announcement; of stream text, which AT result codes from a fixed list start its lines. Never a payload, a port number or free text |
| `0x01200604`-`0x01200620`, only with `--locks` | SFPB hardware mutex owners. The SFPB is a bus with its own clock; reading it while that clock is off could stall the phone, so it is off by default. BB10 uses it all the time |

On BB10, `physmem-read` refuses TrustZone RAM unless given `--risky`; nothing here is near it and
the script never passes `--risky`. On Linux, `/dev/mem` exists only in the test configuration
(`q20_android_test_defconfig`); busybox `devmem` with an address and a width maps the page
read-only. Never use `dd` on `/dev/mem` for this: its `read()` path does not handle memory that
Linux does not own.

## Running it

You need: `physmem-read` built ([`bb10/physmem-read`](../../bb10/physmem-read/README.md)) and copied
to `/var/rootdata/bb2droid/physmem-read`; a root SSH helper in `BB2DROID_SSH` (see
[`tools/host-run`](../host-run/README.md)); a kernel built from `q20_android_test_defconfig`; the
USB cable. Make `tools/modem-probe/out/` (git-ignored) for the decoded files. No SIM is needed.

### 1. Reference on BB10

In the BB10 boot that will do the handoff, with the phone idle:

```sh
P=tools/modem-probe/modem-probe.sh
D=tools/modem-probe/decode.py
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
"$BB2DROID_SSH" 'sh -s check' < $P                                   # reads nothing
"$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s trust" < $P       # once per boot
"$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s read --locks" < $P | python3 -I $D --label bb10a -o tools/modem-probe/out/bb10a.json
# wait five minutes
"$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s read" < $P | python3 -I $D --label bb10b -o tools/modem-probe/out/bb10b.json
```

The two BB10 snapshots show which counters move while the modem is known to be alive. For the
telephony study add `--headers` to the reads, and take one more snapshot right after switching
airplane mode on and off in BB10's settings, which makes BB10 talk to the modem
([docs/hardware/telephony.md](../../docs/hardware/telephony.md) has the whole plan).

### 2. After the handoff

Boot the test kernel without an Android ramdisk, so that the test initramfs opens its root shell
on the USB serial port, and keep it from restarting after its default 20 s: make a boot
configuration from `devices/classic/boot/development.json` with ` q20init.halt` appended to
`cmdline`, in `tools/modem-probe/out/`. Then hand over with `tools/host-run/handoff.sh`
(`KOUT=kernel/msm8960/out/q20_android_test_defconfig`, no ramdisk argument, and `WATCH_T=1` so
that its serial watcher ends before the port appears; a watcher on the port would take part of
the output and log it). Start `serial-run.py` before the handoff or right after it; it waits for
the port:

```sh
python3 -I tools/modem-probe/serial-run.py --at 10,300,1800 --locks-first --headers --then-reboot \
    | python3 -I tools/modem-probe/decode.py --label linux -o tools/modem-probe/out/linux.json
```

It waits for the port, copies the script to `/tmp` on the phone (RAM), checks it with `md5sum`,
reads at uptime 10 s (or as soon as the shell answers), 300 s and 1800 s, and sends `reboot -f`
at the end, which goes back to BB10 through a watchdog bite. If you leave out `--then-reboot`,
type `reboot -f` in the shell yourself.

### 3. Verdict

```sh
python3 -I tools/modem-probe/decode.py compare --baseline tools/modem-probe/out/bb10a.json \
    --baseline tools/modem-probe/out/bb10b.json tools/modem-probe/out/linux.json
```

| Verdict | Meaning |
|---|---|
| `ALIVE-ACTIVE` | the modem moved a channel index after the handoff (it wrote or read) |
| `ALIVE-IDLE` | no channel traffic, but the modem wrote smem log entries or changed its SMSM word |
| `CRASHED` | the modem's SMSM word has `RESET`, a failure reason appeared, a modem watchdog line is asserted, an error item became non-empty, or a channel's modem side went from `OPENED` to `CLOSED` or `RESET` |
| `STOPPED` | `MSS_RESET` is asserted or a modem clock turned off |
| `SILENT` | none of the above, although the BB10 snapshots showed a heartbeat: probably halted |
| `INCONCLUSIVE` | no crash, no activity, and no heartbeat on BB10 either; or only one snapshot |

Warnings name an SFPB lock still held by the application processor (QNX stopped while holding
it; the modem stalls when it next takes that lock) and channels whose modem-to-AP FIFO is full
(the modem cannot write there any more, so that index cannot move). Exit status of `compare`: 0
for the two `ALIVE` verdicts, 1 otherwise.

On Linux the kernel resets every shared interrupt line to level-triggered when it starts, so a
pending bit there means the line is asserted at that moment; only the two watchdog lines are used
for the verdict.

### 4. Channel inventory

```sh
python3 -I tools/modem-probe/decode.py inventory -o tools/modem-probe/out/inventory.json \
    tools/modem-probe/out/bb10a.json tools/modem-probe/out/bb10b.json tools/modem-probe/out/linux.json
```

For every channel on every edge: its name (when on the list), edge, transfer type and FIFO size;
what a channel of that name is for in the msm-3.4 tree (a hint: BB10, not Linux, opened these
channels); its states over the snapshots; which side wrote or read between two snapshots, on BB10,
across the handoff and after it; whether QNX left the applications side open; how many bytes from
the modem wait unread; and, for snapshots taken with `--headers`, the framing of those bytes. The
summary says which framings were seen (QMUX, IPC router, AT text, unknown) and which QMI services
they name. No framing evidence means that no unread packet was there to look at, not that the
modem speaks no QMI.

## Testing

```sh
sh tools/modem-probe/hosttest/run.sh             # about two minutes
sh tools/modem-probe/hosttest/run.sh --busybox   # also under the phone's own busybox (Docker)
```

Needs Python 3, `ksh` and `dash` (a missing shell skips its part). `--busybox` needs Docker, the
image `bb2droid-kernel-build` and the volume `bb2droid-kernel-src` after a build of the test
configuration, which holds the busybox package (`BB2DROID_KERNEL_IMAGE`,
`BB2DROID_KERNEL_VOLUME` name others). The test covers the decoder, the allow-list against
planted identifiers, the verdicts, the script under ksh with a fake `physmem-read` and PathTrust
(checksum and trust refusals, a read fault), under dash and busybox with a fake `devmem`
(refusals of out-of-range items, an uninitialised heap), and `serial-run.py` against a shell on
a pseudo-terminal, the `--headers` walk (QMUX and IPC router packets that wrap around the end of a
FIFO, AT text, an unknown framing, a reader stopped inside a packet, words not read) and the
inventory. Every address the script reads is recorded and compared with the list; without
`--headers` no FIFO word may be read, with it only words of unread bytes. The
synthetic images follow the msm-3.4 structures; they are not evidence of what the phone holds.
Output goes to `out/work/hosttest/`.
