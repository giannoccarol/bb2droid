// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Typeface;
import android.os.BatteryManager;
import android.os.PowerManager;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** BatteryManager broadcast and properties, PowerManager thermal status and headroom, and the kernel thermal zones. */
final class BatteryScreen extends Screen {
    private final BatteryManager bm;
    private final PowerManager pm;
    private TextView big;
    private TextView detail;
    private TextView thermal;
    private Intent last;
    private long lastAt;
    private int thermalStatus = -1;
    private long thermalAt;
    private BroadcastReceiver rx;
    private PowerManager.OnThermalStatusChangedListener tl;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            render();
            act.handler.postDelayed(this, 2000);
        }
    };

    BatteryScreen(MainActivity a) {
        super(a);
        bm = a.getSystemService(BatteryManager.class);
        pm = a.getSystemService(PowerManager.class);
    }

    @Override
    String title() {
        return "Battery & Thermal";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(8), Ui.dp(4), Ui.dp(8), Ui.dp(8));
        big = Ui.text(act, "—", 34, Ui.TEXT);
        big.setTypeface(Typeface.DEFAULT_BOLD);
        col.addView(big);
        detail = Ui.mono(act, 14);
        col.addView(detail);
        col.addView(Ui.section(act, "Thermal"));
        thermal = Ui.mono(act, 14);
        col.addView(thermal);
        ScrollView sv = new ScrollView(act);
        sv.setFocusable(true); // lets the trackpad scroll it
        sv.setDefaultFocusHighlightEnabled(false);
        sv.addView(col);
        return sv;
    }

    @Override
    void onShow() {
        rx = new BroadcastReceiver() {
            @Override
            public void onReceive(Context c, Intent i) {
                last = i;
                lastAt = System.currentTimeMillis();
                render();
            }
        };
        Intent sticky = act.registerReceiver(rx, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if (sticky != null) {
            last = sticky;
            lastAt = System.currentTimeMillis();
        }
        if (pm != null) {
            thermalStatus = pm.getCurrentThermalStatus();
            thermalAt = System.currentTimeMillis();
            tl = s -> {
                thermalStatus = s;
                thermalAt = System.currentTimeMillis();
                render();
            };
            pm.addThermalStatusListener(act.getMainExecutor(), tl);
        }
        act.handler.post(tick);
    }

    @Override
    void onHide() {
        act.handler.removeCallbacks(tick);
        if (rx != null) act.unregisterReceiver(rx);
        rx = null;
        if (pm != null && tl != null) pm.removeThermalStatusListener(tl);
        tl = null;
    }

    private void render() {
        if (detail == null) return;
        StringBuilder b = new StringBuilder();
        if (last == null) {
            big.setText("No battery broadcast");
        } else {
            int level = last.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
            int scale = last.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
            int pct = scale > 0 && level >= 0 ? level * 100 / scale : -1;
            int status = last.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
            big.setText((pct >= 0 ? pct + " %" : "? %") + "  " + status(status));
            big.setTextColor(pct < 0 ? Ui.DIM : pct <= 15 ? Ui.BAD : pct <= 30 ? Ui.WARN : Ui.GOOD);
            int mv = last.getIntExtra(BatteryManager.EXTRA_VOLTAGE, -1);
            int temp = last.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Integer.MIN_VALUE);
            b.append(Ui.f("level      %d/%d", level, scale));
            b.append(Ui.f("\nvoltage    %s", mv > 0 ? Ui.f("%.3f V", mv / 1000.0) : "?"));
            b.append(Ui.f("\ntemp       %s", temp != Integer.MIN_VALUE ? Ui.f("%.1f °C", temp / 10.0) : "?"));
            b.append("\nhealth     ").append(health(last.getIntExtra(BatteryManager.EXTRA_HEALTH, -1)));
            b.append("\nplugged    ").append(plugged(last.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1)));
            b.append("\npresent    ").append(Ui.yes(last.getBooleanExtra(BatteryManager.EXTRA_PRESENT, false)));
            String tech = last.getStringExtra(BatteryManager.EXTRA_TECHNOLOGY);
            b.append(" · ").append(tech != null && !tech.isEmpty() ? tech : "technology ?");
            b.append("\nlow        ").append(Ui.yes(last.getBooleanExtra(BatteryManager.EXTRA_BATTERY_LOW, false)));
        }
        if (bm != null) {
            b.append("\ncurrent    ").append(microAmps(bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW)))
                    .append(" now, ").append(microAmps(bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_AVERAGE))).append(" avg");
            int cc = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER);
            int cap = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
            b.append("\ncharge     ").append(cc > 0 && cc != Integer.MAX_VALUE ? Ui.f("%d mAh", cc / 1000) : "?")
                    .append(" · capacity ").append(cap >= 0 && cap != Integer.MIN_VALUE ? cap + " %" : "?");
            b.append("\ncharging   ").append(Ui.yes(bm.isCharging()));
            long left = bm.computeChargeTimeRemaining();
            if (left > 0) b.append(Ui.f(" · full in %d min", left / 60000));
        }
        b.append("\nupdated    ").append(lastAt > 0 ? Ui.clock(lastAt) : "—").append(" (battery broadcast)");
        detail.setText(b);

        StringBuilder t = new StringBuilder();
        if (pm != null) {
            t.append("status     ").append(thermal(thermalStatus)).append(" since ").append(Ui.clock(thermalAt));
            float hr = pm.getThermalHeadroom(10);
            t.append("\nheadroom   ").append(Float.isNaN(hr) ? "not supported" : Ui.f("%.2f (1.0 = throttling)", hr));
            t.append("\npower save ").append(Ui.yes(pm.isPowerSaveMode())).append(" · idle ").append(Ui.yes(pm.isDeviceIdleMode()))
                    .append(" · interactive ").append(Ui.yes(pm.isInteractive()));
        }
        int shown = 0;
        int misses = 0;
        for (int i = 0; i < 40 && misses < 3; i++) {
            String type = Ui.read("/sys/class/thermal/thermal_zone" + i + "/type");
            if (type == null) {
                misses++;
                continue;
            }
            String raw = Ui.read("/sys/class/thermal/thermal_zone" + i + "/temp");
            String temp = "?";
            if (raw != null) {
                try {
                    long v = Long.parseLong(raw);
                    temp = Ui.f("%.1f °C", Math.abs(v) > 500 ? v / 1000.0 : (double) v);
                } catch (NumberFormatException ignored) {
                    temp = raw;
                }
            }
            t.append(Ui.f("\nzone %-2d %-18s %s", i, type.length() > 18 ? type.substring(0, 18) : type, temp));
            shown++;
        }
        if (shown == 0) t.append("\nkernel thermal zones: not readable");
        thermal.setText(t);
    }

    private static String microAmps(int ua) {
        if (ua == Integer.MIN_VALUE || ua == 0) return "?";
        return Ui.f("%d mA", ua / 1000);
    }

    static String status(int s) {
        switch (s) {
            case BatteryManager.BATTERY_STATUS_CHARGING: return "Charging";
            case BatteryManager.BATTERY_STATUS_DISCHARGING: return "Discharging";
            case BatteryManager.BATTERY_STATUS_NOT_CHARGING: return "Not charging";
            case BatteryManager.BATTERY_STATUS_FULL: return "Full";
            default: return "Unknown";
        }
    }

    static String health(int h) {
        switch (h) {
            case BatteryManager.BATTERY_HEALTH_GOOD: return "good";
            case BatteryManager.BATTERY_HEALTH_OVERHEAT: return "overheat";
            case BatteryManager.BATTERY_HEALTH_DEAD: return "dead";
            case BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE: return "over voltage";
            case BatteryManager.BATTERY_HEALTH_UNSPECIFIED_FAILURE: return "failure";
            case BatteryManager.BATTERY_HEALTH_COLD: return "cold";
            default: return "unknown";
        }
    }

    static String plugged(int p) {
        if (p == 0) return "no (on battery)";
        StringBuilder b = new StringBuilder();
        if ((p & BatteryManager.BATTERY_PLUGGED_AC) != 0) b.append("AC ");
        if ((p & BatteryManager.BATTERY_PLUGGED_USB) != 0) b.append("USB ");
        if ((p & BatteryManager.BATTERY_PLUGGED_WIRELESS) != 0) b.append("wireless ");
        return b.length() == 0 ? "? (" + p + ")" : b.toString().trim();
    }

    static String thermal(int s) {
        switch (s) {
            case PowerManager.THERMAL_STATUS_NONE: return "NONE";
            case PowerManager.THERMAL_STATUS_LIGHT: return "LIGHT";
            case PowerManager.THERMAL_STATUS_MODERATE: return "MODERATE";
            case PowerManager.THERMAL_STATUS_SEVERE: return "SEVERE";
            case PowerManager.THERMAL_STATUS_CRITICAL: return "CRITICAL";
            case PowerManager.THERMAL_STATUS_EMERGENCY: return "EMERGENCY";
            case PowerManager.THERMAL_STATUS_SHUTDOWN: return "SHUTDOWN";
            default: return "unknown";
        }
    }
}
