<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Calls, SMS and mobile data on the Classic: feasibility study

State: **not working**, upstream issue
[#42](https://github.com/meowingwhitey/bb2droid/issues/42) (modem: data, SMS, calls, GPS). Written
2026-12-08 for Android 11 (LineageOS 18.1) on the Classic SQC100-1 with BB10 10.3.3.3216. Nothing
on this page has been run on a phone. Every answer gives its evidence and a confidence; guesses
are marked as guesses. The test phone has no SIM card.

## In short

BB10 loads and starts the modem (the QDSP6 modem subsystem inside the MSM8960, with BlackBerry's
firmware from `radio0`), and the handoff leaves it running. Linux does not talk to it: `smd.c` is
never set up, and nothing reads or writes a modem channel. Upstream's static analysis of BB10's
radio stack (upstream commit
[ce4a40c](https://github.com/meowingwhitey/bb2droid/commit/ce4a40ceab58c9b9441d554309aa4ae68a5363dc)
and its [comment on #42](https://github.com/meowingwhitey/bb2droid/issues/42)) found that BB10
speaks Qualcomm's QMI to the modem, over QMUX on ten shared-memory (SMD) channels and over the IPC
router, that mobile data runs over the A2 BAM-DMUX, and that there is no AT command path. This
study builds on that finding.

Telephony on Android 11 is **feasible in principle, without reloading or restarting the modem,
but it is a long project**: a kernel transport that adopts the QMUX channels BB10 left open (as
patch 0074 adopts the audio DSP's channel), then a radio interface layer (RIL) written for this
project over QMI, for status, SMS and voice signalling; mobile data additionally needs the
BAM-DMUX taken over, the riskiest step; call audio needs the voice audio path, which the series
refuses today. No RIL exists for this phone, and Qualcomm's proprietary RILs cannot be
redistributed. Rough effort: six to twelve months of part-time work (guess). Emergency calls are
not possible today and must not be promised by any intermediate step.

The first steps are read-only and need no SIM: this branch adds them to
[tools/modem-probe](../../tools/modem-probe/README.md) (the framing of the packets the modem writes
and nobody reads, and an inventory of all channels). ["How to test on the phone"](#how-to-test-on-the-phone)
lists the exact steps.

## What exists today

| Where | What | Source |
|---|---|---|
| Kernel, configuration | `CONFIG_MSM_SMD=y` with the default-on clients `MSM_SMD_PKT` (`/dev/smdcntlN` on `DATAn_CNTL`), `MSM_SMD_TTY`, `MSM_SMD_QMI`, `MSM_SMD_NMEA`, `MSM_RMNET` (rmnet over SMD) and `DIAG_CHAR`. Off: the IPC router (`MSM_IPC_ROUTER`), `MSM_BAM_DMUX`, subsystem restart (`MSM_SUBSYSTEM_RESTART`), the modem loader (`MSM_PIL_MODEM`), `MSM_MODEM_8960`, `MSM_RPM_SMD` | `kernel.config` of the three Q20 configurations; `check-image.py` keeps restart and loader off |
| Kernel, board | `smd.c` is compiled but never set up: the board registers no `msm_smd` device. Setting it up would run `smsm_init()`, which writes 0 into the applications processor's SMSM state word (the word the modem watches), then allocate every channel of every edge. So every SMD client above stays unbound and fails its open | `arch/arm/mach-msm/board-q20.c`, `smd.c` (`msm_smd_probe`, `smsm_init`) |
| Kernel, one adopted channel | Patch 0074 (`qdsp6v2/apr_tal_q20.c`) adopts one channel BB10 left open, `apr_audio_svc` to the audio DSP: it finds it in the channel table, checks that both halves are `OPENED`, drops what the DSP wrote for QNX, and then writes only that channel's FIFO, the indexes and flags `smd.c` writes for an open channel, and one interrupt bit. It never writes SMSM or the SMEM heap. This is the model for any modem channel | `apr_tal_q20.c`, [kernel/msm8960/README.md](../../kernel/msm8960/README.md) |
| Kernel, this branch | Patch 0085 switches off `CONFIG_MSM_RESET_MODEM` (`/dev/reset_modem`, a modem reset from user space through SMSM or proc_comm; inert today, live as soon as SMSM is set up) | [below](#what-this-branch-implemented) |
| Read-only probe | [tools/modem-probe](../../tools/modem-probe/README.md) reads SMEM, the SMSM words, the SMD channel table and both half-channel headers on BB10 and after the handoff, and gives a verdict (alive, crashed, stopped, silent). On BB10 without a SIM no watched value changed in 36 minutes ([docs/status.md](../status.md)); the decoded files of that run are not in the repository, so the channel list it saw is not known here. This branch adds `--headers` and `decode.py inventory` | upstream commit 8ad123c |
| Upstream, not merged into the fork yet | tools/modem-sim (upstream ce4a40c): `bb10-sim-status.sh` reads BB10's radio status objects (SIM, registration, signal, data), identifiers masked; `qmi-query channels` lists the state of BB10's QMUX channels read-only; `qmi-query query` sends six fixed status questions on a QMUX channel (a write; only with the maintainer's approval), against a simulated modem in its host test | [upstream tree](https://github.com/meowingwhitey/bb2droid/tree/main/tools/modem-sim) |
| GPS branch (`hw/gps`) | tools/gnss-probe reads tools/modem-probe snapshots taken with BB10's location on and off to find the location channel; docs/hardware/gps.md is the GPS study. GPS needs the modem link this study describes | branch `hw/gps` |
| Android device tree | No telephony: `Q20_WITH_TELEPHONY ?= false` in [lineage_classic.mk](../../devices/classic/android-11/device/lineage_classic.mk), `config_voice_capable=false`, `TARGET_NO_RADIOIMAGE`, `/dev/smd*` and `/dev/qmi*` kept closed in `ueventd.classic.rc`. The device manifest has `target-level="legacy"` | `devices/classic/android-11/device` |
| LineageOS 18.1 tree | Radio HAL `android.hardware.radio` 1.0 to 1.5 (HIDL); the framework (`RIL.java`) asks for 1.5 and falls back down to 1.0. `hardware/ril` has `rild`, `libril` (serves `IRadio` 1.0/1.1 to the framework and loads a vendor library through `RIL_Init`) and `reference-ril` (AT commands over a serial port, Apache-2.0) | read in the tree |
| RAM | SMEM `0x80000000`, 2 MiB; modem software `0x88400000`, 80 MiB; modem firmware `0x8D400000`, 6 MiB; modem file system cache (`efs`) `0x8FB00000`, 3 MiB; all below the kernel's `PHYS_OFFSET` of `0x90000000`, so Linux never allocates them | [docs/research/ram-map.md](../research/ram-map.md), [memory-map.csv](../../devices/classic/hardware/memory-map.csv) |
| eMMC | `radio0` (modem firmware; two 127 MiB windows, inferred to be two images) and `cal_work0` (modem calibration, unique to the phone). Linux never writes either: the eMMC write fence refuses them | [docs/research/emmc.md](../research/emmc.md), [docs/emmc-install.md](../emmc-install.md) |

## The questions

### 1. What state does Linux find SMEM and the channel table in after the handoff?

**As QNX left it, frozen on the applications side. Confidence: high for the mechanism (code);
the exact channel list is not measured yet.**

- Linux reads SMEM only for the SOC information (`socinfo_init()` in `board-q20.c`) and, in the
  test configuration with `q20_audio=dsp`, the one audio channel of patch 0074. It never
  allocates from the SMEM heap, never takes the SFPB remote spinlocks and never writes SMSM.
- Channels BB10 opened, from upstream's static analysis (ce4a40c): ten QMUX control channels on
  the applications-modem edge, `DATA5_CNTL` to `DATA9_CNTL` and `DATA12_CNTL` to `DATA16_CNTL`
  (BB10 names them `rmnet0` to `rmnet9`), and the IPC router link; mobile data does not use SMD
  but the A2 BAM-DMUX. Patch 0074 relies on `apr_audio_svc` being open to the audio DSP. Whether
  `GPSNMEA`, `DIAG`, `DS` or channels of other names exist is not known (the GPS study expects
  QMI LOC over the IPC router; guess).
- All of them stay `OPENED` on both sides after the handoff, with QNX's read and write indexes
  where they were when QNX stopped. Their owners on the applications side (BB10's radio daemons)
  no longer run. The applications SMSM word keeps the bits QNX set; the modem's SMD and SMSM
  interrupts (GIC lines 69 and 70) reach no handler.
- Inference: the modem believes its peer is alive. Indications it sends for QNX's QMI clients
  pile up in the modem-to-applications halves until those FIFOs are full.
- To be measured (test steps 1 to 10): the full list of channels, their states, which ones BB10
  uses for radio control (they move when airplane mode is switched), and whether bytes pile up
  after the handoff. `qmi-query channels` (upstream) gives the state of the QMUX channels; this
  branch's `decode.py inventory` covers every channel on every edge, over BB10 and Linux
  snapshots.

### 2. Does the modem speak QMI, or a BlackBerry protocol?

**QMI. Confidence: high from static analysis; not yet seen on the wire.**

- Upstream's static analysis of BB10's radio daemons (ce4a40c, #42): BB10's equivalent of a RIL
  is a QMI client of NAS, DMS, UIM, WMS, VOICE and WDS; control runs as QMI over QMUX on the ten
  `DATAn_CNTL` channels plus the IPC router; the SIM is reached through QMI UIM; APNs live in the
  modem's own profiles; there is no AT path.
- Supporting: BB10's system log says that it drives the audio codec "through the modem's CSD
  layer" ([hardware-inventory.md](../research/hardware-inventory.md)); CSD is a Qualcomm modem
  service, reached as QMI service 0x14 on other Qualcomm platforms.
- What I checked here: the three BB10 binaries kept locally for the installer checks and the BB10
  Native SDK target hold no radio strings (no QMI, SMD or channel names); the radio daemons live
  in BB10's radio file system, which upstream read. A public description of BB10's radio stack
  was not found. No BlackBerry-specific modem protocol has been identified anywhere.
- Open, and answered read-only by this branch: whether the QMUX frames on SMD start with the
  `0x01` interface byte as they do over USB (upstream's `qmi-query` expects it and refuses
  otherwise), and which services the modem sends indications from. `modem-probe.sh read
  --headers` reads the start of each packet the modem wrote and nobody read, without consuming
  it, and `decode.py` names the framing (QMUX, IPC router version 1 or 2, AT text, unknown) and
  the QMI service and message numbers.

### 3. What happens to a modem whose peer vanished?

**Nothing visible to the modem, as long as Linux stays silent. Confidence: medium (code and
reasoning; no measurement after the handoff yet).**

- The modem learns about the applications processor through three things only: the
  applications SMSM state word, the half-channel states, and interrupts. The handoff changes
  none of them. There is no heartbeat in the SMD protocol (`smd.c`). So no restart handshake is
  due, and none must be started: the restart handshake is a write of `SMSM_RESET` into the
  applications word (`smsm_irq_handler`, `smsm_reset_modem` in `smd.c`).
- Restart paths in the kernel are off and must stay off: subsystem restart, the modem loader
  (PIL), `modem-8960.c`, and since patch 0085 `/dev/reset_modem`. `smd.c` must stay unset-up:
  `smsm_init()` alone clears the applications word, which a modem watching it could take for a
  crash of the applications processor (guess; Qualcomm's modem-side handling is not public).
- Consequences while Linux runs (inferred):
  - FIFOs toward QNX fill up; the modem then cannot send more on that channel. The probe warns
    about a full FIFO.
  - QMI client IDs QNX held stay allocated in the modem. A new client gets its own IDs; QMI's CTL
    service can release them (upstream's `qmi-query` allocates and frees its own).
  - Requests the modem makes of the applications side go unanswered. The one that matters is the
    remote file system (the modem's EFS lives on the eMMC and is served by the applications
    processor, through the `efs` RAM buffer; on Qualcomm stacks this is the RMTFS QMI service,
    0x0E). Nobody serves it after the handoff, so EFS changes are not written back: this is the
    wanted behaviour (no writes to calibration or EFS). How long the modem waits and whether it
    retries is not known (guess: it times out and keeps running).
  - BB10 adjusts the modem's SAR back-off from the proximity sensor (upstream ce4a40c); nothing
    does that after the handoff, so the modem keeps the last setting. This needs a decision
    before anything transmits under Linux.
  - If QNX was stopped holding an SFPB hardware mutex, the modem stalls the next time it takes
    that lock; the probe reads and reports the owners (`--locks`).
  - If the modem crashes, nothing restarts it; it stays down until BB10 starts again, which
    reloads it at boot (upstream's modem-sim README says the same). Calls and data die with it;
    the phone itself keeps running.

### 4. Could mobile data work without reloading the modem?

**Possibly, but it is the riskiest part. Confidence: low to medium.**

- BB10's data runs over the A2 BAM-DMUX (upstream ce4a40c), not over SMD data channels, so
  `msm_rmnet.c` (rmnet over `DATAn`) is not the path; whether the firmware would also serve SMD
  data channels is unknown (guess: no).
- The data call itself is QMI WDS (start network interface) on an adopted QMUX channel, using
  the APN profiles already stored in the modem: feasible like the rest of the control path.
- The packets need `bam_dmux.c` and `msm_rmnet_bam.c`, and these write shared state that BB10's
  own A2 driver set up: the `SMSM_A2_POWER_CONTROL` bit of the applications SMSM word (a
  power-vote handshake with the modem), and the A2 BAM at `0x124C2000`, which `bam_dmux.c`
  registers with the SPS driver and can reset (`sps_register_bam_device`, `sps_device_reset`).
  The driver is written for a modem that boots after Linux, or restarts under subsystem restart;
  taking over a running A2 with QNX's pipe state is a case it does not cover. An adoption in the
  spirit of patch 0074 (write only the power bit, re-use the pipes as found) would have to be
  designed and proved on a phone.
- Risk to note now: if BB10 had a data connection at the handoff, the A2 could keep writing
  downlink packets into descriptor buffers in QNX's RAM, which now belongs to Linux (where QNX
  kept them is not known; guess: in its own RAM, or in the unnamed block at `0x86433000`). Hand
  over with mobile data switched off in BB10 until this is understood.
- The Android side needs an rmnet interface brought up by the RIL (`setupDataCall` in radio HAL
  1.0 returns the interface name and addresses).

### 5. Which RIL for Android 11?

LineageOS 18.1's telephony framework accepts any radio HAL from 1.0 to 1.5, and the device
manifest's legacy target level allows the old ones. `libril` in `hardware/ril` serves `IRadio`
1.0 and 1.1 and loads a vendor library through `RIL_Init`, so a RIL can be written against the
old C interface (`ril.h`) and still work with the Android 11 framework. IMS and VoLTE are out of
scope (they need Qualcomm's proprietary IMS stack).

| Option | What it is | Fits the Classic? |
|---|---|---|
| A. A QMI RIL written for this project | A `libril` vendor library in C that speaks QMUX and QMI over a kernel device that adopts BB10's QMUX channels; an allow-list of QMI messages, like upstream's `qmi-query` | **Recommended** (upstream's plan on #42 is the same: a WDS daemon first, grown into a RIL for data and SMS). All code our own, Apache-2.0 or GPL for the kernel part; only the messages it needs |
| B. A RIL on libqmi | libqmi (LGPL-2.1) encodes every QMI service and is what ModemManager uses on Qualcomm modems; postmarketOS runs it on mainline MSM8916/MSM8974 phones over rpmsg and BAM-DMUX | Good as a reference for message layouts. As a dependency it brings GLib into the vendor image, and its transports (USB `cdc-wdm`, QRTR, rpmsg) are not the adopted-SMD device this kernel would have; possible later |
| C. oFono with its `qmimodem` driver and a RIL bridge | `ril_ofono` (GPL-3.0) makes Android's RIL talk to oFono; written for CyanogenMod 12.1, alpha, voice missing; oFono's QMI voice support was incomplete upstream | Not recommended: two foreign stacks, an old framework interface, GPL-3.0 in the system image |
| D. `reference-ril` over AT | AOSP's AT-command RIL | Not possible unless the modem has an AT port; upstream found no AT path in BB10. `--headers` would show AT text on a `DS` channel if one existed |
| E. Proprietary Qualcomm RIL from another MSM8960 phone | `qcril`, `qmuxd` and their libraries from an Android 4.x device | Fallback for private experiments only: not redistributable, made for other firmware builds and QMI versions, and they expect Qualcomm's own SMD stack and an RMTFS server that writes the EFS partitions |

Whatever the RIL, it must never send messages that make the modem persist something: QMI has
many (NAS system selection preferences, WDS profile changes, WMS message storage, DMS settings,
UIM PIN changes, everything of the NV or EFS services). The allow-list has to be written per
message, and no RMTFS server may ever write the eMMC; issue #42 asks for the remote file system
to be kept in RAM.

**Emergency calls.** Android places an emergency call through the RIL (`emergencyDial` in radio
HAL 1.4, `dial` before it); without a RIL there is none. Even with a RIL, an emergency call needs
working call audio, and a modem in limited service (no SIM, or a foreign network) must be
handled. None of that can be claimed before it is tested end to end, and an emergency number must
not be dialled for testing. Until then the documentation has to keep saying plainly that Android
on this phone cannot make emergency calls, and `config_voice_capable` stays false.

### 6. The shared modem link and GPS

The GNSS engine is inside the modem (GPS study on the `hw/gps` branch). Location reaches Android
through the same modem link: most likely QMI LOC over the IPC router, possibly NMEA on a
`GPSNMEA` channel. So the IPC router adoption below serves both items, and GPS should be built
on the same kernel transport rather than a second one. The `--headers` evidence and the inventory
help the GNSS probe too: an IPC router server announcement for service 0x10 (LOC) names the
location service directly.

## Recommended path

Each step its own change, behind a switch that is off by default, in the test configuration
first. Effort is part-time and a guess.

| Step | What | Writes to the modem? | Effort | Blocked on |
|---|---|---|---|---|
| 0 | Read-only evidence: modem-probe with `--headers` and `inventory` (this branch), upstream's `bb10-sim-status.sh` and `qmi-query channels`, the GNSS probe | no | 1 to 3 phone runs | a test run; a SIM for the status objects |
| 1 | Upstream's `qmi-query query` with a SIM: does the modem answer a new client on a port whose owner vanished, and which services does it offer | yes, six fixed status questions | 1 phone run | the maintainer's approval, a SIM |
| 2 | Kernel: adopt the QMUX channels (and later the IPC router link) as patch 0074 adopts the audio channel, and give user space a device per channel; the message allow-list enforced in the kernel | yes, QMUX on those channels only | 2 to 4 weeks | step 1 |
| 3 | RIL skeleton (option A): radio state, SIM status, registration, signal strength, operator; Android built with `Q20_WITH_TELEPHONY=true` in a dev image | queries and indication registrations | 3 to 6 weeks | step 2 |
| 4 | SMS receive and send (QMI WMS), messages delivered to Android without storing them in the modem or on the SIM | yes | 2 to 4 weeks | step 3 |
| 5 | Mobile data: BAM-DMUX adoption, rmnet, WDS start and stop, Android data glue | yes, and the A2 BAM and the SMSM power bit | 1 to 3 months | step 3, a design for the A2 takeover, the SAR decision |
| 6 | Voice signalling (QMI VOICE: dial, answer, hang up, call states) | yes | 3 to 6 weeks | step 3 |
| 7 | Call audio | yes | unknown | the voice audio path (refused today by the audio transport and by `SND_SOC_VOICE` being off), the speaker and microphone work of #40 and #41 |
| 8 | Emergency calls, only after 6 and 7, with a verification plan that dials no emergency number | yes | unknown | 6, 7 |

GPS (item 9) can start after step 2, on the IPC router part.

## Risks

- **A write upsets the modem.** Every step from 1 on writes into memory the modem shares. A
  malformed packet or a forbidden message can crash the modem; it then stays down until BB10
  restarts. Mitigation: allow-lists, a simulated modem in the host tests (upstream's
  `fake_modem.py`), one change at a time.
- **Calibration and EFS.** Some QMI messages persist settings, and an RMTFS server could write
  the modem's storage. Mitigation: per-message allow-list; never serve RMTFS writes; the eMMC
  write fence already refuses `cal_work0` and `radio0`.
- **RF exposure.** The SAR back-off BB10 drives from the proximity sensor is not driven under
  Linux.
- **Memory.** The A2 BAM may write into RAM that QNX used and Linux now owns (question 4).
- **Emergency calls** cannot be relied on at any intermediate step.
- **One phone, no SIM.** Everything beyond step 0 needs a SIM card in the test phone.
- **Identifiers.** The modem holds the IMEI and the SIM holds the IMSI, ICCID and phone number;
  QMI answers and indications carry them and the cell identity. Every tool prints framing and
  state words only, and no such value goes into a file, a log or the repository.

## Hard constraints

These bind every tool and patch for this item:

1. Never write NV items or the EFS, and never anything that persists in the modem (calibration,
   IMEI, profiles, preferences).
2. Never reset, restart, reload or shut down the modem: no SMSM reset, no subsystem restart, no
   PIL, no `/dev/reset_modem` (patch 0085), no `MSS_RESET` write.
3. Until a step is approved for writing, nothing is sent to the modem; in this branch, nothing at
   all: read-only probes only.
4. `smd.c` stays unset-up and SMSM unwritten; a channel is adopted the way patch 0074 adopts one,
   writing only what `smd.c` writes for an open channel.
5. Nothing that identifies a phone or a SIM (IMEI, IMSI, ICCID, phone number, cell identity) in
   any file, log or message.
6. The audio transport's refusal of voice and modem packets stays until a voice step is designed
   and approved.

## What this branch implemented

- **`modem-probe.sh read --headers`** ([tools/modem-probe](../../tools/modem-probe/README.md)):
  in channels of the applications-modem edges, reads the first 80 bytes of each of the first four
  packets the modem wrote and nobody read (64 bytes of a stream channel), walking by the SMD
  packet lengths. It reads only words between the modem half's read and write indexes and moves
  no index, so nothing is consumed; it writes nothing. Off by default; `serial-run.py --headers`
  passes it on.
- **`decode.py`** keeps only the framing of those bytes: SMD packet length; QMUX service, client,
  message type and number; IPC router version, type and node numbers, the QMI header inside a
  data message, the service and instance of a server announcement; the names of AT result codes
  from a fixed list. Payloads, port numbers and free text are never printed; the identifier guard
  and the planted-value tests cover the new fields.
- **`decode.py inventory`**: every channel on every edge over a series of snapshots, its role by
  name, its states, which side wrote or read on BB10, across the handoff and after it, the
  channels QNX left open, bytes waiting unread, and a summary of the framing evidence. It reads
  the same JSON files as `compare`; the GNSS probe of the GPS branch reads them too, unchanged.
- **Patch 0085**: `CONFIG_MSM_RESET_MODEM` off in the three configurations, kept off by
  `check-image.py` and `check-android-config.py`.

Host tests: the modem-probe host test gains QMUX and IPC router packets that wrap around the end
of a FIFO, AT text, an unknown framing, a reader stopped inside a packet and words not read, all
with planted identifiers, and checks that without `--headers` the script reads no FIFO word and
with it only words of unread bytes.

## How to test on the phone

Read-only from start to end: nothing is sent to the modem and nothing is written to shared
memory. No SIM is needed; with a SIM, steps 3 and 4 show more traffic. Run the steps in one BB10
boot. Keep raw output out of files: it goes from the phone straight into `decode.py`, and only
the decoded JSON is kept, in `tools/modem-probe/out/` (git-ignored). Read every decoded file
before sharing it.

You need: `physmem-read` built and copied to `/var/rootdata/bb2droid/physmem-read`
([bb10/physmem-read](../../bb10/physmem-read/README.md)); a root SSH helper in `BB2DROID_SSH`
([tools/host-run](../../tools/host-run/README.md)); a kernel built from
`q20_android_test_defconfig`; the USB cable. On Linux the serial port is usually
`/dev/ttyACM0`; pass it with `--port`.

**On BB10**

1. Start BB10 and leave it idle for five minutes with the screen on. Mobile data off, Wi-Fi as
   you like.
2. Set up the reader (from the repository root):

   ```sh
   P=tools/modem-probe/modem-probe.sh
   D=tools/modem-probe/decode.py
   mkdir -p tools/modem-probe/out
   SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
   "$BB2DROID_SSH" 'sh -s check' < $P
   "$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s trust" < $P
   ```

   `check` must print `awk self-test ok` and the reader's checksum; `trust` must end with
   `rc=0`.
3. First snapshot:

   ```sh
   "$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s read --locks --headers" < $P \
       | python3 -I $D --label bb10a -o tools/modem-probe/out/bb10a.json
   ```

4. In BB10's settings switch airplane mode on, wait 30 seconds, switch it off, wait 60 seconds.
   Then take the second snapshot the same way with `--label bb10b` and `bb10b.json` (without
   `--locks`).
5. Wait five minutes and take a third with `--label bb10c` and `bb10c.json`.
6. Inventory of BB10 alone:

   ```sh
   python3 -I $D inventory tools/modem-probe/out/bb10a.json tools/modem-probe/out/bb10b.json \
       tools/modem-probe/out/bb10c.json
   ```

   What it means: the channel list (names, edges, states) is the answer to question 1 on BB10.
   Channels with `moved ... (on BB10)` between `bb10a` and `bb10b` are the ones BB10 used while
   switching the radio, its control links: expected among `DATA5_CNTL` to `DATA16_CNTL` and
   `IPCRTR`. On BB10 the readers are alive, so `unread` lines are rare; when one appears, its
   framing answers question 2. `(name not listed)` is a channel whose name the decoder does not
   print; its role is then unknown.

**After the handoff**

7. Make the boot configuration: copy `devices/classic/boot/development.json` to
   `tools/modem-probe/out/telephony.json` and append ` q20init.halt` to its `cmdline`, so the test
   shell does not restart after 20 seconds.
8. Start the serial runner, then hand over with that configuration, the test kernel
   (`KOUT=kernel/msm8960/out/q20_android_test_defconfig`), no ramdisk and `WATCH_T=1`, as in the
   [modem-probe README](../../tools/modem-probe/README.md) (section "After the handoff"):

   ```sh
   python3 -I tools/modem-probe/serial-run.py --port /dev/ttyACM0 --at 10,300,1800 \
       --locks-first --headers --then-reboot \
       | python3 -I tools/modem-probe/decode.py --label linux -o tools/modem-probe/out/linux.json
   ```

   It copies the script into the phone's RAM, reads at uptime 10 s, 300 s and 1800 s, and sends
   `reboot -f` at the end.
9. Verdict:

   ```sh
   python3 -I $D compare --baseline tools/modem-probe/out/bb10a.json \
       --baseline tools/modem-probe/out/bb10c.json tools/modem-probe/out/linux.json
   ```

   `CRASHED` or `STOPPED`: stop here and report it; it would mean that the handoff alone hurts
   the modem. `ALIVE-ACTIVE`: the modem moved an index after the handoff (it keeps writing).
   `ALIVE-IDLE`, `SILENT`, `INCONCLUSIVE`: see the README's table.
10. Inventory over everything:

    ```sh
    python3 -I $D inventory -o tools/modem-probe/out/inventory.json \
        tools/modem-probe/out/bb10a.json tools/modem-probe/out/bb10b.json \
        tools/modem-probe/out/bb10c.json tools/modem-probe/out/linux.json
    ```

    What it means:
    - `left OPENED by QNX` on a channel: QNX's side is frozen open, as question 1 expects.
    - `the modem kept writing after the handoff (a -> b bytes unread)`: the modem still sends to
      the vanished QNX; that FIFO will fill (question 3).
    - In the summary, `QMUX framing in channel(s) ...` with services such as NAS, DMS, UIM, WMS or
      VOICE: QMI over SMD confirmed on the wire, with the `0x01` interface byte (question 2).
      `IPC router framing` with a `NEW_SERVER` line names a service the modem offers there (0x10
      is LOC, for GPS; 0x0E is RMTFS).
    - `packets of a framing this decoder does not know`: either a reader stopped inside a packet
      or a protocol of BlackBerry's own; report the channel's name and role.
    - `no framing evidence`: no packet was waiting; it says nothing against QMI.
11. Back to BB10: `--then-reboot` restarts the phone into BB10 through a watchdog bite. If the
    serial runner stopped before that, type `reboot -f` in the test shell; if the shell does not
    answer, hold the power key for about 15 seconds.

Report: the verdict, the summary lines of the inventory, and the channel list. These hold no
identifiers by construction, but read them first.

## Credits

- meowingwhitey and the bb2droid authors: `tools/modem-probe`, patch 0074, and the static
  analysis of BB10's radio stack and tools/modem-sim in upstream commit
  [ce4a40c](https://github.com/meowingwhitey/bb2droid/commit/ce4a40ceab58c9b9441d554309aa4ae68a5363dc)
  and on [#42](https://github.com/meowingwhitey/bb2droid/issues/42), on which questions 1 to 4
  build.
- [libqmi](https://gitlab.freedesktop.org/mobile-broadband/libqmi) (freedesktop.org): the QMI
  service numbers (`QmiService` in `qmi-enums.h`) the decoder names, and the QMUX framing.
- Stephan Gerhold and postmarketOS: the BAM-DMUX network driver for mainline Linux and its use
  with ModemManager and oFono on MSM8916 and MSM8974
  ([netdev series](https://lore.kernel.org/all/20220228225400.146555-1-stephan@gerhold.net/),
  [pmaports merge request 1607](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/1607)).
- The Replicant project's [QMI-RIL notes](https://redmine.replicant.us/projects/replicant/wiki/QMI-RIL)
  and scintill's [ril_ofono](https://github.com/scintill/android_frameworks_opt_telephony_ril_ofono):
  earlier open RIL work on Qualcomm modems (options B and C).
- The GPS study and GNSS probe on the `hw/gps` branch of this fork, for the location side of the
  shared modem link.
