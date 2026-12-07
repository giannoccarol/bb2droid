<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Removal

Removal takes away what bb2droid placed on the phone and returns the microSD card to ordinary
storage. The phone ends as it began: BlackBerry 10, rooted.

> There is no one-command removal yet, as there is no installer yet. This page lists what is
> placed on a phone and how each part is removed today. The scripts named here exist in the
> repository; **none of them has been run on a phone since on-phone paths and file names were
> changed**, so every step below is not verified in its current form. TODO (installer): one
> removal command, verified on a phone.

## What bb2droid places on the phone

No stock file is modified or replaced by the scripts in this repository. Nothing is written to
the boot areas, the OS partitions or the modem calibration data.

| Path | What | Placed by |
|---|---|---|
| `/var/addons/bb2droid/data/` | The boot chooser script, `sha256-file`, `handoff-loader`, `pmem-object`, `tzwdt-state`, `physmem-read`, the list of expected hashes, the lists of files to trust-register | `bb10/boot-chooser/install.sh` |
| `/var/addons/bb2droid/init/start.sh` | The start script the root boot chain runs at every boot | the same |
| `/var/addons/bb2droid/state/` | Settings, the boot bundle, the secret key for the card markers, logs, attempt records, the off file | the same, and the boot chooser while it runs |
| `/var/addons/bb2droid/stage/` | Upload area; deleted when installation ends | the same |
| The **Boot Chooser** app under `/apps/` | The BB10 app, installed through the stock installer as an unsigned development-mode package | `bb10/boot-chooser-app/install.sh` |
| `/var/rootdata/bb2droid-install/` | Empty folder; held the app package while the stock installer read it | the same |
| `/pps/services/bb2droid/` | Two PPS objects between the app and the boot chooser; recreated at every boot, not persistent | the boot chooser |
| `/var/rootdata/bb2droid/` | Run folder. The TrustZone watchdog state passes through it and is deleted at once | the boot chooser |
| `libslog2.so.1` in the `native/lib` folder of the stock app `sys.smartcardnfcdriver` | The autostart hook | by hand; no installer yet |
| `bb2droid-autostart-hook.log` in the shared `downloads` folder | One or two lines per boot from the autostart hook | the autostart hook |
| Sticky bit on `/var/rootdata` | A stock phone has this folder world-writable without it; the boot chooser requires it | by hand (`chmod +t /var/rootdata`) |
| microSD card | Repartitioned: a small FAT partition for BB10, then system, vendor and user data | `installer/sdcard` |

Developer tools from `tools/` leave their own traces if you used them:

| Path | Tool |
|---|---|
| Tool copies, bundles and logs in `/var/rootdata/bb2droid/` | `tools/host-run`, `bb10/loader/push.sh`, `push-blob.sh` |
| `/var/rootdata/bb2droid-screen-timeout/` and a raised screen timeout | `tools/screen-timeout` |
| `/var/rootdata/bb2droid-hardening/` and changed ownership of `/var/addons` | `tools/hardening` |

## Removing it today

Each script that runs on the phone is fed to a root shell on standard input. `<ssh>` stands for
your own command that runs its argument as root on the phone.

### 1. Turn the boot chooser off

```sh
<ssh> 'sh /var/addons/bb2droid/data/boot-chooser.sh disable'
```

Creates the off file, stops the resident service and reduces the list of files to trust-register
to the boot chooser script alone.
After this the phone always stays on BB10. `enable` reverses it. This is the step to take first
if anything goes wrong.

### 2. Remove the boot chooser and the app

```sh
<ssh> 'sh -s all' < bb10/boot-chooser/device-remove.sh
```

The script:

1. cancels a running handoff procedure and waits for it to undo its changes;
2. stops the resident service;
3. uninstalls the Boot Chooser app through the stock installer; if that fails it says so and
   continues, and the app can then be deleted from the home screen by holding its icon;
4. deletes `/pps/services/bb2droid`;
5. turns the PMIC watchdog back on if a cancelled run left it paused;
6. deletes the leftover watchdog export, if any;
7. deletes all of `/var/addons/bb2droid`.

The last line of output starts with `CHOOSER remove OK`.

Without the argument `all`, the `state/` folder is kept (settings, logs, boot bundle, marker key,
and the off file, so a later reinstall stays off until `enable`).

To remove only the app:

```sh
<ssh> 'sh -s app-remove' < bb10/boot-chooser/device-install.sh
```

Trust registrations made during the current boot live in kernel memory and cannot be revoked;
they disappear at the next reboot. With the files gone there is nothing left for them to apply
to.

### 3. Remove the autostart hook

There is no script for this yet. As root on the phone:

1. `ls -d /apps/sys.smartcardnfcdriver.*` shows the stock app's folder.
2. Delete `native/lib/libslog2.so.1` inside it. If placing the hook created the `native/lib`
   folder, delete the folder as well.
3. Reboot. The stock process then loads the system's logging library again.

Whether the stock app ships a `native/lib` folder of its own has not been re-checked against a
stock image, so look before you delete the folder.

After this the root boot chain starts as it does on any phone rooted with AutoRoot: only once
BlackBerry World's service has been started.

### 4. Remove the leftovers

Not removed by any script today. As root on the phone:

```sh
rm -rf /var/rootdata/bb2droid /var/rootdata/bb2droid-install
rm -f /accounts/1000/shared/downloads/bb2droid-autostart-hook.log
```

No effect on BB10 was seen from the sticky bit on `/var/rootdata`. To restore the stock mode:
`chmod -t /var/rootdata`.

If you used the developer tools:

```sh
<ssh> 'sh -s off'         < tools/screen-timeout/keepon.sh    # restores the screen timeout
<ssh> 'sh -s undo-addons' < tools/hardening/harden.sh         # restores /var/addons ownership
```

Then delete `/var/rootdata/bb2droid-screen-timeout` and `/var/rootdata/bb2droid-hardening`.

### 5. Return the card to ordinary storage

There is no script for this yet. TODO (installer): offer it as part of removal.

By hand: take the card out, or reformat it. Reformatting erases Android and all Android user
data. Either let BB10 format the card (Settings → Storage and Access; not verified for this
page) or erase it on a computer as a single FAT32 or exFAT volume with an MBR partition table.

## What removal does not do

- **It does not unroot the phone.** AutoRoot's changes stay: the root boot chain, root SSH, the
  ability of any app to become root, the permission to install unsigned apps. Undoing them means
  reflashing stock firmware with the tools you rooted with. bb2droid does not automate that and
  it has not been tried on the phone this project was developed on.
- **It does not reflash anything.** Nothing was flashed by bb2droid.
- **It does not restore data** that was on the microSD card before installation.
- **It does not touch BB10 settings** other than those listed above.

## Checking that nothing is left

As root on the phone, after a reboot, each of these should print nothing:

```sh
ls -d /var/addons/bb2droid /pps/services/bb2droid /var/rootdata/bb2droid* 2>/dev/null
ls /apps/sys.smartcardnfcdriver.*/native/lib/libslog2.so.1 2>/dev/null
ls -d /apps/*bootchooser* 2>/dev/null
```

Not verified on a phone. The name of the installed app folder is derived from the package id and
is printed by `bb10/boot-chooser-app/build.sh`.
