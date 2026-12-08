// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Host test of the Thermal HAL android.hardware.thermal@2.0-service.classic (run.sh builds it).
 * q20_thermal.c and Thermal.cpp are compiled as they are, Thermal.cpp against the stand-in HIDL headers
 * of stub/, with Q20TH_THERMAL_DIR and Q20TH_CAL_FILE pointing at a fake sysfs under argv[1] and a poll
 * interval of 50 ms. Every value below is made up.
 */
#include <sys/stat.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "Thermal.h"
#include "q20_thermal.h"

using namespace android::hardware::thermal::V2_0;
using android::hardware::thermal::V1_0::ThermalStatus;
using android::hardware::thermal::V1_0::ThermalStatusCode;
using implementation::Thermal;

static int passes, fails;
static std::string root;

static void ok(bool cond, const std::string& what) {
    if (cond) {
        passes++;
        printf("ok   %s\n", what.c_str());
    } else {
        fails++;
        printf("FAIL %s\n", what.c_str());
    }
}

static void put(const std::string& rel, const std::string& text) {
    std::string path = root + "/" + rel;
    for (size_t i = root.size() + 1; i < path.size(); i++)
        if (path[i] == '/') mkdir(path.substr(0, i).c_str(), 0755);
    FILE* f = fopen(path.c_str(), "w");
    fputs(text.c_str(), f);
    fclose(f);
}

static void zone(int n, const char* type, const char* temp) {
    put("thermal/thermal_zone" + std::to_string(n) + "/type", std::string(type) + "\n");
    if (temp) put("thermal/thermal_zone" + std::to_string(n) + "/temp", std::string(temp) + "\n");
}

struct Recorder : public IThermalChangedCallback {
    std::mutex m;
    std::vector<Temperature> seen;
    android::hardware::Return<void> notifyThrottling(const Temperature& t) override {
        std::lock_guard<std::mutex> l(m);
        seen.push_back(t);
        return android::hardware::Void();
    }
    size_t count() {
        std::lock_guard<std::mutex> l(m);
        return seen.size();
    }
};

static bool waitFor(Recorder* r, size_t n) {
    for (int i = 0; i < 100 && r->count() < n; i++) std::this_thread::sleep_for(std::chrono::milliseconds(20));
    return r->count() >= n;
}

