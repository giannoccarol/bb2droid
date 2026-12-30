<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Release dates
are in UTC.

## [Unreleased]

## [0.3.14] - 2026-12-30

**A phone that was started without a cable charges and is seen by a computer when one comes in later.** Touches can be felt, and the
version is a plain number.

### Added

- Fork, Android 11: a vibrator service of the fork's own (`devices/classic/android-11/device/vibrator`), after that of the Lumia 950 and
  950 XL. A row of a list, a key and a long press are short touches of different strength, measured on this motor
  ([docs/hardware/vibration.md](docs/hardware/vibration.md)). Before it was the same 20 ms for everything, which could hardly be felt.

### Changed

- The version is a plain number from here on, 0.3.14 instead of 0.3.14-testkeys. The keys are the same public AOSP test keys
  ([docs/security.md](docs/security.md)), and the zip keeps `test-keys` in its name, because the phones out there look for it.
- A notification without a vibration of its own gives two short beats instead of two of 350 ms.
- Mora 10 Launcher 0.8.4 instead of 0.8.0: four new widgets, menus that follow the finger, two whole rows of Active Frames on the Classic's square
  screen, and a swipe to the side no longer pulls the notifications down.

### Fixed

- A phone started without a cable did not charge from one plugged in later, until the next start with a cable. The kernel now waits for a
  source and then sets the charger up as BB10 does (kernel 0235).
- After such a start a computer never saw the phone either. BB10 keeps the USB controller off without a cable; the boot chooser now has
  BB10 switch it on before the switch to Android, and the kernel resets it properly and wakes the port when a cable comes in (kernel 0237).

## [0.3.13-testkeys] - 2026-12-30

### Added

- NFC: Android switches the controller on and looks for tags. The controller's driver is on in the release kernel (0224, 0226, 0230), with
  Broadcom's HAL and Android's own NFC app. No payments and no transit cards: the phone does not act as a card.
- USB tethering: a computer goes on the internet through the phone and its cable. The switch in Android's settings did nothing before.
- System update says, before the restart, that BB10 has to be unlocked with its password when BB10 has one.

### Changed

- Apps start sooner and with less work for the processor. Dialer, messages, music, camera, gallery, calendar and Aurora Store are now compiled in the
  image, like the settings and the launcher before; they were left to the interpreter. The music app starts in 1.0 s instead of 1.4.
- Apps you install get the same sooner: Android compiles them from what it has seen of their use, on the charger with the screen off, and now starts
  after 10 minutes instead of 31, at full speed instead of a quarter of it. The first time after every update of Android as well. On the
  phone Aurora Store then started in 1.9 s instead of 2.7 with half the work, and Reddit in 2.9 to 4.3 s instead of 5.0 to 7.8.
- Three speeds for the processor instead of one while the screen is on: 1620 MHz for a moment after a touch or a key, 1512 MHz, and 1026 MHz at a lower
  voltage when there is little to do (kernel 0228, 0229; `q20_cpugov=off` for the old way). What it does to the battery has not been measured.
- Page faults, of which every start of an app takes some 36,000, cost less: a page of a program 1.1 us instead of 4.9 (kernel 0231 to 0233).
- The screen comes on sooner: the power key brings the cores to full speed at once instead of when the light comes on (kernel 0225). From
  the key to the light 0.28 s instead of 0.69 s, the average of five tries each.
- The GPU runs at 320 MHz instead of 192, and at 128 while the screen is off (kernel 0227). What is all drawing takes 30 % less time. Most of
  Android's own screens wait for the CPU, and there the difference is small: late frames in the launcher went from 6 to 4 %, and the notification
  shade is as before.

### Fixed

- Android could stand still for up to two minutes and then restart its central part: a thread that was moved to the other core at the wrong moment
  stayed in the kernel's memory allocator for ever. All earlier releases have this fault, which Linux corrected in 2013 (kernel 0234).
- NFC: the controller slept after a pause and the first command was lost, after which Android's NFC service closed and started again.
- Without a SIM card Android says "No SIM card" instead of "Invalid Card".
- Camera: with the phone lying flat on a table since the app was opened, the shutter closed the app, with both cameras. It takes the picture now.
- Android's own interface could close and start again some seconds after the start of the phone, for the colours of the lock screen.

## [0.3.12-testkeys] - 2026-12-29

**Android runs at full speed whatever BB10 leaves, more of the phone rests while the screen is off, and System update says when there is a
new release.** What the rests save on battery has not been measured yet.

### Added

- System update looks for a newer release once a day and says so in one silent notification for each. It downloads nothing by itself, and
  a switch in the app turns it off.
- Fork, kernel 0220 to 0222: with the screen off, the panel, the touch controller, the L2's clock and the cores' voltage rest. On by
  default, `q20_standby=off` turns it off. What it saves has not been measured yet.
- `tools/perf`: the `standby` measurement compares each of these parts with the phone as it is, on battery and in one start.

### Fixed

- Android could start slow and stay slow until the next start: BB10 lowers the cores' speed when it has little to do, and Android kept
  what it was given, 594 or 384 MHz instead of 1512 in two starts on 2026-12-29. The loader now waits for BB10 to bring both cores to
  full speed before it hands over, and what is still missing the kernel does itself (0223): a start on battery had come up at 1026 MHz.

### Changed

- Mora 10 Launcher 0.8.0 instead of 0.7.19: a lighter Hub, the icon of a single app, an accent colour of your own.
- Fork, kernel 0220: the multimedia fabric part of `q20_standby=` says when the RPM acknowledges a request and leaves the clock where it was
  (first seen by lvdanseni). It does so on this fork's phone too, so this part stays off.

## [0.3.11-testkeys] - 2026-12-28

**The phone is a phone again: calls, SMS and mobile data under Android.** Put the SIM card in, and Android asks for its PIN,
finds the operator's APN and shows LTE at the top. Do not rely on it for emergency calls: they have never been tried.

### Added

- Calls with their voice in the earpiece and the speaker, SMS, and the mobile network, in the images and the kernel of every
  release from now on. The modem driver, the radio interface (RIL) and the voice of calls are upstream's work of 2026-12-11
  (meowingwhitey); the fork brought them to Android 11 and to the release kernel (0217). A call goes over 3G or 2G, since there
  is no VoLTE, and the phone returns to LTE after it.
- Fork, kernel 0219 and RIL: Android asks for the SIM's PIN on its lock screen, takes the PUK, and changes the PIN or turns the
  lock off in its settings. A wrong code is never sent twice and never written to a log.
- Fork, RIL: Android turns the modem's radio on when BB10 had no time to, as in the start after an update.
- Mobile data over LTE, with the operator's APN chosen by itself. Fork, kernel 0218: the clocks of the modem's data block are asked
  for before its first use, because without a computer on the cable BB10 lets the block sleep.
- Fork, kernel 0218 and RIL: during a call the modem hears that the phone is held at the head, with the message BB10 uses for it.
- Fork, RIL: the preferred network type in Android's settings goes to the modem, until its next start; BB10 keeps its own.
- Fork, RIL: emergency numbers are dialled like any other, after an idea in vietsman's fork (658dc84). Never tried on a network.

### Changed

- Mora 10 Launcher 0.7.19 (was 0.7.14).
- The name of the network (LTE, 3G, E) is always in the status bar, also over Wi-Fi.

### Fixed

- Fork, TelephonyProvider and PhoneFactory: a phone that was installed with a release without telephony gets the operators' APNs
  and "LTE preferred" with the update. Android looked for both only once, at the first installation.
- Fork, RIL: a SIM that restarts by itself while the phone runs no longer makes Android ask for the PIN a second time. The modem
  opens the lock again with the PIN it has.

### Known problems

- **Airplane mode does not switch the modem off.** It ends mobile data and Android shows no network, but the modem stays connected
  to it. Where radios must be off, turn the phone off. A modem that is told to go off from Android accepts it, stays connected and
  gives no more mobile data until the phone restarts, so it is not told.
- No VoLTE. Where an operator has turned off 2G and 3G, the phone has data but cannot call.
- Incoming calls, the speakerphone in a call and received SMS have not been tried on this fork's phone. Incoming calls and received
  SMS worked on upstream's.
- Without a SIM card the lock screen says "Invalid Card" where it should say that there is none.
- This release has not been started without a computer on the USB cable, and mobile data has not been used without it.

## [0.3.10-testkeys] - 2026-12-25

0.3.9 with one correction. **If 0.3.9 does not start on your phone and BB10 comes back, this is why.**

### Fixed

- **Fork, kernel 0216: 0.3.9 starts only with a computer on the USB cable.** Without one the phone stands still for a minute after
  the switch, its watchdog resets it, and BB10 comes back. The kernel asked the modem's data block where BB10 had its receive
  queue (0211), and without that cable the block is asleep and never answers. Now the kernel looks for the queue in memory, which
  takes 0.3 s, and it leaves the USB controller alone when BB10 has stopped its clock. Every start tried before the release had
  the cable; from now on a candidate is started without it too.

## [0.3.9-testkeys] - 2026-12-25

**This release starts only with a computer on the USB cable. Take 0.3.10.**

The rear camera focuses by itself and takes photos with all 8 megapixels. And what a review of the whole system on 2026-12-25
found is corrected: keys that reached a shell, properties that every app could set, and three parts of the phone that BB10 left
at work in memory that is Android's. **All of these are in the releases up to 0.3.8**; the known problems are named under "Fixed".

### Added

- Fork, camera HAL and kernel 0209: photos with the rear sensor's 8 megapixels (3280x2464), square ones (2464x2464, 1080x1080)
  and upright ones (1848x2464, 1080x1440) that need no turning of the phone. For the first the kernel has a new mode of the
  OV8835, 1640x1232 at 30 frames per second, whose preview shows the same field as the photo. The camera app keeps the size it
  had, so after an update from 0.3.8 choose 3280x2464 once under "Picture size" in its settings.
- Fork, camera HAL: the rear camera focuses by itself. It watches the contrast in the focus window, searches when the scene has
  changed, and waits until the picture is calm. In the same room by day the parts in focus have 1.4 to 15 times the detail of
  0.3.8. A search takes about 0.4 s; before, it measured the lens' whole range, and only at a touch.

### Changed

- Fork, Snap: the preview has the shape of the photo on the square screen, and the list of sizes names 3:4.
- Fork, loader (`bb10/loader`): before the jump it waits until BB10's GPU has had nothing to draw for 40 ms, at most 3 s. Of
  seven recorded handoffs three gave the kernel a GPU in the middle of a frame.
- Fork, kernel 0210 and the boot configurations: no virtual terminals and no framebuffer console, so the lines that kept the text
  console off the panel are gone.

### Fixed

- **Fork, kernel 0210: every key of the keyboard also went to a shell**, with the screen locked too. Android's init keeps a shell
  (user `shell`) on `/dev/console` in debuggable builds, and the kernel's virtual terminals handed it the keys: a line that ended
  with Enter was run as a command. Upstream's kernel has the same configuration.
