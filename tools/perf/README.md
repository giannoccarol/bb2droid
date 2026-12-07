<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Performance measurements

Developer tool, unsupported. Scripts that measure, on a running phone, what a user notices:
boot time, app launch, scrolling, memory pressure, CPU use and battery drain; and a
computer-side tool that turns the results into small CSV files and compares two sets of
results. The purpose is to change one setting at a time and see what it did.

The phone-side scripts run in the Android root shell of the development configuration through
`tools/host-run/serial-cmd.sh`. No adb is needed.

## What you need

- A phone booted with the development boot parameters (`devices/classic/boot/development.json`:
  `androidboot.q20.usb=acm`, a dev-flavour image), so that the USB root shell exists. That
  shell is an open root shell for anyone with the cable; see `tools/host-run/README.md`.
- The serial watcher running on the computer (`tools/host-run/watch.sh`).
- Python 3 on the computer (standard library only).

## Measurements

    tools/perf/run.sh <label> <measurement> [PERF_<NAME>=<value> ...]

`<label>` names a result folder, `tools/perf/out/<label>/` (git-ignored; `BB2DROID_PERF_OUT`
names another parent folder). Use one label per configuration, for example `base` and
`zram-768`. Repeat a measurement as often as you like in the same folder: every run adds a file
`<measurement>-<n>.txt`, and the summary pools or takes the median.

| Measurement | What it records | Main settings (defaults) |
|---|---|---|
| `boot` | Seconds from the start of the kernel to: end of kernel start-up, init's stages, `zygote`, `boot_progress_*`, boot animation end, `sys.boot_completed`, the launcher shown; init's slow commands and its `exec` steps (`data-prep`, `data-check`, `wifi-mac`); long steps of zygote and `system_server`. Run it within a few minutes of a boot: the logs are rings. | `PERF_MIN_MS` (200) |
| `launch` | `am start -W` TotalTime and WaitTime, cold (process stopped first) and warm (process in the background); `home` is the launcher | `PERF_APPS` (Settings, home, Calculator, Contacts, Clock), `PERF_RUNS` (5), `PERF_MODES` (`cold warm`), `PERF_DROP_CACHES` (0), `PERF_SETTLE` (4 s) |
| `memory` | `/proc/meminfo`, zram, swap, `vmstat` counters, the kernel low memory killer's thresholds, `dumpsys meminfo -c` totals; then a scripted app-switch sequence: an app that comes back COLD in a later round was killed; kills by the kernel, lmkd and ActivityManager during the sequence | `PERF_MEM_MODE` (`switch`, or `snapshot`), `PERF_APPS` (stock apps), `PERF_ROUNDS` (3), `PERF_SETTLE` (3 s), `PERF_DUMPSYS` (1) |
| `cpu` | Busy and idle time per core over a window, time per frequency and idle state when the kernel has such drivers, the busiest processes, load and temperatures | `PERF_WINDOW` (60 s), `PERF_TOP` (10), `PERF_SCREEN` (`keep`, or `off`), `PERF_Q20CLK` (off; `cpu` reads the Krait clock rates and core voltages through `/proc/q20_clk`, which programs a debug clock mux and puts it back) |
| `ui` | Scrolling an app: the display driver's histogram of gaps between frames (`flip_hist`: frames 18 ms or more late, longest gap) and the app's `gfxinfo` | `PERF_UI_APP` (Settings), `PERF_UI_SWIPES` (10), `PERF_UI_PAUSE` (1 s) |
| `battery` | Capacity, voltage, current (now and averaged), remaining charge, temperature, USB state; CPU and busiest processes over the window | `PERF_BATT_MODE` (`now`, `start`, `collect`, `clean`), `PERF_BATT_SECONDS` (600), `PERF_BATT_INTERVAL` (10 s), `PERF_BATT_WAIT` (180 s), `PERF_BATT_SCREEN` (`off`) |

Every measurement first records the settings that change what the numbers mean (graphics path,
frame rate, animation scales, I/O scheduler, read-ahead, `/data` mount options, swappiness, zram
size and algorithm, low memory killer thresholds, CPU governor, the suspend block, selected
kernel command-line switches), so that a comparison also shows what differed.

