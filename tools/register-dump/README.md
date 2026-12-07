<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->
# register-dump

A developer tool, published as is and unsupported. It reads hardware registers on a BlackBerry
Classic while stock BB10 is running, without writing anything, and compares them with expected
values. It is how the pin, regulator, serial-engine and display settings that BB10 leaves behind
were confirmed, and it is the starting point for doing the same on another BB10 phone. Nothing in
the handoff or in Android depends on it.

| File | Purpose |
|---|---|
| `device-regdump.sh` | Runs on the phone as root, fed on standard input, one stage per run |
| `regdump-compare.py` | Runs on the host (Python 3, standard library). Turns dump logs into Markdown tables with a verdict per value |
| `host-test.sh` | Host test: static checks of the on-phone script, the comparison self-test, and the on-phone script run against a fake reader |
| `fake-physmem-read.py` | Fake reader used by the host test. Never copied to a phone |

The on-phone script creates no new binary. It only calls the `peek`, `tlmm` and `ssbi` subcommands
of `physmem-read` (built in [`bb10/physmem-read`](../../bb10/physmem-read/)), which must already be at
`/var/rootdata/bb2droid/physmem-read` on the phone.

## What it will not do

- It writes to no register, no RAM and no I2C device. IMEM `0x2A03F000` is never read.
- It does not read a block whose clock is off (that stalls the bus and hangs the phone). The
  `dsi`, `mdp` and `smmu` stages re-read the clock enable and halt bits before every group of reads
  and stop if one is off. The check and the read are separate runs, so a clock that goes off in
  between is not caught: keep the screen on and untouched while those stages run.
- Registers that clear on read or trigger something (interrupt status, FIFOs, readback, triggers)
  are not on its list.
- The LM3585 backlight chip is not read over I2C; the script only asks the stock backlight service.
- `physmem-read` is executed only when its checksum equals the one you pass in `BB2DROID_REGDUMP_CKSUM` and only
  after PathTrust reports it as trusted.

## Running it

You need a root shell on the phone that accepts a script on standard input (`ssh` below stands for
whatever gives you one). Run one stage at a time.

```sh
SUM=$(cksum < bb10/physmem-read/out/physmem-read | awk '{print $1 ":" $2}')
S=tools/register-dump/device-regdump.sh
ssh <phone> 'sh -s check' < $S                        # reads no hardware; shows file, cksum, trust state
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s trust" < $S       # only if check reports untrusted; once per boot, before the first run
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s clk" < $S         # keep the screen on
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s tlmm" < $S
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s pmic" < $S
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s gsbi" < $S
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s dsi" < $S         # screen on; only if clk reported dsi=5/5
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s mdp" < $S         # screen on; only if clk reported mdp=5/5
ssh <phone> "BB2DROID_REGDUMP_CKSUM=$SUM sh -s lm3585" < $S
```

Other stages: `gsbi-ctrl` (one `GSBIn_CTRL` word each), `smmu` (MDP IOMMU contexts), `slog`
(selected lines of the stock log), `lastlog` (last 8 lines of `regdump.log` on the phone, to see
where a hung run stopped). `clk`, `gsbi`, `gsbi-ctrl`, `dsi`, `mdp` and `smmu` take a sample count
as second argument (default 5, one second apart).

Output is one value per line:

```
REGDUMP mmio 0x04700204 0x000000d9 DSIPHY.PLL_CTRL
REGDUMP ssbi 0x0c0 0x8e PM.L10_CTRL
REGDUMP GATE dsi sample=1/5 ok AHB_EN=... dsi1_m_p(b9)=1 ...
REGDUMP VERDICT dsi ok
```

Save it on the host yourself. The `slog` and `lm3585` stages copy lines from the stock log, which
can contain identifiers of your phone: read a capture before you share it, and do not commit one.

## Comparing

```sh
python3 -I tools/register-dump/regdump-compare.py <log>... [--tables <dir>] --out result.md
```

Both `REGDUMP` lines and raw `physmem-read` lines (`PHYSMEM rd ...`, `PHYSMEM ssbi ...`) are read. The
result has one table per section. Verdicts: `match`, `mismatch`, `decides` (the value settles an
open choice in the panel driver), `not in table`, `not captured`, `info`.

