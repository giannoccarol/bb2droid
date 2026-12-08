# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20) touch screen: kernel input device "q20-touchscreen" (Synaptics S2716, RMI4 F12).
# Ranges the kernel announces: ABS_MT_POSITION_X/Y 0..2491, pressure 0..255, contact size 0..255, five fingers, INPUT_PROP_DIRECT.
# Android scales 0..2491 to the 720 x 720 screen. No coordinate calibration values are given.
touch.deviceType = touchScreen
touch.orientationAware = 1
device.internal = 1
# Pressure: unless stated otherwise it is raw / maximum (255), giving 0..1 (TouchInputMapper.cpp resolveCalibration).
# Note (kernel side): when a finger is down but its pressure arrives as 0, Android treats that finger as hovering
# and not as a press (MultiTouchInputMapper.cpp). The driver must report ABS_MT_PRESSURE of at least 1 while a
# finger is down.
