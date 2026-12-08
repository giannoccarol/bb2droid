<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/bb10-access.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# Root shell on BB10 from the PC

Verified 2026-12-06 on a Classic SQC100-1, OS 10.3.3.3216, connected over USB.

## Requirements

- A rooted BB10 that provides the setuid helper `/base/bin/__root` (package
  `sys.data.getroot`, mounted on `/base/bin`).
- Development Mode on: Settings > Security and Privacy > Development Mode. Without it
  `blackberry-connect` answers "Development mode is not enabled on the device" and port 22
  stays closed. The USB link gives the phone the address `169.254.0.1`.
- The BlackBerry Native SDK host tools (`blackberry-connect`) with **Java 7**. Recent Java
  releases removed the SecurityManager that these jars use, and the connection times out.

## Steps

1. Authorize your SSH key and leave the command running for as long as you work:

   ```bash
   blackberry-connect 169.254.0.1 -password <device password> -sshPublicKey ~/.ssh/id_rsa.pub
   ```

2. SSH as `devuser` with forced legacy algorithms (`tools/q20-ssh.sh` does this). BB10 runs
   OpenSSH 6.2: a modern client told only `+ssh-rsa` still negotiates ecdh and aes-gcm, and
   the phone closes the connection during key exchange.

3. Root: pipe the commands into the helper (`tools/q20-root.sh`). It reads them from stdin;
   the `-c` form gives no output.

   ```bash
   echo 'ls -l /dev/emmc' | tools/q20-root.sh
   ```

## Pathtrust

BB10 pathtrust is on. A process that descends from root can only exec binaries from trusted
paths (`/proc/boot`, `/base` and the list in `rootfs.trusted`). A binary we copy into
`/accounts/devuser` fails with "Operation not permitted", also through `on -u ... /bin/sh`.
The system `python3.2` refuses `-c` when euid is 0.

What works: start the trusted interpreter as devuser with the `Disk_Drivers` group (gid 132),
which may open the `/dev/emmc` nodes, and run a script file:

```sh
on -u 100:132 -e PYTHONHOME=/usr /base/usr/bin/python3.2 /accounts/devuser/script.py
```

`ctypes` loads `libc.so.3`, so `devctl` and the other QNX calls are reachable from Python.
`tools/emmcprobe/` is a complete example.

## Missing commands

Not on the phone: `id`, `head`, `tr`, `printf`, `hd`, `strings`, `md5`, `sha1sum`.
Available: `dd`, `cat`, `grep`, `sed`, `awk`, `find`, `cut`, `tail`, `tar`, `cksum`, `pidin`,
`use`, `fsencrypt`, `slog2info`.