The display checklist (clock gates, DSI controller and PHY, MDP4, SMMU) is built into the script.

### Board tables are not included

The comparison of SoC GPIOs, PMIC pins and regulators needs whole-board tables. This repository
does not contain them. Without a table, its section only lists the values that were read. To
compare, put your own CSV files in a folder and pass it with `--tables`:

| File | Columns read |
|---|---|
| `tlmm-gpio.csv` | `gpio`, `name`, `func`, `dir` (`in`/`out`), `init_out`, `pull` (`none`/`down`/`keeper`/`up`), `drv_ma`, `irq_detect` (`level-low`, `level-high`, `edge-falling`, `edge-rising`), `applied_by` (free text) |
| `pmic-pins.csv` | `pin` (`GPIO 26` or a range `GPIO 1–7`), `name`, and per bank `vin`, `dir`, `out_buffer`, `pull`, `strength`, `function` |
| `pmic-mpp.csv` | `mpp`, `ctrl_reg` (hex), `type`, `level`, `active` (`1` to compare the row) |
| `regulators.csv` | `rail` (`L10`, `S4`, `LVS2`, ...), `microvolt` (several values separated by `/`), `on_after_stock_boot` (`yes`/`no`), `clients` (free text) |
| `gsbi.csv` | `gsbi` (1–12), `protocol` (`I2C`, `I2C + UART`, `UART(DM)`, or text starting with `unused`), `clients` (optional) |

An empty cell means "nothing expected". `gsbi.csv` falls back to
[`devices/classic/hardware/gsbi.csv`](../../devices/classic/hardware/) when the folder has none.

### Known interpretation errors

The comparison rules for PMIC regulators and serial engines were partly written from memory of the
msm-3.4 drivers and were later found to be wrong in these places. They are not fixed; every report
repeats the warning in the affected sections. Treat a `mismatch` there as "look at the raw value":

- **L24–L28 (NLDO1200).** Decoded as b4:0 voltage step with 12.5/25 mV steps. The real layout is
  b7 enable, b6 range (0 = high, 1 = low), b5:0 step; high is 0.75 V + 12.5 mV per step, low is
  0.375 V + 6.25 mV per step.
- **SMPS rails (S1–S4, S7, S8).** All decoded as advanced mode (b7:6 band). A rail in legacy mode
  uses b7 enable, b6 pull-down, b5 reference select, b4:0 step (1.5 V + 50 mV, or 0.75 V + 25 mV
  per step). The mode bit is in a TEST register bank that this tool does not read.
- **LVS2, USB_OTG, HDMI_MVS.** These are VS300 switches: the enable field is b7:6 and `0x40` means
  on. The tool tests b7 only and can report an enabled switch as off.
- **Other voltage switches.** b6 = 1 is printed as "pull-down on"; it means the pull-down is off.
  The verdict is not affected.
- **GSBI.** A bus the table marks as used is expected to have its HCLK enabled. The stock drivers
  enable HCLK only during a transfer, so an idle bus is reported as `mismatch`.
- **PMIC GPIO banks 6 and 7** are not defined by the 3.4 driver and are printed as raw data; a pin
  left with one of them selected cannot be judged.
- **SoC GPIO.** A table that describes the boot-time setup is compared with the run-time state, so
  a pin a driver reconfigured later shows as `mismatch` although both are right.

On the one phone this was run against, eleven rows (three regulators and eight serial engines)
were reported as `mismatch` because of these rules while the board tables were correct.

## Testing

```sh
sh tools/register-dump/host-test.sh
python3 -I tools/register-dump/regdump-compare.py --selftest
```

Needs `ksh`, `awk` and Python 3 on the host; no phone and no Docker. Both use small made-up tables
built into `regdump-compare.py`, so they test the comparison rules, not the board. The host's
`ksh` and `awk` are not the phone's QNX `sh` and `awk`; for that reason the on-phone script runs an
`awk` self-test of its own at the start of every stage and stops if it fails. Test output goes to
`out/work/hosttest/`.
