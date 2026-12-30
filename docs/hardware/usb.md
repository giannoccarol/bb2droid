<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# USB: adb, MTP and the serial shell

Fork, Android 11 (LineageOS 18.1) and the 12L tree alike. Upstream issues
[#37](https://github.com/meowingwhitey/bb2droid/issues/37) (authenticated adb and MTP as the normal
mode) and [#29](https://github.com/meowingwhitey/bb2droid/issues/29) (a boot without the USB root
shell). Nothing on this page has run on a phone unless it says so.

## What exists

| Piece | Where | State |
|---|---|---|
| HS-USB device controller on what BB10 left running: `msm_otg`, the ChipIdea controller (`msm_hsusb`) and the Android gadget, with dummy clocks, rails that program nothing, VBUS reported by the board file (after a start without a cable real resets and the charger's word for VBUS, patch 0237, [below](#started-without-a-cable-2026-12-30)), `q20_usb=off` to register nothing | patch 0009 (`board-q20-usb.c`, `mach/q20_usb_shim.h`), patch 0004 (`msm_otg` without MHL) | used on every boot so far |
| Bus-suspend watch: re-plugs the device after `q20_usb_replug` seconds of suspend | patch 0043 (`board-q20-usbwatch.c`, `CONFIG_Q20_USB_WATCH`) | in both Android configurations |
| Gadget options (`USB_GADGET`, `USB_CI13XXX_MSM`, `USB_G_ANDROID`, `Q20_USB`) | `q20_android_defconfig`, `q20_android_test_defconfig` (the same options in both; `q20_defconfig` has no USB) | |
| Serial shell of the test kernel's built-in `/init` (`q20init.usb=acm`, serial string `Q20TEST`) when no Android ramdisk is given | `kernel/msm8960/initramfs/test/init` | seen on a phone |
| Android gadget rules | `devices/classic/android{,-11}/device/rootdir/etc/init.classic.usb.rc` (mode 0, every image) and `init.classic.dev.rc` (the serial modes 2 and 3, installed by `dev` images only), in both trees | serial shell (`androidboot.q20.usb=acm`) seen on a phone; adb and MTP never used |
| USB HAL `android.hardware.usb@1.0-service.basic` | `device.mk`, `manifest.xml`; source `hardware/lineage/interfaces/usb/1.0-basic` | port status only. There is no gadget HAL (`android.hardware.usb.gadget` needs a configfs kernel), so `UsbDeviceManager` uses its legacy handler, which only sets `sys.usb.config` |
| Debug ramdisk: `ro.adb.secure=0`, `persist.sys.usb.config=adb` | `android/ramdisk/mk-q20-ramdisk.py --debug` | `dev` flavour only |
| Flavours: `standard` never opens the shell; `tools/release/assemble.py` refuses any `androidboot.q20.usb=` for `standard` | `devices/classic/android/flavours.json` | host tests only |
| USB host (OTG) | | not working, out of scope here (below) |

## What was missing or wrong

1. **No rules for PTP and MIDI.** Choosing them in the USB settings timed out and the framework fell
   back to its previous functions.
2. **The device class was never reset.** The function list can change only with the gadget disabled,
   and `bDeviceClass` stays as the previous composition left it.
3. **The descriptor strings changed during a boot.** The serial shell (`on init`) enumerated with the
   kernel's default manufacturer and product strings (`Android`, `Android`); `on boot` then wrote the
   build's (`BlackBerry`, `Classic`). Any later enumeration of the same boot (the bus-suspend watch,
   `q20-acm-guard`, a reset by the computer) showed other strings.
4. **A kernel crash when adb is switched.** `functionfs_ready_callback()` and
   `functionfs_closed_callback()` in `drivers/usb/gadget/android.c` take the mutex of a device pointer
   that is NULL while adb is not in the function list. In Android 11, `AdbService` starts adbd
   (`ctl.start`) the moment "USB debugging" is switched on, while `UsbDeviceManager` is still switching
   `sys.usb.config` from `mtp` to `mtp,adb`; if adbd writes its descriptors first, the kernel
   dereferences NULL. Switching off has the mirror race. Android sets `panic_on_oops`, so the phone
   would restart. Whether the race is hit in practice is not known; the code path is certain.
5. **Windows would mis-bind MTP behind ACM.** `f_mtp`'s Microsoft compatible ID descriptor numbers
   interfaces by function. With ACM (two interfaces) first, it names interface 1, the ACM data
   interface, as the MTP one.
