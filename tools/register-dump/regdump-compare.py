#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Compares a register dump with expected values (host side, Python 3 standard library only).

Reads the output of device-regdump.sh (or a raw physmem-read log) and prints Markdown tables with one
verdict per value: match, mismatch, decides, not in table, not captured, info.

  python3 -I regdump-compare.py LOG [LOG...] [--tables DIR] [--out FILE]
  python3 -I regdump-compare.py --selftest
  python3 -I regdump-compare.py --make-fake OUT.json [--variant 474|431] [--inject]

Two kinds of expectation:
  - the display checklist (clock gates, DSI controller and PHY, MDP4, SMMU), built into this file;
  - board tables (SoC GPIO, PMIC pins, regulators, GSBI). The whole-board tables are not part of
    the repository. Supply your own in a folder given with --tables; the README lists the file
    names and columns. Without a table its section only lists the values read.

Lines read:
  REGDUMP mmio 0x04700204 0x000000d9 <label>           REGDUMP ssbi 0x0c0 0x8e <label>
  PHYSMEM rd 0x00801610 GPIO_CFG97 = 0x000002c0       PHYSMEM ssbi 0x2b1 reg = 0xc6 status=0
  REGDUMP GATE|VERDICT|REFUSED|FAIL|text ...
When an address appears more than once the last value is used and the address is listed separately.
The phone is never contacted.
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Table key -> file name looked up in the --tables folder.
TABLE_FILES = {"tlmm": "tlmm-gpio.csv", "pmic_pins": "pmic-pins.csv", "pmic_mpp": "pmic-mpp.csv",
               "regulators": "regulators.csv", "gsbi": "gsbi.csv"}
# The serial-engine table is published with the device profile and is used when --tables has none.
DEFAULT_TABLES = {"gsbi": HERE.parents[1] / "devices" / "classic" / "hardware" / "gsbi.csv"}
TABLES = {}


def _rows(header, *lines):
    names = header.split(",")
    return [dict(zip(names, line.split(","))) for line in lines]


# Small made-up tables for the self-test and the host test. They exercise every comparison rule
# and are not a description of the board.
FIXTURE = {
    "tlmm": _rows("gpio,name,func,dir,init_out,pull,drv_ma,irq_detect,applied_by",
                  "0,MDP_VSYNC,1,in,,none,2,,",
                  "97,LCD reset,0,out,1,down,8,,"),
    "pmic_pins": _rows("pin,name,dir,vin,pull,out_buffer,strength,function",
                       "GPIO 1\u20137,keypad sense,,,,,,normal",
                       "GPIO 26,card detect,,,up-30uA,,,"),
    "pmic_mpp": _rows("mpp,ctrl_reg,type,level,active", "12,0x04,digital-in,1,1"),
    "regulators": _rows("rail,microvolt,on_after_stock_boot,clients",
                        "L10,2200000,yes,panel",
                        "S4,1800000,yes,1.8 V logic"),
    "gsbi": _rows("gsbi,protocol,clients",
                  "1,unused,", "2,I2C,", "3,I2C,", "4,I2C,", "5,unused,", "6,UART(DM),", "7,unused,",
                  "8,I2C + UART,", "9,I2C + UART,", "10,I2C,", "11,I2C,", "12,I2C,"),
}

# Decode rules known to be wrong; they are stated in every report so a mismatch is not over-read.
KNOWN_DECODE_ERRORS = (
    "**Known decode errors in this section:** L24-L28 (NLDO1200) use b6 as range and b5:0 as vprog "
    "(high 0.75 V + 12.5 mV, low 0.375 V + 6.25 mV per step), not the layout assumed here; SMPS rails "
    "are all decoded as advanced mode, although a rail in legacy mode uses b7 enable, b5 vref select, "
    "b4:0 vprog; LVS2, USB_OTG and HDMI_MVS are VS300 switches whose enable field is b7:6 with 0x40 "
    "meaning on; for the other switches b6 = 1 means the pull-down is off, not on.")
KNOWN_GSBI_ERROR = (
    "**Known rule error:** a bus the table marks as used is expected to have HCLK enabled, but the "
    "stock drivers enable HCLK only during a transfer, so `mismatch` on an idle bus is normal.")

OK, BAD, DECIDE, EXTRA, MISSING, INFO = "match", "mismatch", "decides", "not in table", "not captured", "info"


# ---------------------------------------------------------------- reading logs

class Dump:
    def __init__(self):
        self.mmio = {}
        self.ssbi = {}
        self.changed = {}
        self.gates = []
        self.events = []
        self.text = []
        self.bad_values = []

    def put(self, space, addr, value):
        table = self.mmio if space == "mmio" else self.ssbi
        if addr in table and table[addr] != value:
            self.changed.setdefault((space, addr), [table[addr]]).append(value)
        table[addr] = value


_HEX = re.compile(r"^0x[0-9a-fA-F]+$")


def parse_logs(paths):
    dump = Dump()
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            parse_line(dump, line.strip())
    return dump


def parse_line(dump, line):
    f = line.split()
    if len(f) >= 4 and f[0] == "REGDUMP" and f[1] in ("mmio", "ssbi"):
        if _HEX.match(f[2]) and _HEX.match(f[3]):
            dump.put(f[1], int(f[2], 16), int(f[3], 16))
        else:
            dump.bad_values.append(line)
    elif len(f) >= 3 and f[0] == "REGDUMP" and f[1] == "GATE":
        dump.gates.append(f[2:])
    elif len(f) >= 2 and f[0] == "REGDUMP" and f[1] in ("VERDICT", "REFUSED", "FAIL"):
        dump.events.append(line[len("REGDUMP "):])
    elif len(f) >= 2 and f[0] == "REGDUMP" and f[1] == "text":
        dump.text.append(line[len("REGDUMP text "):])
    elif len(f) >= 6 and f[0] == "PHYSMEM" and f[1] in ("rd", "ssbi") and _HEX.match(f[2]) and "=" in f[3:]:
        value = f[f.index("=", 3) + 1] if f.index("=", 3) + 1 < len(f) else ""
        if _HEX.match(value):
            dump.put("mmio" if f[1] == "rd" else "ssbi", int(f[2], 16), int(value, 16))
        elif value.startswith("FAULT"):
            dump.bad_values.append(line)
        # anything else (a redacted value, for instance) is dropped.


# ---------------------------------------------------------------- report helpers

class Report:
    def __init__(self):
        self.sections = []
        self.counts = {}

    def section(self, title, note=""):
        self.sections.append({"title": title, "note": note, "rows": []})

    def row(self, item, addr, got, expect, verdict, where=""):
        self.sections[-1]["rows"].append((item, addr, got, expect, verdict, where))
        self.counts[verdict] = self.counts.get(verdict, 0) + 1

    def verdicts(self, title_part):
        return {r[0]: r[4] for s in self.sections if title_part in s["title"] for r in s["rows"]}

    def render(self):
        out = ["# Register dump comparison", ""]
        order = [OK, BAD, DECIDE, EXTRA, MISSING, INFO]
        out.append("| " + " | ".join(order) + " |")
        out.append("|" + "---|" * len(order))
        out.append("| " + " | ".join(str(self.counts.get(k, 0)) for k in order) + " |")
        out.append("")
        for s in self.sections:
            out.append("## " + s["title"])
            out.append("")
            if s["note"]:
                out.append(s["note"])
                out.append("")
            if s["rows"]:
                out.append("| item | address | value read | expected | verdict | where it matters / note |")
                out.append("|---|---|---|---|---|---|")
                for r in s["rows"]:
                    out.append("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |")
                out.append("")
        return "\n".join(out) + "\n"


def h(value, width=8):
    return "-" if value is None else f"0x{value:0{width}x}"


def bits(value, hi, lo):
    return (value >> lo) & ((1 << (hi - lo + 1)) - 1)


def load_tables(directory):
    """Reads the tables found in a folder. A table that is not there stays None."""
    found = {}
    for key, name in TABLE_FILES.items():
        path = Path(directory) / name if directory else None
        if path is None or not path.is_file():
            path = DEFAULT_TABLES.get(key)
        if path is not None and path.is_file():
            with open(path, newline="", encoding="utf-8") as fh:
                found[key] = list(csv.DictReader(fh))
        else:
            found[key] = None
    return found


def use_tables(tables):
    TABLES.clear()
    TABLES.update(tables)


def table(key):
    return TABLES.get(key) or []


def absent(key):
    """Note for a section whose table was not supplied."""
    if TABLES.get(key) is not None:
        return ""
    return f"**No {TABLE_FILES[key]} was supplied (--tables), so nothing is compared here; values are listed as read.** "


def is_yes(text):
    return text.strip().lower() in ("yes", "y", "1", "true")