static void testCore(const std::string& dir) {
    struct q20th_zones z;
    int t = 0, thr[Q20TH_NSEV];

    ok(q20th_scan(dir.c_str(), &z) == 4, "scan: four zones of the board code found, the PMIC zone ignored");
    ok(z.tsens[0] == 0 && z.tsens[1] == 1 && z.tsens[2] == 4 && z.tsens[3] == -1 && z.battery == 3,
       "scan: tsens_tz_sensor0, 1, 2 and q20_battery by type, wherever their number");
    ok(q20th_read(dir.c_str(), &z, Q20TH_SOC, &t) == 0 && t == 45000,
       "read: the SoC is the hottest readable TSENS zone, degrees to millidegrees (45 C)");
    ok(q20th_read(dir.c_str(), &z, Q20TH_BATTERY, &t) == 0 && t == 31000, "read: the battery zone (31 C)");
    zone(1, "tsens_tz_sensor1", "52000");
    ok(q20th_read(dir.c_str(), &z, Q20TH_SOC, &t) == 0 && t == 52000, "read: a zone in millidegrees is taken as such");
    zone(1, "tsens_tz_sensor1", "9999999");
    ok(q20th_read(dir.c_str(), &z, Q20TH_SOC, &t) == 0 && t == 41000, "read: a value out of range is skipped");
    zone(1, "tsens_tz_sensor1", "45");
    struct q20th_zones none = {{-1, -1, -1, -1, -1}, -1};
    ok(q20th_read(dir.c_str(), &none, Q20TH_SOC, &t) == -1 && q20th_read(dir.c_str(), &none, Q20TH_BATTERY, &t) == -1,
       "read: nothing to read without zones");

    std::string calp = root + "/cal";
    put("cal", "fuse ok\n");
    bool f = q20th_estimate(calp.c_str()) == 0;
    put("cal", "cmdline unchecked\n");
    bool c = q20th_estimate(calp.c_str()) == 0;
    put("cal", "estimate refused-fuse:spread\n");
    bool e = q20th_estimate(calp.c_str()) == 1;
    put("cal", "fuses\n");
    bool x = q20th_estimate(calp.c_str()) == 1;
    bool missing = q20th_estimate((root + "/nothing").c_str()) == 1;
    ok(f && c && e && x && missing, "calibration: fuse and cmdline are calibrated; estimate, other words and no file are not");

    q20th_thresholds(Q20TH_SOC, 0, thr);
    ok(thr[Q20TH_NONE] == Q20TH_UNUSED && thr[Q20TH_MODERATE] == 75000 && thr[Q20TH_SEVERE] == 85000 &&
               thr[Q20TH_SHUTDOWN] == 97000,
       "thresholds: SoC moderate 75 (kernel warm), severe 85 (kernel hot), shutdown 97 C");
    q20th_thresholds(Q20TH_SOC, 1, thr);
    ok(thr[Q20TH_MODERATE] == 65000 && thr[Q20TH_SHUTDOWN] == 87000, "thresholds: 10 C lower with the estimate");
    q20th_thresholds(Q20TH_BATTERY, 1, thr);
    ok(thr[Q20TH_MODERATE] == 50000 && thr[Q20TH_SEVERE] == 60000 && thr[Q20TH_SHUTDOWN] == 67000,
       "thresholds: battery moderate 50, severe 60, shutdown 67 C, not shifted by the estimate");
    for (int i = 1; i + 1 < Q20TH_NSEV; i++) {
        q20th_thresholds(Q20TH_SOC, 0, thr);
        bool up = thr[i] < thr[i + 1];
        q20th_thresholds(Q20TH_BATTERY, 0, thr);
        ok(up && thr[i] < thr[i + 1], "thresholds: rise with the severity (" + std::to_string(i) + ")");
    }

    q20th_thresholds(Q20TH_SOC, 0, thr);
    ok(q20th_severity(thr, 40000, Q20TH_NONE) == Q20TH_NONE, "severity: 40 C is none");
    ok(q20th_severity(thr, 75000, Q20TH_NONE) == Q20TH_MODERATE, "severity: 75 C is moderate");
    ok(q20th_severity(thr, 73000, Q20TH_MODERATE) == Q20TH_MODERATE, "severity: kept 2 C below (hysteresis 3 C)");
    ok(q20th_severity(thr, 71999, Q20TH_MODERATE) == Q20TH_LIGHT, "severity: left 3 C below");
    ok(q20th_severity(thr, 99000, Q20TH_NONE) == Q20TH_SHUTDOWN, "severity: 99 C is shutdown");
    ok(q20th_severity(thr, 94500, Q20TH_SHUTDOWN) == Q20TH_SHUTDOWN, "severity: shutdown is kept down to 94 C");
}

