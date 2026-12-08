# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20) keyboard: kernel input device "PM8922_keypad".
# It is the keyboard attached to the phone. dumpsys input shows it as "built-in keyboard".
keyboard.builtIn = 1
# Pinned as an internal device (not relying on the bus type; EventHub.cpp). Keys of a built-in keyboard wake the
# screen only when they carry the WAKE flag in the key layout.
device.internal = 1
