<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Boot configuration for the BlackBerry Classic

A boot configuration is the input from which `kernel/msm8960/make-atags.py` makes the boot
parameters (the ATAG list: memory banks, kernel command line, ramdisk location) that the
payload hands to the Linux kernel after the handoff. There are three:

| File | What it is |
|---|---|
| `default.json` | The configuration the tools use unless told otherwise. No shell on the USB port |
| `development.json` | The same with `androidboot.q20.usb=acm` added: Android offers a root shell on the USB port **without any authentication**, and adb beside it, also without authentication and as root. For a phone that is only used for development. On 2026-12-09 it had `acm-first` for a few hours (file transfer next to the shell): with the debug ramdisk's `persist.sys.usb.config=adb` the whole gadget, the shell included, stayed disconnected after Android started, because mode 3 waits for adbd, so it is back to `acm` |
| `default-emmc.json`, `development-emmc.json` | Fork: the same two for the installation on the internal storage ([docs/emmc-install.md](../../../docs/emmc-install.md)): `q20_sd=off q20_emmc=rw` in place of `q20_sd=rw q20_sd_dma=on`, so the kernel registers the eMMC behind its write fence and not the card. For a boot bundle whose ramdisk carries `android/emmc-init` and the map |
| `hardened.json` | From upstream: upstream's `development.json`, which is written for the test kernel (this fork's `development.json` is written for the release kernel), with every word that switches hardware on, without the words that open the phone: no USB root shell, SELinux enforcing from boot, no logcat copy in the kernel log. For a `dev` image on a phone in daily use; see "The hardened configuration" below. Upstream's phone has booted with it (2026-12-18) |

A development file differs from its release file in that switch, in `androidboot.q20.logkmsg=1`
where the release file has `0`, and in `androidboot.q20.stayon=0`, which the release files leave
out so that a `standard` image leaves the screen time-out as the user sets it (the table below has
the word). `development.json` is also the only one of these files without `q20_idle=wfi`. The eMMC
pair differs from the card pair only in the storage switches. `default.json`, `development.json` and
the eMMC pair are written for the kernel
built from `q20_android_defconfig` (`kernel/msm8960`): every switch in them is read by that
kernel. The test configuration `q20_android_test_defconfig` reads them all too. Both are JSON and
therefore carry no licence header; they are covered by the repository's Apache-2.0 licence.

> **Warning: `development.json`.** A phone booted with it gives a root shell to whoever
> connects a USB cable, also before `/data` is mounted and while the screen is locked. Do
> not use it on a phone that carries personal data or leaves your desk.

## The hardened configuration

`hardened.json` is `development.json` with four words taken out and three added. Every other word,
and every other key of the file, is the same, so the hardware a `dev` image drives with
`development.json` is driven with it too.

| Word | Change | Effect |
|---|---|---|
| `androidboot.q20.usb=acm` | removed | No root shell on the USB port and no root adb beside it. The port follows Android's own USB setting, and adb asks for the computer's key to be accepted when the ramdisk is the plain one |
| `androidboot.selinux=permissive` | removed | SELinux enforces from the first process. The processes of this project that are still declared permissive in the policy (`docs/security.md`, "SELinux") stay permissive |
| `androidboot.q20.logkmsg=1` | removed | No copy of logcat lines in the kernel log and the RAM console. A boot that fails leaves the kernel's own lines only |
| `ignore_loglevel` | removed | The kernel's console level decides which kernel messages reach the consoles, the RAM console among them: fewer lines for a failed boot |
| `q20init.usb=off` | added | Read only by the `/init` built into a test-configuration kernel, which runs when no Android ramdisk came with the kernel or the ramdisk could not be unpacked: it then opens no shell on the USB port. A kernel built with `hardened.config` has no such `/init` and ignores the word; it stays for a test kernel built without the fragment |
| `q20_modem_allow=wms,voice,head,mode,pin` | added | Text messages, calls, the message for the phone at the head, "radio on" or "off" and the SIM's PIN reach the modem (`kernel/msm8960/README.md`). All files of this fork have it |
| `q20_led=on` | added | The notification LED driver writes to the PMIC (`kernel/msm8960/README.md`, "Notification LED"). All four files have it |

`q20_wdt_max=0` is unchanged: a hung Android whose kernel still runs is not reset, as with the
other two files.

It is meant for a release made of a kernel built from `q20_android_test_defconfig` with the
fragment `kernel/msm8960/hardened.config`, a `dev` image and the plain ramdisk
(`tools/release/assemble.py --flavour dev --ramdisk-mode plain --boot-config
devices/classic/boot/hardened.json`). With a kernel built without the fragment it boots the same
way, with `/dev/mem`, the input event log and the built-in test initramfs still there.

