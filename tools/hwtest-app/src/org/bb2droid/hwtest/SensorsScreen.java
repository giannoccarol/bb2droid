// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.graphics.Typeface;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.TriggerEvent;
import android.hardware.TriggerEventListener;
import android.os.SystemClock;
import android.view.KeyEvent;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/** Sensor list, then one sensor live: values, rate, timestamp gaps, delivery lag and a picture for its type. */
final class SensorsScreen extends Screen implements SensorEventListener {
    private static final int[] RATES = {
        SensorManager.SENSOR_DELAY_NORMAL, SensorManager.SENSOR_DELAY_UI, SensorManager.SENSOR_DELAY_GAME, SensorManager.SENSOR_DELAY_FASTEST,
    };
    private static final String[] RATE_NAMES = {"Normal (5 Hz)", "UI (15 Hz)", "Game (50 Hz)", "Fastest"};

    private final SensorManager sm;
    private final List<Sensor> sensors;
    private FrameLayout frame;
    private View list;
    private View[] rows = new View[0];
    private int listFocus;

    private Sensor cur;
    private Sensor helper;
    private SensorView view;
    private TextView stats;
    private TextView toggle;
    private TextView rate;
    private TriggerEventListener trigger;
    private boolean on;
    private boolean paused;
    private int rateIdx = 2;