def gsbi_used(protocol):
    return bool(protocol.strip()) and not protocol.strip().lower().startswith("unused")


# ---------------------------------------------------------------- display

DSI = 0x04700000
MDP = 0x05100000
PHY_TIMING = {
    "474": [0x85, 0x1E, 0x14, None, 0x43, 0x4C, 0x18, 0x21, 0x22, 0x03, 0x04, 0xA0],
    "431": [0x7B, 0x1B, 0x12, None, 0x40, 0x49, 0x17, 0x1E, 0x1E, 0x03, 0x04, 0xA0],
}
# Values traced from the stock display driver. None marks a slot stock never writes, so there is no expected value.
PHY_PLL = {1: {"474": 0xD9, "431": 0xAE}, 2: 0x71, 3: 0xDA, 5: 0x40, 6: 0x03, 7: 0x62, 8: 0x01, 9: 0x0F,
           10: 0x03, 11: 0x00, 12: 0x00, 13: 0x00, 14: 0x00, 16: 0x00, 17: 0x20, 18: 0x00, 19: 0x01}


def eq(expect, mask=0xFFFFFFFF, where=""):
    def check(v):
        return f"{expect:#x}", OK if (v & mask) == expect else BAD, where
    return check


def alt(table, mask=0xFF, where=""):
    """A verdict that depends on the value. table: {value: meaning}."""
    def check(v):
        expect = " / ".join(f"{k:#x} → {name}" for k, name in table.items())
        hit = table.get(v & mask)
        return expect, (DECIDE if hit else BAD), (f"**{hit}**. {where}" if hit else f"value not in the list. {where}")
    return check


def info(describe, where=""):
    def check(v):
        return "-", EXTRA, f"{describe(v) if describe else ''} {where}".strip()
    return check


def decide(describe, where=""):
    def check(v):
        return "-", DECIDE, f"{describe(v)}. {where}"
    return check


def display_checks():
    c = []
    add = lambda addr, name, fn: c.append((addr, name, fn))
    # --- PHY PLL
    add(DSI + 0x200, "DSIPHY_PLL_CTRL_0", info(lambda v: f"PLL enable(b0)={v & 1}", "pll[0]"))
    for i in range(1, 20):
        addr, name = DSI + 0x200 + 4 * i, f"DSIPHY_PLL_CTRL_{i}"
        e = PHY_PLL.get(i)
        if isinstance(e, dict):
            add(addr, name, alt({e["474"]: "474 MHz", e["431"]: "431 MHz"}, where="clk_rate, selects the PHY timing table (q20_lcd58807_panel.c)"))
        elif e is None:
            add(addr, name, info(None, f"slot the stock driver never writes: replaces the assumed pll[{i}]"))
        else:
            add(addr, name, eq(e, 0xFF, f"pll[{i}]"))
    add(DSI + 0x280, "DSIPHY_PLL_STATUS", info(lambda v: f"PLL ready(b0)={v & 1}"))
    # --- PHY timing: which of the two tables
    for i in range(12):
        a, b = PHY_TIMING["474"][i], PHY_TIMING["431"][i]
        addr, name = DSI + 0x440 + 4 * i, f"DSIPHY_TIMING_CTRL_{i}"
        if a is None:
            add(addr, name, info(None, "slot the stock driver never writes: timing[3]"))
        elif a == b:
            add(addr, name, eq(a, 0xFF, f"timing[{i}]"))
        else:
            add(addr, name, alt({a: "474 MHz table", b: "431 MHz table"}, where=f"timing[{i}]"))
    add(DSI + 0xC0, "CLKOUT_TIMING_CTRL", alt({0x41C: "474 MHz", 0x41B: "431 MHz"}, 0xFFFF, "t_clk_post/pre"))
    add(DSI + 0x470, "DSIPHY_CTRL_0", alt({0x4F: "value traced from stock", 0x5F: "CAF example value"}, where="ctrl[0]"))
    add(DSI + 0x474, "DSIPHY_CTRL_1", info(None, "ctrl[1]"))
    add(DSI + 0x478, "DSIPHY_CTRL_2", info(None, "ctrl[2]"))
    add(DSI + 0x47C, "DSIPHY_CTRL_3", eq(0x10, 0xFF, "ctrl[3]"))
    add(DSI + 0x480, "DSIPHY_STRENGTH_CTRL_0", eq(0xFF, 0xFF, "strength[0]"))
    add(DSI + 0x484, "DSIPHY_STRENGTH_CTRL_1", info(None, "strength[1]"))
    add(DSI + 0x488, "DSIPHY_STRENGTH_CTRL_2", eq(0x06, 0xFF, "strength[2]"))
    add(DSI + 0x500, "DSIPHY_REGULATOR_CTRL_0", eq(0x03, 0xFF, "regulator[0]"))
    for i in (1, 2, 3):
        add(DSI + 0x500 + 4 * i, f"DSIPHY_REGULATOR_CTRL_{i}", info(None, f"replaces the assumed regulator[{i}]"))
    add(DSI + 0x510, "DSIPHY_REGULATOR_CTRL_4", eq(0x20, 0xFF, "regulator[4]"))
    for ln in range(4):
        base = DSI + 0x300 + 0x40 * ln
        add(base + 0x00, f"DSIPHY_LN{ln}_CFG0", eq(0x80, 0xFF, "fixed value in the 3.4 mipi_dsi_lane_cfg"))
        add(base + 0x04, f"DSIPHY_LN{ln}_CFG1", eq(0x45, 0xFF, ""))
        add(base + 0x08, f"DSIPHY_LN{ln}_CFG2", info(None))
        add(base + 0x0C, f"DSIPHY_LN{ln}_TEST_DATAPATH", info(None))
        add(base + 0x14, f"DSIPHY_LN{ln}_TEST_STR0", eq(0x01, 0xFF, ""))
        add(base + 0x18, f"DSIPHY_LN{ln}_TEST_STR1", eq(0x66, 0xFF, ""))
    add(DSI + 0x400, "DSIPHY_LNCK_CFG0", eq(0x40, 0xFF, ""))
    add(DSI + 0x404, "DSIPHY_LNCK_CFG1", eq(0x67, 0xFF, ""))
    add(DSI + 0x408, "DSIPHY_LNCK_CFG2", info(None))
    add(DSI + 0x40C, "DSIPHY_LNCK_TEST_DATAPATH", info(None))
    add(DSI + 0x414, "DSIPHY_LNCK_TEST_STR0", eq(0x01, 0xFF, ""))
    add(DSI + 0x418, "DSIPHY_LNCK_TEST_STR1", eq(0x88, 0xFF, ""))
    # --- DSI controller
    def dsi_ctrl(v):
        ok = bits(v, 2, 2) == 1 and bits(v, 7, 4) == 0x3
        return "cmd mode(b2)=1, lanes(b7:4)=0x3", OK if ok else BAD, \
            f"enable(b0)={v & 1} video(b1)={bits(v, 1, 1)} cmd(b2)={bits(v, 2, 2)} lanes={bits(v, 7, 4):#x}. mipi.mode, lane count"
    add(DSI + 0x00, "DSI_CTRL", dsi_ctrl)
    add(DSI + 0x38, "COMMAND_MODE_DMA_CTRL",
        decide(lambda v: f"LP transmit bit(b26)={bits(v, 26, 26)}", "LP or HS for the init commands (the panel driver assumes LP)"))
    def mdp_ctrl(v):
        return "bit3:0 = 8 (RGB888)", OK if bits(v, 3, 0) == 8 else BAD, f"dst_format={bits(v, 3, 0)}. mipi.dst_format, rgb_swap, interleave_max"
    add(DSI + 0x3C, "COMMAND_MODE_MDP_CTRL", mdp_ctrl)
    def dcs_ctrl(v):
        ok = bits(v, 7, 0) == 0x2C and bits(v, 15, 8) == 0x3C
        return "start 0x2c, continue 0x3c", OK if ok else BAD, \
            f"wr_mem_start={bits(v, 7, 0):#x} continue={bits(v, 15, 8):#x} insert_dcs(b16)={bits(v, 16, 16)}. mipi.wr_mem_*, insert_dcs_cmd"
    add(DSI + 0x40, "COMMAND_MODE_MDP_DCS_CMD_CTRL", dcs_ctrl)
    add(DSI + 0x54, "COMMAND_MODE_MDP_STREAM0_CTRL", alt({0x08710039: "same as the value 3.4 writes"}, 0xFFFFFFFF, "stream setup"))
    add(DSI + 0x58, "COMMAND_MODE_MDP_STREAM0_TOTAL", eq(0x02D002D0, where="720x720"))
    def trig(v):
        te, mdp_t, dma_t = bits(v, 31, 31), bits(v, 6, 4), bits(v, 2, 0)
        ok = te == 0 and mdp_t == 0 and dma_t == 4
        return "te_sel 0, mdp NONE(0), dma SW(4)", OK if ok else BAD, \
            f"te_sel(b31)={te} mdp_trigger(b6:4)={mdp_t} dma_trigger(b2:0)={dma_t}. mipi.te_sel, mdp_trigger, dma_trigger (assumed in the panel driver)"
    add(DSI + 0x80, "TRIG_CTRL", trig)
    add(DSI + 0xA8, "LANE_CTRL", decide(lambda v: f"clock lane forced HS(b28)={bits(v, 28, 28)}", "force_clk_lane_hs"))
    add(DSI + 0xAC, "LANE_SWAP_CTRL", eq(0, 0x7, "mipi.dlane_swap"))
    add(DSI + 0xC8, "EOT_PACKET_CTRL",
        decide(lambda v: f"tx_eot_append(b0)={v & 1} rx_eot_ignore(b4)={bits(v, 4, 4)}", "mipi.tx_eot_append (the panel driver assumes TRUE)"))
    add(DSI + 0x118, "DSI_CLK_CTRL", info(None, "3.4 writes 0x23f (or 0x33f). Not on the checklist"))
    # --- MDP
    add(MDP + 0x000, "MDP_VERSION", info(None, "MDP hardware revision. Not on the checklist"))
    add(MDP + 0x038, "DISP_INTF_SEL", decide(lambda v: f"primary DSI cmd(b7)={bits(v, 7, 7)} raw {v:#x}", "interface"))
    add(MDP + 0x0A0, "DSI_CMD_MODE_ID_MAP", alt({0x10: "same as the 3.4 value"}, 0xFFFFFFFF, "stream map"))
    add(MDP + 0x0A4, "DSI_CMD_MODE_TRIGGER_EN", alt({0x00: "same as the 3.4 value"}, 0xFFFFFFFF, "stream map"))
    def sync_config(v):
        lines = bits(v, 31, 21)
        text = f"total lines-1={lines} internal counter(b19)={bits(v, 19, 19)} external TE resync(b20)={bits(v, 20, 20)} ticks per line={bits(v, 18, 0)}"
        return "total lines-1 = 739", OK if lines == 739 else BAD, text + ". lcd.hw_vsync_mode(b20), refx100"
    add(MDP + 0x100, "SYNC_CONFIG_0", sync_config)
    add(MDP + 0x118, "PRIM_VSYNC_OUT_CTRL", info(None, "TE setup"))
    add(MDP + 0x128, "PRIM_VSYNC_INIT_VAL", eq(720, where="TE setup"))
    add(MDP + 0x200, "SYNC_THRESH_0", decide(lambda v: f"continue(b31:16)={bits(v, 31, 16)} start(b15:0)={bits(v, 15, 0)}", "lcd.vsync_threshold_*"))
    add(MDP + 0x20C, "TEAR_CHECK_EN", decide(lambda v: f"tear check={v & 1}", "whether TE is used"))
    add(MDP + 0x210, "PRIM_START_POS", decide(lambda v: f"start_pos={v}, so X={v - 30}", "lcd.primary_start_pos. SYNC_THRESH is expected to be (5<<16)|(X+30+180)"))
    add(MDP + 0x21C, "PRIM_RDPTR_IRQ", info(None, "read-pointer interrupt line"))
    add(0x05110004, "OVERLAY0_CFG", info(None, "scan-out pipe"))
    add(0x05110100, "LAYERMIXER_IN_CFG", decide(lambda v: f"raw {v:#010x} (one nibble per pipe: its stage)", "which pipe is attached to mixer 0"))
    def addr_kind(v):
        if v == 0:
            return "0 (unused)"
        return "inside physical RAM (0x80000000 and up)" if v >= 0x80000000 else "outside RAM, so it looks like an IOVA"
    for name, base in (("VG1", 0x05120000), ("VG2", 0x05130000), ("RGB1", 0x05140000), ("RGB2", 0x05150000)):
        add(base + 0x00, f"{name}_SRC_SIZE", decide(lambda v: f"{bits(v, 15, 0)}x{bits(v, 31, 16)} (w x h)", "size of the BB10 frame buffer"))
        add(base + 0x04, f"{name}_SRC_XY", info(None))
        add(base + 0x08, f"{name}_DST_SIZE", info(None))
        add(base + 0x0C, f"{name}_DST_XY", info(None))
        add(base + 0x10, f"{name}_SRCP0_ADDR", decide(addr_kind, "scan-out address, if the BB10 picture is to be kept"))
        add(base + 0x40, f"{name}_SRC_YSTRIDE1", decide(lambda v: f"stride p0={bits(v, 15, 0)}", "stride"))
        add(base + 0x50, f"{name}_SRC_FORMAT", decide(lambda v: f"raw {v:#010x}", "buffer format"))
        add(base + 0x54, f"{name}_SRC_UNPACK_PATTERN", info(None))
        add(base + 0x58, f"{name}_OP_MODE", info(None))
    add(0x05190000, "DMA_P_CONFIG", info(None, "cont_splash"))
    add(0x05190004, "DMA_P_SIZE", decide(lambda v: f"{bits(v, 15, 0)}x{bits(v, 31, 16)}", "size cont_splash reads"))
    add(0x05190008, "DMA_P_ADDR", decide(addr_kind, "whether cont_splash is possible"))
    add(0x0519000C, "DMA_P_YSTRIDE", info(None))
    # --- SMMU
    for name, base in (("mdp0 ctx0", 0x07500000), ("mdp0 ctx1", 0x07501000), ("mdp1 ctx0", 0x07600000), ("mdp1 ctx1", 0x07601000)):
        add(base, f"SMMU {name} SCTLR", decide(lambda v: f"M(b0)={v & 1}: {'MDP reads through an IOVA' if v & 1 else 'translation off (physical addresses)'}", "condition for keeping the picture across the handoff"))
        add(base + 0x10, f"SMMU {name} TTBR0", info(None, "page table address"))
    # --- TLMM (the two display pins)
    def gpio0(v):
        return "FUNC_SEL = 1 (MDP_VSYNC)", OK if bits(v, 5, 2) == 1 else BAD, "TE wiring. lcd.hw_vsync_mode"
    add(0x00801000, "GPIO_CFG0", gpio0)
    def gpio97(v):
        return "OE(b9) = 1", OK if bits(v, 9, 9) == 1 else BAD, f"drv={(bits(v, 8, 6) + 1) * 2} mA pull={bits(v, 1, 0)}. Panel reset pin setup"
    add(0x00801610, "GPIO_CFG97", gpio97)
    add(0x00801614, "GPIO_IN_OUT97", decide(lambda v: f"in(b0)={v & 1} out(b1)={bits(v, 1, 1)} (high expected while the screen is on)", "panel reset state"))
    return c


