# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20) optical trackpad, pointer side: kernel input device "BlackBerry Classic Trackpad"
# (REL_X, REL_Y, BTN_LEFT, BTN_RIGHT). File name: the blanks of the device name become '_'.
#
# The trackpad has two modes, chosen in the kernel (/sys/devices/platform/q20-trackpad/mode, kernel patch 0196, upstream 0151;
# the property persist.q20.trackpad.mode through /vendor/bin/q20-keys.sh trackpad):
#   - keys (default): the kernel turns the motion into arrow keys on a second device, q20-trackpad-keys
#     (q20-trackpad-keys.idc, q20-trackpad-keys.kl). This device then sends nothing, so no arrow is drawn.
#   - mouse ("Pointer" in the key-settings app): this device sends the motion and, for the click, BTN_LEFT
#     (BTN_RIGHT with Alt held). With cursor.mode = pointer Android draws an arrow and the click taps where it
#     points (CursorInputMapper, AINPUT_SOURCE_MOUSE).
# Android reads this file once, when it opens the device, so one setting has to serve both modes: pointer. The
# arrow appears with the first motion report of this device, which only mouse mode sends.
# Before patch 0196, upstream 0151 this file said navigation: Android made directional keys from trackball motion
# (ViewRootImpl), 6 counts a unit. A kernel without the patch always sends motion here and gets the arrow.
cursor.mode = pointer
device.internal = 1
