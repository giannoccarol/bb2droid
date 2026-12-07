<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# BlackBerry Classic: hardware tables

Board facts of the BlackBerry Classic (SQC100-1, Qualcomm MSM8960 with PM8921/PM8922 power
management) in plain tables. They are reference data: the kernel board files under
`kernel/msm8960/patches` carry their own copies of the values they use, and the tables exist so
that those values can be read, checked and compared when porting to a related phone. Addresses
are physical and hexadecimal; "SoC GPIO" is a pin of the MSM8960, "PMIC GPIO" a pin of the
power-management chip; supplies are named by PMIC regulator (L = LDO, LVS = voltage switch).

The CSV files have no licence header because a comment line would break CSV readers; they are
covered by the repository licence (Apache-2.0) like the rest of this folder.

## `memory-map.csv`: physical RAM map

The 2 GiB of RAM from `0x80000000` to `0xffffffff`, as BB10 divides it.

| Column | Meaning |
|---|---|
| `start`, `end` | first and last byte of the range |
| `size_mib` | size in MiB, rounded |
| `kind` | `sysram`: ordinary BB10 memory, free for Linux once BB10 has stopped. `keep`: never given to Linux (other processors, TrustZone, boot records). `trace`: preserved memory, which survives a reset; only the handoff's own records and the Linux RAM console live there |
| `name` | the name BB10 gives the range, with a short explanation |
| `linux` | `bank 1`, `bank 2`: the two ranges the boot parameters hand to Linux (753 MiB at `0x90000000`, 1024 MiB at `0xc0000000`) |

What the boot parameters need, and what holds for the model, is: the two Linux banks, the
fixed blocks below `0x90000000` (shared memory, modem, audio DSP, TrustZone), and the reset
record, preserved memory, ring buffers and dump page at the top of the first gigabyte. The
exact ends of the boot records and of the BB10 boot image (`0x8029eac4`, `0x81cc5000`) and the
start of the unnamed range (`0x86433000`) follow the size of the BB10 boot image; they were
observed with BB10 10.3.3 and Linux does not depend on them, because it uses nothing below
`0x90000000`. Check them with `tools/ram-map` on another OS version.

Consumer: `kernel/msm8960/make-atags.py` holds the same map built in and its `selftest`
compares the range boundaries and the `sysram` names with this file (columns `start`, `end`,
`name`; a name beginning with `sysram` must be exactly the ranges Linux may use). The payload's
address checks (`bb10/payload/make-payload.py`) use the same boundaries as constants.

## `keymap.csv`: keyboard matrix

| Column | Meaning |
|---|---|
| `row`, `col` | position in the keypad matrix scanned by the PMIC keypad controller (6 drive rows, 8 sense columns) |
| `label` | what is printed on the key |
| `linux_key` | Linux input key code suggested for it |
| `layout` | `default`, or `alternate` for the one position that differs in the phone's second matrix variant |

The drive and sense lines are taken to be PMIC GPIO 9–14 (rows 0–5) and PMIC GPIO 1–8 (columns
0–7), the usual wiring of this keypad controller; that assignment was not measured. The key
codes actually reported are decided by the kernel board file and the Android key layout in
`devices/classic/android/device`. No program reads this file.

## `gsbi.csv`: serial engines

The twelve GSBI serial-engine blocks of the SoC and what the board connects to each.

| Column | Meaning |
|---|---|
| `gsbi` | block number, 1–12; for I2C it is also the bus number |
| `base` | register base address |
| `protocol` | `I2C`, `UART(DM)`, `I2C + UART`, or text beginning with `unused` |
| `pins` | SoC GPIO numbers and the pin function that selects the engine |
| `irq_gic_spi` | shared peripheral interrupt number of the engine at the interrupt controller |
| `clients` | what is attached |

Consumer: `tools/register-dump/regdump-compare.py` (columns `gsbi`, `protocol`, `clients`).

## `i2c-devices.csv`: I2C parts

| Column | Meaning |
|---|---|
| `bus` | GSBI / I2C bus number |
| `addr_7bit` | 7-bit address; empty where it is not known |
| `device` | the part |
| `irq` | interrupt pin |
| `other_pins` | reset, enable and similar pins |
| `supply` | regulators that power it, with voltage where known |
| `note` | board revisions and open points |

No program reads this file.

## `charge-limits.tsv`: charger and battery limits

Tab-separated, `#` comment lines at the top. One row per field of the Linux 3.4 charger
(`pm8921_charger_platform_data`), battery monitor, fuel gauge (`max17042_platform_data`) and
related settings.

| Column | Meaning |
|---|---|
| `struct`, `field` | where the value goes |
| `value`, `unit` | the value for Linux; units are mV, mA, degC, min, ms, uOhm, uV, uA, mAh, mOhm, `bool`, `enum` or `raw` (register value) |
| `origin` | `bb10`: the limit BB10 runs this phone with. `bb10-register`: the same limit rounded to what the charger register can hold. `chosen`: BB10 has no counterpart; a conservative value was picked |

These are safety limits for a lithium battery: maximum charge voltage 4350 mV, charging only
between the cold and hot thresholds, reduced current when cool or warm. Do not raise them.
No program reads this file; the values are compiled into the battery board file of the kernel.

## `charge-limits.batt-therm.tsv`: battery thermistor curve

Tab-separated, `#` comment lines at the top; 168 rows from −50 °C to 130 °C.

| Column | Meaning |
|---|---|
| `degC` | battery temperature |
| `R_ohm` | thermistor resistance at that temperature |
| `mV` | voltage at the PMIC's battery-temperature input with the 1800 mV reference, from `R = mV × 73200 / (1800 − mV) − 11000` |

The kernel's battery-temperature conversion table is this curve; without it the charger cannot
apply the temperature limits above. No program reads the file itself.
