<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# bb2droid: Android 11 on the BlackBerry Classic, from its internal storage

> **This is a fork** of [meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid),
> maintained by giannoccarol. The handoff from BB10 to Linux, the kernel and its drivers, the
> boot chooser and the installer this fork builds on are upstream's work: see
> [What comes from upstream](#what-comes-from-upstream) and the [credits](#credits--acknowledgements).
> What the fork adds is in [What this fork adds](#what-this-fork-adds) and [FORK.md](FORK.md).

The fork runs Android 11 (LineageOS 18.1, 32-bit ARM) on the BlackBerry Classic, installed on the
phone's internal storage next to BlackBerry 10. The phone still starts BB10 first. The boot
chooser then asks whether to start Android, upstream's loader stops QNX and hands the CPU to a
Linux 3.4 kernel, and Android starts from image files kept in BB10's own data partition. Nothing
is flashed: the boot chain, the firmware and BB10 stay as they are, and a restart brings BB10 back.
A desktop installer with a BB10-style interface does the installation from Linux or Windows.

**Since 0.3.7 Android updates itself.** The app System update finds the next release here and prepares it
while the phone is used; at the restart BB10 puts it in place and starts Android again, with the apps and
files kept and no computer ([how it works](docs/update-from-android.md)). Since 0.3.12 it looks for one once a day and tells you with a
notification; a switch in the app turns that off. And "Power off" in Android turns the phone
off, by way of BB10. Both are this fork's, for the internal storage.

**Both cameras work** (since 0.3.8), the rear and the front one: preview, photos and video in Android's camera app, with the
flash, and with Space, Enter or a click of the trackpad as the shutter. Since 0.3.9 the rear one focuses by itself and takes
photos with all its 8 megapixels ([how, and what is still missing](docs/hardware/camera.md)).

**It is a phone again since 0.3.11: calls, SMS and mobile data under Android**, on the modem that BB10 leaves running. Android asks
for the SIM's PIN and finds the operator's APN by itself. Calls go over 3G or 2G, because there is no VoLTE yet
([what was tried, and what is missing](docs/hardware/telephony.md)). **Do not rely on it for emergency calls**, and note that
airplane mode does not switch the modem off.

**If you have 0.3.9 or older, please update.** 0.3.9 closed holes that every release before it had: what was typed also reached
a shell, and any installed app could set any system property ([docs/security.md](docs/security.md)). But 0.3.9 starts only with a
computer on the USB cable; 0.3.10 corrected that ([CHANGELOG.md](CHANGELOG.md)).

<p align="center">
  <img src="docs/images/system-update/comparing.png" width="240" alt="System update: comparing the release with the running system, 35 %">
  <img src="docs/images/system-update/ready.png" width="240" alt="System update: the release is ready, with the buttons Discard and Restart and install">
  <img src="docs/images/system-update/done.png" width="240" alt="System update after the restart: updated, with the buttons Choose a file and Check for updates">
</p>
<p align="center"><sub>One update on the test phone, with trial builds: compared with the running system, ready, and done
after the restart.</sub></p>

<p align="center">
  <img src="docs/images/quick-settings/light-closed.png" width="240" alt="Quick Settings collapsed: a row of six keys and the brightness key over the home screen">
  <img src="docs/images/quick-settings/light-open.png" width="240" alt="Quick Settings open: date, wide Wi-Fi and Bluetooth keys, smaller keys, brightness, alarm and ringer">
  <img src="docs/images/quick-settings/light-brightness-right.png" width="240" alt="Quick Settings open with the brightness key upright on the right of the tiles">
</p>
<p align="center">
  <img src="docs/images/quick-settings/dark-closed.png" width="240" alt="Quick Settings collapsed in the dark theme, with a notification card">
  <img src="docs/images/quick-settings/dark-open.png" width="240" alt="Quick Settings open in the dark theme">
  <img src="docs/images/quick-settings/light-editor.png" width="240" alt="The Quick Settings editor: brightness position and wide keys">
</p>
<p align="center"><sub>The Quick Settings and the notifications in the look of the home screen (0.2.1): collapsed, open,
brightness on the right; the dark theme and the editor.</sub></p>

How the handoff works: [docs/architecture.md](docs/architecture.md). How the installation on the
internal storage works: [docs/emmc-install.md](docs/emmc-install.md).

## Installing, step by step

From a stock phone to Android, in order. What you need:

- a BlackBerry Classic (Q20) with BB10 10.3.3.3216: a model SQC100-1, or another one after a look at
  [Supported devices](#supported-devices);
- a computer with Linux or macOS, Python 3.8 or later and `ssh`;
- a USB **data** cable: with a charge-only cable the computer does not see the phone at all;
- about 5.5 GiB free on the phone for the files (system, vendor and a 4 GiB user data), besides the 1 GiB
  the installer leaves to BB10.

Read [Risks](#risks) first. Step 1 wipes the phone.

1. **Root the phone with AutoRoot.** Everything here starts from a rooted phone, and bb2droid does
   not root it. Use the AutoRoot autoloader for the Classic that the AutoRoot authors publish in
   their Telegram channel, [t.me/bb10root](https://t.me/bb10root) (their site is
   [bb10.root.sx](https://bb10.root.sx)), and follow their instructions. The autoloader, the
   channel and AutoRoot are their work, not this project's: nothing of it is in this repository
   or in a release, and questions about rooting belong there. After every start of BB10, AutoRoot's
   root chain needs about two and a half minutes to come up; wait for it before the next steps.
2. **Give the computer a way into the phone.** Connect the phone by USB. One of:
   - Development Mode with AutoRoot's root helper, the way the release was installed. On the phone:
     Settings, Security and Privacy, Development Mode, on (it goes off at every restart). On the
     computer, run `blackberry-connect 169.254.0.1 -password <device password> -sshPublicKey ~/.ssh/id_rsa.pub`
     from the BlackBerry 10 Native SDK and leave it running (it needs an old Java; 1.7 works). Then
     put these lines into the file `~/.config/bb2droid/config` (`chmod 600` it):

     ```
     ssh_key=~/.ssh/id_rsa
     login_user=devuser
     root_helper=/base/bin/__root
     ```
   - root's SSH key, where your AutoRoot image accepts one: `--ssh-key PATH` on every command, or
     `ssh_key=PATH` in that file.
3. **Get the release.** From the [releases page](https://github.com/giannoccarol/bb2droid/releases)
   take the zip and its `.sha256` file, check it and unpack it:

   ```sh
   sha256sum -c bb2droid-classic-0.3.14-standard-test-keys.zip.sha256
   unzip bb2droid-classic-0.3.14-standard-test-keys.zip
   cd bb2droid-0.3.14-standard-test-keys
   ```
4. **Look at the phone, then install.** Keep the phone connected, unlocked and with its screen on:
   BB10 installs the Boot Chooser app last, and installs no app while it is locked.

   ```sh
   installer/bb2droid status                                      # reads only
   installer/bb2droid install --release release --storage emmc    # about ten minutes
   ```

   `status` must say `root shell: yes` and `AutoRoot: found`. When it says `AutoRoot: NOT FOUND` on
   a rooted phone, the folder `/var/addons` is missing; [the walkthrough](docs/emmc-install-guide.md)
   says what to do. `--userdata-gib N` sets Android's user data (1 to 12 GiB, 4 without it); it can
   be made bigger later. The installer fetches the GPU driver itself and checks it. A run that
   stops can be run again: it goes on from where it was. `installer/bb2droid go --storage emmc` in place
   of `install` does this step and the next two in one run, up to Android.
5. **Rehearse, then arm.** A new installation is in rehearsal mode. Open **Boot Chooser** on BB10's
   home screen and choose Start Android: the first start does every step up to the handoff and
   undoes it. When it says the rehearsal passed, arm the chooser from a root shell on the phone:

   ```sh
   sh /var/addons/bb2droid/data/boot-chooser.sh set armed 1
   ```

   Through Development Mode a root shell is `ssh devuser@169.254.0.1 /base/bin/__root` with the
   options the phone's old SSH server needs (`-o HostKeyAlgorithms=ssh-rsa
   -o PubkeyAcceptedKeyTypes=ssh-rsa -o KexAlgorithms=diffie-hellman-group14-sha1
   -o Ciphers=aes128-ctr -o MACs=hmac-sha1`); it reads its commands from standard input. In a
   checkout of this repository `tools/host-run/devmode-root.py '<command>'` does that in one call.
6. **Start Android.** From the Boot Chooser app, Start Android: BB10 closes and Android is up two
   to three minutes later. To come back, restart Android. For Android at every power-on, set
   `auto 1` the same way as `armed`; then a plain restart of Android comes back to Android, and
   "Restart to BB10" in the power menu's restart submenu keeps the next start on BB10. BB10 still
   starts first every time, and the chooser acts about three minutes after it.
7. **To update**, once a release from 0.3.7 on is installed: in Android, Settings, System, Advanced, System update.
   Android finds the release, prepares it and restarts, and BB10 puts it in place; no computer is needed
   ([docs/update-from-android.md](docs/update-from-android.md)). Running step 4 with the newer release does the same
   from the computer, and is the only way to it from 0.3.6 and earlier.
8. **To remove everything** bb2droid placed: `installer/bb2droid uninstall`. BB10 gets its space
   back. Rooting is not undone ([docs/removal.md](docs/removal.md)).

The same with more detail: [docs/emmc-install-guide.md](docs/emmc-install-guide.md) (a real run
with pictures, through the desktop installer) and [docs/install.md](docs/install.md) (every
command, and what the installer checks before it changes anything). The desktop installer
([installer/gui/README.md](installer/gui/README.md)) does step 4 in a window, on Linux and Windows; it has
not been run with this release.

## Status

Android 11 from the internal storage, as run on one Classic SQC100-1 with BB10 10.3.3.3216 in
December 2026, installed with the desktop installer and started by the boot chooser. How each row
was observed: [docs/emmc-install-guide.md](docs/emmc-install-guide.md),
[docs/android11-emmc-test.md](docs/android11-emmc-test.md) and [docs/boot-time.md](docs/boot-time.md).
"Thanks to" names whose work makes the row work: **upstream** is meowingwhitey/bb2droid, **fork**
is this repository.

| Feature | State | Thanks to | Notes |
|---|---|---|---|
| Handoff from BB10 to Linux, both CPU cores | working | upstream | Upstream's loader, payload and the TrustZone watchdog state export |
| AP, PMIC and TrustZone watchdogs serviced by Linux | working | upstream | |
| Installation on the internal storage (installer and desktop installer) | working | fork, on upstream's installer | Android's images are files in BB10's own data partition; BB10 is not changed. A second run changes nothing. Since 2026-12-11 the Boot Chooser app installs on the test phone too (the installer's job object fix), through Development Mode and a root helper; the phone must be unlocked while the app is installed. `--without-app` is still there for a phone whose app installer refuses the unsigned app |
| Internal storage (eMMC) under Linux | working | fork | Only the extents of Android's image files are writable from Linux (kernel 0081-0084, `/proc/q20_emmc`, sealed at boot; 256 allow entries since kernel 0153, 74 of them in use on the phone with an 8 GiB user data). Up to 0.1.0 the kernel drove the eMMC in PIO: 6.4 MB/s read and 3.3 MB/s written on the phone (2026-12-11), which made app installations lag. Since 0.2.0, kernel 0180 moves the data through the controller's BAM with `q20_emmc_dma=on`, behind the same fence: 26-40 MB/s read and 19 MB/s written in the same boot, no failed transfer in more than 30000, system and vendor read back byte for byte, Android booted in 61 s instead of about 100 (on in the internal-storage boot configurations since 0.2.0; the release kernel read 64 MiB in 1.6 s and wrote it in 3.1 s; [docs/performance-research.md](docs/performance-research.md)) |
| Starting Android through the boot chooser | working | upstream, fork | Upstream's boot chooser with the fork's internal-storage mode. Since upstream's change of 2026-12-17 a new installation boots BB10 without the chooser dialog and Android is started from the Boot Chooser app; the dialog is the app's "Chooser at boot" switch (`boot_dialog=1`), and a phone installed before keeps it (seen on upstream's phone on 2026-12-17, not yet on this fork's). AutoRoot's root chain starts 2 min 20 s to 2 min 40 s after BB10 starts, and only then can the chooser ask: since 2026-12-09 (`settle_s=3`) its dialog comes about 20 s after its first line, 3 min 23 s and 3 min 34 s after BB10's boot time in the last two starts. Upstream's autostart hook brings nothing on this phone, where BlackBerry World's service starts by itself ([docs/boot-time.md](docs/boot-time.md)). Since 2026-12-09 the chooser no longer waits for the TrustZone watchdog's pet: with an H verified at an earlier start it exports at once and switches 22-24 s after the choice, in two starts (before: 0 to 8 minutes, 4 on average). The map of the image files is checked before the start and right before the switch |
| Android 11 boots to the launcher | working | fork | 99-143 s after the switch; in the last measured boot `sys.boot_completed` at 103 s and the launcher on the screen at 143 s |
| Speed with the first performance settings | working | fork | Cold app start 0.5-1.5 s (home 0.5 s, Settings 1.5 s), warm 0.2-0.3 s; 0.3 % late frames scrolling Settings ([docs/performance-research.md](docs/performance-research.md)). With upstream's fill-rate settings (0.3.0, one boot of the `standard` image on 2026-12-18): ten pulls of the notification shade 506 frames, 21.5 % late, median 7 ms, 95th percentile 27 ms; Settings cold start 1.0-1.3 s. No run of 0.2.2 on the same day to compare with (its GPU did not start in that boot) |
| Release kernel `q20_android_defconfig` | working | upstream, fork | Upstream's drivers with the fork's eMMC support. With sound, the torch, charging and the 256-entry write fence (0148, 0150-0153) it started Android on the phone on 2026-12-11, under a `dev` image and under the `standard` image. Its log repeats one warning, `q20_in_gsbi9_p_clk status stuck at 'on'`, with no effect seen |
| Automatic start at power-on | working | upstream, fork | Needs the chooser dialog at boot, off in a new installation since 2026-12-17. Since 2026-12-11 Android writes the started-fine marker on the internal storage 60 s after its boot, and the boot chooser takes it at the next start of BB10: the failure count goes back to 0. With `auto=1` the phone went from a restart of BB10 to Android's launcher by itself in about 6 min 30 s, three times, behind the lock screen with the test-phone setting `locked_ok=1`. Without that setting the countdown waits for the unlock ([#3](https://github.com/meowingwhitey/bb2droid/issues/3), [#4](https://github.com/meowingwhitey/bb2droid/issues/4)) |
| Return to BB10 | working | upstream, fork | By restarting Android. With `auto=1` a plain restart comes back to Android; "Restart to BB10" in the restart submenu of the power menu keeps the next start on BB10 (fork: a marker on the internal storage, used once; on the phone on 2026-12-11 under both kernels and both flavours). Power-off from Android restarts the phone into BB10: the kernel has no power-off path on this board and resets through the watchdog (`q20_power_off` in `board-q20.c`); with `auto=1` Android then comes back. Since 0.3.7, on the internal storage, Android leaves a power-off request and BB10 turns the phone off about four minutes later, or when the cable is unplugged (on the phone on 2026-12-24) ([#9](https://github.com/meowingwhitey/bb2droid/issues/9), [docs/research/persistent-android.md](docs/research/persistent-android.md)) |
| Updating Android from Android | working | fork | Since 0.3.7, internal storage only: the app System update prepares a release, BB10 puts it in place at the restart and starts Android again, 9 to 11 minutes after the tap. On the phone on 2026-12-24, with a USB cable: a release found on GitHub and downloaded (interrupted and continued), updates of 1, 211 and 900 MiB, 0.3.7 itself over its last candidate, one that BB10 was restarted in the middle of, and two that did not start, which BB10 tried once more each and then took back, with nobody at the phone. The user's files and apps were the same after each of them. On 2026-12-25 0.3.10 without the cable, which was in only for the first 23 seconds of the restart. Not tried: a full `/data`, and a phone that goes off while BB10 writes ([docs/update-from-android.md](docs/update-from-android.md)) |
| Growing the user data | working | fork | `install --storage emmc --userdata-gib N` with a larger N: from 6 to 8 GiB on the phone on 2026-12-11, files kept. BB10 did not answer for about 3.5 minutes while it made the file bigger and the installer's connection ended; the next run, with `--break-lock`, did the rest. Android grew its file system at the next start, after the `resize2fs -f` fix of that day |
| `standard` flavour (the release, signed with the AOSP test keys) | working | upstream, fork | Installed on the phone on 2026-12-11 over a `dev` installation, keeping the user data, and started by the boot chooser: the launcher, the GPU driver brought by the installer, the markers, and the screen time-out left as set. The tester found nothing that did not work, the speaker and the torch among what was asked. Not tried: a first installation with an empty user data (the setup wizard), and the software rendering of an installation without the GPU driver |
| Display, backlight | working | upstream, fork | Upstream's display driver. The screen must be on at the handoff ([#7](https://github.com/meowingwhitey/bb2droid/issues/7)); the boot chooser lights it itself. Density 280 since 2026-12-09 (240 was too small) |
| GPU (Adreno 225) | working | upstream | 60 Hz. Needs the proprietary driver, which you fetch yourself. Once in three starts of the 0.2.2 candidate the GPU did not start and the kernel panicked back to BB10; since kernel patch 0188 that is no longer a panic. On 2026-12-18 a start of 0.2.2 hung on the boot picture with the GPU not started (`adreno_idle: spun too long`, `Device start failed`). Upstream's 0191-0193 (in 0.3.0) end an access BB10 left stalled in the GPU's SMMU and reset the core again: seen at work on 2026-12-24, in the first start of a candidate of 0.3.6. Since 0.3.9 the loader waits until BB10's GPU has nothing left to draw, the kernel lets one that still draws finish before it uses any memory (0212), and when there is no GPU all the same Android draws in software until the next start |
| Memory (RAM) | partly | fork | In one Android boot of 2026-12-18 (candidate 0.3.1-testkeysrc1) four bits of two cached pages of libc had turned from 1 to 0, while the same blocks read from the internal storage were right; the network stack then crashed on an illegal instruction and the system restarted its framework every 40 s, with Wi-Fi going off. A restart of the phone cleared it and the next boot was clean. No storage or DMA error was logged; the cause is not known, and no earlier boot has shown it |
| Touch screen, keyboard, trackpad, keys | working | upstream, fork | Upstream's input drivers; every hardware key tried by hand. The end key goes to the home screen as on BB10 (fork, 2026-12-09). Since 0.3.4 the trackpad sends arrow keys by default (upstream's kernel 0151, here 0196), with a pointer mode and a sensitivity in Q20 keys; on the phone on 2026-12-20 the new input device came up with its key layout and the Q20 keys rows were there, steps by a finger not yet tried Kernel 0200 sets the touch controller's jitter filter to 4 (BB10 sets 1), against a finger at rest that wobbles by half a pixel to a pixel; measured on another fork's phone. On this one it is set at boot and the touch screen was used with it on 2026-12-24, nothing measured. |
| Keyboard light | working | upstream, fork | Upstream's driver lights it with a key. A touch on the screen lighting it too (fork, kernel 0115) is not yet tried on a phone |
| Speaker | working | upstream, fork | Upstream's audio kernel work (fork 0099-0113) and CAF HAL configuration, with the fork's capture fix (0114) and Codec2 buffers from shared memory (without them nothing decoded was heard). Run on the phone with the test kernel and `dev` images (2026-12-08 and since; tried again by hand on 2026-12-10 with release-final2). Since 2026-12-10 the release kernel builds the same sound code (0148), the release boot configurations carry its words and the `standard` flavour carries the HAL; that kernel and flavour ran on the phone on 2026-12-11 ([#40](https://github.com/meowingwhitey/bb2droid/issues/40)) |
| Microphone | working | upstream, fork | Recording and playback in the Q20 Hardware Test app, same kernel and HAL; tried again by hand on 2026-12-10 with release-final2 ([#41](https://github.com/meowingwhitey/bb2droid/issues/41)) |
| Earpiece | working | upstream | The voice of a call, heard well in the earpiece on this fork's phone on 2026-12-28 (kernel 0169-0172, upstream's patches for the audio HAL, `q20_audio_voice=on`; [docs/hardware/audio.md](docs/hardware/audio.md), "Call voice") |
| Headset | not working | upstream | The headset chip is only read |
| Wi-Fi | working | upstream | Upstream's driver, with BB10's own firmware files that the installer copies. Joins a network and reaches the internet with Android 11. In the fork, `q20_wifi_dma=on` (kernel 0181, on in the internal-storage boot configurations since 0.2.0) moves the SDIO data through the controller's BAM: on the phone uploads went from about 3 to 5-6 MB/s and the CPU load of a transfer fell to a third; downloads stay at 6-7 MB/s. On another Classic model the Wi-Fi stayed off up to 0.3.5, because the installer knew one calibration file only; since 0.3.6 it takes the files of all five Classic variants, not yet reported from such a phone. In one start on 2026-12-24 it joined on 2.4 GHz only and every try on 5 GHz failed; the next starts, with 0.3.6 and 0.3.7, joined on 5 GHz at once (cause not known) |
| Bluetooth | working | upstream | On, off and pairing tried by hand. Audio over Bluetooth untested ([#60](https://github.com/meowingwhitey/bb2droid/issues/60)) |
| Quick Settings tiles that open an app | working | fork | System UI stopped on every such tap; fixed by a SystemUI patch |
| Quick Settings and notifications in the launcher's look | working | fork | Since 2026-12-11 a SystemUI patch and the device overlay draw the shade as Mora 10 Launcher draws its panels (pictures at the top of this page): a floating panel under the status bar, tiles as keys with their name inside, lit in the system's accent colour (azure by default), Wi-Fi and Bluetooth as wide keys with the network or the device, the brightness bar as a key (under, over, left or right of the tiles, chosen in the editor, where a touch also makes a key wide or narrow), the next alarm and the ringer under the tiles, notifications as separate cards. Light and dark follow the system. Tried by hand on the phone through many rounds by putting each built SystemUI over the running one, then in the release 0.2.1-testkeys installed over 0.2.0 with the user data kept. Five pull-downs to the open panel, software rendering: frame time median 36 ms stock, 22-23 ms with the patch (the same on the installed release); the stock shade's worst frames (99th percentile 750 ms) did not come back |
| Media codecs (stock browser, WebView, players) | working | fork | The codec list was empty (OMX service missing from the VINTF manifest). Up to 0.3.5 a video decoded in software stayed black: the graphics allocator refused to map the decoder's buffers (`lock_ycbcr`). Since 2026-12-24 an H.264 and a VP9 film of 640x480 play in the gallery's player on the phone, in the right colours and full screen. |
| Stock browser (Jelly) | partly | upstream | Opens pages (example.com in 1.6 s) without crashing, but pages draw badly: Chromium keeps logging that its tile memory limit is exceeded. Since 2026-12-10 the image carries upstream's WebView change, found again in LineageOS 18.1's Chromium 156: its GPU context may fall back to OpenGL ES 2.0, WebGL stays off for pages, and only the system WebView may be used ([webview/](devices/classic/android-11/device/webview/patch-webview.py)); not yet tried |
| Lock screen | working | fork | Swipe tried. The clock no longer lies on the lock icon (SystemUI patch, on the phone on 2026-12-24) |
| Mora 10 Launcher (default home), Aurora Store | working | fork | In the image since 2026-12-09: [Mora 10 Launcher](https://github.com/giannoccarol/mora-10-launcher) is the home with every permission it asks for (on a phone set up before, after the one-time commands of `apps.mk`) and lists the apps; Aurora Store is installed, not yet opened. `0.3.3-testkeys` carries the launcher 0.7.5, run on the phone on 2026-12-20 (a search handed to an app, a shortcut from the built-in browser); `0.3.4-testkeys` carries 0.7.11 (bc24ba7: a page of the most used apps, the ways to reach a contact from the search, gestures of one's choice and a double tap that locks the screen), the home on the phone on 2026-12-20; `0.3.5-testkeys` carries 0.7.12 (87599f7: BB10's peek, widgets arranged as on Android), not started on a phone; `0.3.6-testkeys` carries 0.7.14 (e879547: a swipe down that starts anywhere, swipes that are felt, the page of widgets at once), the home on the phone on 2026-12-24; `0.3.11-testkeys` carries 0.7.19; the launcher asks by itself for the calendar, the call log and text messages when those parts of its Hub are turned on |
| USB | working | upstream, fork | adb (FunctionFS fix, fork 0092), files over MTP and, new in 0.3.13, a computer on the internet through the phone (USB tethering). On the phone on 2026-12-29 with a candidate of 0.3.13: a 20 MB file sent over MTP and read back, the same to the byte. The serial root shell of the development configurations works too, but not next to MTP. With the cable in at 100 % the USB input carried the whole load; charging is its own row below. Up to 0.3.13 a computer never saw a phone that was started without a cable; since 0.3.14 it does (fork 0237 and the boot chooser), on the phone on 2026-12-30 with adb. Not working: USB host, so no USB stick or keyboard on the phone ([docs/hardware/usb.md](docs/hardware/usb.md)) |
| Battery level, voltage, temperature | working | upstream, fork | Upstream's fuel-gauge read-out, read on Android 11 on 2026-12-10 (test kernel, `q20_batt=on,rt,adc`): 100 %, 4334 mV, no read error in 40 polls. With `adc` the battery temperature comes from the PMIC's ADC (25.2 °C at room temperature, battery ID recognised) and also feeds the thermal protection |
| Charging control | partly | upstream, fork | Upstream's charge supervisor (fork 0144-0146, upstream's 0107/0110; `q20_charge=on` with `q20_batt=on,rt,adc`) starts and stops a charge the way BB10 does, with BB10's values only: 425 mA at 6-18 and 42-53 °C, 1075 mA at 18-42 °C, end of charge in software, 8 hours at most, off until reboot on any surprise. On the phone on 2026-12-10 (test kernel, `dev` image) it charged with no failure: at 100 % with the cable in, 4334 mV, 75 mA going in, 25.2 °C from the ADC, 40 writes and no error or refusal. On that run it started a charge again about every 40 s on the full battery (10 starts and 10 end-of-charge stops in 405 s), because its start threshold, 4290 mV, is above the voltage the full cell rests at. The fork's 0152 fixes that with a rest after an end of charge: the threshold counts once per source, and a rested charge starts again only when the PMIC reports the cell below 4280 mV, no sooner than 30 minutes later (the fork's own guard), or with the cell below 4220 mV. On the phone on 2026-12-11 (test kernel, battery full, the cable in the whole time): 1 start and 1 end of charge in 1919 s, `rest_starts 0`, resting for 1878 s with the cell at 4286 mV, above VBATDET (4280 mV). On 2026-12-11 taking the cable out for nine minutes ended the rest, and the replug started a charge (the cell at 4148 mV, 316 mA going in a little later, no error). Not tried: a charge from a low battery to its end, the rows outside 18-42 °C. Since 2026-12-10 the release kernel builds it too (0151) and the release boot configurations carry its words; that kernel ran on the phone on 2026-12-11 and started a charge ([#24](https://github.com/meowingwhitey/bb2droid/issues/24)). A phone started without a cable did not charge at all until 0.3.13. Since 0.3.14 (fork 0235) it does: on the phone on 2026-12-30 the charge began 30 s after the cable came in, with BB10's limits, and went on without an error for the seven minutes it was watched (4.33 V, about 280 mA, 27 °C). The USB input stays at 500 mA after such a start, so a wall charger charges slowly. The fork's `q20_chg=limit` is not tried; only one of the two may run |
| Vibration, sensors, thermal read-out | working | upstream, fork | Upstream's drivers and sensors HAL; since 0.3.14 a vibrator service of the fork's own with short touches of different strength ([docs/hardware/vibration.md](docs/hardware/vibration.md)). On the phone under Android 11 on 2026-12-30: accelerometer, gyroscope, magnetometer, light and proximity gave an app their values, with the phone flat on a table 9.6 m/s² downwards; the accelerometer felt the vibrator (45 times its noise at rest, and quiet again after it); battery and five temperatures of the chip are read. The compass is not calibrated |
| Suspend | not working | | The kernel is held awake ([#23](https://github.com/meowingwhitey/bb2droid/issues/23)). WFI in the idle loop, switched on live in the test kernel on 2026-12-09, kept the cores resting about 98 % of the time when idle, with the SoC about 3 °C cooler and nothing hung. It is now in the release kernel too and on from the boot (`q20_idle=wfi`) in the boot configurations; from the boot it was tried on release-all5 the same day: switched on, its check passed and every IPI round was answered. On release-final2 (2026-12-10) the two cores spent 67 % and 78 % of the first 405 s in WFI while Android started, with 40 of 40 IPI rounds answered. Upstream's CPU clock switch and slower polls with the screen off (0123-0125) are not yet tried ([docs/performance-research.md](docs/performance-research.md)) Since 2026-12-23 the release configurations turn on slower polls (`q20_screenoff=on`) and 384 MHz (`q20_cpufreq=idle`, kernel 0202) while the screen is off. On the phone on 2026-12-24 both cores went down at every blank and came back at every wake, without a refused or failed switch and without a restart; what it saves was not measured. Since 0.3.12 the panel, the touch controller, the L2 cache's clock and the cores' voltage rest as well (kernel 0154, 0220-0222), on the phone on 2026-12-29, with screen and touch in order after each wake; not measured either ([docs/hardware/suspend.md](docs/hardware/suspend.md#screen-off-on-battery)) |
| Flashlight (torch) | working | upstream, fork | The Quick Settings tile turns it on and off. Upstream's MAX77387 driver (kernel 0117-0120, `q20_torch=on`) and upstream's torch-only camera HAL, ported to Android 11. Without the chip timer since upstream's 0106 (fork 0143): on the phone on 2026-12-10 it stayed on for 35 s and went off on request (before, the chip ended it at 23 s), with no fault, bus error or failed read-back. Its 300 s software limit and the supply cut at a panic were not exercised. Since 2026-12-10 the release kernel builds it too (0150), the release boot configurations carry `q20_torch=on` and the `standard` flavour carries the HAL; that kernel and flavour ran on the phone on 2026-12-11 |
| Camera | working | upstream, fork | Rear and front, since 0.3.8: preview at 30 frames per second (17 in the dark), photos, video with sound and the flash, in Android's camera app (LineageOS's Snap). Space, Enter and a click of the trackpad take the picture, the trackpad up and down zooms. Since 0.3.9 the rear camera focuses by itself, and its photos have all 8 megapixels (3280x2464) or are square or upright; those of the front camera have 1.9 (1612x1208). The app keeps the size it had: after an update from 0.3.8 choose 3280x2464 once under "Picture size" in its settings. **Up to 0.3.8** it focuses only when the picture is touched, its photos have 6 megapixels (3280x1852, 16:9), and after some hours of use they come out small until a restart. **What is still missing:** video is 720x480 at 24 to 27 frames per second. Colours are close, not exact, and the flash gets no more than the torch's current. Upstream's capture driver (kernel 0156-0158, 0166, `q20_cam=v4l2`) and camera HAL3, with the fork's faster preview, focus, longer exposures, 8 MP mode and memory fixes (kernel 0205-0209). On the phone since 2026-12-24, with an OmniVision OV8835 at the back; Classics with a Samsung S5K3H7 there were not tried with this fork ([docs/hardware/camera.md](docs/hardware/camera.md), [#43](https://github.com/meowingwhitey/bb2droid/issues/43)) |
| Calls, SMS, mobile data | partly | upstream, fork | On this fork's phone since 2026-12-28, in the Android 11 images since 0.3.11. A call goes over 3G or 2G, because there is no VoLTE, and the phone returns to LTE after it. Android asks for the SIM's PIN, finds the operator's APN and lets the user choose the network type. Seen: a call out with its voice, an SMS sent, mobile data over LTE. Not tried here: a call that comes in, the speakerphone in a call, an SMS received (all but the speakerphone worked on upstream's phone), and mobile data without a computer on the cable. Airplane mode ends mobile data, but the modem itself stays connected. **Do not rely on it for emergency calls:** the number goes to the modem like any other, which nobody has tried or will try. Upstream wrote the modem driver and the RIL (2026-12-11, [#42](https://github.com/meowingwhitey/bb2droid/issues/42)); [docs/hardware/telephony.md](docs/hardware/telephony.md) |
| GPS | not working | | Needs the modem's IPC router, which nobody has written ([#42](https://github.com/meowingwhitey/bb2droid/issues/42)) |
| Notification LED | working | upstream, fork | Upstream's driver (patch 0186, in place of the fork's 0094), turned on by `q20_led=on` in the boot configurations since 0.3.1 (fork). On the phone on 2026-12-18: red, green and blue each lit and turned off, and a notification with the screen off blinked the LED until the screen came on, through LineageOS's lights HAL. Before, the LED kept blinking as BB10 had left it while Android ran. Since 0.3.4 the driver runs the LED's bank on the 32 kHz clock with upstream's values at full (0195): on the phone on 2026-12-20 a red notification set the bank and blinked it with no driver error; how it looks was not judged. No battery or charging light ([#26](https://github.com/meowingwhitey/bb2droid/issues/26)) |
| Clock without a network | working | lvdanseni, fork | Android started at the date of its build until the network gave the time. Kernel 0201 reads BB10's clock from the PMIC (`q20_rtc=on`) and never writes it: on the phone on 2026-12-24 the system clock was right one second into the boot, before any network |
| NFC | partly | fork | Since 0.3.13: the controller (Broadcom BCM20795) starts under Android, can be switched off and on, and looks for tags (on the phone on 2026-12-29). The phone does not act as a card ([docs/hardware/nfc-fm-video-out.md](docs/hardware/nfc-fm-video-out.md)) |
| FM radio, video out | untested | | No support written |
| SELinux enforcing | not working | | Permissive ([#35](https://github.com/meowingwhitey/bb2droid/issues/35)) |
| Encryption of user data | not working | | `/data` is plain ext4 in its image file ([#38](https://github.com/meowingwhitey/bb2droid/issues/38)) |
| Google apps | untested | | Optional, from a package you supply |

The work towards the remaining items is in [FORK.md](FORK.md), "Roadmap", and `docs/hardware/`.

## What comes from upstream

Everything the fork's results stand on was written upstream, in
[meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid):

| Part | What it does for the fork | Where |
|---|---|---|
| The handoff | Stops QNX under BB10 and hands the CPU to Linux; exports the TrustZone watchdog state so Linux can keep petting it; preserved memory and the RAM console | `bb10/loader`, `bb10/payload`, `bb10/tz-watchdog-state`, `bb10/preserved-memory`, `bb10/physmem-read` |
| The kernel bring-up | Kernel patches 0001-0080 on the LineageOS msm8x60 base: both cores, the watchdogs, display, Adreno 225, touch, keyboard and trackpad, Wi-Fi, Bluetooth, sensors, battery read-out, vibrator, USB gadget and more | `kernel/msm8960/patches/` (0001-0080), the build and the image checks |
| Sound | The speaker and microphone kernel work (upstream's 0081-0091, 0094, 0095, here 0099-0113) and the CAF audio HAL configuration | `kernel/msm8960/patches/` (0099-0113), `devices/classic/android-11/device/audio/` (copies of upstream's 12L files) |
| Torch, camera probe, CPU clock switch, screen-off polls | Upstream's 0096-0104 (here 0117-0125, test kernel), and the torch-only camera HAL behind the Quick Settings flashlight | `kernel/msm8960/patches/` (0117-0125), `devices/classic/android-11/device/camera/` (from upstream's 12L tree) |
| USB serial fix, torch without the chip timer, charging, CMA fix | Upstream's 0105-0107, 0109, 0110 and 0114 (here 0142-0147; 0145 without the standby option), with their checks in `check-image.py`, `check-android-config.py` and `make-atags.py` | `kernel/msm8960/patches/` (0142-0147) |
| Standby, camera capture, modem, call voice (2026-12-11; on this fork's phone the camera capture works, in the release since 0.3.8, the modem and the voice of calls since 2026-12-28, and standby, without its fabric part, since 0.3.12) | Upstream's 0108, the standby half of 0109, 0111-0113 and 0115-0134 (here 0154-0178, test kernel only): standby while blanked, the V4L2 capture driver, the modem's QMUX channels and BAM-DMUX data path with SMS, call and IMS messages behind an allow-list, the voice of calls through the audio DSP; with upstream's rules in the three check scripts. The fork's 0179 kept the voice gate out of its release kernel until 0217 | `kernel/msm8960/patches/` (0154-0179) |
| QMI RIL, call audio, camera HAL3 (2026-12-11; the camera HAL3 works on this fork's phone and is in the release since 0.3.8, the rest is not tried) | Upstream's RIL (here `libril-q20`), its CAF audio HAL patches and voice paths, and its camera HAL3 (here `camera.q20v4l2`, with upstream's YUV buffers in gralloc). The RIL and the call audio are for `dev` images and the test kernel only | `devices/classic/android-11/device/ril/`, `audio/`, `camera/v4l2/` |
| Fixes, LED driver, AES (2026-12-12, in the release kernel since 0.2.2; the LED is off) | Upstream's 0135, 0137, 0139, 0141 (here 0182-0185): fixes on top of the fork's own patches 0092, 0114 and 0115 that upstream took from the fork's pull requests, and bounded CMA allocations for the capture. Upstream's notification LED driver from its branch `next/1213` (0142, here 0186, in place of the fork's 0094) and ARM assembler AES (0144, here 0187) | `kernel/msm8960/patches/` (0182-0187) |
| Camera test app, IMS calls, SELinux tools (2026-12-12; the camera test app ran on this fork's phone on 2026-12-24, the rest is not tried) | Upstream's Q20 Camera Test (in `dev` images with the camera HAL3), `ims-call` and `imsd` with the AMR codecs, `tools/selinux/denials.sh`; its device SELinux policy and optional `/data` encryption stay in the 12L tree copy | `tools/camera-test-app`, `tools/ims-probe`, `tools/selinux`, `devices/classic/android/device` |
| GPU clock rates, a GPU handed over busy, no chooser dialog at boot (2026-12-17; the kernel and the Android 11 settings in the release since 0.3.0, started once on this fork's phone) | Upstream's 0145-0149 of its branch `next/1215` (here 0189-0193): `q20_gpu_mhz=` up to 400 MHz from PLL2, the rate switch of the test kernel, and the end of a GPU access BB10 left stalled, with a first open that fails at once instead of a hang; `tools/perf/phone/gpu-rates.sh`; the boot chooser's new default `boot_dialog=0`; the installer's `go`; the `dev` flavour's root services in a file that only `dev` images install (upstream 0217f42, also in the Android 11 tree). Its performance work is in the Android 11 images where Android 11 reads it (an opaque shade, the wallpaper never scaled, whole-window redraw on the GPU path, the home and the apps used most compiled in full; not yet measured). The clock tuner app, adb beside the serial shell, the success marker on the card, the random seed kept across boots and two dex2oat threads after boot stay in the 12L tree copy | `kernel/msm8960/patches/` (0189-0193), `bb10/boot-chooser`, `installer/lib/go.py`, `tools/perf`, `devices/classic/android` |
| Trackpad keys, camera and LED fixes, a repeated launch, fingerprints (2026-12-20, in the release since 0.3.4, started on this fork's phone) | Upstream's main to 35ea5f4 (18-20 December): its changes to its 0112 and 0142 (here 0194: the rear S5K3H7 reports GRBG; 0195: the LED's bank on the 32 kHz clock, the value written while the bank runs, values at full red 0x36, green 0x26, blue 0x26) and its new 0151-0154 (here 0196-0199: the trackpad as arrow keys by default or as a mouse, camera handoff states, the test aids without a built-in initramfs, raw LED register files for debugging). Android 11 gets the trackpad's key layout, a Trackpad row in Q20 keys and mobile data on by default; the boot chooser repeats a launch that backed out with CPU1 not parked; the installer asks for the open-phone phrase by what the release says it opens and has upstream's window (`bb2droid gui`, microSD only); `assemble.py` refuses system and vendor images of two builds, `vendor-emmc.img` included; the hardware test app has an LED screen. The hardened configuration, the square-screen patches, the AIDL lights service, `/data` encryption and the marker key import stay in the 12L tree copy | `kernel/msm8960/patches/` (0194-0199), `bb10/`, `installer/`, `tools/release/`, `devices/classic/android-11/device/` |
| IMS probe timing, checks of links and Python code (2026-12-23) | Upstream's main to b1232da (21 December), without its patches 0155-0157, which are this fork's eMMC write fence taken from pull request 77: a request sent after the clock was read has not timed out, a protected port is taken only if TCP can bind it too, ruff for the Python lint, and an external link is reported only when its page is gone | `tools/ims-probe`, `tools/ci` |
| Camera finder, IMS probe, modem data tools, wakeup measurement | Upstream's `tools/camera-probe`, `tools/ims-probe`, the data call of `tools/modem-sim`, `tools/perf/phone/wakeups.sh`, and the serial watcher that reopens a stalled port | `tools/` |
| Modem SIM and QMI status tools | Upstream's `tools/modem-sim` (ce4a40c, with the fork's host-build fix 792b838): BB10's SIM and network status with identifiers masked, a read-only list of the modem's QMUX channels after the handoff, and a client that asks six fixed status questions, only when approved | `tools/modem-sim` |
| WebView on the GPU | Upstream's `patch-webview.py` and provider overlay (2a59e11), with the four changed instructions found again in Chromium 156 | `devices/classic/android-11/device/webview/` |
| The boot chooser | The BB10 add-on that starts Android from its app (or, as an option, asks at BB10's start) and runs the handoff safely, with rehearsals and failure counting; the fork added its internal-storage mode | `bb10/boot-chooser`, `bb10/boot-chooser-app`, `bb10/autostart-hook` |
| The installer and the release assembly | Checks the phone, installs, updates and removes; the fork added the internal storage, the desktop window and Development Mode | `installer/`, `tools/release/` |
| The release zip and the guided installation | Upstream's `tools/release/package.py`, `installer/lib/package.py` and `installer/bb2droid guided` with its macOS launcher (cd6b5d5): one zip with the release and the installer, which `install --release` takes as it is. The fork packs its internal-storage files and its test-keys releases with it; `guided` stays for the microSD card | `tools/release/package.py`, `installer/lib/package.py`, `installer/lib/guide.py`, `installer/macos/` |
| The Android device tree | The Android 11 tree is a copy of upstream's 12L tree with the Android 11 HAL versions: init scripts, key layouts, HALs, graphics buffers, the flavours | `devices/classic/android-11/device` (from `devices/classic/android/device`) |
| Tools and research | Serial watcher, root shell tools, performance measurements, audio and camera probes, the hardware research | `tools/`, `docs/research/`, `docs/architecture.md`, `docs/security.md` |

Upstream's Android 12L tree (`devices/classic/android`, `android/manifests`, the LineageOS 19.1
build) is still in the repository, so that upstream's changes keep merging. The fork does not
build it.

## What this fork adds

- **Installation on the internal storage**: the eMMC driver behind a write fence (kernel
  0081-0084), the first-stage mapper `android/emmc-init`, the extent map tool `bb10/emmc-map`, the
  installer's eMMC steps and the boot chooser's internal-storage mode
  ([docs/emmc-install.md](docs/emmc-install.md)).
- **A desktop installer with a BB10-style interface** for Linux and Windows (`installer/gui`), and
  a way in through Development Mode and a root helper
  ([docs/emmc-install-guide.md](docs/emmc-install-guide.md)).
- **Updating Android from Android** ([docs/update-from-android.md](docs/update-from-android.md)). Upstream is updated with
  the installer on a computer. In this fork an app in the image, System update, finds a newer release or takes a zip, a
  root program compares it with the running system and keeps only what differs, and at the restart BB10 writes that into
  Android's images and starts Android again. An update that was cut short goes on at the next start, and one that does
  not start is taken back. A release is built with its files in the places they had in the one before
  (`tools/release/blockmap.py`), so that little differs: 8 of 1328 MiB for a change that was 900 without it. Only on the
  internal storage.
- **Power off that turns the phone off.** The kernel can only reset the phone into BB10, so Android leaves a request and
  BB10 does it ([bb10/boot-chooser/README.md](bb10/boot-chooser/README.md), "Power off in Android"). Only on the
  internal storage.
- **The cameras in the release** ([docs/hardware/camera.md](docs/hardware/camera.md)). Upstream's capture driver and camera
  HAL ran on this fork's phone for the first time on 2026-12-24 and went into the release kernel and the `standard`
  flavour. The fork's part: a preview drawn in half the time (30 frames per second instead of 17), longer exposures in the
  dark (kernel 0206), exposure times for the mains of the phone's time zone, photos in Android's own camera app, keys as the
  shutter, and a fault of Linux 3.4 that took free memory away at every start of the camera (kernel 0207). Since 0.3.9: a
  focus that follows the scene, photos with all 8 megapixels, square and upright ones (kernel 0209).
- **Nothing of BB10 goes on in Android's memory** (since 0.3.9). The jump into Linux leaves the modem, the GPU and the USB
  controller as BB10 had them, at work on buffers that Linux takes for free memory. The kernel keeps clear of the modem's
  (0211, 0216), lets the GPU finish (0212) and stops the USB controller (0213) before it uses any memory, and the loader waits
  until the GPU has nothing left to draw ([kernel/msm8960/README.md](kernel/msm8960/README.md)).
- **No shell behind the keyboard, and properties that apps cannot set** (since 0.3.9; [docs/security.md](docs/security.md)).
  Two ways into the system that a debuggable, permissive Android on this kernel leaves open.
- **Android 11 (LineageOS 18.1)** in place of 12L ([android/lineage-18.1/README.md](android/lineage-18.1/README.md)),
  with the fixes it needed on this phone: codec list, Codec2 buffers, Quick Settings, screen
  density, the end key, the keyboard light on touch (0115), the ROW I/O scheduler (0116) and a
  first batch of performance settings.
- **Mora 10 Launcher** as the default home and **Aurora Store** in the image
  (`devices/classic/android-11/device/apps.mk`).
- **Quick Settings and notifications in the launcher's look** (SystemUI patch
  `frameworks_base-q20-qs-key-tiles.patch` and the device overlay): tiles as keys with their name
  inside, Wi-Fi and Bluetooth as wide keys, a brightness key under, over or beside the tiles, the
  next alarm and the ringer under them, notifications as cards. Lit keys take the system's accent
  colour, the launcher's azure unless another accent is picked in the settings. Lighter than the
  stock shade on this phone, which renders in software. Pictures at the top of this page.
- **What other forks found** (2026-12-23, run on this fork's phone on 2026-12-24), taken or written again after their work:
  - the installation on every Classic: Wi-Fi calibration of all five variants, both eMMC chips (after [vietsman/bb2droid](https://github.com/vietsman/bb2droid) and [lvdanseni/bb2droid](https://github.com/lvdanseni/bb2droid));
  - videos: the buffers of Android's software decoders, which the graphics allocator refused, so that every
    video was black (after lvdanseni's change, extended to full-screen players);
  - BB10's real-time clock, read only, so that Android starts at the right time without a network (after lvdanseni's driver; kernel 0201);
  - with the screen off, slower polls and the processor at 384 MHz (after lvdanseni's change; kernel 0202, 0203), and the panel, the touch
    controller, the L2 cache's clock and the processor's voltage at rest (kernel 0220 to 0222);
  - both cores at 1512 MHz at every start, whatever speed BB10 left them at (kernel 0223), and since 0.3.13 at 1620 MHz for a moment after a
    touch and at 1026 MHz when there is little to do (kernel 0228, 0229);
  - cheaper page faults, of which every start of an app takes thousands (kernel 0231 to 0233), and everyday apps compiled in the image;
  - the touch controller's own jitter filter, stronger than BB10 sets it (from vietsman's fork; kernel 0200);
  - the boot chooser app keeps the screen on, and its countdown no longer jumps back (from vietsman).
- **Hardware groundwork** not yet run on a phone: charge control, TSENS calibration, a test
  suspend, USB fixes, the notification LED (kernel 0085-0098, `docs/hardware/`).
- **Boot time** and **performance** work ([docs/boot-time.md](docs/boot-time.md),
  [docs/performance-research.md](docs/performance-research.md)).

## Why Android 11

Upstream builds Android 12L. The fork builds Android 11 for this phone:

- **The 3.4 kernel.** Android 12 expects eBPF in the kernel for its network accounting
  ([AOSP: Extend the kernel with eBPF](https://source.android.com/docs/core/architecture/kernel/bpf)),
  and the Classic's Linux 3.4 has none, so 12L runs here only on forked LineageOS projects that work
  around it; LineageOS 19 itself left devices with old kernels out
  ([Neowin](https://www.neowin.net/news/lineageos-19-releases-based-on-android-12-but-devices-with-older-kernels-will-lose-support/)). LineageOS 18.1 shipped officially on 3.4-kernel phones (the Sony Xperia SP, an MSM8960T, is
  one), and its official projects build for this phone as they are
  ([android/lineage-18.1/README.md](android/lineage-18.1/README.md)).
- **Smaller images.** The system image is 1.2 GiB and vendor 128 MiB, against 3 GiB and 256 MiB
  for 12L. On the internal storage they are files in BB10's own data partition, so that is space
  BB10 keeps.
- **Less for the GPU to draw.** Android 12 added effects such as the stretch overscroll and the
  patterned ripple, which upstream had to switch off with patches for the Adreno 225. Android 11
  does not have them.

Whether Android 11 also needs less memory on this phone has not been measured side by side, and
no such measurement on comparable phones was found published (December 2026): reports compare
the two only by impression.

## Supported devices

| Device | Firmware | State |
|---|---|---|
| BlackBerry Classic (Q20), model SQC100-1 | BB10 10.3.3.3216 | Supported. The phone the fork is developed and tried on |
| BlackBerry Classic, model SQC100-4 | BB10 10.3.3.3216 | Reported by a user: `0.3.5-testkeys` reached the launcher and worked, except for the Wi-Fi ([report](https://github.com/meowingwhitey/bb2droid/issues/85), 2026-12-23). Up to 0.3.5 the installer took the Wi-Fi calibration file of the SQC100-1 only; 0.3.6 takes the others too, not yet reported |
| Other Classic models | BB10 10.3.3.3216 | Not tried here. The firmware has five calibration files for the Classic, which differ in a comment line only, and the installer now takes each of them. Two eMMC chips are known, of 30777344 and 30535680 sectors, and both are accepted. Two other forks run on Classics with the North American file and the smaller chip |
| Other firmware versions | | Not supported: the installer refuses them. Several values are tied to this exact firmware build |
| Other BB10 phones (Q10, Z10, Z30, Passport, …) | | Not supported. The repository layout is prepared for more devices: see the [porting checklist](docs/porting.md) |

## Risks

Read this before you do anything to a phone.

- **You can lose the phone.** The handoff runs privileged code on hardware it was not made for.
  The project writes nothing to the boot areas, the OS partitions or the modem calibration data;
  under Linux the eMMC is writable only inside Android's own image files. It has run on one phone
  only, which is no guarantee for yours. Rooting the phone, which this project requires and does
  not do for you, reflashes the OS image and carries its own risk.
- **You will lose data.** Rooting with AutoRoot wipes the phone. Android's image files then take
  space in BB10's data partition (system, vendor and the user data size you choose).
- **Charging is new.** The release kernel starts and stops a charge the way BB10 does, with BB10's own limits, but
  that has run on one phone only, and never from a low battery to the end of a charge. Do not leave the phone
  charging unattended while it runs Android.
- **Security is weak, on both sides.** A phone rooted with AutoRoot lets any BB10 app become
  root, and it stays that way. The Android image is a `userdebug` build, SELinux is permissive,
  and user data is not encrypted. `dev` images are signed with the public AOSP test keys, and so are the releases so far, `0.1.0-testkeys`, `0.2.0-testkeys`, `0.2.1-testkeys`, `0.2.2-testkeys`, `0.3.0-testkeys`, `0.3.1-testkeys`, `0.3.2-testkeys`, `0.3.3-testkeys`, `0.3.4-testkeys`, `0.3.5-testkeys`, `0.3.6-testkeys`, `0.3.7-testkeys`, `0.3.8-testkeys`, `0.3.9-testkeys`, `0.3.10-testkeys`, `0.3.11-testkeys`, `0.3.12-testkeys`, `0.3.13-testkeys` and `0.3.14`: anyone can sign an app or an update that it takes as its own. The
  development boot configuration opens a root shell on the USB port without authentication. See
  [docs/security.md](docs/security.md).
- **Not reversible by this project:** rooting. Returning to an unrooted phone means reflashing
  stock firmware, which this project does not automate and has not tried. What bb2droid itself
  places on the phone can be removed again: [docs/removal.md](docs/removal.md).
- **Emergency calls.** Do not rely on this phone for them while Android runs. The number goes to the
  modem like any other, but this has never been tried on a network and will not be.

## Getting started

- Installing on the internal storage with the desktop installer, step by step with screenshots:
  [docs/emmc-install-guide.md](docs/emmc-install-guide.md); the same from the command line and
  how it works: [docs/emmc-install.md](docs/emmc-install.md).
- A release as one zip, with the installer inside (upstream's release package,
  `tools/release/package.py`): `installer/bb2droid install --release <zip>` takes it as it takes
  a folder. [docs/install.md, "From a release zip"](docs/install.md#from-a-release-zip-macos)
  describes it and its macOS launcher, which guides an installation on a microSD card. In this
  fork an unpacked zip and its `installer/bb2droid go --storage emmc` ran on the phone on 2026-12-24;
  the launcher has run against the fake phone only.
- Building Android 11 from source: [android/lineage-18.1/README.md](android/lineage-18.1/README.md);
  the kernel: [kernel/msm8960/README.md](kernel/msm8960/README.md).

## Project state

Latest release: `0.3.14` (2026-12-30), the `standard` flavour for the internal storage, signed with the public
AOSP test keys, as one zip with the installer inside ([releases](https://github.com/giannoccarol/bb2droid/releases)).
A phone that was started without a cable charges and is seen by a computer when one comes in later, touches can be felt, and Mora 10 Launcher is
0.8.4. Its first candidate was installed from Android on one phone on 2026-12-30 with the user data kept; the same phone then ran the kernel of the
release, started without a cable. The release itself was not installed there before it was published: its vibrator service has other
lengths than the candidate's ([CHANGELOG.md](CHANGELOG.md)).
`0.3.13-testkeys` (2026-12-30): apps start sooner, the processor has three speeds instead of one, the GPU runs at 320 MHz, and a fault of the kernel that could stop Android for two
minutes is corrected. NFC and USB tethering are new. Its last candidate ran on one phone on 2026-12-30, installed from Android with the user data kept, always with
a cable in; the release has the same images and the same kernel and was not installed itself. Not tried: a start without the cable, and what it does to the
battery ([CHANGELOG.md](CHANGELOG.md)).
`0.3.12-testkeys` (2026-12-29): Android runs at full speed whatever BB10 leaves, more of the phone rests while the screen is off, System update says when there is a new
release, and Mora 10 Launcher is 0.8.0. Three candidates and then the release itself ran on one phone on 2026-12-29, the release installed from
Android over the last candidate with the user data kept; what the rests save is not measured ([CHANGELOG.md](CHANGELOG.md)).
`0.3.11-testkeys` (2026-12-28) brought calls, SMS and mobile data ([docs/hardware/telephony.md](docs/hardware/telephony.md)) and Mora 10 Launcher 0.7.19.
Its two candidates ran on one phone on 2026-12-28 with a SIM card in it: a call, an SMS, mobile data and the PIN. The release
itself was installed there the same evening, from Android over the second candidate, without the SIM card and with a computer on
the cable. It has the same kernel, and two corrections in the radio interface that no SIM card has seen yet.
`0.3.10-testkeys` (2026-12-25) is 0.3.9 with one correction in the kernel (0216): Android starts without a computer on the USB cable. It ran on
one phone on 2026-12-25, installed from Android over the last candidate of 0.3.9. The cable was pulled 23 seconds into the
restart, so BB10 wrote the update and Android started without it. The kernel had started there twice before, once with the
cable and once without.
`0.3.9-testkeys`, the same day, starts only with that cable, which all its trials had ([CHANGELOG.md](CHANGELOG.md)).
With it the rear camera focuses by itself and takes photos with all 8 megapixels, and what a review of the whole system found is
corrected: keys that reached a shell, properties that every app could set, and parts of the phone that BB10 left at work in
memory that is Android's ([CHANGELOG.md](CHANGELOG.md)). It ran on one phone on 2026-12-25, installed from Android over its last
candidate, which had the same images, with the user data kept.
`0.3.8-testkeys`, the same day, brought both cameras ([docs/hardware/camera.md](docs/hardware/camera.md)). A candidate of it ran
on one phone in the night to 2026-12-25, installed from Android over 0.3.7, with the user data kept. `0.3.7-testkeys` (2026-12-24) brought the
updates from within Android, without a computer ([docs/update-from-android.md](docs/update-from-android.md)), and a "Power
off" that turns the phone off. It ran on one phone on 2026-12-24, installed from Android over its candidate and from a
computer over 0.3.6, with the user data kept. `0.3.6-testkeys`, the same day, brought the Wi-Fi of every Classic model and
the smaller of the two eMMC chips,
videos that are no longer black, BB10's clock, a processor that slows down with the screen off, a lock screen whose
clock no longer lies on the lock icon, and Mora 10 Launcher 0.7.14; much of it comes from the forks of vietsman and
lvdanseni. It ran on one phone on 2026-12-24, installed
over 0.3.4 with the user data kept. `0.3.5-testkeys` (2026-12-20) brought Mora 10 Launcher 0.7.12 and was published without
being started on this phone. `0.3.4-testkeys`, the same day as 0.3.5, brought upstream's work of 18-20 December: the trackpad as arrow keys (or a pointer, in
Q20 keys), the rear camera's colours, the notification LED's bank on the 32 kHz clock, a launch that backed out with
CPU1 not parked is tried again, and a release check that system and vendor images are of one build; with Mora 10
Launcher 0.7.11 it ran on one phone on 2026-12-20, installed over 0.3.3 with the user data kept. `0.3.3-testkeys` (2026-12-20) brought Mora 10 Launcher 0.7.5
and ran on the same phone. `0.3.2-testkeys` (2026-12-18) brought Mora 10
Launcher 0.3.0, settings in pages and movement everywhere, and was not started on a phone as a whole. `0.3.1-testkeys`, the same day, turned on the notification LED for Android, and `0.3.0-testkeys` brought upstream's GPU work (a GPU handed over busy,
clock rates up to 400 MHz), upstream's settings for a GPU limited by fill rate where Android 11 reads them, the black
theme in the shade, and the boot chooser without a dialog at boot for new installations. `0.2.2-testkeys` before them
brought upstream's kernel fixes, `0.2.1-testkeys` drew the Quick Settings in
the look of the home screen, `0.2.0-testkeys` moved the eMMC's and the Wi-Fi's data by DMA, and the first release,
`0.1.0-testkeys`, came out on 2026-12-11. Each of them up to `0.3.1-testkeys` ran on one phone, installed over the installation before it with the user data kept. What was tried and what was not is in the status
table above and in the release notes; [docs/android11-emmc-test.md](docs/android11-emmc-test.md) has the earlier runs.

## Repository layout

| Path | Contents |
|---|---|
| `bb10/` | What runs under BB10: the loader, the payload, the boot chooser and its app, the autostart hook, `emmc-map`, helper tools |
| `kernel/msm8960/` | The Linux 3.4 kernel as a pinned base commit plus a patch series, with its build and checks |
| `android/lineage-18.1/` | The fork's Android 11 build: container wrapper, carried patch series, the apps' local manifest and fetch script |
| `android/` (other folders) | Shared Android parts (`emmc-init`, ramdisk tool, patches, host tests) and upstream's LineageOS 19.1 environment |
| `devices/classic/android-11/` | The fork's Android 11 device tree |
| `devices/classic/` (other folders) | Boot configurations, BB10-side profile, hardware tables, the flavours, and upstream's Android 12L tree |
| `devices/_template/` | Skeleton for another device |
| `installer/` | The installer and uninstaller (`installer/bb2droid`) and the desktop installer (`installer/gui`), run on a computer |
| `tools/release/` | Release assembly: checks finished build outputs and makes the folder the installer installs from |
| `tools/perf/` | Performance measurements on a phone. Developer tool, not supported |
| `tools/` (other folders) | Developer tools. Not needed to run Android, not supported |
| `artwork/` | The boot picture and its generators |
| `docs/` | Documentation |
| `LICENSES/` | Licence texts |

Build inputs that cannot be redistributed live in a git-ignored `local/` folder that you fill
yourself; [docs/building.md](docs/building.md) lists them.

## Licence

- The project's own code, scripts and documentation, and the Android device tree: Apache-2.0.
- The kernel patch series in `kernel/msm8960/patches/`: GPL-2.0-only.
- A patch against another project (`android/patches/`) is under that project's licence.
- Files adapted from other work keep their original notices.

Every source file carries an SPDX identifier or the notice of the work it was adapted from. See
[LICENSE](LICENSE), [LICENSES/](LICENSES/), [NOTICE](NOTICE) and
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). The repository contains no BlackBerry firmware,
no GPU driver, no Wi-Fi or Bluetooth firmware and no Google apps.

## Unofficial project

bb2droid is an independent, unofficial project. It is not affiliated with, endorsed by or
supported by BlackBerry Limited, the LineageOS project, Google LLC or Qualcomm. It comes with no
warranty; you use it at your own risk.

BlackBerry and BlackBerry Classic are trademarks of BlackBerry Limited. Android is a trademark of
Google LLC. LineageOS is a trademark of LineageOS LLC. Qualcomm and Adreno are trademarks of
Qualcomm Incorporated. Linux is a trademark of Linus Torvalds. QNX is a trademark of BlackBerry
Limited. All other names belong to their owners and are used here only to identify the hardware
and software involved.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in
[SECURITY.md](SECURITY.md), not in public issues.

## Credits & Acknowledgements

bb2droid stands on the work of many others. Thank you to:

**Upstream**

- **meowingwhitey and the bb2droid authors** ([meowingwhitey/bb2droid](https://github.com/meowingwhitey/bb2droid))
  – the handoff, the kernel bring-up and sound, the boot chooser, the installer, the Android
  device tree this fork's tree comes from, and the research behind them; also the torch and its
  timer fix, charging the way BB10 does, the USB serial and CMA fixes and the WebView change,
  the analysis of BB10's radio stack with the modem SIM and QMI status tools, and since
  2026-12-11 the modem driver, the QMI RIL, the voice of calls, the IMS probe, standby while
  blanked, the camera capture driver, the camera HAL3 and the camera finder; and since
  2026-12-12 the fixes on the fork's own pull requests, the notification LED driver from BB10's
  own, the camera test app, IMS calls with the AMR codecs, the SELinux device policy and the
  `/data` encryption option of the 12L tree
  ([What comes from upstream](#what-comes-from-upstream)).

**Other forks**

- **Alex Nguyen (vietsman)** ([vietsman/bb2droid](https://github.com/vietsman/bb2droid)) – the find that Classics differ in the size of the eMMC and in the
  Wi-Fi calibration file (ff8c398, 2c7d16d, 0f153b0), the touch controller's jitter filter with its research and
  measurements (dcca171, f18e6dc, committed there as meowingwhitey), two fixes of the boot chooser app (1baeb1f,
  6ab714f), `emmc-map` in the development install (8fa0549) and a false alarm of the kernel image check (16e5269).
- **lvdanseni** ([lvdanseni/bb2droid](https://github.com/lvdanseni/bb2droid)) – the cause of the black videos and the first fix with its host test
  (2776997, e93bb2e), the PM8922 clock driver this fork's read-only one follows (8092f3b), the processor at 384 MHz
  while the screen is off (9446144, 29a1923, d255ecb), the North American Wi-Fi calibration file (5594d35), the
  ssh and curl options that older computers know (9bf34fe), and the [standby ledger](https://github.com/lvdanseni/bb2droid/blob/e703c54/docs/standby.md)
  that kernel 0220 and its measurement start from (598bfc2).
- **goker1911** – the first report of this fork on another model, an SQC100-4.

**Other projects**

- **davigamer987** – the vibrator service of the OnePlus 2 (`oneplus2_mainline`). The Lumia 950's and 950 XL's
  (`msft/cityman_mainline`) began as it, and the Classic's follows theirs.

**Foundations**

- **The Android Open Source Project** – the operating system, and the gralloc module the
  Classic's graphics buffer modules are adapted from.
- **LineageOS** – LineageOS 18.1, which the fork builds, and the kernel base tree
  [`LineageOS/android_kernel_sony_msm8x60`](https://github.com/LineageOS/android_kernel_sony_msm8x60).
- **The Linux kernel community, Qualcomm / Code Aurora Forum and Sony** – Linux 3.4 and the
  MSM8960 platform, PMIC, display, kgsl and bcmdhd drivers the Classic board support builds on.
- **followmsi** – the Nexus 7 (flo) trees for LineageOS 18.1 and 19.1, the reference for many
  settings of the Android 11 device tree, and the `sys.use_fifo_ui` choice of the performance work.
- **PacketVideo, VisualOn and Martin Storsjo** – the AMR and AMR-WB codecs of
  [opencore-amr and vo-amrwbenc](https://sourceforge.net/projects/opencore-amr/), which upstream's IMS call tools carry
  (THIRD-PARTY-NOTICES.md A9).

**Authors of carried patches**

- **Masahiro Yamada** – the kbuild change that creates the kernel output directory, without
  which the Android build cannot build a 3.4 kernel.
- **Bartlomiej Zolnierkiewicz and Joonsoo Kim** – two later corrections of Linux's memory management
  ([627260595ca6](https://github.com/torvalds/linux/commit/627260595ca6abcb16d68a3732bac6b547e112d6), Linux 3.7, and
  [6815bf3f233e](https://github.com/torvalds/linux/commit/6815bf3f233e0b10c99a758497d5d236063b010b), 3.13), which kernel patch
  0207 brings to 3.4: without them every start of the camera took free memory away.
- **Kirill A. Shutemov** – mapping the pages around a read fault ([8c6e50b0290c](https://github.com/torvalds/linux/commit/8c6e50b0290c4c708a3e6462729e1e9151a9a7df),
  [f1820361f83d](https://github.com/torvalds/linux/commit/f1820361f83d556a7f0a9f629100f3825e594328), Linux 3.15), which kernel patch 0232 brings to 3.4.
- **Will Deacon** – the read of a core's own offset that gcc cannot move ([509eb76ebf97](https://github.com/torvalds/linux/commit/509eb76ebf9771abc9fe51859382df2571f11447),
  Linux 3.10), kernel patch 0234.
- **showp1984** ([bricked-ville-3.4](https://github.com/showp1984/bricked-ville-3.4)), **faux123** ([SGH-Krait](https://github.com/faux123/SGH-Krait)) and
  **imoseyon** ([leanKernel-d2vzw](https://github.com/imoseyon/leanKernel-d2vzw)) – the voltages above 1512 MHz, and **flar2**
  ([evita-ElementalX](https://github.com/flar2/evita-ElementalX)) – the faster L2, from their kernels for phones with the same chip (kernel 0228).

**BlackBerry 10 groundwork**

- **AutoRoot ([bb10.root.sx](https://bb10.root.sx), Telegram channel [t.me/bb10root](https://t.me/bb10root))** –
  root access on BB10, which everything here starts from: the autoloader that roots the phone, published
  by its authors in that channel, and its add-on start mechanism that the boot chooser uses.
- **[`bb10mt`](https://github.com/bb10root/bb10mt)** – the flashing tool used to root the phone.
- **Preservers of the BlackBerry 10 Native SDK** – the SDK is no longer offered by its maker; the
  BB10-side programs are built against its headers and libraries.

**Binaries and assets** (none are in this repository)

- **Qualcomm** – the Adreno 225 user-space driver and microcode.
- **AdrianDC** – the public Sony vendor repository from which the driver is fetched at pinned
  commits.
- **linux-firmware** – the two Adreno 225 microcode files built into the kernel, with redistribution terms.
- **MindTheGapps** – the optional Google apps package.
- **AuroraOSS** – [Aurora Store](https://gitlab.com/AuroraOSS/AuroraStore) (GPL-3.0), the app store
  the fork's Android 11 image carries; its official release APK is fetched at build time.
- **The DejaVu fonts project, Bitstream and Tavmjong Bah** – the typeface the boot chooser app's
  bitmap font is rendered from.
- **Google** – the Android robot in the boot picture and the app icon. The Android robot is
  reproduced or modified from work created and shared by Google and used according to terms
  described in the Creative Commons 3.0 Attribution License.

**Tools**

- **iw (Johannes Berg and contributors), libnl, wpa_supplicant (Jouni Malinen and
  contributors)** – the Wi-Fi diagnostics ramdisk.
- **BusyBox** – the shell of the test kernel's built-in ramdisk.
- **The Android NDK (LLVM/clang), GNU binutils and GCC 4.9** – the toolchains: clang compiles the
  BB10-side programs, binutils links them, GCC builds the kernel.
- **Unicorn** – the CPU emulator that runs the loader's and the payload's machine code in the
  host tests. **Pillow** – font and picture generation.

**Knowledge**

- **stanw47, *Blackberry-Classic-Research*** – public notes on the Classic's hardware and BB10
  internals.
- **BBAndroids, balika011 and Guizmox** – LineageOS on the BlackBerry Passport: proof that BB10
  hardware can run Android natively.
- **xerpi (vita-baremetal-loader), fail0verflow (ps4-kexec), linux-3ds, linux-wiiu, the
  kexec-hardboot authors, Open Surface RT and mainline4lumia** – prior art in leaving a vendor
  operating system for Linux. No code was taken.
- **aimindseye (SableOS for the Zinwa Q25)** – the idea of scroll keys in the key character map,
  re-implemented here.
- **Solder Party** – the BBQ20KBD schematics, a reference for the keyboard module.
- **Maintainers of 3.4-kernel device trees** (Sony blue, Samsung klte and jf, HTC and Sony
  MSM8960 devices, unlegacy-devices, Exynos 4412 devices) and **phhusson** – configuration choices
  for old kernels, and the settings of the performance work
  ([docs/performance-research.md](docs/performance-research.md) names each source).
- **postmarketOS and the mainline MSM8960 and freedreno developers** – the state of mainline
  support for this SoC and GPU.
- **CrackBerry and XDA forum members** – threads on BB10 firmware and failure modes that shaped
  this project's safety rules.

Licences and required notices of third-party components are in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
