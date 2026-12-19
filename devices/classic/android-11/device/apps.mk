# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Apps added on top of LineageOS 18.1. Each one is included only when its source or its fetched
# package is in the source tree, so a tree without them still builds (with a warning).

# ---------------------------------------------------------------------------
# Mora 10 Launcher: the BB10-style home (github.com/giannoccarol/mora-10-launcher, Apache-2.0),
# from source through android/lineage-18.1/q20-apps.xml. A platform-signed priv-app in system_ext;
# its own Android.bp installs the privapp allowlist with it.
# Default home: its HOME filter has priority 2, which PackageManager keeps only for a privileged
# app, and Trebuchet's has none. On a first boot the home role takes the single highest priority
# (PermissionController HomeRoleBehavior.getFallbackHolder), so Mora 10 is the default and
# Trebuchet stays installed as the fallback, selectable in Settings -> Apps -> Default apps -> Home
# app. A phone already set up keeps its home role holder until the user picks Mora 10 there.
# What it needs to be the home is granted on a fresh installation (levels from the Android 11
# frameworks/base/core/res/AndroidManifest.xml):
#   normal (granted at install): QUERY_ALL_PACKAGES, EXPAND_STATUS_BAR, REORDER_TASKS,
#     KILL_BACKGROUND_PROCESSES, REQUEST_DELETE_PACKAGES, SET_WALLPAPER, SET_ALARM;
#   dangerous: READ_CONTACTS (search), CALL_PHONE (direct calls), through
#     default_permissions_io.github.giannoccarol.mora10 (system_ext/etc/default-permissions, read by
#     DefaultPermissionGrantPolicy; the user can still revoke them);
#   dangerous, not granted here: READ_CALENDAR (the Hub's agenda), READ_CALL_LOG, READ_SMS and
#     SEND_SMS (calls and text messages read from the phone's own records), from the launcher's
#     0.4.0 and 0.7.0: it asks for each when its part is turned on, and its default-permissions
#     file lists them commented out;
#   signature|privileged: PACKAGE_USAGE_STATS, REAL_GET_TASKS, START_TASKS_FROM_RECENTS,
#     CONTROL_REMOTE_APP_TRANSITION_ANIMATIONS, BIND_APPWIDGET (other apps' widgets, from 0.6.0),
#     through its privapp allowlist and the platform key;
#   signature: REMOVE_TASKS, READ_FRAME_BUFFER (task screenshots), through the platform key;
#   notification access for the Hub: config_defaultListenerAccessPackages in
#     overlay/frameworks/base/core/res/res/values/config.xml.
# The default grants and the listener default apply when a user is set up (or the build
# fingerprint changes). A phone already set up with the same fingerprint gets them once by hand:
#   cmd role add-role-holder android.app.role.HOME io.github.giannoccarol.mora10
#   pm grant io.github.giannoccarol.mora10 android.permission.READ_CONTACTS
#   pm grant io.github.giannoccarol.mora10 android.permission.CALL_PHONE
#   cmd notification allow_listener io.github.giannoccarol.mora10/.hub.HubService
# ---------------------------------------------------------------------------
ifneq ($(wildcard packages/apps/Mora10Launcher/Android.bp),)
PRODUCT_PACKAGES += \
    Mora10Launcher \
    default_permissions_io.github.giannoccarol.mora10
else
$(warning Q20: packages/apps/Mora10Launcher is missing (android/lineage-18.1/q20-apps.xml): building without Mora 10 Launcher)
endif

# ---------------------------------------------------------------------------
# Aurora Store (AuroraOSS, GPL-3.0): an open client for the Play Store catalogue, for a phone
# without Google apps. The official release APK, never part of this repository:
# android/lineage-18.1/fetch-apps.sh downloads it, checks its pinned sha256 and puts it with its
# Android.bp into vendor/q20-apps/AuroraStore/ of the source tree.
# ---------------------------------------------------------------------------
ifneq ($(wildcard vendor/q20-apps/AuroraStore/AuroraStore.apk),)
PRODUCT_PACKAGES += AuroraStore
else
$(warning Q20: vendor/q20-apps/AuroraStore is missing (android/lineage-18.1/fetch-apps.sh): building without Aurora Store)
endif
