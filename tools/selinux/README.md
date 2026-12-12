<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# SELinux denial list

A developer tool for writing the device's SELinux policy
(`devices/classic/android/device/sepolicy/`). Unsupported, and not needed to run Android.

`denials.sh` runs on the phone and prints what the policy does not allow, deduplicated: one
line per source domain, target type, class and permission set, with its count, from the kernel
log and from logcat. For targets too wide to act on (`sysfs`, `proc`, unlabelled properties)
and for sources that should not appear (`init`, `su`, `kernel`) it adds the file name, path or
property. It ends with the number of processes per domain and the processes in the `su` and
`init` domains.

It is read-only: it reads the two logs and the process list and changes nothing on the phone.
It needs root (the kernel log).

```sh
tools/host-run/serial-cmd.sh tools/selinux/denials.sh 300      # the dev flavour's serial root shell
adb shell su root sh -s < tools/selinux/denials.sh             # or adb, in a userdebug image
```

Both contact the phone.

Collect soon after a full boot, and after using each feature once: the kernel log is a ring and
logcat rotates, so the denials of the first seconds are the first to go, and a denial is logged
only when the access happens. While the phone is permissive (`androidboot.selinux=permissive`,
or a permissive domain) the lines say what an enforcing policy would refuse.

The output has no key or touch events. The detail section has file paths and command names:
read it before you store it or attach it to an issue (an app's package name can be part of a
path).

How the list is used, and how the phone gets from permissive to enforcing:
[`docs/security.md`](../../docs/security.md), "Moving to enforcing".

## Test

```sh
sh tools/selinux/hosttest/run.sh
```

Runs `denials.sh` on two made-up logs under `sh` and, when present, `ksh`, `dash` and `mksh`,
and compares the output with the expected text in the script. Needs no phone.