    private long count;
    private long lastTs;
    private long winStartNs;
    private long winCount;
    private double hz = -1;
    private double lastDt = -1;
    private double winMin = Double.MAX_VALUE;
    private double winMax;
    private double shownMin = -1;
    private double shownMax = -1;
    private double lagMs;
    private int accuracy = -9;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            updateStats();
            act.handler.postDelayed(this, 200);
        }
    };

    SensorsScreen(MainActivity a) {
        super(a);
        sm = a.getSystemService(SensorManager.class);
        sensors = sm != null ? sm.getSensorList(Sensor.TYPE_ALL) : new ArrayList<Sensor>();
    }

    @Override
    String title() {
        return "Sensors";
    }

    @Override
    String hint() {
        return "Press: open · Back: home";
    }

    @Override
    View build() {
        frame = new FrameLayout(act);
        list = buildList();
        frame.addView(list);
        return frame;
    }

    @Override
    View defaultFocus() {
        return rows.length > 0 ? rows[0] : null;
    }

    private View buildList() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(6), Ui.dp(4), Ui.dp(6), Ui.dp(6));
        int wake = 0;
        for (Sensor s : sensors) if (s.isWakeUpSensor()) wake++;
        col.addView(Ui.text(act, Ui.f("%d sensors (%d wake-up). Open one for live values.", sensors.size(), wake), 14, Ui.DIM));
        if (sensors.isEmpty()) {
            col.addView(Ui.text(act, "SensorManager reports no sensors. Check the sensor HAL (ro.hardware.sensors=q20) and android.hardware.sensors@1.0-service.", 16, Ui.WARN));
        }
        rows = new View[sensors.size()];
        for (int i = 0; i < sensors.size(); i++) {
            Sensor s = sensors.get(i);
            LinearLayout r = Ui.col(act);
            Ui.focusable(r);
            r.setPadding(Ui.dp(10), Ui.dp(6), Ui.dp(10), Ui.dp(6));
            TextView n = Ui.text(act, s.getName(), 17, Ui.TEXT);
            n.setTypeface(Typeface.DEFAULT_BOLD);
            r.addView(n);
            r.addView(Ui.text(act, describe(s), 13, Ui.DIM));
            final int idx = i;
            r.setOnClickListener(v -> {
                listFocus = idx;
                openDetail(s);
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            lp.topMargin = Ui.dp(5);
            col.addView(r, lp);
            rows[i] = r;
        }
        ScrollView sv = new ScrollView(act);
        sv.addView(col);
        return sv;
    }

    static String describe(Sensor s) {
        String unit = unit(s.getType());
        StringBuilder b = new StringBuilder();
        b.append(shortType(s)).append(" (").append(s.getType()).append(") · ").append(s.getVendor()).append(" v").append(s.getVersion());
        b.append("\nrange ").append(num(s.getMaximumRange())).append(' ').append(unit)
                .append(" · resolution ").append(num(s.getResolution())).append(' ').append(unit)
                .append(" · ").append(num(s.getPower())).append(" mA");
        b.append('\n').append(mode(s.getReportingMode()));
        int md = s.getMinDelay();
        if (md > 0) b.append(Ui.f(" · min delay %d µs (max %.0f Hz)", md, 1e6 / md));
        b.append(s.isWakeUpSensor() ? " · wake-up" : " · non-wake-up");
        return b.toString();
    }

    static String shortType(Sensor s) {
        String t = s.getStringType();
        if (t == null) return "type " + s.getType();
        if (t.startsWith("android.sensor.")) t = t.substring(15);
        return t.replace('_', ' ');
    }

    static String unit(int type) {
        switch (type) {
            case Sensor.TYPE_ACCELEROMETER:
            case Sensor.TYPE_ACCELEROMETER_UNCALIBRATED:
            case Sensor.TYPE_GRAVITY:
            case Sensor.TYPE_LINEAR_ACCELERATION:
                return "m/s²";
            case Sensor.TYPE_GYROSCOPE:
            case Sensor.TYPE_GYROSCOPE_UNCALIBRATED:
                return "rad/s";
            case Sensor.TYPE_MAGNETIC_FIELD:
            case Sensor.TYPE_MAGNETIC_FIELD_UNCALIBRATED:
                return "µT";
            case Sensor.TYPE_LIGHT:
                return "lx";
            case Sensor.TYPE_PROXIMITY:
                return "cm";
            case Sensor.TYPE_PRESSURE:
                return "hPa";
            case Sensor.TYPE_AMBIENT_TEMPERATURE:
                return "°C";
            case Sensor.TYPE_RELATIVE_HUMIDITY:
                return "%";
            case 3: // Sensor.TYPE_ORIENTATION (deprecated)
                return "°";
            case Sensor.TYPE_STEP_COUNTER:
            case Sensor.TYPE_STEP_DETECTOR:
                return "steps";
            case Sensor.TYPE_HEART_RATE:
                return "bpm";
            default:
                return "";
        }
    }

    static String mode(int m) {
        switch (m) {
            case Sensor.REPORTING_MODE_CONTINUOUS: return "continuous";
            case Sensor.REPORTING_MODE_ON_CHANGE: return "on change";
            case Sensor.REPORTING_MODE_ONE_SHOT: return "one shot";
            case Sensor.REPORTING_MODE_SPECIAL_TRIGGER: return "special trigger";
            default: return "mode " + m;
        }
    }

    static String accName(int a) {
        switch (a) {
            case SensorManager.SENSOR_STATUS_NO_CONTACT: return "no contact";
            case SensorManager.SENSOR_STATUS_UNRELIABLE: return "UNRELIABLE";
            case SensorManager.SENSOR_STATUS_ACCURACY_LOW: return "LOW";
            case SensorManager.SENSOR_STATUS_ACCURACY_MEDIUM: return "MEDIUM";
            case SensorManager.SENSOR_STATUS_ACCURACY_HIGH: return "HIGH";
            default: return "—";
        }
    }

    static String num(float v) {
        float a = Math.abs(v);
        if (a == 0) return "0";
        if (a >= 1000) return Ui.f("%.0f", v);
        if (a >= 10) return Ui.f("%.1f", v);
        if (a >= 0.1f) return Ui.f("%.3f", v);
        return Ui.f("%.2e", v);
    }

    // ----- detail -------------------------------------------------------------------------------

    private void openDetail(Sensor s) {
        cur = s;
        int t = s.getType();
        helper = (t == Sensor.TYPE_MAGNETIC_FIELD || t == Sensor.TYPE_MAGNETIC_FIELD_UNCALIBRATED)
                ? sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) : null;
        LinearLayout d = Ui.col(act);
        d.setPadding(Ui.dp(6), Ui.dp(2), Ui.dp(6), 0);
        TextView name = Ui.text(act, s.getName(), 17, Ui.TEXT);
        name.setTypeface(Typeface.DEFAULT_BOLD);
        name.setSingleLine(true);
        d.addView(name);
        d.addView(Ui.text(act, shortType(s) + " · " + s.getVendor() + " · " + mode(s.getReportingMode())
                + (s.isWakeUpSensor() ? " · wake-up" : ""), 12, Ui.DIM));
        LinearLayout ctl = Ui.row(act);
        toggle = Ui.button(act, "", v -> setOn(!on));
        rate = Ui.button(act, "", v -> cycleRate());
        ctl.addView(toggle, Ui.cell());
        ctl.addView(rate, Ui.cell());
        if (s.getReportingMode() == Sensor.REPORTING_MODE_ONE_SHOT) rate.setVisibility(View.GONE);
        d.addView(ctl);
        stats = Ui.mono(act, 13);
        stats.setLines(2);
        d.addView(stats);
        view = new SensorView(act, s);
        d.addView(view, Ui.fill());
        frame.removeAllViews();
        frame.addView(d);
        act.setHint("Space: on/off · R: rate · Back: list");
        count = 0;
        lastTs = 0;
        lastDt = -1;
        hz = -1;
        shownMin = shownMax = -1;
        winMin = Double.MAX_VALUE;
        winMax = 0;
        winStartNs = SystemClock.elapsedRealtimeNanos();
        winCount = 0;
        accuracy = -9;
        setOn(true);
        toggle.requestFocus();
        act.handler.removeCallbacks(tick);
        act.handler.post(tick);
    }

    private void closeDetail() {
        stop();
        act.handler.removeCallbacks(tick);
        cur = null;
        view = null;
        stats = null;
        frame.removeAllViews();
        frame.addView(list);
        act.setHint(hint());
        if (listFocus < rows.length) rows[listFocus].requestFocus();
    }

    @Override
    boolean onBack() {
        if (cur == null) return false;
        closeDetail();
        return true;
    }

    @Override
    boolean preKey(KeyEvent e) {
        if (cur == null) return false;
        int k = e.getKeyCode();
        if (k == KeyEvent.KEYCODE_SPACE || k == KeyEvent.KEYCODE_O || k == KeyEvent.KEYCODE_R) {
            if (down(e)) {
                if (k == KeyEvent.KEYCODE_R) cycleRate();
                else setOn(!on);
            }
            return true;
        }
        return false;
    }

    private void cycleRate() {
        rateIdx = (rateIdx + 1) % RATES.length;
        if (on) setOn(true);
        else rate.setText("Rate: " + RATE_NAMES[rateIdx]);
    }

    private void setOn(boolean want) {
        if (cur == null) return;
        stop();
        on = want;
        if (on && !paused) start();
        toggle.setText(on ? "● Running (Space)" : "○ Stopped (Space)");
        toggle.setTextColor(on ? Ui.GOOD : Ui.DIM);
        rate.setText("Rate: " + RATE_NAMES[rateIdx]);
    }

    private void start() {
        if (cur.getReportingMode() == Sensor.REPORTING_MODE_ONE_SHOT) {
            trigger = new TriggerEventListener() {
                @Override
                public void onTrigger(TriggerEvent ev) {
                    trigger = null;
                    onEvent(ev.values, ev.timestamp, -9);
                    act.handler.post(() -> {
                        if (cur != null) setOn(false);
                        if (view != null) view.note("Triggered at " + Ui.clock(System.currentTimeMillis()) + ". One-shot: press Space to arm again.");
                    });
                }
            };
            boolean ok = sm.requestTriggerSensor(trigger, cur);
            view.note(ok ? "Armed: waiting for the trigger (one-shot sensor)." : "requestTriggerSensor() failed.");
            if (!ok) trigger = null;
            return;
        }
        boolean ok = sm.registerListener(this, cur, RATES[rateIdx]);
        if (!ok) view.note("registerListener() failed: the HAL did not accept this sensor.");
        if (helper != null && helper != cur) sm.registerListener(this, helper, RATES[rateIdx]);
    }

    private void stop() {
        if (sm == null) return;
        sm.unregisterListener(this);
        if (trigger != null && cur != null) sm.cancelTriggerSensor(trigger, cur);
        trigger = null;
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        if (view == null) return;
        if (e.sensor != cur) {
            view.gravity(e.values);
            return;
        }
        onEvent(e.values, e.timestamp, e.accuracy);
    }

    private void onEvent(float[] values, long ts, int acc) {
        if (view == null) return;
        count++;
        lagMs = (SystemClock.elapsedRealtimeNanos() - ts) / 1e6;
        if (lastTs != 0) {
            double dt = (ts - lastTs) / 1e6;
            lastDt = dt;
            if (dt < winMin) winMin = dt;
            if (dt > winMax) winMax = dt;
        }
        lastTs = ts;
        if (acc != -9) accuracy = acc;
        view.push(values, accuracy);
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
        if (s != cur) return;
        accuracy = a;
        if (view != null) view.accuracy(a);
    }

    private void updateStats() {
        if (stats == null) return;
        long now = SystemClock.elapsedRealtimeNanos();
        if (now - winStartNs >= 1_000_000_000L) {
            hz = (count - winCount) * 1e9 / (now - winStartNs);
            shownMin = winMin == Double.MAX_VALUE ? -1 : winMin;
            shownMax = winMin == Double.MAX_VALUE ? -1 : winMax;
            winMin = Double.MAX_VALUE;
            winMax = 0;
            winStartNs = now;
            winCount = count;
        }
        String l1 = Ui.f("%s Hz · events %d · accuracy %s", hz < 0 ? "—" : Ui.f("%.1f", hz), count, accName(accuracy));
        String l2 = lastDt < 0 ? "gap — · lag —"
                : Ui.f("gap %.2f ms (1 s: %.1f–%.1f) · lag %.1f ms", lastDt, shownMin, shownMax, lagMs);
        stats.setText(l1 + "\n" + l2);
    }

    // ----- lifecycle ----------------------------------------------------------------------------

    @Override
    void onPause() {
        paused = true;
        stop();
    }

    @Override
    void onResume() {
        paused = false;
        if (cur != null && on) start();
    }

    @Override
    void onHide() {
        stop();
        act.handler.removeCallbacks(tick);
    }
}