CLOCK_NAMES = {
    0x04000008: "MMCC AHB_EN", 0x04000018: "MMCC MAXI_EN", 0x04000038: "MMCC AHB_EN2", 0x04000058: "MMCC MISC_CC",
    0x0400005C: "MMCC MISC_CC2", 0x04000090: "MMCC DSI1_BYTE_CC", 0x040000B0: "MMCC DSI1_BYTE_NS",
    0x040000C0: "MMCC MDP_CC", 0x040000C4: "MMCC MDP_MD0", 0x040000C8: "MMCC MDP_MD1", 0x040000CC: "MMCC DSI1_ESC_CC",
    0x040000D0: "MMCC MDP_NS", 0x0400011C: "MMCC DSI1_ESC_NS", 0x04000130: "MMCC DSI_PIXEL_CC",
    0x0400016C: "MMCC MDP_LUT_CC", 0x04000190: "MMCC MDP_GFS_CTL (address from memory)", 0x040001C8: "MMCC DBG_BUS_VEC_A",
    0x040001CC: "MMCC DBG_BUS_VEC_B", 0x040001D0: "MMCC DBG_BUS_VEC_C", 0x040001D4: "MMCC DBG_BUS_VEC_D",
    0x040001D8: "MMCC DBG_BUS_VEC_E", 0x040001DC: "MMCC DBG_BUS_VEC_F", 0x040001E0: "MMCC DBG_BUS_VEC_G",
    0x040001E4: "MMCC DBG_BUS_VEC_H", 0x040001E8: "MMCC DBG_BUS_VEC_I", 0x04000240: "MMCC DBG_BUS_VEC_J",
    0x0400031C: "MMCC MM_PLL1_MODE", 0x04000320: "MMCC MM_PLL1_L_VAL", 0x04000324: "MMCC MM_PLL1_M_VAL",
    0x04000328: "MMCC MM_PLL1_N_VAL", 0x04000334: "MMCC MM_PLL1_STATUS",
}


