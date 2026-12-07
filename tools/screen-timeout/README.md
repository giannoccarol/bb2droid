<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# screen-timeout

A developer tool, published as it is and not supported.

`keepon.sh` runs on the phone under BB10, as root, and lengthens the screen timeout (the same
setting as Settings → Display → Screen Timeout, but beyond the values the Settings app offers),
then restores it. The display only shows the Linux picture if the screen is on at the moment of
the handoff; when a handoff is driven step by step from a computer (`tools/host-run`), the
normal timeout can expire first. The boot chooser does not need this.

    <ssh> 'sh -s status'  < tools/screen-timeout/keepon.sh
    <ssh> 'sh -s on'      < tools/screen-timeout/keepon.sh
    <ssh> 'sh -s off'     < tools/screen-timeout/keepon.sh

`<ssh>` stands for your own way of running a root shell command on the phone with the script
on standard input. The script writes one attribute of one PPS object and keeps the previous
value in `/var/rootdata/bb2droid-screen-timeout/prev`; `off` restores it and removes the file. Output
lines start with `KEEPON`. The header of the script explains the limits it enforces.

A lit screen for hours drains the battery and, with a static picture, wears the panel: turn it
`off` when you are done.
