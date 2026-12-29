<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Performance techniques of MSM8960 / APQ8064 projects, and what they mean for the BlackBerry Classic (Q20) Android 11 tree

Research date: 2026-12-09. Target: LineageOS 18.1 (Android 11), 32-bit ARM, MSM8960 (2x Krait, Adreno 225),
2 GiB RAM, Linux 3.4.113, handoff from BB10, system/vendor/userdata as dm-linear devices on the eMMC.

Paths of our tree are given relative to the root of this repository (`devices/classic/android-11/device/<file>`,
`kernel/msm8960/<file>`, `docs/<file>`). Paths of other projects are given as `owner/repo@commit path`.

## Legend

- **[V]** verified: the file was read at the commit given (GitHub API or android.googlesource.com).
- **[I]** inferred: reasoning from source code or general kernel/Android behaviour. No reference tree was seen doing it,
  or the effect on our phone is not measured.
- **[Q20]** what our tree or kernel does today, verified by reading our files (`device.mk`, `system.prop`,
  `vendor.prop`, `gfx-*.prop`, `init.classic.rc`, `fstab.classic*`, `kernel/msm8960/out/q20_android_defconfig/kernel.config`,
  the kernel patches, `docs/status.md`, `docs/hardware/suspend.md`).

Every change proposed here can be measured with our own `tools/perf/run.sh` (boot, launch, memory, cpu, ui,
battery). The README of that tool says to change one setting at a time and compare. That is the way to use this list.

---

## 0. What makes the Q20 different (read this first)

Most performance work on MSM8960 phones is about the CPU governor, hotplug and thermal throttling. On the Q20 most of
that has nothing to act on yet. Facts from our tree:

| Fact | Where | Consequence |
|---|---|---|
| The release kernel has `CONFIG_CPU_FREQ=y` and `CONFIG_CPU_FREQ_MSM=y`, with the `performance` governor as default (`CONFIG_CPU_FREQ_DEFAULT_GOV_PERFORMANCE=y`). The cores nevertheless stay at the 1512 MHz BB10 left (1150 mV, fast PVS column): `docs/status.md` lists CPU frequency scaling as not working | [Q20] `kernel/msm8960/out/q20_android_defconfig/kernel.config`; `docs/status.md` | Governor tunables, input boost, power HAL boosts and frequency-based thermal limits do nothing today. CPU speed is already the maximum |
| The only route to another CPU clock is the `q20_cpufreq=on` switch described in `docs/hardware/suspend.md`: upstream's Krait clock switch between HFPLL and PLL8 (1512, 756 or 384 MHz, mux only, no voltage write, no cpufreq driver registered), patches 0102 and 0104 of upstream commit `210f703`, test configuration only. It is not merged into this fork's kernel series, and none of the boot command lines in `devices/classic/boot/*.json` sets it | [Q20] `docs/hardware/suspend.md`; [V] `meowingwhitey/bb2droid@210f703` patch `0102-ARM-msm-Q20-Krait-clock-switch-between-HFPLL-and-PLL.patch` | A first actuator for screen-off saving and thermal step-down. Without a cpufreq driver no governor can use it |
| The idle loop spins. The release kernel has `CONFIG_Q20_NO_WFI=y`. Patch 0110 says both cores spin at 1512 MHz about 93 % of the time on an idle phone. WFI (`CONFIG_Q20_IDLE`, patch 0110) is in the test configuration only | [Q20] `kernel/msm8960/patches/0110-*.patch`, release and test `.config` | The largest power and heat cost of the phone. No thermal headroom is ever recovered |
| CPU1 cannot be taken offline | [Q20] `docs/status.md` | mpdecision, msm_hotplug, intelli-plug and the msm_thermal core control do not apply. Both cores are always online, which is what you want for UI anyway |
| GPU fixed at 192 MHz (`q20_gpu_mhz=192`; 128 MHz default), never clock gated, kgsl power scaling refuses all policies, no msm_bus table | [Q20] patches 0034, 0049; all four `devices/classic/boot/*.json` | Stock MSM8960 runs the Adreno 225 at 400/300/200/128/27 MHz with bus votes up to 3968 MB/s ([V] `LineageOS/android_kernel_sony_msm8x60@e52cfeaf arch/arm/mach-msm/devices-8960.c`, `kgsl_3d0_pdata`, `grp3d_*_vectors`). BB10 ran it at 200 and 266.7 MHz (patch 0049 text) |
| Multimedia fabric at 76.8 MHz (`q20_mmfab=76800` in all four boot JSONs). The RPM request is capped at 177780 kHz | [Q20] patch 0041, boot JSONs | MDP and GPU memory traffic go through this bus. Patch 0041 measured 77 ms per frame to the panel and 44 ms GPU fill at 3.375 MHz before the fix. It is still well below stock |
| eMMC (SDCC1) runs **PIO**, 8-bit, at most 48 MHz, no HS200, no packed writes, no bus voting | [Q20] patch 0081 (`q20_sdc1_sup_clk_rates` 400k/24M/48M, "No .uhs_caps2 (no HS200), no .packed_write, no bus voting") | Patch 0051 measured PIO on the SD host at 8.8 MB/s read "with interrupts off on that core" and a core busy. Stock MSM8960 SDCC1 is 8-bit up to 96 MHz, HS200, packed writes, BAM DMA ([V] `LineageOS/android_kernel_sony_msm8x60@e52cfeaf arch/arm/mach-msm/board-8960-storage.c`, `msm8960_sdc1_data`). On the eMMC install, every page fault and every dex2oat write costs CPU time with interrupts off |
| Android 11 on 3.4: no PSI, no `CONFIG_CPUSETS`, no schedtune | [Q20] release `.config` | Android 11 task profiles put background apps in schedtune and cpuset groups ([V] AOSP `android-11.0.0_r48 system/core/libprocessgroup/profiles/task_profiles.json`: `HighEnergySaving` → schedtune `background`, `ProcessCapacityLow` → cpuset `background`, `SCHED_SP_BACKGROUND` = HighEnergySaving + LowIoPriority + TimerSlackHigh). None of these controllers exist here, so a background app competes with the foreground app on equal terms |
| `init.classic.rc` lines 623-624 write `/dev/cpuctl/background/cpu.shares 52` and `/dev/cpuctl/dex2oat/cpu.shares 52` after boot | [Q20] `devices/classic/android-11/device/rootdir/etc/init.classic.rc` | Those groups are created by the **Android 12** `init.rc` ([V] `android-12.1.0_r27 rootdir/init.rc` lines 152-158). Android 11 `init.rc` creates no `/dev/cpuctl` sub-groups and its task profiles never use the `cpu` controller for these ([V] `android-11.0.0_r48`). So on the fork these two writes most likely fail and do nothing [I: check with `ls /dev/cpuctl` on the phone] |
| lmkd runs in in-kernel mode | [V] AOSP `android-11.0.0_r48 system/memory/lmkd/lmkd.cpp` lines 3055-3056: `use_inkernel_interface = has_inkernel_module` (minfree writable) | Same as the 12L comment in our `vendor.prop`: the `ro.lmk.*` tunables have no effect. Only the framework's minfree and adj values reach the kernel LMK |

**Since 0.3.13 two of these facts are out of date** (2026-12-29): the cores have three speeds with their voltages (kernel 0228 and 0229, a small
governor of its own and no cpufreq driver), and the GPU runs at 320 MHz (kernel 0227). The measurements of that day are in
[kernel/msm8960/README.md](../kernel/msm8960/README.md). In short: while an app starts the cores are 89 % busy and nothing waits for the storage, so
the processor is the limit. A third of its work was in the kernel, most of that page faults, and an app that has not been compiled takes up to
twice the work of one that has.

What follows from this: on the Q20 today the levers are I/O (PIO to DMA), the GPU clock and fabric, WFI, and the
priority of the UI over background work. The classic governor and hotplug tuning becomes relevant only once a
cpufreq driver exists.

---

## 1. Ranked summary: expected gain against risk for our tree

Ranking: gain for what a user notices (smoothness, app start, boot, heat, battery) against the risk of breaking
something, with effort noted. "Low risk" means a property or init line that can be reverted without a rebuild of the
kernel.

