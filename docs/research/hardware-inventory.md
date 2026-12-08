<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

> Imported from [giannoccarol/blackberry-classic-android](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/inventory.md), research done on a
> Classic SQC100-1 with BB10 10.3.3.3216 before this fork existed (commit 3854e10). Links to
> tools and raw results point to that repository at that commit. Where bb2droid's own
> documentation says otherwise, bb2droid's is the newer finding.

# Hardware inventory

Phone: Classic SQC100-1 (platform r144 ClassicROW, board rev 11, HW ID 0x9600270A),
OS 10.3.3.3216. Date: 2026-12-06.

Sources, all from the phase 0 copy (`tools/phase0/dump.sh`):

- **log**: system log of the running BB10 (`slog2info`);
- **args**: command lines of the running drivers (`pidin arg`);
- **boot**: boot scripts and configs in `/proc/boot` (`ifs_variables.sh`, `ldo-classicrow.conf`,
  `led-classic.conf`, `classicrow.spf`);
- **syspage**: QNX system page (`pidin syspage=hwinfo`);
- **os**: OS configs read from the running phone (`/base/etc/system/config`: keypad, mtouch,
  sensor and SlimPort configs; `/base/scripts`), and strings of the board HALs
  (`tools/phase0/dump.sh config`);
- **boardinfo**: BB10's per-board I2C table in `/proc/boot/libgetboardinfo.so.1`, decoded with
  `tools/analysis/boardinfo_i2c.py libgetboardinfo.so.1 CLASSICROW 11`. Every entry that
  could be checked against another source matched (touch, sensors, NFC, SlimPort).

Labels follow [METHOD.md](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/METHOD.md): verified, inferred, unknown.

