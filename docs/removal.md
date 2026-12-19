<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Removal

> **What has run on a phone.** On one BlackBerry Classic, once, `uninstall --dry-run` and then
> `uninstall` (no options) removed an installation of release `0.0.0-dev1`: the boot chooser, its
> tools, the app, the app channel and the installer's folders went; the autostart hook (not placed
> by the installer) and the sticky bit on `/var/rootdata` (set before the installation) stayed, as
> the command said. It took about 20 seconds. Checked by hand afterwards: no `/var/addons/bb2droid`,
> `/pps/services/bb2droid`, `/var/rootdata/bb2droid*` or app was left; the hook line at the end of
> this page still shows the hook that was left on purpose. That run used the installer as it was before the card's firmware area and the
> hook's start count existed, so the `wifi-bt` step and the start count below have not run on a
> phone. Steps are marked one by one. Also known from that phone: BB10 has no `rmdir` command,
> and the scripts no longer use it.

Removal takes away what the installer placed on the phone and, if you ask for it, clears the
microSD card. The phone ends as it began: BlackBerry 10, rooted.

## Removing bb2droid

*Run once on a device, without options (see the note at the top).*

Connect the phone as for installation ([install.md](install.md), steps 2 and 3), then, from the
repository root on the computer, or from the folder of an unzipped release zip
([install.md](install.md#from-a-release-zip-macos)):

```sh
installer/bb2droid uninstall --dry-run     # says what would be removed; changes nothing
installer/bb2droid uninstall
```

Removal follows the manifest that the installer wrote on the phone,
`/var/addons/bb2droid/manifest`, and nothing else. It needs no file from the computer other than
the repository and your key. If there is no manifest, or the manifest has a line or a path that
the installer does not write, nothing is removed and the command says so.

What it does, in this order. *On a device, once: begin, hook (left: not placed by the installer),
card (left as it is), sticky (left), remove, dirs, final. Not yet on a device: `wifi-bt`, a hook
the installer placed, `--blank-card`.*

| Step | What happens |
|---|---|
| begin | Cancels a start of Android that is in progress and turns the boot chooser off |
| hook | Removes the autostart hook only if the manifest says the installer placed it and the file still has the recorded SHA-256, together with its log and its start count. Any other hook file is left in place and named in the output |
| wifi-bt | Overwrites the card's firmware area (MiB 1 to 3, outside every partition), which holds the copies of the phone's own Wi-Fi, Bluetooth and GPU files and of the secret key for the card markers, with zeros: when the manifest says the installer wrote it and the card in the phone is a bb2droid card. If the card is not in the phone, the copies stay on it and the output says so ([below](#clearing-the-cards-firmware-area-by-hand)) |
| card | Otherwise left as it is, unless you gave `--blank-card` |
| sticky | Clears the sticky bit on `/var/rootdata` only if the installer set it |
| remove | Removes the Boot Chooser app through the stock installer, the app channel, and the boot chooser with its tools (`bb10/boot-chooser/device-remove.sh`) |
| dirs | Removes `/var/rootdata/bb2droid` and `/var/rootdata/bb2droid-install` if they did not exist before the installation |
| final | Removes `/var/addons/bb2droid`, the manifest with it |

At the end it lists anything of bb2droid that is still on the phone. Output from the fake phone:

```text
Looking at the phone (read-only) ...
begin     the chooser is turned off
hook      no autostart hook was placed by this installer
wifi-bt   copies of BB10's Wi-Fi, Bluetooth and GPU files on the card cleared
card      card otherwise left as it is (Android stays on it; --blank-card clears it)
sticky    sticky bit on /var/rootdata cleared
remove    boot chooser, tools and app removed
dirs      folders outside the add-on removed
final     /var/addons/bb2droid removed

Nothing of bb2droid is left on the phone.
Restart the phone: files registered as trusted during this boot stay registered until then.
The phone is still rooted; removal does not change that.
```

Then restart the phone.

If removal is interrupted, run the same command again: every step can be repeated, and the
manifest is removed last. If it says the installer's lock is still held and no other run is
active, add `--break-lock`.

Options:

- `--keep-hook` leaves an autostart hook that the installer placed, with its start count. Without
  the boot chooser nothing confirms a healthy start any more, so a kept hook stops starting the
  boot chain after three starts of BB10 ([`bb10/autostart-hook/README.md`](../bb10/autostart-hook/README.md)).
- `--blank-card` overwrites the partition table of the card and the first MiB of each partition
  with zeros, after you typed the phrase it shows (`blank card <size> MiB`). It does this only to
  a card that carries the bb2droid layout. Android, its user data and the files in the card's
  BB10 partition become unreachable; the rest of the card is **not** overwritten, so data blocks
  stay readable with recovery tools. Afterwards the card is unformatted: let BB10 format it
  (Settings → Storage and Access; not verified for this page), or format it in a computer.
- Without `--blank-card` the card keeps Android. Take it out, or reformat it yourself.

## What bb2droid places on the phone

No stock file is modified or replaced. Nothing is written to the boot areas, the OS partitions
or the modem calibration data.

| Path | What | Removed by `uninstall` |
|---|---|---|
| `/var/addons/bb2droid/manifest` | The record of what the installer placed | yes, last |
| `/var/addons/bb2droid/data/` | The boot chooser script, `sha256-file`, `handoff-loader`, `pmem-object`, `tzwdt-state`, `physmem-read`, the list of expected hashes, the lists of files to trust-register | yes |
| `/var/addons/bb2droid/init/start.sh` | The start script the root boot chain runs at every boot | yes |
| `/var/addons/bb2droid/state/` | Settings, the boot bundle, the secret key for the card markers, logs, attempt records, the off file | yes |
| `/var/addons/bb2droid/stage/`, `/var/addons/bb2droid/lock/` | Upload area and lock of a running installation; deleted when it ends | yes |
| The **Boot Chooser** app under `/apps/` | The BB10 app, installed through the stock installer as an unsigned development-mode package | yes |
| `/var/rootdata/bb2droid-install/` | Empty folder; held the app package while the stock installer read it | yes, if the installation created it |
| `/pps/services/bb2droid/` | Two PPS objects between the app and the boot chooser; recreated at every boot, not persistent | yes |
| `/var/rootdata/bb2droid/` | Run folder, created by the installer (root, mode 755). The TrustZone watchdog state passes through it and is deleted at once | yes, if the installation created it |
| `libslog2.so.1` in the `native/lib` folder of the stock app `sys.smartcardnfcdriver` | The autostart hook; placed only with `--with-autostart` | only if the installer placed it and it is unchanged |
| `bb2droid-autostart-hook.log` in the shared `downloads` folder | Two or three lines per boot from the autostart hook | together with the hook |
| `/var/rootdata/bb2droid-autostart-hook.count` | The autostart hook's start count (its boot-loop failsafe); written by the hook, deleted by the boot chooser after a healthy start | together with the hook |
| Sticky bit on `/var/rootdata` | A stock phone has this folder world-writable without it; the boot chooser requires it | only if the installer set it |
| microSD card | Repartitioned: a small FAT partition for BB10, then system, vendor and user data | only with `--blank-card` |
| MiB 1 to 3 of the microSD card, outside its partitions | The firmware area: copies of the phone's own BB10 Wi-Fi firmware, Wi-Fi calibration file, Bluetooth patch file and GPU microcode for chips of patch level 5 ([install.md](install.md#the-gpu-microcode)), made on the phone for Android, and a copy of the secret key for the card markers | yes (overwritten with zeros) when the card is in the phone |
| The chooser's app service | A root process (`boot-chooser.sh serve`) that waits for requests of the app; started at every start of BB10 and at the end of an installation | yes: stopped during removal |

Developer tools from `tools/` leave their own traces if you used them. `uninstall` does not
remove these:

| Path | Tool |
|---|---|
| Tool copies, bundles and logs in `/var/rootdata/bb2droid/` | `tools/host-run`, `bb10/loader/push.sh`, `push-blob.sh` |
| `/var/rootdata/bb2droid-screen-timeout/` and a raised screen timeout | `tools/screen-timeout` |
| `/var/rootdata/bb2droid-hardening/` and changed ownership of `/var/addons` | `tools/hardening` |

```sh
<ssh> 'sh -s off'         < tools/screen-timeout/keepon.sh    # restores the screen timeout
<ssh> 'sh -s undo-addons' < tools/hardening/harden.sh         # restores /var/addons ownership
```

`<ssh>` stands for your own command that runs its argument as root on the phone. Then delete
`/var/rootdata/bb2droid-screen-timeout` and `/var/rootdata/bb2droid-hardening`. Not verified in
their current form.

## When `uninstall` refuses

*Not yet run on a device.*

- **"has no manifest"**: `/var/addons/bb2droid` was placed with the developer scripts
  (`bb10/boot-chooser/install.sh`), not with the installer. Remove it with the script it came
  with:

  ```sh
  <ssh> 'sh /var/addons/bb2droid/data/boot-chooser.sh disable'
  <ssh> 'sh -s all' < bb10/boot-chooser/device-remove.sh
  ```

  The last line of output starts with `CHOOSER remove OK`. Then, as root on the phone,
  `rm -rf /var/rootdata/bb2droid /var/rootdata/bb2droid-install`, and `chmod -t /var/rootdata`
  if you had set the bit by hand.
- **"not one this installer wrote"**: the manifest was changed. The installer will not follow
  it. Remove the parts by hand as above; the table above lists them.
- **An installation made before the project was renamed** (`/var/addons/q20boot`,
  an app named `org.q20porting.q20boot`): the installer does not touch
  it. Remove it with the scripts it was installed with.

### Removing an autostart hook by hand

*Not yet run on a device in this form.*

For a hook the installer left in place because it did not place it, or because the file changed.
As root on the phone:

1. `ls -d /apps/sys.smartcardnfcdriver.*` shows the stock app's folder.
2. Delete `native/lib/libslog2.so.1` inside it. If placing the hook created the `native/lib`
   folder, delete the folder as well.
3. `rm -f /accounts/1000/shared/downloads/bb2droid-autostart-hook.log /var/rootdata/bb2droid-autostart-hook.count`
4. Restart. The stock process then loads the system's logging library again.

Whether the stock app ships a `native/lib` folder of its own has not been re-checked against a
stock image, so look before you delete the folder.

After this the root boot chain starts as it does on any phone rooted with AutoRoot: only once
BlackBerry World's service has been started.

### Clearing the card's firmware area by hand

*Not yet run on a device.*

When `uninstall` ran without the card in the phone, the card's firmware area still holds the
copies of the phone's Wi-Fi, Bluetooth and GPU files. Formatting the card does not remove them,
because they lie outside every partition. With the card back in the phone, as root on the phone:

```sh
dd if=/dev/zero of=/dev/emmc/sd0 bs=1048576 seek=1 count=3
```

This writes 3 MiB of zeros from MiB 1 of the card, the area between the partition table and the
first partition. Type it exactly: a different `seek` or `count`, or another device, destroys other
data. Unmount the card's BB10 partition first (`umount /accounts/1000/removable/sdcard`), as the
installer does before it writes, and restart the phone afterwards.

## What removal does not do

- **It does not unroot the phone.** AutoRoot's changes stay: the root boot chain, root SSH, the
  ability of any app to become root, the permission to install unsigned apps. Undoing them means
  reflashing stock firmware with the tools you rooted with. bb2droid does not automate that and
  it has not been tried on the phone this project was developed on.
- **It does not reflash anything.** Nothing was flashed by bb2droid.
- **It does not restore data** that was on the microSD card before installation.
- **It does not erase the card securely.** `--blank-card` makes the card look empty; it does not
  overwrite the data.
- **It does not touch BB10 settings** other than those listed above.
- **It does not revoke trust registrations** made during the current boot. They live in kernel
  memory and disappear at the next restart; with the files gone there is nothing left for them
  to apply to.

## Checking that nothing is left

*Run once on a device. With a hook that was not placed by the installer, `on the phone:` reads
`hook, sticky` and the second line below shows that hook.*

```sh
installer/bb2droid status
```

The line `on the phone:` should read `nothing of bb2droid`. By hand, as root on the phone after
a restart, each of these should print nothing:

```sh
ls -d /var/addons/bb2droid /pps/services/bb2droid /var/rootdata/bb2droid* 2>/dev/null   # also shows the hook's start count
ls /apps/sys.smartcardnfcdriver.*/native/lib/libslog2.so.1 2>/dev/null
ls -d /apps/org.bb2droid.bootchooser.* 2>/dev/null
```