6. **No serial shell together with adb or MTP.** `androidboot.q20.usb=acm` puts every Android gadget
   rule to sleep (`sys.usb.configfs=2`) and offers one ACM port only.

## Why the serial port changes its name

What a computer calls the port depends on the computer, and on what the phone shows at the moment it
enumerates:

| Computer | Name | Changes when |
|---|---|---|
| Linux | `/dev/ttyACM<n>`: the lowest number free at enumeration. `/dev/serial/by-id/usb-<manufacturer>_<product>_<serial>-if<interface>` (udev's `60-serial.rules`) | `n`: the phone enumerates again while a program still holds the old node open, so the new port gets the next number. by-id: the strings or the interface number change |
| macOS | `/dev/cu.usbmodem<serial><n>` | the serial string changes (`Q20TEST` in the test kernel's `/init`, `Q20LINEAGE` in Android) |
| Windows | `USB Serial Device (COM<n>)` | Windows keeps one COM number per device instance: VID, PID, serial string (and interface for a composite device). Another VID:PID gets another number |

As far as the repository's history shows, the serial shell had been watched from macOS only (the
tools in `tools/serial` and `tools/host-run` were written there) until the first eMMC boots, which
were driven from a Linux computer. On macOS the name depends on the serial string only, and Android writes the
same one at every enumeration. On Linux both the by-id name (item 3 above) and the `ttyACM` number (a
terminal or `tools/host-run/watch.sh` keeping the old node open) change with any second enumeration.
**Guess:** that, and not the internal storage, is why the name changed; which re-enumeration happened
on that boot is not recorded. Test A below records every enumeration.

## Approach

The 3.4 kernel has the `android_usb` gadget and no configfs gadget, so Android drives it the way
LineageOS devices on 3.4 do (flo's `init.flo.usb.rc` is the model): property triggers on
`sys.usb.config` that write `/sys/class/android_usb/android0` and answer in `sys.usb.state`. Which
rules are awake is chosen by `sys.usb.configfs` (an int property the framework never reads):

| `sys.usb.configfs` | Set by | Mode |
|---|---|---|
| 0 | AOSP `init.usb.rc` | Normal Android USB: AOSP's rules (none, adb, accessory, audio_source) and the device's (mtp, mtp,adb, ptp, ptp,adb, midi, midi,adb). `standard` images always; `dev` images without `androidboot.q20.usb` |
| 2 | `androidboot.q20.usb=acm`, `dev` only | One ACM serial port with a root shell, nothing else (unchanged) |
| 3 | `androidboot.q20.usb=acm-first`, `dev` only | The ACM serial port with the root shell as the first function, then what the USB settings choose: acm,mtp / acm,mtp,adb / acm,ptp / acm,ptp,adb / acm,rndis / acm,rndis,adb / acm,midi / acm,midi,adb / acm,adb. `none` only stops adbd |

### USB identity

| Mode | VID:PID | Device class | Why |
|---|---|---|---|
| 0 | `18D1`: `4EE1` mtp, `4EE2` mtp,adb, `4EE3` rndis, `4EE4` rndis,adb, `4EE5` ptp, `4EE6` ptp,adb, `4EE7` adb (AOSP), `4EE8` midi, `4EE9` midi,adb | 0/0/0 | Google's shared IDs, as on flo. adb is interface 1 in `mtp,adb`, the layout Windows drivers for these IDs expect |
| 2 | `0525:A4A7` | 2/0/0 | The ID of the Linux serial gadget in CDC ACM mode; known to work on the phone |
| 3 | `1D6B:0104` for every composition | `EF/02/01` | The Linux Foundation's "Multifunction Composite Gadget" ID. One ID for all compositions keeps the Windows COM number; the interface association class lets Windows bind its own CDC ACM driver to the ACM pair |

Strings, every mode: manufacturer `ro.product.manufacturer` (`BlackBerry`), product
`ro.product.model` (`Classic`), serial `ro.serialno` (`Q20LINEAGE` from `androidboot.serialno` in the
boot configurations; never a number that identifies the phone). They are written once in `on init`,
before the first enable.

### Serial port names

With this branch, in modes 2 and 3:

- Linux: `/dev/serial/by-id/usb-BlackBerry_Classic_Q20LINEAGE-if00`, the same for the whole boot and
  in both modes (ACM is interface 0 in both). Use that path rather than `/dev/ttyACM<n>`. A terminal
  must be closed and opened again after an enumeration; if it is left open the next `ttyACM` number is
  used, but the by-id link follows.
- macOS: `/dev/cu.usbmodemQ20LINEAGE1`.
- Windows: one COM number for mode 2 (`0525:A4A7`) and another, fixed, for mode 3 (`1D6B:0104`).

An optional udev rule for a fixed short name on a Linux computer (not installed by anything in this
repository):

```sh
echo 'SUBSYSTEM=="tty", ENV{ID_SERIAL_SHORT}=="Q20LINEAGE", ENV{ID_USB_INTERFACE_NUM}=="00", SYMLINK+="q20-shell"' |
    sudo tee /etc/udev/rules.d/99-q20-shell.rules && sudo udevadm control --reload
```

The test kernel's built-in `/init` keeps serial `Q20TEST` and the kernel's default strings, so its
port has another name (`tools/serial` expects `cu.usbmodemQ20TEST1`).

### Security

- `standard` images: the shell never starts (both mode triggers require `ro.vendor.q20.flavour=dev`,
  and so does every `setprop sys.usb.configfs`); adb is off until the user enables "USB debugging"
  (`persist.sys.usb.config=none`, filled in by the build's `post_process_props.py`), and every computer
  must be authorised on the phone (`ro.adb.secure=1` from `vendor/lineage/config/common.mk` for
  userdebug). `adb root` additionally needs LineageOS's "Rooted debugging" switch. No file of the
  device trees sets `ro.adb.secure`, `WITH_ADB_INSECURE`, `persist.sys.usb.config` or `ro.debuggable`;
  `android/hosttest` checks that.
- MTP and PTP show what vold mounts: the emulated storage on `/data` (Android's own user data). The
  fstabs have no `voldmanaged` entry, so no partition of the card or of the eMMC (where BB10 lives)
  becomes a volume. No composition includes `mass_storage` or `cdrom`, and nothing writes
  `f_mass_storage/lun/file`.
- The android gadget also has Qualcomm functions that reach the modem over SMD (`diag`, `serial`,
  `rmnet*`, and others). `diag` would give a computer the modem's diagnostic port, through which its
  calibration items can be written. No rule names them; `android/hosttest` checks that.
- `dev` images: the debug ramdisk turns adb authorisation off, and modes 2 and 3 open a root shell
  without authentication, as before.

## Risks

- **Hardware BB10 owns.** Nothing here touches more of it than patch 0009 already does: the USB
  clocks, PHY rails and CXO vote stay as BB10 left them, and the PHY tuning is BB10's. No charger
  register is written; the input current limit stays BB10's whatever the USB mode, and charger
  detection results end in the stubs of a kernel without `PM8921_CHARGER`. VBUS is reported present
  from boot (patch 0009), so the gadget pulls up even on a wall charger, as before. A start without a cable is the exception
  (patch 0237, [below](#started-without-a-cable-2026-12-30)).
- **More enumerations in mode 3.** Every change in the USB settings is an unplug and plug for the
  computer and hangs up the shell (init starts it again within 5 s).
- **adbd holds the gadget.** While adb is in the function list the kernel keeps the whole gadget
  disconnected until adbd has written its descriptors, and disconnects it when adbd stops. In mode 3
  the serial shell goes with it. Mode 2 is unchanged for bring-up where adbd may not run.
- **Patch 0092 changes generic code** (`android.c`): adbd's descriptor write now fails with `ENODEV`
  while adb is not in the list. adbd retries every second (`usb_ffs.cpp`), which is the intended path;
  a different adbd that gave up would stay without USB.
- **Patch 0093** changes the MTP compatible ID descriptor only when a function before MTP has other
  than one interface, which none of the mode 0 compositions has. Windows caches MS OS descriptor
  support per VID:PID:bcdDevice; a computer that saw the old descriptor under `1D6B:0104` may need the
  device removed in Device Manager (guess).
- **SELinux is permissive** on every boot so far. Under an enforcing policy, the vendor init's
  `setprop sys.usb.ffs.aio_compat` (`ffs_prop`) and of the `adb.nonblocking_ffs` properties would need
  a check; the AOSP policy already labels `/dev/mtp_usb`, FunctionFS and `/sys/class/android_usb`.
- **Not done:** accessory mode in mode 3, USB host. USB host needs the OTG 5 V supply (the switch on GPIO 98 that patch 0009
  leaves alone) and ID detection through the PMIC, which BB10 owns; not trivial, so out of scope.

## Seen on this fork's phone (2026-12-29)

Release kernel and `standard` images of 0.3.13 candidates, mode 0, a Linux computer:

- **Files (MTP).** `mtp,adb` came up as `18D1:4EE2`. A file of 20 MB went into Download at 5.6 MB/s, came back at 25.5 MB/s with
  the same SHA-256 and was deleted again. Twice adb was gone for some seconds after a program on the computer had opened the MTP
  interface and reset the port; it came back by itself.
- **Internet (USB tethering).** The `rndis` rules are new in 0.3.13; before them the switch in Android's settings did nothing. Android
  tethers `usb0` with Wi-Fi as the source, the computer (`18D1:4EE4`, `rndis_host`) got an address, and through the phone it
  downloaded at 36 Mbit/s and uploaded at 33. Mobile data as the source was not tried: there was no SIM card in the phone.

## Started without a cable (2026-12-30)

On this fork's phone Android was started without a cable and a computer plugged in hours later never saw it: no `adb`, no MTP, not even a
device on the bus. Seen with 0.3.13 and its candidate, on the internal storage; with the cable back in BB10 the same computer, port and
cable worked at once.

BB10's USB driver asks BB10's power manager for the controller when a cable comes in and gives it back when the cable goes:
`usb:persistent /devcfg/usb/1 5 45` and `usb:persistent /devcfg/usb/1 4 0`, written to `/dev/npa`. The first switches on the clocks
(AHB and transceiver, with votes for CXO and the fabrics) and the PHY's supplies, then resets and sets up the controller; the second takes
it all back. The kernel relies on what BB10 left (patch 0009), so without a cable it found a controller without clocks and left it alone.

Two changes were needed. The boot chooser writes the first request itself, after it has paused BB10's watchdog and before the hand-over
([bb10/boot-chooser/README.md](../../bb10/boot-chooser/README.md)). With only that, the port was still dead: the PHY answered none of
`msm_otg`'s ULPI accesses, the charger detection took that for a wall charger, and the port went to sleep for good. The driver resets the
controller and the PHY before it uses them, and on this board both resets were dummies. So since patch 0237 the kernel, when it finds the
clocks running and the controller stopped, makes real resets, and takes VBUS from the charger's USB input instead of calling it present
from the start ([kernel/msm8960/README.md](../../kernel/msm8960/README.md)). The input is polled, every 10 s and once a minute with the
screen off, so a computer sees the phone that much later than after a start with a cable.

The clocks and supplies BB10 switched on stay on while no cable is in, as after a start with a cable. What that costs has not been measured.

On this fork's phone on 2026-12-30, in BB10's root shell and with the cable in: "off" stopped the transceiver's clock and both clock
enables (`0x00902FC8` bit 0, `0x00902900` bit 4, `0x0090290C` bits 8, 9 and 11), "on" had them running again by the first read after it,
and the computer found the phone again within seconds. A request for a node that does not exist is refused, so the answer in the log means
something. With the cable out, BB10 had the clocks and the PHY's 3.3 V supply (L3) off; the request switched them on, and the PHY answered.

The whole way on the same day, with the kernel of 0.3.14 and the images of its first candidate: the cable was pulled in BB10, Android
started without it, and 11 minutes later a Linux computer was plugged in. The kernel had found L3 on and a PHY that answers
(`q20: usb: started without a cable: L3 0xdf L4 0xc6 …`), its reset went through, and the port slept until the cable came. Then the
computer had the phone as `18D1:4EE7` at high speed, `adb` worked, and the battery charged. VBUS switched off and on by hand
(`/sys/module/board_q20_usb/parameters/vbus`) took the phone off the bus and brought it back. Not tried: a wall charger as the first
source, and MTP and tethering after such a start.

## What this branch implemented

- Kernel patch 0092: the FunctionFS callbacks of the android gadget without a device (item 4).
- Kernel patch 0093: real interface numbers in `f_mtp`'s compatible ID descriptor (item 5).
- `init.classic.usb.rc` (both trees): the strings in `on init`; rules for ptp, ptp,adb, midi and
  midi,adb; the device class in every mode 0 rule; mode 3 (`androidboot.q20.usb=acm-first`) with the
  shell restarted when it ends. Mode 2 is unchanged apart from the strings.
- `android/hosttest`: the `Usb` tests (compositions and IDs, ACM first in mode 3, only `dev` leaves mode
  0, strings before the first enable, no storage or modem function, no public volume on the card or
  the eMMC, adb authorisation not turned off).

## Phone test

Needed: a `dev` Android 11 image for the internal storage built from this branch, the
`q20_android_test_defconfig` kernel with patches up to 0093, the
eMMC ramdisk made with `android/ramdisk/mk-q20-ramdisk.py` (`--emmc-init`, `--emmc-map`), and the boot
started with `tools/host-run/handoff.sh` as on 2026-12-08. A Linux computer with `adb`, `lsusb`,
`screen`, `udevadm` and `mtp-detect` (libmtp); for the Windows part, Windows 10 or 11 with the Android
platform tools, PuTTY and the Google USB Driver. No step writes to the phone's storage outside
Android's own `/data`.

Back to BB10 at any point: Android's power menu, Restart (or `reboot` in a shell); a restart is a
watchdog reset into BB10. If Android hangs, hold the power key for about 15 seconds: the boot
configurations have `q20_wdt_max=0`, so nothing else brings the phone back. After a crash, read the
RAM console from BB10 (`tools/host-run/ramconsole.sh`).

### A. Mode 2 and the port's name (Linux)

Ramdisk: `--debug`. Boot configuration: `devices/classic/boot/development-emmc.json`.

1. In a second terminal, before the handoff: `udevadm monitor --udev --subsystem-match=tty`.
2. Run the handoff. Do not open the port with any program yet.
3. When a `add .../tty/ttyACM<n>` line shows: `ls -l /dev/serial/by-id/` and `lsusb -d 0525:a4a7`.
   Success: one link `usb-BlackBerry_Classic_Q20LINEAGE-if00 -> ../../ttyACM<n>` and one `lsusb` line.
   A link named `usb-Android_Android_...` means the old rc file is in the image.
4. `screen /dev/serial/by-id/usb-BlackBerry_Classic_Q20LINEAGE-if00 115200`, then in the shell:
   `getprop sys.usb.configfs; cat /sys/class/android_usb/android0/functions /sys/class/android_usb/android0/iProduct`.
   Success: `2`, `acm`, `Classic`.
5. Wait for the launcher, then lock and unlock the screen once. Success: the monitor shows no further
   `remove`/`add` pair and the shell still answers. Any further pair is a re-enumeration: note the time
   and the new `ttyACM` number, then `dmesg | grep -i -E "usbwatch|acm-guard|android_usb" | tail`.
6. Leave `screen` (`Ctrl-A k`), restart Android from the power menu, and check that the phone is back
   in BB10.

### B. Mode 3: serial shell with Android's USB settings (Linux)

Ramdisk: `--debug`. Boot configuration: a copy of `development-emmc.json` with the switch changed,
outside the repository:
`sed 's/androidboot.q20.usb=acm /androidboot.q20.usb=acm-first /' devices/classic/boot/development-emmc.json > "$TMPDIR/acm-first.json"`
(check with `grep -o 'androidboot.q20.usb=[a-z-]*' "$TMPDIR/acm-first.json"`: `androidboot.q20.usb=acm-first`).

1. `udevadm monitor --udev --subsystem-match=tty` in a second terminal; run the handoff.
2. When the port shows: `lsusb -d 1d6b:0104` (one line) and `ls -l /dev/serial/by-id/` (the same
   `...-if00` name as in A). Open it with `screen` as in A4: `getprop sys.usb.configfs` gives `3`.
3. After the launcher: `cat /sys/class/android_usb/android0/functions`. With the debug ramdisk
   `persist.sys.usb.config` is `adb` and no data mode is chosen, so expect `acm,ffs` ("ffs" is adb;
   with USB debugging on, "no data transfer" is adb alone). On the computer: `adb devices` lists `Q20LINEAGE device` (no
   prompt: the debug ramdisk turns authorisation off) and `adb shell getprop ro.product.model` prints
   `Classic`.
4. On the phone: notification "Charging this device via USB" (or Settings, Connected devices, USB),
   choose File transfer. The shell hangs up; close `screen`, wait 5 s, open the same by-id path again.
   Success: `functions` is `acm,mtp,ffs`, the by-id name is unchanged, `mtp-detect` finds a device
   with one storage, "Internal shared storage", about the size of the userdata file; a second storage,
   or one the size of the eMMC (about 15 GiB), is a failure: stop and report.
5. Choose PTP, then MIDI, then No data transfer, reopening the port each time. Success: `functions`
   becomes `acm,ptp,ffs`, `acm,midi,ffs`, `acm,ffs` (adb stays while USB debugging is on); for MIDI,
   `amidi -l` on the computer lists a new port.
6. Developer options, switch USB debugging off. Success: the phone does not restart, `functions` is
   `acm,mtp` (No data transfer with adb off is MTP with the data locked) and `adb devices` is empty.
   Switch it on again: `adb devices` shows the phone within a few seconds. A restart into BB10 here
   means patch 0092 is missing or not enough: read the RAM console.
7. Restart Android from the power menu.

### C. Normal mode with authorisation (Linux), the case of a `standard` image

Ramdisk: plain (no `--debug`). Boot configuration: `devices/classic/boot/default-emmc.json` (no USB
switch: no serial shell, so the phone is only reachable through the screen and adb).

1. After the launcher, before enabling anything: `lsusb -d 18d1:`. Expect `18d1:4ee1` (MTP with the
   data locked) and `adb devices` empty.
2. Settings, About phone, tap Build number seven times; System, Advanced, Developer options, USB
   debugging on. Success: `lsusb -d 18d1:4ee7` (adb alone: no data mode chosen); `adb devices` prints `Q20LINEAGE unauthorized` and the
   phone shows "Allow USB debugging?" with the computer's key fingerprint. A phone that is listed as
   `device` without that prompt is a failure.
3. Allow. `adb devices`: `Q20LINEAGE device`. `adb shell id`: `uid=2000(shell)`. `adb root` must refuse
   while "Rooted debugging" is off.
4. File transfer, PTP, MIDI as in B4 and B5, checking `lsusb -d 18d1:4ee2`, `18d1:4ee6`, `18d1:4ee9`
   (with USB debugging on) and the same storage check with `mtp-detect`.
5. USB debugging off: the phone does not restart and `lsusb` shows `18d1:4ee1`. Revoke the
   authorisation (Developer options, Revoke USB debugging authorisations), switch it on again: the
   prompt comes back.
6. Restart from the power menu.

### D. Windows

Repeat C (plain ramdisk, `default-emmc.json`) with the phone on the Windows computer:

1. Device Manager shows "Classic" under Portable Devices once File transfer is chosen; Explorer, This
   PC, Classic, Internal shared storage lists the folders of the phone's storage and nothing else.
2. With USB debugging on: if Device Manager shows an ADB interface without a driver, install the
   Google USB Driver on it (Update driver, Browse my computer). Then `adb devices` in a Command Prompt
   gives `unauthorized` until the prompt on the phone is allowed, then `device`. **Guess:** the Google
   driver's list covers `18D1:4EE2` interface 1 and `18D1:4EE7`; adbd falls back to version 1
   descriptors on this kernel, so Windows cannot pick a driver from the descriptors by itself.
3. Mode 2 (`development-emmc.json`, debug ramdisk): Device Manager, Ports (COM & LPT), "USB Serial
   Device (COM<n>)"; PuTTY, Serial, `COM<n>`, 115200, gives the root shell. Note `n`, restart, boot
   again: success is the same `n`.
4. Mode 3 (the `acm-first` copy): another COM number, the same after each change in the USB settings;
   with File transfer, "Classic" also shows under Portable Devices (this needs patch 0093). adb in
   mode 3 needs a driver chosen by hand on Windows and is not part of the test.

Report for each step: success or failure, the lines that differ from the expected ones (no serial
number, address or other identifier of the phone or the computer), and for A5 every re-enumeration.

## Sources

- followmsi/android_device_asus_flo@309119c1, `rootdir/etc/init.flo.usb.rc`: the rule layout and the
  Google product IDs.
- AOSP `system/core/rootdir/init.usb.rc`, `frameworks/base/services/usb/java/com/android/server/usb/UsbDeviceManager.java`
  and `services/core/java/com/android/server/adb/AdbService.java` (LineageOS 18.1): the legacy
  handler, the charging functions, when adbd starts.
- LineageOS `hardware/lineage/interfaces/usb/1.0-basic`: the USB HAL in the image.
- The kernel tree of the series (LineageOS android_kernel_sony_msm8x60, lineage-18.1):
  `drivers/usb/gadget/android.c`, `f_fs.c`, `f_mtp.c`, `f_acm.c`.
- The Linux USB ID list (`usb.ids`) for `0525:a4a7` and `1d6b:0104`.
