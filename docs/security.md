<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Security status

bb2droid in its present state is a development system. It is not hardened, and a phone running
it should not hold data you need to keep private. This page lists what is weak, specifically, on
both the Android side and the BB10 side.

Statements here are read from the source in this repository unless marked otherwise. "Not
verified" means the behaviour has not been observed on a phone.

To report a vulnerability, see [Reporting a vulnerability](#reporting-a-vulnerability).

## Summary

| Area | State |
|---|---|
| Android build type | `userdebug` |
| Image signing | `dev`: public AOSP test keys. `standard`: the builder's own keys by default; the public AOSP test keys when the release is built and assembled as a test-keys release and says so in its name ([item 1 of the minimum bar](#minimum-bar-for-a-standard-image)). No `standard` image has been built yet |
| SELinux | Permissive; neverallow checks ignored at build time. Upstream's device policy (written, built, not run on a phone) is in the 12L tree copy only; the Android 11 images keep the few labels they had |
| Verified boot | None. Boot state reported as `orange` |
| User data | Unencrypted ext4 on a removable card. Upstream's optional encryption is in the 12L tree copy only and has not been tried on a phone |
| Key storage, lock-screen credential check | Software only, no hardware backing |
| adb | Unauthenticated with the debug ramdisk of the `dev` flavour, and in upstream's 12L tree, with `development.json`, it is offered beside the USB root shell and runs as root. The plain ramdisk, the default, keeps stock adb authorisation (not verified on a phone) |
| USB root shell | Only a `dev` image opens it, with `development.json`. The test kernel opens one when no ramdisk is passed |
| Kernel | Linux 3.4.113 with 2014-era GPU, ION and Wi-Fi drivers. `/dev/mem` in the test configuration; the release configuration has none (not booted on a phone yet) |
| Bluetooth | In every image by default, off until the user turns it on; once on, a remote attack surface ([Wi-Fi and Bluetooth](#wi-fi-and-bluetooth)) |
| BB10 side | Stays rooted; any BB10 app can become root |

Every boot of a phone so far used a `dev` image, the debug ramdisk, the test kernel and the command
line of `development.json`. What this page says about the `standard` flavour, the plain ramdisk and
the release kernel is read from the source and checked by host tests only.

## Android side

### Build and signing

- The only build target is `lineage_classic-userdebug`. A `userdebug` build contains the `su`
  SELinux domain and honours `androidboot.selinux=permissive`.
- Images of the `dev` flavour are signed with the **public AOSP test keys** unless the builder
  gives a key folder. Anyone can sign an app or an update with them. An app signed with the
  platform test key can share the system user id and obtain signature-level permissions.
- `standard` images are signed with a key folder of the builder's own
  ([`android/README.md`](../android/README.md), "Signing keys"); the build refuses the AOSP test
  keys and two equal certificates for them, and `tools/release/assemble.py` refuses a `standard`
  release whose images or build record show a test key. Apps whose source folder carries a
  certificate of its own stay signed with that public key; `release-info.txt` lists them. Such
  an image reports `ro.build.tags=dev-keys`. No `standard` image has been built yet.
- **A `standard` release may be signed with the public AOSP test keys when it says so.** This is
  the maintainer's decision of 2026-12-10 for the project's public releases, which are published
  without private release keys, as the maintainer's other ROMs are. It
  takes two explicit requests, and without both the refusals above stay: the build with
  `BB2DROID_TEST_KEYS=1` and no key folder, and `assemble.py --test-keys`. The images then report
  `ro.build.tags=test-keys`, `release-info.txt` says `signing=aosp-test-keys`, the release id
  ends in `-testkeys` and the folder's name contains `test-keys`. Everything else of `standard`
  is unchanged: no USB root shell, the plain ramdisk, the release kernel, the forbidden files.
  **What such a release is worth:** exactly what the second item of this list says of the test
  keys. Anyone can sign an app that the system takes as its own (shared system user id,
  signature permissions), or a system update, with keys that are public. The signature of the
  system therefore proves nothing about who built it; what a user can check is the SHA-256 of
  the release's files against the published ones. Moving later to images signed with other
  keys means erasing the Android user data.
- The base is LineageOS-UL's fork set for Android 12L on old kernels. The build merges the
  official LineageOS `frameworks/base` up to a pinned commit to pick up later security
  backports; the other forks are as their upstream left them. The base manifest is not pinned.

### SELinux

- Both boot configurations pass `androidboot.selinux=permissive`. Nothing is enforced, and the
  SELinux labels mentioned below restrict nothing.
- A device policy exists (`devices/classic/android/device/sepolicy/`). It is written from the
  denial log of one phone (permissive, five hours after boot, the first minutes of the log
  already gone) and from the sources. **One phone has booted with it, permissive**
  (2026-12-13), and was switched to enforcing at run time for a few minutes (`setenforce 1`
  in the serial root shell, step 3 below): the system services stayed up, Settings opened,
  the screen went off and on, the sensors were listed. Wi-Fi did not come up, and commands
  typed into the serial shell could not reach `system_server`. **The rules written after
  that trial have not run on a phone**: the Wi-Fi HAL reading the per-phone calibration file
  (new type `q20_wifi_nvram_file`), services writing to the serial port (`dev` only), labels
  for the partition size file, the input devices' name files, `/proc/last_kmsg` and the
  mass-storage gadget's file, a readable type for `ro.bluetooth.library_name`, and the new
  name of the serial shell service. No phone has booted enforcing.
  - Labels for the nodes the HAL services use (battery, backlight, notification LED, sensors,
    card statistics, GPU clock, Wi-Fi driver parameters, memory tunables) in place of access to
    all of `sysfs` and `proc`.
  - Property types for `persist.q20.key.*`, `q20.keys.stop` and the boot helpers' results.
  - The two HAL services that ran in init's domain (software gatekeeper, clearkey DRM) get the
    domains of AOSP's default services.
  - The project's root helpers leave the `su` domain. Each kind of work has a domain of its own:
    `q20_data` (the card's data partition), `q20_firmware` (BB10's firmware files, the Wi-Fi
    address), `q20_settings` (settings through `system_server`), `q20_wdt_guard` (the reboot
    before the watchdog deadline), `q20_keys` (the key helper), `q20_marker` (the success
    marker for the boot chooser; added later, from the script alone, and not built yet).
  - `q20_entropy` (12L tree copy only; added later, not run on a phone, and not permissive: when a rule is missing
    it does nothing and the boot waits as before) is the domain of `/vendor/bin/q20-entropy`,
    which keeps a random seed across boots; see the weakening below.
- **These six domains are permissive** in `userdebug` builds, the only kind built: their rules
  come from reading the scripts, and a helper that is refused at boot can leave a phone that
  does not start. A missing rule is logged and not refused. Each `permissive` line is to go
  when that domain's log from a phone is clean.
- What stays a weakening under this policy, by design of the helpers:
  - `q20_settings` and `q20_keys` are root processes that `system_server` obeys because their
    user id is root (settings, package state, key injection, starting activities).
  - `q20_firmware` may read the whole card (`root_block_device`), not only the firmware area.
  - `q20_data` mounts a tmpfs over `/data` and sets `ro.crypto.state` when the card did not
    mount. AOSP forbids such a mount to all but a few domains, so the policy does not allow it:
    the fallback works only while `q20_data` is permissive.
  - Once Android has booted, and only when it holds the marker key, init mounts the card's
    first partition (the FAT that BB10 reads) read-write for the moment `q20_marker` writes
    the success marker, with access for root alone and a label of its own. Until then Android
    did not mount that partition at all.
  - **The kernel counts a file on the card as secret random input** (12L tree copy only). This board gives the
    kernel no hardware random number generator, and one boot waited 47.9 seconds for the
    kernel's random pool before keystore2 and KeyMint could go on. `q20-entropy` keeps 512
    bytes of `/dev/urandom` in `/data/vendor/q20-entropy/seed` (root, `0600`, a type of its
    own), hands them to the kernel early in the next boot counted as 512 bits
    (`RNDADDENTROPY`), and replaces the file before it does, so that no seed is counted in two
    boots. `/data` is not encrypted in the plain configuration: whoever reads the card in
    another device while the phone is off knows the seed of the next boot, and the keys made
    early in that boot rest on that seed plus the little the kernel gathered in its first
    seconds. Earlier boots and what the phone gathers later are not affected, and the reader
    of the card already has all of `/data`. The domain holds `CAP_SYS_ADMIN` for that one
    ioctl and can reach nothing else with it.
    Fork: the Android 11 images do not have the tool, so they have neither the wait nor this
    weakening. Android 11 has no `vdc keymaster earlyBootEnded` step, and in a boot of the
    0.2.2 candidate (eMMC, 2026-12-13) the kernel declared its pool initialised at 19.5 s with no
    step of init waiting for it before that.
- Five helpers of the `dev` flavour stay in `su`: the serial root shell
  (`vendor.q20-acm-shell`), the helper that puts adb beside it (`q20-acm-adb`), the gadget
  watcher (`q20-acm-guard`), the logcat copy (`q20-logkmsg`) and the GL test (`q20-gltest`).
  `su` is a permissive domain of `userdebug` builds: a process in it is not restricted and can
  switch enforcement off. The five services are defined in one file,
  `rootdir/etc/init.classic.dev.rc`, which `device.mk` installs only in a `dev` image
  (`/vendor/etc/init/hw/init.classic.dev.rc`); their extra rules are in `sepolicy/dev`, which
  only a `dev` image's policy includes (`BB2DROID_FLAVOUR` in `BoardConfig.mk`). A `standard`
  image has neither the services nor the rules. Until this change the definitions were in the
  rc files of both flavours and only the actions that start them tested
  `ro.vendor.q20.flavour=dev`: on a `standard` image that boots permissive, a process allowed
  to reach init's property socket could have asked init for one by name (`ctl.start`). The
  actions keep that test, and `q20-boot.sh acm-adb` and `acm-guard` now end at once unless the
  flavour is `dev` and the command line has `androidboot.q20.usb=acm`. Checked by the host
  tests; **no `standard` image has been built or booted**, and a `dev` image with the new file
  has not booted either.
  Fork, Android 11 tree: the same split for the four services it has (no `q20-acm-adb`), in its
  own `init.classic.dev.rc`, which its `device.mk` copies for `dev` alone; `q20-boot.sh acm-guard`
  makes the same check. That tree has no device policy, so its boot helpers that both flavours run
  stay in `su` in `init.classic.rc` (see "Summary"). Host tests only; not built or booted yet.
- **The process-group mount gives `system_server` more than AOSP does** (12L tree copy only). The 3.4 kernel has no
  cgroup v2, so `init.classic.rc` mounts a cgroup v1 hierarchy without controllers at
  `/sys/fs/cgroup` (`name=q20procgroup`, `nodev noexec nosuid`) and gives the folder to
  `system`, as AOSP's `cgroups.json` asks for the v2 root. Its files have the type `cgroup`,
  not `cgroup_v2`, and two rules in `sepolicy/vendor/hal.te` let `system_server` create
  folders and change file attributes on that type. The policy cannot tell this hierarchy from
  the others: the two rules hold for every cgroup v1 hierarchy of the phone (the CPU groups
  under `/dev/cpuctl` among them), where AOSP lets `system_server` read, write and remove
  groups but not make them. What a
  v1 hierarchy adds over v2 is the `release_agent` file in its root, a program path the kernel
  runs as root when a group with `notify_on_release` empties. Init changes the owner of the
  folder only, and nothing in the device tree changes the owner or mode of that file, so only
  root can write it; AOSP gives `system_server` no capability that overrides file ownership.
  Seen on a phone: the mount from init, and stop and start of a service with the policy
  switched to enforcing at run time. Read from the sources, **not checked on a phone**: the
  owner and mode of `release_agent` there.
- One `dev` helper has a domain of its own instead of `su`: `q20_gpu_rate`
  (`sepolicy/dev/q20_gpu_rate.te`), for `q20-boot.sh gpu-rate`, which writes the GPU clock rate
  of `persist.vendor.q20.gpu_mhz` to the test kernel's `/proc/q20_gpu`. It has no `permissive`
  line. It may read and write that file (new type `q20_proc_gpu`), read the time of kgsl's last
  snapshot (`q20_sysfs_gpu_snapshot`), set its mark (`q20_gpu_rate_prop`) and the request
  (`q20_tuner_gpu_prop`, which `vendor_init` reads for the trigger) and write to the kernel log. Written from the script, **not run
  on a phone**: a rule that is missing shows as a denial of `q20_gpu_rate`, and when the phone
  enforces the helper then does nothing and the clock keeps the boot's rate. A weakening that
  comes with it: `/proc/q20_gpu` also takes the names of the GPU bring-up steps, so the domain
  could run those; the script writes `rate <MHz>` only. The request is set by root in the
  serial shell or by the tuner app, which has a domain of its own, as has the CPU clock helper
  ("The clock tuner app and its helpers" below).
- `BoardConfig.mk` sets `SELINUX_IGNORE_NEVERALLOWS := true`, and so does the legacy qcom
  policy the build includes (`device/qcom/sepolicy-legacy`, in `userdebug` and `eng` builds).
  With the checks on, the policy has 1263 violations. 1258 are there without this device
  tree's policy: the legacy qcom policy's app domains and its `userdebug`-only test rules, and
  LineageOS' additions. The other five are one rule of that policy (ioctl and lock on
  `debug_gralloc_prop`, forbidden by AOSP's `private/property.te`) applied to each of the five
  helper domains (counted before `q20_marker` was added). The switch cannot go before the
  legacy policy is replaced or trimmed.
- Denials of the collected log that the policy leaves open:

  | Denial | Why it is left |
  |---|---|
  | `mediaprovider` lists a `recovery` folder on the data partition (`cache_recovery_file`) | Not a device matter; the listing is skipped |
  | every app domain, `getopt` on zygote's socket; `vold` asks for the boot control HAL | Not logged any more (`dontaudit`): the first is libcore asking whether a descriptor it closes is a socket, the second a HAL this phone does not have |
  | `system_app` searches `/data/local/tmp` (`shell_data_file`) | Not logged any more (`dontaudit`). Seen with Settings open while enforcing. The Adreno libraries look there for debugging files in every process that draws with the GPU; refused, they find none, which is the normal case. The cause is read from the libraries' strings, not traced on the phone |

  Denials of the first boot with the policy that are answered without a rule for the domain
  that was refused (none of these answers has run on a phone):

  | Denial | Answer |
  |---|---|
  | `zygote` reads a Bluetooth property | The property is `ro.bluetooth.library_name`, read once by LineageOS' `AudioSystem` class when zygote preloads it; the legacy qcom policy labels the prefix `ro.bluetooth.` as a Bluetooth property, which AOSP forbids zygote to read. The name now has the type every domain may read |
  | `vendor_init` reads `init.svc.q20-acm-shell` (`dev` only) | Init checks a property trigger of a vendor rc file against what `vendor_init` may read, except for `init.svc.vendor.*`. The service is now `vendor.q20-acm-shell`. Under enforcement the old name made init drop the action that starts a stopped shell again |
  | `init` changes the owner of `/proc/last_kmsg` and of the mass-storage gadget's `file` node | Both nodes get a label init may chown (`q20_proc_last_kmsg`, `sysfs_android_usb`). The gadget's path is taken from the kernel sources, not seen on the phone |

#### Moving to enforcing

Not done yet. The steps, each of which can be undone:

1. **Install the policy and the rc files together**, in an image or as files
   (`/vendor/etc/selinux/precompiled_sepolicy`, `vendor_sepolicy.cil`, `vendor_file_contexts`,
   `vendor_property_contexts`, `/vendor/etc/init/hw/init.classic.rc`, `init.classic.usb.rc`,
   and `init.classic.dev.rc` for a `dev` image).
   The new `init.classic.rc` names domains only the new policy has; with the old policy its
   boot helpers do not start.
   The old `init.classic.rc` works with the new policy as long as the phone is permissive.
   Reboot: labels of properties, of files in `/data` and of the HAL services are applied at
   boot.
2. **Collect, still permissive.** After a full boot use each feature once (Wi-Fi, Bluetooth,
   sensors, a call, the camera, each special key, a reboot through the watchdog guard), then run
   [`tools/selinux/denials.sh`](../tools/selinux/README.md) and add what is missing. Repeat
   until the log has only lines of the table above. Check its process list: nothing in the
   `su` domain except the `dev` helpers, nothing but init in the `init` domain.
3. **Try it at run time.** In the serial root shell of a `dev` image: `setenforce 1`, use the
   phone, read the log. `setenforce 0` goes back; so does any reboot, because the boot
   parameter still says permissive. The shell is in `su` and keeps working while the phone
   enforces. If the shell is lost: hold the power key for about 15 seconds; the phone resets
   and boots BB10. This trial covers a running system only, not what happens during boot.
   A newer policy can be tried the same way without installing it: `load_policy <file>` with
   the build's `precompiled_sepolicy` replaces the rules of the running kernel until the next
   boot. Rules for types the phone already uses apply at once. Labels do not: a file keeps its
   type until `restorecon` or `chcon` (in `/data`) or the next boot (`sysfs`, `proc`,
   properties, the service name in the rc file).
4. **Remove the `permissive` lines** of the helper domains whose log is clean, rebuild, repeat
   step 2. The tmpfs fallback of `q20_data` has to move into `init.classic.rc` first.
5. **Enforce from boot**, first with the `dev` flavour: make a boot bundle from a copy of
   `devices/classic/boot/development.json` without `androidboot.selinux=permissive` and keep
   the previous bundle. A `userdebug` image enforces when the word is absent. If Android does
   not come up, the serial root shell may still answer (`setenforce 0`); otherwise hold the
   power key for about 15 seconds, let BB10 start, and put the previous boot bundle back.
   Nothing on the card has to be changed to go back.
6. Only then change `default.json` and `BOARD_KERNEL_CMDLINE`, and drop the weakening from this
   page.

### Verified boot and the ramdisk

- There is no verified boot, no dm-verity and no AVB. Nothing checks the images on the card. The
  boot chooser recognises the card only by a fixed disk signature, which is not a secret.
- Both boot configurations pass `androidboot.verifiedbootstate=orange`. With it, init accepts
  the debug properties of a debug ramdisk.
- `android/ramdisk/mk-q20-ramdisk.py` makes a plain ramdisk by default (the build's, repacked)
  and a **debug ramdisk** with `--debug`, for the `dev` flavour only: `ro.adb.secure=0` (adb
  without host authorisation), `persist.sys.usb.config=adb`, `ro.debuggable=1`, and core
  services marked non-fatal so that a crashing service does not reboot the phone. The plain
  ramdisk adds none of this. A phone has only been booted with the debug ramdisk.

### The two boot configurations and the USB port

| Configuration | USB |
|---|---|
| `devices/classic/boot/default.json` | No USB serial shell switch. The port follows Android's own USB rules. **This configuration has never been run on a phone**; whether Android boots with it and what the port then does is not verified |
| `devices/classic/boot/development.json` | Adds `androidboot.q20.usb=acm`. In a `dev` image, init turns the port into a serial port and runs a **root shell on it without authentication**, restarted whenever it exits. It is available to whoever connects a cable, before `/data` is mounted and while the screen is locked. In a `dev` image of upstream's 12L tree, once adbd can run, the same port also offers **adb without authentication, with adbd running as root** (`q20-acm-adb`; not with `androidboot.q20.acmadb=0`; the rule has not run on a phone; the fork's Android 11 tree does not have it). A `standard` image has no such service, in both trees: its definition is in `init.classic.dev.rc`, which only a `dev` image installs, whatever the command line says (not verified on a phone). `androidboot.q20.usb=acm-first` (in no shipped file, for USB tests) opens the same shell with Android's USB functions behind it ([docs/hardware/usb.md](hardware/usb.md)) |

Two things `default.json` does not close:

- With the debug ramdisk of the `dev` flavour, adb is unauthenticated. With `development.json` such an
  image also runs adbd as root without anyone switching on "Rooted debugging": whoever connects a
  cable gets `adb shell` as root, file transfer and port forwarding, on top of the serial root shell.
- The test kernel configuration (`q20_android_test_defconfig`), the only one that has booted
  Android so far, has a built-in ramdisk whose `/init` opens a root shell on the USB serial port
  **when no Android ramdisk is passed**. It does not read `androidboot.q20.usb`. Only
  `q20init.usb=off` on the command line turns it off, and neither configuration sets that. The
  release configuration `q20_android_defconfig` has no built-in ramdisk, and the boot bundle
  script refuses to make a bundle for it without an Android ramdisk.

With the test kernel, the first key presses and touch reports after boot go to the kernel log
(`CONFIG_Q20_INPUT_LOG`; `q20_kbd=full`, `q20_touch=on`, `q20_tpad=on`). The release kernel has
no such log, and `make-atags.py` refuses the `debug` words of `q20_touch=` and `q20_tpad=` for
it. The development configurations also ask for selected logcat lines to be copied into the kernel
log (`androidboot.q20.logkmsg=1`), which only a `dev` image does; `default.json` and
`default-emmc.json` name the copy as off. All of them set `ignore_loglevel`. The
kernel log is kept in preserved memory and can be read from BB10 after a reset, so with the test
kernel a passcode typed right after boot can end up readable there. The release kernel lets only
privileged readers see the kernel log (`CONFIG_SECURITY_DMESG_RESTRICT`).

All of them set `q20_wdt_max=0`, and a `standard` release must: the word is a maximum uptime,
not a hang detector. With a number N the kernel stops petting N seconds after boot and the phone
is reset within 45 s, healthy or not; without the word N is 240. What brings the phone back to
BB10 is the kernel petting its three watchdogs itself (the AP watchdog from a timer, the PMIC's
from a work item, TrustZone's from CPU0): a panic or an oops within seconds, a soft lockup after
about 20 s (it panics), a CPU that holds the pet timer with interrupts off within 45 s, work items
that no longer run within about 55 s. This is read from the kernel source; a panic's return to
BB10 has been seen on the phone. **A hung Android whose kernel still runs is not covered: nothing
resets the phone, and the way out is to hold the power key for about 15 seconds.** A hard lockup
of the CPU that holds none of the pet timers is not covered either (no hard-lockup detector is
built). `tools/release/assemble.py` requires the four watchdog words for a `standard` release
(item 11 below) and refuses the USB shell switch, `logkmsg=1` and the `debug` words.

### User data

- `/data` is plain ext4 on partition 4 of the microSD card. Whoever holds the card can read
  everything. The 3.4 kernel has no file-based encryption.
- Full-disk encryption is prepared as an option (`encryptable=footer` in the `fstab`, started
  from Settings; never forced) and **has not been tried on a phone**. Without hardware-backed
  keys it protects only a card that was taken out or a phone that is off, and only as far as a
  password asked for at start-up is strong; with Android's default password the key material is
  on the card. An installation made before the option existed keeps an `fstab` without the flag
  until its file system is shrunk by hand. [data-encryption.md](data-encryption.md).
- The card's first partition is writable from BB10 apps and from Android.
- KeyMint and Gatekeeper are the AOSP software implementations. Keys and the lock-screen
  credential verifier are not protected by hardware.
- In `dev` images the lock screen is off after a fresh installation
  (`ro.lockscreen.disable.default`); the user can choose Swipe, PIN, password or pattern in
  Settings. `standard` images keep the stock lock screen (not verified on a phone). See
  [hardware/lock-screen.md](hardware/lock-screen.md).

### The key-mapping app and its root helper

- The app `Q20Keys` (`devices/classic/android/device/keysapp`) is signed with the platform key
  and runs as the **system user** (`android.uid.system`), so that it can set the properties
  `persist.q20.key.*`.
- Changing any of those properties starts `/vendor/bin/q20-keys.sh`, an init service that runs as
  **root in the domain `q20_keys`** (until now `su`; the domain is permissive in `userdebug`
  builds, see "SELinux"). A resident instance of the same script reads key events
  and acts on them: it sends key codes, starts the launcher activity of a named package, closes
  the focused task, or toggles the ringer mode.
- `persist.q20.key.*` has a property type of its own (`q20_keys_prop`), which only the domain
  of system-UID apps (`system_app`, the key-settings app among them) and init may set and the
  helper reads. **With SELinux permissive that restricts nothing**: any process allowed to set
  properties can write them. The helper validates each value against a fixed list (16 action
  words, a key code, or `app:` plus a package name), which limits the result to "send a key" or
  "open an installed app".
- A resident root script that `system_server` obeys stays a weakening whatever its domain; the
  framework should handle the keys
  ([#36](https://github.com/meowingwhitey/bb2droid/issues/36)).

### The clock tuner app and its helpers

Upstream's 12L tree only: the fork's Android 11 images have neither the app nor the helpers.
`dev` images only; a `standard` image has neither the app nor the helpers, their policy or the
kernel switches. **Compiled into a `dev` image; not run on a phone.**

- The app `Q20Tuner` (`devices/classic/android/device/tunerapp`, package `org.q20.tuner`,
  `/vendor/app/Q20Tuner`) is an ordinary app: its own user id, no `sharedUserId`, no permission,
  not privileged. It writes no device file and starts no program. It sets two properties,
  `persist.vendor.q20.gpu_mhz` and `persist.vendor.q20.cpu_mhz`.
- It is signed with the platform key for one reason: `sepolicy/dev/seapp_contexts` gives the
  SELinux domain `q20_tuner_app` to the package of that name with that signature. The domain
  has no `permissive` line. Beyond what every app may do it may set the two request properties
  (`q20_tuner_gpu_prop`, `q20_tuner_cpu_prop`), read the helpers' marks and the published CPU
  state (`q20_gpu_rate_prop`, `q20_cpu_rate_prop`), read `/proc/q20_gpu` (`q20_proc_gpu`) and
  read the thermal zones (`sysfs_thermal`). No other app domain may set the two properties.
- A change of either property starts a root helper, `q20-boot.sh gpu-rate` (domain
  `q20_gpu_rate`) or `q20-boot.sh cpu-rate` (domain `q20_cpu_rate`, new, no `permissive` line:
  `/proc/q20_cpufreq` read and written, its properties, the kernel log). Each helper takes a
  value of its fixed list (192, 200, 228, 266, 320, 400; 384, 756, 1512) or the empty value and
  clears anything else without a write; init already refuses a value that is not a number.
- What this weakens, against a `dev` image without the app:
  - A program that needs no root now decides the GPU and CPU clock: until now only root in the
    serial shell could set the GPU request, and nothing set a CPU clock. The reach is the two
    fixed lists. A rate the phone does not survive is dropped by the helpers' 120-second marks;
    a rate that draws wrongly, heat and battery drain are not guarded.
  - The app reads `/proc/q20_gpu` (clock registers, the PLL and bus state of the GPU; nothing of
    the user) and the SoC and battery temperatures of `/sys/devices/virtual/thermal`, which no
    app could read before. Their label does not change: it is `sysfs_thermal` in both flavours,
    from the legacy Qualcomm policy.
  - The CPU helper publishes the cores' clock and the state of the kernel's switch in two
    properties that only it sets and only the app reads.
  - **With SELinux permissive** (the `dev` boot configuration starts the phone that way) none of
    the domain limits holds: any process that may reach init's property socket can set the two
    requests. The helpers' value checks still hold.

Other init services in the device tree also run as root: the boot helper `q20-boot.sh` in
several roles, each in a domain of its own (see "SELinux"), and, in the `su` domain, the USB
shell, the helper that puts adb beside it, the shell's guard, the log copier and a GPU test
started only by a boot switch; these five exist only in a `dev` image
(`init.classic.dev.rc`; four in the fork's Android 11 tree, which has no adb beside the shell). The sensors service is given the `input` group, so it can read every
input device, keyboard and touch screen included.

### The hardware test app

Every image, `standard` included, carries the hardware test app `org.bb2droid.hwtest`
(`/vendor/app/Q20HwTest`, launcher entry "Q20 Hardware Test"), built from
[`tools/hwtest-app`](../tools/hwtest-app/README.md) by the Android build. What it can do, read
from its manifest and source:

- It is an ordinary app: its own user id, no `sharedUserId`, not privileged, not platform-signed.
  The build signs it with its default key (`releasekey` of the key folder; the AOSP test key in a
  `dev` build without one), which it shares with every other app that names no certificate; it
  asks for no signature permission, so that gives it nothing.
- Permissions: `VIBRATE`, `HIGH_SAMPLING_RATE_SENSORS`, `ACCESS_NETWORK_STATE`,
  `ACCESS_WIFI_STATE`, and `RECORD_AUDIO`, a runtime permission it asks for on its audio screen.
  No `INTERNET`, location, storage or Bluetooth permission.
- One exported component, the launcher activity, which reads nothing from the intent that starts
  it. No service, provider or manifest receiver.
- It reads the input events of its own window, the sensors, battery, Wi-Fi and Bluetooth state,
  build properties and world-readable `sysfs` files (thermal zones, backlight, CPU clocks). It does
  not read the serial number, MAC, Bluetooth or IP address, or the Wi-Fi network name. No root, no
  shell commands, no writes to settings or files.
- It logs nothing and writes no file. Keys, touch positions and the text of its keyboard test
  field are only drawn on the screen; that field keeps no saved state and is excluded from
  autofill and content capture. The five-second microphone test stays in memory.

`android/hosttest` checks the manifest, the module definition and the absence of logging, file,
process and network calls in the source. What remains: an extra launcher entry and exported
activity in every image; like any app, its last screen may appear in the recent-apps thumbnail
the system keeps; a granted microphone permission stays until revoked. The app cannot be
uninstalled, only disabled in Settings. Not verified on a phone with the app built this way.

### App signature spoofing

LineageOS-UL's `frameworks/base` carries an "app signature spoofing" change. It adds the
permission `android.permission.FAKE_PACKAGE_SIGNATURE`, with protection level `dangerous`: once
a user grants it, an app can present another app's signature to the system, which is how a
free reimplementation of Google's services passes as the original. It also lets a malicious app
do the same.

bb2droid does not need it. `android/patches/series.txt` applies that change **in reverse**, as a
`recommended` step that `apply-patches.sh` runs by default, so an image built as documented does
not have the permission. The patch file is in the repository only for that purpose. Not
verified: that the permission is absent from an image built from this tree, and a build from the
alternative manifest for the official LineageOS base, which was never built.

### Kernel

- Linux 3.4.113, long out of support, with the kgsl GPU driver, ION and the bcmdhd Wi-Fi driver
  of that period. The GPU user-space driver is a closed binary built for Android 4.4.
- The test configuration enables `/dev/mem`, logs the first input events and leaves the kernel
  log readable without privileges. The release configuration has none of these; it has not been
  booted on a phone yet.
- `/dev/kgsl-3d0` is mode `0666`; `/dev/ion` is `0664`. Per-process GPU page tables are switched
  on by the boot configurations (`kgsl.perprocess=1`).
- The display and GPU IOMMUs are switched off.
- debugfs is mounted in `dev` images; `standard` images do not mount it.
- The series adds root-writable `/proc/q20_*` control files with large effects (clock requests
  to the power manager, watchdog control). Some world-readable ones print physical addresses.
- The kernel holds the TrustZone watchdog token material in memory for as long as it runs.
- Sound is in both kernel configurations since kernel patch 0148: the sound card through the
  audio DSP that BB10 left running, with no voice path, no DSP loader and no ADSP RPC built. The
  speaker amplifier's switch files (`/sys/kernel/q20_audio/amp*`) are mode 0600 (root only). The
  microphone is reached through Android's audio service and its `RECORD_AUDIO` permission, as on
  any phone; `/dev/snd/*` is mode 0660 for system and the audio group (AOSP's ueventd rule).
- The torch and the charge supervisor are in both kernel configurations since kernel patches 0150
  and 0151. `/proc/q20_torch` and `/proc/q20_charge` are mode 0600 (root only). The torch's
  `brightness` node is owned by the `cameraserver` user, mode 0644 (`init.q20.camera.rc`), so an
  app switches it only through Android's camera service (the flashlight tile). The supervisor
  writes three PMIC registers with BB10's values and refuses any other write.
- The magnetometer's `cal` attribute (AMI306 serial number) is 0400 (root only) since kernel
  patch 0069 (not verified on a phone).
- Wi-Fi uses a fixed, locally administered address per phone; there is no per-network address
  randomisation. Regulatory transmit power limits are not configured.

### Wi-Fi and Bluetooth

- Bluetooth: the stack is in every image by default and off until the user turns it on
  (`def_bluetooth_on=false`); once on, it is a remote attack surface like on any phone (the
  LineageOS 19.1 stack, with BB10's BCM4334 patch or the chip's ROM firmware). The address is a
  random locally administered one kept in `/data`; it is printed to logcat by the HAL and libbt
  at every switch-on (not collected by any tool of the project). Not verified on a phone in this
  form.
- Wi-Fi and Bluetooth firmware: the files live in MiB 1 to 3 of the card, outside every
  partition; only root (BB10 or Android) can write there (on BB10, that the card's device node is
  root-only has not been checked on a phone). Android takes a file only when its SHA-256 and
  size are in the vendor image's list, and keeps the copies in a read-only tmpfs. The import runs
  in the domain `q20_firmware`, which has read access to the whole card (`root_block_device`)
  and is permissive in `userdebug` builds for now (see "SELinux"). Not verified on a phone.

### Google apps

Not in any image by default. If you add them at build time, Google's services are installed as
privileged apps, as on any Android device with them.

## BB10 side

### The phone stays rooted

bb2droid requires a phone rooted with AutoRoot and does not undo that. What follows was observed
on the phone this project was developed on and is a property of the rooting method, not of
bb2droid:

- helper programs installed by the rooting tool let **any app become root**;
- a root SSH server listens on the phone;
- the system accepts unsigned apps;
- the root boot chain registers the add-ons' files as trusted for execution at each boot.

`tools/hardening` holds an optional, unsupported script that tightens one of these points.

### What the boot chooser adds

- A root service at every boot (`/var/addons/bb2droid`), and a resident root process that waits
  for requests from the app.
- The loader, which can stop the operating system, and `physmem-read`, which reads physical
  memory, are registered as trusted at every boot while the boot chooser is enabled.
  `boot-chooser.sh disable` reduces the trust list to the script alone.
- The app is unprivileged and unsigned. It can only write requests to one PPS object that is
  writable by the app's group; the boot chooser checks every request against allow-lists. With
  `go_confirm=app`, the default, a real start is confirmed only on the app's own screen;
  `go_confirm=system` adds a system dialog that an app cannot imitate.
- **What that channel can undo.** The allow-list for the app's `set` request includes
  `boot_dialog=1`, `auto=1` and `default=android`, and `go` is one of its requests. So a
  process that can write the request object (the app's group) can turn the chooser at boot
  and automatic start back on after you turned them off, and can ask for a start now (refused
  while the phone is locked or the battery is low; with `go_confirm=app` nothing else is
  asked). It cannot change `armed`: that key and the rest are set from a root shell only, so
  with `armed=0` every such start stays a rehearsal.
- The add-on's folders must be owned by root with mode `0700`; the start script does nothing
  otherwise. Expected hashes of the tools and the bundle are kept there and are checked before
  each use.
- **There is no check of the tools against known-good hashes held by the project.** The hash
  list on the phone is computed by the installer from whatever was built. A tool build that is
  new to the phone has never run there. Do the first start by hand and as a rehearsal
  (`armed=0`, the state after installation). By default nothing starts Android at boot; turn on
  the chooser dialog at boot and automatic start (`boot_dialog=1`, `auto=1`) only after a real
  start has succeeded.
- `/var/rootdata` is world-writable without the sticky bit on a stock phone. The boot chooser
  refuses to export the watchdog state unless the folder is protected (`chmod +t`), because
  another process could otherwise swap its run folder.
- **During app installation the app package is a file with mode `0666`** directly under
  `/var/rootdata/bb2droid-install`, and the installer job object is created with mode `666`. The
  stock installer did not respond to stricter modes. The file is world-writable by its mode;
  the SHA-256 of the copy is compared before it is handed to the installer, and the file is
  deleted afterwards. The window between that comparison and the installer reading the file is
  not closed.
- The card markers are protected by a keyed hash. The key (`state/marker.key`) is a secret of
  that phone. A marker without a valid token is ignored, except the one that can only keep the
  phone on BB10. Android needs the same key to write the success marker and keeps it in
  `/data/vendor/q20-marker/marker.key` (root, `0600`, in no image). The user-data partition is
  not encrypted by default, so whoever can read the card in another device can read that key.
  With it a BB10 app could forge the success marker, which keeps automatic start going after
  starts that failed, or the request to start Android at the next boot; it gives no access to
  either system.

### TrustZone watchdog state

To keep the phone alive after QNX stops, bb2droid has to send the watchdog pets the stock
software would have sent. `tzwdt-state` reads the stock daemon's counter and recomputes its hash,
read-only, and exports the state to a root-only file that is copied and deleted at once. The
loader passes it to the kernel, which wipes the hash from the hand-over block after reading it
and never prints it. The token material is specific to one boot.

### PMIC watchdog

The boot chooser pauses the PMIC watchdog with the stock command just before the launch. Linux
arms it again. If a launch is aborted the chooser turns it back on, and the removal script does
the same.

### What the autostart hook does to a stock process

The hook is a library placed in the private library folder of one stock app. BB10 starts that
app's headless process at every boot, and the process then loads the hook **instead of the
system logging library**. The hook passes logging calls through to the real library and sends
one invocation that starts BlackBerry World's service. No stock file is replaced, but code from
this project runs inside a stock process, with that process's (unprivileged) identity, at every
boot.

The hook has a boot-loop failsafe ([`bb10/autostart-hook/README.md`](../bb10/autostart-hook/README.md)):
it counts its starts in `/var/rootdata/bb2droid-autostart-hook.count`, stops starting the root
boot chain after three starts in a row that did not stay up ten minutes, and skips a start while
Volume Down is held. Only the root side deletes the count, and it never opens it. The folder is
world-writable; with its sticky bit (set by the installer) only the hook's user and root can
delete or replace the file. Another app could still switch the hook off by putting a file of its
own under that name, and with the sticky bit cleared it could delete the count and keep the
failsafe from stopping a fault. The failsafe is tested on the computer only, and the installer
places the hook only on request.

### Preserved memory

Reserving the project's objects takes space in a region that stock components also use for crash
records. A stock component that reserves later than usual may not fit.

## Minimum bar for a standard image

A `standard` image, the flavour meant for people other than developers, must meet items 1, 2, 3,
4, 5, 11, 13 and 15 below. Items 6 to 9 and 14 stay below the bar: they remain weaknesses
documented on this page. The `standard` flavour also applies part of item 12 (debugfs not
mounted) and keeps the stock lock screen, the setup wizard and the screen timeout.

"Tooling" means the Android build or `tools/release/assemble.py` enforces the item, checked by
host tests. **No item has been verified on a phone, and no `standard` image or release has been
made yet.**

| # | Requirement | State |
|---|---|---|
| 1 | Signed with the builder's own release keys, kept outside the repository; or with the public AOSP test keys, in a release that says so | Required, in one of the two forms. Own keys are the default. Tooling: the build refuses a `standard` image without a key folder, with the AOSP test keys or with two equal certificates; `assemble.py` refuses a test-key platform signer, `ro.build.tags=test-keys`, and a build record without own keys or with an app signed from the AOSP test folder. Apps whose source folder carries its own certificate are listed, not refused. Test keys, by the maintainer's decision of 2026-12-10 ([Build and signing](#build-and-signing)): only with `BB2DROID_TEST_KEYS=1` for the build and `--test-keys` for `assemble.py`, which then requires the opposite of the above, so that the release is what its name says: the AOSP test platform certificate, `ro.build.tags=test-keys`, a build record of the build's default keys, a release id ending in `-testkeys`, a folder name containing `test-keys`, and `signing=aosp-test-keys` in `release-info.txt`. Such a release does not have the property the own-keys form gives: its signature can be made by anyone. The other items of the bar are unchanged for it |
| 2 | No USB root shell: `default.json`, verified on a phone | Required. Image: a `standard` image never starts the shell. Tooling: `assemble.py` refuses `androidboot.q20.usb=` on the command line. `default.json` has never been booted |
| 3 | Non-debug ramdisk by default; adb requires host authorisation | Required. The ramdisk tool makes the plain ramdisk by default; `assemble.py` makes the plain one for `standard` and refuses a debug ramdisk. adb as in stock LineageOS `userdebug`. Never booted with it |
| 4 | A kernel configuration without `/dev/mem`, without the built-in shell and without input logging | Required. `q20_android_defconfig`; `assemble.py` checks the kernel's configuration. Never booted |
| 5 | No key or touch events in the kernel log; logcat not copied to the kernel log | Required. The release kernel has no input event log and restricts the kernel log; a `standard` image never starts the logcat copy; `assemble.py` refuses `androidboot.q20.logkmsg=1` and the `debug` words of `q20_touch=`/`q20_tpad=`. `default.json` and `default-emmc.json` carry `androidboot.q20.logkmsg=0`; a host test checks that neither has a word of this item |
| 6 | A property context for `persist.q20.key.*`; the key helper in its own SELinux domain | Documented weakness. Default label; `su` domain. The 12L tree copy has upstream's policy for it (type `q20_keys_prop`, domain `q20_keys`), not run on a phone and not in the Android 11 images |
| 7 | The key-mapping app without the system user id | Documented weakness. Runs as system |
| 8 | SELinux enforcing | Documented weakness. Permissive; a policy is written but has not run on a phone ("Moving to enforcing") |
| 9 | A `user` build | Documented weakness. `userdebug` only |
| 10 | A stated position on unencrypted user data: an encryption option, or a prominent warning | Unencrypted, documented here. Upstream's encryption option is in the 12L tree copy only, untested ([data-encryption.md](data-encryption.md)); the Android 11 images of this fork do not have it, because their `data-grow` step fills the partition the footer would need. Whether the installer must state it is open |
| 11 | The kernel's watchdogs armed and petted by the kernel for the whole run, with no uptime limit, so that a kernel that stops returns the phone to BB10 | Required. Tooling: `assemble.py` requires `q20_wdt=takeover`, `q20_wdt_max=0`, `q20_tz=pet` and `q20_tft=pet` on the command line, each exactly once and with no other word of that name (`required_command_line` of `flavours.json`); `default.json` and `default-emmc.json` have them. What it gives: BB10 again within about a minute after a panic, an oops, a soft lockup or a kernel whose timers or work items stop ([above](#the-two-boot-configurations-and-the-usb-port)). **What it does not give: a hung Android with a live kernel is reset by nothing; hold the power key for about 15 seconds.** Until 2026-12-11 this item asked for a finite `q20_wdt_max`. That word is a maximum uptime (240 s when it is absent): a finite value resets a healthy phone and catches a hang only by that scheduled reset. A deadline that Android has to renew is on the fork's roadmap ([FORK.md](../FORK.md)) |
| 12 | Root-only modes and input limits on the `/proc/q20_*` control files; debugfs not mounted | debugfs: a `standard` image does not mount it. The `/proc/q20_*` modes are a documented weakness |
| 13 | Tool hashes pinned by the release, checked by the installer | Required. `release.json` lists every file of a release with its SHA-256, and the installer checks them |
| 14 | The app package not world-writable during installation, or the window closed | Documented weakness. Mode `0666` |
| 15 | The hardware test app an ordinary app that logs nothing ([above](#the-hardware-test-app)); the Wi-Fi debug settings absent from the standard image | Required. The app is in every image, built from source and signed with the image's default key; `android/hosttest` checks that its manifest has no shared user id, no `INTERNET` and only the launcher activity exported, that its module names no certificate or privilege, and that its source has no logging, file, process or network calls. The build record's device tree state covers its source, so `assemble.py` takes a `standard` image only with the repository's app. The device tree sets no Wi-Fi debug options; that the kernel's Wi-Fi driver is a debug build ([status.md](status.md)) is not covered here |

Items 8 and 9 depend on each other and on item 6, and are the largest pieces of work. Also
stated on [status.md](status.md) and not part of the bar: no verified boot, software key storage,
the age of the kernel and the GPU driver, and the rooted BB10 side.

## Reporting a vulnerability

Do not open a public issue for a security problem. Follow [SECURITY.md](../SECURITY.md), which
points to GitHub's private vulnerability reporting for this repository.

The weaknesses listed on this page are known and do not need a private report. Improvements to
them are welcome as ordinary issues and pull requests.