def clock_bits(v, addr):
    if addr == 0x04000008:
        return (f"dsi1_m_p(b9)={bits(v, 9, 9)} mdp_p(b10)={bits(v, 10, 10)} smmu_p(b15)={bits(v, 15, 15)} "
                f"dsi1_s_p(b18)={bits(v, 18, 18)} amp_p(b24)={bits(v, 24, 24)}")
    if addr == 0x040000C0:
        return f"mdp_clk branch(b0)={v & 1} root(b2)={bits(v, 2, 2)}"
    if addr == 0x04000018:
        return f"mdp_axi(b23)={bits(v, 23, 23)}"
    if addr == 0x04000090:
        return f"dsi1_byte branch(b0)={v & 1} root(b2)={bits(v, 2, 2)}"
    if addr == 0x040000CC:
        return f"dsi1_esc branch(b0)={v & 1} root(b2)={bits(v, 2, 2)}"
    if addr == 0x04000058:
        return f"mdp_vsync(b6)={bits(v, 6, 6)}"
    if addr == 0x040001CC:
        return f"halt dsi1_byte(b21)={bits(v, 21, 21)} mdp_vsync(b22)={bits(v, 22, 22)}"
    if addr == 0x040001D0:
        return f"halt mdp(b10)={bits(v, 10, 10)}"
    if addr == 0x040001D8:
        return f"halt mdp_axi(b8)={bits(v, 8, 8)}"
    if addr == 0x040001DC:
        return (f"halt mdp_p(b11)={bits(v, 11, 11)} amp_p(b18)={bits(v, 18, 18)} dsi1_m_p(b19)={bits(v, 19, 19)} "
                f"dsi1_s_p(b21)={bits(v, 21, 21)} smmu_p(b22)={bits(v, 22, 22)}")
    if addr == 0x040001E8:
        return f"halt dsi1_esc(b1)={bits(v, 1, 1)} lut_mdp(b13)={bits(v, 13, 13)}"
    if addr == 0x04000190:
        return f"enable(b8)={bits(v, 8, 8)} clamp(b5)={bits(v, 5, 5)}"
    return ""


def section_display(dump, rep):
    rep.section("1. Clock gates (stages clk, dsi, mdp, smmu)",
                "A halt bit of 1 means stopped (msm-3.4 clock-8960.c). Only a block whose samples are all ok is read.")
    tally = {}
    for g in dump.gates:
        if len(g) >= 3 and g[1].startswith("sample="):
            t = tally.setdefault(g[0], [0, 0])
            t[1] += 1
            t[0] += g[2] == "ok"
    for name, (on, total) in sorted(tally.items()):
        rep.row(f"gate {name}", "-", f"{on}/{total} samples ok", "all ok", OK if on == total else BAD,
                "partly on means the driver gates the clock at will; that block is not read")
    for addr in sorted(CLOCK_NAMES):
        if addr in dump.mmio:
            rep.row(CLOCK_NAMES[addr], h(addr), h(dump.mmio[addr]), "-", INFO, clock_bits(dump.mmio[addr], addr))
    for e in dump.events:
        rep.row("stage result", "-", e, "-", INFO, "")

    rep.section("2. Display checklist",
                "A \"decides\" verdict marks a value that settles an open choice in the panel driver. The last column names the field of `q20_lcd58807_panel.c` it feeds.")
    for addr, name, fn in display_checks():
        if addr not in dump.mmio:
            rep.row(name, h(addr), "-", "-", MISSING, "")
            continue
        expect, verdict, where = fn(dump.mmio[addr])
        rep.row(name, h(addr), h(dump.mmio[addr]), expect, verdict, where)
    # One line saying which of the two PHY tables is in use
    votes = {"474": 0, "431": 0}
    for i in range(12):
        v = dump.mmio.get(DSI + 0x440 + 4 * i)
        for k in votes:
            if v is not None and PHY_TIMING[k][i] is not None and PHY_TIMING[k][i] != PHY_TIMING["431" if k == "474" else "474"][i]:
                votes[k] += (v & 0xFF) == PHY_TIMING[k][i]
    pll1 = dump.mmio.get(DSI + 0x204)
    if pll1 is not None or any(votes.values()):
        pick = {0xD9: "474", 0xAE: "431"}.get(pll1 & 0xFF if pll1 is not None else -1, "?")
        agree = pick != "?" and votes[pick] == 8 and votes["431" if pick == "474" else "474"] == 0
        rep.row("summary: DSI bit clock", "-", f"PLL_CTRL_1 says {pick} MHz, timing matches 474:{votes['474']}/8 431:{votes['431']}/8",
                "PLL and timing from the same table", OK if agree else BAD, "`clk_rate`")


# ---------------------------------------------------------------- TLMM

PULLS = {0: "none", 1: "down", 2: "keeper", 3: "up"}
IRQ_KINDS = {(0, 0): "level-low", (0, 1): "level-high", (1, 0): "edge-falling", (1, 1): "edge-rising"}


def tlmm_decode(cfg):
    return {"func": bits(cfg, 5, 2), "pull": PULLS[cfg & 3], "drv": (bits(cfg, 8, 6) + 1) * 2, "oe": bits(cfg, 9, 9)}


def section_tlmm(dump, rep):
    rows = {int(r["gpio"]): r for r in table("tlmm")}
    rep.section("3. TLMM: pins in the table (tlmm-gpio.csv)", absent("tlmm") +
                "Compared columns: func, pull, drv_ma, and dir (OE) for pins with func 0. Output level and IRQ setup go in the note "
                "(an initial value is the value at boot and may differ by now).")
    seen = 0
    for n in sorted(rows):
        r = rows[n]
        cfg_addr = 0x00801000 + 0x10 * n
        if cfg_addr not in dump.mmio:
            rep.row(f"GPIO {n} {r['name']}".strip(), h(cfg_addr), "-", "-", MISSING, "")
            continue
        seen += 1
        d = tlmm_decode(dump.mmio[cfg_addr])
        diffs, expect = [], []
        for key, col, conv in (("func", "func", int), ("pull", "pull", str), ("drv", "drv_ma", int)):
            if r[col] != "":
                expect.append(f"{key}={r[col]}")
                if conv(r[col]) != d[key]:
                    diffs.append(key)
        note = [r["applied_by"]] if r["applied_by"] else []
        if r["dir"] in ("in", "out"):
            # OE means direction only in GPIO mode (func 0). For a function pin the block decides, so it is only noted.
            if r["func"] == "0" and d["func"] == 0:
                expect.append(f"dir={r['dir']}")
                if (r["dir"] == "out") != bool(d["oe"]):
                    diffs.append("dir")
            else:
                note.append(f"table dir={r['dir']}, OE={d['oe']} (function pin, not compared)")
        io = dump.mmio.get(cfg_addr + 4)
        if io is not None:
            note.append(f"in={io & 1} out={bits(io, 1, 1)}" + (f" (initial out={r['init_out']})" if r["init_out"] != "" else ""))
        icfg = dump.mmio.get(cfg_addr + 8)
        if icfg is not None:
            kind = IRQ_KINDS[(bits(icfg, 2, 2), bits(icfg, 1, 1))]
            note.append(f"INTR_CFG={icfg:#x} en={icfg & 1} {kind}" + (f" (table: {r['irq_detect']})" if r["irq_detect"] else ""))
        got = f"{dump.mmio[cfg_addr]:#05x} func={d['func']} pull={d['pull']} drv={d['drv']} {'out' if d['oe'] else 'in'}"
        verdict = BAD if diffs else (OK if expect else INFO)
        rep.row(f"GPIO {n} {r['name']}".strip(), h(cfg_addr), got, " ".join(expect) or "-", verdict,
                ("columns that differ: " + ",".join(diffs) + ". " if diffs else "") + "; ".join(note))

    rep.section("4. TLMM: pins not in the table",
                "Pins the table does not list. A driver may have muxed them at run time (audio, camera, HDMI).")
    for n in range(152):
        cfg_addr = 0x00801000 + 0x10 * n
        if n in rows or cfg_addr not in dump.mmio:
            continue
        d = tlmm_decode(dump.mmio[cfg_addr])
        io = dump.mmio.get(cfg_addr + 4)
        mark = "function pin (func != 0)" if d["func"] else ("output" if d["oe"] else "")
        rep.row(f"GPIO {n}", h(cfg_addr),
                f"{dump.mmio[cfg_addr]:#05x} func={d['func']} pull={d['pull']} drv={d['drv']} {'out' if d['oe'] else 'in'}",
                "-", EXTRA, mark + (f" in={io & 1} out={bits(io, 1, 1)}" if io is not None else ""))
    for addr, name in ((0x008020A0, "SDC1_HDRV_PULL_CTL"), (0x008020A4, "SDC3_HDRV_PULL_CTL"),
                       (0x00800820, "PS_HOLD"), (0x00802054, "HW_REVISION_NUMBER")):
        if addr in dump.mmio:
            rep.row(name, h(addr), h(dump.mmio[addr]), "-", EXTRA, "pad drive strength / chip id")
    return seen


