# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20) optical trackpad, key side: kernel input device "q20-trackpad-keys" (kernel patch 0196, upstream 0151).
# In keys mode the kernel sends one arrow key press and release per step of the trackpad on this device; the key
# layout q20-trackpad-keys.kl makes them DPAD_UP, DPAD_DOWN, DPAD_LEFT and DPAD_RIGHT. The click stays a key of
# the keyboard (PM8922_keypad, 352 -> DPAD_CENTER).
# Part of the phone, not an external keyboard: its keys do not wake the screen (EventHub.cpp, KeyboardInputMapper).
# It is not the built-in keyboard (PM8922_keypad.idc is).
device.internal = 1