### Battery drain needs the cable out

The root shell runs over USB, and USB charges the phone. So the drain runs detached:

1. `tools/perf/run.sh <label> battery PERF_BATT_MODE=start` leaves a sampler on the phone and
   returns. Unplug the cable within `PERF_BATT_WAIT` seconds. The sampler waits for USB to go
   offline, turns the screen off, samples for `PERF_BATT_SECONDS`, turns the screen on again.
2. Plug the cable in when the time is over and wait for the shell to come back.
3. `tools/perf/run.sh <label> battery PERF_BATT_MODE=collect`.

The drain is reported three ways: the gauge's averaged current, its instantaneous current, and
the change of the remaining charge over the elapsed time; a sample taken with USB online is
counted in `battery.usb_online_samples`.

## Results

`perf.py summarize <folder>` (run by `run.sh` after every measurement) writes:

| File | Contents |
|---|---|
| `metrics.csv` | `metric,value,n`: one number per metric, the median over the runs (`launch.*`: over all launches) |
| `env.csv` | the recorded settings |
| `boot.csv`, `launch.csv`, `memory.csv`, `kills.csv`, `cpu.csv`, `cpufreq.csv`, `cpuidle.csv`, `processes.csv`, `battery.csv`, `ui.csv` | the rows behind the metrics |

    python3 tools/perf/perf.py compare tools/perf/out/base tools/perf/out/zram-768 [--csv diff.csv]

prints every metric of both folders, the difference, and the settings that differ.

### The switch from BB10

The time from "Start Android" on BB10 to the Android launcher has two parts. The BB10 part is
in the boot chooser's own log (`/var/addons/bb2droid/state/boot.log`; `boot-chooser.sh log 400`
prints its end). Copy it to the computer and run

    python3 tools/perf/perf.py chooser boot.log --out tools/perf/out/<label>

which writes `chooser-steps.csv` (every step of every Android attempt in the log, seconds from
the attempt's start) and `chooser-metrics.csv` (median over the attempts that reached the
handoff or the end of a rehearsal): settle pause, chooser dialog, self-tests, loader check,
TrustZone watchdog pet wait, dry runs, the steps just before the handoff, and the total. With a
plausible BB10 boot time in the log it also gives BB10 start to handoff. The Android part is the
`boot` measurement. The two are not on one clock; the payload's own time between them is short
and not measured.

The extractor writes step names and durations only, never lines of the log (which hold
checksums, addresses and nonces).

## What is not printed

The phone-side scripts print `PERF <record> key=value ...` lines and `run.sh` keeps nothing
else. They never print a raw log line, the kernel version line (it names the build user and
host), serial numbers, addresses, network or account names, and only a few named kernel
command-line switches. Process and package names are printed for the platform's own packages,
native daemons and kernel threads; any other app appears as `other` (`PERF_NAMES=all` turns this
off for a private run). `tools/host-run/serial-cmd.sh` filters the output as well. Read a result
folder before you publish it.

## Host test

    python3 -I tools/perf/hosttest/test_perf.py

Checks the parsers with synthetic input, then runs every measurement exactly as `run.sh --print`
composes it under the host's `sh`, `ksh`, `dash` and `mksh` (those installed) against a fake
`/proc` and `/sys` with stand-ins for `getprop`, `logcat`, `dmesg`, `am`, `cmd`, `dumpsys` and
`input`, and checks that planted identifiers do not come out. It contacts no phone. The phone's
shell is mksh with toybox, so a host run is a good but not a complete check.

## Limits

- `am start -W` measures until the first frame of the activity, not until the content has
  loaded.
- The CPU idle loop of this kernel spins unless `hlt` is on the kernel command line; the kernel
  still counts that time as idle. Battery drain and temperature show the difference, the
  `cpu` measurement does not.
- Thermal zone values are converted by size (millidegrees, decidegrees, degrees).
- No measurement of touch-to-screen latency: that needs a camera.