To try enforcing SELinux while keeping a way in over the cable, copy the file and add the one
word `androidboot.q20.usb=acm` to the command line. That copy differs from `development.json`
in `ignore_loglevel`, `androidboot.selinux=permissive`, `androidboot.q20.logkmsg=1` (absent) and
`q20init.usb=off` (present); it has the unauthenticated root shell of `development.json` and
belongs on no phone that leaves the desk.

## Keys

| Key | Meaning |
|---|---|
| `load_addr` | Physical address at which the loader places the boot parameters (`0x90000100`) |
| `zimage` | Physical address at which the kernel image is loaded (`0x92000000`). Used for overlap checks only |
| `trace_object` | Physical address of the preserved-memory object the loader reserves. The tool derives the `q20_ramcon=` value on the command line from it |
| `cmdline` | Kernel command line, see below |

The kernel that is going to be booted is not named in the file. Give it on the command
line, so that the tool can check the boot parameters against that very kernel (end of the
unpacked kernel, address of the early-trace page compiled into the image, RAM console
defaults):

```sh
K=kernel/msm8960/out/<name>        # output folder of the kernel build
kernel/msm8960/make-atags.py build -c devices/classic/boot/default.json \
    --build-info $K/build-info.txt --kernel-config $K/kernel.config --zimage-file $K/zImage \
    [--initrd <address> --initrd-file <ramdisk>] \
    -o atags.bin --dump atags.txt
```

Without `--zimage-file` (or a size in `--zimage <address>,<size>`) the tool stops, because
it cannot check the kernel's load range. The three kernel files only feed the checks; the
bytes of the boot parameters depend on the keys above alone. With `--kernel-config` the tool
also stops when a switch of the command line needs a kernel option that the kernel does not
have, and names it (for example `q20_sd=rw: the kernel has no CONFIG_Q20_SD`): such a kernel
would ignore the switch, and Android, whose partitions are on the microSD card, would not
start.

The command line contains nothing that identifies a particular phone: no serial number,
no MAC address, no IMEI. `androidboot.serialno=Q20LINEAGE` is a fixed placeholder, and
every address is a property of the model's memory map. The address of the parked core's
stub (`q20_park=`) differs from boot to boot and is appended when the boot bundle is made;
it is not in these files.

## Choosing a configuration

`bb10/loader/make-boot-bundle.sh` reads `default.json`; `BB2DROID_BUNDLE_CONFIG=<file>`
names another. The serial tools (`tools/serial`, and `watch.sh`, `serial-cmd.sh` and
`serial-push.sh` of `tools/host-run`) talk to the USB root shell, so they need a bundle made
from `development.json` and a `dev` image.

What `default.json` does on the USB port: the action in `init.classic.dev.rc` that sets up
the serial gadget and starts the shell is tied to `androidboot.q20.usb=acm` (or `acm-first`)
and does not run; the shell service stays disabled and its watcher is not started. The port is then
handled by the ordinary Android USB rules (adb or MTP as the system's USB setting says).

What `default.json` does not do:

- It does not make the phone a locked-down device. The other switches of the table below
  are the same in both files: SELinux is permissive, `/data` is unencrypted. With the test
  kernel the first input events are also logged (`CONFIG_Q20_INPUT_LOG`); the kernel of
  `q20_android_defconfig` has no such log.
- `androidboot.verifiedbootstate=orange` stays, and with it init accepts the properties of
  a debug ramdisk. The ramdisk `android/ramdisk/mk-q20-ramdisk.py` makes by default is the
  plain ramdisk; `--debug` makes the debug ramdisk of the dev flavour, which turns on adb
  without authorisation.
- It has no effect when no Android ramdisk is in the bundle and the kernel is the test
  configuration (`q20_android_test_defconfig`): the `/init` built into that kernel opens a
  shell on the USB serial port by itself unless the command line has `q20init.usb=off`. A
  test kernel built with `kernel/msm8960/hardened.config` has no `/init` built in.

The image decides part of what a switch may do. A `standard` image
(`devices/classic/android/flavours.json`) ignores `androidboot.q20.usb` and
`androidboot.q20.logkmsg=1`: the USB root shell and the logcat copy start only in a `dev`
image. `tools/release/assemble.py` refuses a `standard` release whose command line has either
of them or a `debug` word in `q20_touch=` or `q20_tpad=`, and requires the four watchdog words
`q20_wdt=takeover`, `q20_wdt_max=0`, `q20_tz=pet` and `q20_tft=pet`, each exactly once.
`default.json` and `default-emmc.json` meet these rules: they name the logcat copy as off
(`androidboot.q20.logkmsg=0`) and have the four words.

`default.json` has not been run on a phone yet, and neither has the kernel of
`q20_android_defconfig` with the Classic's drivers. Every recorded boot used the test kernel and
the command line of `development.json` with three more words: `q20_touch=on,debug`,
`q20_tpad=on,debug` and `q20_clkmeas=on`. The two `debug` words only log input events, which
only the test kernel can do; `q20_clkmeas=on` has no effect next to `q20_mmfab=`, which makes
the same `/proc` file.

### adb beside the serial shell

With `development.json` and a `dev` image the port starts as the serial port alone (USB ID
`0525:a4a7`), because that works before `/data` is mounted and adbd cannot run that early. When
the serial shell froze there was no second way into the phone. So at init's `zygote-start`, the
first point at which adbd can run, `q20-boot.sh acm-adb` starts adbd and switches the gadget to
serial port + adb (`0525:a4ab`). The port enumerates again once, and the terminal on the serial
port gets a fresh shell (it does at that point anyway). When adbd is not ready within 15
seconds, the serial port comes back alone.

- adb needs **no authorisation** (the debug ramdisk) and adbd **runs as root**: `adb shell` is a
  root shell and `adb root` answers that it already is. `adb unroot` restarts adbd as `shell`;
  `adb root` is then LineageOS's "Rooted debugging" switch again (Settings → System → Developer
  options), or `setprop service.adb.root 1; setprop ctl.restart adbd` in the serial shell.
