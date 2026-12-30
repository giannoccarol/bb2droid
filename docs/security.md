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
| Image signing | `dev`: public AOSP test keys, or the builder's own (a `dev` image signed with keys made by `android/build/make-keys.py` booted on upstream's phone, 2026-12-19). `standard`: the builder's own keys by default; the public AOSP test keys when the release is built and assembled as a test-keys release and says so in its name ([item 1 of the minimum bar](#minimum-bar-for-a-standard-image)). No `standard` image has been built yet |
| SELinux | Permissive with `default.json`, `development.json` and the fork's eMMC pair; neverallow checks ignored at build time. Upstream's device policy is in the 12L tree copy only; the Android 11 images keep the few labels they had. In the 12L tree: enforcing from boot with `hardened.json`, seen on upstream's phone (2026-12-18, [the hardened configuration](#the-hardened-configuration)), and no domain of the vendor policy is permissive by declaration any more (upstream's phone has booted in that form, 2026-12-19). Not run on this fork's phone |
| Verified boot | None. Boot state reported as `orange` |
| User data | Unencrypted ext4 on a removable card unless the user starts encryption. Upstream's optional encryption (Android's full-disk encryption) is in the 12L tree copy only and has not been tried on this fork's phone. It has worked on upstream's phone, once (2026-12-19, [data-encryption.md](data-encryption.md)); that phone has started from the encrypted data since, and three times its password prompt said "Decryption unsuccessful" after the right password, with the data intact |
| Key storage, lock-screen credential check | Software only, no hardware backing |
| adb | Unauthenticated with the debug ramdisk of the `dev` flavour, and in upstream's 12L tree, with `development.json`, it is offered beside the USB root shell and runs as root. The plain ramdisk, the default, keeps stock adb authorisation: seen on upstream's phone with the hardened configuration (a computer whose key was already accepted gets the user shell, `adb root` is refused by the system setting; the dialog for a new computer was accepted on that phone on 2026-12-19); not verified on this fork's phone |
| USB root shell | Only a `dev` image opens it, with `development.json`. The test kernel opens one when no ramdisk is passed |
| Kernel | Linux 3.4.113 with 2014-era GPU, ION and Wi-Fi drivers. `/dev/mem` in the test configuration; none in the test configuration built with the fragment `hardened.config` (seen on one phone); the release configuration has none (not booted on a phone yet) |
| Bluetooth | In every image by default, off until the user turns it on; once on, a remote attack surface ([Wi-Fi and Bluetooth](#wi-fi-and-bluetooth)) |
| BB10 side | Stays rooted; any BB10 app can become root |

Every boot of a phone so far used a `dev` image and the test kernel, and all but those of
[the hardened configuration](#the-hardened-configuration) used the debug ramdisk and the command
line of `development.json`. The hardened configuration, a `dev` image with the doors of this
table closed that can be closed without losing hardware, has booted on one phone as it is in
the repository (2026-12-18), plain ramdisk included, and again after a first installation
(2026-12-19), then with a kernel without the built-in ramdisk, no permissive domain and images
signed with the builder's own keys. On 2026-12-20 that phone had it in the form meant for daily
use, with the user data encrypted and USB debugging off. What this page says about the `standard`
flavour and the release kernel is read from the source and checked by host tests only.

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
  `ro.build.tags=test-keys`, `release-info.txt` says `signing=aosp-test-keys` and the names
  of the folder and of the zip contain `test-keys`. Up to 0.3.13 the version ended in `-testkeys` as well. Everything else of `standard`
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

- `default.json` and `development.json` pass `androidboot.selinux=permissive`. Nothing is
  enforced, and the SELinux labels mentioned below restrict nothing. `hardened.json` leaves the
  word out, so a phone booted with it enforces from the first process.
- **One thing the policy decides although the phone is permissive: which properties an app may set** (fork, Android 11
  images since 0.3.9, `android/patches/system_core-q20-app-properties.patch`). init asks SELinux about every property, and
  in permissive mode the answer is always yes. **Up to 0.3.8 any installed app could therefore set any property**, and one of
  them, `wrap.<process>`, makes the zygote run a command as the user of that process: a way from an ordinary app to the system
  user. On a phone with the images of 0.3.8 a program with an app's user ID and SELinux domain could set such a property
  (2026-12-25); the rest is read in the source. For the user IDs of apps init now asks the policy itself. The one app of the
  images that sets a property with such a user ID is SystemUI ("Restart to BB10"); that property has a type of its own.
- **One phone has booted enforcing** (2026-12-18). The first such boot used the hardened
  kernel, the plain ramdisk and `hardened.json` with `androidboot.q20.usb=acm` added. It reached
  the launcher and Wi-Fi worked. Two things did not, from one cause: init reads `/vendor/build.prop` with the rights of
  `vendor_init` and, enforcing, dropped the lines whose type that domain may not set.
  `vendor.rild.libpath` was one, so the radio daemon had no library, no SIM and no network; the
  camera's two queue sizes were two more, so the camera saved no picture. Setting the three by
  hand as root and restarting the two services brought the mobile network and the camera back.
  **Changed since, and seen on the same phone in a second boot** with `hardened.json` as it is
  in the repository (the mobile network registered with data, the camera saved a picture, and
  the only denials logged were Google Play services reading the adb properties, one app reading
  `/proc/version` and the test shell's own probes; no helper domain logged one):
  - `vendor_init` may set the two types (`vendor_rild_libpath_prop`, `q20_camera_prop`).
  - `ro.kernel.ebpf.supported` and `audio.offload.disable`, names without a type of their own
    that system processes read (bpfloader and netd; the audio policy manager), moved from
    `vendor.prop` to `system.prop`. The first was already there as well, so eBPF stayed off in
    that boot; the second was dropped, which changes nothing while no audio HAL offers an
    offload output.
  - A host test now checks every property the device tree puts into `/vendor/build.prop`
    against the types `vendor_init` may set (`android/hosttest/test_android.py`,
    `VendorProperties`), and the same check against the built policy found no other.
  - One refusal of this kind remains and is stock behaviour: the build writes
    `persist.sys.usb.config=none` into the property file of every partition
    (`build/make/tools/post_process_props.py`), and init refuses the copies outside `/system`.
    The value comes from `/system/build.prop`.
  - `surfaceflinger`, the graphics allocator HAL and the boot animation looked into
    `/data/local/tmp` (the Adreno libraries' search for debugging files). Refused as before, and
    no longer logged.
  - `q20_firmware`, `q20_settings` and `q20_keys` ran in that boot without a line in the audit
    log and are **no longer permissive**; the second boot logged none either. Parts of them that neither boot reached are covered by
    rules written from the scripts only: the first boot's new Wi-Fi address, an image that
    carries its own firmware copies, switching the setup wizard off, what a press of a special
    key does, and the stop service of the key helper. A rule missing there now refuses.
- A second run-time trial (2026-12-18, `setenforce 1` in a running `dev` image): Wi-Fi, mobile
  data, the camera, Bluetooth and Settings worked while the phone enforced. The denials of that
  day, and what was done about each (**none of these rules has run on a phone**):
  - The camera HAL read `ro.camera.req.fmq.size` and `ro.camera.res.fmq.size`, names without a
    context, after not finding their vendor names. `camera.prop` now sets the vendor names
    (`ro.vendor.camera.req.fmq.size`, `…res…`, at AOSP's default of 1 MiB), and they and the HAL's
    tuning properties `persist.vendor.camera.q20.*` have a type of their own that only the HAL
    reads (`q20_camera_prop`); the HAL no longer reads `vendor_default_prop`.
  - `cameraserver` and the camera app read `persist.vendor.camera.privapp.list`, which
    LineageOS' camera code asks for at every open. It gets LineageOS' type for such lists
    (`vendor_persist_camera_prop`), and `cameraserver` may read it.
  - `system_server` read `/proc/last_kmsg` (AOSP's boot receiver, which copies the previous
    kernel log into the drop box). Not allowed, and no longer logged: nothing here needs the
    copy, and the drop box would hand a kernel log to every app with `READ_LOGS`.
  - The media provider listed the recovery folder of `/data/cache`. Not allowed, as in AOSP,
    and no longer logged; the phone has no recovery.
  - The root shell's `mount` and `df` asked the firmware folder's file system for its numbers.
    `su` is refused nothing; the line is kept out of the log (`dev` images only).
  - Still logged, on purpose: Google Play services reading the adb properties (`adbd_prop`,
    `system_adbd_prop`: the types are private to the platform policy, which the vendor policy
    of the device tree cannot name; the refusal is what a stock phone gives), and `zygote`
    writing to a folder of type `system_file`, whose name the log of that day does not hold.
- A device policy exists (`devices/classic/android/device/sepolicy/`). It is written from the
  denial log of one phone (permissive, five hours after boot, the first minutes of the log
  already gone) and from the sources. **One phone has booted with it, permissive**
  (2026-12-13), and was switched to enforcing at run time for a few minutes (`setenforce 1`
  in the serial root shell, step 3 below): the system services stayed up, Settings opened,
  the screen went off and on, the sensors were listed. Wi-Fi did not come up, and commands
  typed into the serial shell could not reach `system_server`. **The rules written after
  that trial** were in the policy that enforced from boot on one phone (2026-12-18 and
  2026-12-19, [the hardened configuration](#the-hardened-configuration)), where Wi-Fi worked;
  which of the others those boots used is not written down: the Wi-Fi HAL reading the per-phone calibration file
  (new type `q20_wifi_nvram_file`), services writing to the serial port (`dev` only), labels
  for the partition size file, the input devices' name files, `/proc/last_kmsg` and the
  mass-storage gadget's file, a readable type for `ro.bluetooth.library_name`, and the new
  name of the serial shell service.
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
- **None of these domains is permissive any more.** `q20_firmware`, `q20_settings` and
  `q20_keys` lost their `permissive` line after the boot that enforced. `q20_data`,
  `q20_wdt_guard` and `q20_marker` lost theirs later. **One phone has booted with the policy in
  that form** (2026-12-19: to the launcher, enforcing from boot, the user data on the card).
  What is known of each of the three:
  - `q20_data` ran in the boot that enforced without a line in the log, on a card that mounted.
    Its fallback of `/data` to RAM was rewritten so that init mounts (below); that path has
    never run in this form.
  - `q20_wdt_guard` read the kernel command line in that boot and stopped, because the boot
    configurations set no deadline (`q20_wdt_max=0`). Its wait and its reboot request have
    rules written from the script only. A rule missing there means no clean reboot before the
    watchdog bites, on a phone booted with a deadline above 600 seconds.
  - `q20_marker` wrote the success marker on a phone whose whole policy was permissive
    (2026-12-18) without a line in the log, and has not run on a phone that enforced. A rule
    missing there means no marker: the boot chooser counts the start as unconfirmed and stops
    starting Android by itself after `max_fails` of them.
- What stays a weakening under this policy, by design of the helpers:
  - `q20_settings` and `q20_keys` are root processes that `system_server` obeys because their
    user id is root (settings, package state, key injection, starting activities).
  - `q20_firmware` may read the whole card (`root_block_device`), not only the firmware area.
    It also makes and replaces the marker key's file in `/data` (it copies the key from the
    firmware area; see [What the boot chooser adds](#what-the-boot-chooser-adds)).
  - When the card did not mount, `q20_data` sets `ro.crypto.state` and asks init for a tmpfs
    over `/data`: it names the place in `vendor.q20.data_ram`, a property of a type only it may
    set, and init's next command mounts there. The helper itself has no mount right and no
    `sys_admin` any more (AOSP forbids such a mount to all but a few domains). What stays is
    that init mounts a tmpfs on the place a vendor domain names. Not run on a phone.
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
   step 2. All of them are removed in the tree; the last three (`q20_data`, `q20_wdt_guard`,
   `q20_marker`) lost theirs last, and one phone has booted with the policy in that form
   (2026-12-19). For `q20_data` the tmpfs fallback
   moved into `init.classic.rc` first, because a script that mounts on `/data` needs `sys_admin`
   and mount rights no helper should keep:
   - `q20-boot.sh data-check` no longer mounts. When the card is not on `/data` and nothing
     speaks for an encrypted partition, it sets `vendor.q20.data_ram=/data` (type
     `q20_data_mount_prop`, which only `q20_data` may set).
   - The command after it in the same `late-fs` action is init's
     `mount tmpfs tmpfs ${vendor.q20.data_ram:-/dev/q20-data-idle} …`, with the options of the
     tmpfs of `androidboot.q20.data=ram`. On a good boot the property is unset, the tmpfs goes
     to an empty folder in `/dev` and the `umount` after it takes it away again. (A property
     trigger would run after `post-fs-data` had already filled `/data`.)
   - The new root of `/data` gets its label from `restorecon /data` in init.rc's
     `post-fs-data`, as with `data=ram`.
   - The second place that calls the check (after vold has mounted a decrypted `/data`) has no
     mount command: `ro.crypto.state` is `encrypted` there, and with that value the check never
     asks for the fallback.

   Still to do: a boot of a phone through the fallback, which is the path that keeps a phone
   with a damaged card usable, and a good boot that shows the idle mount leaves nothing behind
   (`grep q20-data-idle /proc/mounts` empty, `getprop vendor.q20.data_ram` empty).
5. **Enforce from boot**, first with the `dev` flavour: make a boot bundle from a copy of
   `devices/classic/boot/development.json` without `androidboot.selinux=permissive` and keep
   the previous bundle. (`devices/classic/boot/hardened.json` is that file with the USB root
   shell taken out as well; for a first try keep the shell, as
   [`devices/classic/boot/README.md`](../devices/classic/boot/README.md) says.) A `userdebug` image enforces when the word is absent. If Android does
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
  ramdisk adds none of this. One phone has booted with the plain ramdisk, in
  [the hardened configuration](#the-hardened-configuration); every other boot used the debug
  ramdisk.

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

### The hardened configuration

For a phone in daily use that needs what only the `dev` flavour drives (sound, camera, mobile
network, charging). It is a `dev` image, made the same way, with three pieces changed. **One phone has booted
it** (2026-12-18) from a release of exactly these pieces, `hardened.json` as it is in the
repository and the kernel with the whole fragment, `CONFIG_STRICT_MEMORY_RWX` included. Seen:

- It boots to the launcher with SELinux enforcing from boot.
- The USB port follows Android's own rules. adb reached a computer as the user shell; that
  computer's key had been put on the phone and USB debugging switched on beforehand, so the
  dialog that asks about a new computer was not exercised. `adb root` is refused by the system
  setting. There is no serial port, and no `su` to run from the shell.
- From that shell `dmesg` is refused, `/proc/last_kmsg` and `/sys/kernel/debug` are closed,
  and `/dev/mem` does not exist.
- The mobile network registered with the SIM read and data connected, Wi-Fi carried traffic,
  the camera saved a picture, Bluetooth switched on. (Bluetooth and the sensors were also seen
  on an earlier boot of the same day that kept a root shell on the cable.)

On 2026-12-19 one phone was installed from nothing, through the installer's window, with a
release of these pieces as they are now: a kernel without the built-in ramdisk, no permissive
domain in the device policy, and images signed with keys made by `android/build/make-keys.py`.
Seen then:

- Android booted to the launcher with SELinux enforcing and the user data on the card.
- The dialog that asks about a new computer's adb key was accepted on the phone.
- Mobile data connected by itself on LTE on the freshly installed phone.
- The built-in browser showed a page (WebView under the enforcing policy).
- A call was made (`q20_modem_allow=wms,voice` in `hardened.json`).
- One start of Android stayed at the boot logo: the helper that prepares the `fstab` for
  `/data` did not return, and the kernel did not panic. The next start of the same image
  booted. The cause is not known.

On 2026-12-20 that phone had the configuration in the form meant for daily use: SELinux
enforcing, the user data encrypted ([User data](#user-data)), USB debugging and the developer
options switched off in Settings, and on the BB10 side `/var/addons` locked with
`tools/hardening` (`lock-addons`, applied earlier), with BB10's SSH server taking keys only and
listening on the USB network address only. Seen in that form:

- The notification LED (`q20_led=on` is in `hardened.json`): blue while the camera is in use,
  dark when it closes, and the hardware test app's red, green, blue and white, set with its
  privileged permission. The magenta light for the microphone was not seen.
- The start-up password prompt showed "Decryption unsuccessful" after the right password three
  times in all (once on 2026-12-19, twice on 2026-12-20); a restart and the same password
  opened the data each time ([data-encryption.md](data-encryption.md)).
- With `androidboot.q20.logkmsg=1` added to the command line (a `dev` image), the diagnostic
  log copy put `Cryptfs` lines into the kernel log under the enforcing policy. That word is one of the
  doors this configuration closes; it is for finding a fault and comes out again afterwards.

**Not exercised on a phone** with it: the special keys and the trackpad by hand (the key helper
under the enforcing policy), sound by ear, the success marker for the boot chooser (the
first boot after an installation makes no attempt), MTP to a
computer (`mtp` and `mtp,adb` are set up by `init.classic.usb.rc`; PTP, MIDI and USB tethering
have no rule), and the fragment without `CONFIG_STRICT_MEMORY_RWX`.

| Piece | What it closes |
|---|---|
| Boot configuration `devices/classic/boot/hardened.json` | `development.json` without `androidboot.q20.usb=acm` (no root shell and no root adb on the USB port), without `androidboot.selinux=permissive` (SELinux enforces from boot), without `androidboot.q20.logkmsg=1` and `ignore_loglevel` (no logcat lines in the kernel log and the RAM console), and with `q20init.usb=off` (the built-in `/init` of a test kernel made without the fragment opens no shell when it runs) |
| Plain ramdisk (`tools/release/assemble.py --flavour dev --ramdisk-mode plain`) | The debug ramdisk's properties: adb asks for each computer's key (`ro.adb.secure=1`), adb is not switched on by the image, and a core service that keeps crashing during boot restarts the phone instead of being left dead |
| Kernel fragment `kernel/msm8960/hardened.config` on the test configuration | `/dev/mem`; the input event log (key presses, touch positions) in the kernel log, the RAM console and `/proc/q20_input_trace`; the kernel log for unprivileged readers; the single writable and executable mapping of kernel memory (`CONFIG_STRICT_MEMORY_RWX`); data symbols in `/proc/kallsyms`; SysRq; the built-in test ramdisk with busybox and its root shell on the USB serial port (a kernel without it booted on one phone, 2026-12-19). Adds SYN cookies |

Every image built from this tree, of either flavour and with any boot configuration, also gets
these from `init.classic.rc` (read back on a phone, 2026-12-18, all but `protected_hardlinks`,
which was not read): `kernel.dmesg_restrict=1`,
`fs.suid_dumpable=0`, `fs.protected_symlinks=1`, `fs.protected_hardlinks=1`,
`net.ipv4.tcp_syncookies=1` (only a kernel with the fragment has that file, and only the 12L tree has the line), and debugfs,
in a `dev` image, reachable by root alone (12L tree). With `dmesg_restrict`, `adb shell dmesg` needs root.
**The fork's Android 11 images have the first four only since 0.3.9**: until then that tree lacked the lines, and
`protected_symlinks` and `protected_hardlinks` were 0 on the phone (2026-12-25).

What it leaves open:

- **It is a `userdebug` build, signed with the public AOSP test keys unless the builder gives
  it keys of their own** (the release installed on 2026-12-19 had keys made by
  `android/build/make-keys.py`). `ro.debuggable=1`: every
  app is debuggable over an authorised adb connection, "Rooted debugging" in the developer
  options gives `adb root`, and the policy has the `su` domain. With the test keys anyone can sign an update of a
  system app.
- The helper domains of this project no longer have `permissive` lines, and one phone has
  booted that way (2026-12-19). In the boot of 2026-12-18 the last three to lose them
  (`q20_data`, `q20_wdt_guard`, `q20_marker`; see [SELinux](#selinux)) were still permissive.
  The neverallow checks are still ignored at build time.
- The phone that booted this configuration on 2026-12-18 ran a kernel that still had the test
  ramdisk built in. Since then the fragment empties `CONFIG_INITRAMFS_SOURCE` (kernel patch
  0153 lets the drivers be built without it): no busybox and no `/init` with a shell are in
  the kernel, whatever the command line says. **One phone has booted a kernel built that
  way** (2026-12-19). With it, a boot bundle without a ramdisk is refused when it is made, and a ramdisk
  the kernel cannot unpack ends in a kernel panic. `CONFIG_SECURITY_SELINUX_DEVELOP` stays
  on, so root in a permissive or unconfined domain can switch enforcement off.
- `q20_wdt_max=0` stays: a hung Android whose kernel still runs is not reset.
- No verified boot, `/data` unencrypted on the card, software-only key storage, the old kernel
  and GPU driver, `/dev/kgsl-3d0` open to every process, the `/proc/q20_*` control files, the
  rooted BB10 side: all as described on the rest of this page. Whoever holds the phone can
  boot BB10 and read or change the card.
- The clock tuner and key-mapping helpers, the hardware test app and the debugfs mount of the
  `dev` flavour are in the image.

What it costs: no serial console and no unauthenticated adb when something fails (a boot that
fails is diagnosed from the RAM console, read under BB10, which then holds the kernel's lines
only); the diagnostic scripts that read registers through `/dev/mem` do not work with this
kernel.

### User data

- `/data` is plain ext4 on partition 4 of the microSD card unless the user starts encryption.
  Whoever holds the card can read everything on a plain one. The 3.4 kernel has no file-based
  encryption.
- Full-disk encryption is an option (`encryptable=footer` in the `fstab`, started from
  Settings → Security → Encrypt phone; never forced). **Seen on one phone, once (2026-12-19)**:
  a nearly empty `/data` was encrypted with a screen-lock password set, and the phone has
  started from it since (`/data` on `dm-0`, `ro.crypto.state=encrypted`,
  `ro.crypto.type=block`), asking for the password at each start; the success marker for the
  boot chooser kept working. Starting the encryption restarts the phone, which ends in BB10 as
  every restart does; Android has to be started again, and that start encrypts the partition.
  Not seen: the default password, a `/data` with much data, a failure during the pass, any
  recovery. Without hardware-backed
  keys it protects only a card that was taken out or a phone that is off, and only as far as a
  password asked for at start-up is strong; with Android's default password the key material is
  on the card. In AOSP the start-up prompt starts a factory reset after 30 wrong passwords;
  what that does on this phone has not been tried. An installation made before the option
  existed keeps an `fstab` without the flag
  until its file system is shrunk by hand. [data-encryption.md](data-encryption.md).
- The card's first partition is writable from BB10 apps and from Android.
- KeyMint and Gatekeeper are the AOSP software implementations. Keys and the lock-screen
  credential verifier are not protected by hardware.
- In `dev` images the lock screen is off after a fresh installation
  (`ro.lockscreen.disable.default`); the user can choose Swipe, PIN, password or pattern in
  Settings. `standard` images keep the stock lock screen (not verified on a phone). See
  [hardware/lock-screen.md](hardware/lock-screen.md).

### The updater app and its root helper (fork, Android 11)

- The app `Q20Updater` (`devices/classic/android-11/device/update/app`) is signed with the platform key and runs as the
  **system user**, for two things: a folder that no other app can write to (`/data/q20-update/app`, 0700 system), and the
  restart. It has one exported activity, which ignores what the intent carries. It opens connections to GitHub
  only (`api.github.com` for the list of this repository's releases, and the address of the zip that list gives): when the user
  taps "Check for updates" or "Download", when the app is opened while a release it told of is not installed, and once a day by
  itself (`LookJob`, the list only) unless the switch in the app is off. Nothing about the phone or its user is sent, but GitHub
  sees the address the phone connects from, as with every connection.
- Setting `sys.q20.update` starts `/vendor/bin/q20-update` as **root in the domain `su`**. An ordinary app cannot set it
  (since 0.3.9; before, any app could, see [SELinux](#selinux)), and without a request file in the system user's folder the
  program ends. Whoever is the system user can leave a request, and a package that nobody checked is then installed. Its input is the
  request (one line of at most 200 bytes) and a zip from the network, read by a small reader of its own (`zip.cpp`: one
  top folder, stored or deflated, sizes checked against the central directory). It writes only inside `/data/q20-update`,
  the plan's sectors of `marker.img` and, through `q20-boot.sh`, the request in its sector 2.
- **It moves a boundary.** Up to 0.3.6, root on Android ended at the kernel's write fence: Android's user data and
  the marker file. An update replaces the boot chooser and its tools, which run as root in BB10, and it brings the
  script that puts it in place. So whoever has root on Android can now also run code as root in BB10. The marker's token does not prevent
  that, because root on Android can read the marker key. The images are `userdebug`, and "Rooted debugging" gives
  `adb root` to a computer the user has allowed. What would close it is a signature that BB10 checks, made with a key
  that is not on the phone; there is none yet.
- A release is accepted when its platform certificate is the running system's. With the public AOSP test keys that says nothing
  about who made it: the origin of a zip you choose yourself is up to you.

### The key-mapping app and its root helper

- The app `Q20Keys` (`devices/classic/android/device/keysapp`) is signed with the platform key
  and runs as the **system user** (`android.uid.system`), so that it can set the properties
  `persist.q20.key.*` and, for the trackpad's mode and sensitivity, `persist.q20.trackpad.*`.
- Changing any of those properties starts `/vendor/bin/q20-keys.sh`, an init service that runs as
  **root in the domain `q20_keys`** (until now `su`; see "SELinux"). A resident instance of the same script reads key events
  and acts on them: it sends key codes, starts the launcher activity of a named package, closes
  the focused task, or toggles the ringer mode.
- `persist.q20.key.*` has a property type of its own (`q20_keys_prop`), which only the domain
  of system-UID apps (`system_app`, the key-settings app among them) and init may set and the
  helper reads. **With SELinux permissive that restricts nothing**: any process allowed to set
  properties can write them (in the fork's Android 11 images since 0.3.9 no ordinary app can, see [SELinux](#selinux)). The
  helper validates each value against a fixed list (16 action
  words, a key code, or `app:` plus a package name), which limits the result to "send a key" or
  "open an installed app".
- The app's process is **persistent** since the LED for the camera and the microphone was added:
  the system starts it at boot (before the first unlock too) and keeps it running, so a process
  of the system user is resident where before it ran only while its screen was open. What it does
  there: it is told by the app-ops service when any app's use of the camera or the microphone
  starts and ends (`WATCH_APPOPS`) and sets one light of the lights HAL through
  `LightsManager` (`CONTROL_DEVICE_LIGHTS`); both are signature permissions, which a system-user
  app has in any case. It keeps the user id and package name of each running use in memory, to
  know when the last one ends, and neither logs nor stores them. It gained no exported component
  and opens no file of the LED. Its two switches are properties of the type `q20_keys_prop`
  (`persist.q20.led.*`), read only by the app.
- The trackpad settings go the same way. `persist.q20.trackpad.*` has the same property type,
  `q20_keys_prop`, with the same writers and readers. Changing one of the four properties
  starts the helper once (`q20-keys.sh trackpad`, service `q20-trackpad-apply`, root in
  `q20_keys`), which writes one word or number to each of
  `/sys/devices/platform/q20-trackpad/{mode,threshold,flick,guard_ms}`. Those four files have
  a type of their own, `q20_sysfs_trackpad`, and the one new rule lets `q20_keys` read and
  write files of that type; the other files of that folder keep the type `sysfs`. The helper
  takes `keys` or `pointer` for the mode and numbers inside fixed ranges for the rest, and
  uses the default for anything else. What a wrong value can do is limited to how the trackpad
  behaves. Seen on a phone on 2026-12-18: the values were applied at boot and on a change of
  the mode property, with no SELinux denial logged for it.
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
(`/system/system_ext/priv-app/Q20HwTest`, launcher entry "Q20 Hardware Test"), built from
[`tools/hwtest-app`](../tools/hwtest-app/README.md) by the Android build. What it can do, read
from its manifest and source:

- Its own user id, no `sharedUserId`, not platform-signed. The build signs it with its default
  key (`releasekey` of the key folder; the AOSP test key in a `dev` build without one), which it
  shares with every other app that names no certificate.
- **It is a privileged app, for one permission. This weakens the isolation the app had as an
  ordinary app.** The maintainer wanted its LED test to switch the LED on and off directly.
  Android 12L hands an app a light only through `LightsManager`, behind
  `android.permission.CONTROL_DEVICE_LIGHTS` (`signature|privileged`). The app is therefore
  installed in `system_ext/priv-app`, and its allow-list
  (`privapp-permissions-org.bb2droid.hwtest.xml`, installed beside it) names that permission
  alone. LineageOS enforces the list (`ro.control_privapp_permissions=enforce`), so the
  privileged place gives the app no other `signature|privileged` permission; a signature-only
  permission it cannot get at all. It is in `system_ext` because a privileged app of the vendor
  image gets only permissions marked `vendorPrivileged`, which this one is not. What the
  permission is worth on this phone:
  - **Can:** set the one light the lights service offers to apps, the LED's camera and
    microphone light of the lights HAL, to any colour, steadily, for as long as a process of
    the app runs and holds a `LightsSession`; and read that light's present colour. The HAL
    shows this light in place of the notification, attention and battery lights, so the app
    can cover those while it holds a colour, and it can show the indicator's colours (blue,
    magenta, white) when no camera or microphone is in use. The source does it only while the
    LED screen is in front, and closes its `LightsSession` on leaving the screen or the
    foreground; the system ends it when the process dies.
  - **Cannot:** set the screen or keyboard backlight or the notification, attention and battery
    lights themselves (the lights service refuses a request for a light of the system's own
    types), blink, or open a kernel file of the LED.
  - **The camera and microphone light:** the app cannot take it away from a use in progress.
    Of two `LightsSession`s that ask for one light the lights service serves the one opened
    first, and the Q20 keys app opens its own when its process starts with the phone. The
    exception:
    should that process be started again while the test screen holds a colour, the test's
    colour stays until the screen is left. Reading the light tells the app that some app uses
    the camera or the microphone, not which; Android tells any app as much (recording and
    camera-availability callbacks).
  - **Besides the permission:** a privileged app runs in the SELinux domain `priv_app`, which
    the platform policy allows more than `untrusted_app` (not listed here; the app's source
    uses none of it, and with SELinux permissive the domain restricts nothing). An update of
    the package, which Android installs only with the same signature, keeps the permission.
    In a `dev` image without a key folder that signature is the public AOSP test key, so
    whoever can install an APK there can give an app of their own this permission; such an
    image has the platform key public as well, which gives away far more.
- Other permissions: `VIBRATE`, `HIGH_SAMPLING_RATE_SENSORS`, `ACCESS_NETWORK_STATE`,
  `ACCESS_WIFI_STATE`, and `RECORD_AUDIO`, a runtime permission it asks for on its audio screen.
  No `INTERNET`, location, storage or Bluetooth permission.
- One exported component, the launcher activity, which reads nothing from the intent that starts
  it. No service, provider or manifest receiver. For its blink test the LED screen posts one
  silent notification (no action behind it) to make the system light the notification LED, and
  takes it back on leaving; an app of API level 32 needs no permission for that.
- It reads the input events of its own window, the sensors, battery, Wi-Fi and Bluetooth state,
  build properties and world-readable `sysfs` files (thermal zones, backlight, CPU clocks). It does
  not read the serial number, MAC, Bluetooth or IP address, or the Wi-Fi network name. No root, no
  shell commands, no writes to settings or files; the LED, as above, is the one thing of the
  system it changes.
- It logs nothing and writes no file. Keys, touch positions and the text of its keyboard test
  field are only drawn on the screen; that field keeps no saved state and is excluded from
  autofill and content capture. The five-second microphone test stays in memory.

`android/hosttest` checks the manifest, the module definition, that the allow-list names the one
permission and is installed in the app's partition, that the manifest asks for nothing else the
list would have to name, that the LED screen closes its `LightsSession` on leaving, and the
absence of logging, file, process and network calls in the source. What remains: a privileged app with the
LED permission in every image, `standard` included; an extra launcher entry and exported
activity in every image; like any app, its last screen may appear in the recent-apps thumbnail
the system keeps; a granted microphone permission stays until revoked. The app cannot be
uninstalled, only disabled in Settings. Not verified on a phone with the app built this way:
neither that the permission is granted, nor which of the two requests the LED shows.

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
- **Up to 0.3.8 every key of the keyboard also went to a shell**, with the screen locked as well. In debuggable builds
  Android's init starts a shell on `/dev/console`, as the user `shell`; the kernel had virtual terminals, and those are given
  what the keyboard types. A line that ended with Enter was run as a command, a password typed into an app included. Seen on
  a phone on 2026-12-25 with key events sent from a computer; upstream's kernel has the same configuration. Since kernel patch
  0210 there are no virtual terminals, so nothing hands the keys on, and the device's init stops the shell.
- `/dev/kgsl-3d0` is mode `0666`; `/dev/ion` is `0664`. Per-process GPU page tables are switched
  on by the boot configurations (`kgsl.perprocess=1`).
- The display and GPU IOMMUs are switched off.
- debugfs is mounted in `dev` images, mode `0751` owned by root: a process that is not root can
  pass through the folder but not list it, and the SELinux labels and the files' own modes decide
  what it may open. With `0750` every WebView stayed white under enforcing: the WebView zygote
  could not open the trace marker again at a fork and aborted (seen on a phone). `standard` images
  do not mount debugfs.
- `/dev/kgsl-2d0` and `/dev/kgsl-2d1` were listed as open to everyone in `ueventd.classic.rc`.
  The nodes do not exist (no kernel of the series builds the 2D cores, `CONFIG_MSM_KGSL_2D` is
  off); the lines are gone.
- `vendor_init` may write the `proc_security` files (`kptr_restrict`, `dmesg_restrict`,
  `mmap_min_addr`, …): the price of setting `dmesg_restrict` and the link protections from the
  device's rc file. An rc file of the vendor image could lower them as well as raise them.
- `kernel/msm8960/hardened.config` closes `/dev/mem`, the input log and the open kernel log in
  the test configuration ([the hardened configuration](#the-hardened-configuration)).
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
  (see "SELinux"). It ran on a phone that enforced (2026-12-18) without a refusal.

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

`tools/hardening` holds an optional, unsupported script that tightens one of these points; its
`lock-addons` step has been applied on the phone this project was developed on.

### What the boot chooser adds

- A root service at every boot (`/var/addons/bb2droid`), and a resident root process that waits
  for requests from the app.
- The loader, which can stop the operating system, and `physmem-read`, which reads physical
  memory, are registered as trusted at every boot while the boot chooser is enabled.
  `boot-chooser.sh disable` reduces the trust list to the script alone.
- The app is unprivileged and unsigned. It can only write requests to one PPS object that is
  writable by the app's group; the boot chooser checks every request against allow-lists. With
  `go_confirm=app`, the default, a real start is confirmed only on the app's own screen;
  `go_confirm=system` adds a system dialog that an app cannot imitate (one start of Android
  through that dialog has worked on a phone, 2026-12-20).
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
- **The marker key is also in the card's firmware area.** So that Android gets the key without a
  step by hand, the installer has the phone copy it from `state/marker.key` into the last slot
  of the firmware area (MiB 1 to 3 of the card, outside every partition), and Android copies it
  from there into its data at boot (`q20-boot.sh marker-key-import`, domain `q20_firmware`),
  also after its data was reset. The key does not pass through the computer and is in no
  record line or log of either side; the SHA-256 of the key's line is in the area's header.
  What this adds: the copy in the area is not inside any file system and is never encrypted,
  so whoever reads the card in another device can read the key, also when Android's user data
  is encrypted (without encryption the copy in `/data` is exposed in the same way). In Android,
  every domain that may read the whole card can read it (`q20_firmware`, and what AOSP gives
  `root_block_device`). BB10's apps reach the card through its first partition, which the area
  is outside of; that an unprivileged BB10 process cannot read the raw card has not been
  checked for this change. Who can write the area (the card in another device, or root in
  either system) can give Android another key; Android's markers then fail the boot chooser's
  check, which stops automatic start and does nothing else. What the key is good for stays
  as above: forging the two markers. It unlocks no data and gives no access to either system.
  `uninstall` overwrites the area, and the key with it, with zeros when the card is in the
  phone. Seen on one phone: the copy into the area and from there into Android's data
  (`vendor.q20.marker_key=placed`, under enforcing). The overwrite at `uninstall` has run in
  host tests only.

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
| 3 | Non-debug ramdisk by default; adb requires host authorisation | Required. The ramdisk tool makes the plain ramdisk by default; `assemble.py` makes the plain one for `standard` and refuses a debug ramdisk. adb as in stock LineageOS `userdebug`. The plain ramdisk has booted on one phone in a `dev` release (the hardened configuration), where adb asked for the computer's key; no `standard` image has booted with it |
| 4 | A kernel configuration without `/dev/mem`, without the built-in shell and without input logging | Required. `q20_android_defconfig`; `assemble.py` checks the kernel's configuration. Never booted |
| 5 | No key or touch events in the kernel log; logcat not copied to the kernel log | Required. The release kernel has no input event log and restricts the kernel log; a `standard` image never starts the logcat copy; `assemble.py` refuses `androidboot.q20.logkmsg=1` and the `debug` words of `q20_touch=`/`q20_tpad=`. `default.json` and `default-emmc.json` carry `androidboot.q20.logkmsg=0`; a host test checks that neither has a word of this item |
| 6 | A property context for `persist.q20.key.*`; the key helper in its own SELinux domain | Documented weakness. Default label; `su` domain. The 12L tree copy has upstream's policy for it (type `q20_keys_prop`, domain `q20_keys`), not in the Android 11 images; it ran on upstream's phone with SELinux enforcing (2026-12-18; what a key press does was not recorded as used then), not on this fork's phone. Without effect while SELinux is permissive, except that no ordinary app can set the properties in the Android 11 images since 0.3.9 |
| 7 | The key-mapping app without the system user id | Documented weakness. Runs as system |
| 8 | SELinux enforcing | Documented weakness. Permissive with `default.json`; the policy has enforced on one phone booted with the hardened configuration (2026-12-18), with three helper domains still permissive by declaration then; no domain of the vendor policy is declared permissive now, and one phone has booted that way (2026-12-19; "Moving to enforcing") |
| 9 | A `user` build | Documented weakness. `userdebug` only |
| 10 | A stated position on unencrypted user data: an encryption option, or a prominent warning | Unencrypted, documented here. Upstream's encryption option is in the 12L tree copy only ([data-encryption.md](data-encryption.md)) and has worked on upstream's phone, once; the Android 11 images of this fork do not have it, because their `data-grow` step fills the partition the footer would need. Whether the installer must state it is open |
| 11 | The kernel's watchdogs armed and petted by the kernel for the whole run, with no uptime limit, so that a kernel that stops returns the phone to BB10 | Required. Tooling: `assemble.py` requires `q20_wdt=takeover`, `q20_wdt_max=0`, `q20_tz=pet` and `q20_tft=pet` on the command line, each exactly once and with no other word of that name (`required_command_line` of `flavours.json`); `default.json` and `default-emmc.json` have them. What it gives: BB10 again within about a minute after a panic, an oops, a soft lockup or a kernel whose timers or work items stop ([above](#the-two-boot-configurations-and-the-usb-port)). **What it does not give: a hung Android with a live kernel is reset by nothing; hold the power key for about 15 seconds.** Until 2026-12-11 this item asked for a finite `q20_wdt_max`. That word is a maximum uptime (240 s when it is absent): a finite value resets a healthy phone and catches a hang only by that scheduled reset. A deadline that Android has to renew is on the fork's roadmap ([FORK.md](../FORK.md)) |
| 12 | Root-only modes and input limits on the `/proc/q20_*` control files; debugfs not mounted | debugfs: a `standard` image does not mount it. The `/proc/q20_*` modes are a documented weakness |
| 13 | Tool hashes pinned by the release, checked by the installer | Required. `release.json` lists every file of a release with its SHA-256, and the installer checks them |
| 14 | The app package not world-writable during installation, or the window closed | Documented weakness. Mode `0666` |
| 15 | The hardware test app privileged for the LED permission alone, and logging nothing ([above](#the-hardware-test-app)); the Wi-Fi debug settings absent from the standard image | Required. The app is in every image, built from source and signed with the image's default key; `android/hosttest` checks that its manifest has no shared user id, no `INTERNET` and only the launcher activity exported, that its module names no certificate and no platform API, that its allow-list names `CONTROL_DEVICE_LIGHTS` and nothing else, and that its source has no logging, file, process or network calls. The build record's device tree state covers its source, so `assemble.py` takes a `standard` image only with the repository's app. The device tree sets no Wi-Fi debug options; that the kernel's Wi-Fi driver is a debug build ([status.md](status.md)) is not covered here |

Items 8 and 9 depend on each other and on item 6, and are the largest pieces of work. Also
stated on [status.md](status.md) and not part of the bar: no verified boot, software key storage,
the age of the kernel and the GPU driver, and the rooted BB10 side.

## Reporting a vulnerability

Do not open a public issue for a security problem. Follow [SECURITY.md](../SECURITY.md), which
points to GitHub's private vulnerability reporting for this repository.

The weaknesses listed on this page are known and do not need a private report. Improvements to
them are welcome as ordinary issues and pull requests.
