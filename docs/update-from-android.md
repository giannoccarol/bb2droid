<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Updating Android from Android

Fork only, and only for the installation on the internal storage ([emmc-install.md](emmc-install.md)).
Android 11 can install a newer bb2droid release by itself: no computer, no cable, and nothing to do in
BB10. Upstream has no such way; there an update is a run of the installer on a computer.

## For the user

Settings, System, Advanced, **System update** (also an app in the launcher). The app

1. looks for a newer release of this fork on GitHub and downloads it, about 580 MB. A download that was cut
   short goes on from there. Or it takes a release zip from the phone ("Choose a file");
2. prepares it, in one to four minutes. Android can be used meanwhile, and nothing of it is changed;
3. offers **Restart and install**. The phone restarts into BB10, as always; BB10 puts the update in place,
   shows how far it is, and starts Android again;
4. says afterwards what became of it.

Once a day the app also looks by itself, and a notification without a sound says when there is a newer release: one for each
release, and a tap on it opens the app with that release. Nothing is downloaded before you ask for it. Such a look is one
request to GitHub, about 42 KB (measured on 2026-12-29), not while roaming and not with a low battery; without an answer it
is tried again after an hour, then after longer. The switch at the bottom of the app turns it off, and then the app connects
only when you press a button, or open it while a release you were told of is not installed yet.

<p align="center">
  <img src="images/system-update/comparing.png" width="240" alt="System update: comparing the release with the running system, 35 %">
  <img src="images/system-update/ready.png" width="240" alt="System update: the release is ready, with the buttons Discard and Restart and install">
  <img src="images/system-update/done.png" width="240" alt="System update after the restart: updated, with the buttons Choose a file and Check for updates">
</p>
<p align="center"><sub>One update on the test phone, with trial builds: compared with the running system, ready, and done
after the restart.</sub></p>

Apps and files stay. If the new release does not start, BB10 tries it once more, and then offers to put the old
one back; when nobody answers it does so by itself.

What it needs: a release from 0.3.7 on installed once **with the computer** (it brings both halves), about
1.2 GB of free space for the time of the update, and a battery of 30 % or a charger. What it does not do:

- the Boot Chooser app in BB10 is not updated: BB10's app installer gives no answer while the phone is locked.
  The app of the first installation goes on working; the installer on the computer updates it;
- a release with other signing keys is refused, because Android's user data would have to be erased;
- so are a release of the other flavour, one with system images of another size (the installer refuses that too, until the
  installation is removed), and one from before 0.3.7. To go back that far, run the installer of the newer release on the
  computer, with the older zip: `installer/bb2droid go --release <older zip> --storage emmc`. Apps and files stay. The older
  release's own installer refuses the phone, because it does not know every file it finds there;
- Android on the microSD card cannot be updated this way.

BB10 can ask for its password before it starts Android again, as at every start
([bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md)). When the phone was unlocked at the moment the
work began, a lock screen that comes up meanwhile makes no difference. On a phone where Android only starts after
BlackBerry World has been opened (no [autostart hook](../bb10/autostart-hook/README.md)), open it for the update too:
before that nothing of bb2droid runs in BB10. The request waits for it. Behind the lock screen the display goes dark
for a few seconds now and then while BB10 works; the work goes on. Afterwards BB10 waits 15 minutes for the password,
unless the chooser's setting `locked_ok` is 1. When nobody types it the phone stays in BB10, with the new release in
place, and Android is started from the Boot Chooser app as always.

## Why it goes through BB10

Android cannot replace the system it runs from. The usual way out is a second copy of the system (A/B), which
is 1.3 GB that a phone with 16 GB does not have to spare, and a boot loader that chooses between the two. Here
something else is there already: every start of the phone goes through BB10, and to BB10 Android's images are
ordinary files. So Android prepares and BB10 writes.

The two share no file system. Linux cannot write BB10's QNX6, BB10 cannot read ext4. But Android's `/data` is
one file of BB10's, `userdata.img`, and Linux can say where in it a file of `/data` lies (the FIEMAP call). So
one file of `/data` holds everything BB10 needs, and a plan says where its bytes are.

| Who | What |
|---|---|
| **Q20Updater**, the app (`devices/classic/android-11/device/update/app`) | Finds the release, downloads it, asks, shows. Runs as `system` and can write only into `/data/q20-update/app` |
| **q20-update**, a root program (`devices/classic/android-11/device/update`) | Checks the zip, compares its images with the ones the phone runs, and writes what differs into the stage. Hands the plan over |
| **the boot chooser** (`bb10/boot-chooser`) | Finds the request at the start of BB10, takes the plan, runs the worker, starts Android |
| **update.sh**, the worker (`installer/phone/update.sh`) | Does in BB10 what the installer does from a computer, with the installer's own scripts, and can take it back |
| **emmc-update** (`bb10/emmc-update`) | Reads the stage out of `userdata.img` and writes the parts into the images |

