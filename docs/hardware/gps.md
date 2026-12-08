<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# GPS (GNSS) on the Classic: feasibility study

State: **not working**, upstream issue
[#42](https://github.com/meowingwhitey/bb2droid/issues/42) (modem: data, SMS, calls, GPS). Written
2026-12-08 for Android 11 (LineageOS 18.1) on the Classic SQC100-1 with BB10 10.3.3.3216. Nothing in
this page has been run on a phone yet; every statement carries its evidence and a confidence, and
guesses are marked as guesses.

## In short

The Classic has no separate GPS chip as far as every available source shows: the GNSS receiver is
the gpsOne engine inside the MSM8960's modem subsystem, fed by the radio transceiver (high
confidence). Android can only reach it through the modem, so GPS waits for the modem link of
item 8 (telephony). How BB10 talks to that engine is **not known**: Qualcomm's QMI LOC over the IPC
router is the most likely, but a BlackBerry protocol on a channel of its own is possible, and one
cheap read-only experiment on BB10 settles it (["How to test on the phone"](#how-to-test-on-the-phone)).
If the answer is QMI LOC, the recommended path is a small open QMI LOC client that turns the
modem's position and NMEA reports into NMEA for an NMEA-reading GNSS HAL adapted from the
emulator's (`android.hardware.gnss@2.0`, Apache-2.0, already in the LineageOS 18.1 tree), with no
proprietary `loc_api`. Without a SIM card a standalone fix should work (slow first fix); XTRA
assistance data downloaded over Wi-Fi would make it fast. Rough effort after the modem link works:
one and a half to three months of part-time work (guess).

## What exists today

| Where | What | Source |
|---|---|---|
| Kernel, built configuration | `CONFIG_MSM_SMD=y` with the default-on clients `MSM_SMD_NMEA` (`/dev/nmea` on the `GPSNMEA` channel), `MSM_SMD_TTY` (`/dev/smd27` is `GPSNMEA` too), `MSM_SMD_PKT` and `MSM_SMD_QMI`; the IPC router (`MSM_IPC_ROUTER`, `MSM_IPC_ROUTER_SMD_XPRT`) is off | `kernel.config` of the three Q20 configurations; `arch/arm/mach-msm/Kconfig`, `smd_tty.c` of the patched tree |
| Kernel, board | `smd.c` is compiled but never set up: the board registers no `msm_smd` device, because setting it up writes the applications processor's SMSM state word (which the modem watches) and allocates every channel of every edge. So every SMD client above fails its open with `-ENODEV` (`smd_named_open_on_edge` checks `smd_initialized`); opening `/dev/nmea` cannot reach the modem | `board-q20.c`, `smd.c`, `qdsp6v2/apr_tal_q20.c` (patch 0074) |
| Kernel, one adopted channel | Patch 0074 shows how one SMD channel BB10 left open (`apr_audio_svc`, to the audio DSP) can be used without `smd.c`: read the channel table, check both halves are `OPENED`, then write only the FIFO, the indexes and flags `smd.c` writes for an open channel, and one interrupt bit. The same technique applied to a modem channel is item 8's work, and it is a write to the modem's shared memory | `qdsp6v2/apr_tal_q20.c` |
| Read-only check | [`tools/modem-probe`](../../tools/modem-probe/README.md) reads the SMD channel table and both half-channel headers of each channel (never a FIFO) on BB10 and after the handoff, and prints channel names from a fixed list that includes `GPSNMEA`, `IPCRTR` and the `DATA<n>_CNTL` ports. Its results on a phone are not in the repository; [docs/status.md](../status.md) says that on BB10, without a SIM, no watched value changed in 36 minutes | |
| Android device tree | No GNSS HAL and no `gps.conf`; `ueventd.classic.rc` keeps `/dev/smd*` and `/dev/qmi*` closed on purpose | `devices/classic/android-11/device` |
| LineageOS 18.1 tree | `hardware/interfaces/gnss` 1.0 to 2.1 (the 1.0 default implementation wraps a legacy `gps.h` HAL; 2.1's is a mock); `device/generic/goldfish/gnss`, the emulator's `android.hardware.gnss@2.0` service, which parses NMEA from a file descriptor; `hardware/qcom/gps/msm8960`, Qualcomm's open location engine for this SoC, which loads the proprietary `libloc_api_v02.so` (QMI LOC) or `libloc_api-rpc-qc.so` and does nothing without one | read in the tree |

## The questions

### 1. Is the GNSS in the modem, or a separate chip?

**In the modem: high confidence.**

- The MSM8960 integrates the gpsOne Gen 8A GNSS baseband (GPS and GLONASS) in its modem
  subsystem; Qualcomm announced GPS with GLONASS for Snapdragon S4
  ([Qualcomm, 2011](https://www.qualcomm.com/news/onq/2011/12/gps-and-glonass-dual-core-location-your-phone)).
  Spec listings of the Classic give "GPS, A-GPS, GLONASS", which matches that engine.
- No separate receiver appears anywhere in BB10's own description of the board
  ([docs/research/hardware-inventory.md](../research/hardware-inventory.md)): the per-board I2C table
  BB10 carries lists touch, sensors, cameras, NFC, SlimPort, audio, charging and temperature parts
  but no GNSS part; the two UARTs in use are the debug console (GSBI9) and Bluetooth (GSBI6); none
  of the named pins of the decoded `hwioconfig` table belongs to a GNSS chip (eight pin IDs are
  still unnamed). A standalone receiver (such as
  the Broadcom parts some phones of that time used) would need a UART or I2C/SPI bus, a reset and
  an interrupt line, and a BB10 driver to go with them.
- BB10's public location API uses gpsOne vocabulary: fix types "MS-based", "MS-assisted",
  "autonomous" and "cellsite", a "PDE URL" (Position Determination Entity, the CDMA gpsOne server)
  and an "SLP URL" (SUPL) (`location_manager.h` and the strings of `liblocation_manager.so.1` in
  the BB10 Native SDK 10.3.1 target). This is the language of Qualcomm's engine, not of a
  standalone receiver.
- The RF side: in the BlackBerry Z10 (same SoC, same BB10 generation) iFixit identified a Qualcomm
  RTR8600 transceiver "with GPS"
  ([iFixit Z10 teardown](https://www.ifixit.com/Teardown/BlackBerry+Z10+Teardown/13445)). No
  teardown of the Classic naming its transceiver was found; that it is a Qualcomm transceiver with
  a GNSS input (RTR8600 or WTR1605L family) is a **guess**. Either way the antenna signal ends in
  the modem.

### 2. How does BB10's location stack talk to it?

**Not known: low confidence in any single answer.** What is known:

- Applications reach BB10's location manager through PPS: `/pps/services/geolocation/control` and
  `/pps/services/geolocation/status` (strings of `liblocation_manager.so.1`, SDK). The system
  program behind them is not in the SDK, and the copies of BB10 programs this project holds
  (`local/stock`: `libc.so.3` and two boot programs) contain nothing about location.
- The audio path shows that BB10 uses at least one of Qualcomm's modem-side service interfaces
  (it drives the codec through the modem's CSD layer, hardware inventory). That makes Qualcomm's
  usual interfaces more likely than a wholly separate protocol, nothing more.

The candidates, each with how the experiment of this page would show it:

| Candidate | What it would look like | Likelihood (guess) |
|---|---|---|
| QMI LOC (Qualcomm location service, "v02") over the IPC router | the `IPCRTR` channel moves when a fix starts and once per fix report | most likely |
| A BlackBerry protocol on a channel of its own | a channel with a name `decode.py` does not print moves with the fix | possible: BB10's radio software is BlackBerry's build of the modem firmware |
| QMI LOC or QMI PDS over a QMI control port (QMUX) | a `DATA<n>_CNTL` channel moves with the fix | less likely on this generation |
| NMEA sentences on `GPSNMEA` | `GPSNMEA` moves once a second during a fix | possible, but only as an output: something else has to start the engine |
| AT commands on `DS` | `DS` moves with the fix | unlikely |

### 3. Is it reachable from Linux after the handoff, without restarting the modem?

**Probably, but unproven, and it depends entirely on item 8.**

- The modem keeps running through the handoff ([docs/status.md](../status.md)); the channels stay
  as BB10 left them, `OPENED` on the modem's side.
- To ask the GNSS engine for a fix Linux must write to the modem: a request on whichever channel
  question 2 identifies. Reading alone is not enough, even for NMEA: no client has started a fix
  after the handoff, so the engine is idle (unless BB10 left one running, see "Risks").
- If the channel is `IPCRTR`, Linux has to join an IPC router link the modem believes is still
  served by QNX: QNX's ports and QMI clients are still registered there. What the modem does when
  a new IPC router says hello on that link (forget QNX's ports and continue, or treat it as an
  error) is not known; it is the same question item 8 has to answer for every QMI service. **Guess:**
  the modem resets its view of the link and continues, as the msm-3.4 IPC router does on its side.
- Restarting the modem to get a clean state is not allowed in this project (it would need the
  modem's firmware loaded and authenticated by Linux, and risks its calibration), so every step has
  to work with the modem as BB10 left it.

### 4. Which open options exist for Android 11's GNSS HAL?

| Option | What it is | Proprietary parts | Fits the Classic? |
|---|---|---|---|
| A. NMEA HAL from the emulator | `device/generic/goldfish/gnss` (`android.hardware.gnss@2.0`, Apache-2.0) reads NMEA from a file descriptor and reports locations and satellites; its source is a qemu pipe, which becomes a pipe or a socket from a helper, or `/dev/nmea` | none | yes, as the Android side of every open path. It reports what NMEA carries (position, speed, bearing, satellites, accuracy from HDOP), not raw measurements |
| B. Own QMI LOC client | a small daemon that opens a QMI LOC client, registers for position and NMEA reports, starts and stops fixes, injects time and XTRA, and writes NMEA for option A. The message layout is public through libqmi's service description ([libqmi LOC](https://www.freedesktop.org/software/libqmi/libqmi-glib/latest/qmi-loc.html), LGPL-2.1) and the QMI encoding through [linux-msm/qmic](https://github.com/linux-msm/qmic) (BSD-3-Clause) | none | yes, if question 2 answers QMI LOC. The msm-3.4 kernel offers the IPC router as `AF_MSM_IPC` sockets (address family 27, `include/linux/msm_ipc.h`); mainline tools such as [linux-msm/qrtr](https://github.com/linux-msm/qrtr) use `AF_QIPCRTR` (42), so only their message code carries over, not their socket code |
| C. libqmi itself | libqmi and `qmicli` speak QMI LOC over QMUX character devices, and ModemManager turns it into locations (used with [gnss-share](https://gitlab.postmarketos.org/postmarketOS/gnss-share) on postmarketOS phones) | none | partly: it needs GLib, which Android lacks, and a QMUX character device (`smd_pkt` on a `DATA<n>_CNTL` channel), which only works if the modem offers LOC there (question 2). Good for a quick proof from a Linux shell, not for the Android build |
| D. Qualcomm's engine with blobs | `hardware/qcom/gps/msm8960` (open) plus `libloc_api_v02.so`, `libqmi_cci.so` and their companions from another MSM8960 phone, wrapped by `android.hardware.gnss@1.0-impl` | yes, not redistributable; supplied by the user in `local/` like the GPU driver | possible, as most MSM8960 LineageOS phones do it. Needs the IPC router socket as well, and the QMI LOC version the blob expects has to match BlackBerry's firmware (unknown). Against the aim of this item |
| E. No GNSS: network location | location from Wi-Fi access points through a network location provider (for example microG's UnifiedNlp) | none in the phone | works without the modem at all, coarse, needs a network. A fallback, not GPS |

### 5. Assistance data, and what works without a SIM card

- **Standalone (autonomous) fix:** the gpsOne engine computes a position from the satellites alone;
  no SIM and no network are needed. First fix from cold: typically minutes, worse indoors. BB10's
  own API offers "autonomous" as a fix type, so the engine is built with it (high confidence that
  it exists; untested on this phone).
- **Time and position injection:** QMI LOC accepts the current time (from NTP over Wi-Fi) and a
  coarse position (from Wi-Fi location); both shorten the first fix. Needs a working QMI LOC client.
- **XTRA:** Qualcomm's predicted-orbit file, downloaded over HTTP and injected through QMI LOC. The
  MSM8960 configuration in the LineageOS tree names XTRA version 2 files
  (`hardware/qcom/gps/msm8960/etc/gps.conf`). Whether Qualcomm still serves those files is not
  verified; GrapheneOS runs a cache of Qualcomm's assistance data
  ([GrapheneOS servers](https://grapheneos.org/articles/grapheneos-servers)). Works over Wi-Fi
  without a SIM. **Guess:** the most useful assistance for this phone.
- **SUPL (MS-based, MS-assisted):** the modem's SUPL client talks to a SUPL server over a data
  connection. Without a SIM the modem has no data connection of its own; whether it accepts one
  provided by the applications processor (QMI LOC's data connection requests) on BlackBerry's
  firmware is not known. Not worth the effort before a standalone fix works.
- **Network location** (option E) needs no modem and no SIM.

## Recommended path

Ordered; each step depends on the one before. Effort figures are guesses for one person part-time.

| Step | What | Depends on | Effort |
|---|---|---|---|
| 1 | Settle question 2 on BB10 with the read-only experiment of this page (`tools/gnss-probe`, `tools/modem-probe`), and copy BB10's location programs into `local/stock/` to run `gnss-report.py markers` on them | nothing but the phone | an hour or two on the phone |
| 2 | Item 8: the modem is alive after the handoff (`tools/modem-probe` verdict), and a way to use the channel step 1 found from Linux without `smd.c`'s full setup, as patch 0074 does for audio; the IPC router on that channel if it is `IPCRTR`; a remote file system service kept in RAM (issue #42) | item 8 (docs/hardware/telephony.md on its branch) | item 8's |
| 3 | A one-off proof from the Linux test shell: open a QMI LOC client, ask for the engine's state and version, register for reports, start one standalone fix outdoors, stop it. A small C test program in the test initramfs, behind a command-line switch, off by default | step 2 | 2 to 3 weeks |
| 4 | The QMI LOC daemon of option B (start and stop on demand, NMEA out, time injection, careful logging) | step 3 | 2 to 4 weeks |
| 5 | The Android side: option A's HAL adapted to read from the daemon, init service, SELinux policy, `ueventd` rules, location overlay, the hardware test app | step 4 | 1 to 2 weeks |
| 6 | XTRA download and injection over Wi-Fi; then perhaps SUPL | step 5 | 1 to 2 weeks |

If step 1 finds a BlackBerry protocol instead of QMI LOC, steps 3 and 4 become reverse
engineering of that protocol from BB10's programs: months, and it may not be practical.

## Risks

- **A fix left running by BB10.** If BB10's location was on at the handoff, the modem may keep
  producing reports into a FIFO nobody reads; it fills, and what BlackBerry's firmware does then
  is not known (the modem probe warns about full FIFOs). Turn location off in BB10 before every
  handoff until this is understood.
- **The modem's file system.** The GNSS engine stores almanac, ephemeris and the last position in
  the modem's file system (EFS), which BB10 serves to the modem through a remote storage service.
  After the handoff nobody serves it. Writing EFS is forbidden here; a service that keeps the
  modem's writes in RAM is part of issue #42's plan. **Guess:** without any service the engine
  still fixes, but every attempt to save its state times out, and a modem that waits on a file
  system that never answers may stop or crash.
- **Joining the IPC router link** (question 3) may make the modem drop or reset the link. Item 8
  carries this risk first; GNSS adds nothing to it except being one more service on it.
- **Firmware differences.** BlackBerry built its own modem firmware; QMI LOC may be missing,
  restricted, or of a version blobs from other phones do not expect.
- **Privacy.** Positions are personal data. NMEA, QMI LOC reports and positions must never appear
  in the kernel log, the RAM console, Android's log at default levels, test outputs or anything
  committed; the tools of this branch never read a FIFO for that reason.
- **Nothing here may write NV items or EFS, reset, restart or stop the modem.** QMI LOC has
  messages that change the engine's stored configuration (for example deleting assistance data,
  setting the NMEA type, the SUPL server, the engine lock); a client must use only the requests a
  fix needs, and refuse the rest in code, as the audio transport refuses voice services.

## What is blocked on what

| Blocked | On |
|---|---|
| Knowing the protocol (question 2) | one run of the experiment below on a phone |
| Any request to the GNSS engine | item 8: a modem channel usable from Linux without restarting the modem (docs/hardware/telephony.md, branch `hw/telephony`) |
| QMI LOC from Linux | item 8: the IPC router on the adopted `IPCRTR` channel, `AF_MSM_IPC` sockets |
| Saving the engine's state safely | the remote file system service kept in RAM (issue #42) |
| Assistance data | Wi-Fi (works) and a QMI LOC client |
| SUPL with a SIM | telephony: a SIM, a data connection |

## What this branch implemented

- This study.
- [`tools/gnss-probe`](../../tools/gnss-probe/README.md): host-only reports, with a host test.
  `gnss-report.py channels` compares snapshots that the existing read-only modem probe decoded on
  BB10, with location off and with a fix running, and names the channel (and so the protocol) that
  carries the location traffic; given snapshots from after the handoff it shows the state BB10 left
  those channels in and warns if the modem still writes into one. `gnss-report.py markers` lists
  which of a fixed set of protocol markers (QMI LOC, QMI PDS, IPC router, QMUX, NMEA, XTRA, SUPL,
  BB10's PPS interface) a BB10 program copied from your own phone contains, without printing
  anything else of the file. No new phone-side code: the reading is done by `tools/modem-probe`,
  unchanged.
- No kernel patch: nothing GNSS-specific can be done in the kernel before item 8's modem link
  exists, and a read-only check of the channel table already exists in the modem probe.

## How to test on the phone

Read-only. Part A needs only stock BB10; part B adds one handoff to the Linux test shell and is
only worth doing once part A has a verdict and item 8 says the modem probe after the handoff is
safe to repeat. No SIM is needed. Nothing here writes to the phone except the modem probe's
reader binary and its PathTrust registration that `tools/modem-probe` already requires.

You need: the modem probe's preparation ([tools/modem-probe/README.md](../../tools/modem-probe/README.md),
"Running it"): `physmem-read` built and copied to `/var/rootdata/bb2droid/physmem-read`, a root
SSH helper in `BB2DROID_SSH`, and the folder `tools/modem-probe/out/` (git-ignored). In BB10, Settings
→ Location Services must allow GPS. Do part A near a window or outdoors, where BB10's Maps app gets
a fix.

### Part A: which channel carries the location traffic (stock BB10)

1. Prepare the reader for this BB10 boot:

   ```sh
   P=tools/modem-probe/modem-probe.sh
   D=tools/modem-probe/decode.py
   G=tools/gnss-probe/gnss-report.py
   SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
   "$BB2DROID_SSH" 'sh -s check' < $P
   "$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s trust" < $P
   ```

   `check` reads nothing; it must print `MODEMPROBE check awk self-test ok` and the reader as
   present with the checksum in `$SUM`. `trust` registers the reader once per boot and must end
   with `rc=0`. If a line says `MODEMPROBE FAIL`, stop and follow the modem probe's README.

2. Location off: in BB10, turn Location Services off and close every app that uses location.
   Wait one minute, then take three snapshots about 20 seconds apart:

   ```sh
   for i in 1 2 3; do
       "$BB2DROID_SSH" "BB2DROID_PHYSMEM_CKSUM=$SUM sh -s read" < $P \
           | python3 -I $D --label off -o tools/modem-probe/out/loc-off-$i.json
       sleep 20
   done
   ```

3. Fix running: turn Location Services on, open Maps and wait until it shows your position from
   GPS (the blue dot settles; if it never does, move closer to the sky and wait up to 10 minutes).
   Keep Maps in front and take three snapshots the same way, with `--label on` and the files
   `tools/modem-probe/out/loc-on-$i.json`.

4. Report:

   ```sh
   python3 -I $G channels \
       --off tools/modem-probe/out/loc-off-1.json --off tools/modem-probe/out/loc-off-2.json \
       --off tools/modem-probe/out/loc-off-3.json \
       --on tools/modem-probe/out/loc-on-1.json --on tools/modem-probe/out/loc-on-2.json \
       --on tools/modem-probe/out/loc-on-3.json -o tools/modem-probe/out/gnss-report.json
   ```

   | First line | Meaning, and what to do next |
   |---|---|
   | `verdict: QMI-OVER-IPC-ROUTER` | BB10 uses QMI over the IPC router, most likely QMI LOC: option B is the path |
   | `verdict: NMEA-OVER-SMD` (alone) | the modem sends NMEA on `GPSNMEA`; the request side moved nowhere visible, so look for a second verdict on a repeat |
   | `verdict: NMEA-OVER-SMD QMI-OVER-IPC-ROUTER` (any order) | requests over QMI, NMEA out on its own channel: option B, with option A reading NMEA |
   | `verdict: QMI-OVER-QMUX` | QMI on a control port: option B or C over `smd_pkt` |
   | `verdict: UNLISTED-CHANNEL` | a channel the modem probe does not name: probably BlackBerry's own protocol. Note its number |
   | `verdict: NOT-ATTRIBUTABLE` | traffic in both phases on a watched channel: repeat with a longer quiet phase (location off for five minutes) |
   | `verdict: NO-LOCATION-TRAFFIC` | nothing moved with the fix: check that Maps had a GPS fix, repeat; if it stays so, BB10 reaches the engine another way |
   | `verdict: INCONCLUSIVE` | a phase has fewer than two snapshots, or nothing was decoded: check the modem probe's output |

   The table under the verdict also tells whether a `GPSNMEA` and an `IPCRTR` channel exist at all
   and their states; a channel shown as "headers not decoded" cannot be judged with this tool.

5. Repeat steps 2 to 4 once in the other order (fix running first, then location off) to rule out
   a coincidence. Turn Location Services back to how you had it.

6. Optional, the programs: find BB10's location programs and the libraries they load (read-only
   commands; read their output before sharing it), copy them to `local/stock/` (git-ignored, never
   committed) and search them for markers:

   ```sh
   "$BB2DROID_SSH" 'pidin arg' | grep -i -E 'loc|gps|gnss|geo|nmea|qmi'
   "$BB2DROID_SSH" 'ls /pps/services/geolocation'
   "$BB2DROID_SSH" 'pidin -p <pid> mem' | grep -E '\.so|/'     # <pid> from the first command
   "$BB2DROID_SSH" 'cat <path on the phone>' > local/stock/<name>
   python3 -I tools/gnss-probe/gnss-report.py markers local/stock/<name> [...]
   ```

   Markers of the `qmi-loc` and `ipc-router` groups in the location program support
   `QMI-OVER-IPC-ROUTER`; `nmea` with `smd` supports reading `GPSNMEA` directly; none of the
   Qualcomm groups points to a BlackBerry protocol.

Share the verdict lines, the channel table and the marker lines (they hold no position and no
identifier; read them first). Do not share the decoded snapshots or the copied programs.

### Part B: the location channels after the handoff (optional)

7. On BB10, turn Location Services **off** and close Maps, then take the BB10 reference of the
   modem probe (its README, "Reference on BB10").
8. Hand over to the test kernel exactly as the modem probe's README, "After the handoff",
   describes: kernel `kernel/msm8960/out/q20_android_test_defconfig`, no Android ramdisk, a boot
   configuration made from `devices/classic/boot/development.json` with ` q20init.halt` appended to
   `cmdline`, `tools/host-run/handoff.sh` with `WATCH_T=1`, and `serial-run.py --at 10,300
   --then-reboot` piped into `decode.py --label linux -o tools/modem-probe/out/linux.json`.
9. Report with the part A files plus `--after tools/modem-probe/out/linux.json`. Expected: the
   channel found in part A, and `GPSNMEA` and `IPCRTR` if present, with the modem's side still
   `OPENED` and no modem writes. A warning "the modem still writes after the handoff" means a fix
   was still running: note it, it matters for item 8. Run `decode.py compare` as the modem probe's
   README says for the modem's overall state.
10. Back to BB10: `serial-run.py --then-reboot` ends with `reboot -f`, which restarts the phone
    into BB10 through a watchdog bite; without it, type `reboot -f` in the serial shell. If the
    shell does not answer, hold the power key for about 15 seconds: the phone resets and boots
    BB10 ([docs/install.md](../install.md)).

## Sources and credits

- The bb2droid authors: the modem probe, patch 0074's channel adoption, the kernel series this
  study reads.
- [Qualcomm: GPS and GLONASS on Snapdragon S4](https://www.qualcomm.com/news/onq/2011/12/gps-and-glonass-dual-core-location-your-phone).
- [iFixit: BlackBerry Z10 teardown](https://www.ifixit.com/Teardown/BlackBerry+Z10+Teardown/13445)
  (the RTR8600 transceiver of a sister phone).
- BlackBerry Native SDK 10.3.1 target: `location_manager.h`, `bps/geolocation.h`,
  `liblocation_manager.so.1` (read for strings, not redistributed).
- The Android Open Source Project: the emulator's GNSS HAL (`device/generic/goldfish/gnss`) and
  `hardware/interfaces/gnss`; The Linux Foundation / Code Aurora: `hardware/qcom/gps/msm8960` and the
  msm-3.4 SMD, IPC router and NMEA drivers.
- [libqmi](https://www.freedesktop.org/software/libqmi/libqmi-glib/latest/qmi-loc.html) (Aleksander
  Morgado and contributors): the QMI LOC service description; [linux-msm/qmic](https://github.com/linux-msm/qmic)
  and [linux-msm/qrtr](https://github.com/linux-msm/qrtr) (Bjorn Andersson and contributors).
- [gnss-share](https://gitlab.postmarketos.org/postmarketOS/gnss-share) (postmarketOS).
- [GrapheneOS](https://grapheneos.org/articles/grapheneos-servers): its cache of Qualcomm's
  assistance data.
