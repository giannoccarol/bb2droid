<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Removal

> **Nothing on this page has run on a phone yet.**
> `installer/bb2droid uninstall` exists and passes its tests against a fake phone on a computer
> ([`installer/README.md`](../installer/README.md)). Installation has run on one phone, once
> ([install.md](install.md) says which parts); `uninstall` has not been run against a BlackBerry
> Classic. Every step below is therefore marked **not yet run on a device**. One thing is known
> from that phone and matters here: BB10 has no `rmdir` command, and the scripts no longer use
> it.

Removal takes away what the installer placed on the phone and, if you ask for it, clears the
microSD card. The phone ends as it began: BlackBerry 10, rooted.

## Removing bb2droid

*Not yet run on a device.*

Connect the phone as for installation ([install.md](install.md), steps 2 and 3), then, from the
repository root on the computer:

```sh
installer/bb2droid uninstall --dry-run     # says what would be removed; changes nothing
installer/bb2droid uninstall
```

Removal follows the manifest that the installer wrote on the phone,
`/var/addons/bb2droid/manifest`, and nothing else. It needs no file from the computer other than
the repository and your key. If there is no manifest, or the manifest has a line or a path that
the installer does not write, nothing is removed and the command says so.

What it does, in this order. *Each step: not yet run on a device.*

| Step | What happens |
|---|---|
| begin | Cancels a start of Android that is in progress and turns the boot chooser off |
| hook | Removes the autostart hook only if the manifest says the installer placed it and the file still has the recorded SHA-256. Any other hook file is left in place and named in the output |
| card | Left as it is, unless you gave `--blank-card` |
| sticky | Clears the sticky bit on `/var/rootdata` only if the installer set it |
| remove | Removes the Boot Chooser app through the stock installer, the app channel, and the boot chooser with its tools (`bb10/boot-chooser/device-remove.sh`) |
| dirs | Removes `/var/rootdata/bb2droid` and `/var/rootdata/bb2droid-install` if they did not exist before the installation |
| final | Removes `/var/addons/bb2droid`, the manifest with it |

At the end it lists anything of bb2droid that is still on the phone. Output from the fake phone:

```text
Looking at the phone (read-only) ...
begin     the chooser is turned off
hook      no autostart hook was placed by this installer
card      card left as it is (Android stays on it; --blank-card clears it)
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

- `--keep-hook` leaves an autostart hook that the installer placed.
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
| `bb2droid-autostart-hook.log` in the shared `downloads` folder | One or two lines per boot from the autostart hook | together with the hook |
| Sticky bit on `/var/rootdata` | A stock phone has this folder world-writable without it; the boot chooser requires it | only if the installer set it |
| microSD card | Repartitioned: a small FAT partition for BB10, then system, vendor and user data | only with `--blank-card` |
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
3. `rm -f /accounts/1000/shared/downloads/bb2droid-autostart-hook.log`
4. Restart. The stock process then loads the system's logging library again.

Whether the stock app ships a `native/lib` folder of its own has not been re-checked against a
stock image, so look before you delete the folder.

After this the root boot chain starts as it does on any phone rooted with AutoRoot: only once
BlackBerry World's service has been started.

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

*Not yet run on a device.*

```sh
installer/bb2droid status
```

The line `on the phone:` should read `nothing of bb2droid`. By hand, as root on the phone after
a restart, each of these should print nothing:

```sh
ls -d /var/addons/bb2droid /pps/services/bb2droid /var/rootdata/bb2droid* 2>/dev/null
ls /apps/sys.smartcardnfcdriver.*/native/lib/libslog2.so.1 2>/dev/null
ls -d /apps/org.bb2droid.bootchooser.* 2>/dev/null
```