The worker, the installer's scripts and the boot chooser are taken from the **new** release. So a mistake an
older release makes there can be put right by the next one. The programs the worker calls, `emmc-update`, `sha256-file`
and `emmc-map`, are the installed ones: a later release can ask of them only what the ones of 0.3.7 can do. The same goes
for what Android writes, the plan and the request, which the installed boot chooser reads.

## What Android prepares

A release zip has a list at its top, `android-update.txt` (written by `tools/release/package.py`), that names the
two images, the small files BB10 needs, their SHA-256 and the platform certificate. `q20-update`

1. refuses a zip whose list, device, flavour or certificate is not right, before it writes anything;
2. unpacks `system.img` and `vendor-emmc.img` from the zip as a stream and compares them with the devices Android
   runs from, page by page. Every page that differs goes into the stage, and so does the **old** page, for the way
   back. How much that is depends on how the release was built: see
   [Files that stay where they are](#files-that-stay-where-they-are);
3. checks the SHA-256 of both images and of every small file against the list;
4. asks where the stage lies, and writes the plan, and the plan of the way back into the stage;
5. drops the page cache, reads the whole stage back from the device at the places the plan names, and compares
   every part with its SHA-256.

Everything is in `/data/q20-update`, which belongs to root; the app may read only `status` there. The package and the
stage are deleted when the new release has started fine. A package that is refused for what it is goes at once; one that
only met a full storage stays until the next start of Android, so that another try does not download it again. The plan's
format is in [bb10/emmc-update/README.md](../bb10/emmc-update/README.md).

"Restart and install" writes the plan into `marker.img` from sector 64 on and an authenticated line into its
sector 2, with the plan's SHA-256 (`q20-boot.sh marker update`; the marker key is the one of
[the other markers](../bb10/boot-chooser/README.md#markers-on-the-internal-storage)). Then Android restarts.

## What BB10 does

The boot chooser accepts the request once, only with a valid token, and only when BB10's own tools are what the
installer placed. It copies the plan, the worker and the tools into `/var/addons/bb2droid/update` and starts the
worker:

| State | What happens | If the phone goes off here |
|---|---|---|
| `ready` | everything the plan names is read and compared; copies of the installed files are made | Android starts as it was, or the update begins again |
| `write` | the parts of `system.img` and `vendor.img` are written in place; both images are read back as a whole | the next start of BB10 goes on with it. Android does not start before it is done |
| `place` | boot bundle, tools, boot chooser and records of the new release, with the installer's steps | the same |
| `trial` | done; the new boot chooser starts Android | the new release starts |
| *(deleted)* | Android wrote its started-fine marker, 60 s after its start | |

A step that fails is followed by the way back: the old pages from the same stage, and the old files from the
copies. When the first start of the new release ends without the started-fine marker, the chooser starts it once
more by itself; after the second one it asks whether to put the old release back, and does so without an answer
after 60 s. "Not now" leaves the new release where it is, and BB10 asks again at its next start. Behind BB10's lock screen
nobody can answer, so there it first waits for the unlock, 15 minutes at most.
All that works for as long as Android has not deleted the stage, which it does only after a good start.

When an update does not get done, at every start of BB10 again, the installer on the computer ends it, with the release it
was: `installer/bb2droid go --storage emmc` in the folder of its zip, with `--break-lock` when it says that another run
holds the lock. Android's user data stays.

The image files keep their size and their place on the eMMC: they are written in the file system's in-place mode,
and the worker compares the map of all image files before and after. The kernel's write fence and its table do not
change. No boot area and no device node is ever opened.

With less than 20 % battery and no charger the chooser waits before it begins.

## Files that stay where they are

The comparison knows no files, only what lies at the same place of an image. And the Android build puts the files of
an image one after the other. So one app of 4 MB less in `/system` moved 2,356 of 3,532 files by a few blocks each, and
866 of 1,200 MiB were different. Such an update works, but it needs more room and more time.

`tools/release/blockmap.py` reads from a release where every file lies, and the next build gives the files the same
places again (`Q20_KEEP_LAYOUT`, [building.md](building.md#keep-the-files-where-they-are)). The same change is then
8 MiB, both images together. Every release that people install from Android should be built with the lists of the one
before it.

## What the checks are for

- **Damage**: every part has a SHA-256 in the plan, checked in memory before it is written, and the images are
  compared as a whole afterwards. The plan itself is covered by the marker's token.
- **Somebody else's plan**: only root on Android can write the marker and the folder. An app cannot ask for an
  update: a request counts only as a file in a folder that belongs to `system`. The property that starts
  `q20-update` does nothing by itself.
- **Somebody else's release**: Android and BB10 check that the images fit this installation and are signed with
  the same platform certificate as the running system. That does **not** prove who made a release that is signed
  with the public AOSP test keys, as this fork's releases are: those keys are known to everybody
  ([security.md](security.md)). The app takes releases from this repository on GitHub, over HTTPS, and compares
  the SHA-256 GitHub states. For a file you choose yourself, its origin is up to you.

## Numbers

Changed parts between two releases of this fork (4 KiB pages, neighbours joined):

| From | To | system.img | vendor.img |
|---|---|---|---|
| 0.3.3 | 0.3.6 | 207 runs, 195.8 MiB | 36 runs, 34.4 MiB |
| 0.3.4 | 0.3.6 | 186 runs, 177 MiB | |
| 0.3.5 | 0.3.6 | 186 runs, 177.4 MiB | 5 runs |
| 0.3.6 | a candidate of 0.3.7 | 883 runs, 865.8 MiB | 36 runs, 34.4 MiB |
| 0.3.6 | the same, built with the lists of 0.3.6 | 170 runs, 7.4 MiB | 19 runs, 0.6 MiB |
| that candidate | the next one, with a few lines of the updater changed | 7 runs, 0.9 MiB | 13 runs, 0.3 MiB |
| 0.3.7 | a candidate of 0.3.8, with the cameras, built with the lists of 0.3.7 | 23 runs, 10.1 MiB | 15 runs, 1.9 MiB |
| 0.3.8 | a candidate of 0.3.9, built with the lists of 0.3.8 | 24 runs, 11.7 MiB | 13 runs, 1.9 MiB |

The stage holds each part twice, the new and the old: 1,806, 21, 9, 30 and 33 MiB for the last five. The app wants 1.2 GB free
before it begins: the zip, 480 MB for the parts and a margin. When the parts need more, it says how much is missing,
and nothing has been changed.

## On a phone

Tried on one Classic (SQC100-1) on 2026-12-24, with candidates of 0.3.7 made for it and with 0.3.7, and in the night
after with a candidate of 0.3.8, on 2026-12-25 with candidates of 0.3.9, with 0.3.9 and with 0.3.10, on 2026-12-28 with 0.3.11 and its
candidates, and on 2026-12-29 and 30 with candidates of 0.3.12, 0.3.13 and 0.3.14. BB10 has a password and
`locked_ok=1`. Up to 0.3.9 the phone lay on a desk with a USB cable, and nobody unlocked it. The times count from the restart
request to Android on USB.

| Tried | Seen |
|---|---|
| Finding a release on GitHub and downloading it | the app found the published one; a download that was interrupted went on from where it was |
| An update with 222 changed parts, 211 MiB | 10 min 12 s; the parts are in the table below |
| A small one, 20 changed parts, 1.2 MiB, with a new boot chooser | prepared in 53 s, put in place in 2 min 30 s; 9 min 28 s in all |
| A large one, 918 changed parts, 900 MiB: a release built without the lists of the one before | prepared in 4 min 18 s, written in 3 min 36 s; 11 min 15 s in all |
| The whole way in the app, another 900 MiB: "Choose a file", the home screen meanwhile, the notification, "Restart and install" | as from the computer |
| BB10 restarted in the middle of that, with 434 of 901 MiB written | the next start of BB10 went on by itself and wrote the 277 MiB that were still missing; both images were right |
| A release that does not start (Android restarted from the computer about 20 s after its start, twice) | BB10 started it a second time by itself. After that it waited 15 minutes for somebody to unlock the phone, asked for 60 s, and put the old release back in less than 2 minutes; 39 min 51 s in all. Both images had the SHA-256 of the old release again |
| A release with the same images, only a file of BB10 was new, stopped twice in the same way | nothing was written into the images, on the way there and back; BB10 started it a second time and put the old release back, both by itself; 24 min 11 s in all, with the wait for the unlock set to 60 s |
| An older release in the app | it asks before it takes it; "Discard" and "Go on" do what they say |
| 0.3.7 itself, over its last candidate, which has the same images | prepared in 2 min 8 s; 9 min 28 s in all |
| Back to 0.3.6 from the computer: `go --release <0.3.6 zip> --storage emmc` with the installer of 0.3.7 | 15 min from the command to Android; both images were those of the 0.3.6 zip. The first run had ended before it wrote an image: BB10 stopped answering ([docs/install.md](install.md#options-and-special-cases), "BB10 stops answering") |
| 0.3.7 over 0.3.6 from the computer: `go --storage emmc` | 14 min 38 s from the command to Android |
| A candidate of 0.3.8 over 0.3.7: 38 changed parts, 12 MiB, and a new kernel | prepared in 3 min 37 s; 9 min 28 s in all |
| A candidate of 0.3.9 over an earlier one of it: 37 changed parts, 14 MiB, and a new kernel | prepared in 3 min 32 s; 9 min 28 s in all |
| 0.3.9 itself, over its last candidate, which has the same images | prepared in 2 min 19 s; 9 min 27 s in all |
| 0.3.10 itself, in the app, over the last candidate of 0.3.9: the first one without a cable, which was in only for the first 23 seconds of the restart | Android was back within 11 minutes |
| The second candidate of 0.3.11 over the first, with a new kernel | 9 min 25 s in all |
| 0.3.11 itself, over its second candidate, which has the same kernel | prepared in 1 min 40 s; 9 min 30 s in all |
| The last candidate of 0.3.12 over an earlier one, copied over Wi-Fi, with a new kernel | prepared in 7 min 38 s with the screen off, at 384 MHz. The phone was back on the network 59 min after the restart request; it was in BB10 until 3 min before that, and nobody saw what it did. BB10 waits up to 15 min for its password, seen again the same evening in a normal start |
| 0.3.12 itself, over its last candidate, which has the same images, with a USB cable | prepared in 10 min 20 s, of which 4 min 38 s the copy; 9 min 47 s in all |
| The last candidate of 0.3.13 over the one before it, with a new kernel, with a USB cable | prepared in 1 min 45 s, of which 44 s the copy; 9 min 31 s in all |
| The first candidate of 0.3.14 over the last one of 0.3.13, with a new kernel and boot chooser, with a USB cable | prepared in 2 min 15 s, of which 59 s the copy; 9 min 29 s in all |

After each of them up to 0.3.9 (nothing was compared after the later ones), the user's files had the same SHA-256 and the same apps were
installed (LineageOS' own updater went with the first one: 0.3.7 leaves it out).

Two faults showed up only there, and were corrected and tried again the same day:

- after one failed start BB10 waited, with Android not started, for somebody to do it a second time. It does so by
  itself now;
- an update that replaces the boot chooser stopped in the middle, at "Placing the tools", and at every further start
  of BB10 again. The installed app channel was restarted there, and a shell of BB10 that ends by a signal passes it on to
  its whole process group, the update among it ([bb10/boot-chooser/README.md](../bb10/boot-chooser/README.md#turning-off-and-removal)).
  With the correction in place the same update went on where it had stopped.

A third one was found by reading the code: a release with the images of the installed one had no way back, because a plan
that writes nothing was refused as incomplete. The trial with the same images above was made with the correction.

Where the 10 minutes go:

| | |
|---|---|
| copying the zip | 40 s |
| preparing it: comparing 1,328 MiB, reading the stage back | 98 s |
| *the tap, "Restart and install"* | |
| Android down, BB10 up as far as the boot chooser | 3 min 40 s |
| the check of the stage | 20 s |
| writing 209 MiB | 45 s |
| reading both images back | 90 s |
| kernel, tools and records of the new release | 20 s |
| the loader's preparations and its wait for the watchdog, as at every start | 2 min 4 s |
| Android's start | 1 min 5 s |

## Tests

- `devices/classic/android-11/device/update/hosttest/run.sh`: `q20-update` built for a computer, with files in
  the place of the devices, and the real `emmc-update` on the other side; the app's names, texts and patterns.
- `bb10/emmc-update/hosttest/build-and-run.sh`: the BB10 tool.
- `bb10/boot-chooser/host-test.sh`, S88 to S94: the request, the dialog, an update cut short, on trial, started a second
  time, taken back.
- `installer/hosttest`, `AndroidUpdate`: the worker on the fake phone, cut short after every step; the whole way with
  the real programs of both sides, from the zip `package.py` made to the new release, and back again; the installer on the
  computer after an update that was cut short, and with a release from before 0.3.7.
- `android/hosttest`, `Marker`: the request, and which release is installed.
