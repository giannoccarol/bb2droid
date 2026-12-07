<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Security policy

## Supported versions

There is no release yet. Until the first one, only the `main` branch is supported.

| Version | Supported |
|---|---|
| `main` | Yes |
| anything else | No |

Once releases exist, the latest release and `main` are supported; this table will say so.

## Reporting a vulnerability

Report privately through GitHub's private vulnerability reporting:

1. Open the [Security tab](https://github.com/meowingwhitey/bb2droid/security) of the
   repository.
2. Choose **Report a vulnerability**
   ([direct link](https://github.com/meowingwhitey/bb2droid/security/advisories/new)).
3. Fill in the form. Only you and the maintainer can read the report.

Do not open a public issue, discussion or pull request for a vulnerability, and do not attach
exploit details to an existing one. Issues are public the moment they are filed.

## What to report here

Report a problem privately when it lets someone do what they should not be able to do and it
is not already documented. Examples:

- The installer, the boot chooser or a build or fetch script can be made to run code, write
  outside the places it documents, or accept a file whose checksum does not match.
- A check that protects the phone can be bypassed: the loader's or payload's refusals, the
  memory ranges a handoff must never write, the SD-card target checks.
- A way into the phone or its data that [docs/security.md](docs/security.md) does not list.
- A way to make bb2droid write to the BB10 boot areas or the modem calibration data.
- A published release asset that differs from what its tag builds, or that contains a secret.
- A secret or a personal identifier that was committed to the repository or attached to an
  issue.

## What is already known

bb2droid in its present state lowers the security of the phone on purpose and in the open.
[docs/security.md](docs/security.md) lists the known weaknesses, such as a debug build signed
with test keys, SELinux in permissive mode, an open root shell in the development image and
unencrypted user data. Each is tracked as a public issue.

These are not vulnerabilities to report privately. If you want to work on one, comment on its
issue. If you found a consequence of one that the page does not describe, a normal issue is
the right place.

Vulnerabilities in LineageOS, the Android Open Source Project, the Linux kernel base tree or
BB10 itself belong to those projects. Tell us as well when bb2droid's own patches or
configuration make such a problem reachable or worse.

## What to include

- The commit or release you looked at, and the file and function or script concerned.
- What an attacker needs: physical access, USB, the same network, an installed app, a crafted
  file.
- What they gain.
- Steps to reproduce, or a proof of concept, and whether you ran it on a phone (model and BB10
  version) or only reasoned from the code.
- A suggested fix, if you have one.

Remove serial numbers, IMEI, PIN, MAC addresses, network names and account names from
anything you attach, as described in [CONTRIBUTING.md](CONTRIBUTING.md).

## What to expect

bb2droid is maintained by one person in their spare time. Reports are handled on a best-effort
basis; there is no promised response time and no bounty.

- The maintainer acknowledges the report in the private advisory and may ask questions there.
- If it is accepted, the fix is prepared privately where that is practical, released, and the
  advisory is published with credit to you unless you ask otherwise.
- If it is declined, for example because it is a documented weakness, you are told why.
- You are free to publish your findings once a fix is released, or after telling the
  maintainer that you intend to if no fix is coming.
