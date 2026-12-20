<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# hardening (optional)

A developer tool, published as it is and not supported. bb2droid does not need it and does not
run it. It exists because a rooted BB10 phone is easier to attack than a stock one, and the
boot chooser adds one more thing that runs as root at boot.

`harden.sh` runs on the phone under BB10, as root, one step at a time. It assumes the layout
of the root method the project was developed with: every `/var/addons/*/init/start.sh` is run
as root at boot. If your phone is rooted differently, read the script before using it.

```sh
<ssh> 'sh -s status'      < tools/hardening/harden.sh
<ssh> 'sh -s lock-addons' < tools/hardening/harden.sh
```

`<ssh>` is your own way of running a root shell command on the phone.

| Step | Changes on the phone | Undo |
|---|---|---|
| `status` | nothing. Prints the permissions of `/var`, `/var/addons`, the start scripts and `/var/rootdata`, the authentication and address lines of `/var/etc/ssh/sshd_config`, and the listening TCP ports | |
| `lock-addons` | `/var/addons` and everything below it: owner `0:0`, write permission removed for group and others | `undo-addons` (writable by all again) |

`lock-addons` and `undo-addons` write a line to `/var/rootdata/bb2droid-hardening/harden.log`
(folder mode 700); `lock-addons` also keeps a listing of the permissions it found in
`addons.before` there.

`lock-addons` does not help if `/var` itself is writable by others; `status` shows it.

`lock-addons` has been applied on one phone, and the boot chooser has started Android on that
phone with `/var/addons` locked (2026-12-20). `undo-addons` has not been recorded on a phone.

## Not included

- A restriction of the SSH server (keys only, root only from the USB network). `status` shows
  the present settings and changes nothing. A tested sshd restriction is future work. (The one
  phone above has an SSH server that takes keys only and listens on the USB network address
  only; this script did not set that.)
- The script does not remove or restrict the root helpers your root method installed, does not
  change file permissions of that root method's own files, and does not touch the boot areas
  or modem calibration.
