<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Encryption of user data (optional)

> **Seen on one phone, once (2026-12-19).** Encryption was started from Settings on a nearly
> empty `/data` that had the room for the footer, with a screen-lock password set. It ran to the
> end, and the phone has started from the encrypted `/data` several times since, asking for the
> password at each start. ["What was seen on a phone"](#what-was-seen-on-a-phone) has the
> details and what is still open. **Not seen on a phone**: encryption without a screen-lock
> password (Android's default password), a `/data` with much data on it, the shrink of an older
> installation (step 2 below), a failure during the encryption pass, and every recovery path
> but one: three times the prompt said "Decryption unsuccessful" after the right password, and
> each time a restart and the same password opened the data.
> Have a copy of anything you cannot lose before you start. Tracked in
> [#38](https://github.com/meowingwhitey/bb2droid/issues/38).

`/data` stays plain ext4 unless you start encryption yourself. What is offered is Android 12's
full-disk encryption: dm-crypt with `aes-cbc-essiv:sha256` and a 128-bit key over partition 4,
with the key data in a *crypto footer*, the last 16 KiB of the partition (`encryptable=footer`
in the fstab). File-based encryption is not offered: Linux 3.4 has none for ext4. The f2fs in this
kernel's source has one of its own; it is switched off, would need some adaptation, and nobody has
tried Android with it here. Android 13 removed full-disk encryption, so an encrypted `/data` ties
the card to Android 12L.

## What it protects, and what it does not

The phone has no hardware-backed key storage. The key that encrypts `/data` is wrapped with the
password and with a software KeyMint key that lies in the footer, on the same card.

- **With the default password** (the state right after "Encrypt phone" when no start-up
  password is set) everything needed to decrypt is on the card. It stops someone who puts the
  card into a reader and looks, and nobody else.
- **With a password asked for at start-up** the card is as strong as that password against
  guessing on another computer, with no limit on the number of tries (scrypt, N = 2^15, r = 3,
  p = 1 per guess). A PIN of four or six digits falls quickly; a long passphrase holds.
- It protects **a card that was taken out, or a phone that is off**. A running phone has the
  key in memory. A `dev` image gives a root shell on the USB port without a password, the test
  kernel copies the first key presses after boot into a log that BB10 can read, and BB10 stays
  rooted and can change the unverified system and vendor partitions. See
  [security.md](security.md).

## What was seen on a phone

One phone, 2026-12-19, a `dev` image in the hardened configuration (SELinux enforcing, no USB
root shell). `/data` was a nearly empty partition of 26 GiB, and a
screen-lock password (letters and digits) was set before the start.

1. **Starting it.** Settings → Security → Encrypt phone. Settings offers it only with the
   charger connected and the battery well charged. Android stops its user interface, vold
   writes the crypto footer, and after about 9 seconds the phone restarts. **Every restart of
   this phone ends in BB10**, so BB10 comes up. That is expected: unlock BB10 and start Android
   again.
2. **The second start** encrypts the partition in place. That took about 2.5 minutes. Then the
   password prompt appears. After the password Android starts its user interface again, now on
   the encrypted partition: `/data` is `dm-0` over `mmcblk0p4`, `vendor.q20.data_state` is
   `sd-encrypted`, `ro.crypto.state` is `encrypted` and `ro.crypto.type` is `block`.
3. **Every later start**: unlock BB10, start Android, type the password at the prompt during
   the boot. The success marker for the boot chooser kept working
   (`vendor.q20.marker_key=kept`, `vendor.q20.boot_ok=written`, and the boot chooser's
   `android-ok (card marker, token verified)`).

Seen three times (once on 2026-12-19, twice on 2026-12-20, each time on the hardened
configuration) and not explained: at a start the prompt took the password and then
showed **"Decryption unsuccessful"**, the screen that says the password is right but the data is
damaged and offers a button to reset the phone. Nothing was wrong with the data: each time the
phone was restarted, Android was started again, and the same password opened `/data`. The kernel
log of the first such start shows no attempt to mount the data area at all, so the step after the password check
failed before it reached the partition. Why is not known, and no log of vold exists for those
starts: before the decryption `adb` is not authorised, because the keys it accepts are on
`/data`. **On that screen do not press the reset button.** Restart the phone, which brings up BB10,
start Android again and type the password again. A patch to vold has been in the image since
("Decryption unsuccessful with the right password" below); whether it ends the fault is not
known.

Observed once and not explained: after one boot the lock screen did not accept the password
typed on the physical keyboard, while the same password typed on the on-screen keyboard was
accepted. Later the physical keyboard worked there. Nothing is known about the cause.

Not tried: wrong passwords at the prompt. In AOSP the prompt (`CryptKeeper` in the Settings
app) stops taking input after every 10 wrong passwords until the phone is restarted, and after
30 wrong passwords it starts a factory reset, which erases the user data. What that reset does
on this phone, which has no recovery system, is not known. Count your attempts.

## What is in the tree

| Piece | What it does |
|---|---|
| Kernel patch 0144 | `CONFIG_CRYPTO_AES_ARM=y` in both Android configurations: AES in ARM assembler in place of the generic C code. dm-crypt, CBC and SHA-256 were already built in; `check-android-config.py` lists them |
| `fstab.classic` | `/data` carries `encryptable=footer`. Not `forceencrypt`: nothing is encrypted until the user asks |
| `fstab.classic.plain` | The same lines without the flag |
| `q20-boot.sh data-prep` | Formats a blank partition 4 so that the file system ends 16 KiB before the end of the partition. It never resizes a file system that exists |
| `q20-boot.sh data-fstab` | Before `/data` is mounted, chooses the fstab for that mount: `fstab.classic` when partition 4 holds a crypto footer, has the 16 KiB of room, or is blank; `fstab.classic.plain` otherwise |
| `q20-boot.sh data-check` | Never mounts the RAM fallback over a partition that holds a crypto footer; knows a `/data` on a `dm-*` device |
| `init.classic.rc` | Runs the three helpers, and sets `vold.post_fs_data_done`, which vold waits for after it has mounted a decrypted `/data` |
| `android/patches/system_vold-q20-fde-password-check-holds.patch` | vold's password check holds where it could fail for a moment; see "Decryption unsuccessful with the right password" below. Four boots on one phone, by the ordinary path; the added paths have not run on a phone |

Why two fstab files: with the flag, Android treats a `/data` that does not mount as an encrypted
one and hands it to vold. On a card that was never encrypted that would replace the RAM fallback
(`vendor.q20.data_state=ram-fallback`) with vold's "encryption unsuccessful" screen. So the flag
is used only where encryption exists or can be started.

**An installation made before this change is not touched and behaves as before.** Its file
system fills the partition, so the mount reads `fstab.classic.plain`: `ro.crypto.state` stays
`unsupported`, Settings offers no encryption, and a `/data` that does not mount still falls back
to RAM. Nothing shrinks a file system by itself.

A card formatted by an image with this change has the room. There `ro.crypto.state` is
`unencrypted` and Settings → Security shows "Encrypt phone". One difference follows, on such
cards only: when the file system is damaged so badly that it does not mount even after the
file-system check, Android now shows vold's "encryption unsuccessful" screen instead of starting
on RAM. `vendor.q20.data_state` is then `encrypted-no-footer`. Recovery is the same as before:
erase the Android user data from BB10 (`--wipe-android-data`, [install.md](install.md)).

`vendor.q20.data_state` (`getprop`) tells what `/data` is:

| Value | Meaning |
|---|---|
| `sd` | Partition 4, plain ext4 |
| `sd-encrypted` | A dm-crypt device over partition 4 |
| `encrypted-pending` | Partition 4 holds a crypto footer and `/data` is not mounted from it yet: vold is about to map it, is waiting for the password, or is encrypting. `/data` is vold's small tmpfs meanwhile |
| `encrypted-no-footer` | See above |
| `ram-fallback`, `ram-fallback-trigger` | The card did not mount and held no crypto footer: `/data` is in RAM for this boot |

## Maintainer procedure: encrypting an existing installation

**Steps 1 and 2 are untested on a card, and step 3 was seen once, on a nearly empty `/data`. It
can destroy the user data.** A reset, a card error or a bug during the
encryption pass leaves a partition that neither mounts nor decrypts, and Android's answer to
that is a wipe through a recovery system this phone does not have. Do it on a spare card first.
A card whose `/data` already has the room for the footer (`getprop ro.crypto.state` prints
`unencrypted`) skips step 2.

### 1. Back up

Copy the whole card, or at least partition 4, to a computer with the phone off or in BB10: put
the card into a card reader and read it with `dd`. Check that the copy has the size of the
partition. Without that copy, stop here.

### 2. Make room for the footer (once per card)

A file system made before this change fills the partition and has to give up its last 16 KiB.
The file system must not be mounted. The size to give `resize2fs` is in 4 KiB blocks:
(size of the partition in 512-byte sectors − 32) / 8, rounded down.

With the card in a reader on a Linux computer (`sdX4` is the fourth partition of the card;
check the device name twice):

```sh
sectors=$(sudo blockdev --getsz /dev/sdX4)
sudo e2fsck -f /dev/sdX4
sudo resize2fs /dev/sdX4 $(( (sectors - 32) / 8 ))
sudo e2fsck -f /dev/sdX4
```

Or on the phone, with a `dev` image started with `androidboot.q20.data=ram` (then `/data` is a
tmpfs and partition 4 is not mounted) and `q20_sd=rw`, from the root shell:

```sh
grep mmcblk0p4 /proc/mounts        # must print nothing
sectors=$(cat /sys/class/block/mmcblk0p4/size)
e2fsck -f /dev/block/mmcblk0p4
resize2fs /dev/block/mmcblk0p4 $(( (sectors - 32) / 8 ))
e2fsck -f /dev/block/mmcblk0p4
```

These commands were run on a computer against an image file (e2fsprogs 1.45.5): the file
system lost four blocks and `data-fstab` then chose `fstab.classic`. They were not run on a
card or on the phone. The image has no step that does this for you, on purpose.

At the next normal start the kernel log has
`q20-data-fstab: fstab.classic (ext4 ends at least 16 KiB before the end of p4)`,
`getprop ro.crypto.state` prints `unencrypted`, and nothing else has changed. Check that
before you go on.

### 3. Start the encryption

Set a screen-lock password first (Settings → Security → Screen lock): it becomes the password
asked for at start-up. Without one the default password is used and the encryption protects
little (see above); that case has not been seen on a phone.

Settings → Security → Encryption & credentials → Encrypt phone. Android asks for the battery to
be charged to 80 % with the charger connected. Android stops its user interface, writes the
footer and restarts the phone after a few seconds; BB10 comes up, as after every restart. Unlock
BB10 and start Android again: that start encrypts the partition in place and then shows the
password prompt. On one phone the pass took about 2.5 minutes for a nearly empty 26 GiB
partition; how long a partition with much data takes has not been measured. Do not reset the
phone during that pass.

After it, `getprop ro.crypto.state` prints `encrypted`, `getprop ro.crypto.type` `block`,
`getprop vendor.q20.data_state` `sd-encrypted`, and `/proc/mounts` shows `/data` on
`/dev/block/dm-0` (seen on one phone). Put into a card reader, partition 4 should no longer
show a file system (not looked at).

### 4. What a start looks like

- Default password: no prompt. vold maps the device and mounts it; the start takes a little
  longer. Not seen on a phone.
- Start-up password (seen on one phone): Android starts a minimal system on a tmpfs, shows the
  password screen, and after the right password mounts `/data` and starts its user interface
  again. The prompt comes later than the lock screen of an unencrypted phone, and the
  framework starts twice in a row.

### 5. Recovery

- The prompt accepts the password and then says "Decryption unsuccessful": do not press its
  reset button. Restart the phone and try again; three times on one phone the data was intact
  and the next start opened it (see "What was seen on a phone").
- The phone does not start, or stays at the prompt: reset it; BB10 starts. From BB10 the
  installer can erase the Android user data (`--wipe-android-data`); the next start formats
  partition 4 again, with the room for a footer, unencrypted.
- To get the data back, write the copy of step 1 to the card with the card in a reader.
- On a `dev` image the USB root shell starts before `/data` is mounted, so the kernel log and
  `logcat -b all` of a failed decryption can be read there.
- Without the USB root shell (the hardened configuration), a `dev` image can still leave a
  record: see "A log of a failed decryption" below.

### Decryption unsuccessful with the right password

**The patch below was built for one phone (2026-12-20) and has booted there three times: each
time the right password opened the data by the ordinary path, with none of the added steps
taken. Whether it ends the fault is not known: the fault is occasional and none of the added
paths has run on a phone.**

The screen was seen three times on one phone (2026-12-19 once, 2026-12-20 twice), each time on
the hardened configuration and with intact data; a restart and the same password opened it. In AOSP 12L it comes
up when vold's password check (`cryptfs_check_passwd` in `system/vold/cryptfs.cpp`) returns -1.
A wrong password returns the count of wrong attempts instead, so -1 is every other failure, and
with the right password the check mounts nothing, which is why the kernel log of such a start
has no mount attempt. No log of vold exists for those starts, so which step failed is not known.
`android/patches/system_vold-q20-fde-password-check-holds.patch` changes the four steps that
can fail for a moment, and each writes a line under the tag `Cryptfs` when it acts:

| Step | Before | With the patch | Log line |
|---|---|---|---|
| A dm-crypt device `userdata` left by an earlier check of the same boot | Creating the device fails at every try, the check returns -1 | The leftover is removed before the new device is created | `dm-crypt device userdata exists before the password check: removing it`, then `Leftover dm-crypt device userdata removed` or `... could not be removed` |
| The wait for `/dev/block/dm-0` after the device was created | 1 second; on a timeout -1, and the device stays, which makes the row above true for the rest of the boot | 10 seconds; on a timeout the device is removed, then -1 | `No node /dev/block/dm-0 for dm-crypt device userdata after 10 s: removing the device` |
| Removing the device after a wrong password | A failure (five tries, 100 ms apart) is ignored | Unchanged, and reported; the next check removes it (first row) | `dm-crypt device userdata of a failed password check stays behind; the next check tries to remove it first` |
| The KeyMint signature inside the key derivation | One failure returns -1 | A second try after one second | `Signing failed, trying once more in 1 s`, then `Signing succeeded at the second try` or `Signing failed` |

A failure the patch does not cover still ends in the same screen: reading the crypto footer
from the card, the scrypt computation, or a signature that fails twice. With
`androidboot.q20.logkmsg=1` (next section) the lines above and vold's own reach the kernel log.

### A log of a failed decryption

Before the password is accepted `adb` is not authorised, so on a configuration without the USB
root shell nothing can be read from a start that ends in "Decryption unsuccessful". A `dev`
image has a second way: add the word `androidboot.q20.logkmsg=1` to the command line of the
boot configuration (a copy of `hardened.json` with that one word added stays under the 1024
bytes of the command line). The service `q20-logkmsg` (`init.classic.dev.rc`) then copies
selected logcat lines into the kernel log, which is kept in the RAM console across the restart
and can be read from BB10 or at the next start (`/proc/last_kmsg`). Its filter has the tags
that decide whether `/data` opens: `vold` and `Cryptfs` (vold, with libfs_mgr and libdm inside
it), `keystore2`, the software KeyMint, and the errors of `StorageManagerService` and
`CryptKeeper`. It is started in `post-fs`, before `/data` is mounted, begins with the lines
logd has kept since boot, and is not stopped when vold restarts the framework.

What the lines of such a start tell (AOSP 12L, `system/vold/cryptfs.cpp`): the screen comes up
when vold's password check returns -1. `Cryptfs: Signing failed` or `kdf failed` with a
`keystore2` line before it is the KeyMint step; `Cannot load dm-crypt mapping table` or
`vold: wait for '/dev/block/dm-0' timed out` is the creation of the dm-crypt device;
`Could not get footer` is the read of the crypto footer. `Password matches` followed by
nothing means the check passed and the failure is later.

What this weakens: the lines of these tags (device paths, error codes, key sizes, the names of
keystore operations) end up in the kernel log and the RAM console, which BB10 can read after a
reset. None of them prints the password, a key or the dm-crypt table (checked by reading the
sources named above, not on a phone). Take the word out again when the log has been read.
**Seen on one phone (2026-12-20)**: with the word on the command line and a `dev` image, lines
of the tag `Cryptfs` reached the kernel log under an enforcing policy. A start that ended in
"Decryption unsuccessful" has not been recorded this way, and the other tags of the filter were
not looked for.
- There is no way from encrypted back to plain that keeps the data.

## Open questions

Untested unless an item says what was seen.

1. **Typing the password.** The start-up prompt has taken the password on one phone. Which
   keyboard typed it there was not recorded, and the lock screen after one boot did not accept
   the password from the physical keyboard while it accepted it from the on-screen one (see
   "What was seen on a phone"; not explained). The key layouts are on the vendor partition, so
   they are there before `/data`.
2. **The watchdog while the prompt waits.** Both boot configurations set `q20_wdt_max=0` (no
   deadline). With a finite deadline, as a `standard` release needs, the kernel stops petting
   the watchdog after that many seconds whether or not anyone has typed the password, and the
   helper that restarts cleanly shortly before the deadline starts with the prompt too. What a
   reset at the prompt does to an encrypted partition has not been tried.
3. **Software KeyMint before `/data`.** vold creates and uses a KeyMint key through keystore2
   for the footer before `/data` is mounted. It did on one phone: the footer was written and
   the partition was decrypted at each later start.
4. **The cost of scrypt.** The time of one password check on this CPU is not measured.
   `ro.crypto.scrypt_params` could raise the cost per guess once it is; it is not set.
5. **dm-crypt of Linux 3.4 under Android 12's vold.** vold's table (`allow_discards`, no sector
   size option) matches what dm-crypt 1.11.0 accepts, by reading both sources, and on one phone
   the kernel took it: `/data` was mounted from `dm-0`.
6. **Speed.** Reads and writes with AES in software on a card that gives about 15 MB/s, and
   the time of a start, are not measured. The one figure there is: the encryption pass over a
   nearly empty 26 GiB partition took about 2.5 minutes.
7. **Daemons with files on `/data`.** Before the password is accepted, `/data` is a tmpfs, and
   the post-fs-data steps of this device tree run on it once (Wi-Fi, Bluetooth and sensor
   folders, the Wi-Fi address file) and again on the decrypted `/data`. vold ends processes
   that still hold a file on the tmpfs when it takes it away. Which of this tree's daemons that
   hits has not been looked at on a phone.
8. **SELinux.** The run on the phone was under an enforcing policy, with the helpers of
   `q20-boot.sh` in their own domains; no denial for them was seen in the kernel log of those
   boots. The permissive `dev` configuration was not tried.

9. **Wrong passwords at the prompt.** The cool-down after 10 and the factory reset after 30
   wrong passwords (see "What was seen on a phone") have not been tried.
10. **"Decryption unsuccessful" with intact data.** Seen three times (see "What was seen on a
    phone"): the password was accepted and the next start decrypted the data; the kernel log
    of the first such start has no mount attempt of the data area. The cause is not known, and
    neither is whether the vold patch ends it. A log of vold from such a start is what is
    missing; `adb` gives none before the decryption on a configuration without the USB root
    shell. "A log of a failed decryption" above says how a `dev` image can leave one in the
    kernel log.

What is left to try, in this order: an unchanged card of an older installation with the new
image (nothing may change), encryption with the default password on a spare card, the failure
cases, and only then the shrink and the encryption of a card that holds data, after a backup.
