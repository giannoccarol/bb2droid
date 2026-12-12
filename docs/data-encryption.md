<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Encryption of user data (optional, untested)

> **Nothing on this page has run on a phone.** The kernel option, the fstab flag and the boot
> helper are prepared and checked on a computer: the kernel builds, the helper's decisions are
> tested against partition images, and the commands of the shrink were run on an image file.
> No `/data` has been encrypted, no password prompt has been seen, and no encrypted `/data` has
> been mounted. The procedure below is for a **maintainer with a spare card or a full copy of
> the card**, not for a phone in use. Tracked in
> [#38](https://github.com/meowingwhitey/bb2droid/issues/38).

`/data` stays plain ext4 unless you start encryption yourself. What is prepared is Android 12's
full-disk encryption: dm-crypt with `aes-cbc-essiv:sha256` and a 128-bit key over partition 4,
with the key data in a *crypto footer*, the last 16 KiB of the partition (`encryptable=footer`
in the fstab). File-based encryption is not possible on this kernel (3.4 has no ext4
encryption), and Android 13 removed full-disk encryption, so an encrypted `/data` ties the card
to Android 12L.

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

**Untested. It can destroy the user data.** A reset, a card error or a bug during the
encryption pass leaves a partition that neither mounts nor decrypts, and Android's answer to
that is a wipe through a recovery system this phone does not have. Do it on a spare card first.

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

Settings → Security → Encryption & credentials → Encrypt phone. Android asks for the battery to
be charged to 80 % with the charger connected. The phone restarts, encrypts the used blocks in
place (expect several minutes per GiB of data at the card's speed) and restarts again. Do not
reset the phone during that pass.

After it, `getprop ro.crypto.state` should print `encrypted`, `getprop ro.crypto.type` `block`,
`getprop vendor.q20.data_state` `sd-encrypted`, and `/proc/mounts` should show `/data` on
`/dev/block/dm-0`. Put into a card reader, partition 4 should no longer show a file system.

A password that is asked for at start-up is set through the screen lock (Settings → Security →
Screen lock, then "Secure start-up"). Without it the default password is used and the
encryption protects little (see above).

### 4. What a start looks like

- Default password: no prompt. vold maps the device and mounts it; the start takes a little
  longer.
- Start-up password: Android starts a minimal system on a tmpfs, shows the password screen
  ("To start Android, enter your password"), and after the right password mounts `/data` and
  starts again. Expect the prompt later than the lock screen appears today, and two starts of
  the framework in a row.

### 5. Recovery

- The phone does not start, or stays at the prompt: reset it; BB10 starts. From BB10 the
  installer can erase the Android user data (`--wipe-android-data`); the next start formats
  partition 4 again, with the room for a footer, unencrypted.
- To get the data back, write the copy of step 1 to the card with the card in a reader.
- On a `dev` image the USB root shell starts before `/data` is mounted, so the kernel log and
  `logcat -b all` of a failed decryption can be read there.
- There is no way from encrypted back to plain that keeps the data.

## Open questions, all untested

1. **Typing the password.** Whether the hardware keyboard types into the password field of the
   start-up prompt. The key layouts are on the vendor partition, so they are there before
   `/data`; the prompt itself has not been seen on this phone.
2. **The watchdog while the prompt waits.** Both boot configurations set `q20_wdt_max=0` (no
   deadline). With a finite deadline, as a `standard` release needs, the kernel stops petting
   the watchdog after that many seconds whether or not anyone has typed the password, and the
   helper that restarts cleanly shortly before the deadline starts with the prompt too. What a
   reset at the prompt does to an encrypted partition has not been tried.
3. **Software KeyMint before `/data`.** vold creates and uses a KeyMint key through keystore2
   for the footer before `/data` is mounted. Read from the source as intended to work with the
   software KeyMint of this build; never run here.
4. **The cost of scrypt.** The time of one password check on this CPU is not measured.
   `ro.crypto.scrypt_params` could raise the cost per guess once it is; it is not set.
5. **dm-crypt of Linux 3.4 under Android 12's vold.** vold's table (`allow_discards`, no sector
   size option) matches what dm-crypt 1.11.0 accepts, by reading both sources.
6. **Speed.** Reads and writes with AES in software on a card that gives about 15 MB/s, and
   the time of a start, are not measured.
7. **Daemons with files on `/data`.** Before the password is accepted, `/data` is a tmpfs, and
   the post-fs-data steps of this device tree run on it once (Wi-Fi, Bluetooth and sensor
   folders, the Wi-Fi address file) and again on the decrypted `/data`. vold ends processes
   that still hold a file on the tmpfs when it takes it away. Which of this tree's daemons that
   hits has not been looked at on a phone.
8. **SELinux.** Permissive today. The helpers run in the `su` domain like the other steps of
   `q20-boot.sh`; an enforcing policy has to allow them to read partition 4.

The order to try it in: an unchanged card with the new image first (nothing may change), then a
spare card formatted by the new image (encrypt with the default password, then with a start-up
password, then the failure cases), and only then the shrink and the encryption of a card that
holds data, after a backup.