- Every restart of adbd takes the whole port off the bus for a moment, the serial port included.
- `androidboot.q20.acmadb=0` on the command line keeps the serial port alone, as before.
- The watcher (`q20-acm-guard`, off with `androidboot.q20.acmguard=0`) restores whichever of the
  two configurations is meant, at most five times per boot. When adbd is gone for more than one
  ten-second poll (stopped by switching "USB debugging" off, for example), it puts the serial
  port back alone and leaves it so until the next boot. A configuration typed in by hand is
  put back as well: stop the watcher first (`stop q20-acm-guard`).
- `stop`, `restart` and `ctl.restart` did nothing on images built before 2026-12-17 (init could
  not find a service's processes; see the changelog). On those, end the process with `kill`
  instead. Images with the process group mount in `init.classic.rc` are expected to stop
  services; that has not run on a phone from boot.
- macOS showed the serial port under the same name with adb beside it, so the serial tools need
  no change.

**What has run on a phone** (2026-12-17): the same steps typed into the serial shell after boot
had completed; `adb devices`, `adb shell` and `adb push` worked and the serial port kept
answering. The init rule, the helper, adbd as root and the watcher's part have only been
checked on the computer (`android/hosttest`).

## Kernel command-line switches

Switches named `q20_*`, `board_q20_*` and `kgsl.*` are read by the kernel
(`kernel/msm8960/patches`); `androidboot.X=Y` becomes the Android property `ro.boot.X` and
is acted on by init (`devices/classic/android/device/rootdir/etc/init.classic*.rc`). Every
`q20_*` feature is off when its switch is absent, unless noted.

### Switches that weaken security, safety or privacy

| Switch | What it does | What it weakens |
|---|---|---|
| `androidboot.q20.usb=acm` (only in `development.json`) | The USB port becomes a serial port (CDC ACM) instead of adb/MTP, and init runs a shell on it as root, restarted whenever it exits. Once adbd can run, adb joins the serial port ("adb beside the serial shell" below). `dev` images only; a `standard` image ignores the switch | **Root shell without any authentication** for whoever connects a USB cable, also before `/data` is mounted and while the screen is locked. **adb without authentication, as root**, from the moment adbd runs |
| `androidboot.q20.usb=acm-first` (in no file; for USB tests, [docs/hardware/usb.md](../../../docs/hardware/usb.md)) | The same root shell on a serial port that stays the first USB function, followed by what Android's USB settings choose (MTP, PTP, MIDI, adb). `dev` images only; a `standard` image ignores the switch | The same as `acm` |
| `androidboot.selinux=permissive` | SELinux logs denials and blocks nothing (honoured on userdebug builds) | Mandatory access control is off |
| `androidboot.verifiedbootstate=orange` | Reports the device as unlocked. Nothing verifies the images on this phone. Init then also accepts the debug properties of a debug ramdisk (`android/ramdisk/mk-q20-ramdisk.py`) | No verified boot; enables the debug ramdisk's weakenings |
| `androidboot.q20.data=sd` | `/data` is partition 4 of the microSD card (formatted on first use when its first 4 KiB are zero). `ram` would use a tmpfs. The same without the word, which `development-emmc.json` leaves out to stay under the limit of the command line | User data is **not encrypted**, on a removable card |
| `q20_sd=rw` | Registers the microSD slot and allows writes. Accepted: `off`, `on` (read-only), `debug`, `rw`, `rw-debug` | The whole card is writable from Linux, including the first partition that BB10 uses |
| `q20_wdt_max=0` | The kernel pets the AP watchdog without a time limit. With a number N the pets stop N seconds after boot and the watchdog returns the phone to BB10 within 45 s, healthy or not; without the word N is 240. A maximum uptime, not a hang detector: a `standard` release must have `0` | A hung Android whose kernel timers still run is never reset (hold the power key for about 15 seconds); a kernel that stops is, by one of the three watchdogs it pets |
| `q20_kbd=full` | Keyboard, power key and side keys. Accepted: `off`, `ro`, `on`, `full` | With the test kernel only (`CONFIG_Q20_INPUT_LOG`): the first key events after boot are printed to the kernel log (which lands in the preserved RAM console); may include a passcode |
| `q20_touch=on` | Touch screen. A further word `debug` (not in these files) prints the coordinates of the first contacts; only the test kernel has that log, and `make-atags.py` refuses the word for another kernel | With the test kernel: the first touch reports in the kernel log, and with `debug` touch coordinates (possibly lock-screen input) |
| `q20_tpad=on` | Optical trackpad. `debug` (not in these files) prints the first motion reports, test kernel only | Minor, test kernel only: relative movement in the kernel log |
| `androidboot.q20.logkmsg=1` | A root service copies selected logcat lines (boot progress, runtime errors, fatal messages, and the lines of vold, keystore2, KeyMint and the password prompt of an encrypted `/data`) into the kernel log. `dev` images only; a `standard` image ignores the switch | App crash traces, and what vold and keystore2 log (device paths, error codes; no password and no key), end up in the kernel log and the RAM console; one more long-running root process |
| `ignore_loglevel` | Standard kernel switch: every kernel message reaches the consoles | Nothing by itself; makes the lines above more complete |

For a phone in daily use, start from `default.json` with the kernel of
`q20_android_defconfig`. Leave `q20_wdt_max=0`: a finite value resets the phone after that many
seconds whether Android is healthy or not, and `androidboot.q20.wdtguard=1` only turns that reset
into a clean reboot shortly before it. SELinux enforcing, encryption of
`/data` and verified boot are not available in this port yet.

### Handoff, watchdogs and logging

| Switch | What it does |
|---|---|
| `q20_smp=boot` | Releases the parked core (the second CPU core) from its stub during kernel start-up. Accepted: `off`, `manual`, `boot`. Needs `q20_park=`, which is appended when the boot bundle is made |
| `q20_tz=pet` | The kernel keeps petting the TrustZone watchdog that BB10 used to feed; TrustZone resets the phone about ten minutes after the last pet and this watchdog cannot be turned off. Default `pet`; `off` leaves it alone |
| `q20_wdt=takeover` | The kernel reprograms the AP watchdog and pets it from a timer. `deadman` would never pet it, so the phone returns to BB10 when it expires |
| `q20_tft=pet` | Pets the PMIC watchdog, which would otherwise reset the phone under a minute after the handoff. Accepted: `leave`, `pet`, `off`, `none` |
| `q20_ramcon=0x40000@0xBFF3B000` | Size and physical address of the persistent kernel log (RAM console) in preserved memory. It survives a reset and can be read from BB10. `make-atags.py` rewrites this value from `trace_object` |
| `androidboot.q20.wdtguard=0` | `1` starts a service that reboots cleanly shortly before the `q20_wdt_max` deadline. Without a deadline it has nothing to do |

### Storage and connectivity

| Switch | What it does |
|---|---|
| `q20_sd_dma=on` | microSD transfers use the controller's DMA path, falling back to programmed I/O on failure |
| `q20_emmc_dma=on` | Fork, kernel patch 0180: the same for the eMMC (SDCC1), behind the write fence of `q20_emmc=`: every request is still checked before the controller sees it. Off in the kernel unless given; on in `default-emmc.json` and `development-emmc.json` (the internal-storage install) since 0.2.0, not in the microSD files; `/sys/module/board_q20_emmc/parameters/dma` shows the mode and the counts and takes `pio` or `bam`. Run on the phone with the test kernel on 2026-12-11 (reads 4 to 6 times faster, writes about 5 times). Accepted: `off`, `on` |
| `q20_wifi=on` | Powers and registers the Wi-Fi chip (SDIO). Accepted: `off`, `on`, `debug` |
| `q20_wifi_dma=on` | Fork, kernel patch 0181: SDIO transfers of the Wi-Fi chip over 64 bytes go through the BAM of SDCC4 instead of the FIFO; a failure among the first 64, or the fourth in all, puts the host back to PIO. Off in the kernel unless given; on in `default-emmc.json` and `development-emmc.json` (the internal-storage install) since 0.2.0, not in the microSD files; `/sys/module/board_q20_wifi/parameters/dma` shows the mode and the counts and takes `pio` or `bam`. Run on the phone with the test kernel on 2026-12-11 (uploads about 1.7 times faster, a third of the CPU time). Accepted: `off`, `on` |
| `q20_bt=on` | Registers the Bluetooth UART and its rfkill switch |

`q20_bt=on` is required by every image that has the Bluetooth HAL (the default):
`tools/release/assemble.py` refuses a release whose images carry `ro.vendor.q20.bluetooth=1` (or
the HAL in the build record) while the last `q20_bt=` word of the command line is not
`on`/`on,…`.

### Display and graphics

| Switch | What it does |
|---|---|
| `q20_fb=takeover` | Takes over the panel as BB10 left it (no panel reset), draws the boot picture and creates the framebuffer device. Accepted: `off`, `takeover`, `reinit`, `snap`, `manual` |
| `q20_gpu=kgsl` | Brings up the Adreno 225 and registers the kgsl and ION devices. Accepted: `off`, `probe`, `kgsl`, `manual` |
| `q20_gpu_mhz=320` | GPU core clock of 320 MHz instead of 128 MHz, only when the core voltage reads high enough; otherwise the highest rate that may run. Accepted: `128`, `192`, and `200`, `228`, `266`, `320`, `400`, which start a second clock source (PLL2) and keep it running while the screen is on. All of them ran on this fork's phone on 2026-12-29; until then these files said 192. See "GPU core clock" in [kernel/msm8960/README.md](../../../kernel/msm8960/README.md); since kernel 0227 a rate can also be set after boot and kept across boots with the property `persist.vendor.q20.gpu_mhz` ("GPU clock rate kept across boots" there) |
| `kgsl.mmutype=gpummu` | The GPU uses its own MMU instead of the IOMMU |
| `kgsl.perprocess=1` | One GPU page table per process instead of one shared by all (stronger isolation) |
| `board_q20_display.flip=4` | Reserves four scan-out buffers so that the composer can page-flip instead of copying |
| `q20_mmfab=76800` | Requests 76.8 MHz for the multimedia bus clock at boot; without it the display and the GPU reach memory through a bus at 3.375 MHz. It also makes the root-only `/proc/q20_clk`, with which clocks can be measured (`q20_clkmeas=on` makes that file alone) |
| `q20_bl=on` | Display backlight control |
| `androidboot.q20.gfx=adreno` | Renderer: `sw` (software, the default), `sw-ion`, or `adreno` (GPU; needs the driver described in `devices/classic/android/graphics`). Fork, Android 11 images: when the phone has no complete driver (an image without it, and none put into the firmware area by the installer), `adreno` falls back to `sw` at boot and the kernel log says so. With a 12L image built without the driver, use `sw` |
| `androidboot.q20.fps=60` | Refresh rate the graphics HAL reports (10 to 60) |
| `androidboot.q20.headless=1` (not in these files) | Boots without the display services. Without the word they start; the four files carried `=0`, which says the same, until 2026-12-24, when the room was needed for the camera's words |
| `androidboot.q20.bootanim=1` | Shows the boot animation |

### Audio (test kernel only)

| Switch | What it does |
|---|---|
| `q20_audio=state` | Logs the audio clocks, the codec's pins and rails and PM GPIO 18 and 34, and the SLIMbus manager's registers while its clock runs. Reads only. Needs `CONFIG_Q20_AUDIO_PROBE` (test configuration) |
| `q20_audio=probe` | The same, then brings up the SLIMbus manager, resets the codec through PM GPIO 34 (`,noreset` leaves it) and lets the codec core driver read the WCD9310's ID. No sound card |
| `q20_audio=play` | Speaker playback through the audio DSP BB10 left running: adopts its shared-memory channel, wakes the SLIMbus, resets and binds the codec and registers the sound card `q20-classic-snd` with every gain at its lowest. Needs `CONFIG_Q20_AUDIO_PLAY` (test configuration) |
| `,pll4vote` | With `play`: holds the applications processor's vote for PLL4, the SLIMbus clock's source. Without it the bus stops when the DSP goes idle and codec access times out |
| `,rebootbus` | With `play`: switches the SLIMbus component off before the controller's probe, so the framer boots the bus anew and the codec enumerates again |
| `,adoptsat` | With `play`: serves the DSP's SLIMbus satellite at the logical address BB10 gave it (it never reports present again); without it the DSP cannot start its output port |
| `,slimlog` | With `play`: logs every SLIMbus manager message and the PLL4 state. For debugging only |
| `q20_audio_amp=pm:18` | The speaker amplifier's enable, PM8921 GPIO 18 (active high). The card switches it with the speaker path (on after the line-out amplifiers, off before them); `/sys/kernel/q20_audio/amp` switches it by hand for tests. Without it nothing switches the amplifier and the speaker stays silent |
| `q20_audio_voice=on` (not in these files) | The voice of circuit-switched calls through the audio DSP (default off): the DSP's voice services take the commands of such a call, through the card's two AFE ports alone, and the card gets PCM device 3 (`CS-Voice`). Needs `q20_audio=play` and `CONFIG_SND_SOC_VOICE`, which only the test configuration has (kernel patches 0169-0172 from upstream; the release kernel does not read the word, patch 0179). Run on upstream's phone, not on this fork's |

`development.json` carries `q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18`, so a `dev`
image's test kernel brings up the speaker at boot. Since 2026-12-10 (kernel patch 0148) the release
kernel has these options too, and `default.json` and `default-emmc.json` carry the same words; that
kernel has not been booted on a phone. On the phone, with the test kernel and those words, the speaker plays at 16 and 48 kHz
without a pop (44.1 kHz still underruns); Android has no audio HAL for the card yet (issue #40).
[`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md),
"Finding the audio codec", says what the kernel reads and writes.

### Camera

| Switch | What it does |
|---|---|
| `q20_cam=v4l2,pll2` | Both cameras: upstream's capture driver, one V4L2 capture node each (`q20-rear`, `q20-front`) for the camera HAL, and `/proc/q20_cam_cap` (root). Nothing is powered until an app opens a camera. `pll2` runs the camera clocks at BB10's rates while a camera streams, which the rear one needs for its preview; `v4l2` alone stays on PLL8. In all four files since 2026-12-24. Needs `CONFIG_Q20_CAMERA_CAPTURE`, which both Android kernels have since kernel patch 0205 |
| `cma=64M` | The size of the memory area the frame buffers come from. The kernel's own 16 MiB hold the preview, not the three buffers of 8 MB of a full-size picture. While no camera runs the kernel lends the area to movable pages |
| `q20_camera=state` (not in these files) | Logs what BB10 left of the cameras and the flash: their pins, the GSBI4 and GSBI8 clocks, the camera, CSI and VFE clocks, the RPM words and PMIC control bytes of L11, L12, L16, LVS4 and LVS5, and the PMIC flash sinks; `/proc/q20_camera` (root) reads them again. Reads only. Needs `CONFIG_Q20_CAMERA_PROBE` (test configuration) |
| `q20_cam=on` (not in these files) | The camera power and sensor ID probe alone (`/proc/q20_cam`), without the capture driver |
| `q20_cam=stack` (not in these files) | The fork's msm_camera stack of patches 0127-0139 (test configuration), a path the fork left on 2026-12-10 for upstream's capture driver. One `q20_cam=` value at a time |

[`docs/hardware/camera.md`](../../../docs/hardware/camera.md) says how the cameras work, what was tried on a phone and
what is missing.

`development.json` carries `q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18`, so a `dev`
image's test kernel brings up the speaker at boot. Since 2026-12-10 (kernel patch 0148) the release
kernel has these options too, and `default.json` and `default-emmc.json` carry the same words; that
kernel has not been booted on a phone. On the phone, with the test kernel and those words, the speaker plays at 16 and 48 kHz
without a pop (44.1 kHz still underruns). `dev` images carry the CAF audio HAL for this card
(`Q20_AUDIO_HAL=caf`; in the fork's Android 11 tree `devices/classic/android-11/device/audio/`,
upstream's 12L files are not merged into the fork yet), which opens it at 48 kHz only; `standard`
images carry it too since then (issue #63). `development-emmc.json` carries the same words.
[`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md),
"Finding the audio codec", says what the kernel reads and writes.

### Standby and modem (from upstream)

`make-atags.py` refuses these words for a kernel without the option. The modem is in the release kernel since
patch 0217, and the default files carry its words; standby needs the test configuration and has not run on this
fork's phone (kernel patches 0154-0178, upstream's 0108-0134, and the fork's 0220).

| Switch | What it does |
|---|---|
| `q20_standby=mmfab` (or `off`, `on`, or any of `panel,mmfab,touch,l2,volt`) | While the backlight is at 0: `mmfab` rests the multimedia fabric request of `q20_mmfab=` while the GPU sleeps and no camera is held, `panel` sends the panel Display Off, `touch` puts the touch controller to sleep, `l2` and `volt` lower the L2's clock and the cores' voltage (only with `q20_cpufreq=idle`). Needs `q20_screenoff=on` and `CONFIG_Q20_STANDBY` |
| `q20_modem=data` (or `off`, `cntl`, `dataearly`) | Needs `CONFIG_Q20_MODEM`. `cntl`: `/dev/smdcntl0-9`, the QMUX control channels BB10 left open, adopted at their first open; only QMI requests of the kernel's allow-list pass (no voice, SMS, operating mode, SIM PIN or profile writes, except what `q20_modem_allow=` adds). `data`: and `rmnet0` (and `rmnet1`) on the A2 BAM-DMUX channels BB10's packet data call uses, taken over at the first `up`; `dataearly` takes them over during boot. `cat /proc/q20_modem` shows the channels, the A2 state and counters. With any value but `off`, `/dev/mem` refuses the modem's shared memory, its interrupt register page and the A2 BAM |
| `q20_modem_allow=wms,voice,head,mode,pin` (or `off`, the default; words `wms`, `voice`, `mode`, `ims`, `head`, `pin`, comma-separated) | Needs a `q20_modem=` other than `off`. Adds messages to the kernel's QMI allow-list: `wms` the RIL's SMS messages, `voice` its call control, `mode` the mode preference until the modem's next power cycle and the low power or online operating mode (airplane mode and the radio on), `ims` SIM authentication and a non-persistent IMS profile for `tools/ims-probe`, `head` the state "at the head" or "free" of the antenna, `pin` unlocking the SIM with its PIN or PUK, changing the PIN and turning the lock on or off |

Upstream's `development.json` of 2026-12-11 carries, for its test kernel, `q20_audio_voice=on
q20_idle=wfi q20_cam=v4l2,pll2 cma=64M q20_cpufreq=on q20_screenoff=on q20_standby=mmfab
q20_modem=data` (no `q20_modem_allow=`). The fork's four files are written for the release kernel.
They carry the words of this list that it reads (`q20_cam=v4l2,pll2 cma=64M`, the modem's, `q20_audio_voice=on`, and as far as the line has room
`q20_idle=wfi`, `q20_screenoff=on` and `q20_cpufreq=idle`); the others stay out, and a boot bundle for the test kernel
with them is made from a copy of `development.json` named in `BB2DROID_BUNDLE_CONFIG`.
[`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md) says what each part reads and writes.

### CPU idle (test kernel only, not run on a phone yet)

Neither file carries these words. Without them the idle loop spins as before. They need
`CONFIG_Q20_IDLE` (test configuration); `make-atags.py` refuses `survey` and `wfi` for another kernel.

| Switch | What it does |
|---|---|
| `q20_idle=spin` | The default: nothing is read and the idle loop spins (both cores stay busy at the clock BB10 left) |
| `q20_idle=survey` | Early in the boot, reads and logs the power controllers (SAW2: SPM state and sequence memory) of both cores and the L2, and the TLMM registers of GPIO 104 and of the direct-connect slots. Reads only; the idle loop keeps spinning. Creates `/proc/q20_idle` |
| `q20_idle=wfi` | The same, then lets the idle loop wait for interrupts (WFI). It refuses, and the loop keeps spinning, unless each core's SPM is off or starts at the clock-gating sequence and the L2's SPM is off |

`/proc/q20_idle` (root) shows WFI entries per CPU, the AP watchdog's pet count and the registers;
`echo wfi`, `echo spin` switch at run time and `echo gpio` samples GPIO 104 for 10 s. A finite
`q20_wdt_max` is advised for the first runs. `hlt` on the command line still turns WFI on without
any check. [`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md), "WFI in the idle loop",
says what the kernel reads and writes.

### Torch

The four files carry `q20_torch=on`. It needs `CONFIG_Q20_TORCH`, which both Android
configurations have since kernel patch 0150 (2026-12-10); `make-atags.py` refuses `on` for a kernel
without it. Run on a phone with the test kernel: the Quick Settings tile, and 35 s on without the
chip timer.

| Switch | What it does |
|---|---|
| `q20_torch=off` | The default: nothing is read or written |
| `q20_torch=on` | Brings up the GSBI8 I2C bus (only when it is found as BB10 left it) and offers the torch as `/sys/class/leds/torch`: 101.6 mA, BB10's level, off by itself after `limit_s` seconds (at most 300) and by the chip within 22.5 s if the kernel stops. Reads only until the first switch-on. Needs `q20_batt=on` and `q20_thermal=ro` or `on`: without their readings every switch-on is refused |

`/proc/q20_torch` (root) shows the state and the chip's registers.

### Charging

The four files carry `q20_batt=on,rt,adc` and `q20_charge=on`. It needs `CONFIG_Q20_CHARGE`, which
both Android configurations have since kernel patch 0151 (2026-12-10).

| Switch | What it does |
|---|---|
| `q20_charge=off` | The default: the charger stays as BB10 left it, which after a replug means no charging |
| `q20_charge=on` | Starts and stops a charge the way BB10 does, with BB10's register values only (PMIC 0x205 IBAT_MAX 425 or 1075 mA by temperature, 0x213 VBATDET 4340/4280 mV, 0x216 bit 7). End of charge in software, 480 minutes at most, off until reboot on any surprise. Needs `q20_batt=on,rt,adc` and `q20_chg=leave` (the default); `make-atags.py` refuses it otherwise and warns to watch the first charge |

A phone started without a cable waits for one: the supervisor then writes BB10's limits for a new source first (kernel patch 0235, not yet
tried on a phone), with the USB input at 500 mA until the next start.

`/proc/q20_charge` (root) shows the state, the reasons and the counters; `echo stop` ends charging
until the reboot. Run on a phone with the test kernel on 2026-12-10: no failure, but on a full
battery it starts a charge again about every 40 s (a fix is to follow).
[`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md), "Torch through the MAX77387",
says what the kernel reads and writes.

### Input, sensors, power

| Switch | What it does |
|---|---|
| `q20_kbl=auto` | Keyboard backlight: on with a key press, a touch on the screen or screen-on, off a few seconds later. Accepted: `off`, `auto`, `hal`. `q20_kbl_touch=off` leaves the touches out |
| `q20_vib=on` | Vibrator. `on,mv=<1200..3000>` sets the voltage it starts with (default 3000, BB10's highest; below 2500 since kernel patch 0236) |
| `q20_led=on` | Notification LED, driven by Android's lights HAL (`lights.msm8960`) for notifications (fork: in these files since 0.3.1, run on the phone on 2026-12-18; upstream's are without it). `probe` logs the PM8922's LED registers and writes nothing; `on` drives the LED through LPG banks 5, 4 and 3 and the gates in PMIC 0x12D (upstream's driver, patch 0186). Accepted: `off`, `probe`, `on`. See [docs/hardware/notification-led.md](../../../docs/hardware/notification-led.md) |
| `q20_rtc=on` | Android's clock at boot from BB10's real-time clock, read only (kernel patch 0201). Accepted: `off`, `on` |
| `q20_screenoff=on` | While the screen is off (backlight at 0) the keyboard, display, holster, USB, temperature and battery polls run less often; the power key is still read every 40 ms. Nothing in hardware changes. In all files but `development-emmc.json`, which has no room under the 1024 bytes of the command line |
| `q20_cpufreq=idle` | Both cores at 384 MHz while the screen is off, back at the clock BB10 left when it comes on (kernel patches 0202, 0204). Needs `q20_screenoff=on`. In the same files. `on` leaves the clock alone and only offers `/proc/q20_cpufreq` |
| `q20_sensors=on` | Accelerometer, gyroscope, magnetometer, light and proximity sensors, holster switch. Accepted: `off`, `probe`, `on` |
| `q20_batt=on,rt` | Battery gauge and charger status (read-only), with a shutdown request when the cell stays below its low-voltage limit; `rt` adds the charger's live status |
| `q20_thermal=on` | Shutdown and emergency restart on over-temperature of the SoC or the battery |
| `q20_rail_pmic=on` | Reads one PMIC regulator setting, used for the voltage check of a GPU clock above 128 MHz |
| `q20_suspend=` (not in these files) | `never` (default) makes the kernel refuse suspend. `test[,<s>][,auto]`, test kernel only: the bounded test suspend, at most `<s>` seconds per `echo mem > /sys/power/state` ([`kernel/msm8960/README.md`](../../../kernel/msm8960/README.md), [`docs/hardware/suspend.md`](../../../docs/hardware/suspend.md)). `allow` has never been tried |
| `androidboot.q20.pwrkey=sleep` | The power key turns the screen off and locks; without it the key only wakes the screen |
| `androidboot.q20.acmadb=0` | With `androidboot.q20.usb=acm`: keep the serial port alone, without adb beside it ("adb beside the serial shell" above). `dev` images only; in neither file |
| `androidboot.q20.stayon=0` | In the development files only. After every boot it puts the stay-awake settings back to the stock values: no staying awake while powered, screen time-out 60 s. Without the switch a `dev` image keeps the screen on while powered (`1`) and a `standard` image leaves the user's settings alone (`keep`). The release files had the word until 2026-12-11; with it, a time-out chosen in Settings lasted only until the next start |

### Android identity and set-up

| Switch | What it does |
|---|---|
| `androidboot.hardware=classic` | Selects `init.classic.rc`, `fstab.classic` and the HAL variants |
| `androidboot.serialno=Q20LINEAGE` | A fixed placeholder serial number (also the USB serial string), the same on every phone |
| `androidboot.q20.suw=run` | Lets the set-up wizard run. Without the switch a `dev` image skips it (`skip` marks the device as provisioned) and a `standard` image runs it |

The descriptions were written from the code that parses each switch. `ignore_loglevel`
and the default of `kgsl.mmutype` are standard kernel behaviour and were not re-read.
`fbcon=map:9`, which older configurations have, does nothing since kernel patch 0210: the kernel
has no text console any more.
