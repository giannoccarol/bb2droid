<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# bluetooth-hci

A developer tool, not part of the Android image. `bt-hci` talks HCI (H4) to
the phone's BCM4334 Bluetooth core over the UART (`/dev/ttyHSL1`) with no
kernel Bluetooth stack and no `hciattach`: reset, read the controller's
version and name, download a Broadcom patchram file, change the baud rate, run
an inquiry. It is meant for the busybox shell of the test kernel configuration
(`q20_android_test_defconfig`), to check the UART, the `BT_EN` rfkill switch
and the patch download before Android's own Bluetooth stack is involved. Both
Android configurations have the Bluetooth UART driver; only the test
configuration has that shell. The
device address and remote addresses are never printed.

| File | What it is |
|---|---|
| `bt-hci.c` | the tool (options and exit codes at the top of the file) |
| `build.sh` | static armhf build in the `bb2droid-kernel-build` Docker image, result in `out/` |
| `fake-bcm.py` | a fake controller on a pty |
| `host-test.sh` | runs the tool against the fake controller in the same image |

## Build

    sh tools/bluetooth-hci/build.sh

Needs the Docker image made by `kernel/msm8960/build.sh` and network access
(the container installs an armhf cross compiler).

## Test

    sh tools/bluetooth-hci/host-test.sh [patch.hcd]

No phone is involved. The patchram file of the BCM4334 belongs to the phone's
own system software and is not in this repository. Give your copy as the
argument or in `BT_HCD` to have the download compared with it byte for byte;
without one the test says that this comparison is skipped and uses a made-up
three-record patch. The test passes when the first two runs end with
`RESULT ok` and `patch matches the file`, and the third (no controller) ends
with exit status 4.