# ---------------------------------------------------------------- PM8922

GPIO_VIN = {0: "VPH", 1: "BB", 2: "S4", 3: "L15", 4: "L4", 5: "L3", 6: "L17"}
GPIO_MODE = {0: "in", 1: "both", 2: "out", 3: "off"}
GPIO_PULL = {0: "up-30uA", 1: "up-1.5uA", 2: "up-31.5uA", 3: "up-1.5uA+30uA", 4: "down-10uA", 5: "none"}
GPIO_STRENGTH = {0: "off", 1: "high", 2: "medium", 3: "low"}
GPIO_FUNC = {0: "normal", 1: "paired", 2: "func1", 3: "func2", 4: "dtest1", 5: "dtest2", 6: "dtest3", 7: "dtest4"}
MPP_TYPE = ["digital-in", "digital-out", "bidir", "analog-in", "analog-out", "sink", "dtest-sink", "dtest-out"]


def pm_gpio_decode(v):
    """Only one bank is visible at a time (the one selected last). Returns {CSV column: value} and a description."""
    bank, data = bits(v, 6, 4), v & 0xF
    if bank == 0:
        return bank, {"vin": GPIO_VIN.get(bits(data, 3, 1), "?")}, f"vin={GPIO_VIN.get(bits(data, 3, 1), '?')} mode_en={data & 1}"
    if bank == 1:
        fields = {"dir": GPIO_MODE[bits(data, 3, 2)], "out_buffer": "open-drain" if data & 2 else "cmos"}
        return bank, fields, f"dir={fields['dir']} buffer={fields['out_buffer']} out={data & 1}"
    if bank == 2:
        pull = GPIO_PULL.get(bits(data, 3, 1), "?")
        return bank, {"pull": pull}, f"pull={pull}"
    if bank == 3:
        s = GPIO_STRENGTH[bits(data, 3, 2)]
        return bank, {"strength": s}, f"strength={s} disable={data & 1}"
    if bank == 4:
        fn = GPIO_FUNC[bits(data, 3, 1)]
        return bank, {"function": fn}, f"function={fn}"
    return bank, {}, f"data={data:#x}"


def expand_pins(text):
    m = re.match(r"GPIO (\d+)(?:[–-](\d+))?$", text)
    if not m:
        return []
    return list(range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1))


def section_pmic(dump, rep):
    rep.section("5. PM8922 GPIO and MPP (pmic-pins.csv, pmic-mpp.csv)", absent("pmic_pins") + absent("pmic_mpp") +
                "A GPIO register is read without a bank-select write, so only **the bank selected last** is visible (b6:4 of the value is the bank number). "
                "Only the columns of that bank are compared. The bit meanings of banks 0 and 1 were written from memory; on a mismatch look at the raw value. "
                "Banks 6 and 7 are not defined by the 3.4 driver and are shown as raw data.")
    pins = table("pmic_pins")
    covered = set()
    for r in pins:
        for n in expand_pins(r["pin"]):
            covered.add(n)
            addr = 0x150 + n - 1
            label = f"GPIO {n} {r['name']}".strip() + (f" [{r['pin']}]" if "–" in r["pin"] else "")
            if addr not in dump.ssbi:
                rep.row(label, h(addr, 3), "-", "-", MISSING, "")
                continue
            bank, fields, text = pm_gpio_decode(dump.ssbi[addr])
            compared = [(k, v, r.get(k, "")) for k, v in fields.items() if r.get(k, "") != ""]
            diffs = [k for k, v, want in compared if not want.startswith(v)]
            expect = " ".join(f"{k}={want}" for k, v, want in compared) or "-"
            verdict = BAD if diffs else (OK if compared else INFO)
            rep.row(label, h(addr, 3), f"{dump.ssbi[addr]:#04x} bank {bank}: {text}", expect, verdict,
                    "the table has no value in the columns of this bank" if not compared else "")
    for n in range(1, 45):
        addr = 0x150 + n - 1
        if n not in covered and addr in dump.ssbi:
            bank, _, text = pm_gpio_decode(dump.ssbi[addr])
            rep.row(f"GPIO {n}", h(addr, 3), f"{dump.ssbi[addr]:#04x} bank {bank}: {text}", "-", EXTRA, "")
    mpp = {int(r["mpp"]): r for r in table("pmic_mpp") if r.get("active", "1") == "1"}
    for n in range(1, 13):
        addr = 0x050 + n - 1
        if addr not in dump.ssbi:
            if n in mpp:
                rep.row(f"MPP {n}", h(addr, 3), "-", "-", MISSING, "")
            continue
        v = dump.ssbi[addr]
        text = f"{v:#04x} type={MPP_TYPE[bits(v, 7, 5)]} level={bits(v, 4, 2)} control={v & 3}"
        if n in mpp:
            want = int(mpp[n]["ctrl_reg"], 16)
            rep.row(f"MPP {n}", h(addr, 3), text, f"{want:#04x} ({mpp[n]['type']}, level {mpp[n]['level']})",
                    OK if v == want else BAD, "pmic-mpp.csv")
        else:
            rep.row(f"MPP {n}", h(addr, 3), text, "-", EXTRA, "thermistor or other MPP use")
    for addr, name, where in ((0x002, "REV", "PM8922 die revision"), (0x0E8, "REV2", "0x0a = PM8922"),
                              (0x01C, "PON_CNTRL_1", "power key debounce and pull-up"), (0x148, "KEYP_CTRL", "keypad row and column count"),
                              (0x149, "KEYP_SCAN", "debounce and scan delay"), (0x048, "DRV_KEYPAD", "keyboard backlight"),
                              (0x04A, "VIB_DRV", "vibrator voltage"), (0x12D, "RGB_CNTL1", "notification LED"),
                              (0x12E, "RGB_CNTL2", "notification LED"), (0x131, "LED_CTRL0", "LED driver"),
                              (0x132, "LED_CTRL1", "LED driver"), (0x133, "LED_CTRL2", "LED driver"),
                              (0x25A, "WLED_MOD_CTRL", "whether WLED is used")):
        if addr in dump.ssbi:
            rep.row(name, h(addr, 3), f"{dump.ssbi[addr]:#04x}", "-", EXTRA, where + " [address from the PM8921 driver, from memory]")


# rail -> (kind, control register). Written from memory of the msm-3.4 pm8921-regulator.c and not
# re-checked against the source. Known to be wrong for several rail types: see KNOWN_DECODE_ERRORS.
LDO = {"L1": ("N", 0x0AE), "L2": ("N", 0x0B0), "L3": ("P", 0x0B2), "L4": ("P", 0x0B4), "L5": ("P", 0x0B6),
       "L6": ("P", 0x0B8), "L7": ("P", 0x0BA), "L8": ("P", 0x0BC), "L9": ("P", 0x0BE), "L10": ("P", 0x0C0),
       "L11": ("P", 0x0C2), "L12": ("N", 0x0C4), "L14": ("P", 0x0C8), "L15": ("P", 0x0CA), "L16": ("P", 0x0CC),
       "L17": ("P", 0x0CE), "L18": ("N", 0x0D0), "L21": ("P", 0x0D6), "L22": ("P", 0x0D8), "L23": ("P", 0x0DA),
       "L24": ("N12", 0x0DC), "L25": ("N12", 0x0DE), "L26": ("N12", 0x0E0), "L27": ("N12", 0x0E2),
       "L28": ("N12", 0x0E4), "L29": ("P", 0x0E6)}
SMPS = {"S1": 0x1D0, "S2": 0x1D8, "S3": 0x1E0, "S4": 0x1E8, "S7": 0x1F0, "S8": 0x1F8}
FTSMPS = {"S5": 0x025, "S6": 0x036}
VS = {"LVS1": 0x060, "LVS2": 0x062, "LVS3": 0x064, "LVS4": 0x066, "LVS5": 0x068, "LVS6": 0x06A, "LVS7": 0x06C,
      "USB_OTG": 0x06E, "HDMI_MVS": 0x070}
LDO_RANGES = {"P": (("low", 750000, 25000), ("norm", 1500000, 50000), ("high", 1750000, 100000)),
              "N": (("nldo", 750000, 25000),),
              "N12": (("low", 375000, 12500), ("high", 750000, 25000))}


