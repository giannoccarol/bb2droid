<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Lock screen

Upstream issue: [#45](https://github.com/meowingwhitey/bb2droid/issues/45) ("Swipe lock screen
cannot be selected"). Applies to the Android 11 tree (`devices/classic/android-11/device`) and,
with the same change, to the 12L tree (`devices/classic/android/device`).

**Nothing on this page has been tried on a phone yet.** The findings come from reading the
LineageOS 18.1 sources; the test steps at the end are what decides.

## What exists

| What | Where |
|---|---|
| Flavour rules, including the lock screen line of each flavour | `devices/classic/android/flavours.json` (`on_the_phone.lock_screen`) |
| Dev-only lock screen default (this branch) | `device.mk`, "Flavour": `ro.lockscreen.disable.default=true` in the `dev` block |
| Framework overlay (no lock screen value in it) | `overlay/frameworks/base/core/res/res/values/config.xml` |
| Wake keys of LineageOS (this branch) | `overlay-lineage/lineage-sdk/lineage/res/res/values/config.xml`, `config_deviceHardwareWakeKeys` |
| Which keys may wake (`WAKE`) | `keylayout/PM8922_keypad.kl` (top-row keys, trackpad click), `keylayout/pmic8xxx_pwrkey.kl` and `pmic8xxx_pwrkey.sleep.kl` (power key) |
| What the special keys send | `rootdir/bin/q20-keys.sh` and the Q20 keys app (`keysapp`); defaults: call=dial, BlackBerry=recents, end=home (Android 11 tree; close in the 12L tree), back=back, click=click, mute=ringer |
| Host test of the rules | `android/hosttest/test_android.py`, `Implementation.test_device_makefile` and `test_lock_screen_defaults` |

`tools/release/assemble.py` has no lock screen rule: it checks the flavour property, the
signing, the files and the kernel and command-line rules of `flavours.json`. The lock screen
rules are enforced by the build files and checked by the host test.

## Why Swipe could not be chosen in dev images

The import of the port (commit 3960b6a) set `config_disableLockscreenByDefault=true` in the
framework overlay, "from when no input device worked and the lock screen could not be
dismissed". Commit 3c070af moved it to a dev-only overlay, `overlay-dev`.

`LockPatternUtils.isLockScreenDisabled` (frameworks/base, core/java/com/android/internal/widget)
returns the stored `lockscreen.disabled` value **or** that overlay value. Settings → Security →
Screen lock → Swipe stores `lockscreen.disabled=0`, but the overlay value still makes the result
true: the lock screen stays off and Settings shows None as the current choice. PIN, password and
pattern work because `isLockScreenDisabled` returns false for a secure lock before it looks at
either value.

## Approach (this branch)

- `overlay-dev` is removed from both trees. `config_disableLockscreenByDefault` is set nowhere.
- `dev` images set `ro.lockscreen.disable.default=true` in a property file of the system image
  (in the `dev` block of `device.mk`: `PRODUCT_SYSTEM_PROPERTIES` in 12L, `/system/build.prop`;
  `PRODUCT_SYSTEM_DEFAULT_PROPERTIES` in Android 11, `/system/etc/prop.default`. The 11 tree had
  the name of 12 up to 0.3.8, which its build drops without a word, so its `dev` images came
  without the property). `LockSettingsService`
  reads it once, when it creates `locksettings.db` on empty user data, and stores
  `lockscreen.disabled=1` for the owner. The phone on the bench still shows the launcher after a
  reboot, and any choice in Settings, Swipe included, replaces the stored value. AOSP's emulator
  uses the same property (`device/generic/goldfish/vendor.mk`).
- It cannot go in the flavour's vendor property file: `vendor_init` may not set `default_prop`
  (system/sepolicy `public/domain.te`).
- `standard` images set neither value: the stock swipe lock after a fresh installation, with
  None, Swipe, Pattern, PIN and Password selectable. The host test fails if a device tree sets
  `config_disableLockscreenByDefault`, `def_lockscreen_disabled` or
  `config_disableMenuKeyInLockScreen`, if `ro.lockscreen.disable.default` appears anywhere but the
  `dev` block, or if a script or init file runs `locksettings` or dismisses the keyguard.
- `config_deviceHardwareWakeKeys` goes from 0 to 23 (Home, Back, Menu, App switch). LineageOS
  ignores the `WAKE` flag of those keys unless their bit is set; with it, Settings → System →
  Buttons offers a wake switch for each key. Home's switch defaults to on (LineageParts), but no
  special key sends HOME unless the Q20 keys app assigns home to it; the other switches default
  to off. Volume stays out: the side keys carry no `WAKE`.

## Keys on the lock screen (from the source, not seen on a phone)

| Key | Screen off | Swipe lock shown |
|---|---|---|
| Power (top) | wakes. With `androidboot.q20.pwrkey=sleep`, which all four boot configurations set, a short press also turns the screen off and locks | |
| Trackpad click | wakes (`WAKE` and the stock `config_wakeOnDpadKeyPress=true`) | nothing |
| Back, BlackBerry key (recents), a key assigned home or menu | wakes only when its switch in Settings → System → Buttons is on (this branch) | Back: nothing |
| Space | does not wake (letter keys have no `WAKE`) | dismisses it: `StatusBar.onSpacePressed` |
| Menu (the BlackBerry key assigned menu in the Q20 keys app) | as above | dismisses it: `StatusBar.onMenuPressed`, allowed because SystemUI's `config_disableMenuKeyInLockScreen` is false |
| Swipe up on the touch screen | | dismisses it |

With a secure lock the same keys should bring up the PIN, password or pattern screen (guess).
On the password screen the keyboard types into the field and Enter confirms. The PIN screen
takes only the key codes 0 to 9 (`KeyguardPinBasedInputView.onKeyDown`); the Classic's digits are
Alt plus a letter and arrive as letter key codes, so on the keyboard probably only the dedicated
0 key works there (guess). Touch works.

## Missing

- **PIN from the keyboard.** Needs a SystemUI change (for example, take `KeyEvent.getNumber()`,
  which the key character map already fills for the digit keys). The Android 11 build applies no
  source patches to the LineageOS 18.1 tree (`android/patches/series.txt` is for 19.1), so it is
  not done here.
- **Letter keys waking the phone.** Would need `WAKE` on each letter line of
  `PM8922_keypad.kl`; left out because of presses in a pocket. Whether BB10 users expect it is
  not established.
- The BlackBerry key sends recents by default, so it does not dismiss the swipe lock unless it
  is assigned menu.
- No `standard` image has been built or run.

## Risks

- **A dev phone updated over existing user data shows the swipe lock** after the update: its
  `locksettings.db` exists already, so the property is not applied, and the overlay that kept the
  lock screen off is gone. Turn it off in Settings → Security → Screen lock → None, or with
  `locksettings set-disabled true` in the USB serial root shell.
- The property only acts on empty user data. A wrong value in a later build would not change
  phones that already have user data.
- Home wakes the phone by default once a key is assigned home; assigning it to the middle side
  key could wake the phone in a pocket.
- The 12L tree gets the same change; it was not checked against the LineageOS 19.1 sources.

## Phone test

Build from this branch (`android/lineage-18.1/README.md`, "Build"). Use a PIN, password and
pattern that you will remember and write none of them into a report or an issue. Do not paste
raw logs with key events into an issue.

### Dev image

Needs: `BB2DROID_FLAVOUR=dev`, a development boot configuration (`development.json` or
`development-emmc.json`, which open the USB serial root shell), and **empty user data** (card:
`--wipe-android-data`; eMMC: a new `userdata.img`).

1. Boot. Expected: the launcher, no lock screen. In the serial shell:
   `getprop ro.lockscreen.disable.default` prints `true`, `locksettings get-disabled` prints
   `true`. Failure: a lock screen, or other values.
2. Settings → Security → Screen lock. Expected: None is marked as current; None, Swipe,
   Pattern, PIN and Password can all be tapped.
3. Tap Swipe. Expected: the Screen lock line now reads Swipe; `locksettings get-disabled` prints
   `false`. Failure: it still reads None (the bug of #45).
4. Short press on the power key, wait 5 seconds, press it again. Expected: the lock screen with
   the clock. Failure: the launcher.
5. Turn the screen off again and press the trackpad click. Expected: the screen wakes to the lock
   screen.
6. Press Space. Expected: the launcher. Failure: the lock screen stays.
7. Lock again (step 4) and swipe up on the screen. Expected: the launcher.
8. In the Q20 keys app set the BlackBerry key to menu. Lock, press the BlackBerry key. Expected:
   the launcher. Set the key back to its default afterwards.
9. Settings → System → Buttons. Expected: a wake switch in the Home, Back, Menu and Recents
   sections, Home's on and the others off. Turn Back's on, turn the screen off, press Back:
   the screen wakes. Turn it off again: Back no longer wakes. Failure: no switches, or Back wakes
   with its switch off.
10. Reboot. Expected: the swipe lock appears after the boot (the choice is kept).
11. Choose Pattern, then PIN, then Password; after each, lock and unlock. With the password, press
    Space to bring up the field, type on the keyboard and press Enter. With the PIN, note whether
    Alt + letter digits and the 0 key are accepted (expected: only 0, with touch for the rest).
12. Choose None. Lock and wake: expected the launcher, no lock screen.
13. Update case, if a dev phone with user data from an earlier build is at hand: after installing
    this build the swipe lock appears (expected, see "Risks"). Step 12 or
    `locksettings set-disabled true` turns it off.

Locked out of a dev image: in the serial shell, `locksettings clear --old <credential>` removes a
known lock. If the credential is lost, deleting `/data/system/locksettings.db` and rebooting
probably removes it on this phone's unencrypted user data (guess, not tried); otherwise erase the
user data as for empty user data above.

### Standard image

Needs: `BB2DROID_FLAVOUR=standard` with your own keys (`android/README.md`, "Signing keys"),
`default.json` or `default-emmc.json`, empty user data. There is no root shell: a forgotten lock
can only be cleared by erasing the user data. Set no lock you might forget before the test ends.

1. Boot. Expected: the LineageOS setup wizard. Skip its screen lock step if it offers one, and
   finish it.
2. Short press on the power key, wait 5 seconds, press it again. Expected: the swipe lock.
   Failure: the launcher (something turned the lock screen off).
3. Settings → Security → Screen lock. Expected: Swipe is marked as current; None, Swipe, Pattern,
   PIN and Password can all be tapped.
4. Repeat dev steps 5 to 12.
5. Optional, with adb if the image allows it: `getprop ro.lockscreen.disable.default` prints
   nothing.

## Sources

LineageOS 18.1 (lineage-18.1 branches of LineageOS/android_frameworks_base,
LineageOS/android_packages_apps_Settings, LineageOS/android_packages_apps_LineageParts and
LineageOS/android_lineage-sdk): `LockPatternUtils.java`, `LockSettingsService.java`,
`ChooseLockGeneric.java`, `KeyguardViewMediator.java`, `KeyguardHostView.java`,
`KeyguardPinBasedInputView.java`, `NotificationShadeWindowViewController.java`, `StatusBar.java`,
`PhoneWindowManager.java`, `ButtonSettings.java` and `button_settings.xml`; AOSP
`device/generic/goldfish/vendor.mk` for the use of `ro.lockscreen.disable.default`.
