<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Android 11 on the internal storage: hardware check from a shell

Fork ([FORK.md](../FORK.md)). What answered on a Classic SQC100-1 (BB10 10.3.3.3216) running
Android 11 (LineageOS 18.1, `dev` flavour, test release) from the internal storage, started by the
boot chooser with the normal kernel (`q20_android_defconfig`, 3.4.113), on 2026-12-08, about 25
minutes after the start. Nobody was at the phone: everything below was asked over the `dev`
flavour's USB serial root shell, read-only apart from switching Wi-Fi and Bluetooth on and one
vibration. Serial numbers, addresses and network names were filtered out and are not here.

The hardware test app (`tools/hwtest-app`) needs a person at the phone: it keeps no log and writes
no report, by design. Trackpad, touch, the picture on the panel and what the vibration motor does
are therefore not checked here; the hardware keys were tried by hand and all worked.

| Area | What answered | Notes |
|---|---|---|
| Storage | `/system` on dm-0 (1.1 GiB, 80 % used), `/vendor` on dm-1, `/data` on dm-2 (5.9 GiB), BB10's Wi-Fi, Bluetooth and GPU files from dm-3 | [emmc-install.md](emmc-install.md) |
| CPU, memory | both cores online; 1.75 GiB of RAM, 1.3 GiB available | |
| GPU, display | Adreno 225, OpenGL ES 2.0, 60 Hz | the launcher was on the screen |
| Wi-Fi | driver up (`wlan.driver.status=ok`), switched on, a scan found networks | no network joined |
| Bluetooth | switched on: `state: ON`, its patch file checked (`vendor.q20.firmware.bt_patch=ok`) | no device paired |
| Sensors | accelerometer, gyroscope, magnetometer, light, proximity, and the framework's composite sensors | values need the test app |
| Input devices | keypad, side keys, hot keys, power key, touch screen, trackpad, Hall sensor | the owner of the phone found every hardware key working |
| Battery | level 100 %, full, health good, 4.28 V, 23.0 °C, USB powered | charging control: roadmap 1 |
| Thermal | five TSENS zones at 40-42 | uncalibrated: roadmap 2 |
| Vibrator | `cmd vibrator vibrate 300` accepted | not felt |
| Backlight | `lcd-backlight` and `keyboard-backlight` present (0 at the time: the screen had timed out) | |
| USB | `sys.usb.config=mtp`, plus the `dev` serial shell; no adb | roadmap 4 |
| Suspend | refused on purpose (`q20_android_no_suspend` held) | roadmap 3 |
| Audio | no sound card (the normal kernel has no audio yet) | roadmap 5 |
| Notification LED | no LED class device for it | roadmap 7 |
| Location | the fused provider only, no GNSS | roadmap 9 |
| Telephony | no SIM state, no radio interface | roadmap 8 |
| Lock screen | disabled (`dev` images) | roadmap 6 |

The roadmap items are in [FORK.md](../FORK.md). Work on each of them has been prepared on local
branches, not yet published, merged or run on a phone.