static void testHal() {
    android::sp<Thermal> hal = new Thermal();
    ThermalStatus st;
    std::vector<Temperature> temps;
    std::vector<TemperatureThreshold> thr;
    std::vector<android::hardware::thermal::V1_0::Temperature> t10;
    auto keep = [&](const ThermalStatus& s, const android::hardware::hidl_vec<Temperature>& v) { st = s; temps = v; };

    put("cal", "fuse ok\n");
    hal->getCurrentTemperatures(false, TemperatureType::UNKNOWN, keep);
    ok(st.code == ThermalStatusCode::SUCCESS && temps.size() == 2 && temps[0].name == "soc" &&
               temps[0].type == TemperatureType::CPU && temps[0].value == 45.0f && temps[1].name == "battery" &&
               temps[1].type == TemperatureType::BATTERY && temps[1].value == 31.0f,
       "hal: current temperatures soc 45 C (CPU) and battery 31 C (BATTERY)");
    hal->getCurrentTemperatures(true, TemperatureType::SKIN, keep);
    ok(st.code == ThermalStatusCode::FAILURE && temps.empty(), "hal: no SKIN temperature");
    hal->getTemperatureThresholds(true, TemperatureType::CPU,
                                  [&](const ThermalStatus& s, const android::hardware::hidl_vec<TemperatureThreshold>& v) {
                                      st = s;
                                      thr = v;
                                  });
    ok(st.code == ThermalStatusCode::SUCCESS && thr.size() == 1 && std::isnan(thr[0].hotThrottlingThresholds[0]) &&
               thr[0].hotThrottlingThresholds[6] == 97.0f && std::isnan(thr[0].coldThrottlingThresholds[3]),
       "hal: SoC thresholds in degrees, NAN where unused");
    hal->getTemperatures([&](const ThermalStatus& s,
                             const android::hardware::hidl_vec<android::hardware::thermal::V1_0::Temperature>& v) {
        st = s;
        t10 = v;
    });
    ok(t10.size() == 2 && t10[0].throttlingThreshold == 85.0f && t10[0].shutdownThreshold == 97.0f,
       "hal 1.0: throttling at severe (85 C), shutdown at 97 C");

    android::sp<Recorder> rec = new Recorder();
    android::sp<IThermalChangedCallback> cb = rec;
    hal->registerThermalChangedCallback(cb, false, TemperatureType::UNKNOWN, [&](const ThermalStatus& s) { st = s; });
    ok(st.code == ThermalStatusCode::SUCCESS, "hal: callback registered");
    hal->registerThermalChangedCallback(cb, false, TemperatureType::UNKNOWN, [&](const ThermalStatus& s) { st = s; });
    ok(st.code == ThermalStatusCode::FAILURE, "hal: the same callback twice is refused");
    zone(1, "tsens_tz_sensor1", "86");
    ok(waitFor(rec.get(), 1) && rec->seen[0].name == "soc" && rec->seen[0].throttlingStatus == ThrottlingSeverity::SEVERE,
       "hal: SoC at 86 C notified as SEVERE");
    put("cal", "estimate refused-fuse:range\n");
    ok(waitFor(rec.get(), 2) && rec->seen[1].throttlingStatus == ThrottlingSeverity::EMERGENCY,
       "hal: the same 86 C under the estimate is EMERGENCY (thresholds 10 C lower)");
    put("cal", "fuse ok\n");
    zone(1, "tsens_tz_sensor1", "45");
    zone(3, "q20_battery", "68");
    ok(waitFor(rec.get(), 4), "hal: SoC back to none, battery at 68 C notified");
    bool batt = false, soc = false;
    for (const auto& t : rec->seen) {
        if (t.name == "battery" && t.throttlingStatus == ThrottlingSeverity::SHUTDOWN) batt = true;
        if (t.name == "soc" && t.throttlingStatus == ThrottlingSeverity::NONE) soc = true;
    }
    ok(batt && soc, "hal: battery 68 C is SHUTDOWN, SoC 45 C is NONE again");
    size_t n = rec->count();
    std::this_thread::sleep_for(std::chrono::milliseconds(300));
    ok(rec->count() == n, "hal: no notification while nothing changes");
    hal->unregisterThermalChangedCallback(cb, [&](const ThermalStatus& s) { st = s; });
    ok(st.code == ThermalStatusCode::SUCCESS, "hal: callback unregistered");
    hal->unregisterThermalChangedCallback(cb, [&](const ThermalStatus& s) { st = s; });
    ok(st.code == ThermalStatusCode::FAILURE, "hal: unregistering twice is refused");
}

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    root = argv[1];
    zone(0, "tsens_tz_sensor0", "41");
    zone(1, "tsens_tz_sensor1", "45");
    zone(2, "pm8921_tz", "38");
    zone(3, "q20_battery", "31");
    zone(4, "tsens_tz_sensor2", nullptr); /* no valid reading: temp cannot be read */
    testCore(root + "/thermal");
    testHal();
    printf("THERMAL-HAL-HOSTTEST pass=%d fail=%d\n", passes, fails);
    return fails ? 1 : 0;
}
