<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Optional Google apps

**Google apps are never part of this repository and never part of images published by the
project.** They are proprietary to Google. This folder only holds the build glue for
people who want to add them to an image they build for themselves, from a package they
obtained themselves. The default build contains none.

## How it works

1. Get a MindTheGapps package for Android 12.1, 32-bit ARM, from the project's page,
   <https://github.com/MindTheGapps>. Whether you may use it is for you to decide.
2. Put it under `local/gapps/` at the repository root (git-ignored).
3. Run the device tree installation with `BB2DROID_GAPPS_ZIP` naming the file as the build
   container sees it:

   ```sh
   android/build/run.sh 'BB2DROID_GAPPS_ZIP=/bb2droid/local/gapps/<file>.zip \
       /bb2droid/android/install-device-tree.sh /lineage --tree-only'
   ```

   The script checks the package against one pinned sha256 (one specific release; any
   other file is refused), extracts only the members named in
   `proprietary-files-gapps.txt`, checks each against its sha256, and places them with
   `Android.mk` and `q20-gapps.mk` in `vendor/q20-gapps/` of the source tree.
4. Build with the device tree's switch turned on (it is off by default):
   `Q20_WITH_GMS=true` in the environment of the build command.

Without `BB2DROID_GAPPS_ZIP`, the script removes `vendor/q20-gapps/` from the source tree, so a
later build is again free of Google apps even with the switch on (the device tree then only
warns that the fragment is missing).

| File | Purpose |
|---|---|
| `proprietary-files-gapps.txt` | Which members of the package are used, in which set (`core` or `full`), with sha256 |
| `q20-gapps.mk` | Product fragment; `Q20_GMS_SET=core` (default) or `full` |
| `Android.mk` | Prebuilt module definitions for the extracted files |
| `check-privapp.py` | Check of a built image, run inside the build container: is every privileged permission that a privileged app requests in the allow-lists? If not, Android does not boot |

Signing in to a Google account on an uncertified device may require registering the
device with Google; that is between you and Google.
