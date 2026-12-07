<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# BB10-side profile of the Classic

Values the tools under `bb10/` need that hold for the BlackBerry Classic (SQC100-1) on BB10
10.3.3.3216 and for nothing else. The builds read this folder when `DEVICE` is `classic`, which
is the default. [`devices/_template`](../../_template/) is the empty skeleton for another phone.

| File | Read by | Contents |
|---|---|---|
| `device-profile.h` | `bb10/common/toolio.h`, `bb10/preserved-memory`, `bb10/loader` | TrustZone RAM, the KPSS timer block, the preserved-memory region and its unused tail, the blob floor, the four ranges a handoff blob never writes, the three windows of the stock SCM buffer |
| `payload-policy.py` | `bb10/payload/make-payload.py` | RAM bounds, the same deny ranges, tail and windows, the stock log ring, the two memory banks given to Linux |
| `tzwdt-firmware-profile.h` | `bb10/tz-watchdog-state` | Size, SHA-256 and internal offsets of the stock `bide-msm8x60` and `trustzone-msm8x60` |

`device-profile.h` and `payload-policy.py` state the same memory policy for two languages. The
self-test of `make-payload.py` and the loader's host tests compare them.

Device values that are not in this folder yet, because they are woven into code or tests:

- `bb10/payload/payload/payload.h`: `KPSS_BASE` and the register offsets of the timer block
  (the payload's static checks expect exactly that address in the machine code).
- `bb10/payload/static-checks.py`: its own list of pages that must not appear in the template.
- `bb10/payload/build.sh` and `bb10/loader/build.sh`: the address patterns their static checks
  search for.
- `bb10/loader/make-boot-bundle.sh` and `pack-bundle.py`: the load addresses of the kernel
  (`0x92000000`), the ATAG list (`0x90000100`) and the default ramdisk address.
- `bb10/physmem-read`: the register addresses behind its subcommands (TLMM, SSBI, clocks).
- `bb10/boot-chooser`: the default reservation addresses in `settings.example`, the panel and
  PMIC steps of the handoff flow.
- Host tests: fake memory maps and expected addresses.
