// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.tuner;

import java.io.BufferedReader;
import java.io.FileReader;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * What the app shows, read in one go on a background thread. Everything here is read only: two files of the test
 * kernel, the CPU and thermal files every kernel has, and the properties of the two helpers
 * (rootdir/bin/q20-boot.sh gpu-rate and cpu-rate).
 */
final class Status {
    /** The request properties. The helpers take the values of GPU_RATES and CPU_RATES, or empty, and nothing else. */
    static final String GPU_PROP = "persist.vendor.q20.gpu_mhz";
    static final String CPU_PROP = "persist.vendor.q20.cpu_mhz";
    /** Set by a helper while a try runs. */
    static final String GPU_MARK = "persist.vendor.q20.gpu_mhz_trying";
    static final String CPU_MARK = "persist.vendor.q20.cpu_mhz_trying";
    /** Published by the CPU helper: /proc/q20_cpufreq is for root only. */
    static final String CPU_NOW = "vendor.q20.tuner.cpu_mhz";
    static final String CPU_STATE = "vendor.q20.tuner.cpu_state";

    /** GPU_RATES and CPU_RATES of q20-boot.sh (a host test compares them). */
    static final int[] GPU_RATES = {192, 200, 228, 266, 320, 400};
    static final int[] CPU_RATES = {384, 756, 1512};
    /** CPU_RATE_BOOT of q20-boot.sh: the clock every boot starts at. */
    static final int CPU_BOOT = 1512;

    static final String GPU_FILE = "/proc/q20_gpu";
    /** The lines of GPU_FILE that are shown as the kernel prints them. */
    static final String[] GPU_LINES = {"rate: ", "pll2: ", "switch: ", "bank0: ", "bank1: ", "bus: "};
    static final String THERMAL = "/sys/devices/virtual/thermal/thermal_zone";
    static final String CPU_SYS = "/sys/devices/system/cpu/";

    // GPU
    boolean gpuFile;            // /proc/q20_gpu could be read
    boolean gpuSwitch;          // it has the "switch:" line: this kernel can change the rate
    int gpuMhz = -1;            // the rate the clock runs at
    int gpuBootMhz = -1;        // q20_gpu_mhz= of the command line
    int gpuBusStockKhz = -1;    // what the stock bus table asks at this rate
    int gpuBusFabricKhz = -1;   // what the multimedia fabric runs at
    String gpuDetail = "";
    String gpuWant = "";
    String gpuTrying = "";
    // temperature
    int socC = Integer.MIN_VALUE;
    int socSensors;
    // CPU
    String cpuOnline = "";
    String cpuState = "";
    String cpuNow = "";
    String cpuWant = "";
    String cpuTrying = "";
    String cpuGovernor = "";    // empty: the kernel has no cpufreq policy for cpu0
    String cpuMin = "";
    String cpuMax = "";
    String cpuFrequencies = "";

    static Status read() {
        Status s = new Status();
        List<String> lines = lines(GPU_FILE);
        s.gpuFile = lines != null;
        if (lines != null) {
            s.parseGpu(lines);
        }
        s.gpuWant = Props.get(GPU_PROP);
        s.gpuTrying = Props.get(GPU_MARK);
        for (int zone = 0; zone < 16; zone++) {
            String type = first(THERMAL + zone + "/type");
            if (type == null) {
                break;
            }
            if (!type.startsWith("tsens_tz_sensor")) {
                continue;
            }
            int c = number(first(THERMAL + zone + "/temp"));
            if (c >= 0) {
                s.socSensors++;
                s.socC = Math.max(s.socC, c);
            }
        }
        s.cpuOnline = orEmpty(first(CPU_SYS + "online"));
        s.cpuState = Props.get(CPU_STATE);
        s.cpuNow = Props.get(CPU_NOW);
        s.cpuWant = Props.get(CPU_PROP);
        s.cpuTrying = Props.get(CPU_MARK);
        s.cpuGovernor = orEmpty(first(CPU_SYS + "cpu0/cpufreq/scaling_governor"));
        s.cpuMin = orEmpty(first(CPU_SYS + "cpu0/cpufreq/scaling_min_freq"));
        s.cpuMax = orEmpty(first(CPU_SYS + "cpu0/cpufreq/scaling_max_freq"));
        s.cpuFrequencies = orEmpty(first(CPU_SYS + "cpu0/cpufreq/scaling_available_frequencies"));
        return s;
    }

    /** The lines of /proc/q20_gpu (board-q20-gpu.c). */
    void parseGpu(List<String> lines) {
        StringBuilder detail = new StringBuilder();
        for (String line : lines) {
            for (String prefix : GPU_LINES) {
                if (line.startsWith(prefix)) {
                    detail.append(line).append('\n');
                }
            }
            if (line.startsWith("switch: ")) {
                gpuSwitch = true;
                long hz = field(line, " hz=");
                gpuMhz = hz < 0 ? -1 : (int) (hz / 1000000);
            } else if (line.startsWith("rate: q20_gpu_mhz=")) {
                gpuBootMhz = (int) field(line, "rate: q20_gpu_mhz=");
            } else if (line.startsWith("bus: ")) {
                gpuBusStockKhz = (int) field(line, " stock_khz=");
                gpuBusFabricKhz = (int) field(line, " fabric_khz=");
            }
        }
        gpuDetail = detail.toString().trim();
    }

    /** The decimal number after the first key in line; -1 without one. */
    static long field(String line, String key) {
        int at = line.indexOf(key);
        if (at < 0) {
            return -1;
        }
        int from = at + key.length();
        int to = from;
        while (to < line.length() && to - from < 12 && Character.isDigit(line.charAt(to))) {
            to++;
        }
        return to == from ? -1 : Long.parseLong(line.substring(from, to));
    }

    static int number(String text) {
        if (text == null || text.isEmpty() || text.length() > 9) {
            return -1;
        }
        for (int i = 0; i < text.length(); i++) {
            if (!Character.isDigit(text.charAt(i))) {
                return -1;
            }
        }
        return Integer.parseInt(text);
    }

    static boolean oneOf(int[] list, int value) {
        for (int item : list) {
            if (item == value) {
                return true;
            }
        }
        return false;
    }

    private static String orEmpty(String text) {
        return text == null ? "" : text;
    }

    /** The first line of a file, trimmed; null when it cannot be read. */
    private static String first(String path) {
        try (BufferedReader in = new BufferedReader(new FileReader(path))) {
            String line = in.readLine();
            return line == null ? "" : line.trim();
        } catch (IOException | SecurityException e) {
            return null;
        }
    }

    /** At most 64 lines of a file; null when it cannot be read. */
    private static List<String> lines(String path) {
        List<String> found = new ArrayList<>();
        try (BufferedReader in = new BufferedReader(new FileReader(path))) {
            String line;
            while (found.size() < 64 && (line = in.readLine()) != null) {
                found.add(line);
            }
            return found;
        } catch (IOException | SecurityException e) {
            return null;
        }
    }
}