| # | Technique | Area | Expected gain | Risk / effort | Source | Our file(s) |
|---|---|---|---|---|---|---|
| 1 | Give the cpu cgroup a real hierarchy on Android 11: create `/dev/cpuctl/{top-app,foreground,background,system,rt}` in init and ship a `/vendor/etc/task_profiles.json` that points `HighEnergySaving`, `NormalPerformance`, `HighPerformance`, `MaxPerformance`, `RealtimePerformance` at the `cpu` controller, as Android 12 does; keep `background` at `cpu.shares 52` | Scheduling, UI smoothness | High (background apps and services stop competing equally with the foreground app) [I] | Low. No kernel change: `CONFIG_CGROUP_SCHED=y` and the cpu cgroup already has `allow_attach` (CAP_SYS_NICE) | [V] AOSP 12.1 `task_profiles.json` and `init.rc`; [V] A11 `task_profiles.cpp` loads and overrides vendor profiles by name; [V] kernel `kernel/sched/core.c` `cpu_cgroup_subsys.allow_attach`. No reference tree does this [I] | `rootdir/etc/init.classic.rc`, new `configs/task_profiles.json`, `device.mk` |
| 2 | `sys.use_fifo_ui=1` | UI smoothness | Medium-high (UI thread and RenderThread of the top app run SCHED_FIFO and preempt dex2oat, sync and background apps) | Low-medium (an RT thread that spins can starve its core for up to 950 ms/s). One line, revert by property | [V] `followmsi/android_device_asus_flo@34e0b2dd` (los-18.1, Android 11) and `@309119c1` (los-19.1) `system.prop`; [V] A11 `ActivityManagerService.java` reads it | `system.prop` |
| 3 | eMMC through the SDCC1 BAM (port the SDC3 BAM path of patch 0051 to SDCC1), then 96 MHz / HS200 and packed writes as stock. **The BAM part is done** (fork kernel 0180, `q20_emmc_dma=on`; on the phone on 2026-12-11 with the test kernel: 64 MiB read in 3.2-4.9 s against 19.7 s in PIO, 64 MiB written and synced in 3.4 s against 19.2 s, `sys.boot_completed` at 61 s of uptime against about 100). 96 MHz, HS200 and packed writes are not done | I/O, boot, app start, jank during installs | Very high on the eMMC install (PIO costs a core with interrupts off) | High effort, medium-high risk (it is BB10's eMMC; the write fence must stay in front) | [V] stock `msm8960_sdc1_data` (BAM, 96 MHz, HS200, packed writes) in `LineageOS/android_kernel_sony_msm8x60@e52cfeaf`; [Q20] patch 0051 for SDC3 | kernel patches (`board-q20-sd.c` / the eMMC board file), `devices/classic/boot/*-emmc.json` |
| 4 | WFI in the idle loop in the release kernel (patch 0110), plus upstream's slower polls while blanked (`q20_screenoff=on`, upstream patch 0103) | Power, heat; indirectly sustained performance | Very high for battery and temperature; neutral to positive for speed | Medium (the patch already checks the SPMs and falls back) | [Q20] patch 0110 (test config); every reference tree enables idle low-power modes: [V] blue-common `init.board.perf.rc`, flo `init.flo.power.rc`, Samsung `init.qcom.power.rc`, HTC m7 `init.qcom.power.rc` (`pm_8x60/modes/cpu*/.../idle_enabled 1`) | `kernel/msm8960` defconfig and patches |
| 5 | Pin post-boot dex2oat to CPU0: `dalvik.vm.dex2oat-cpu-set=0` (keep `dex2oat-threads=1`); at boot `dalvik.vm.boot-dex2oat-cpu-set=0,1` | UI during installs and Play updates | Medium (CPU1 stays free for the UI while the Play Store updates apps) | Low (property, read by installd at each run) | [V] `unlegacy-devices/android_device_samsung_jf-common@c602f8ff` `system_prop.mk` (uses the property, with all cores); [V] A11 `installd/dexopt.cpp` lines 370-378 | `system.prop` |
| 6 | Raise the fabric clock (`q20_mmfab` towards the 177780 kHz cap) and then the GPU clock (PLL2: 200/266.7 MHz as BB10, later 300/400 MHz as stock) | UI smoothness, frame time | Very high (GPU at 48 % of stock clock behind a slow bus) | Medium-high (RPM request, VDD_DIG level; patch 0049 already checks VDD_DIG) | [V] stock pwrlevels and bus votes in `devices-8960.c`; [Q20] patch 0041 and 0049 notes | `devices/classic/boot/*.json`, `board-q20-gpu.c`, `board-q20-clkmeas.c` |
| 7 | Read-ahead on the dm devices of the eMMC install (`/sys/block/dm-0,1,2/queue/read_ahead_kb`), not only on `mmcblk0` | Boot, app start | Medium (file reads on `/system` use the queue of `dm-0`, which keeps the 128 KiB default) [I] | Low | [V] read-ahead pattern 512→128/256 (HTC m7, flo) and 2048→128 (mako); dm behaviour [I] | `rootdir/etc/init.classic.rc` |
| 8 | I/O scheduler with priorities that Android 11 can use: either ROW (`CONFIG_IOSCHED_ROW=y`, default row) or CFQ with `CONFIG_BLK_CGROUP` + `CONFIG_CFQ_GROUP_IOSCHED` and `slice_idle 0`, so that A11's `LowIoPriority` (blkio `background` weight 200 vs 1000) works | I/O latency under writes | Medium | Low (config options already in the source; deadline remains the fallback) | [V] HTC m7 kernel `htc-msm8960-dev/android_kernel_htc_msm8960@032c3f52` `m7_defconfig` (`CONFIG_DEFAULT_ROW=y`); [V] followmsi flo kernel `lineageos_flo_defconfig` (`BLK_CGROUP`, `CFQ_GROUP_IOSCHED`) with `init.flo.rc` cfq + `slice_idle 0`; [V] A11 `init.rc` lines 154-167 | `kernel/msm8960` defconfig, `init.classic.rc` |
| 9 | System server compiled with `speed` instead of `speed-profile` (drop `PRODUCT_SYSTEM_SERVER_COMPILER_FILTER`) | App start, system responsiveness | Medium (less JIT/interpretation in system_server) | Low (larger odex, a few tens of MiB of clean, evictable pages) [I] | [V] A11 `build/soong/dexpreopt/dexpreopt.go` lines 408-414: default is `speed`; flo and jf use `speed-profile` taken from the Go configuration | `device.mk` |
| 10 | Boot trims: lower `board_q20_gpu.delay_ms` (8000 ms; init waits for `/dev/kgsl-3d0` at early-boot), boot animation off in the release JSONs, `logkmsg` off in measured dev boots, zram `swapon_all` at `sys.boot_completed` | Boot time | Low-medium (seconds) | Low | [V] blue-common `init.target.rc` and HTC m7 `init.qcom.rc` (swapon at boot completed); the rest [I] | `devices/classic/boot/*.json`, `init.classic.rc` |
| 11 | Power policy without a governor: once the `q20_cpufreq` clock switch is merged and in the release kernel, a minimal AIDL power HAL whose `setMode(INTERACTIVE,false)` writes 384 MHz and `true` writes 1512; later a real cpufreq driver with interactive + `cpu_boost` and a temperature step-down | Power, heat | High once the clock switch is available | Medium-high effort | [V] Samsung msm8960 power HAL (boostpulse on INTERACTION/LAUNCH, screen-off tunables); [V] mako power HAL; [V] blue-common and m7 governor and `cpu_boost` values; [V] 8960 `msm_thermal_pdata`; [V] upstream 0102 | new `power/` module, `init.classic.rc`, kernel |
| 12 | HWUI swap behaviour: measure `debug.hwui.use_partial_updates=false` (discard instead of EGL_BUFFER_PRESERVED); optional `ro.hwui.render_ahead=1` | Frame time on the 192 MHz GPU | Low-medium, unknown sign | Low (runtime property / one ro. property) | [V] A11 `libs/hwui/Properties.cpp`; [Q20] note in `init.classic.rc`; no reference tree uses them [I] | `gfx-sw.prop` or `init.classic.rc` |
| 13 | zram 768 MiB-1 GiB, `swappiness` between 60 and 100 | Memory pressure, fewer cold restarts | Low-medium | Low | [V] blue-common 768 MiB, swappiness 60 (1 GiB RAM); [V] HTC m7 1 GiB lz4, `max_comp_streams=3` (2 GiB RAM) | `fstab.classic*`, `init.classic.rc` |
| 14 | `ro.config.max_starting_bg=3` | Contention after boot (BOOT_COMPLETED service storm) | Low-medium | Low | [V] A11 `ActiveServices.java` (default 8 when not low-RAM); no reference tree [I] | `system.prop` |
| 15 | USAP pool (`persist.device_config.runtime_native.usap_pool_enabled=true`), `ro.zygote.disable_gl_preload` | Cold app start vs memory | Unknown sign, measure | Low | [V] jf-common `system_prop.mk` (both) | `system.prop`, `init.classic.rc` |
| 16 | KSM after boot with the deferrable timer | Memory | Low on 2 GiB | Low | [V] blue-common, Samsung msm8960-common, Motorola msm8960-common | `init.classic.rc` |
| 17 | Kernel trims: `CONFIG_MMC_BLOCK_BOUNCE` off once the eMMC uses DMA, `SCHEDSTATS`/`KALLSYMS_ALL` off | Small | Very low | Low | [V] blue_mint_defconfig has no `MMC_BLOCK_BOUNCE`; references keep `SCHEDSTATS` | defconfig |

### Not applicable now (and why)

| Technique | Status for the Q20 |
|---|---|
| interactive/ondemand tunables, `cpu_boost` input boost, `scaling_min_freq` | The cpufreq core and `CPU_FREQ_MSM` are built, but the clock does not move (section 0). The `cpu_boost` module is already built (it is compiled with `CONFIG_CPU_FREQ`, [V] `drivers/cpufreq/Makefile` line 2 of our kernel base) and becomes useful once frequency changes actually happen |
| mpdecision, msm_mpdecision, msm_hotplug, intelli-plug, mako_hotplug | CPU1 cannot go offline, and with two cores keeping both online is what every reference does (flo and blue write `cpu1/online 1`) |
| msm_thermal (`CONFIG_THERMAL_MONITOR`), thermald/thermal-engine configs | They throttle through cpufreq and core control. Our thermal protection is the board code's shutdown thresholds |
| kgsl GPU governor (`pwrscale/trustzone/governor ondemand`, msm_dcvs GPU slack) | GPU clock is fixed and the trustzone policy is not built (patch 0034) |
| QTI power HAL `android.hardware.power-service-qti` | On msm8960 it acts through perfd (`ro.vendor.extension_library=libqti-perfd-client.so`) ([V] `LineageOS/android_vendor_qcom_opensource_power@46ec6ba9` `power-8960.c`, `utils.c`). Without the perfd blob and a working clock it does nothing |
| `ro.hwui.*` cache sizes (flo `system.prop`) | Dead since the Skia pipeline: A11 HWUI reads no `ro.hwui.*_cache_*` property ([V] A11 `Properties.cpp`/`.h`) |
| PSI and userspace lmkd tunables (`ro.lmk.*`) | No PSI in any 3.4 kernel checked; lmkd stays in in-kernel mode (section 4) |
| `debug.renderengine.backend=threaded` (flo los-19.1, jf) | Android 12 only. A11 RenderEngine has only GLES ([V] A11 `libs/renderengine/RenderEngine.cpp`) |
| `ro.config.low_ram=true` | None of the 2 GiB references set it ([V] blue, flo, htc, m7, jf, mako files read); Go settings are for 1 GiB and less |

---

## 2. CPU: governors, boost, hotplug, thermal

### 2.1 What the reference trees do

**Sony blue-common, Android 11** (MSM8960 + Adreno 225, the closest match: same SoC, same kernel repository)
[V] `LineageOS/android_device_sony_blue-common@5da31eed98577ec9feb8d5a42dfd04d09601cd1d` (lineage-18.1),
`rootdir/init.board.perf.rc`, organisation LineageOS:

```
write /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor interactive
write /sys/devices/system/cpu/cpufreq/interactive/above_hispeed_delay 20000
write /sys/devices/system/cpu/cpufreq/interactive/boost 1            # during boot; 0 at sys.boot_completed
write /sys/devices/system/cpu/cpufreq/interactive/go_hispeed_load 99
write /sys/devices/system/cpu/cpufreq/interactive/hispeed_freq 1026000
write /sys/devices/system/cpu/cpufreq/interactive/io_is_busy 1
write /sys/devices/system/cpu/cpufreq/interactive/max_freq_hysteresis 100000
write /sys/devices/system/cpu/cpufreq/interactive/min_sample_time 40000
write /sys/devices/system/cpu/cpufreq/interactive/target_loads 90
write /sys/devices/system/cpu/cpufreq/interactive/timer_rate 30000
write /sys/class/kgsl/kgsl-3d0/pwrscale/trustzone/governor ondemand
write /sys/module/cpu_boost/parameters/boost_ms 20
write /sys/module/cpu_boost/parameters/sync_threshold 1458000
write /sys/module/cpu_boost/parameters/input_boost_freq 1350000
write /sys/module/cpu_boost/parameters/input_boost_ms 40
write /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq 384000
write /sys/module/msm_thermal/parameters/enabled N
write /sys/module/msm_thermal/core_control/enabled 1
```
Thermal: a `thermald.conf` with `tsens_tz_sensor0` steps 65/90/93/96/99/102 °C → 1512/1296/1188/918/756/648 MHz and
shutdown at 105 °C; `pa_therm0` 43/50/55 °C with CPU+LCD caps, shutdown at 69 °C ([V] `configs/thermald.conf`).

**Samsung msm8960-common, Android 7.1** (Galaxy S3 LTE family, MSM8960) [V]
`LineageOS/android_device_samsung_msm8960-common@a7b3e04537f963699db80392bad6c4137bfaa952` (cm-14.1), own power HAL
`power/power.c` + `power/power.h`: interactive governor; on `POWER_HINT_INTERACTION`, `LAUNCH` and `CPU_BOOST` it
writes `boostpulse`; profiles (balanced): `boostpulse_duration 40000`, `go_hispeed_load 90` (110 with screen off),
`hispeed_freq 1134000`, `timer_rate 20000` (50000 off), `above_hispeed_delay "19000 1400000:39000"`, `io_is_busy 1`,
`min_sample_time 39000`, `max_freq_hysteresis 99000`, `target_loads "85 1500000:90"` (`"95 1512000:99"` off),
`scaling_max_freq 1512000` (1026000 in power save). `init.qcom.power.rc`: GPU `trustzone/governor ondemand`, BFQ and
KSM after boot, mpdecision started at boot completed.

**Motorola msm8960-common, Android 7.1** (Razr HD/M, Atrix HD) [V]
`LineageOS/android_device_motorola_msm8960-common@09ad7ec4381f46a47f9272661027f8d54f35bee3` (cm-14.1):
`init.qcom.post_boot.sh` sets interactive, `io_is_busy 1`, msm_dcvs GPU slack 20000 µs, msm_mpdecision parameters;
`init.qcom.rc` sets `cpu_boost` `boost_ms 20`, `sync_threshold 1026000`, `input_boost_freq 1512000`, `input_boost_ms 40`.

**HTC One M7 (APQ8064T), Android 12.1** [V]
`htc-msm8960-dev/android_device_htc_m7-common@c1320c6a88c3e8765f3cee32ac209048e35cf13a` (lineage-19.1),
`rootdir/etc/init.qcom.power.rc`: ondemand with Qualcomm extensions (`sampling_rate 50000`, `up_threshold 90`,
`io_is_busy 1`, `sampling_down_factor 4`, `up_threshold_multi_core 70`, `optimal_freq 1458000`, `sync_freq 1566000`,
`up_threshold_any_cpu_load 80`), `cpu_boost` (`boost_ms 20`, `sync_threshold 1566000`, `input_boost_freq 1458000`,
`input_boost_ms 40`), msm_mpdecision kernel parameters and the mpdecision blob. Notable for boot time: the
`enable-low-power` trigger runs at `sys.boot_completed=1`, so the whole boot runs on the kernel's default
`performance` governor ([V] kernel `m7_defconfig`: `CONFIG_CPU_FREQ_DEFAULT_GOV_PERFORMANCE=y`).

**Asus Nexus 7 2013 flo (APQ8064), Android 11/12** [V] `followmsi/android_device_asus_flo@34e0b2dd7accebbe4e6c2089620154ebf1e04edf`
(los-18.1) and `@309119c16b4a2355e2ce65218a956698182f61d6` (los-19.1), author followmsi, `rootdir/etc/init.flo.power.rc`
(identical in both): ondemand, `up_threshold 90`, `sampling_rate 50000`, `io_is_busy 1`, `sampling_down_factor 2`,
`down_differential 10`, `up_threshold_multi_core 70`, `down_differential_multi_core 3`, `optimal_freq 918000`,
`sync_freq 1026000`, `input_boost 1134000`, `up_threshold_any_cpu_load 80`, `scaling_min_freq 384000`; mpdecision
blob started at `dev.bootcomplete`.

**LG Nexus 4 mako (APQ8064), Android 8.1** [V] `LineageOS/android_device_lge_mako@5b211791f83b63a22c0d6055d256de71b484345b`
(lineage-15.1): interactive with `go_hispeed_load 100`, `hispeed_freq 1512000`, `target_loads "35 486000:40 702000:45
1026000:60 1134000:70 1242000:75 1458000:85 1512000:95"`, `timer_rate 20000`, `min_sample_time 40000`,
`max_freq_hysteresis 60000`, `timer_slack 40000`, `boost 1`, `input_boost_freq 1242000`, `boostpulse_duration 1000000`;
power HAL `power/power_mako.c` writes `interactive/boost` on INTERACTION/LAUNCH and lowers `hispeed_freq` to 1026000
with the screen off.

Hotplug: every two-core MSM8960 tree keeps CPU1 online (`write /sys/devices/system/cpu/cpu1/online 1`; blue, Samsung,
Motorola). Quad-core trees use the mpdecision blob or the kernel's `msm_mpdecision`. No reference on Android 10+ uses a
third-party hotplug driver (msm_hotplug, intelli-plug). [V] The kernels checked contain only `msm_mpdecision.c`
(sony msm8x60, Samsung d2, HTC msm8960, Samsung msm8974).

msm_thermal defaults for the SoC: [V] `LineageOS/android_kernel_sony_msm8x60@e52cfeaf arch/arm/mach-msm/board-8960.c`
`msm_thermal_pdata = { .sensor_id = 0, .poll_ms = 250, .limit_temp_degC = 60, .temp_hysteresis_degC = 10, .freq_step = 2 }`
(mako `board-mako.c`: same with `sensor_id = 7`).

Stock MSM8960 frequency/voltage table (fast PVS, the column of this phone per upstream patch 0102): 384 MHz 850 mV …
1026 MHz 1025 mV … 1512 MHz 1150 mV ([V] `acpuclock-8960.c` `acpu_freq_tbl_fast`).

### 2.2 What our tree does

[Q20] `init.classic.rc` "on boot": governor lines commented out ("Governor and frequency table are not decided yet");
mpdecision not used. Kernel: `CONFIG_CPU_FREQ=y`, `CONFIG_CPU_FREQ_MSM=y`, default governor performance, interactive
built, ondemand not built, no `CONFIG_THERMAL_MONITOR`, no `CONFIG_MSM_DCVS`. The clock does not change on its own
(`docs/status.md`); the `q20_cpufreq=on` switch of `docs/hardware/suspend.md` is upstream test-configuration work,
not in this fork's patch series, and set by no boot command line. The interactive governor of our kernel base exposes
`target_loads`, `above_hispeed_delay`, `hispeed_freq`, `go_hispeed_load`, `min_sample_time`, `timer_rate`,
`timer_slack`, `boost`, `boostpulse`, `boostpulse_duration`, `io_is_busy`, `max_freq_hysteresis`
([V] `drivers/cpufreq/cpufreq_interactive.c`), and `cpu_boost` exposes `boost_ms`, `sync_threshold`,
`input_boost_freq`, `input_boost_ms` ([V] `drivers/cpufreq/cpu-boost.c`).

### 2.3 Judgement for the Q20

1. **WFI first** (ranked #4). It is the only power/thermal actuator that works without new drivers. Reference trees
   all enable WFI, retention and power collapse in idle; we cannot use retention or power collapse (no RPM sleep set,
   `docs/hardware/suspend.md`), but WFI alone stops the spin. Speed stays the same because the core clock is unchanged
   when busy.
2. **Interim policy with the clock switch** (ranked #11): once upstream's 0102/0104 (`q20_cpufreq=on`) are merged and
   moved to the release kernel, switch to 384 MHz with the screen off and back to 1512 MHz with it on. The natural hook
   is a minimal power HAL, as the Samsung and mako HALs do with `setInteractive` [V]. Without a cpufreq driver the
   governor cannot do it.
3. **Later, with a cpufreq driver over the three steps (384/756/1512)**: interactive with `hispeed_freq 1512000`,
   `go_hispeed_load 90`, `target_loads 85`, `timer_rate 20000`, `min_sample_time 40000`, `max_freq_hysteresis 100000`,
   `io_is_busy 1` (values from blue and Samsung), `cpu_boost input_boost_freq 1512000 input_boost_ms 40` (Motorola),
   `boost 1` during boot and 0 at `sys.boot_completed` (blue), or keep `performance` until boot completed (HTC m7).
   With only three steps and no voltage change, 756 MHz saves only the dynamic part proportional to frequency [I].
4. **Thermal**: when a clock actuator exists, a step-down inside the kernel board code (`q20_thermal.c`) modelled on
   `msm_thermal_pdata` (poll 250 ms, limit 60 °C, hysteresis 10 °C) is simpler than porting thermal-engine. The TSENS
   calibration of our tree is still a guess (`docs/status.md`), so thresholds should keep the 10 °C margin our Thermal
   HAL already applies while the calibration is an estimate [I].

### 2.4 Scheduling priority on Android 11 without schedtune or cpusets (item #1)

Verified building blocks:
- A11 `task_profiles.cpp` loads `/vendor/etc/task_profiles.json` after the system file; a profile with an existing
  name has its content moved into the existing object, "because old profile might be referenced from an aggregate
  profile if vendor overrides task profiles" (lines 359-363, 466-474). So overriding the five profile names is enough;
  the `SCHED_SP_*` aggregates follow.
- A11 profile names that exist: `HighEnergySaving`, `NormalPerformance`, `HighPerformance`, `MaxPerformance`,
  `RealtimePerformance` (all schedtune today). Android 12.1 points them at the `cpu` controller with paths
  `background`, `system`, `foreground`, `top-app`, `rt` and creates those directories in `init.rc` (lines 152-172).
- Our kernel's cpu cgroup has `allow_attach = subsys_cgroup_allow_attach` (CAP_SYS_NICE), so system_server may move
  app threads ([V] `kernel/sched/core.c` 8383-8394). The cpuset subsystem has no such hook ([V] `kernel/cpuset.c`), which
  is one more reason to use the cpu controller rather than enabling cpusets.

Sketch [I]: in `init.classic.rc` `on init`, `mkdir /dev/cpuctl/<g>` for `top-app foreground background system rt`,
`chown system system` on each directory and its `tasks`, `chmod 0664` on `tasks`, and keep `write
/dev/cpuctl/background/cpu.shares 52` (lines 623-624 then have a group to write to); ship `configs/task_profiles.json`
to `/vendor/etc/task_profiles.json` with the five profiles as `JoinCgroup` on controller `cpu`. Leave out `dex2oat`
(no such profile in A11; use `dalvik.vm.dex2oat-cpu-set` instead, and drop the `/dev/cpuctl/dex2oat` line).
`CONFIG_RT_GROUP_SCHED` is off in our kernel, so the `rt` group needs no `cpu.rt_runtime_us`.

---

## 3. Power HAL on Android 10+

- [V] Sony blue, flo, HTC msm8960/m7 and jf all ship `android.hardware.power-service-qti` (AIDL, Android 11+). Its
  msm8960 back end `power-8960.c` only sets the profile (`CPUS_ONLINE_MIN_2` for high performance) and video hints, all
  through perfd `perf_lock_acq` ([V] `LineageOS/android_vendor_qcom_opensource_power@46ec6ba9a67695cc90c23b122792b3b870aceb54`
  lineage-18.1, `power-8960.c`, `utils.c` lines 63-104, `Android.mk` line 39). blue and m7 add
  `ro.vendor.extension_library=libqti-perfd-client.so` and the perfd blob from the stock firmware.
- [V] Interaction boost on legacy HALs: Samsung `power.c` (boostpulse on INTERACTION/LAUNCH/CPU_BOOST, profile switching),
  mako `power_mako.c` (boost on INTERACTION/LAUNCH, hispeed limit with screen off).
- [Q20] `device.mk`: no power HAL ("The cpufreq governor and the input boost are left at fixed values in init.classic.rc").

Judgement: correct for now. The QTI HAL would be dead weight without perfd. When a clock switch is in the release
kernel, a small AIDL `android.hardware.power` service (a few hundred lines, `setMode(INTERACTIVE)` and
`setBoost(INTERACTION)`) writing to the switch or, later, to cpufreq sysfs is the right size [I].

---

## 4. Memory

### 4.1 zram, swappiness, page-cluster

| Tree | RAM | zram | Algorithm | swappiness | page-cluster | When swap starts | Source |
|---|---|---|---|---|---|---|---|
| Sony blue-common (A11) | 1 GiB | 768 MiB (`zramsize=805306368`) | lz4 (`init.board.perf.rc`) | 60 | 0 | `sys.boot_completed` (`init.target.rc`) | [V] `@5da31eed` |
| HTC m7-common (A12.1) | 2 GiB | 1 GiB, `max_comp_streams=3` | lz4 | default | 0 | `sys.boot_completed` (`init.qcom.rc`) | [V] `@c1320c6a` |
| Motorola msm8960-common (A7.1) | 1 GiB | 256 MiB | lz4 | default | 0 | `init.target.rc` | [V] `@09ad7ec4` |
| flo (A11/12) | 2 GiB | none | — | — | — | — | [V] `fstab.flo` |
| **Q20** | 2 GiB | 512 MiB, 2 streams | lz4 | 100 | 0 | `post-fs` stage (`swapon_all` before `/data`) | [Q20] `fstab.classic*`, `init.classic.rc` |

Judgement: our settings are in line. Options to measure with `tools/perf/run.sh <label> memory`: 768 MiB (blue) or
1 GiB (m7), and starting swap at `sys.boot_completed` as blue and m7 do (a small boot saving and no swap traffic during
the I/O-bound boot [I]). Keep `max_comp_streams 2` (two cores).

### 4.2 LMK and lmkd

- [V] Android 11 lmkd picks in-kernel mode when it can write `/sys/module/lowmemorykiller/parameters/minfree`
  (`lmkd.cpp` 3055-3056); `init.rc` makes it writable before `start lmkd` (A11 `init.rc` lines 388-392). The `ro.lmk.*`
  properties then do nothing.
- [V] No PSI in any 3.4 kernel checked: sony msm8x60 (ours), followmsi flo `followmsi-13`, HTC msm8960 lineage-19.1,
  Samsung d2 cm-14.1, Samsung msm8974 lineage-18.1. All keep `CONFIG_ANDROID_LOW_MEMORY_KILLER=y` (blue, flo, m7 defconfigs).
- [V] Our kernel base has memcg `vmpressure` (`mm/vmpressure.c`, Linaro 2012) and `extra_free_kbytes` /
  `min_free_order_shift` (`mm/page_alloc.c` 208-215), so A11's `sys.sysctl.extra_free_kbytes` and
  `min_free_order_shift 4` writes work.
- [V] The thresholds come from A11 `ProcessList.updateOomLevels`: with total RAM above 700 MiB the scale is 1, so
  minfree = 72/90/108/126/144/180 MiB (32-bit, no 64-bit adjustment); `extra_free_kbytes` = 720·720·4·3/1024 = 6075 KB
  unless the overlay changes it [I: arithmetic from the verified code].

Judgement: keep the in-kernel LMK, as every reference does. If the `memory` measurement shows apps coming back cold too
often, tune with `config_lowMemoryKillerMinFreeKbytesAdjust` (negative) in our framework overlay, not with `ro.lmk.*`.
Forcing userspace lmkd with vmpressure would need the LMK removed from the kernel; no reference does that on 3.4 [I].

### 4.3 KSM

[V] blue, Samsung and Motorola start KSM after boot: `deferred_timer 1`, `pages_to_scan 100`, `sleep_millisecs 2000`,
`run 1`. Our kernel has `CONFIG_KSM=y` and the deferred timer ([V] `mm/ksm.c` line 193 of our base). On 2 GiB with
zram the gain is small; worth one `memory` run, low priority.

### 4.4 Dalvik heap and low_ram

| Tree | heapstartsize | heapgrowthlimit | heapsize | heapminfree | heapmaxfree | Source |
|---|---|---|---|---|---|---|
| AOSP `phone-xhdpi-2048-dalvik-heap.mk` (ours) | 8m | 192m | 512m | 512k | 8m | [V] A11 file; [Q20] `device.mk` |
| blue-common (1 GiB) | 8m | 192m | 256m | 512k | 8m | [V] `product/dalvik.mk` |
| jf-common (2 GiB, A12) | 8m | 128m | 512m | 2m | 8m | [V] `jf-common.mk` |
| HTC msm8960-common (2 GiB, A12) | 16m | — | — | 2m | 8m | [V] `msm8960.mk` |
| Go (`go_defaults_common.prop`) | — | 128m | 256m | — | — | [V] A11 |

Judgement: keep the 2048 profile. `heapminfree 2m` (jf, HTC) means fewer GCs during app start at a small memory cost;
worth a `launch` run [I]. `ro.config.low_ram` stays unset (no 2 GiB reference sets it). Our `MALLOC_SVELTE := true`
already selects jemalloc instead of Scudo on Android 11 ([V] A11 `bionic/libc/Android.bp` lines 94-120 and
`soong_config.mk` line 140), which is what jf achieves with `PRODUCT_DISABLE_SCUDO` on 12.1. `MALLOC_SVELTE_FOR_LIBC32`
is not an Android 11 variable (harmless) [I: absent from A11 `soong_config.mk`].

---

## 5. ART, dex2oat, dexpreopt

| Setting | Q20 | References | Judgement |
|---|---|---|---|
| `PRODUCT_SYSTEM_SERVER_COMPILER_FILTER` | `speed-profile` [Q20] | `speed-profile` in flo, jf (from Go) [V]; AOSP default without it is `speed` [V] `dexpreopt.go` 408-414 | Try `speed` (ranked #9). We are not low-RAM and storage is not tight [I] |
| `PRODUCT_DEXPREOPT_SPEED_APPS += SystemUI` | yes | flo, LineageOS common [V] | keep |
| `PRODUCT_ALWAYS_PREOPT_EXTRACTED_APK` | true | flo, jf [V] | keep |
| `PRODUCT_USE_PROFILE_FOR_BOOT_IMAGE` + boot image profile | not set | jf, Go [V] | Smaller boot image, more JIT in framework code. Not for us unless memory becomes the limit [I] |
| `dalvik.vm.dex2oat-swap=false` | yes | blue, flo, htc, jf, mako [V] | keep |
| `dalvik.vm.dex2oat-threads` | 1 after boot, 2 at boot | jf 4 (all cores) [V] | keep |
| `dalvik.vm.dex2oat-cpu-set` / `boot-dex2oat-cpu-set` | not set | jf `0,1,2,3` [V]; A11 installd reads both [V] | add `0` after boot, `0,1` at boot (ranked #5) |
| `pm.dexopt.*` | A11 defaults: first-boot quicken, boot verify, install/bg-dexopt speed-profile [V] `runtime_libart.mk` | references leave defaults | keep |
| `persist.device_config.runtime_native.usap_pool_enabled` | not set | jf `true` [V] | measure cold starts (ranked #15) |
| `ro.zygote.disable_gl_preload` | true on sw paths only | jf `true` [V] | On adreno our tree preloads the blobs; keep unless zygote memory matters [I] |
| userdebug preopt | `lineage_classic-userdebug` | A11 non-eng builds preopt everything [V] `dex_preopt_config.mk` 29-33 | already done |

---

## 6. I/O

### 6.1 Scheduler and read-ahead in the references

| Tree | Early boot | After boot | Source |
|---|---|---|---|
| blue-common (A11) | kernel default (cfq [I]) | `bfq` on mmcblk1 + `slice_idle 0` [V]; but `blue_mint_defconfig` at `e52cfeaf` does not enable BFQ, so the write probably fails there [I] | `init.board.perf.rc` |
| HTC m7 (A12.1) | noop, read-ahead 512 KiB | bfq | `init.qcom.power.rc` [V]; kernel default ROW [V] `m7_defconfig` |
| flo (A11/12) | noop, 512 KiB | cfq, `slice_idle 0`, 256 KiB | `init.flo.rc` [V]; kernel `BLK_CGROUP`, `CFQ_GROUP_IOSCHED`, BFQ [V] |
| mako (A8.1) | noop, 2048 KiB | bfq, 128 KiB | `init.mako.power.rc` [V] |
| Samsung msm8960 (A7.1) | — | bfq | `init.qcom.power.rc` [V] |
| **Q20** | deadline, 512 KiB on mmcblk0 | deadline, 128 KiB on mmcblk0; dirty 4/16 MiB, expire 2 s; `add_random 0` | [Q20] `init.classic.rc` |

### 6.2 Judgement for the Q20

1. **PIO is the bottleneck on the eMMC install** (ranked #3). Patch 0051 already did the BAM work for SDC3 and stock
   8960 uses the SDCC1 BAM with bus voting [V]. Until then, every scheduler choice is second order.
2. **Read-ahead on dm devices** (ranked #7). `/system`, `/vendor` and `/data` are `dm-0`, `dm-1`, `dm-2`
   (`fstab.classic.emmc`). File read-ahead uses the queue of the device that holds the file system, and a dm device
   gets its own queue with the 128 KiB default [I: 3.4 `blk_alloc_queue` sets `ra_pages` from `VM_MAX_READAHEAD`].
   Our writes go to `mmcblk0` only. Write the same 512/128 values to `dm-0..2` (the files exist only on the eMMC
   flavour; a missing node only logs an error). Check on the phone with `cat /sys/block/dm-0/queue/read_ahead_kb`.
3. **Scheduler with priority** (ranked #8). Deadline (ours) already favours reads. Two verified alternatives:
   ROW (HTC m7 kernel default; in our source with `default y`, our defconfig turns it off) or CFQ with
   `CONFIG_BLK_CGROUP=y` + `CONFIG_CFQ_GROUP_IOSCHED=y` and `slice_idle 0` (flo). The CFQ route makes Android 11's
   `LowIoPriority` work: A11 `init.rc` creates `/dev/blkio/background` with `blkio.weight 200` against 1000 for the
   root, `group_idle 0` [V], and `SCHED_SP_BACKGROUND` includes `LowIoPriority` [V]. Our comment "3.4 has no
   BLK_CGROUP" is not right: 3.4 has the option, our defconfig leaves it off. With dm-linear the bio is resubmitted in
   the context of the submitting task, so the group is kept [I]. Measure `launch` with a Play Store update running.
4. The dirty-page limits are fine. Note that A11 `init.rc` itself writes `dirty_expire_centisecs 200` and
   `dirty_background_ratio 5` for every device ([V] lines 857-859), not only for low_ram as our comment says.

---

## 7. Graphics

### 7.1 References

| Property | blue (A11) | flo los-18.1 (A11) | HTC msm8960 (A12.1) | jf (A12.1) | Q20 |
|---|---|---|---|---|---|
| `debug.hwui.use_buffer_age` | false | false | false | false | false (true on adreno) |
| `debug.sf.latch_unsignaled` | 1 | 1 | 1 | 1 | 0 |
| backpressure | `enable_gl_backpressure=1` | `enable_gl_backpressure=1` | `disable_backpressure=1` | `disable_backpressure=1` | `enable_gl_backpressure=0` |
| composition | `debug.composition.type=dyn`, `persist.hwc.mdpcomp.enable=true` (CAF hwcomposer.msm8960) | mdpcomp | dyn, mdpcomp | — | HWC2OnFbAdapter, all GPU |
| `sys.use_fifo_ui` | — | **1** | — | — | — |
| `ro.opengles.version` | 131072 | 196608 (Adreno 320) | 196608 | — | 131072 |
| renderengine | (gles) | (gles) | — | threaded (A12) | gles |
| `ro.hwui.*` caches | — | set (dead on A11) | — | — | — |
| GPU governor | `trustzone/governor ondemand` | — | — | — | fixed clock |

Sources: [V] blue `product/display.mk`, `product/qcom-display.mk`, `init.board.perf.rc`; flo `system.prop` at both
commits; HTC `system_prop.mk` at `8cf25d26`; jf `system_prop.mk` at `c602f8ff`.

### 7.2 Judgement for the Q20

1. **Clock and bus** (ranked #6): our GPU ran at 192 MHz until 0.3.12, 320 since (stock 400) behind a 76.8 MHz fabric. Frame time is bound by
   these. The board code already has the pieces (`q20_mmfab` up to 177780 kHz, a VDD_DIG check in 0049). Step the
   fabric first (`tools/perf ui` reads `flip_hist`), then a PLL2 rate.
2. **`sys.use_fifo_ui=1`** (ranked #2): verified on flo for Android 11 and 12. On two cores where background work has
   no cgroup penalty (section 0), this is the cheapest way to keep the UI thread and RenderThread on time.
3. **HWUI swap mode** (ranked #12): our blobs have neither `EGL_EXT_buffer_age` nor `EGL_KHR_partial_update`, so HWUI
   uses EGL_BUFFER_PRESERVED ([Q20] comment in `init.classic.rc`). Preserving the previous frame costs a full-surface
   copy on many GPUs [I]; `debug.hwui.use_partial_updates=false` switches to discard and full redraw. Measure both with
   `tools/perf ui`. `ro.hwui.render_ahead` (0-2, [V] A11 `Properties.cpp` lines 40-41 and 129-130) queues frames ahead;
   it trades latency and one buffer for throughput [I].
4. `latch_unsignaled` / backpressure: our composer path has no fences
   (`ro.surface_flinger.running_without_sync_framework=true`), so the reference values do not transfer directly; leave
   as is.
5. vsync phase offsets: the two experimental `ro.surface_flinger.vsync_*_phase_offset_ns` lines in `gfx-60hz.prop`
   are read by Android 11 too ([V] A11 `Scheduler/PhaseOffsets.cpp` lines 63-64; our comment names the A12 file
   `VsyncConfiguration.cpp`). Worth one `ui` run each.
6. Animations: our tree sets all three scales to 0 after boot. `animator_duration_scale 0` can change app behaviour
   (apps that wait on animators); 0.5 keeps most of the gain [I].
7. Long term: the CAF `hwcomposer.msm8960` with MDP composition (blue, flo, HTC) would take composition off the slow
   GPU, but needs the full MDP4 overlay driver, which our display takeover does not have [I].
8. The kgsl `idle_timer` (stock `HZ/12`, [V] `devices-8960.c`) and `force_clk_on` exist in our kernel
   ([V] `kgsl_pwrctrl.c` sysfs attributes); with clocks that never gate they matter little [I].

---

## 8. Boot time

Measured by us: about 99-100 s from the switch to `sys.boot_completed` on the eMMC install ([Q20] `docs/boot-time.md`).
What the references do and what applies:

| Technique | Source | Q20 |
|---|---|---|
| Boot on the `performance` governor, switch policy at `sys.boot_completed` | [V] HTC m7 `init.qcom.power.rc` | Already at 1512 MHz; keep this ordering when a governor arrives |
| `interactive/boost 1` during boot, 0 after | [V] blue `init.board.perf.rc`, mako | same note |
| Large read-ahead and noop/deadline during boot, smaller after | [V] m7 512, flo 512, mako 2048 | Done on `mmcblk0`; missing on `dm-0..2` (ranked #7) |
| zram `swapon_all` at `sys.boot_completed` | [V] blue `init.target.rc`, m7 `init.qcom.rc` | ours at post-fs; move (ranked #10) |
| `ro.iorapd.enable=false` | [V] HTC msm8960-common | done |
| Preopt everything at build time, SystemUI `speed` | [V] flo, jf, LineageOS common | done |

Our own boot-time candidates [I] (each one is a single command-line or rc change, to be measured with
`tools/perf/run.sh <label> boot`):
- `board_q20_gpu.delay_ms` (8000 ms default, patch 0034): `init.classic.rc` waits up to 15 s at `early-boot` for
  `/dev/kgsl-3d0`. If init gets there before the GPU chain has run, the difference is boot time. Try 2000-3000 ms.
- `androidboot.q20.bootanim=1` is set in all four boot JSONs, including the release ones. The animation competes with
  zygote and system_server for two cores during the I/O-bound part of the boot.
- The development boot configs set `androidboot.q20.logkmsg=1` (logcat copied into the kernel log; the standard
  flavour never starts it, and the release configs name it as off); keep it off for timing on dev images.
- PIO on the eMMC (ranked #3) is the largest single item: the boot reads most of `/system` through it.

---

## 9. Kernel configuration compared

| Option | Q20 release | blue_mint (sony msm8x60 @e52cfeaf, A11) | lineageos_flo (followmsi-13) | m7_defconfig (HTC lineage-19.1) | Note |
|---|---|---|---|---|---|
| `CPU_FREQ` / `CPU_FREQ_MSM` | y / y | y / (default) | y / (default) | y / y | the clock does not move on the Q20 (section 0) |
| Default governor | performance | (Kconfig default) | (default) | performance | |
| interactive / ondemand | y / n | y / ? | y / y | y / y | |
| `CPU_BOOST` | built with CPU_FREQ | built | — | y | |
| `THERMAL_MONITOR` (msm_thermal) | n | y | y | y | needs a working clock |
| `MSM_DCVS` | n | y | y | y | |
| `CPUSETS` | n | n | n | n | no reference enables it |
| `BLK_CGROUP` / `CFQ_GROUP_IOSCHED` | n / n | n | y / y | n | flo route for A11 blkio |
| Default I/O scheduler | noop (rc: deadline) | (cfq) | cfq/noop | **row** | |
| ROW / BFQ / FIOPS available | n / n / y | n / n / ? | — / y / — | y / y / — | ROW and BFQ are in our source |
| `ZRAM` + `ZRAM_LZ4_COMPRESS` | y | y | y | y | |
| `KSM` | y | y | — | y | |
| `ANDROID_LOW_MEMORY_KILLER` | y (+ autodetect adj) | y | y | y | |
| `HZ` | 100 | (100) | (100) | 100 | |
| `PREEMPT` | y | y | y | y | |
| `CC_OPTIMIZE_FOR_SIZE` | n | n | n | **y** | ours is the faster choice |
| `SCHEDSTATS` | y | y | — | y | |
| `MMC_BLOCK_BOUNCE` | y | n | — | — | turn off once DMA works |
| `MMC_MSM_SPS_SUPPORT` (BAM) | y (used by SD only) | y + `SPS_SUPPORT_BAMDMA` | — | — | |

Sources: [Q20] `kernel/msm8960/out/q20_android_defconfig/kernel.config`; [V] the three defconfigs at the commits named.
"—" or "(default)" means the option does not appear in the defconfig read (savedefconfig omits defaults).

---

## 10. Other BlackBerry 10 ports

No other public port of Android (or mainline Linux) to the original BB10 hardware (Z10, Q10, Z30, Passport) turned up
on GitHub or in a web search. The Android "Passport" and "Classic" revivals sold by Zinwa replace the main board with a
new chipset, so nothing transfers. Upstream bb2droid (`meowingwhitey/bb2droid`, main at `c236e73`) is the only related
work and is already the base of this tree.

---

## 11. Suggested order of work

1. Low-risk properties and rc, one at a time, each with `tools/perf`: `sys.use_fifo_ui=1`; `dalvik.vm.dex2oat-cpu-set=0`;
   cpu cgroup hierarchy + vendor `task_profiles.json` (this also gives lines 623-624 of `init.classic.rc` a group to
   write to); read-ahead on `dm-0..2`; zram swapon at boot completed; `ro.config.max_starting_bg=3`.
2. Build-time: system_server `speed`; kernel `CONFIG_IOSCHED_ROW=y` (or the CFQ + blkio route).
3. Kernel bring-up items with the largest gains: WFI in the release kernel; SDCC1 BAM; fabric and GPU clock steps.
4. When frequency scaling exists (the `q20_cpufreq` switch merged, then a cpufreq driver): governor, `cpu_boost`, power
   HAL, thermal step-down from section 2.

---

## 11a. What is in the tree, and measured on a phone

Ported so far (2026-12-09): items 1, 2, 5, 7, 8, 9, 13, 14 and 16 of the ranked table, in commits
05b950a (kernel patch 0116, ROW) and 601662e (task profiles and cpu groups, FIFO UI, dex2oat CPU set,
background start limit, dm read-ahead, system_server `speed`, zram 768 MiB at `sys.boot_completed`, KSM).
`q20_idle=survey` is on the development eMMC command line since 7d028a8, so that WFI (item 4) can be
switched at run time through `/proc/q20_idle` on the next installation. Items 3, 6, 10 (the parts not
measured yet), 11, 12, 15 and 17 are open.

Measured with `tools/perf/run.sh` on one Classic SQC100-1, BB10 10.3.3.3216, Android 11 from the
internal storage, `dev` image, test kernel `q20_android_test_defconfig` (tree state
patched-53d404b011c762ea), right after a boot on 2026-12-09. No run of the same build without the
batch exists, so these are absolute values, the reference for the next batches:

| Measurement | Result |
|---|---|
| Boot: kernel done, init second stage, zygote start | 1.5 s, 2.8 s, 18.4 s |
| Boot: system_server running, package manager ready, screen on | 49.6 s, 72.5 s, 89.4 s |
| Boot: `sys.boot_completed` | 103.2 s (earlier boots of this install type: 99 to 138 s) |
| Cold app start, median of 3 (`am start -W` TotalTime) | home 493 ms, Calculator 750 ms, Contacts 824 ms, Clock 1103 ms, Settings 1488 ms |
| Warm app start, median of 3 | 171 to 280 ms |
| Scrolling Settings (10 swipes) | 3 of 1136 frames 18 ms or more late (0.3 %), longest gap 33.5 ms, gfxinfo p99 7 ms |

Findings of the same boot:
- item 10's GPU start delay costs nothing here: init reaches the wait for `/dev/kgsl-3d0` (early-boot)
  at about 16 s, after the node appeared at 8 s, so lowering `board_q20_gpu.delay_ms` gains nothing;
- init's wait for ueventd's cold boot took 8.1 s (`boot.cold_boot_wait_ms` 8145): a candidate for the
  next boot-time work;
- the stock browser's WebView logs "tile memory limits exceeded, some content may not draw" again and
  again on a simple page.

### WFI tried live (item 4), 2026-12-09

Same phone, combined test release `release-all3` (test kernel through 0130, `q20_idle=survey` on the
command line), Android up for about 9 minutes, cable in, screen on. The check of patch 0110 found the
SPMs of both cores and of the L2 off, starting at the clock-gating sequence `03 0f`, and judged
"WFI may run". WFI was then switched at run time through `/proc/q20_idle`, and back:

| | WFI on | WFI off (spinning) |
|---|---|---|
| Time in WFI, idle phone, 5 s | cpu0 4.9 s, cpu1 4.9 s (about 98 %) | none |
| Time in WFI over 6.5 min including the runs below | about 75 % on each core | none |
| IPI rounds of the WFI watchdog | 40 sent, 40 answered, 0 missed | |
| SoC temperatures (tsens 0 to 4) | 35.5, 38.2, 34.5, 38.2, 39.1 °C | 38.2, 40.0, 37.3, 40.9, 40.9 °C (39.1, 39.1, 38.2, 39.1, 40.0 before WFI) |
| Scrolling Settings | 3 of 1162 frames late (0.3 %), longest gap 50 ms | 4 of 1143 late (0.35 %), longest gap 83 ms (a first run that recorded only 360 frames was discarded) |
| Cold start, median of 2: home, Calculator, Contacts, Clock, Settings | 518, 714, 1008, 1168, 1134 ms | 519, 668, 829, 1114, 812 ms |

Correction (found later the same day): the images of `release-all3`, and of the next combined
release `release-all5`, were built after commit 1aa5026, whose quoting in `init.classic.rc` left a
quote open, so init ignored everything after line 512 (fixed in f774382, with a CI check in 75c9dad).
In those boots the `sys.boot_completed` part of batch 1 did not run: read-ahead stayed at 512 KiB on
the dm devices, no zram swap, no `cpu.shares 52` for background, no KSM; the cgroup groups (created at
`init`) and the properties were there. The WFI comparison above is still fair, both sides in the same
boot, but its absolute numbers are without those settings. The first measurement (`release-all2`,
images from 59b234f, before 1aa5026) had the whole batch.

The AP watchdog went on being petted, nothing hung, and no kernel message reported a missed core.
The cores ran about 3 °C cooler with WFI. Scrolling did not get worse. Cold starts were 0 to 30 %
slower with WFI in this one boot; with two runs per app that is within the spread seen between boots
(Settings: 1488 ms in the morning run without WFI), so it needs more runs before it counts. Kernel patch 0131 then put it into the release kernel,
and `q20_idle=wfi` is on the release command lines and the development eMMC one: WFI from the
boot, not yet run on a phone in that form.

## 12. Sources and credits

Device trees, kernels and HALs (all public; organisation or author handle, commit, Android version):

- LineageOS — `https://github.com/LineageOS/android_device_sony_blue-common` @ `5da31eed98577ec9feb8d5a42dfd04d09601cd1d`
  (lineage-18.1, Android 11): `rootdir/init.board.perf.rc`, `rootdir/init.target.rc`, `rootdir/fstab.qcom`,
  `product/dalvik.mk`, `product/qcom-art.mk`, `product/qcom-power.mk`, `product/display.mk`,
  `product/qcom-display.mk`, `configs/thermald.conf`, overlay `config.xml`.
- LineageOS — `https://github.com/LineageOS/android_kernel_sony_msm8x60` @ `e52cfeafb72d86941552af50afeb21407fb96778`
  (lineage-18.1; the base commit of our kernel): `arch/arm/configs/blue_mint_defconfig`, `drivers/cpufreq/cpu-boost.c`,
  `drivers/cpufreq/cpufreq_interactive.c`, `drivers/cpufreq/Makefile`, `kernel/cpuset.c`, `kernel/cgroup.c`,
  `kernel/sched/core.c`, `mm/vmpressure.c`, `mm/ksm.c`, `mm/page_alloc.c`, `block/Kconfig.iosched`,
  `drivers/gpu/msm/kgsl_pwrctrl.c`, `arch/arm/mach-msm/devices-8960.c`, `board-8960.c`, `board-8960-storage.c`,
  `acpuclock-8960.c`, `lge/mako/board-mako.c`.
- followmsi — `https://github.com/followmsi/android_device_asus_flo` @ `34e0b2dd7accebbe4e6c2089620154ebf1e04edf`
  (los-18.1, Android 11) and @ `309119c16b4a2355e2ce65218a956698182f61d6` (los-19.1, Android 12.1): `system.prop`,
  `rootdir/etc/init.flo.power.rc`, `rootdir/etc/init.flo.rc`, `rootdir/etc/fstab.flo`, `device-common.mk`.
- followmsi — `https://github.com/followmsi/android_kernel_google_msm` @ `4658f2f7189b1889ed4704f4f211680e9915fb41`
  (followmsi-13): `arch/arm/configs/lineageos_flo_defconfig`, source tree listing.
- htc-msm8960-dev — `https://github.com/htc-msm8960-dev/android_device_htc_msm8960-common` @
  `8cf25d26e3c65c23841d9eb94e379fa17d31bfb9` (lineage-19.1): `system_prop.mk`, `msm8960.mk`.
- htc-msm8960-dev — `https://github.com/htc-msm8960-dev/android_device_htc_m7-common` @
  `c1320c6a88c3e8765f3cee32ac209048e35cf13a` (lineage-19.1): `rootdir/etc/init.qcom.power.rc`, `init.qcom.rc`,
  `fstab.qcom`, `configs/thermal-engine-8064.conf`.
- htc-msm8960-dev — `https://github.com/htc-msm8960-dev/android_kernel_htc_msm8960` @
  `032c3f52a2f3f9cd6599026cf25da827fce1982c` (lineage-19.1): `arch/arm/configs/m7_defconfig`,
  `drivers/staging/android/lowmemorykiller.c`.
- unlegacy-devices — `https://github.com/unlegacy-devices/android_device_samsung_jf-common` @
  `c602f8ff06f8f253678374b1339ed4a83f660ab2` (lineage-19.1): `system_prop.mk`, `jf-common.mk`,
  `rootdir/init.qcom.power.rc`.
- LineageOS — `https://github.com/LineageOS/android_device_samsung_msm8960-common` @
  `a7b3e04537f963699db80392bad6c4137bfaa952` (cm-14.1, Android 7.1): `power/power.c`, `power/power.h`,
  `rootdir/etc/init.qcom.power.rc`. (`https://github.com/LineageOS/android_device_samsung_d2-common` @ `e16e7463`
  holds no performance settings of its own.)
- LineageOS — `https://github.com/LineageOS/android_device_motorola_msm8960-common` @
  `09ad7ec4381f46a47f9272661027f8d54f35bee3` (cm-14.1): `rootdir/etc/init.qcom.post_boot.sh`, `init.qcom.rc`,
  `init.target.rc`, `fstab.qcom`, `msm8960.mk`.
- LineageOS — `https://github.com/LineageOS/android_device_lge_mako` @ `5b211791f83b63a22c0d6055d256de71b484345b`
  (lineage-15.1, Android 8.1): `power/power_mako.c`, `rootdir/etc/init.mako.power.rc`, `system.prop`.
- LineageOS — `https://github.com/LineageOS/android_vendor_qcom_opensource_power` @
  `46ec6ba9a67695cc90c23b122792b3b870aceb54` (lineage-18.1): `power-8960.c`, `utils.c`, `Android.mk`.
- LineageOS — `https://github.com/LineageOS/android_vendor_lineage` @ `9acedc7d0e3866d90911a0112074fc312ca11ed5`
  (lineage-18.1): `config/common.mk`.
- Kernel source listings (no PSI; cpu-boost/ROW/BFQ presence): `https://github.com/LineageOS/android_kernel_samsung_d2`
  @ `716f00ee` (cm-14.1), `https://github.com/LineageOS/android_kernel_motorola_msm8960-common` @ `af3257e2` (cm-14.1),
  `https://github.com/LineageOS/android_kernel_samsung_msm8974` @ `5650d2bb` (lineage-18.1).
- meowingwhitey (upstream bb2droid) — `https://github.com/meowingwhitey/bb2droid` @
  `210f70390a22781cbf87dfbcf022b4ab63d945e3`: patch `0102` (Krait clock switch, `q20_cpufreq=on`), `0103` (slower
  polls while blanked), `0104` (test configuration); WFI patch 0110 and the board patches of our series are by the same
  author.

AOSP (Google), tag `android-11.0.0_r48` unless noted, from `https://android.googlesource.com`:
`system/memory/lmkd/lmkd.cpp`; `system/core/rootdir/init.rc`; `system/core/libprocessgroup/profiles/task_profiles.json`,
`profiles/cgroups.json`, `task_profiles.cpp`, `cgroup_map.cpp`; `frameworks/base/services/core/java/com/android/server/am/ActivityManagerService.java`,
`ActiveServices.java`, `ProcessList.java`; `frameworks/base/libs/hwui/Properties.cpp`, `Properties.h`;
`frameworks/native/services/surfaceflinger/Scheduler/PhaseOffsets.cpp`; `frameworks/native/libs/renderengine/RenderEngine.cpp`;
`frameworks/native/cmds/installd/dexopt.cpp`; `frameworks/native/build/phone-xhdpi-2048-dalvik-heap.mk`;
`build/soong/dexpreopt/dexpreopt.go`; `build/make/core/dex_preopt_config.mk`, `core/soong_config.mk`;
`build/make/target/product/runtime_libart.mk`, `go_defaults_common.mk`, `target/board/go_defaults_common.prop`;
`bionic/libc/Android.bp`. Tag `android-12.1.0_r27`: `system/core/rootdir/init.rc`,
`libprocessgroup/profiles/task_profiles.json` (for the cpu cgroup hierarchy of section 0 and item #1).

Web search for other BB10 ports: forum and news results only (CrackBerry, FreeBSD forums, Android Authority on the
Zinwa conversions); none describes a port on the original hardware.
