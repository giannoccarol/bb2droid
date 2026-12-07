<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# hwtest-app: Q20 Hardware Test

A developer tool, published as it is and not supported. An Android app that exercises the
hardware of the BlackBerry Classic one part at a time, so that a kernel or device-tree change can
be checked by hand: package `org.bb2droid.hwtest`, label **Q20 Hardware Test**. Plain
framework Java, no libraries, no network use, no ads; minSdk 31, targetSdk 32, an ordinary app
(not platform-signed). The APK is about 74 KB.

It has nothing to do with the handoff itself; it is what you run after Android is up. Most of
it is not specific to this phone and is a reasonable starting point for another keyboard phone.

## Screens

The home screen is a grid of ten tiles. Move with the trackpad and press to open. `Alt`+digit
(or `Alt` pressed and released, then the digit's letter key, or the `0` key) opens a tile
directly; a letter key moves the focus to the tile starting with that letter. Back leaves.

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

Privacy: the app has no `Log` calls and writes no files. Keys, text typed into its test field
and touch coordinates are only drawn on the screen. The recording stays in memory and is
dropped when the screen closes. The app does not read the serial number, MAC, Bluetooth
address, IP address or Wi-Fi network name.

## Build

    tools/hwtest-app/build.sh

Inputs: Docker, the image `bb2droid-android-build` and the source volume `bb2droid-android-src` that
`android/build` sets up. Only the prebuilt tools of the LineageOS tree are used (aapt2, javac
11 with `-Xlint:all -Werror`, D8, zipalign, apksigner, the API 32 `android.jar`); the volume is
mounted read-only.

Output in `out/`: `hwtest.apk`, its `.sha256`, `install-serial.txt` and `build.log`. The
same source and key give the same APK.

### Signing key

| Variable | Meaning |
|---|---|
| `BB2DROID_HWTEST_KEYSTORE` | your PKCS#12 key store |
| `BB2DROID_HWTEST_KEYSTORE_PASS` | file holding its password |
| `BB2DROID_HWTEST_KEY_ALIAS` | alias of the key (default `hwtest`) |

Without `BB2DROID_HWTEST_KEYSTORE` the first build creates a throw-away debug key in
`out/debug-key/` and later builds reuse it. That is enough for testing. Android replaces an
installed app only with one signed by the same key, so keep a key of your own if you hand
builds to other people; otherwise uninstall first (`pm uninstall org.bb2droid.hwtest`). The
AOSP test key is not used, because an app signed with it would be granted the signature
permissions of every other test-key-signed app in the build. Never commit a key or its
password.

For a new version raise `versionCode` in `AndroidManifest.xml`.

## Install

With adb: `adb install -r -g out/hwtest.apk` (`-g` grants the microphone permission at
install time), then `am start -n org.bb2droid.hwtest/.MainActivity`.

Without adb, over a serial root shell (only a phone booted with
`devices/classic/boot/development.json` has one): send the lines of `out/install-serial.txt` one at a
time (they append base64 pieces to a file, decode it, print its md5 for comparison with the
`# expect` line, install and start the app), or use `tools/host-run/serial-push.sh`. If long
lines are cut on your serial link, rebuild with `CHUNK=1000`.

The device tree can ship the app in the vendor image as `/vendor/app/Q20HwTest`. This is off
by default (`Q20_WITH_HWTEST ?= false` in `devices/classic/android/device/device.mk`) because
the APK is a build output and nothing copies it into the LineageOS source tree for you. To
enable it:

1. Copy `out/hwtest.apk` to `vendor/blackberry/q20/hwtest/hwtest.apk` in the source
   tree.
2. Put an `Android.bp` beside it that imports the APK as the module `Q20HwTest`:

   ```
   android_app_import {
       name: "Q20HwTest",
       apk: "hwtest.apk",
       presigned: true,
       vendor: true,
       dex_preopt: {
           enabled: false,
       },
   }
   ```
3. Build with `Q20_WITH_HWTEST=true` in the environment of the build command.

`android/install-device-tree.sh` removes `vendor/blackberry/q20/hwtest/` from the source tree
whenever it runs without `Q20_WITH_HWTEST=true`, so that a copy left from an earlier build cannot
get into an image by accident. Pass the switch to it as well when you install the device tree
again, or repeat steps 1 and 2 afterwards.

## Files

| File | Purpose |
|---|---|
| `AndroidManifest.xml` | package, five permissions (VIBRATE, RECORD_AUDIO, HIGH_SAMPLING_RATE_SENSORS, ACCESS_NETWORK_STATE, ACCESS_WIFI_STATE), one activity; no INTERNET |
| `res/` | dark theme, adaptive icon |
| `src/…/MainActivity.java` | home grid, screen switching, key dispatch, full-screen handling |
| `src/…/Ui.java`, `Screen.java` | colours, sizes, view helpers, screen base class |
| `src/…/*Screen.java`, `SensorView.java` | one file per screen; the key table in `KeyboardScreen.java` follows the key layout files of the device tree |
| `build.sh` | build, sign, verify, write the serial install commands |