def rail_decode(rail, v):
    """(on, {candidate voltage in uV: description}, text)"""
    if rail in LDO:
        kind = LDO[rail][0]
        vprog = v & 0x1F
        cands = {}
        for name, base, step in LDO_RANGES[kind]:
            cands[base + vprog * step] = name
            cands[base + vprog * step + step // 2] = name + "+fine"
        return bool(v & 0x80), cands, f"en(b7)={bits(v, 7, 7)} pulldown(b6)={bits(v, 6, 6)} lpm(b5)={bits(v, 5, 5)} vprog={vprog}"
    if rail in SMPS:
        band, vprog = bits(v, 7, 6), v & 0x3F
        uv = {1: 375000 + vprog * 12500, 2: 750000 + vprog * 12500, 3: 1500000 + vprog * 25000}.get(band)
        return band != 0, ({uv: f"band{band}"} if uv else {}), f"band={band} vprog={vprog} (advanced mode assumed)"
    if rail in FTSMPS:
        band, vprog = bits(v, 7, 6), v & 0x3F
        uv = {1: 350000 + vprog * 6250, 2: 700000 + vprog * 12500, 3: 1400000 + vprog * 50000}.get(band)
        return band != 0, ({uv: f"band{band}"} if uv else {}), f"band={band} vprog={vprog}"
    return bool(v & 0x80), {}, f"en(b7)={bits(v, 7, 7)} pulldown(b6)={bits(v, 6, 6)}"


def rail_addr(rail):
    return LDO[rail][1] if rail in LDO else SMPS.get(rail) or FTSMPS.get(rail) or VS.get(rail)


def section_regulators(dump, rep):
    rep.section("6. PM8922 regulators (regulators.csv)", absent("regulators") +
                "Only the control register is read (a TEST register needs a bank-select write, so it is not). The voltage therefore comes out as "
                "**candidates** per range, and a table voltage found among them counts as a match. For a rail the table marks as on, the enable bit is checked too. "
                "Register addresses and bit meanings are from memory of the PM8921 driver. " + KNOWN_DECODE_ERRORS)
    rails = {r["rail"]: r for r in table("regulators")}
    for rail in list(LDO) + list(SMPS) + list(FTSMPS) + list(VS):
        addr = rail_addr(rail)
        r = rails.get(rail)
        if addr not in dump.ssbi:
            if r:
                rep.row(rail, h(addr, 3), "-", r["microvolt"], MISSING, "")
            continue
        on, cands, text = rail_decode(rail, dump.ssbi[addr])
        cand_text = ", ".join(f"{uv / 1e6:.4g} V({n})" for uv, n in sorted(cands.items()))
        got = f"{dump.ssbi[addr]:#04x} {text}" + (f" → {cand_text}" if cand_text else "")
        if not r:
            rep.row(rail, h(addr, 3), got, "-", EXTRA, "on" if on else "off")
            continue
        wants = [int(x) for x in r["microvolt"].split("/") if x.isdigit()]
        problems = []
        if is_yes(r["on_after_stock_boot"]) and not on:
            problems.append("is off")
        if wants and cands and on and not any(w in cands for w in wants):
            problems.append("table voltage is not among the candidates")
        rep.row(rail, h(addr, 3), got, f"{r['microvolt']} (on after boot: {r['on_after_stock_boot']})",
                BAD if problems else OK, "; ".join(problems) or r.get("clients", ""))
    if 0x090 in dump.ssbi:
        v = dump.ssbi[0x090]
        rep.row("NCP", h(0x090, 3), f"{v:#04x} en(b7)={bits(v, 7, 7)} vprog={v & 0x1F}", "-", EXTRA, "")


# ---------------------------------------------------------------- GSBI

GSBI_BASE = {1: 0x16000000, 2: 0x16100000, 3: 0x16200000, 4: 0x16300000, 5: 0x16400000, 6: 0x16500000,
             7: 0x16600000, 8: 0x1A000000, 9: 0x1A100000, 10: 0x1A200000, 11: 0x12440000, 12: 0x12480000}
GSBI_PROTO = {0: "idle", 1: "I2C+UIM", 2: "I2C", 3: "SPI", 4: "UART", 5: "UIM", 6: "I2C+UART"}
HALT_BITS = {1: ("A", 11), 2: ("A", 7), 3: ("A", 3), 4: ("B", 27), 5: ("B", 23), 6: ("B", 19), 7: ("B", 15),
             8: ("B", 11), 9: ("B", 7), 10: ("B", 3), 11: ("C", 18), 12: ("C", 14)}
HALT_REG = {"A": 0x00902FCC, "B": 0x00902FD0, "C": 0x00902FD4}


def section_gsbi(dump, rep):
    rep.section("7. GSBI (gsbi.csv)", absent("gsbi") +
                "GSBIn_HCLK_CTL (b4 enable) and the halt bit in the GCC and, where it was read, the protocol code in GSBIn_CTRL (b6:4). "
                "QUP and UARTDM registers are not read. " + KNOWN_GSBI_ERROR)
    # Without a table every engine is still listed, with nothing expected of it.
    for r in table("gsbi") or [{"gsbi": str(n), "protocol": ""} for n in range(1, 13)]:
        n = int(r["gsbi"])
        used = gsbi_used(r["protocol"])
        hclk = dump.mmio.get(0x009029C0 + 0x20 * (n - 1))
        ctrl = dump.mmio.get(GSBI_BASE[n])
        reg, bit = HALT_BITS[n]
        halt = dump.mmio.get(HALT_REG[reg])
        if hclk is None and ctrl is None:
            rep.row(f"GSBI{n} {r['protocol']}".strip(), h(0x009029C0 + 0x20 * (n - 1)), "-", "-", MISSING, "")
            continue
        parts = []
        if hclk is not None:
            parts.append(f"HCLK_CTL={hclk:#x} en={bits(hclk, 4, 4)}")
        if halt is not None:
            parts.append(f"pclk halt={bits(halt, bit, bit)}")
        qup_ns = dump.mmio.get(0x009029CC + 0x20 * (n - 1))
        if qup_ns is not None:
            parts.append(f"QUP_NS={qup_ns:#x} branch(b9)={bits(qup_ns, 9, 9)}")
        if ctrl is not None:
            code = bits(ctrl, 6, 4)
            want = {"I2C": 2, "I2C + UART": 6, "UART(DM)": 4}.get(r["protocol"])
            parts.append(f"CTRL={ctrl:#x} protocol={code}({GSBI_PROTO.get(code, '?')})")
            verdict = INFO if want is None else (OK if code == want else BAD)
            expect = "-" if want is None else f"protocol {want}({GSBI_PROTO[want]})"
        else:
            expect = "HCLK enable" if used else "-"
            verdict = INFO if not used else (OK if hclk is not None and bits(hclk, 4, 4) else BAD)
        rep.row(f"GSBI{n} {r['protocol']}".strip(), h(GSBI_BASE[n]), " ".join(parts), expect, verdict, r.get("clients", ""))


def section_misc(dump, rep):
    rep.section("8. LM3585 and log lines (stages lm3585, slog)",
                "The LM3585 was not read over I2C. These lines come from the stock backlight service and the log "
                "(revision, maximum current 25.5/30 mA = register `0x03` bit 7, CBABC = register `0x01` bit 4).")
    for line in dump.text:
        rep.row("text", "-", line, "-", INFO, "")
    rep.section("9. Addresses whose value changed between reads", "Read more than once with different values. The tables above use the last value.")
    for (space, addr), values in sorted(dump.changed.items()):
        rep.row(space, h(addr, 8 if space == "mmio" else 3), " -> ".join(f"{v:#x}" for v in values), "-", INFO, "")
    if dump.bad_values:
        rep.section("10. Lines without a value (FAULT, NOVALUE)", "The read ended with a signal, or the output broke off before the value.")
        for line in dump.bad_values:
            rep.row("line", "-", line, "-", BAD, "")


def section_rest(dump, rep):
    """Groups addresses no earlier section used into contiguous runs."""
    used = {"mmio": set(), "ssbi": set()}
    for s in rep.sections:
        for r in s["rows"]:
            if _HEX.match(str(r[1])):
                used["ssbi" if len(r[1]) == 5 else "mmio"].add(int(r[1], 16))
    used["mmio"].update(range(0x00801000, 0x00801980, 4))                    # TLMM CFG, IN_OUT, INTR_CFG
    used["mmio"].update(range(0x009029C0, 0x00902B40, 4))                    # GCC GSBI clocks
    used["mmio"].update(HALT_REG.values())
    used["mmio"].update(GSBI_BASE.values())
    rep.section("11. Other addresses read (not interpreted)",
                "Present in the dump but used by no table above: the TEST registers of LDOs and SMPS (only the bank selected last is visible), "
                "FTSMPS, and whatever else a physmem-read log held.")
    for space, table, step, width in (("mmio", dump.mmio, 4, 8), ("ssbi", dump.ssbi, 1, 3)):
        run = []
        for addr in sorted(a for a in table if a not in used[space]) + [None]:
            if run and (addr is None or addr != run[-1] + step or len(run) >= (8 if space == "mmio" else 16)):
                span = h(run[0], width) + (f"-{h(run[-1], width)}" if len(run) > 1 else "")
                rep.row(space, span, " ".join(f"{table[a]:0{8 if space == 'mmio' else 2}x}" for a in run), "-", EXTRA, "")
                run = []
            if addr is not None:
                run.append(addr)


def analyze(dump):
    rep = Report()
    section_display(dump, rep)
    section_tlmm(dump, rep)
    section_pmic(dump, rep)
    section_regulators(dump, rep)
    section_gsbi(dump, rep)
    section_misc(dump, rep)
    section_rest(dump, rep)
    return rep


# ---------------------------------------------------------------- fake dump and self-test

def make_fake(variant="474", inject=False, clocks_on=True):
    """A fake register map built from the expected values. With inject, five known mismatches are planted."""
    mmio, ssbi = {}, {}
    rows = {int(r["gpio"]): r for r in table("tlmm")}
    for n in range(152):
        r = rows.get(n)
        cfg, io, icfg = 0x001, 0, 0
        if r:
            pull = {"none": 0, "down": 1, "keeper": 2, "up": 3}.get(r["pull"], 0)
            func = int(r["func"]) if r["func"] else 0
            drv = (int(r["drv_ma"]) // 2 - 1) if r["drv_ma"] else 0
            oe = 1 if r["dir"] == "out" else 0
            cfg = pull | func << 2 | drv << 6 | oe << 9
            io = 3 if r["init_out"] == "1" else 0
            kind = r["irq_detect"].rstrip("?")
            for (dect, pol), name in IRQ_KINDS.items():
                if name == kind:
                    icfg = 1 | pol << 1 | dect << 2
        base = 0x00801000 + 0x10 * n
        mmio[base], mmio[base + 4], mmio[base + 8] = cfg, io, icfg
    mmio[0x00801614] = 3
    mmio.update({0x008020A0: 0x1FDB, 0x008020A4: 0x1FDB, 0x00800820: 1, 0x00802054: 0x706B10E1})
    # MMCC
    for addr in CLOCK_NAMES:
        mmio[addr] = 0
    if clocks_on:
        mmio[0x04000008] = 1 << 9 | 1 << 10 | 1 << 15 | 1 << 18 | 1 << 24
        mmio[0x04000018] = 1 << 23
        mmio[0x040000C0] = 0x5
        mmio[0x04000090] = mmio[0x040000CC] = 0x5
    else:
        mmio[0x040001DC] = 1 << 11 | 1 << 18 | 1 << 19 | 1 << 21 | 1 << 22
        mmio[0x040001D0] = 1 << 10
        mmio[0x040001D8] = 1 << 8
    # GCC
    mmio.update({0x00902FCC: 0, 0x00902FD0: 0, 0x00902FD4: 0})
    used = {int(r["gsbi"]): r["protocol"] for r in table("gsbi") if gsbi_used(r["protocol"])}
    for n in range(1, 13):
        base = 0x009029C0 + 0x20 * (n - 1)
        mmio[base] = 0x10 if n in used else 0
        for off in (0x08, 0x0C, 0x10, 0x14):
            mmio[base + off] = 0
        if n in used:
            mmio[GSBI_BASE[n]] = {"I2C": 2, "I2C + UART": 6, "UART(DM)": 4}.get(used[n], 0) << 4
        else:
            reg, bit = HALT_BITS[n]
            mmio[HALT_REG[reg]] |= 1 << bit
    # DSI and PHY
    mmio[DSI + 0x200] = 1
    for i in range(1, 20):
        e = PHY_PLL.get(i)
        mmio[DSI + 0x200 + 4 * i] = e[variant] if isinstance(e, dict) else (e or 0)
    mmio[DSI + 0x280] = 1
    for i, v in enumerate(PHY_TIMING[variant]):
        mmio[DSI + 0x440 + 4 * i] = v or 0
    mmio[DSI + 0xC0] = 0x41C if variant == "474" else 0x41B
    for off, v in ((0x470, 0x4F), (0x474, 0), (0x478, 0), (0x47C, 0x10), (0x480, 0xFF), (0x484, 0), (0x488, 6),
                   (0x500, 3), (0x504, 0), (0x508, 0), (0x50C, 0), (0x510, 0x20),
                   (0x400, 0x40), (0x404, 0x67), (0x408, 0), (0x40C, 0), (0x414, 1), (0x418, 0x88),
                   (0x00, 0x135), (0x38, 1 << 26), (0x3C, 0x8), (0x40, 0x13C2C), (0x54, 0x08710039),
                   (0x58, 0x02D002D0), (0x80, 0x4), (0xA8, 0), (0xAC, 0), (0xC8, 1), (0x118, 0x23F)):
        mmio[DSI + off] = v
    for ln in range(4):
        b = DSI + 0x300 + 0x40 * ln
        mmio.update({b: 0x80, b + 4: 0x45, b + 8: 0, b + 0xC: 0, b + 0x14: 1, b + 0x18: 0x66})
    # MDP and SMMU
    mmio.update({MDP: 0x04030303, MDP + 0x38: 0x80, MDP + 0xA0: 0x10, MDP + 0xA4: 0,
                 MDP + 0x100: 739 << 21 | 1 << 19 | 1 << 20 | 608, MDP + 0x118: 0, MDP + 0x128: 720,
                 MDP + 0x200: 5 << 16 | 218, MDP + 0x20C: 1, MDP + 0x210: 38, MDP + 0x21C: 0,
                 0x05110004: 0, 0x05110100: 0x00020000})
    for base in (0x05120000, 0x05130000, 0x05140000, 0x05150000):
        for off in (0, 4, 8, 0xC, 0x10, 0x40, 0x50, 0x54, 0x58):
            mmio[base + off] = 0
    mmio.update({0x05140000: 720 << 16 | 720, 0x05140008: 720 << 16 | 720, 0x05140010: 0x00100000,
                 0x05140040: 2880, 0x05140050: 0x000237FF, 0x05190000: 0, 0x05190004: 0, 0x05190008: 0,
                 0x0519000C: 0})
    for base in (0x07500000, 0x07501000, 0x07600000, 0x07601000):
        mmio[base], mmio[base + 0x10] = 1, 0x8E000000
    # PM8922
    for a in list(range(0x025, 0x048)) + list(range(0x060, 0x072)) + list(range(0x0AE, 0x0E8)) + \
            list(range(0x1D0, 0x1FC)) + list(range(0x25A, 0x267)) + [0x090, 0x12D, 0x12E, 0x131, 0x132, 0x133, 0x048, 0x04A]:
        ssbi[a] = 0
    ssbi.update({0x002: 0xF3, 0x0E8: 0x0A, 0x01C: 0xF8, 0x148: 0x7E, 0x149: 0x15})
    for r in table("regulators"):
        rail, on = r["rail"], is_yes(r["on_after_stock_boot"])
        want = [int(x) for x in r["microvolt"].split("/") if x.isdigit()]
        if rail in LDO and want:
            kind = LDO[rail][0]
            for name, base, step in LDO_RANGES[kind]:
                top = want[-1]
                if top >= base and (top - base) % step in (0, step // 2) and (top - base) // step < 32 and not (kind == "P" and name == "low" and top >= 1500000):
                    ssbi[LDO[rail][1]] = (0x80 if on else 0) | (top - base) // step
                    break
        elif rail in SMPS and want:
            ssbi[SMPS[rail]] = (0x80 | (want[-1] - 750000) // 12500) if want[-1] < 1500000 else (0xC0 | (want[-1] - 1500000) // 25000)
        elif rail in VS:
            ssbi[VS[rail]] = 0x80 if on else 0
    for n in range(1, 13):
        ssbi[0x050 + n - 1] = 0xA0
    ssbi[0x05B] = 0x04
    # GPIO: each single pin of the table gets its pull value in bank 2. Pins 1-15 get arbitrary values in banks 4, 0 and 3.
    # GPIO 8 is left in bank 0 (vin S4) so that a single row and a range row covering it cannot disagree.
    pull_code = {name: code for code, name in GPIO_PULL.items()}
    for n in range(1, 45):
        ssbi[0x150 + n - 1] = 0xC0 if n <= 7 else (0x84 if n == 8 else (0xBC if n <= 15 else 0xAA))
    for r in table("pmic_pins"):
        pins = expand_pins(r["pin"])
        if len(pins) == 1 and pins[0] > 15 and r["pull"] in pull_code:
            ssbi[0x150 + pins[0] - 1] = 0xA0 | pull_code[r["pull"]] << 1
    if inject:
        mmio[0x00801610] = 0x200            # GPIO 97: 8 mA -> 2 mA, pull down -> none
        mmio[DSI + 0x47C] = 0x00            # DSIPHY_CTRL_3
        mmio[DSI + 0x80] = 0x80000024       # TRIG_CTRL: te_sel 1, mdp trigger 2
        ssbi[0x0C0] &= 0x7F                 # L10 off
        ssbi[0x05B] = 0x24                  # MPP 12: digital-out
    return mmio, ssbi


def fake_log(mmio, ssbi, style="regdump", skip=lambda addr: False):
    out = []
    for addr in sorted(mmio):
        if skip(addr):
            continue
        if style == "regdump":
            out.append(f"REGDUMP mmio 0x{addr:08x} 0x{mmio[addr]:08x} fake")
        else:
            out.append(f"PHYSMEM rd 0x{addr:08x} peek = 0x{mmio[addr]:08x}")
    for addr in sorted(ssbi):
        if style == "regdump":
            out.append(f"REGDUMP ssbi 0x{addr:03x} 0x{ssbi[addr]:02x} fake")
        else:
            out.append(f"PHYSMEM ssbi 0x{addr:03x} reg = 0x{ssbi[addr]:02x} status=0")
    return out


def dump_from_lines(lines):
    dump = Dump()
    for line in lines:
        parse_line(dump, line)
    return dump


def selftest():
    failures = []

    def check(name, cond):
        print(("ok   " if cond else "FAIL ") + name)
        if not cond:
            failures.append(name)

    # 1. A dump built from the expected values (474): no mismatch. Both line formats must give the same result.
    use_tables(FIXTURE)
    mmio, ssbi = make_fake("474")
    clean = analyze(dump_from_lines(fake_log(mmio, ssbi) + ["REGDUMP GATE dsi sample=1/1 ok x", "REGDUMP VERDICT dsi ok"]))
    raw = analyze(dump_from_lines(fake_log(mmio, ssbi, "raw")))
    check("clean 474: 0 mismatches", clean.counts.get(BAD, 0) == 0)
    check("clean 474: nothing missing", clean.counts.get(MISSING, 0) == 0)
    check("REGDUMP lines and raw PHYSMEM lines give the same match count", clean.counts.get(OK) - 1 == raw.counts.get(OK))
    disp = clean.verdicts("Display checklist")
    check("PLL_CTRL_1 decides (474)", disp["DSIPHY_PLL_CTRL_1"] == DECIDE)
    check("bit clock summary matches", disp["summary: DSI bit clock"] == OK)
    tl = clean.verdicts("pins in the table")
    check("GPIO 97 matches", tl["GPIO 97 LCD reset"] == OK)
    check("the 150 pins outside the fixture table are 'not in table'", sum(1 for v in clean.verdicts("pins not in the table").values() if v == EXTRA) == 150 + 4)
    check("gate samples are tallied", clean.verdicts("Clock gates")["gate dsi"] == OK)
    reg = clean.verdicts("regulators")
    check("L10 matches, L1 is not in the table", reg["L10"] == OK and reg["L1"] == EXTRA)
    # 2. the 431 table
    m431, s431 = make_fake("431")
    r431 = analyze(dump_from_lines(fake_log(m431, s431)))
    check("431: 0 mismatches, summary matches", r431.counts.get(BAD, 0) == 0 and r431.verdicts("Display checklist")["summary: DSI bit clock"] == OK)
    # 3. PLL says 474 but timing says 431: the summary must be a mismatch.
    mixed = dict(mmio)
    for i, v in enumerate(PHY_TIMING["431"]):
        mixed[DSI + 0x440 + 4 * i] = v or 0
    check("mixed PLL/timing gives a summary mismatch", analyze(dump_from_lines(fake_log(mixed, ssbi))).verdicts("Display checklist")["summary: DSI bit clock"] == BAD)
    # 4. Each of the five planted mismatches is caught.
    mi, si = make_fake("474", inject=True)
    bad = analyze(dump_from_lines(fake_log(mi, si)))
    bdisp, btl = bad.verdicts("Display checklist"), bad.verdicts("pins in the table")
    check("planted mismatch: GPIO 97", btl["GPIO 97 LCD reset"] == BAD and bdisp["GPIO_CFG97"] == OK)
    check("planted mismatch: DSIPHY_CTRL_3", bdisp["DSIPHY_CTRL_3"] == BAD)
    check("planted mismatch: TRIG_CTRL", bdisp["TRIG_CTRL"] == BAD)
    check("planted mismatch: L10 off", bad.verdicts("regulators")["L10"] == BAD)
    check("planted mismatch: MPP 12", bad.verdicts("GPIO and MPP")["MPP 12"] == BAD)
    check("exactly 5 planted mismatches", bad.counts.get(BAD, 0) == 5)
    # 5. A dump without the dsi stage: those lines are 'not captured'.
    part = analyze(dump_from_lines(fake_log(mmio, ssbi, skip=lambda a: 0x04700000 <= a < 0x04800000)))
    check("without DSI those lines are not captured", part.verdicts("Display checklist")["TRIG_CTRL"] == MISSING and part.counts.get(BAD, 0) == 0)
    # 6. Changed addresses, FAULT lines
    d = dump_from_lines(["REGDUMP mmio 0x04000008 0x00000001 a", "REGDUMP mmio 0x04000008 0x00000003 a",
                         "REGDUMP mmio 0x04700000 FAULT DSI.CTRL", "PHYSMEM rd 0x04700000 peek = FAULT sig=7(SIGBUS) si_code=1 si_addr=0x0"])
    check("changed address is recorded", d.changed == {("mmio", 0x04000008): [1, 3]})
    check("a FAULT line is not taken as a value", len(d.bad_values) == 2 and 0x04700000 not in d.mmio)
    # 7. Does the on-phone script read every checklist address? (addresses are taken from the script text)
    script = (HERE / "device-regdump.sh").read_text(encoding="utf-8")
    covered = set()
    for tag, addr, count in re.findall(r"\b(?:grd \w+|rdp|rd) (\S+) ([0-9a-f]{8}) (\d+)", script):
        covered.update(int(addr, 16) + 4 * i for i in range(int(count)))
    for prefix, start, count in re.findall(r"for b in ((?:[0-9a-f]{8} ?)+); do\s+grd \w+ \S+ \$b (\d+)", script) and \
            [(m.group(1), None, int(m.group(2))) for m in re.finditer(r"for b in ((?:[0-9a-f]{8} ?)+); do\s+grd \w+ \S+ \$b (\d+)", script)]:
        for base in prefix.split():
            covered.update(int(base, 16) + 4 * i for i in range(count))
    for name, top in re.findall(r"(VG1|VG2|RGB1|RGB2):(05\d\d)", script):
        base = int(top + "0000", 16)
        covered.update([base + 4 * i for i in range(5)] + [base + 0x40] + [base + 0x50 + 4 * i for i in range(3)])
    covered.update(range(0x00801000, 0x00801980, 4))
    missing = [f"{a:#010x} {n}" for a, n, _ in display_checks() if a not in covered]
    check(f"the on-phone script reads every checklist address (missing {missing[:5]})", not missing)
    print(f"selftest: {'FAILED ' + str(len(failures)) if failures else 'all passed'}")
    return 1 if failures else 0


def main():
    ap = argparse.ArgumentParser(description="Compares a register dump with the display checklist and with board tables you supply")
    ap.add_argument("logs", nargs="*")
    ap.add_argument("--out", help="write the Markdown to this file (default: standard output)")
    ap.add_argument("--tables", metavar="DIR", help="folder with any of " + ", ".join(TABLE_FILES.values()) +
                    " (see the README for the columns); a section without its table lists raw values only")
    ap.add_argument("--fixture-tables", action="store_true",
                    help="use the small built-in self-test tables instead of --tables (host test)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--make-fake", metavar="JSON", help="write a fake register map built from the expected values (host test)")
    ap.add_argument("--variant", choices=("474", "431"), default="474")
    ap.add_argument("--inject", action="store_true", help="plant 5 known mismatches in the fake map")
    ap.add_argument("--clocks-off", action="store_true", help="turn the MDP, DSI and SMMU clocks off in the fake map")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.make_fake:
        use_tables(load_tables(args.tables) if args.tables else FIXTURE)
        mmio, ssbi = make_fake(args.variant, args.inject, not args.clocks_off)
        Path(args.make_fake).write_text(json.dumps(
            {"mmio": {f"{a:08x}": v for a, v in mmio.items()}, "ssbi": {f"{a:03x}": v for a, v in ssbi.items()}}, indent=0))
        print(f"wrote {args.make_fake}: mmio {len(mmio)}, ssbi {len(ssbi)}")
        return 0
    if not args.logs:
        ap.error("give log files, or --selftest")
    use_tables(FIXTURE if args.fixture_tables else load_tables(args.tables))
    text = analyze(parse_logs(args.logs)).render()
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
