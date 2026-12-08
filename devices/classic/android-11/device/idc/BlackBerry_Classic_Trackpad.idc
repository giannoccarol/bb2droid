# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20) optical trackpad: kernel input device "BlackBerry Classic Trackpad" (declares REL_X, REL_Y, BTN_MOUSE).
# File name: the blanks of the device name become '_'.
#
# Used for navigation (as a trackball), not as a pointer.
#   - A device with relative axes and a button is classified as a mouse if left alone, and an arrow appears on the
#     screen (CursorInputMapper, default pointer). On a 3.5-inch touch screen an arrow duplicates touch and sits
#     where the finger hides it.
#   - With navigation it is reported as AINPUT_SOURCE_TRACKBALL (CursorInputMapper.cpp, 6 counts = one step) and the
#     framework turns it into the directional keys (DPAD): focus movement, list movement, cursor movement between
#     characters. That is how BB10 uses it.
#   - The click does not come from this device but from a key of the keyboard matrix (352 → DPAD_CENTER), which
#     gives the directional keys plus a centre key.
# Change to pointer if an arrow turns out to be better.
cursor.mode = navigation
device.internal = 1
