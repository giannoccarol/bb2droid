## What this changes and why

<!-- What the change does and the reason for it. Link the issue: "Fixes #123" or "Refs #123". -->

## Device testing

Choose one and delete the other.

- [ ] **Tested on a device.** Model and BB10 version: ... bb2droid commit tested: ... What I did and saw: ... The log is attached, with identifiers removed.
- [ ] **Not tested on a device.** I understand it is merged only after the maintainer has verified it on hardware.

## Host tests run

<!-- The commands you ran and their last line, or why a test could not be run. -->

## Checklist

- [ ] Every commit ends with `Signed-off-by` in my own name and address (`git commit -s`), certifying the [Developer Certificate of Origin](https://developercertificate.org/).
- [ ] The host tests of every component I touched pass.
- [ ] New files start with `SPDX-License-Identifier` and `Copyright The bb2droid Authors`; adapted files keep their original notices.
- [ ] This adds no dependency, or it adds the dependency's entry to `THIRD-PARTY-NOTICES.md`.
- [ ] Kernel changes are new patches at the end of the series, exported with `git format-patch`; no patch file was edited by hand.
- [ ] Nothing here contains firmware, binary blobs, keys, build outputs, or a serial number, IMEI, PIN, MAC address, network name or account name. That includes attached logs and this text.
- [ ] Documentation and `CHANGELOG.md` are updated where a user would notice the change.
- [ ] Everything is in English.