| Part | What | Where / how it is wired | Source | Label |
|---|---|---|---|---|
| SoC | Qualcomm MSM8960, 2x Krait 1512 MHz | | syspage | verified |
| PMIC | PM8921 family: keypad, LEDs, regulators, ADC | BB10 drivers `keypad-pm892x`, `pmic8921_led`, `ldo-pm892x`; the LED config names PMIC8922 registers | args, boot | inferred |
| eMMC | Toshiba 16 GB, see [emmc.md](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/emmc.md) | SDCC1 at 0x12400000, IRQ 136, 8-bit | syspage | verified |
| microSD | | SDCC3, IRQ 134, 4-bit. BB10 lists 0x12182000, which the Linux 3.4 MSM8960 code calls the BAM block of SDC3 (controller at 0x12180000) | syspage, args, kernel source | verified |
| USB | ChipIdea HS controller, device and host | 0x12500000, IRQ 132; PHY tuning A=0x44 B=0x3B C=0x34 D=0x13 (Classic values) | args, boot | verified |
| Debug UART | serial console of BB10 | GSBI9 UART-DM at 0x1A140000 | args, boot | verified |
| Display | Innolux 720x720 LCD, part LCD-58807-001, panel ID 0x310F | MIPI DSI. The bootloader powers the panel and shows the splash; BB10 then skips the panel init | log | verified |
| Backlight | LM3585 driver chip | I2C bus 9, address 0x31 | log, boardinfo | verified |
| Touch | Synaptics (BB10 probes Atmel first) | I2C bus 11, address 0x67, 2492x2492 touch units for the 720x720 panel; reset GPIO 89, interrupt GPIO 67 | os, log | verified |
| Keyboard | 6x8 matrix on the PMIC keypad controller | rows and columns not written up | os, args | verified |
| Trackpad | optical navigation module ("onm"), read by the keypad driver | I2C bus 2, address 0x3B. Motion interrupt GPIO 7, reset GPIO 18, shutdown GPIO 11. Its settings use the "squal" and "shutter" registers of optical finger navigation sensors (part **inferred**: Avago/PixArt OFN family) | os, boardinfo | verified |
| Wi-Fi | Broadcom BCM4334, BB10 driver `bcm_dhd` | SDIO (chip ID 0x16234334), on SDCC4 (**inferred**: the debug messages of `libsdio-msm8960.so` only name SDC4; in Linux 0x121C0000, IRQ SPI 101). The io-pkt process also maps 0x124C2000 (16 KiB, block **unknown**). Enable GPIO 79 (WLAN_EN), interrupt GPIO 42 (WLAN_INT_N). Firmware `firmware_bcm4334.bin`, calibration ini taken from the phone's NVRAM, SAR table per device | log, os | verified |
| Bluetooth | Broadcom BCM4334 | GSBI6 UART-DM at 0x16540000, IRQ 188; enable GPIO 80, wake GPIO 38, host wake GPIO 15; firmware `BCM_BCM4334_R044_Nevada.hcd` | args, hwioconfig | verified |
| Accelerometer | ST LIS3DSH | I2C bus 12, address 0x1D; interrupt GPIO **unknown** | os, log | verified |
| Magnetometer | Aichi AMI306R | I2C bus 12, address 0x0E | os, log | verified |
| Gyroscope | InvenSense MPU3050 (config also lists ST R3GD20 at 0x6A) | I2C bus 12, address 0x69 | os, log | verified |
| Light / proximity | Rohm BH1761 (ISL29028 at 0x44 on board rev 4; the board info lists proximity at 0x44) | I2C bus 12, address 0x38 | os, log | verified |
| Temperature sensors | eight sensors "tsens0" to "tsens7" | I2C bus 3, addresses 0x70 to 0x77 | boardinfo | verified (declared) |
| Fuel gauge | | I2C bus 3, address 0x36 | boardinfo | verified (declared) |
| Wireless charging | receiver | I2C bus 3, address 0x39 | boardinfo | verified (declared) |
| Camera flash | | I2C bus 8, address 0x4A | boardinfo | verified (declared) |
| "spark" | audio chip driven by the BB10 audio driver `deva-ctrl-msm` (codec, **inferred**); own regulator `spark_ldo` | I2C bus 9, address 0x40; interrupt GPIO 43; clock pad GPIO 52 | boardinfo, boot, hwioconfig | verified |
| Hall sensor | holster detection | **unknown** | log | verified |
| NFC | chip at I2C address 0x76 (BB10 driver `nfca3`) | I2C bus 8; interrupt GPIO 106, reset GPIO 72, wake GPIO 68 | log, hwioconfig | verified; part **inferred** Broadcom BCM2079x (usual address 0x76) |
| SlimPort | Analogix ANX7808 (video out over USB) | I2C bus 10; interrupt GPIO 23, cable detect 24, reset 39, power-down 107 | log, args, hwioconfig | verified |
| Rear camera | OmniVision OV8835 | I2C bus 4, address 0x36; camera power enable GPIO 78 | log, boardinfo, hwioconfig | verified |
| Front camera | part **unknown** | I2C bus 4, address 0x07 | boardinfo | verified (declared) |
| Vibrator | MSM8960 vibrator | BB10 driver `vib-8960` | args | verified |
| LEDs | RGB notification LED on the PMIC | colour values in `led-classic.conf` | boot | verified |
| Audio | Qualcomm audio; BB10 drives the codec through the modem's CSD layer | codec part **unknown** | log, args | verified (path) |
| Modem | Qualcomm, RIM firmware in radio0 | memory at 0x88400000 ([ram-map.md](https://github.com/giannoccarol/blackberry-classic-android/blob/3854e107a90749ecff132adb32614dd60ff33756/docs/hardware/ram-map.md)) | syspage | verified |

I2C buses opened by BB10: 2, 3, 4, 8, 9, 10, 11, 12 (log). The bus numbers are BB10's; how
they map to MSM8960 GSBI blocks is **inferred** to be one to one, not checked.

| BB10 bus | Devices |
|---|---|
| i2c2 | trackpad 0x3B |
| i2c3 | temperature sensors 0x70-0x77, fuel gauge 0x36, wireless charging 0x39 |
| i2c4 | front camera 0x07, rear camera 0x36 |
| i2c8 | camera flash 0x4A, NFC 0x76 |
| i2c9 | backlight LM3585 0x31, "spark" 0x40; also listed for audio |
| i2c10 | SlimPort ANX7808 0x38, 0x39, 0x3D, 0x3F, 0x40 |
| i2c11 | touch, Synaptics 0x67 |
| i2c12 | sensors: LIS3DSH 0x1D, AMI306R 0x0E, MPU3050 0x69, BH1761 0x38 |

"verified (declared)" means BB10 declares the device for this board; we have not seen it
answer on the bus.

## GPIOs

BB10 drivers ask for a pin by a numeric ID with `gpio_get_id()`. The ID-to-pin table is not
in any file: the bootloader leaves it in RAM (`hwioconfig`, 0x80281000), and `libhwio` maps
it. `dump.sh hwio` copies that page through the keypad driver, which maps it
(`/proc/PID/as`), and `tools/analysis/hwioconfig.py` decodes it. The page carries the
ClassicROW HW ID; 35 IDs map to MSM pins on board rev 11, and a second section maps 13 IDs
to values 0x1000xx, pins on the PMIC side.

`tools/analysis/gpioids.py` lists the ID every driver passes, with the messages around the
call; that gives the names. Cross-checks: touch reset ID 21 = GPIO 89 and Wi-Fi IDs 88/89 =
GPIO 79/42, the values BB10 logs; ID 429 = GPIO 98, the USB OTG pin of the regulator config.

### MSM pins (board rev 11)

| GPIO | Name in BB10 | Use | Driver | Label |
|---|---|---|---|---|
| 2 | SPARK_RST_N | audio chip reset | deva-ctrl-msm.so | inferred (from its messages) |
| 7 | ONM_MOTION_N | trackpad motion interrupt | keypad-pm892x | verified |
| 11 | ONM_SHDN | trackpad shutdown | keypad-pm892x | verified |
| 15 | BT_REQ_AP_WAKE | Bluetooth wakes the host | bt-bcm.so | verified |
| 18 | ONM_RST_N | trackpad reset | keypad-pm892x | verified |
| 19 | USB_HOST_PWR_EN | USB host 5 V enable (rev 4+) | libpowusb.so.1 | verified |
| 22 | CAM_1V8_EN | camera 1.8 V enable (rev 3+) | camera2-qcom | verified |
| 23 | UCBRG_INT | SlimPort bridge interrupt (rev 3+) | mydp_mgr | verified |
| 24 | UCBRG_MYDP_DET | SlimPort cable detect (rev 3+) | mydp_mgr | verified |
| 35 | (usb_oc_pin) | USB over-current (rev 6+) | usbmgr | verified |
| 38 | BT_WAKE_GPIO | host wakes Bluetooth (rev 3+) | bt-bcm.so | verified |
| 39 | UCBRG_RST_N | SlimPort bridge reset (rev 3+) | mydp_mgr | verified |
| 42 | WLAN_INT_N | Wi-Fi interrupt | bcm_dhd, log | verified |
| 43 | SPARK_INT_N | audio chip interrupt | deva-ctrl-msm.so | verified |
| 52 | SPARK_CLOCK | audio chip clock (pad ID 281) | deva-ctrl-msm.so | inferred |
| 55 | | JTAG cable detect | stp-handler-hwcfg.so | inferred (from its messages) |
| 67 | TSCRN_INT_N | touch interrupt | mtouch synaptics, log | verified |
| 68 | NFC_WAKE_N | NFC wake (rev 3+) | nfca3_nfa.so | verified |
| 72 | NFC_RST | NFC reset (rev 5+) | nfca3_nfa.so | verified |
| 78 | CAM_PWR_EN | camera power enable | camera2-qcom | verified |
| 79 | WLAN_EN | Wi-Fi enable | bcm_dhd, log | verified |
| 80 | BT_EN | Bluetooth enable | bt-bcm.so | verified |
| 89 | TSCRN_RST_N | touch reset | mtouch synaptics, log | verified |
| 97 | | display panel line, driven on DSI shutdown (reset, **inferred**) | displayHAL-classic.so | verified (user) |
| 98 | | USB OTG supply enable (rev 3+) | ldo config | verified |
| 106 | NFC_INT | NFC interrupt | nfca3_nfa.so | verified |
| 107 | UCBRG_PWRDN | SlimPort bridge power-down (rev 3+) | mydp_mgr | verified |

Not named yet (ID -> GPIO): 15->10, 23->58, 48->76, 58->69, 162->53, 210->0, 434->3,
435->91. No copied driver loads these IDs as constants. The sensor drivers take their pin
ID from a config structure, not a constant, so the sensor and hall-sensor interrupts are
probably among them; the rest may belong to code not copied (`/base/usr/lib`, radio).

### PMIC-side pins

| ID | Value | Name in BB10 | Use | Driver |
|---|---|---|---|---|
| 9 | 0x100089 | MUTE_KEY_N | mute key | buttons |
| 17 | 0x10007d | VOL_DOWN_KEY_N | volume down key | buttons |
| 18 | 0x10006e | VOL_UP_KEY_N | volume up key | buttons |
| 19 | 0x10002d | KEY_POWER_BUF / KEY_POWER_OFF | power key | buttons, fakeoff, reset-cause |
| 179 | 0x100084 | | microSD card detect | devb-sdmmc-rim-msmsdcc |
| 303 | 0x10008a | | SIM card detect (rev 4+) | stp-handler-sim.so |
| 423 | 0x100000 | USBIN_VALID | USB power present | libpowusb.so.1 |
| 444 | 0x10002e | PMIC_USB_ID | USB ID line (rev 5+) | libpowusb.so.1, mydp_mgr |
| 451 | 0x100078 | LMU_VDD_PWR_EN | backlight driver supply | bkltHAL-classic.so |

BB10's regulator config names value 0x10007B "PMIC_GPIO_19". If the values are 0x100068 + n
for PMIC GPIO n (**inferred**), the keys are PMIC GPIOs 6 (volume up), 21 (volume down) and
33 (mute), card detect is 28, SIM detect 34 and the backlight supply 16; 0x10002d, 0x10002e
and 0x100000 are outside that range (other PMIC inputs). Still unnamed: IDs 211 (0x100066)
and two entries with ID 0 (0x10007b, the `ucbrg` supply, and 0x100085).

### Asked for, but not on this board

Drivers also ask for IDs that the Classic's table does not have: camera CAM_1V2_EN (195),
CAM_RST_N (34), ISP_INT_N (10); audio SPARK_POWER (282); SlimPort SLIMPORT_3V3_EN (446);
wireless charging WCHG_EN_N (418); CAM_BB_INT (161); DISP_1V8_EN (432) and TP_1V8_EN (171)
from the touch driver; USB ID TX/RX (248/249, only on other revisions); a second Wi-Fi
interrupt (422). On this board those signals are absent or driven another way.

## Still to find

Names of the last 8 MSM pin IDs (sensor and hall interrupts are probably among them);
confirmation of SDCC4 for Wi-Fi; part numbers of the trackpad, front camera, fuel gauge and
the "spark" audio chip.
