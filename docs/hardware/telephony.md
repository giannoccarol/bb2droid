<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Calls, SMS and mobile data on the Classic: feasibility study

State: **calls, SMS and the mobile network work on this fork's phone since 2026-12-28**; see
["Results on the phone"](#results-on-the-phone-2026-12-28). The modem driver, the RIL and the voice of
calls are upstream's, ported on 2026-12-11 ([issue #42](https://github.com/meowingwhitey/bb2droid/issues/42),
["Ported on 2026-12-11"](#ported-on-2026-12-11)). The rest of this page is older: the study of 2026-12-08
and the [plan](#plan-for-android-11-2026-12-11) of 2026-12-11, both written before anything had run here,
for Android 11 (LineageOS 18.1) on the Classic SQC100-1 with BB10 10.3.3.3216. Their answers give the
evidence and a confidence; guesses are marked as guesses.

**Upstream is ahead.** Upstream reported on #42 (comments of 2026-12-09 and 2026-12-10, posted on
[#40](https://github.com/meowingwhitey/bb2droid/issues/40) and #42) that on its phone, with a SIM,
the modem answers QMI after the handoff, that a kernel driver adopts the ten QMUX channels, that a
QMI RIL written for the project reaches in-service, and that mobile data works over an adopted A2
BAM-DMUX (ping, DNS, a validated mobile network in Android, about 20 Mbit/s down). SMS and call
control are written and off by default. Upstream published it on 2026-12-11 (commits ba0e3d7,
99bb252, 39ec40b: kernel patches 0116-0134, the RIL, call voice, an IMS probe), with data, SMS
and calls run on its phone; this fork ported it the same day, as the
[plan](#plan-for-android-11-2026-12-11) intended.

## Results on the phone (2026-12-28)

One phone (SQC100-1), one operator's SIM card with its PIN on, release kernel, `standard` flavour.

| What | Result |
|---|---|
| SIM, registration | The card is ready after a start through BB10; registered on LTE, voice and data attached, -79 to -86 dBm |
| Outgoing call | Connected, the other side heard well in the earpiece, ended cleanly. The phone went to 3G for it and was back on LTE 12 s after the end |
| SMS sent | Accepted by the network |
| PIN | Android asked for it on its lock screen, and the card opened with it. Fourteen seconds later the SIM restarted by itself and Android asked again, although the modem had opened the lock by then: [corrected](#the-sims-pin), and seen since with the simulated modem only |
| Mobile data | Up about eight seconds after the PIN, over LTE, with the operator's APN that Android found by itself (IPv4); 5 of 5 pings in 44 to 89 ms, names resolved, the network validated by Android. With a computer on the cable |
| Network type | After the update Android showed LTE in the status bar and had LTE as the preferred type |
| SIM taken out while Android runs | Android noticed it and shows no SIM |
| Started without a SIM card | The modem reports an error of the card (error 3, no application) instead of no card, and Android said "Invalid Card". Since 0.3.13 the RIL reports an empty slot, and Android says "No SIM card" (seen on the phone on 2026-12-29) |
| Airplane mode | [Does not work with this modem yet](#the-radio-on-and-off): it took a restart to have mobile data again. Since then it leaves the modem on |
| Not tried | An incoming call, the speakerphone in a call, a received SMS, a start and mobile data without a computer on the cable (BB10 lets the modem's data block sleep then; the kernel first touches it when `rmnet0` comes up, after asking for its clocks, and `data_fuse()` stops after two starts that ended there), a second operator, roaming |

**No network after an update.** The start that ends an update hands over to Android before BB10 has turned
the radio on, and the modem then stays off. [The radio on and off](#the-radio-on-and-off) is the answer.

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
| Kernel, this branch | Patch 0096 switches off `CONFIG_MSM_RESET_MODEM` (`/dev/reset_modem`, a modem reset from user space through SMSM or proc_comm; inert today, live as soon as SMSM is set up) | [below](#what-this-branch-implemented) |
| Read-only probe | [tools/modem-probe](../../tools/modem-probe/README.md) reads SMEM, the SMSM words, the SMD channel table and both half-channel headers on BB10 and after the handoff, and gives a verdict (alive, crashed, stopped, silent). On BB10 without a SIM no watched value changed in 36 minutes ([docs/status.md](../status.md)); the decoded files of that run are not in the repository, so the channel list it saw is not known here. This branch adds `--headers` and `decode.py inventory` | upstream commit 8ad123c |
| From upstream, in this fork since 2026-12-11 | [tools/modem-sim](../../tools/modem-sim/README.md) (upstream ce4a40c): `bb10-sim-status.sh` reads BB10's radio status objects (SIM, registration, signal, data), identifiers masked; `qmi-query channels` lists the state of BB10's QMUX channels read-only; `qmi-query query` sends six fixed status questions on a QMUX channel (a write; only with the maintainer's approval), against a simulated modem in its host test. Its host build was fixed by this fork's pull request 75 to upstream (merged on 2026-12-09) | upstream commits ce4a40c and 792b838 |
| From upstream, ported on 2026-12-11 (was described on #42 before) | Kernel: a driver that adopts the ten QMUX channels as `/dev/smdcntl0` to `9` with a message allow-list in `write()`; the A2 BAM-DMUX taken over with `rmnet0` (`q20_modem=dataearly` takes over pipes 4 and 5 at boot); SIM file replies read in pieces (upstream patch 0121); no second DMUX OPEN and uplink frames padded to 4 bytes (0123); SMS and call control behind `q20_modem_allow=` (0124); call audio (0125 to 0128). Android: a QMI RIL (`rild`, `libril` and a vendor library), and before it a platform-signed NetworkAgent app. On upstream's phone data, SMS and calls with audio ran on 2026-12-11. In this fork: kernel patches 0160-0178, the RIL in `devices/classic/android-11/device/ril/`, not run on this fork's phone | [#42](https://github.com/meowingwhitey/bb2droid/issues/42), [#40](https://github.com/meowingwhitey/bb2droid/issues/40) (comment of 2026-12-09) |
| GPS branch (`hw/gps`) | tools/gnss-probe reads tools/modem-probe snapshots taken with BB10's location on and off to find the location channel; docs/hardware/gps.md is the GPS study. GPS needs the modem link this study describes | branch `hw/gps` |
| Android device tree | No telephony: `Q20_WITH_TELEPHONY ?= false` in [lineage_classic.mk](../../devices/classic/android-11/device/lineage_classic.mk), `config_voice_capable=false`, `TARGET_NO_RADIOIMAGE`, `/dev/smd*` and `/dev/qmi*` kept closed in `ueventd.classic.rc`. The device manifest has `target-level="legacy"` | `devices/classic/android-11/device` |
| LineageOS 18.1 tree | Radio HAL `android.hardware.radio` 1.0 to 1.5 (HIDL); the framework (`RIL.java`) asks for 1.5 and falls back down to 1.0. `hardware/ril` has `rild`, `libril` (serves `IRadio` 1.0/1.1 to the framework and loads a vendor library through `RIL_Init`) and `reference-ril` (AT commands over a serial port, Apache-2.0) | read in the tree |
| RAM | SMEM `0x80000000`, 2 MiB; modem software `0x88400000`, 80 MiB; modem firmware `0x8D400000`, 6 MiB; modem file system cache (`efs`) `0x8FB00000`, 3 MiB; all below the kernel's `PHYS_OFFSET` of `0x90000000`, so Linux never allocates them | [docs/research/ram-map.md](../research/ram-map.md), [memory-map.csv](../../devices/classic/hardware/memory-map.csv) |
| eMMC | `radio0` (modem firmware; two 127 MiB windows, inferred to be two images) and `cal_work0` (modem calibration, unique to the phone). Linux never writes either: the eMMC write fence refuses them | [docs/research/emmc.md](../research/emmc.md), [docs/emmc-install.md](../emmc-install.md) |

## What is known on 2026-12-11

**Does the modem keep running after the handoff?** On upstream's phone, yes. After the handoff
the modem answered QMI (CTL, DMS, NAS, UIM, WDS), reported itself online and registered on LTE,
and kept the packet data connection BB10 had made (WDS packet status `connected` on
`DATA5_CNTL`); that connection later carried Android's traffic. The modem went into reset once,
about 180 ms after the kernel sent a second DMUX OPEN on a channel BB10 had already opened; BB10
started it normally at the next boot, and upstream patch 0123 removed the cause. On this fork's
phone it has never been measured: `tools/modem-probe` has not been run after a handoff here, and
the "keeps running" of [docs/status.md](../status.md) rests on the code and on upstream.

**Which channels are open?** On upstream's phone, measured with `qmi-query channels` after the
handoff: all ten QMUX control channels, `DATA5_CNTL` to `DATA9_CNTL` and `DATA12_CNTL` to
`DATA16_CNTL`, open on both sides; mobile data on A2 BAM pipes 4 and 5, found where expected at
the takeover. From static analysis only: the IPC router link (`IPCRTR`). On this fork's phone one
channel is known open by use: `apr_audio_svc` to the audio DSP, which patch 0074 adopts and the
speaker and microphone use. The rest is not measured here; `decode.py inventory` (step T1) gives
the whole list.

**Has a QMI status query been answered under Linux?** Yes, on upstream's phone (2026-12-10, test
kernel, `qmi-query` from Android's root shell through `/dev/mem`): the CTL version list (24
services, among them WDS, NAS, WMS, VOICE, UIM and WDA), the DMS operating mode, the NAS serving
system and signal, the UIM card status, and WDS runtime settings (WDA data format: raw IP with the
QoS header, no aggregation). No SMS was sent and no call placed. On this fork's phone, never:
`qmi-query` has never run here.

**The remote file system.** Nobody serves the modem's remote file system after the handoff
(BB10's server stopped with QNX), and upstream's notes do not mention a server. The kernel's own
MSM8960 code puts that service's shared buffer at `0x8FB00000`, 3 MiB (`msm_device_uio_rmtfs` in
`devices-8960.c`, the `efs` block of the RAM map), served by a user-space daemon over QMI
(service 0x0E) on the IPC router. Where BB10 keeps the modem's file system on the eMMC is not
known; `cal_work0` is a QNX file system written tens of thousands of times per boot
([emmc.md](../research/emmc.md)), which would fit (guess). Whether the modem asks for its file
system after the handoff, and what it does when nobody answers, is not known; upstream's data
ran without a server, in test runs of minutes as far as its notes say, not for days.

## Plan for Android 11 (2026-12-11)

### Choices

**RIL: upstream's QMI RIL, ported.** Considered:

| Option | Verdict |
|---|---|
| Upstream's QMI RIL (`rild`, `libril` and a vendor library written for the project), with its kernel transport | **Chosen.** Written for this phone's adopted channels, in service with data on upstream's phone, source under the project's licences, no blob, so AGENTS.md rule 13 does not come into play. Waiting for publication |
| Another open RIL for QMI modems on Android 11 | None is usable: Replicant's QMI-RIL notes never became a RIL; `ril_ofono` (GPL-3.0) targets CyanogenMod 12.1 and needs oFono; no maintained Android RIL is built on libqmi; `reference-ril` speaks AT commands, which this modem does not offer. libqmi stays a reference for message layouts |
| Qualcomm's RIL from an MSM8960 donor phone (an Android 4.x `qcril` with `qmuxd`, `netmgrd` and `rmt_storage`), fetched at build time and by the installer | **Not planned.** A binary cannot be held to a per-message allow-list (only a kernel filter could, and the RIL would fail on what it refuses); it expects Qualcomm's own SMD stack (`smd_pkt` over a set-up `smd.c`, which writes SMSM); `netmgrd` sets the data path up its own way, the kind of second OPEN that reset upstream's modem; `rmt_storage` writes the modem's file system partitions; it was built for other firmware and QMI versions and needs shims for Android 11's C library. If it were ever chosen, rule 13 applies: the installer fetches the same files from the same pinned source with the same sha256, installs and removes them, with a host test case |

**Kernel: upstream's transport,** as new patches at the end of the series (after the last number
on `origin/main` when the port starts: 0152 today), each behind a boot word that is off by default, in the test configuration first:

- **K1, QMUX channel adoption:** the ten `DATAn_CNTL` channels as `/dev/smdcntl0` to `9`, adopted
  the way patch 0074 adopts the audio channel (no `smd.c` set-up, no SMSM write, no SMEM
  allocation), with the message allow-list in `write()`; SMS, call, SIM PIN and profile writes
  refused unless `q20_modem_allow=` names them.
- **K2, data plane:** the A2 BAM-DMUX taken over as BB10 left it (pipes 4 and 5), `rmnet0` in raw
  IP with the QoS header (what the WDA data format says), no OPEN sent by Linux, uplink frames
  padded to 4 bytes; the takeover early in boot (`dataearly`), so that the A2 stops writing into
  RAM QNX used before Linux reuses it.
- **K3, IPC router adoption on `IPCRTR`:** needed for the remote file system server and later for
  GPS (QMI LOC), not for data. Its first message to the modem (HELLO) may make the modem forget
  the servers BB10 announced, BB10's file system server among them; it is designed only after T1
  shows whether the modem uses that link after the handoff.
- **Kept off,** with their `check-image.py` and `check-android-config.py` rules unchanged:
  subsystem restart, the modem loader (PIL), `MSM_MODEM_8960`, `/dev/reset_modem` (patch 0096),
  the `msm_smd` device. A new rule may only add checks.

**Remote file system in RAM (R1):** a user-space server for QMI RMTFS on K3, using the
`0x8FB00000` buffer as the modem expects. Reads come from a RAM copy, writes are acknowledged and
kept in RAM, and nothing is ever written to the eMMC: the server opens no block device for
writing, and the write fence refuses every sector below `user0` anyway. linux-msm's `rmtfs`
(BSD-3-Clause) has this mode (`-r`: files read into a shadow buffer, writes kept there); it speaks
QRTR, so it needs a port to the 3.4 kernel's IPC router sockets, or a server is written for the
project. What the RAM copy starts from (BB10's backing files, read-only, or nothing) depends on
what the modem asks for, which T1 shows. R1 is not needed for the first data test (upstream's
data ran without one); it is needed before data is on by default.

**Calibration check (C):** issue #42 asks for the calibration partitions to be byte-identical
before and after. BB10 itself writes `cal_work0` all the time, so the comparison is made within
one Linux run: a read-only script hashes every sector below `user0` (the RIM partition table,
`nvram0`, `cal_work0`, the unnamed per-phone region, `dmi0`, `os0`, `os1`, `radio0`; about
1.4 GiB) from the whole-disk node `mmcblk0`, before the RIL starts and again before the phone
goes back to BB10. The hashes stay in RAM on the phone; the script prints `same`, or the names of
the ranges that changed, never a hash (a hash of per-phone data identifies the phone). The boot
areas are permanently write-protected and are not part of the user area.

### Steps

Each step is its own change and pull request. "Writes to the modem" means anything sent on a
modem channel or written to memory the modem shares; every such step needs the maintainer's
approval before it runs on the phone.

| Step | What | Needs from the phone | Writes to the modem; risk to its storage and calibration | Effort (guess) |
|---|---|---|---|---|
| T0 | Bring upstream's tools/modem-sim into this fork as it is, with its host test in CI; ask upstream for the modem series and the RIL, or wait for them | nothing | none | hours |
| T1 | Read-only baseline: `bb10-sim-status.sh` (SIM present and ready, registration, data connected); three `modem-probe --headers` snapshots on BB10, one after airplane mode on and off; the handoff to the test kernel with `q20init.halt` and the eMMC registered read-only (`q20_emmc=on`); `modem-probe --headers` at 10 s, 300 s and 1800 s, `qmi-query channels`, `compare` and `inventory`; a dry run of check C | SIM in, BB10 root over SSH, the test kernel, USB serial, about 45 minutes | none: reads only. The `--locks` read of the SFPB has the caveat the probe's README gives | one phone run |
| T2 | `qmi-query query`, six fixed status questions on `DATA5_CNTL`: this fork's phone, SIM and kernel answer as upstream's did | as T1 | yes: QMUX on one channel, only CTL client allocation and release and five status questions; nothing persists. A malformed frame could upset the modem until the next BB10 start | one phone run |
| T3 | Kernel K1 and K2 ported from upstream, test configuration, off by default | nothing (build and host tests) | none until booted with the boot words | days after publication |
| T4 | Android: the RIL in the device tree, `Q20_WITH_TELEPHONY=true` in a dev build, LineageOS's `apns-conf.xml`, `ueventd` and SELinux entries for `/dev/smdcntl*`, mobile data off by default, `config_voice_capable` still false | nothing | none | one to two weeks |
| T5 | Data on the phone: signal bars, a data connection, ping, DNS, a web page; data off and on; across standby; 30 minutes; check C at the start and at the end | SIM with a data plan (traffic is charged), approval | yes: QMUX through the allow-list, the A2 BAM pipes and their power vote. No message that persists; RMTFS unanswered, as today | two or three phone runs |
| T6 | K3 and R1: IPC router adoption and the RMTFS server in RAM, after T1's evidence | as T5 | yes: IPC router control messages and RMTFS answers; writes kept in RAM only; check C must stay `same` | two to four weeks |
| T7 | SMS: receive first (someone sends one to the phone), then one sent to a number the owner of the SIM chooses; messages delivered to Android and never stored in the modem or on the SIM | as T5, a second phone, approval for each message sent | yes: WMS through the allow-list, with `q20_modem_allow=` naming SMS | one to two weeks after T5 |
| T8 | Calls: voice signalling and call audio (upstream 0124 to 0128, and the earpiece path of #40); the message for the phone at the head (below) before any call at the ear; one call to and one from a number the owner chooses | as T7, approval for each call | yes: VOICE through the allow-list, and the state of the antenna (not persistent) | weeks |
| T9 | Release: telephony in the standard flavour only after T5 has been stable for days, T6 is in, and check C has stayed `same` | | | |

GPS comes after T6, on the same IPC router link ([gps.md](gps.md)). Emergency calls stay out of
every step: no emergency number is ever dialled for a test, and the documentation keeps saying
that Android on this phone cannot make emergency calls until a verification plan that dials none
has been written and passed.

### Identifiers that must never be logged or committed

None of these may appear in a commit, an issue, a pull request, a log kept in a file, or a message
between developers: the IMEI and IMEISV, the MEID or ESN, the BlackBerry PIN and serial numbers;
the IMSI, the ICCID and the SIM's phone number (MSISDN); the operator name, MCC and MNC as the
modem or the SIM report them; cell identities, area codes, physical cell IDs and channel numbers;
the IP addresses, gateway and DNS servers the operator assigns, the APN name and its credentials;
SMS content and the sender, recipient and service centre numbers; called and calling numbers;
hashes of per-phone eMMC ranges. Where they can leak: QMI answers (DMS, UIM, NAS, WDS, WMS,
VOICE), the kernel driver's log (it prints service, message number and length only), Android's
radio log (`logcat -b radio`), `dumpsys telephony`, bug reports, and screenshots of Settings. The
probes print words and small numbers only; every step's report is read for these values before
it is shared.

### What this plan needs decided

- Upstream's answer: on 2026-12-11 the maintainer asked on
  [#42](https://github.com/meowingwhitey/bb2droid/issues/42) whether the modem patches and the RIL
  will be pushed. Until then nothing of theirs is rebuilt here.
- A SIM: there was none on 2026-12-11; the tests that need one were planned in ["Tests with a
  SIM"](#tests-with-a-sim-t5-t7-t8). Whether its plan may be used for data, an SMS and a call is
  asked again when one goes in.
- Approval for T2, and later for each of T5 to T8, before it runs.

### Without a SIM card

The test phone had no SIM card until 2026-12-28. What each early step still says without one:

| Read | Meaningful without a SIM? |
|---|---|
| Check C (T1) | Fully: it needs no modem at all |
| `qmi-query channels` (T1) | Yes for the channel states (opened, indexes in range) and for full FIFOs. A count of bytes waiting that does not grow is no sign of a dead modem: without a SIM the modem has little to tell QNX's vanished clients |
| `modem-probe` after the handoff (T1) | Yes for `CRASHED` and `STOPPED`, which it detects from shared memory. A live modem without a SIM may look `ALIVE-IDLE` or `SILENT`: on BB10 no watched value moved in 36 minutes |
| `modem-probe` on BB10 with airplane mode on and off (T1) | Yes: switching the radio makes BB10 talk to the modem, so the inventory still shows which channels BB10 uses for control |
| `bb10-sim-status.sh` (T1) | For the modem and restart state only; the SIM and network objects say "absent" |
| `qmi-query query version` (T2) | Yes, and it is the main answer of T2: the modem serves a new QMI client on this fork's phone after the handoff, and lists its services and versions |
| `opmode`, `caps` (T2) | Yes: operating mode and capabilities do not depend on a SIM |
| `card` (T2) | Yes: the UIM service answers that the card is absent |
| `serving`, `signal` (T2) | They show whether the NAS service answers. Without a SIM the modem may still camp on a cell in limited service and report its network: the MCC and MNC in the output must then not be passed on |

T2 still writes to a channel and still needs the maintainer's approval. Steps T5 to T8 need a SIM.

### Prepared in this fork for the port (T4)

Upstream's code is not published yet (the question was asked on
[#42](https://github.com/meowingwhitey/bb2droid/issues/42) on 2026-12-11). Without rebuilding
it, the Android 11 tree has the wiring the port plugs into, all behind `Q20_WITH_TELEPHONY`,
which stays off; a build without it does not change:

| Piece | Where | What it does |
|---|---|---|
| Product | `lineage_classic.mk` | With the switch: `common_mini_phone.mk` and `aosp_base_telephony.mk` (TeleService, the Dialer, `rild` of `telephony_vendor.mk`, LineageOS's `apns-conf.xml`) |
| RIL | `device.mk` ("Telephony") | Adds the module `libril-q20` and stops the build when `Q20_RIL_DIR` (default `ril/` in the device tree) holds no `Android.bp` or `Android.mk`: Android 11 leaves a missing package out without a word |
| Library path | `telephony/telephony.prop` | `rild.libpath=/vendor/lib/libril-q20.so` (this tree has `PRODUCT_COMPATIBLE_PROPERTY` false, so `rild` reads `rild.libpath` and runs as the `ril-daemon` service of `rild.legacy.rc`), `ro.vendor.q20.telephony=1` |
| Device nodes | `telephony/init.q20.telephony.rc` | `/dev/smdcntl0` to `9` to user and group radio, mode 0660, only when the command line has `androidboot.q20.modem=on` |
| Policy | `telephony/sepolicy/` | The ten nodes labelled `radio_device` (which `rild` may already use), the library path property, `vendor_init`'s chown |
| VINTF | `manifest_telephony.xml` | `android.hardware.radio` 1.1 `IRadio/slot1`, what `libril` serves; no `ISap`, and no `IOemHook` (`DISABLE_RILD_OEM_HOOK` in `BoardConfig.mk`) |
| Feature | `device.mk` | `android.hardware.telephony.gsm.xml` |
| Defaults | `device.mk` | Mobile data and data roaming off after a fresh installation; `config_voice_capable` and `config_sms_capable` stay false (data only) |

Host test: `devices/classic/android-11/device/telephony/hosttest/test_telephony.py`. Not built:
the Android build needs the RIL, and a build of the tree as it is would only show the switch
off.

What the port has to check in upstream's code before T4 is merged:

- **The RIL registers `IRadio/slot1` on every boot of a telephony image**, also when the boot
  configuration leaves the modem path off, and then reports the radio as unavailable. Android 11's
  phone process waits for a declared `IRadio` without a time limit (`RIL.java`,
  `getRadioProxy`), and `rild` loads the library on every boot.
- **Its module is `libril-q20`** (or `rild.libpath` and the test change with it), it lives in
  `Q20_RIL_DIR`, and it needs nothing outside AOSP and the tree (no blob: rule 13 then does not
  apply).
- **Nothing it sends persists in the modem.** Requests Android makes at every boot must be
  answered by the RIL without reaching the modem when the QMI message behind them persists:
  `setPreferredNetworkType` (NAS system selection preference), `setInitialAttachApn` and APN
  profile changes (WDS profiles), `setCdmaSubscriptionSource`, call waiting and forwarding,
  facility locks (SIM PIN) and the SMS routes and storage settings (WMS). The kernel's allow-list
  (K1) refuses them as a second line.
- **The kernel boot words** that switch K1 and K2 on (upstream names `q20_modem=` and
  `q20_modem_allow=`), so that a boot configuration can add them with `androidboot.q20.modem=on`.
- **Its logs** print no identifier of the plan's list.

### Ported on 2026-12-11

Upstream published its code on 2026-12-11 and this fork took it in the same day, with no phone
test (the user's decision: take it as working). What is where:

| Piece | Where | Notes |
|---|---|---|
| Kernel K1, K2 | patches 0160-0168 and 0173-0178 (upstream 0116-0124, 0129-0134), test configuration only | `q20_modem=cntl|data|dataearly`, `q20_modem_allow=wms,voice,mode,ims`; `check-image.py --android --test` items 7, 8g, 8h; the release profile refuses the driver. K3 (IPC router) is not part of it |
| Call voice | patches 0169-0172 (upstream 0125-0128), test configuration only; patch 0179 keeps it out of the release kernel, which has sound here | `q20_audio_voice=on` with `q20_audio=play` |
| RIL | `devices/classic/android-11/device/ril/` (`libril-q20`, upstream's `libq20-ril` under this tree's name) | the sources equal upstream's (`telephony/hosttest` checks it against the 12L copy, whose host test runs the RIL against the simulated modem); `rild.libargs=-d /dev/smdcntl0 -i rmnet0 -l auto`; data held until `setprop vendor.q20.ril.data on` |
| SMS and calls | dev flavour with telephony only: `overlay-telephony-dev/`, `telephony/ril-dev.prop` | as upstream; the kernel still refuses them without `q20_modem_allow=wms,voice` |
| Call audio in Android 11 | `devices/classic/android-11/device/audio/` (earpiece and voice-call paths, `voice.prop`), upstream's two CAF audio HAL patches in `android/lineage-18.1/series.txt` | behind the voice gate, the dev flavour with telephony; see ["Call voice" in audio.md](audio.md#call-voice) |
| Tools | `tools/modem-sim` (data call, NAS reads, `modem-data.sh`), `tools/ims-probe` | host tests in CI |

A telephony image (`BB2DROID_FLAVOUR=dev Q20_WITH_TELEPHONY=true`) needs the test kernel and a
boot configuration with `q20_modem=data` and `androidboot.q20.modem=on` (the second gives the
nodes to the radio user, `telephony/init.q20.telephony.rc`), plus `q20_modem_allow=wms,voice` for
SMS and calls. The fork's boot configurations are written for the release kernel and carry none of
these words ([devices/classic/boot/README.md](../../devices/classic/boot/README.md)).

Upstream's note for users (its `docs/install.md`): before starting Android, set the mobile network
APN on BB10 to the carrier's LTE APN (Settings > Network Connections > Mobile Network > APN). The
modem's LTE attach uses it; with an APN the network does not know, the network refuses LTE and the
phone stays on 3G. No VoLTE, and emergency calls have never been tried.

The checklist above, against upstream's code as published: the RIL waits for `/dev/smdcntl0` in
an inotify watch and keeps the radio unavailable without it (upstream's description; libril
registers `IRadio/slot1` once `RIL_Init` returns); it refuses setting the SMSC and holds data calls
by default (`ril.prop` of upstream). Upstream's also refuses emergency numbers and radio power off
and leaves the network preference alone; this fork's lets all three through since 2026-12-28. Whether every persistent request of the list is answered without
reaching the modem was not checked line by line here; the kernel's allow-list stays the second
line. Not built for Android 11 yet.

### A phone that is updated to a telephony image

Seen on the test phone on 2026-12-28, which had been installed on 2026-12-08 without telephony and
updated since: the SIM card worked and the operator's APN was missing, with "3G" as the preferred
network. Android had taken both from the first image it ever ran and never looked again.

- **APN list.** Android reads `apns-conf.xml` again when `ro.build.id` changes, and all builds of
  LineageOS 18.1 have the same one. The patch for TelephonyProvider looks at the number of the build
  too. APNs added by hand stay.
- **Network mode.** The settings kept the framework's fallback (3G preferred). The patch for
  `PhoneFactory` puts the build's default there once (LTE, 3G and 2G). The menu "Preferred network
  type" now does what it says: the RIL sends the choice to the modem (NAS 0x0033, kernel word `mode`),
  until the modem's next start only, so BB10 keeps its own. LTE alone is refused, because without
  VoLTE the phone could make no call then.
- **Symbol.** The status bar shows LTE, 3G or E all the time (`always_show_data_rat_icon_bool` in
  `overlay-telephony/`), also without mobile data. A call moves the phone to 3G, since there is no
  VoLTE; on the test phone it was back on LTE 12 seconds after the end.

### Tests with a SIM (T5, T7, T8)

For when a SIM goes in. Each run starts on BB10 with part B of T1 (the SIM present and ready,
registered, BB10's data connected for T5) and check C's `save` right after the handoff, and ends
with check C's `compare` before going back to BB10; `changed` stops all modem work. Each run is
read for the plan's identifiers before anything is passed on: Android's Settings, `dumpsys
telephony.registry` and the radio log show the operator, the number and the cell, so the report
holds state words and counts only.

| Test | Steps | Pass | Stop |
|---|---|---|---|
| T5 data | Dev image with telephony and the modem words; signal bars in the status bar; switch mobile data on (it is off after installation); `ping -c 20` to a fixed public address, a name lookup, one HTTPS page; one download of about 10 MB; data off, then on; screen off for 10 minutes, then the same ping; 30 minutes with data on | Bars shown; data connected and the mobile network validated; no ping lost; the page loads; after off and on the network comes back within a minute; after standby the ping works; check C `same` | The modem goes into reset (the kernel log of K2, or the radio unavailable); a message refused by the allow-list that data needs; check C `changed`. Data volume per run under about 50 MB, on the SIM's plan |
| T7 SMS, receive | Someone sends one short message without personal content to the phone | It shows in the messaging app; nothing is stored in the modem or on the SIM (the RIL's route setting, checked in its code) | The message stays in the modem or on the SIM; check C `changed` |
| T7 SMS, send | One message to a number the owner of the SIM chooses, with approval for that message | Delivered (the recipient confirms) | Any failure: report the RIL's error word only |
| T8 calls | With the earpiece path of #40 and the message for the phone at the head: one call to and one from a number the owner chooses, with approval for each; audio both ways on the earpiece and on the speaker; the screen goes off at the ear; hang up from each side | Both calls connect, audio both ways, the screen and the antenna state follow the proximity sensor | No audio, a call that does not end, the state not sent. Never an emergency number |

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
  (PIL), `modem-8960.c`, and since patch 0096 `/dev/reset_modem`. `smd.c` must stay unset-up:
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
  - BB10 tells the modem when the phone is held at the head; see
    [The phone at the head](#the-phone-at-the-head). Until 2026-12-28 this page said that BB10
    lowers the transmit power from the proximity sensor (upstream ce4a40c). On the Classic it does
    not.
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
not be dialled for testing.

Since 2026-12-28 this fork's RIL dials an emergency number like any other number and leaves it to
the modem to recognise it, as vietsman's fork does (commit 658dc84); before, it refused them. A
phone that can call should not turn away the one call that matters. It has been tried with the
simulated modem only, never on a network, and never will be. The documentation has to keep saying
plainly: **do not rely on this phone for emergency calls while Android runs.** Without a SIM, or
with no network of the SIM's operator, nothing is known at all.

### The radio on and off

A modem that has just started reports the operating mode 5, "shutting down", and searches for no
network until somebody sets a mode. BB10 sends 0 (online) to turn the radio on, from whichever
mode, and 1 (low power) to turn it off (`modemctrl_SetRadioOn()` in `qct_rrm`, read on 2026-12-28).
When Android takes over before BB10 has done that, the SIM is read and everything else looks
right, but there is no network: seen on this fork's phone on 2026-12-28, in the start that follows
an update.

So the RIL sets the mode to online itself when Android asks for the radio (`radio_power()` in
`q20-ril.c`, property `ro.vendor.q20.ril.power=on`). The kernel lets it through with the word `mode`
in `q20_modem_allow=` (upstream's patch, 0174 here, which allows low power too); the modem does not
keep it when it starts again.

**Airplane mode leaves the modem on.** On 2026-12-28 the RIL sent low power when airplane mode was
turned on, right after it had ended the data call. The modem answered with success and then stayed
online, registered on LTE with the same signal. From then on it refused every data call (call end
reason 3, no service), and "online", sent again from another client, got no answer in ten seconds.
Nothing on Android's side brought it back; the phone had to restart. What BB10 does besides, or
whether ending the data call just before is the trouble, is not known.
So low power is not sent any more. Airplane mode ends the data call and tells telephony that the
radio is off, and turning it off tells it that the radio is on, which sets mobile data up again.
Meanwhile the modem stays connected to the network. On the phone Android went to "radio off" and back
this way the same evening, without a SIM card in it; that mobile data comes back has run with the
simulated modem only.

Android sends one "off" every time its telephony connects, before it has looked at anything; that
one is not passed on, so a modem that BB10 left online keeps its network.

### The SIM's PIN

A SIM with its lock on asks for the PIN after every start of the modem, so after every start of the
phone. Until 2026-12-28 only BB10 could ask: Android had no way to send a PIN, and the RIL left a
locked SIM locked.

Android asks for it itself now, on its lock screen, as any Android phone does: `pin_request()` in
`q20-ril.c` sends the PIN, the PUK with a new PIN, a change of the PIN, and the lock turned on or
off (Settings > Security > SIM card lock), as UIM messages 0x0025 to 0x0028. Their fields were
checked against the tables in BB10's own `libqmi_uim.so`. The kernel lets them through with the
word `pin` in `q20_modem_allow=` (patch 0219).

A wrong PIN costs one of three tries, a wrong PUK one of ten, and the card counts them itself. So:

- Only what the user typed is sent, once. Nothing is sent again after an error or without an
  answer, and the PIN is not kept for the next start.
- A code of another shape (not 4 to 8 digits, a PUK not of 8) is refused by the RIL and again by
  the kernel, before the card could count it.
- No code goes to a log. The log has the kind of request, its result and the tries left.

A PIN typed in BB10 before Android starts still counts: the SIM stays unlocked over the handoff.

A SIM can restart while the phone runs, for one because its operator asks for it, and its lock is on
again then. The modem keeps the PIN it was given and opens the lock itself, on 2026-12-28 about two
seconds later. So the RIL reports a lock that comes back on a card that was ready only when it is
still there after six seconds (`read_card_settled()`).

Not offered: fixed dialling and call barring (`SET_FACILITY_LOCK` other than the SIM's lock).

### The phone at the head

Read in BB10's radio stack on 2026-12-28 (`qct_rrm` and its libraries, from a backup of the
phone's own `radio0` and `os0`; nothing of them is in this repository).

BB10's *Head Detection Service* watches the audio device and the proximity sensor and sends the
modem one of a few antenna states. The message is 0x0010 of BlackBerry's own QMI service 0xE3,
with one TLV (0x01) that holds the state in 32 bits:

| Sound of the call | Sensor | State |
|---|---|---|
| earpiece | covered | 1 |
| earpiece | free | 0 |
| loudspeaker, headset, no call | any | 0 |

Hearing-aid mode (4, 5) and phones sold for India (6, 7) have states of their own. What the modem
does with a state is in its firmware and was not looked at. The service that BB10 calls SAR is
another one: on the Classic it sends the states of a mobile hotspot, never one from the proximity
sensor.

Android does the same with the states 1 and 0. Android turns the proximity sensor on only while a
call's sound is in the earpiece, so the RIL reads two files of the kernel's `q20-prox` twice a
second during a call (is the sensor on, is it covered) and sends the state when it changes, and 0
at its start and at the end of the call (`head_worker()` in `q20-ril.c`). The kernel lets this one
message through with the states 0 and 1 only, and only with the word `head` in `q20_modem_allow=`
(patch 0218). Hearing-aid mode and the hotspot states are not sent.

### 6. The shared modem link and GPS

The GNSS engine is inside the modem (GPS study on the `hw/gps` branch). Location reaches Android
through the same modem link: most likely QMI LOC over the IPC router, possibly NMEA on a
`GPSNMEA` channel. So the IPC router adoption below serves both items, and GPS should be built
on the same kernel transport rather than a second one. The `--headers` evidence and the inventory
help the GNSS probe too: an IPC router server announcement for service 0x10 (LOC) names the
location service directly.

## Recommended path

Replaced on 2026-12-11 by the [plan](#plan-for-android-11-2026-12-11) above. The steps this
study first proposed (status, SMS, data, voice, in that order, with the transport and the RIL
written here) were overtaken by upstream's work: upstream did data first, and the plan ports its
kernel transport and its RIL instead of writing them again. What the study says about the
risks of each part still holds.

## Risks

- **A write upsets the modem.** Every step from 1 on writes into memory the modem shares. A
  malformed packet or a forbidden message can crash the modem; it then stays down until BB10
  restarts. Mitigation: allow-lists, a simulated modem in the host tests (upstream's
  `fake_modem.py`), one change at a time.
- **Calibration and EFS.** Some QMI messages persist settings, and an RMTFS server could write
  the modem's storage. Mitigation: per-message allow-list; never serve RMTFS writes; the eMMC
  write fence already refuses `cal_work0` and `radio0`.
- **RF exposure.** BB10's message for the phone at the head is sent under Android too, see
  [The phone at the head](#the-phone-at-the-head). Its messages for a mobile hotspot are not.
- **Memory.** The A2 BAM may write into RAM that QNX used and Linux now owns (question 4).
- **Emergency calls** cannot be relied on at any intermediate step.
- **One phone, one SIM.** Everything beyond step T1 of the plan needs a SIM card in the test
  phone, and data, SMS and calls are charged to its plan.
- **Identifiers.** The modem holds the IMEI and the SIM holds the IMSI, ICCID and phone number;
  QMI answers and indications carry them and the cell identity. Every tool prints framing and
  state words only, and no such value goes into a file, a log or the repository.

## Hard constraints

These bind every tool and patch for this item:

1. Never write NV items or the EFS, and never anything that persists in the modem (calibration,
   IMEI, profiles, preferences).
2. Never reset, restart, reload or shut down the modem: no SMSM reset, no subsystem restart, no
   PIL, no `/dev/reset_modem` (patch 0096), no `MSS_RESET` write.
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
- **Patch 0096**: `CONFIG_MSM_RESET_MODEM` off in the three configurations, kept off by
  `check-image.py` and `check-android-config.py`.

Host tests: the modem-probe host test gains QMUX and IPC router packets that wrap around the end
of a FIFO, AT text, an unknown framing, a reader stopped inside a packet and words not read, all
with planted identifiers, and checks that without `--headers` the script reads no FIFO word and
with it only words of unread bytes.

## Step T1 on the phone

Read-only from start to end: nothing is sent to the modem, nothing is written to shared memory or
to the eMMC. Three states, in this order: Android as it runs now (a dev image on the test
kernel, such as release-final3), then BB10, then the test kernel's shell after a new handoff.
Run everything from the repository root of a checkout that has `tools/modem-sim/out/qmi-query.uue`
and `qmi-query.sha256` (`bash tools/modem-sim/build.sh`, which needs `uuencode`). Keep raw output
on the computer and read it before passing anything on: the identifiers of the plan's list must
not leave it. Do not keep a terminal or a serial watcher open on the port while a script uses it.

**A. Android (root shell on USB serial, `androidboot.q20.usb=acm`).** The port is
`/dev/serial/by-id/usb-BlackBerry_Classic_Q20LINEAGE-if00` on Linux. Android has no `/tmp`, so
both scripts copy into `/data/local/tmp`.

```sh
P=/dev/serial/by-id/usb-BlackBerry_Classic_Q20LINEAGE-if00
python3 -I tools/cal-check/serial-cal.py --port $P --dir /data/local/tmp check
python3 -I tools/cal-check/serial-cal.py --port $P --dir /data/local/tmp save
python3 -I tools/cal-check/serial-cal.py --port $P --dir /data/local/tmp compare
python3 -I tools/cal-check/serial-cal.py --port $P --dir /data/local/tmp forget
python3 -I tools/modem-sim/serial-query.py --port $P --dir /data/local/tmp
# five minutes later, once more:
python3 -I tools/modem-sim/serial-query.py --port $P --dir /data/local/tmp
```

| Command | Prints | Stop when |
|---|---|---|
| `cal-check check` | `CALCHECK check size and type ok (30777344 sectors, MMC)`, `check state=/mnt/q20-cal-check.sums fs=tmpfs`, `no saved state` | any `CALCHECK FAIL`: the node is not this phone's eMMC, or there is no RAM file system; run nothing else of check C |
| `save`, then `compare` at once (the dry run) | `saved 8 ranges, 2883584 sectors, in <n> s`, then `same (8 ranges, ...)`. One pass reads about 1.4 GiB | `changed <names>` or `FAIL`: something writes below `user0`, or the reads are not stable; stop all modem work and report the names |
| `serial-query.py` (no `--approved`: only `channels`) | `QMIQ smem layout=recognised`, 14 `QMIQ channel name=...` lines (ten `DATAn_CNTL`, then `IPCRTR`, `DS`, `DATA1`, `DIAG`) with `apps=` and `modem=` states, bytes waiting each way, `from_modem_full=`; last `QMIQ RESULT rc=0 ok` | `rc=3 open_failed` (no `/dev/mem`: not the test kernel), `rc=4 smem_not_recognised`, or a `DATAn_CNTL` whose `modem=` is not `opened`: report and do not go on to T2 |

What the two `channels` runs mean: a `from_modem_waiting` that grows between them on a
`DATAn_CNTL` shows a modem that is alive and still sends indications to the vanished QNX clients;
`from_modem_full=yes` means that channel's FIFO is full (expected after a while, not harmful).
`apps=opened` with `to_modem_waiting=0` is QNX's half, frozen. `IPCRTR` states and bytes waiting
say whether the modem uses the IPC router link after the handoff (step K3, R1).

Then go back to BB10 (restart from Android).

**B. BB10, root over SSH (`BB2DROID_SSH`, for example `tools/host-run/devmode-root.py`).**

```sh
S=tools/modem-sim/bb10-sim-status.sh
"$BB2DROID_SSH" 'sh -s check' < $S
"$BB2DROID_SSH" 'sh -s' < $S
"$BB2DROID_SSH" 'sh -s watch 3 60' < $S
```

`check` lists which status objects exist; the reads print `SIMSTAT <object> <attribute>=<value>`
lines: SIM card and application state, PIN state, power, technology, service, signal bars,
roaming, data connections, modem and restart state. The tool masks identifiers, but it prints
small numbers and short words as they are, so the **MCC, the MNC and network or operator names
appear in clear**: report only the state words (SIM present and ready, PIN on or off,
registered, technology, data connected, bars), never those values. Stop for T2 (not for T1) when
the SIM is absent, locked, or its PIN is on.

Then the reference snapshots of the modem: steps 2 to 6 of ["How to test on the
phone"](#how-to-test-on-the-phone) below (`modem-probe.sh check`, `trust`, three
`read --headers` snapshots, the second right after airplane mode on and off, and `inventory`).
For the checksum, use the `physmem-read` that the release installed (`cksum` of the release's
copy). Stop when `check` does not print `awk self-test ok` or `trust` does not end with `rc=0`.

**C. The test kernel's shell after a handoff.** `modem-probe.sh` cannot run under Android: it
reads with `devmem ADDR 32`, Android's toybox has no such form (and no busybox), and the serial
runner copies into `/tmp`. Hand over from the BB10 boot of part B, as steps 7 and 8 below say,
with a boot configuration made from `devices/classic/boot/development-emmc.json` in which
`q20_emmc=rw` becomes `q20_emmc=on` (the eMMC read-only, for check C) and ` q20init.halt` is
appended, the test kernel of the release, and no ramdisk. The shell's port appears under
`/dev/serial/by-id/`. Then, in this order:

```sh
T=/dev/serial/by-id/<the test shell's port>
python3 -I tools/modem-probe/serial-run.py --port $T --at 10,300,1800 --locks-first --headers \
    | python3 -I tools/modem-probe/decode.py --label linux -o tools/modem-probe/out/linux.json
python3 -I tools/modem-sim/serial-query.py --port $T
python3 -I tools/cal-check/serial-cal.py --port $T check
python3 -I tools/cal-check/serial-cal.py --port $T save
python3 -I tools/cal-check/serial-cal.py --port $T compare
```

then steps 9 and 10 below (`compare` against the BB10 snapshots, `inventory`), and back to BB10
with `reboot -f` typed in the shell (or `serial-query.py --then-reboot`). Stop and report when
the verdict is `CRASHED` or `STOPPED`, when `qmi-query channels` shows a `DATAn_CNTL` not
`opened` on the modem's side, or when check C prints anything but `same`.

**Report** (to whoever coordinates the phone tests): the verdict, the inventory's summary lines
and channel list, the `channels` states of both runs in part A and the one in part C (names,
states, bytes waiting), check C's `same` or changed names, and the state words of part B. None
of these hold identifiers by construction except part B's raw lines; read everything first.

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
  ([RFC series on LKML](https://lkml.iu.edu/hypermail/linux/kernel/2107.2/04749.html),
  [pmaports merge request 1607](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/1607)).
- The Replicant project's [QMI-RIL notes](https://redmine.replicant.us/projects/replicant/wiki/QMI-RIL)
  and scintill's [ril_ofono](https://github.com/scintill/android_frameworks_opt_telephony_ril_ofono):
  earlier open RIL work on Qualcomm modems (options B and C).
- The GPS study and GNSS probe on the `hw/gps` branch of this fork, for the location side of the
  shared modem link.
- meowingwhitey and the bb2droid authors, for the phone results on
  [#42](https://github.com/meowingwhitey/bb2droid/issues/42) and
  [#40](https://github.com/meowingwhitey/bb2droid/issues/40) that the plan builds on: QMI answered
  after the handoff, the QMUX channel driver, the A2 BAM-DMUX takeover and the QMI RIL.
- linux-msm's [rmtfs](https://github.com/linux-msm/rmtfs) (BSD-3-Clause): the remote file system
  server whose read-only mode keeps the modem's writes in RAM, the model for step R1.