- **Fork, Android 11: any installed app could set any system property.** init asks SELinux, and SELinux says yes to everything
  while the phone is permissive. One of them can make Android run a command as the user of another process. For apps init now
  asks the policy itself (`android/patches/system_core-q20-app-properties.patch`). See [docs/security.md](docs/security.md#selinux).
  On the phone a program with an app's user ID and domain was refused, and one with SystemUI's could still ask for "Restart to
  BB10", as the power menu does.
- **Fork, kernel 0211: the modem kept its receive buffers in memory that Linux had taken**, so that with mobile data on in BB10
  a packet could arrive in the middle of Android's data. Only the test kernel with `q20_modem=` kept clear of them. Now every
  kernel reads where they are and leaves them alone. On the phone, without a SIM, there were 32 (64 KiB in 8 pieces), all of them in
  Linux' memory. With 0.3.8 or earlier, switch mobile data off in BB10 before Android starts.
- Fork, kernel 0212: a GPU that BB10 left drawing finishes, or is halted, in the first moments of Linux; kernel 0213: the USB
  controller, which BB10 leaves running, is stopped there too. Both went on reading or writing where BB10 had its buffers.
- Fork, Android 11: when the kernel has no GPU after all, the screen is drawn in software until the next start, instead of a phone
  that stays on the boot picture.
- **Fork, Android 11: a start could stay on the boot picture for ever.** init waits for the step that checks and unpacks the
  phone's own firmware and the GPU driver, and had no limit for it. On 2026-12-25 one start of a candidate, the only one of about
  forty recorded ones, never got past it: one of its programs ran on and on until the power key was held. The cause is not known.
  Now init ends that step after 40 s and runs it once more, and if the second run does not get to its end either, Android starts
  and draws in software. Two shorter steps have a limit too. Tried on the phone in a running Android, with a step that was made
  to hang: init ended it after 40 s, and the second run went through.
- Fork, kernel 0214 and 0215: two mistakes in the switch from one process to the next, both older than this project. The number of
  the next process was set while the page tables of the last one were still in use, and a process could get another number while a
  thread on the other core went on with the old one. Either can make a process find a page that is not its own. On the phone
  neither could be made to happen, so nobody is known to have been hurt by them. The code now does what later Linux versions do.
- Fork, kernel 0208: after some hours of use photos came out small (1640x926) until a restart. Pages that KSM had merged stood in
  the memory the camera needs in one piece, and Linux 3.4 never moves them.
- Fork, camera HAL: the lens rested below the place for infinity, so that far things were soft without a touch as well.
- Fork, Android 11: three groups of properties were written under a name that only Android 12 knows, and the build dropped them
  without a word. Bluetooth has 8 s to start again instead of 2.9; in `dev` images the telephony defaults are back.
- Fork, audio HAL: a recording had a hole of 32 ms when a sound started on the speaker, because the path of the microphone was
  taken down and put up again. All microphones have the same path here, so it stays. On the phone 5 of 6 recordings had the
  hole before, and none of 3 after.
- Fork, Android 11: `dmesg_restrict`, `suid_dumpable`, `protected_symlinks` and `protected_hardlinks` are set as in the 12L tree;
  the two last ones were off.
- Fork, `android/patches/apply-patches.sh`: on a busy computer it could report a patch that is there as one that does not apply.

## [0.3.8-testkeys] - 2026-12-25

Both cameras work: preview, photos, video and the flash, in Android's camera app. Android installs this release by itself over
0.3.7 (System update). A candidate of it ran on one phone (SQC100-1) in the night to 2026-12-25, installed from Android over
0.3.7, with the user data kept. Not tried: a Classic with the Samsung sensor at the back, other camera apps.

### Added

- Fork: the cameras in the release ([docs/hardware/camera.md](docs/hardware/camera.md)). Upstream's capture driver and its
  camera HAL3, here since 2026-12-11 for `dev` images and the test kernel, ran on this fork's phone for the first time on
  2026-12-24, with an OmniVision OV8835 at the back. Now they are in the release kernel (patch 0205) and in both flavours
  (`Q20_CAMERA_HAL=camera`), and the four boot configurations turn them on (`q20_cam=v4l2,pll2`, `cma=64M`). 64 MiB of memory
  are kept so that the camera finds them in one piece; other programs can use them in the meantime.
- Fork, kernel 0206: the control `V4L2_CID_EXPOSURE_AUTO_PRIORITY`. With it an exposure longer than the frame of the mode makes
  the frame longer, up to 250 ms, so that a dark room gets light and not only gain.
- Fork: the keys of the phone in the camera app (Snap). Space, Enter and a click of the trackpad take the picture, or start and
  stop a video, and the trackpad up and down zooms, also as the first key after a touch, which Android otherwise spends on
  leaving touch mode. The choice of keys is upstream's, from its change to another camera app.

### Changed

- Fork, camera HAL: the preview is drawn in half the time (30 frames per second instead of 17 at the back), one drawing
  serves all outputs of a size, exposure times follow the mains of the phone's time zone, a photo in the dark takes a
  longer exposure and less gain, the sensor is written only when something changes, and JPEG quality stops at 95.
- Fork, boot configurations: `androidboot.q20.headless=0`, which only repeats the default, is gone to make room.

### Fixed

- Fork, kernel 0207: free memory was lost at every start of the camera. Where a part of the reserved memory was cleared for
  the camera, Linux 3.4 wrote a flag into the next part's type and counted that part out of the free memory. After 47 starts
  279 MiB were missing. Two later corrections of Linux, brought to 3.4.
- Fork, camera HAL: Snap got no photo, because the preview it keeps running while it adds the photo was refused.
- Fork: zero shutter lag is off in Snap. The mode started the preview again and again.
- Fork, gralloc: with the camera's buffer layouts in an image the software video decoders keep their own, so that videos
  are not black (0.3.6 had fixed that for images without them).
- **Development Mode after an installation that was cut short** (`bb10/boot-chooser`, test phones with `devmode_on=1`). The
  installer turns the chooser off while it works, and it is the chooser that switches Development Mode on at a start. So
  after a restart in the middle of an installation it had to be switched on by hand before the installer could go on (on the
  phone on 2026-12-24, with 0.3.7). Now `start.sh` runs `boot-chooser.sh devmode` when the installation is not finished:
  that one step and nothing else. Host test only.

## [0.3.7-testkeys] - 2026-12-24

Android installs the releases after this one by itself, and "Power off" turns the phone off. This release still has to be
installed from a computer. It ran on one phone (SQC100-1) on 2026-12-24, installed from Android over its candidate and from
a computer over 0.3.6, with the user data kept. Not tried: an update without a cable, with a full storage, or on a phone
that goes off while BB10 writes.

### Added

- Fork: "Power off" in Android turns the phone off (internal storage). The kernel can only reset the phone into BB10, so
  Android 11 leaves a power-off request in `marker.img` when it shuts down, and at that start of BB10 the boot chooser
  shows a 10 s countdown with "Keep it on" and then has BB10 power off, about four minutes after Android went down. With
  a cable plugged in the phone would start again, so it waits in BB10 and turns off when the cable is unplugged. A
  request counts once, only after a start of Android, and for 15 minutes. On a phone on 2026-12-24, with a USB cable.
- Fork: updates of Android from within Android (internal storage; [docs/update-from-android.md](docs/update-from-android.md)).
  The app System update (Settings, System, Advanced) finds a newer release on GitHub or takes a zip, `q20-update` compares it with
  the running system and writes what differs into one file, and at the next restart BB10 puts it in place and starts
  Android again. A release that does not start is tried once more and then taken back. New: `bb10/emmc-update`, the worker
  `installer/phone/update.sh`, `android-update.txt` in the release zip. The first installation of a release that can do
  this still needs the computer. On a phone on 2026-12-24.
- Fork: `tools/release/blockmap.py` and the build switch `Q20_KEEP_LAYOUT` give the files of a new Android 11 image the
  places they had in the release before, so that an update brings what changed and not what only moved
  ([docs/building.md](docs/building.md#keep-the-files-where-they-are)).

### Removed

- Fork, Android 11: LineageOS' own Updater. It looked for builds that do not exist for this phone.

## [0.3.6-testkeys] - 2026-12-24

What was good in the other forks on 2026-12-23, upstream's main to b1232da, and Mora 10 Launcher 0.7.14. It ran on one
phone (SQC100-1) on 2026-12-24, installed over 0.3.4 with the user data kept. Not tried: another Classic model, the smaller eMMC chip, Windows.

### Added

- Fork: the installer and Android know the Wi-Fi calibration files of all five Classic variants in BB10 10.3.3.3216
  (`classicrow_7`, `classicna_7`, `classicatt_7`, `classicvzw_7`, `classicvzwnc_7`). Up to 0.3.5 they took the first
  one only, so on other models the Wi-Fi stayed off (seen by a user on an SQC100-4). The five files differ in one
  comment line; each is still checked by its SHA-256, on the phone at the installation and by Android at every boot.
- Fork: kernel 0201, `board-q20-rtc.c`: BB10's real-time clock as `/dev/rtc0` with `q20_rtc=on`, read only. Android
  starts at the right time without a network instead of at the date of its build. The driver has no operation that sets
  the clock, and `check-image.py` checks that. After the driver of lvdanseni's fork, which writes the clock too.
- Fork: kernel 0202 and 0204, `q20_cpufreq=idle`: both cores at 384 MHz while the screen is off, and back at the clock
  BB10 left when it comes on, without a voltage change. The checks compare with what was found at boot, because BB10 does
  not always leave 1512 MHz (1242 MHz on 2026-12-24). After lvdanseni's fork.
- Fork: kernel 0200: the touch controller's own jitter filter at strength 4 (BB10 sets 1), readable and settable in
  `/sys/devices/platform/q20-touch/f12_jitter`. From vietsman's fork, where 4 measured flat for a finger at rest.
- Fork: a host test of the graphics allocator (`devices/classic/android-11/device/gralloc-ion/hosttest/run.sh`), from
  lvdanseni's fork, extended.
- Fork: `bb10/boot-chooser/install.sh` installs `emmc-map` when it is built; without it a phone with `storage=emmc`
  starts nothing.

### Changed

- Fork: the release kernel builds the screen-off polls and the clock switch (kernel 0203), and the boot configurations
  `default.json`, `default-emmc.json` and `development.json` turn them on (`q20_screenoff=on q20_cpufreq=idle`), with
  `q20_rtc=on` in `development-emmc.json` as well, which has no room for the other two words.
- Fork: both eMMC chips seen in Classics are accepted, of 30777344 and 30535680 sectors. The installer takes BB10's data
  partition as the phone reports it and refuses one that ends past the kernel's write fence; `q20-emmc-init` compares
  its end with the size of the chip Linux finds, so the map of another phone is refused. The write fence is unchanged.
- Fork: the boot chooser app keeps the display on while it is open.
- Fork: Mora 10 Launcher is pinned at e879547 (0.7.14, code 71400), up from 0.7.12: a swipe down starts anywhere on a
  page, the swipes are felt, the page of widgets is there as soon as it is turned on, and the peek's strip of unread
  counts lies on the wallpaper. Its manifest and its allow-list are those of 0.7.12.
- Fork, from upstream: the Python lint uses ruff; the check of external links fails only for a page that is gone.

### Fixed

- Fork, Android 11: videos decoded in software stayed black. The decoders write into YV12 buffers through
  `lock_ycbcr()`, which `gralloc.q20ion` refused in every image without upstream's camera HAL3. It now serves them, and
  a `YCbCr_420_888` buffer for the processor, also one to be shown by SurfaceFlinger, becomes YV12.
- Fork, Android 11: on the lock screen the clock was drawn over the lock icon, because half of a square screen is less
  than the icon, the clock and the date need. The room of the icon wins now, and the icon sits closer to the status bar
  (`frameworks_base-q20-lock-screen-clock.patch` and the SystemUI overlay).
- Fork: the installer runs with OpenSSH before 8.5 (Windows 10, Ubuntu 20.04), which stopped at the option
  `PubkeyAcceptedAlgorithms`; `fetch-blobs.sh` with curl before 7.83.
- Fork: the wait for a safe window in the boot chooser app no longer jumps back to its first value every 20 s.
- Fork: `check-image.py` no longer pairs a `movw` and a `movt` across a register copy, which could report an address the
  kernel never uses.
- Fork, from upstream: in `ims-call` a request sent after the clock was read has not timed out; `ims-reg` takes a
  protected port only if TCP can bind it too.

## [0.3.5-testkeys] - 2026-12-20

Mora 10 Launcher 0.7.12 as the home. The kernel, the ramdisks and the BB10-side tools are those of 0.3.4; the Android
images were built again from the same LineageOS tree and patches with the new launcher. Published without being started
on a phone as a whole; 0.3.4, with 0.7.11, ran on one phone the same day.

### Changed

- Fork: Mora 10 Launcher is pinned at 87599f7 (0.7.12, code 71200), up from 0.7.11: BB10's peek on a swipe up that is
  held (the strip of unread counts comes in, and bending right draws the Hub in), widgets moved, sized and taken off the
  page as on Android's own home, the keyboards of the Titan phones moving the focus as a trackpad does, and ready
  answers in the Hub drawn as bubbles to send. Its manifest and its allow-list are those of 0.7.11.

## [0.3.4-testkeys] - 2026-12-20

Upstream's main to 35ea5f4 (meowingwhitey/bb2droid, 18-20 December 2026) and its branch `fix/ims-probe-timer-and-tests`
(0f64a24), with Mora 10 Launcher 0.7.11. It ran on one phone on 2026-12-20, installed over 0.3.3 with the user data
kept: the rehearsal with the new loader passed, Android came up with the GPU, Wi-Fi and the launcher 0.7.11 as the home,
`q20-trackpad-keys` came up with its key layout, Q20 keys showed the trackpad rows, the hardware test app held
`CONTROL_DEVICE_LIGHTS` as a privileged app, and a red notification set the LED's bank with the new values and blinked it
with no driver error. Not tried there: steps by a finger on the trackpad, how the LED looks, the rear camera's colours,
mobile data (no SIM).

### Added

- Fork, from upstream: kernel 0196-0199 (upstream's 0151-0154). 0196: the trackpad sends arrow keys on a new input
  device, `q20-trackpad-keys`, one key per 26 counts (as the Zinwa Q25's keyboard driver does), with a mouse mode and
  run-time files under `/sys/devices/platform/q20-trackpad/`; keys is the default. 0197: two camera handoff states
  (a request word 0 beside a closed rail, a PLL2 BB10 left running) and freed capture buffers kept 10 s. 0198: the test
  aids build without a built-in initramfs (for upstream's hardened configuration); the help texts of the options this
  fork's release kernel builds stay as they were. 0199: raw PMIC register files of the LED, for debugging; no
  configuration sets them.
- Fork, Android 11: the trackpad's key layout and device configuration (`q20-trackpad-keys.kl`, `.idc`;
  `BlackBerry_Classic_Trackpad.idc` now says pointer, which only mouse mode uses), "Trackpad" and "Trackpad sensitivity"
  rows in Q20 keys, and the service `q20-trackpad-apply` that carries `persist.q20.trackpad.*` to the kernel, as in
  upstream's 12L tree.
- Fork, from upstream: the boot chooser repeats a launch that backed out with CPU1 not parked, up to `launch_retries`
  (2) times in the same watchdog window; the loader logs its scheduling and can raise its threads' priority
  (`loader_prio`, off). With this fork's verified TrustZone hours the repeat needs the shorter launch minimum. The
  phone-side install starts BB10's installer daemon when a job has no answer after 20 s and none runs.
- Fork, from upstream: `bb2droid gui`, upstream's Tk window over the text installer. It offers the microSD card only;
  the fork's desktop installer (`installer/gui/`) stays the way to the internal storage.
- Fork, from upstream: `assemble.py` refuses a system image and a vendor image of two builds (different build
  fingerprints: Android shows "There's an internal problem with your device" at every start). The fork compares
  `vendor-emmc.img` with `system.img` too and records its fingerprint in `release-info.txt`. `release.json` says what each
  flavour's boot bundle opens (root shell on USB, debug ramdisk, SELinux mode), from both bundles of an eMMC release.
- Fork, from upstream: the hardware test app has an LED screen. It is a privileged app in `system_ext` for one permission,
  `CONTROL_DEVICE_LIGHTS`, with its allow-list in both trees; the fork reaches `LightsManager` through reflection so
  that the app still builds against API 30. With Android 11's `lights.msm8960` the service offers no light to apps, so
  only the screen's notification blink works there.
- Fork, from upstream, in the 12L tree copy only: the hardened configuration (`devices/classic/boot/hardened.json`,
  `kernel/msm8960/hardened.config`), its own AIDL lights service with a camera and microphone indicator, the
  square-screen and hardware-key patches of Settings, the lock screen, notifications, Camera2 and LatinIME, the vold
  password check, `android/build/make-keys.py`, and the marker key that Android takes from the card's firmware area.

### Changed

- Fork, from upstream: kernel 0194 and 0195 carry upstream's later changes to its 0112 and 0142 (here 0157 and 0186) as
  patches of their own. 0194: the rear S5K3H7 reports GRBG, not GBRG (upstream's phone showed red objects blue). 0195:
  the LED bank runs on the 32 kHz clock (0x140 = 0x40) and the value is written while the bank runs; the values at full
  become red 0x36, green 0x26, blue 0x26, which looked close to white on upstream's phone. The LED's colours and
  brightness therefore differ from 0.3.1-0.3.3, where the earlier driver lit it on this fork's phone.
- Fork, from upstream: the installer asks for the phrase of a phone left open on USB by what `release.json` says the
  bundle opens, not by the flavour's name, and writes the boot chooser's marker key into the firmware area too: the
  last slot, after the fork's GPU driver on the card and in `firmware.img`. Android 11 does not read that slot; its
  markers stay in `marker.img`.
- Fork, Android 11: mobile data goes ahead by default (`ro.vendor.q20.ril.data_default=on`, upstream's 48d5155), in the
  images with telephony. This fork's phone has no SIM.
- Fork: Mora 10 Launcher is pinned at bc24ba7 (0.7.11, code 71100), up from 0.7.5: a first page of the most used apps,
  the ways to reach a contact from the search, pages that stay whole after the phone was on its side, gestures of
  one's choice with a double tap that can lock the screen, touchpad keyboards that click the icons, Active Frames in
  three rows, and one accent colour with corners in three sizes. Its manifest gains `DEVICE_POWER` and an accessibility
  service (`LockService`) for the lock.

### Fixed

- Fork, from upstream: the IMS probe compares its transaction timer signed and builds without `memmem` (0f64a24).
- Fork: on the internal storage the installer's note says the firmware files went into `firmware.img`, not into the
  card's firmware area.

## [0.3.3-testkeys] - 2026-12-20

Mora 10 Launcher 0.7.5 as the home. The kernel and the BB10-side tools are those of 0.3.2-testkeys; the Android images
were built again, from the same LineageOS tree and patches, with the new launcher. It ran on one phone on 2026-12-20,
installed over 0.3.1 with the user data kept: the search handed words to an app and the built-in browser's "Add
shortcut" put a page on the home ([README.md](README.md), Status).

### Changed

- Fork: Mora 10 Launcher is pinned at 6a7c7f7 (0.7.5, code 70500), up from 0.3.0. It brings a Hub that sorts its rows,
  shows pictures and people, has an agenda and can read the phone's own call log and text messages; a search that
  works answers out; a page of widgets, off until it is turned on; the system's font; the apps of a work profile; and
  Active Frames that can be pinned. Since 0.7.2: the home can hide the status bar; shortcuts that other apps pin
  ("Add to Home screen" of a browser) land on the home; the Hub's peek is drawn in the Hub's colour; the search can
  hand the words to chosen apps and can open on a swipe down; a pile in the Hub shows its newest unread entry. Its privapp allowlist gains `BIND_APPWIDGET`, for other apps' widgets. The
  permissions it did not have before (`READ_CALENDAR`, `READ_CALL_LOG`, `READ_SMS`, `SEND_SMS`) are not granted by the
  image: the launcher asks for each when its part is turned on. Built in the LineageOS 18.1 tree (`m Mora10Launcher`)
  and read back from the APK (0.7.2, the allowlist with its new entry); 0.7.5 needs no new permission. The APK taken
  out of this release's system image is 0.7.5 (code 70500), signed with the platform key.

### Fixed

- Fork: the launcher's settings showed "Version 11" in the image. Mora 10 Launcher is now pinned at 7d973e9, whose
  `Android.bp` stamps the app with its own version (0.3.0, code 30000) instead of leaving the tree to give it the
  platform's. Built in the LineageOS 18.1 tree (`m Mora10Launcher`) and read back from the APK; not yet in a release
  and not run on the phone.

## [0.3.2-testkeys] - 2026-12-18

Mora 10 Launcher 0.3.0 as the home. The kernel and the BB10-side tools are those of 0.3.1-testkeys; the Android images
were built again, from the same LineageOS tree, patches and device tree, with the new launcher. As a whole this release
has not been started on a phone: on the one phone, the launcher of this build was installed over the running 0.3.1
system ([README.md](README.md), Status).

### Changed

- Fork: Mora 10 Launcher 0.3.0 (2333716) in the Android 11 image, in place of a0dbb29. Its settings are an index with a
  page for each part, and what has to be chosen is asked in panels of its own instead of system dialogs. Icons, keys
  and frames give under the finger, a dragged icon lands in its place, folders open out of their icon, the search
  closes back into the page marks; on the home nothing is marked with a colour, and what has the trackpad's focus
  grows. The two corners of the bottom row and the Hub have filled icons after BB10's. Every Active Frame carries its
  app's icon in the strip, and "Frames in a row" can be set to three (one page, the seventh and eighth frame by halving
  the last places). The launcher now has an icon of its own in other launchers' app lists; its first-launch guide
  stays out of the way in the image, where it is the home and has notification access from the start. Its
  `Android.bp` and `rom/` files are unchanged; the manifest gains the guide's activity, package queries and backup
  rules. `THIRD-PARTY-NOTICES.md` and the 18.1 README named an older commit (bf3bd94) and now name this one. Built in
  the LineageOS 18.1 tree (`m Mora10Launcher`); on the phone the same commit, built by Gradle and signed with the test
  platform key, was installed over the running 0.3.1 system and kept the system app's rights (Active Frames with the
  real tasks and their pictures). The APK taken out of this release's system image was then installed there the same
  way and ran as the home. Against 0.3.0's images, file by file, the system image differs in the launcher, the build
  dates and the manifest of the camera app (it carries the date), the vendor images in the build dates, and the
  ramdisks not at all.

### Known problems

- The launcher's settings show "Version 11": the tree stamps the app with the platform's version. It is 0.3.0.

## [0.3.1-testkeys] - 2026-12-18

The notification LED for Android. The kernel, the system and vendor images and the BB10-side tools are those of
0.3.0-testkeys, byte for byte; only the command line in the two boot bundles is new. It ran on one phone, installed over
0.3.0 with the user data kept ([README.md](README.md), Status).

### Changed

- Fork: the notification LED is Android's. The four boot configurations carry `q20_led=on`, which turns on upstream's
  driver (patch 0186): it clears the blinking BB10 leaves at the handoff and gives Android the red, green and blue LEDs
  that the lights HAL (`lights.msm8960`) and the permissions of `init.classic.rc` already expected. Before, the LED
  went on blinking as BB10 had left it for as long as Android ran (seen on the phone on 2026-12-18 with 0.3.0). On the
  phone: each colour lit and turned off, and a notification blinked the LED with the screen off until the screen came
  on.

### Known problems

- In the first Android boot of this release on the phone, four bits of two cached pages of libc had turned from 1 to 0
  (the internal storage held the right data); the network stack crashed and the framework restarted every 40 s, with
  Wi-Fi going off. A restart cleared it. The cause is not known ([README.md](README.md), "Memory (RAM)").

## [0.3.0-testkeys] - 2026-12-18

Upstream's GPU work and boot chooser changes, upstream's settings for a GPU limited by fill rate where Android 11 reads
them, and the black theme in the shade. Like 0.2.2, the `standard` flavour for the internal storage, signed with the
public AOSP test keys; the kernel, the BB10-side tools and the system and vendor images are new. It ran on one phone,
installed over 0.2.2 with the user data kept: the rehearsal passed, the armed start reached the launcher about two
minutes after `go`, the GPU started cleanly ([README.md](README.md), Status).

Upstream's work of 2026-12-13 to 12-17 (meowingwhitey/bb2droid, its `main` up to 17f6313 and its branch `next/1215`
up to 0217f42, by meowingwhitey) was taken into `main` on 2026-12-17 and adapted where the fork differs. Of it, this
release runs the kernel's GPU patches, the boot chooser and the Android 11 settings; `installer/bb2droid go`, the
higher GPU clock rates and the 12L tree's own changes did not run on this fork's phone.

### Added

- Kernel, from upstream's 0145-0149 (here 0189-0193). Both Android configurations: `q20_gpu_mhz=` also takes 200, 228,
  266, 320 and 400, the GPU's clock from PLL2, each only when BB10's voltage reading allows it (compiled only, no boot
  configuration asks for them); and a GPU that BB10 hands over still busy, the state the 0.2.2 candidate once met at
  its first start: the access BB10 left stalled in the GPU's SMMU is ended and the core reset once more, and kgsl's
  first open fails at once instead of waiting 20 s and going into its hang handling. Test configuration: `echo rate
  <MHz> > /proc/q20_gpu` changes the rate without a boot. Upstream's 0150, the snapshot fix, is the fork's 0188.
- `tools/perf/phone/gpu-rates.sh`: a sweep of the GPU clock rates in one boot, with the test kernel.
- `installer/bb2droid go` (upstream 18bbe14, d79a666, b0094bb, 880664d, da87feb): one command from a prepared phone in
  BB10 to Android booting. It installs or updates, rehearses a start, arms the boot chooser and starts Android, and the
  macOS launcher of a release zip runs it. Here it takes the fork's options too: with `--storage emmc` its summary
  names what the internal-storage step writes and keeps, and it refuses to put Android on the card of a phone
  installed on the internal storage. It also uses the fork's root helper, so it works over Development Mode. Run
  against the fake phone only ([docs/install.md](docs/install.md#quick-start-one-command)).
- The Android 12L tree the fork keeps: upstream's performance work (system apps and `system_server` compiled in full,
  no mini debug info, no ScreenDecorations windows, an opaque shade and an opaque launcher under All apps,
  whole-window redraw on the GPU path, one picture per task snapshot), the "Q20 Tuner" app with the GPU and CPU clocks
  kept across boots, adb beside the USB serial shell and a cgroup hierarchy that lets init stop services (`dev`), and
  Android's answer to the boot chooser's card marker. Of these the Android 11 images take the performance settings
  (below); the rest stays in the 12L tree.
- Android 11, from upstream's performance work for a GPU limited by fill rate (2ea6d6b, 24f5d74, 2c18cf3, 06c3f47,
  382e691, ff15914, 5d22c9d), adapted: the home (Mora 10 Launcher) and the apps used most compiled in full in the image;
  no mini debug info; ueventd relabels `/sys` in its handler processes; the wallpaper never scaled; one picture per
  task snapshot; whole-window redraw on the GPU path; and an opaque scrim behind the shade for the whole pull, with the
  shade window marked opaque so that nothing under it is composed (`frameworks_base-q20-opaque-shade-11.patch`, written
  for Android 11, which has no such mark; what is behind the shade turns black at once instead of darkening). On the
  phone (one boot, 2026-12-18): ten pulls of the shade 506 frames, 21.5 % late, median 7 ms, 95th percentile 27 ms; no
  measurement of the image before on the same day.
- The Android 12L tree the fork keeps, from upstream 0217f42: a random seed kept across boots (`q20-entropy`, after a
  boot that waited 47.9 s in `vdc keymaster earlyBootEnded` for the kernel's random pool; it weakens the phone
  against someone who can read the card, `docs/security.md`), and two dex2oat threads after boot. The Android 11
  images take neither: Android 11 has no such step, and in a boot of the 0.2.2 candidate the pool was ready at
  19.5 s with no step of init waiting for it; after boot they run dex2oat on CPU0 alone
  (`dalvik.vm.dex2oat-cpu-set=0`, kept so that the UI has a core while apps are compiled), where a second thread
  would gain nothing. Both are to be tried on the phone at run time.

### Changed

- Boot chooser (upstream 3b9ea84): a new installation boots BB10 without the chooser dialog (`boot_dialog=0` is now
  the default); Android is started from the Boot Chooser app or with `boot-chooser.sh go`. The dialog with its
  countdown and automatic start is `boot_dialog=1`, the app's "Chooser at boot" switch. A phone already installed keeps
  its settings file, and with it the dialog. `default=` takes only `android` or `bbos`: any other value means BB10 and
  no automatic start (upstream ae42f32).
- Fork, installer: `--without-app` now turns the chooser dialog at boot on (`boot_dialog=1`). Without the app there is no
  other way to start Android except a root shell.
- Android, both trees (upstream 0217f42): the services that only the `dev` flavour starts are defined in
  `init.classic.dev.rc`, which `device.mk` installs for `dev` alone; `init.classic.rc` imports it. Before, their
  definitions were in rc files of both flavours and only the actions that start them asked for `dev`, so a
  `standard` image booted permissive could be asked for one by name (`ctl.start`). In the Android 11 tree these are
  the USB root shell and its gadget watcher, with the gadget rules of the serial modes 2 and 3 (`acm`,
  `acm-first`), the logcat copy and the GL test; `q20-boot.sh acm-guard` now ends at once outside a `dev` image
  booted with `androidboot.q20.usb=acm`. One order changes in a `dev` image: the GL test starts after the other
  `early-boot` actions of `init.classic.rc`. Host tests only.
- Docs (upstream aa71e24): on upstream's phone BB10 booted without the chooser dialog and Start Android in the app
  started Android; a start asked in the first 25 s after the chooser starts (`settle_s`) is answered "already
  running".
- Fork: with LineageOS's "Pure black" (the black theme of dark mode, `berry_black_theme`) the shade turns black too:
  SystemUI turns the new overlay `Q20BlackShade` (`devices/classic/android-11/device/blackshade/`) on and off with
  LineageOS's own black theme overlay (`frameworks_base-q20-black-shade.patch`), and it gives the Quick Settings panel,
  the notification cards and the brightness bar black, with neutral grey keys. Mora 10 Launcher (a0dbb29) does the
  same for its Hub, menus and search. Until now both stayed dark blue. Tried on the phone by putting the new SystemUI,
  the overlay and the launcher over the running 0.2.2 system.

## [0.2.2-testkeys] - 2026-12-13

The kernel fixes upstream made on this fork's own patches, upstream's notification LED driver, a fix for a GPU start
that ended in a kernel panic, and a boot chooser that no longer refuses Android when BB10 is slow right after its start.
Like 0.2.1, the `standard` flavour for the internal storage, signed with the public AOSP test keys; the kernel, the
BB10-side tools and the system and vendor images are new. It ran on one phone, installed over 0.2.1 with the user data
kept ([README.md](README.md), Status).

Upstream's work of 2026-12-11 and 12-12 (meowingwhitey/bb2droid, its `main` up to 3c89f06 and its branch `next/1213`
up to 23ad43d, by meowingwhitey) was taken into `main` on 2026-12-12 and adapted where the fork differs. Part of it is
upstream's fixes on this fork's own pull requests #68-#70 and #72-#74. Of that work, this release runs the kernel
fixes, the LED driver (off unless the command line has `q20_led=`, which the release's does not) and the ARM AES; the
camera HAL3 with its test app and the IMS tools are for `dev` images and the test kernel, and did not run on this
fork's phone.

### Added

- Kernel, both Android configurations: upstream's notification LED driver (patch 0186, upstream 0142 of `next/1213`)
  in place of the fork's of patch 0094: LPG banks 5, 4 and 3 with the gates in PMIC 0x12D, taken from BB10's own
  driver, levels and blinking. Still off unless the command line has `q20_led=probe` or `q20_led=on`; no boot
  configuration has it. ARM assembler AES for dm-crypt (patch 0187, upstream 0144).
- Q20 Camera Test (`tools/camera-test-app`, upstream aa98ee8): preview of each camera with a rotation override, JPEG
  stills and what the camera service reports. Built into `dev` images with the camera HAL3 (`Q20_CAMERA_HAL=camera`),
  with a minimum SDK of 30 here.
- Tools: `ims-call` (one voice call over IMS) and `imsd` (stays registered, places and takes calls) with the AMR and
  AMR-WB codecs of opencore-amr and vo-amrwbenc (THIRD-PARTY-NOTICES.md A9), more `ims-reg` options, both IP families
  in `qmi-query data`, and `tools/selinux/denials.sh`, the denial list of a running phone.
- The Android 12L tree the fork keeps: upstream's device SELinux policy and its optional, untried encryption of
  `/data`. The Android 11 images do not have either: their `q20-boot.sh` has more steps for the policy to cover, and
  their `data-grow` step fills the partition the encryption footer needs.

### Changed

- Camera HAL3 (`dev` images with the test kernel): both cameras report sensor orientation 0, so previews are upright
  (upstream measured 90 and 270 turning them).
- Boot chooser: the button, the key and the cancel file are read between the export tries at the TrustZone pet
  (upstream cfbfbff). `handoff.sh` says at its start that the screen must stay on and reports an unreadable display
  register as such (upstream 625ccb9). `serial-push.sh` stops when the computer gives no MD5 sum (upstream f9b3cea).
  `tools/perf` reads the chooser's export-at-the-pet log line.
- Android 11: the lights HAL's seven LED files are given to the system user through `/sys/class/leds/red/device`, and
  only the LED class devices and the four blink files get the label `sysfs_leds` (upstream 69d1467).

### Fixed

- Fork, kernel patch 0188: when the GPU did not start at the first open of `/dev/kgsl-3d0` (its ring buffer never went
  idle, seen once on the phone with the 0.2.2 candidate), kgsl's fault snapshot took the head of the process list for a
  process and spun on a word of `kgsl_driver` until the soft lockup detector panicked the kernel and the phone went back
  to BB10. The snapshot now leaves out the memory list when no process owns the page table. Why the GPU did not start
  that time is not known.
- Fork, boot chooser: the map of the image files on the internal storage (`emmc-map`) has 60 s instead of 30, and a map
  killed for taking too long is made once more before the storage counts as failed. Six minutes after a start of BB10
  the automatic start had refused Android with "Android's files on the internal storage failed their check" while the
  files were fine.
- Kernel, release and test configurations: the capture copy keeps a read within the room of the DSP buffer (patch
  0184, upstream 0139, a fix on patch 0114): a length the DSP reported past the buffer made the copy read beyond it
  into user space. The FunctionFS closed callback takes the mutex of the device it was bound to (0183, upstream 0137,
  on 0092). A touch lights the keyboard from boot, not only after the first five minutes, and the touch thread takes
  no keypad lock (0185, upstream 0141, on 0115). `free_one_page()` reads the pageblock type again under the zone lock
  (0182, upstream 0135, whose bounded CMA allocations for the camera capture are in the test configuration only).

## [0.2.1-testkeys] - 2026-12-11

The Quick Settings and the notifications in the look of Mora 10 Launcher, the default home, and a shade lighter than the
stock one on this phone, which renders in software. Like 0.2.0, the `standard` flavour for the internal storage, signed
with the public AOSP test keys; the kernel and the BB10-side tools are those of 0.2.0, the system and vendor images are
new. It ran on one phone, installed over the 0.2.0 installation whose user data was kept
([README.md](README.md), Status).

### Added

- Fork, SystemUI patch `frameworks_base-q20-qs-key-tiles.patch` and the device overlay: the Quick Settings and the
  notifications in the look of Mora 10 Launcher. A panel floating under the status bar (28 dp from the top instead of
  48), tiles drawn as keys with their name inside, a collapsed row of six keys over a brightness key, Wi-Fi and
  Bluetooth as wide keys showing the network or the device, a brightness key that goes under, over, left or right of
  the tiles, a row with the next alarm and the ringer modes, notifications as separate rounded cards without the
  section titles and the Manage button. The editor picks the brightness position and makes a key wide or narrow with a
  touch (settings `q20_qs_brightness_position`, `q20_qs_wide_tiles`). Lit keys take the system's accent colour; the
  framework overlay makes the launcher's azure the default accent in place of LineageOS's teal. Everything is off
  unless the overlay sets `config_q20KeyTiles`. The shade is also lighter than the stock one on this phone, which renders in software: no
  shadows, no ripples, no icon tint animations, no slow brightness glide, no shared notification background. On the
  phone, five pull-downs a run: frame time median 36 ms stock, 22-23 ms with the patch (90th percentile 48 against
  34-36 ms, 99th percentile 750 ms against 42-93 ms). Tried by putting each built SystemUI over the running system, then
  in this release, installed over 0.2.0 with the user data kept (median 22-23 ms, 99th percentile 46-48 ms).

## [0.2.0-testkeys] - 2026-12-11

The internal storage and the Wi-Fi move their data by DMA (the BAM of their controllers) instead of through the CPU,
which removes the lag of app installations: the first two entries below. Like 0.1.0, the `standard` flavour for the
internal storage, signed with the public AOSP test keys; it ran on one phone, installed over a development installation
whose user data was kept ([README.md](README.md), Status). Upstream's newer work that this release carries is in the test
kernel and the `dev` flavour only, and off here.

### Added

- Fork, kernel 0180: the eMMC's data through the controller's BAM (`q20_emmc_dma=on`, off by default). The kernel moved
  every byte of the internal storage through the SDCC FIFO with interrupts off on CPU0, which is what made app
  installations lag. SDCC1 now takes the BAM path that the microSD has had since patch 0051: the BAM is read once at the
  handoff and checked, the SPS core is registered (or the microSD's is used), SDCC1 gets its DML and BAM, a failure among
  the first 64 transfers or the fourth in all puts it back to PIO, and a probe that fails with the BAM registers SDCC1 again
  for PIO before the ramdisk opens it. The write fence is unchanged and still decides on every request before the
  controller sees it. On the phone on 2026-12-11 (test kernel, `dev` image, same boot, cache dropped): 64 MiB read from
  `/system` in 3.2 and 4.9 s against 19.7 s in PIO, 64 MiB written to `/data` and synced in 3.4 s against 19.2 s, more than
  30000 BAM transfers with no failure, system and vendor read back with the SHA-256 of the release, a random file written
  and read back from the disk unchanged, `sys.boot_completed` at 61 s of uptime against about 100. The switch is on in
  `default-emmc.json` and `development-emmc.json`; the release kernel ran with it too (64 MiB read in 1.6 s, written and
  synced in 3.1 s). `make-atags.py` knows the switch and refuses it for a
  kernel without `CONFIG_MMC_MSM_SPS_SUPPORT`; `check-image.py` has the new mappings and symbols.
- Fork, kernel 0181: the Wi-Fi chip's SDIO data through the BAM of SDCC4 (`q20_wifi_dma=on`, off by default). Like the
  eMMC, the Wi-Fi bus moved every byte through the FIFO with interrupts off on that core. SDCC4 is registered with its DML
  and BAM, the SPS core of the microSD or the eMMC is used when one is up (otherwise one is registered), a probe that
  fails with the BAM is followed by SDCC4 again for PIO, and the same watch as the eMMC's puts the host back to PIO after a
  failure among the first 64 transfers or the fourth in all. Transfers of 64 bytes or less stay PIO. On the phone on
  2026-12-11 (test kernel, `dev` image, 5 GHz at 150 Mbit/s, switching between PIO and BAM in the same boot): uploads
  to a computer on the same network 5.0-6.2 MB/s against 3.0-3.4 in PIO with the CPU busy 21-28 % against 51-79 %;
  downloads from the internet 6.5-7.9 MB/s against 5.1-6.4 with the softirq time down from about 40 % to 15 %;
  more than 900000 BAM transfers with no failure, eight switches between the modes. The limit of a download is no
  longer the CPU (bcmdhd's `dhd_dpc` thread works 41 % of a core and waits on the bus for the rest). The switch is on in
  `default-emmc.json` and `development-emmc.json` (the microSD files keep the Wi-Fi in PIO: that pairing has not run); the
  release kernel ran with it too, with no failed transfer in more than 240000.

None of the entries that follow has run on this fork's phone. They are upstream's work
(meowingwhitey/bb2droid, commits of 2026-12-08 to 2026-12-11, by meowingwhitey), taken into `main`
on 2026-12-11 and adapted where the fork differs; upstream ran most of it on its own phone.

- Test kernel (`q20_android_test_defconfig` only; each part off without its boot word): kernel
  patches 0154-0178. Standby while blanked (`q20_standby=`, upstream 0108, 0115); camera capture
  through CSI, ISPIF and the VFE with V4L2 nodes (`q20_cam=v4l2`, `v4l2,pll2`; upstream 0111-0113,
  0122), its power hold in `board-q20-campower.c`; the modem BB10 left running: QMUX control
  channels as `/dev/smdcntl0-9` behind a QMI allow-list, packet data over the A2 BAM-DMUX as
  `rmnet0` and `rmnet1`, SMS, call control and IMS messages behind `q20_modem_allow=`
  (`q20_modem=`, upstream 0116-0121, 0123, 0124, 0129-0134); the voice of circuit-switched calls
  through the audio DSP (`q20_audio_voice=on`, upstream 0125-0128). `check-image.py`,
  `check-android-config.py` and `make-atags.py` carry upstream's rules for all of it.
- Android 11, `dev` flavour only: upstream's QMI RIL as `libril-q20` behind `Q20_WITH_TELEPHONY=true`
  (data held until `setprop vendor.q20.ril.data on`; SMS and calls with the kernel's
  `q20_modem_allow=wms,voice`), the call voice of the CAF audio HAL (upstream's two patches, the
  earpiece and voice-call paths) behind the same switch, and upstream's camera HAL3 as
  `Q20_CAMERA_HAL=camera` (`camera.q20v4l2`, with upstream's YUV buffers in gralloc.q20ion for such
  an image). All need the test kernel. The `standard` flavour refuses telephony, the voice and the
  HAL3.
- Tools: `tools/camera-probe` (camera finder for BB10, frame tools), `tools/ims-probe`, the data
  call and NAS reads of `tools/modem-sim` (`modem-data.sh`), the wakeup measurement of `tools/perf`,
  a serial watcher that reopens a port that stopped delivering.
- The Android 12L tree the fork keeps is upstream's of 2026-12-11.

### Changed

- Fork: kernel patch 0179 keeps the voice gate of patch 0169 out of a kernel without the voice
  driver, so the release kernel, which has sound here, has the audio code it had: built from
  patches 0001-0179 it has the symbols of the one of 0001-0153, and differs only in an argument of
  two log messages.
- The standard flavour fixes `Q20_WITH_TELEPHONY=false` and refuses `CONFIG_SND_SOC_VOICE` and
  `q20_audio_voice=` on the command line (as upstream).

- README: a step-by-step guide at the top, from rooting the phone to starting Android. Its first
  step names where the AutoRoot autoloader comes from, the AutoRoot authors' Telegram channel
  (<https://t.me/bb10root>), which is their work and not this project's; `docs/install.md` and the
  credits name it too.

## [0.1.0-testkeys] - 2026-12-11

The fork's first release: Android 11 (LineageOS 18.1) on the BlackBerry Classic, on its internal storage, as the `standard`
flavour signed with the public AOSP test keys. It holds everything below, upstream's work that was never released on its own
included. It ran on one phone ([README.md](README.md), Status).

### Added

- Fork: a release for the internal storage says how many entries the write fence of its kernel
  takes. `tools/release/assemble.py` writes `emmc_fence_entries` into `release.json` (and
  `release-info.txt`), read from the patch series the kernel was built from: the last value a
  patch gives `Q20_EMMC_MAX_EXTENTS`, 64 today. `installer/lib/release.py` takes the key as an
  optional one (a number from 1 to 4096; anything else refuses the release) and offers it as
  `Release.emmc_fence_entries`. The installer's own count of a user data's pieces still uses 64,
  the smallest table of the series; reading the release's number comes with the kernel patch
  that makes the table larger. A release for the card alone does not carry the key.
- Fork: the Adreno user-space driver is out of the images that are published, and the installer
  brings it. Its ten files come from a repository that states no licence for them, so a `standard`
  image is now built without them (`Q20_GPU_DRIVER_IN_IMAGE=false`, fixed for the flavour;
  `assemble.py` refuses a `standard` vendor image that holds one, told by the SHA-256 values of
  the image's files in the build record). Not run on a phone yet in either state.
  - The installer (`lib/gpudriver.py`) fetches the files for the `standard` flavour from the
    source and commits the build uses, takes each only with the size and SHA-256 of
    `lib/profile.py`, keeps them in `cache/gpu-driver/`, and has BB10 write them, compressed, into
    the firmware area after its own Wi-Fi and Bluetooth files (3 MiB as before; the driver takes
    1.9 MB of the 2.6 MB that were free). `--gpu-driver FOLDER` takes them from a folder,
    `--without-gpu-driver` takes none. A file that cannot be had refuses the run before the phone
    is changed; a dry run fetches nothing; `uninstall` clears the area and the driver with it.
  - Android 11 tree: the vendor image has a link at each file's path into a tmpfs;
    `q20-boot.sh firmware-import` unpacks the files there at boot and keeps them only when all ten
    match `/vendor/etc/q20-gpu-driver.txt`. Without a complete driver
    `androidboot.q20.gfx=adreno` falls back to `sw` (SwiftShader) with the software path's
    settings, and the kernel log says so. init's graphics actions moved from early-init, init and
    post-fs to late-fs and act on `vendor.q20.gfx`, the path in use.
  - One set of values in three places, compared by host tests: `installer/lib/profile.py`, the
    device tree's `gpu-driver/q20-gpu-driver.txt`, and the build's
    `proprietary-files-graphics.txt`. `docs/install.md` ("The GPU driver") says what is fetched
    and from where; `THIRD-PARTY-NOTICES.md` (D1) says where the files end up.
- Fork: upstream's `tools/modem-sim` (BB10's SIM and network status with identifiers masked, a
  read-only list of the modem's QMUX channels, a status client that writes only when approved),
  with its host test in CI. Developer tools for the telephony plan in
  `docs/hardware/telephony.md`; nothing in the images uses them. `serial-query.py --dir` copies
  `qmi-query` elsewhere than `/tmp`, for the root shell of a dev Android image.
- Fork: `tools/cal-check`, check C of the telephony plan: hashes of everything below `user0`
  (calibration, per-phone data, BB10's OS and the modem firmware) taken twice within one Linux
  run and compared on the phone, read-only, printing `same` or the names of the changed areas and
  never a hash. Not yet run on a phone.
- Fork: the Android 11 tree's telephony switch (`Q20_WITH_TELEPHONY`, off) is wired for the port of
  upstream's QMI RIL: the RIL module `libril-q20` and its library path, the QMUX device nodes for
  the radio user only with `androidboot.q20.modem=on`, their SELinux label, the radio HAL in the
  VINTF manifest without the OEM hook, mobile data and roaming off by default. A build with the
  switch stops until the RIL is ported. Images without it do not change.
- Fork, kernel 0153: the write fence of the internal storage takes 256 allow entries instead of 64
  (`Q20_EMMC_MAX_EXTENTS`, 2 KiB of bss), one per extent of userdata and the marker file, so a
  userdata up to the 12 GiB the installer offers fits. Nothing else in the fence changes: the same
  checks, the same seal, the same user0 bounds. The installer believes a larger table only when the
  release says so (`emmc_fence_entries` in `release.json`); otherwise it assumes 64. Not yet run on
  a phone.
- Fork: Android's user data on the internal storage can be made bigger without losing it:
  `install --storage emmc --userdata-gib N` with a larger N grows `userdata.img` in place
  (`emmc-map grow`, `DCMD_FSYS_PREGROW_FILE` on the existing file, in-place mode), proves the new map
  and puts it into the boot bundle; at its next start Android checks its ext4 file system and grows
  it to the new size before `/data` is mounted (`q20-boot.sh data-grow`: `e2fsck -f -p`, then
  `resize2fs`). A smaller N is refused, an interrupted run continues. The installer now counts the
  entries the kernel's write fence needs (one per extent of userdata and the marker file; the fence
  takes 64): it refuses a plan over that before writing anything, and a proved map over it is not
  recorded. Before, a userdata above about 7 GiB, which the installer accepted up to 12 GiB, needed
  more entries than the fence takes, so Android could not start (read from the code, not seen on a
  phone). Host-tested; not yet run on a phone.
- Fork: "Android first" on the internal storage. A fifth file, `marker.img` (1 MiB), made and mapped
  by the installer, carries the boot chooser's markers: its header holds the chooser's secret marker
  key, written on the phone. `q20-emmc-init` lets its extents through the write fence next to
  userdata's (the fence's rules are unchanged) and maps it as the writable dm device `marker`.
  Android writes a started-fine marker 60 s after `sys.boot_completed=1`, so the chooser's failure
  count goes back to 0 and its automatic start keeps going, and "Restart to BB10" in the power
  menu's restart submenu (a SystemUI patch of the Android 11 series) writes a marker that keeps the
  next start of BB10 on BB10. The chooser reads both at the next start of BB10, uses each once by
  recording its nonce, and never writes the file. An installation from before gets the file at the
  next `install`. Host-tested (chooser S80-S84, installer, android `Marker`, emmc-init); not yet run
  on a phone.
- Fork: a `standard` release can be signed with the public AOSP test keys when it says so, by the
  maintainer's decision of 2026-12-10 for the project's public releases. It takes two requests:
  `BB2DROID_TEST_KEYS=1` for the Android build (no key folder with it; the images then say
  `ro.build.tags=test-keys`) and `--test-keys` for `tools/release/assemble.py`, which then requires
  the AOSP test platform certificate, that tag, a build record of the build's default keys, a
  version ending in `-testkeys` and a folder name containing `test-keys`, and writes
  `signing=aosp-test-keys` into `release-info.txt`. Without both, the AOSP test keys stay refused
  for `standard`, and every other rule of the flavour is unchanged. `docs/security.md` (item 1 of
  the minimum bar) says what such a signature is worth: anyone can make it.
- Fork: upstream's kernel fixes and charging by meowingwhitey (upstream commits fb71b43 and
  73728bb), as kernel patches 0142-0147, not yet run on this fork's phone. Both kernels get the
  USB serial fix (a shell on ttyGS0 no longer hangs after two quick USB re-plugs) and the CMA fix
  (cma_mutex unlocked once per allocation). The test configuration gets the torch without the
  chip timer (no stop at 23 s, the chip's supply off at a panic) and charging the way BB10 does
  (`q20_charge=on`: 425/1075 mA by temperature, end of charge in software, 8 hours at most, off
  until reboot on any surprise). 0145 is upstream's 0109 without the standby option. The
  development boot configurations carry `q20_batt=on,rt,adc q20_charge=on`. `check-image.py`,
  `check-android-config.py` and `make-atags.py` check them as upstream's do; `check-image.py`
  also takes a value of the SDCC1 range inside `kallsyms_names` for name bytes, as its IMEM item
  already did. The boot bundle host test checks `development.json` against a stand-in test
  kernel (upstream's b5b22c1).
- Fork: upstream's WebView change (upstream commit 2a59e11) in the Android 11 tree
  (`devices/classic/android-11/device/webview/`), not yet run on a phone. The system WebView's
  GPU context may fall back to OpenGL ES 2.0 on the Adreno 225, WebGL and WebGPU stay off for
  web pages, and an overlay keeps the system WebView the only provider. Upstream wrote it for
  Chromium 158. The four instructions were found again in LineageOS 18.1's Chromium 156, with
  the same bytes and checked by the strings of their functions. The script also takes the zeros
  that put the 156 APK's signing block on a page.
- Fork: `Q20_CAMERA_HAL := donor` in the Android 11 tree (dev flavour only, not built yet,
  `docs/hardware/camera.md` section 7b). Motorola's HAL1 camera stack (Moto X 2013) is fetched
  at build time and checked by sha256, never published. It comes with shims for its old symbols,
  a HAL wrapper that keeps the torch, the camera daemon's service and the camera nodes. The ION
  gralloc places camera buffers in the camera's carve-out heap.
- Fork: the rest of the rear camera's kernel stack, test configuration only, written in one go
  and not yet run on a phone (kernel patches 0132-0139, `docs/hardware/camera.md` section 7b). It
  has Motorola's camera daemon commands, physical buffer addresses for camera blocks without an
  IOMMU, the media device model with orientation, and board registers for the lens actuator.
  `q20_cam=stack` also registers CSI PHY 0, CSID 0, ISPIF and VFE with their clocks at the LOW
  corner and the VFE power domain (`board-q20-camclk.c`), a 64 MiB carve-out ION heap with id 25,
  the DRV201 lens and `/proc/q20_camstack`. The rear sensor's clock runs at 24 MHz while the
  camera driver holds it.
- Fork: camera milestone M1, test configuration only (kernel patches 0127-0129,
  `docs/hardware/camera.md` section 7b): with `q20_cam=stack` the camera power file lets a
  camera driver hold the rear camera powered with BB10's sequence, the OmniVision OV8835 driver
  ported from Motorola's MSM8960DT kernel probes the sensor at boot (ID at 0x300A), and the
  camera server registers it. No CSI, VFE or camera clock yet. The first try on a phone panicked
  0.8 s into the boot: the camera core's gesture subdevice registered before the camera server
  existed. Patch 0130 makes the server refuse such early subdevices and registers it at
  arch_initcall.
- Fork: upstream's torch and camera work by meowingwhitey (upstream commits 5aaf200, 210f703,
  c236e73), test configuration only: kernel patches 0117-0125 (GSBI8 I2C and the MAX77387 torch,
  `q20_torch=on`; the camera power and sensor ID probe, `q20_cam=on`, `/proc/q20_cam`; the Krait
  clock switch, `q20_cpufreq=on`; slower polls while the screen is blanked, `q20_screenoff=on`) with
  upstream's image checks, and the torch-only camera HAL `camera.q20` in the Android 11 tree (dev
  flavour), so that the Quick Settings flashlight drives the torch. The probe is
  `board-q20-campower.c` / `CONFIG_Q20_CAMERA_POWER` here, because the fork's read-only camera
  state check (patch 0097) holds upstream's names. The development boot configurations carry
  `q20_torch=on q20_cam=on`. Built and host-tested; not yet run on a phone with Android 11.
- Fork giannoccarol/bb2droid ([FORK.md](FORK.md)): a desktop installer, `installer/gui`, that
  runs `installer/bb2droid` in a window with the look of BlackBerry 10 on Linux, Windows and
  macOS (`bb2droid-desktop.pyw`), with the same checks, steps, log and typed confirmations, and a
  reproducible zip for download (`installer/gui/package.py`). Its server listens on 127.0.0.1
  only and needs the token of its start. Host-tested against the installer's fake phone; not yet
  run with a phone.
- Fork: the installer reaches the root shell also as `devuser` through a root helper
  (`login_user`, `root_helper` in the file `config`), for phones rooted with Development Mode and
  a helper such as `/base/bin/__root` instead of a root SSH key. `status` has run on a phone
  this way; an installation has not.
- Fork: groundwork for the roadmap items of FORK.md, one study per item in `docs/hardware/` and
  what could be written without a phone: charge control `q20_chg=limit` and `chg=stop` (kernel
  0085-0088), a checked TSENS calibration (0089) and an optional Thermal HAL, a bounded test
  suspend in the test configuration (0090-0091), USB fixes for adb and MTP (0092-0093), the
  notification LED driver, off unless `q20_led=` (0094-0095), no `/dev/reset_modem` (0096), a
  read-only camera and flash state report in the test configuration (0097-0098), swipe lock in
  dev images, and read-only probes (`tools/charge-probe`, `thermal-probe`, `led-probe`,
  `gnss-probe`, `audio-probe`, `modem-probe`). Built and host-tested; none of it has run on a
  phone yet.
- Fork: the boot chooser exports the TrustZone watchdog state at the pet itself, tried again each
  second for a few seconds, instead of after a status call: on a phone a late check had cost a
  whole period of 480 s. From `go` to the switch now takes about two and a half minutes there
  ([docs/boot-time.md](docs/boot-time.md)).
- Fork: the installation on the internal storage through the installer: `install --storage emmc
  [--userdata-gib N]` (`installer/phone/emmc.sh`, `installer/lib/emmc.py`), the boot chooser's
  `storage=emmc` with the map re-checked before every start, the desktop installer's choice, kernel
  eMMC support in `q20_android_defconfig` (patch 0084), BB10's Wi-Fi, Bluetooth and GPU files in a
  mapped `firmware.img` (dm-3), and the map slot of a release ramdisk (`--emmc-map-slot`).
  Run on a phone through the desktop installer (docs/emmc-install-guide.md, with screenshots), with
  `--without-app` for a phone whose app installer does not take the unsigned app.
- Fork: Android 11 (LineageOS 18.1) started from the internal storage, to the launcher:
  `android/emmc-init` (a first step in the ramdisk that checks the map, seals the kernel's allow
  table and builds the device-mapper devices) and the device tree's `Q20_STORAGE=emmc`. Not yet
  part of the installer or the boot chooser.
- Fork: `tools/release/assemble.py` makes releases of the Android 11 tree (`--device-tree
  android-11`) and adds the files of the installation on the internal storage (`--emmc-ramdisk`,
  `--emmc-vendor`, `--emmc-build-record`): `emmc-map`, `boot-emmc.bundle` (the eMMC ramdisk with
  `android/emmc-init` and the empty map slot, checked to take a map through `installer/lib/emmc.py`)
  and `vendor-emmc.img`. A release without these options is unchanged. Host-tested; no release made
  this way has been installed on a phone yet.
- Fork: `tools/host-run/handoff.sh` stops before the handoff when the screen is off, because the
  kernel then finds no panel and Android's graphics restart in a loop.
- Fork: the eMMC on SDCC1 behind a write fence in the test kernel (patches 0081, 0082,
  `q20_emmc=on|rw`, `/proc/q20_emmc`). Run on a phone: reads, refusals, and a write inside the
  sealed allow table read back from BB10.
- Fork: `bb10/emmc-map`, the first piece of the installation on the internal storage
  ([docs/emmc-install.md](docs/emmc-install.md)): it creates the image files in BB10's data
  partition, prints where they lie on the eMMC and proves it by reading the sectors back. It
  never writes to a device. Run on a phone with a test file: the map is verified, and files in
  `/var` turn out to be stored unencrypted on the eMMC.
- Initial import of the project: the BB10-side loader, payload, boot chooser and boot chooser
  app; the MSM8960 kernel patch series with its build and check scripts; the LineageOS 19.1
  build environment, source patches and device tree for the BlackBerry Classic; the SD-card
  writer; developer tools; documentation.
- An installer and uninstaller, `installer/bb2droid` (`install`, `uninstall`, `status`, `logs`).
  They run on a computer and do their work through the phone over SSH: they check a release
  folder, lay out the microSD card that is in the phone and write `system` and `vendor` to it
  after a typed confirmation, place the BB10-side programs and the boot chooser app, and keep a
  manifest on the phone that removal follows and from which an interrupted run continues. The
  autostart hook is placed only on request (`--with-autostart`). `--wipe-android-data` erases
  the Android user data and keeps the rest of the card. A host test runs both against a fake
  phone that has only the commands and objects of a real one.
  - Step `wifi-bt`: on the phone, copies BB10's own Wi-Fi firmware, Wi-Fi calibration file,
    Bluetooth patch file and GPU microcode for chips of patch level 5 into a firmware area of
    the card (MiB 1 to 3, outside every partition), after checking them against pinned SHA-256
    values and sizes. `uninstall`
    overwrites the area with zeros. Not yet run on a phone.
  - The app step stops with a message when the phone is locked; the next `install` continues
    from there.
  - Changes after the first run on a phone: the SSH algorithms the phone completes, the battery
    level read from the object BB10 has, the `cksum` answer with three fields, no `rmdir` (BB10
    has none), an app package path short enough for the stock installer, a hook folder with dots
    in its name in the manifest, the boot chooser's run folder created, a folder of older tools
    alone no longer taken for an older installation; `finish` starts the boot chooser's
    service; a lock that cannot be released is reported with the option that breaks it.
- Fork: upstream's release zip and guided installer by meowingwhitey (upstream commit cd6b5d5),
  in this fork run against the fake phone only. `tools/release/package.py` packs a release
  folder, the installer, the licence texts, `README.txt`, `SHA256SUMS` and a macOS launcher,
  `Install bb2droid.command`, under one folder, with the same bytes from the same inputs, and a
  `.sha256` file next to it. A `dev` release is packed only with `--allow-dev`. The launcher
  checks for `python3` and runs the new `installer/bb2droid guided`, which asks once for the path
  of the SSH key, shows `status` and a dry run, lists the phrases to type, installs after `yes`,
  waits for the phone to be unlocked before the app, and ends with what to do next.
  `install --release` also takes the zip: it is checked before anything is unpacked and before
  the phone is contacted. What the fork changes: the zip carries the installer's files for the
  internal storage, and `install --release <zip> --storage emmc` works as with a folder;
  `guided` and the launcher install on the microSD card only and refuse `--storage emmc`; a
  `standard` release that says it is signed with the public AOSP test keys
  (`signing=aosp-test-keys`) is packed for publication, with `-test-keys` at the end of its top
  folder, a zip name that must contain `test-keys`, and a `README.txt` that says what the
  signature is worth; `README.txt` names the fork's repository and the Android version of the
  release.
- `tools/release/assemble.py` makes the release folder the installer takes from finished build
  outputs. It builds nothing: it checks the kernel, the ramdisk and the images against their
  build records and the flavour's rules, makes the ramdisk and the boot bundle, writes
  `release.json` and `release-info.txt`, and reads the folder back with the installer's own
  module. For images with the Bluetooth HAL it requires `q20_bt=on` on the command line.
- Two image flavours, `standard` and `dev`, defined in `devices/classic/android/flavours.json`
  and read by the Android build (`android/build/flavour.py`) and the release assembly.
  `standard`: the builder's own keys, the plain ramdisk, no USB root shell, no copy of logcat
  into the kernel log, the stock lock screen and setup wizard, and no BlackBerry files in the
  images. `BB2DROID_FLAVOUR` is required. No `standard` image has been built yet.
- The hardware test app (`tools/hwtest-app`) is part of every image of both flavours as
  `/vendor/app/Q20HwTest`, compiled from source by the Android build and signed with the image's
  default key. `install-device-tree.sh` copies its sources into the device tree; the build record's
  device tree state covers them.
- Signing with the builder's own keys: `BB2DROID_SIGNING_KEYS` names a key folder that
  `android/build/run.sh` mounts read-only for the build. `standard` requires one and refuses the
  AOSP test keys; `BB2DROID_SIGNING_KEYS=aosp-test` signs a `dev` build with the public AOSP
  test keys through the same path.
- The build record `bb2droid-build.json` (flavour, switches, signing certificates, hash and file
  list of each image, the certificate of every app, the state of the device tree), and
  `android/build/export.sh`, which copies the record and its images out of the build volume and
  checks their hashes.
- A boot-loop failsafe in the autostart hook: after three starts in a row that did not stay up
  ten minutes the hook stops starting the boot chain; Volume Down held at boot skips one start.
  Host test only; not yet run on a phone.
- `CONFIG_Q20_AUDIO_PROBE`, in the test kernel configuration only (patches 0065 to 0067): with
  `q20_audio=state` the kernel logs the audio clocks, the codec's pins and rails; with
  `q20_audio=probe` it also brings up the SLIMbus manager, resets the WCD9310 codec and reads
  its ID. No sound card. `tools/audio-probe` has read-only scripts for BB10 and the Linux test
  shell. Not yet run on a phone.
- `tools/modem-probe`: a read-only check of the modem's shared-memory state, on BB10 and in the
  Linux test shell, with a decoder that compares snapshots from before and after the handoff. It
  can show crash and stop markers; it cannot show that the modem is alive.
- `tools/perf`: performance measurements on a running phone (boot timeline, app launch,
  scrolling, memory, CPU, battery) through the USB root shell of the development configuration,
  and their summaries and comparisons on the computer. The phone side prints only measurement
  records.
- Host tests of the sensors HAL against a fake sysfs, of the Android boot helpers and the files
  that implement the flavours (`android/hosttest`), of the boot bundle script, the start-up code,
  the release assembly, the failsafe, the audio and modem probe scripts and the performance
  scripts.
- Continuous integration: `host-tests` runs the new host tests; `bb10-host` runs the boot bundle
  script, release assembly and start-up code tests; `kernel-build` also builds
  `q20_android_defconfig` without the GPU microcode (`kernel/msm8960/no-gpu-firmware.config`)
  and runs `check-android-config.py` and the second core's entry test on it.

### Changed

- Fork: item 11 of the minimum bar for a `standard` image is rewritten, and `assemble.py` now
  requires what it refused. The item asked for "a finite watchdog deadline so that a hung Android
  returns to BB10", and `assemble.py` refused `q20_wdt_max=0`. But `q20_wdt_max` is a maximum
  uptime: with a number N the kernel stops petting N seconds after boot and the phone is reset
  within 45 s, healthy or not, and a command line without the word gets the kernel's default of
  240 s. So the old wording asked for a setting that resets every healthy phone, and accepted a
  command line that resets it after five minutes. Now a `standard` command line must have
  `q20_wdt=takeover`, `q20_wdt_max=0`, `q20_tz=pet` and `q20_tft=pet`, each exactly once
  (`required_command_line` in `flavours.json`): the kernel pets its three watchdogs itself and for
  ever, and a kernel that stops (panic, oops, soft lockup, stopped timers or work items) returns
  the phone to BB10 within about a minute. `default.json` and `default-emmc.json` already had the
  four words, so a `standard` release now assembles from them. What the item does not give is
  said in `docs/security.md` in plain words: a hung Android with a live kernel is reset by
  nothing, and the way out is the power key held for about 15 seconds. A watchdog that Android
  has to renew is on the roadmap in `FORK.md`.

- Fork: `default.json` and `default-emmc.json` name the copy of logcat into the kernel log as off
  (`androidboot.q20.logkmsg=0`). A `standard` image never started it, but `assemble.py` refuses the
  word `=1` for `standard`, so no release could be assembled from the two files. A host test
  checks that neither has a word of item 5 of the minimum bar. `q20_wdt_max=0` is still refused.

- Fork, kernel 0150 and 0151: the torch and charging are in the release kernel and the `standard`
  flavour, after both ran on the fork's phone with the test kernel on 2026-12-10.
  - Torch (without the chip timer, kernel 0143): the Quick Settings tile switched it, and through
    sysfs it stayed on for 35 s and went off on request, with no fault, bus error or failed
    read-back. Before, the chip ended it at 23 s.
  - Charging (`q20_charge=on`, kernel 0144-0146): at 100 % with the cable in, 4334 mV, 75 mA going
    in, 25.2 °C from the ADC; 40 writes, no error, no refusal, no fail-safe.
  - **Known, the next fix:** on a full battery the supervisor starts a charge again about every
    40 s (10 starts and 10 end-of-charge stops in 405 s). Its start threshold, VDD_MAX - 60 mV =
    4290 mV, is above the voltage the full cell rests at (about 4278 mV). Every write is one of
    BB10's values, but the cell is held near 4.33 V and Android's charging state flips with it. A
    rest after an end of charge is to follow.
  - `q20_android_defconfig` builds `CONFIG_Q20_TORCH` and `CONFIG_Q20_CHARGE`, with no code change;
    `default.json` and `default-emmc.json` carry `q20_batt=on,rt,adc q20_charge=on q20_torch=on`
    and now differ from the development ones by the USB shell word alone.
  - The torch-only camera HAL is the default of both flavours. One more release rule changes with
    it: `flavours.json` fixes `Q20_CAMERA_HAL=torch` for `standard` (it was `none`); the donor HAL
    stays refused for it.
  - `check-image.py` and `check-android-config.py` apply every torch and charge rule to both
    Android profiles. One rule is written per profile: the charge hook of the screen-off polls
    must be called by the screen-off code in the test kernel, and by nothing in the release
    kernel, where that code stays a test aid.
  - The boot bundle host test expects the release kernel to take `development.json`, which has no
    test-only kernel word left, and checks the refusal with `q20_screenoff=on` added to a copy.
  - Not tried on the phone: a charge from a low battery to its end, the temperature rows outside
    18-42 °C, the torch's 300 s limit and its supply cut at a panic. The release kernel and a
    `standard` image have not been booted on a phone.
- Fork, kernel 0148: the speaker and the microphone are in the release kernel and the `standard`
  flavour. They ran on the fork's phone with the test kernel and `dev` images (2026-12-08 and
  since). `q20_android_defconfig` now builds the same sound code (SLIMbus, the WCD9310 core, the
  card `q20-classic-snd`), with no code change; `default.json` and `default-emmc.json` carry
  `q20_audio=play,pll4vote,rebootbus,adoptsat q20_audio_amp=pm:18`; the CAF audio HAL is the
  default of both flavours (`Q20_AUDIO_HAL=stub` still builds the silent one).
  `check-image.py` and `check-android-config.py` apply every sound rule to both Android
  profiles: no voice path, no DSP loader, no ADSP RPC, the reviewed PMIC, FIFO, IPC, SLIMbus and
  amplifier writes. One release rule is removed: `flavours.json` no longer makes the `standard`
  flavour refuse a kernel with `CONFIG_Q20_AUDIO_PROBE` ("codec probe over SLIMbus, a test aid").
  The sound card needs that option (`CONFIG_Q20_AUDIO_PLAY` depends on it), so it cannot stay off
  in a kernel that has sound; no other rule of the flavour changes. The release kernel and a
  `standard` image have not been booted on a phone.
- Fork: the development boot configurations no longer carry `q20_cam=stack`. The unfinished
  camera stack took 64 MiB for a heap nothing used and registered a camera server whose probe
  failed, and a query of its media device then panicked the kernel. The kernel code is unchanged
  and still starts with that word. "Without a `q20_cam=` word no camera code runs" was wrong: the
  camera core's gesture initcall runs in every test kernel, and without the camera server it
  panicked 0.29 s into the boot (see "Fixed", kernel 0149). The torch (`q20_torch=on`) and the
  torch-only camera HAL are not affected.
- Fork, kernel 0131: WFI after the SPM check (`CONFIG_Q20_IDLE`, patch 0092) is built in the release
  kernel too, and `q20_idle=wfi` is on the release command lines (`default.json`,
  `default-emmc.json`) and the development eMMC one. Tried live on a phone: the cores idle in WFI
  instead of spinning at 1512 MHz, every IPI round answered, the SoC about 3 °C cooler. The image and
  configuration checks apply the idle checks to the release profile and require the option there.

- Fork, Android 11, performance (first batch of `docs/performance-research.md`, not yet measured
  on a phone):
  - the five scheduling profiles join groups of the cpu controller (`configs/task_profiles.json`
    and the `/dev/cpuctl` groups of `init.classic.rc`), so background apps no longer get the same
    CPU share as the app on screen on a kernel without schedtune and cpuset;
  - `sys.use_fifo_ui=1`, dex2oat on CPU0 only after boot (`dalvik.vm.dex2oat-cpu-set`), at most
    three background services starting at once after boot;
  - read-ahead of 512 KiB during boot and 128 KiB afterwards also on `dm-0`, `dm-1` and `dm-2`;
  - system_server compiled with `speed` instead of `speed-profile`;
  - zram of 768 MiB, started at `sys.boot_completed`; KSM after boot on the deferrable timer;
  - kernel 0116: the ROW I/O scheduler is built, and init picks it for the eMMC.

- The BB10-side programs are linked with the project's own start-up code
  (`bb10/common/start.S`, `start-libc.c`) instead of start-up objects of the BlackBerry SDK.
  Every build checks its link map and fails when SDK code is linked in.
- `q20_android_defconfig` is the release kernel: the Classic's drivers with the same options as
  the test configuration, without the built-in initramfs, `/dev/mem`, the input event log (now
  `CONFIG_Q20_INPUT_LOG`, test configuration only) and `user.*` attributes on tmpfs, and with
  the kernel log restricted to privileged readers. `bb10/loader/make-boot-bundle.sh` takes it by
  default and refuses a command line with a switch the kernel has no code for. Not yet booted on
  a phone. The two boot configurations no longer have `q20_clkmeas=on` and the `debug` words of
  `q20_touch=` and `q20_tpad=`.
- `android/ramdisk/mk-q20-ramdisk.py` makes the plain ramdisk by default; `--debug` makes the
  debug ramdisk of the `dev` flavour.
- Bluetooth is in the default build (`Q20_WITH_BLUETOOTH=false` leaves it out). The radio is off
  after a fresh installation (`def_bluetooth_on=false`). Not yet run on a phone in this form.
- The Wi-Fi and Bluetooth files come from the card's firmware area instead of the vendor image.
  At boot Android takes the copies whose SHA-256 and size are listed in
  `/vendor/etc/q20-firmware.txt` and places them in a read-only tmpfs; the release kernel's
  Wi-Fi driver looks there by default (patch 0068). `Q20_FIRMWARE_IN_IMAGE=true` still puts the
  files into a `dev` vendor image. Not yet run on a phone.
- No kernel builds in the GPU microcode `a225p5_pm4.fw` any more, for which no licence to
  redistribute is known (patches 0071, 0072). The Classic's GPU, given chip id 2.2.0.6, runs
  `a225_pm4.fw` and `a225_pfp.fw`, which stay built in. With the chip id set to patch level 5
  the kernel asks the file system for `a225p5_pm4.fw`: the installer copies BB10's own copy into
  the card's firmware area, Android checks it and ueventd serves it from
  `/mnt/vendor/q20-firmware`. `check-image.py`, `check-android-config.py` and the `standard`
  flavour refuse a kernel that has it; `standard` images must not carry it. Not yet run on a
  phone.
- A GPU microcode file that cannot be read fails the open of `/dev/kgsl-3d0` instead of
  stopping the kernel (patch 0070), and a successful read logs the names, sizes and versions of
  the microcode. Not yet run on a phone.

### Removed

- Writing a card from the computer: the `mac:` and `qnx` targets of
  `installer/sdcard/sdcard-write.sh`, and the scripts `sdcard-put.sh` (in `installer/sdcard`)
  and `sd-put.sh` (in `tools/host-run`). The installer writes the card, through the phone;
  `sdcard-write.sh` applies a plan to an ordinary file only.

### Fixed

- Fork: a run of the installer that goes on after an interrupted one puts the chooser back to
  rehearsal mode when it places tools or a boot bundle, as an update does. Such a run finds the
  manifest state `installing`, did not count as an update, and left an armed chooser armed with a
  boot bundle that had not run on the phone (a phone on 2026-12-11, after a growth of the user
  data whose first run lost its connection: a start meant as a rehearsal was the handoff). The
  last lines of `install` now say rehearsal mode only for a first installation or when this run
  made it so, and otherwise that the armed setting was left as it was; before, they said
  `armed=0` after every run.
- Fork: a grown user data stayed at its old size on the phone. `q20-boot.sh data-grow` checked the
  file system and then `resize2fs` refused it with "Please run 'e2fsck -f' first" (a phone on
  2026-12-11, userdata grown from 6 to 8 GiB: the file system stayed at 1572864 blocks, was
  checked again and mounted, with its files). The phone has no clock before `/data` is mounted, and
  `e2fsck` does not record a check made at a time before 2010, so the last check always looked
  older than the last mount. `resize2fs` now runs with `-f`, right after the check has passed.
  `android/hosttest` has the case with real e2fsprogs: a check that is not recorded, a refusal
  without `-f`, and the grown file system with its files.
- Fork: through Development Mode and a root helper, a command that failed before it had read its
  data left the data to the helper's root shell, which would read on and take it for commands: up
  to 64 MiB of an image after a refused `emmc.sh put`, an uploaded file whose target could not be
  made, the rest of a script. The line the installer sends now ends with `exit`
  (`installer/lib/transport.py`), and so does the line of `tools/host-run/devmode-root.py`. Root
  SSH was not affected: there the unread data goes with the connection. Found by reading the code;
  no run on a phone showed it. The installer's host test shows it with a real shell, with the word
  and without it. Not run on a phone.
- Fork: the release boot configurations, `default.json` and `default-emmc.json`, no longer carry
  `androidboot.q20.stayon=0`. The word, in these files since upstream's import, put the screen
  time-out back to 60 s and staying awake while powered back to off after every boot, so a time-out
  chosen in Settings lasted only until the next start, where the `standard` flavour's definition
  says the time-out is left as the user sets it. Without the word a `standard` image takes its
  default, `keep`. The development configurations keep the word. Of a release only the boot
  bundles change, not the images. `android/hosttest` now checks that the release configurations
  give none of the flavour's init defaults another value. Not run on a phone.
- Fork, kernel 0152: the charge supervisor rests after an end of charge. On the phone on
  2026-12-11 (test kernel, battery full, USB connected the whole time) that gave 1 start and 1 end
  of charge in 1919 s, `rest_starts 0`, resting for 1878 s with the cell at 4286 mV, above VBATDET;
  not tested: that taking the cable out and putting it back ends the rest.
  Before, it had started a charge on a full battery about every 40 s, because its start
  threshold (the cell below 4290 mV) is above the voltage a full cell rests at. The threshold now
  counts once per source, as a stand-in for BB10's "a source appears". After a charge has ended
  by itself a new one starts only on VBATDET_LOW, BB10's own trigger, no sooner than 30 minutes
  later, or with the cell below 4220 mV, until USB is removed. The 30 minutes are the fork's own
  guard. No new register write. `kernel/msm8960/charge-rest-test.py` checks the decision on the
  host (53 items) and runs in CI; `/proc/q20_charge` shows the rest and counts `rest_starts`.
- Fork: the Boot Chooser app could not be installed on the Classic of the eMMC installation.
  `device-install.sh` now writes the stock installer's job object with umask 000, so it is mode 0666
  from the moment it exists. Made 0600 and chmodded right after, it got no answer from the installer
  service on that phone (180 s, twice), which is why `--without-app` was used there; the same phone
  had answered a job made with umask 000. `device-remove.sh` does the same for its uninstall job.
  The installer's fake phone now plays that behaviour. Not yet run on the phone.
- Fork, kernel 0149: the test kernel panicked 0.29 s into every boot whose command line had no
  `q20_cam=stack` (a phone on 2026-12-10, the first boot after that word left the development
  configurations). The camera core's gesture subdevice registers from a plain initcall; since
  0130 the camera server refuses it while it has no device, and the initcall then read through a
  NULL pointer (`msm_gesture_init_module+0x100`, address 0x1f4, "Attempted to kill init"). The
  initcall now takes the refusal, frees its subdevice and returns 0. The release kernel does not
  build the camera core and is unchanged. `kernel/msm8960/gesture-initcall-test.py` runs the
  initcall's machine code from a built test kernel under the Unicorn emulator, with no camera
  server: the kernel before the patch fails it at the same instruction as the phone, the one
  after passes. On the phone the same evening (release-final2: the same images, only the boot
  bundle with the patched kernel): the rehearsal passed, the armed start switched to Linux and the
  USB serial shell was up and stayed up, with no `q20_cam=` word on the command line.
- Fork, Android 11: SystemUI stopped whenever a Quick Settings tile opened an activity; the
  assist manager is now created on the main thread
  (`android/patches/frameworks_base-q20-assist-manager-on-the-main-thread.patch`).
- Fork, Android 11: nothing decoded was heard (ringtones, notification sounds, media). The Codec2
  software decoders could not allocate buffers from the 3.4 kernel's ION and stopped at start;
  `vendor.prop` sets `debug.stagefright.c2-poolmask` so that linear buffers come from shared
  memory (the BLOB allocator). With the test kernel's sound card the speaker plays.
- Fork, Android 11: the display density is 280 instead of 240. At 240 everything looked smaller
  than on BB10; 280 is what Settings → Display size "Large" gave on the phone, and it read well.
- Fork, Android 11: the end key goes to the home screen by default, as on BB10 (`end=home` in
  `q20-keys.sh` and the keys app; `close` is still offered).
- Fork, kernel 0115: in `q20_kbl=auto` a touch on the screen lights the keyboard as a key does,
  at most twice a second, so the keys are lit before typing; `q20_kbl_touch=off` leaves touch
  out.
- Fork: `tools/host-run/serial-push.sh` checks the copy with `md5sum` where `md5` is missing.
- Fork, Android 11: the stock browser, and every app that asked for the codec list, stopped at
  once. The OMX service was not declared in the VINTF manifest, and on Android 11 a missing
  `IOmxStore` fails the whole `MediaCodecList`; the device manifest declares it now.
- Sensors: the gyroscope feature is declared, and the magnetometer's calibration attribute
  `cal`, which holds the chip's serial number, is readable by root only (patch 0069).
- The boot chooser reads the battery level from the object BB10 has; an unreadable level is
  reported and the check skipped.
- `kernel/msm8960/build.sh` exited with status 0 when the build failed; a build with a
  configuration fragment recorded a wrong tree state.
- `bb10/loader/make-boot-bundle.sh` printed the command line cut short.

[Unreleased]: https://github.com/giannoccarol/bb2droid/compare/v0.3.14...main
[0.3.14]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.14
[0.3.13-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.13-testkeys
[0.3.12-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.12-testkeys
[0.3.11-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.11-testkeys
[0.3.10-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.10-testkeys
[0.3.9-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.9-testkeys
[0.3.8-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.8-testkeys
[0.3.7-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.7-testkeys
[0.3.6-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.6-testkeys
[0.3.5-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.5-testkeys
[0.3.4-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.4-testkeys
[0.3.3-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.3-testkeys
[0.3.2-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.2-testkeys
[0.3.1-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.1-testkeys
[0.3.0-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.3.0-testkeys
[0.2.2-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.2.2-testkeys
[0.2.1-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.2.1-testkeys
[0.2.0-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.2.0-testkeys
[0.1.0-testkeys]: https://github.com/giannoccarol/bb2droid/releases/tag/v0.1.0-testkeys
