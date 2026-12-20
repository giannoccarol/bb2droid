<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# hwtest-app: Q20 Hardware Test

An Android app that exercises the hardware of the BlackBerry Classic one part at a time, so that
a kernel or device-tree change can be checked by hand: package `org.bb2droid.hwtest`, label
**Q20 Hardware Test**. Every Android image of the project, `standard` and `dev`, carries it as
`/system/system_ext/priv-app/Q20HwTest`, built from this folder by the Android build. Plain
framework Java, no libraries, no network use, no ads; minSdk 31, targetSdk 32. A privileged app
for one permission, the one its LED screen needs to switch the LED on and off; not
platform-signed, no shared user id ([What the app can do](#what-the-app-can-do)). It is a test
tool, shipped as it is.

It has nothing to do with the handoff itself; it is what you run after Android is up. Most of
it is not specific to this phone and is a reasonable starting point for another keyboard phone.

## Screens

The home screen is a grid of eleven tiles. Move with the trackpad and press to open. `Alt`+digit
(or `Alt` pressed and released, then the digit's letter key, or the `0` key) opens one of the
first ten directly; a letter key moves the focus to the tile starting with that letter (`L`
again goes from Lid to LED). Back leaves.

| # | Screen | What it shows |
|---|---|---|
| 1 | Sensors | List of sensors with their properties, then a live view per sensor: values and bars, measured rate, time-stamp spacing, delivery delay, accuracy. Level bubble for accelerometer and gravity, rate graph for the gyroscope, compass and field strength for the magnetometer, lux bar for light, NEAR/FAR for proximity. `Space` starts and stops, `R` changes the rate |
| 2 | Keyboard | Drawing of the Classic's keys (tool belt, four rows, side keys, power). A key is yellow while held and green once seen; progress `Keys seen n/39`. For the last key: key code, scan code, repeat, meta state, character produced, device, hold time, delay to the app. Volume keys, Back and the trackpad press are caught here too. **Back twice** leaves |
| 3 | Trackpad | Count per direction, last direction, rate, press and long press, raw trackball events. A 9×5 grid target game. `D` runs a direction check (detects inverted or swapped axes), `R` resets |
| 4 | Touch | Full-screen multi-touch drawing, finger count, coordinates, pressure, size, report rate, input-to-app delay, eight edge and corner zones. `C`, `Space` or the CLEAR tile wipes |
| 5 | Vibration | Short, long, pattern, four strengths (shows whether amplitude control exists), click effects, stop |
| 6 | Display | Panel mode, density, window size. Solid colours, gradients, grid, one-pixel stripes, a 60 Hz motion test with frame-interval statistics, window brightness slider beside the system setting and the kernel's backlight value |
| 7 | Battery & Thermal | Level, status, voltage, temperature, health, power source, current, charge counter; thermal status and headroom; kernel thermal zones |
| 8 | Audio | Test tones (checks that the playback position advances, underruns, output device), a five-second microphone recording played back (kept in memory only), stream volumes, devices |
| 9 | Radios & System | Bluetooth on/off; Wi-Fi on/off, connection, band, link speed, signal. Hardware feature list, model, SoC, Android and kernel versions, CPU clocks, RAM, storage, input devices, uptime |
| 0 | Lid | The holster switch cannot be read by an app, so this logs screen off/on, unlock and keyboard-configuration changes with times while the app is open |
| · | LED | The LED above the screen. **Steady, at once:** red, green, blue, white, yellow, cyan, magenta and `Off` set the light directly through `LightsManager` (the light the lights HAL offers to apps, shown in place of the notification and battery lights); the screen reads the light back and shows its colour. Leaving the screen, or the app leaving the foreground, ends the request and the LED returns to the system. While an app uses the camera or the microphone the LED shows that indicator instead, and the screen says so. **Notification blink, screen off** (`B`): a silent notification whose channel asks for a light in the colour last picked; the system blinks the LED in its own rhythm once the screen is off, so press the power key, look, press it again. `LightsManager` has no blinking, so this is the only blink test. Shows whether the app holds the permission (a copy installed on its own does not: then only the notification blink works), whether notifications are allowed and whether Do Not Disturb is on. The bare kernel files are in `kernel/msm8960/README.md` |

## What the app can do

Read from `AndroidManifest.xml` and `src/`; `android/hosttest` checks the manifest, the module
definition and the absence of logging, file and network calls.

- **Identity.** Its own process and user id: no `sharedUserId`, not platform-signed. The build
  signs it with its default key, like every app that names no certificate (`releasekey` of the
  key folder; the AOSP test key in a `dev` build without one). It cannot be uninstalled (it is
  part of the system image); Settings › Apps › Q20 Hardware Test › Disable switches it off.
- **Privileged, for one permission.** The image installs it as a privileged app
  (`system_ext/priv-app`) so that it can hold `android.permission.CONTROL_DEVICE_LIGHTS`, which
  Android gives only to platform-signed and privileged apps. The allow-list
  `devices/classic/android/device/configs/privapp-permissions-org.bb2droid.hwtest.xml` names
  that permission and no other, and LineageOS enforces the list, so being privileged gives the
  app no other system permission. With it the app can set, in any colour and steadily, the one
  light the system hands to apps: on this phone the LED's camera and microphone light. It
  cannot set the screen or keyboard backlight, the notification, attention or battery lights
  (the lights service keeps those to itself), cannot blink, and reaches no file of the LED. It
  uses the permission only on the LED screen and gives the light back on leaving it.
  As a privileged app it runs in the SELinux domain `priv_app`, not `untrusted_app`.
  [`docs/security.md`](../../docs/security.md#the-hardware-test-app) has what that means for
  the camera and microphone light.
- **Other permissions.** `VIBRATE`, `HIGH_SAMPLING_RATE_SENSORS` (sensor rates above 200 Hz),
  `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE` (normal permissions, granted at installation) and
  `RECORD_AUDIO` (a runtime permission: the audio screen asks for it before it records). No
  `INTERNET`, no location, no storage, no Bluetooth permission.
- **Components.** One activity, exported only as the launcher entry (`MAIN`/`LAUNCHER`). It reads
  nothing from the intent that starts it. No service, content provider or receiver in the
  manifest. While it runs it registers for the screen-off, screen-on, unlock and battery
  broadcasts, which only the system can send. For its blink test the LED screen posts one
  notification of its own (no sound, no vibration, nothing happens when it is touched) on one
  channel per colour, and takes it back when the screen is left; the channels stay listed in
  the app's notification settings.
- **What it reads.** Input events delivered to its own window (keys, trackpad, touch); the
  sensors; battery and thermal state from the framework; the files
  `/sys/class/thermal/thermal_zone*/{type,temp}`, `/sys/class/leds/lcd-backlight/{brightness,max_brightness}`,
  `/sys/devices/system/cpu/online` and the `cpufreq` files of each core, all world-readable;
  the screen brightness settings (read only; its own slider changes only its window's
  brightness); Wi-Fi state, band, link speed and signal; Bluetooth on or off; build properties,
  RAM, `/data` size, display and input-device names. It does not read the serial number, MAC,
  Bluetooth address, IP address, Wi-Fi network name or any account.
- **Root, system settings.** No root, no shell command, no write to a setting or a system file.
  The one thing of the system it changes is the LED, while its LED screen is open.
- **Logs and files.** No `Log` call, no file, no preferences, backup off (`allowBackup=false`).
  Keys, the text typed into the keyboard screen's test field and touch coordinates are only drawn
  on the screen. The test field keeps no saved state, is excluded from autofill and content
  capture and asks the keyboard not to learn from it. The five-second recording stays in memory
  and is dropped when the audio screen closes. The lid screen's event list is in memory only.

What remains: like any app, its last screen can appear in the recent-apps thumbnail that the
system keeps, which may show text typed into the test field or a touch drawing; type nothing
there that you would not type elsewhere. A granted microphone permission stays granted until
the user revokes it.

## In the Android build

`Android.bp` defines the module `Q20HwTest` (`system_ext_specific`, `privileged`, public SDK, no
code shrinking). It is not in the vendor image like the project's other apps: Android gives a
privileged app of the vendor image only permissions marked `vendorPrivileged`, and
`CONTROL_DEVICE_LIGHTS` is not one.
`android/install-device-tree.sh` copies `Android.bp`, `AndroidManifest.xml`, `res/` and `src/`
(nothing else, so never `out/`) into `device/blackberry/classic/hwtest-app/` of the source tree,
and `devices/classic/android/device/device.mk` adds the module and its allow-list
(`/system/system_ext/etc/permissions/privapp-permissions-org.bb2droid.hwtest.xml`) to every
image. A permission added to the manifest that needs the list and is not in it keeps Android
from starting; `android/hosttest` compares the two. The device tree
state in the build record covers these files, so a `standard` release is made only from the app
as it is in this repository. After a change here, run `install-device-tree.sh --tree-only`
again and build the system image.

For a new version raise `versionCode` in `AndroidManifest.xml`.

## Stand-alone build

    tools/hwtest-app/build.sh

A quick build outside the Android build, about a minute, with every compiler warning an error.
Inputs: Docker, the image `bb2droid-android-build` and the source volume `bb2droid-android-src`
that `android/build` sets up. Only the prebuilt tools of the LineageOS tree are used (aapt2,
javac 11 with `-Xlint:all -Werror`, D8, zipalign, apksigner, the API 32 `android.jar`); the
volume is mounted read-only.

Output in `out/`: `hwtest.apk`, its `.sha256`, `install-serial.txt` and `build.log`. The
same source and key give the same APK.

The APK carries a key of its own, not the image's. Android takes an APK as an update of the copy
in the image only when it is signed with the image's key, so it refuses this one
(`INSTALL_FAILED_UPDATE_INCOMPATIBLE`). Use the stand-alone build to check a change compiles
cleanly, or on another Android 12 device; installed that way it is an ordinary app without the
LED permission, and its LED screen offers the notification blink only. To try a change on a phone without a new image, build
the module with the image's keys instead (`build.sh Q20HwTest` with the flavour and key folder
of the image) and install
`out/target/product/classic/system/system_ext/priv-app/Q20HwTest/Q20HwTest.apk` with
`pm install -r` (adb, or `tools/host-run/serial-push.sh` over a serial root shell);
`pm uninstall org.bb2droid.hwtest` then returns to the copy in the image. An update keeps the
LED permission of the copy in the image. Not tried on a phone.

### Signing key of the stand-alone build

| Variable | Meaning |
|---|---|
| `BB2DROID_HWTEST_KEYSTORE` | your PKCS#12 key store |
| `BB2DROID_HWTEST_KEYSTORE_PASS` | file holding its password |
| `BB2DROID_HWTEST_KEY_ALIAS` | alias of the key (default `hwtest`) |

Without `BB2DROID_HWTEST_KEYSTORE` the first build creates a throw-away debug key in
`out/debug-key/` and later builds reuse it. The AOSP test key is not used: an app signed with it
outside the Android build would match every test-key-signed app of a `dev` image. Never commit a
key or its password.

`out/install-serial.txt` holds the lines to send one at a time to a serial root shell (only a
phone booted with `devices/classic/boot/development.json` has one) when adb is not available:
they append base64 pieces to a file, decode it, print its md5 for comparison with the `# expect`
line, install and start the app. If long lines are cut on your serial link, rebuild with
`CHUNK=1000`.

## Files

| File | Purpose |
|---|---|
| `Android.bp` | the module `Q20HwTest` of the Android build |
| `AndroidManifest.xml` | package, six permissions (VIBRATE, RECORD_AUDIO, HIGH_SAMPLING_RATE_SENSORS, ACCESS_NETWORK_STATE, ACCESS_WIFI_STATE, CONTROL_DEVICE_LIGHTS), one activity; no INTERNET |
| `res/` | dark theme, adaptive icon |
| `src/…/MainActivity.java` | home grid, screen switching, key dispatch, full-screen handling |
| `src/…/Ui.java`, `Screen.java` | colours, sizes, view helpers, screen base class |
| `src/…/*Screen.java`, `SensorView.java` | one file per screen (`LedScreen.java` is the eleventh tile); the key table in `KeyboardScreen.java` follows the key layout files of the device tree |
| `build.sh` | stand-alone build: build, sign, verify, write the serial install commands |
