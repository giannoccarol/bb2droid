// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Intent;
import android.content.res.Configuration;
import android.os.PowerManager;
import android.view.Display;
import android.view.KeyEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;

/**
 * The holster magnet works a hall switch that the kernel reports as SW_LID. Apps cannot read switches, so this
 * screen keeps a time list of what the switch causes: screen off and on (and keyboard/navigation config changes).
 * The list is filled by MainActivity's receiver for as long as the app is open, on any screen.
 */
final class LidScreen extends Screen {
    private static final ArrayList<String> LOG = new ArrayList<>();
    private static long lastWall;
    private static LidScreen live;

    private TextView state;
    private TextView list;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            refresh();
            act.handler.postDelayed(this, 1000);
        }
    };

    LidScreen(MainActivity a) {
        super(a);
    }

    static String actionName(String action) {
        if (Intent.ACTION_SCREEN_OFF.equals(action)) return "SCREEN OFF";
        if (Intent.ACTION_SCREEN_ON.equals(action)) return "SCREEN ON";
        if (Intent.ACTION_USER_PRESENT.equals(action)) return "unlocked";
        return String.valueOf(action);
    }

    static void record(String what) {
        long now = System.currentTimeMillis();
        String gap = lastWall == 0 ? "" : "  (+" + duration(now - lastWall) + ")";
        LOG.add(0, Ui.clock(now) + "  " + what + gap);
        while (LOG.size() > 60) LOG.remove(LOG.size() - 1);
        lastWall = now;
        if (live != null) live.refresh();
    }

    static void configChanged(Configuration a, Configuration b) {
        if (a.hardKeyboardHidden != b.hardKeyboardHidden) {
            record("hard keyboard " + (b.hardKeyboardHidden == Configuration.HARDKEYBOARDHIDDEN_YES ? "hidden" : "available"));
        }
        if (a.navigationHidden != b.navigationHidden) {
            record("navigation " + (b.navigationHidden == Configuration.NAVIGATIONHIDDEN_YES ? "hidden" : "available"));
        }
        if (a.keyboard != b.keyboard) record("keyboard type " + b.keyboard);
    }

    private static String duration(long ms) {
        if (ms < 1000) return ms + " ms";
        if (ms < 60_000) return Ui.f("%.1f s", ms / 1000.0);
        return Ui.f("%d min %02d s", ms / 60_000, (ms / 1000) % 60);
    }

    @Override
    String title() {
        return "Lid";
    }

    @Override
    String hint() {
        return "C: clear · Back: home";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(8), Ui.dp(4), Ui.dp(8), Ui.dp(8));
        col.addView(Ui.text(act, "The holster magnet works a hall switch (SW_LID). Apps cannot read it, so this list "
                + "records what it causes while the app is open: put the phone in the holster and take it out. "
                + "Each should add SCREEN OFF / SCREEN ON. Nothing added means the lid does not reach Android.", 13, Ui.DIM));
        state = Ui.mono(act, 14);
        state.setPadding(0, Ui.dp(6), 0, Ui.dp(4));
        col.addView(state);
        list = Ui.mono(act, 14);
        col.addView(list);
        ScrollView sv = new ScrollView(act);
        sv.setFocusable(true); // lets the trackpad scroll it
        sv.setDefaultFocusHighlightEnabled(false);
        sv.addView(col);
        return sv;
    }

    @Override
    void onShow() {
        live = this;
        act.handler.post(tick);
    }

    @Override
    void onHide() {
        if (live == this) live = null;
        act.handler.removeCallbacks(tick);
    }

    @Override
    boolean preKey(KeyEvent e) {
        if (e.getKeyCode() != KeyEvent.KEYCODE_C) return false;
        if (down(e)) {
            LOG.clear();
            lastWall = 0;
            refresh();
        }
        return true;
    }

    private void refresh() {
        if (list == null) return;
        PowerManager pm = act.getSystemService(PowerManager.class);
        Display d = act.getDisplay();
        Configuration c = act.getResources().getConfiguration();
        state.setText("screen now " + (pm != null && pm.isInteractive() ? "ON (interactive)" : "OFF")
                + " · display " + (d != null ? displayState(d.getState()) : "?")
                + "\nhard keyboard " + (c.hardKeyboardHidden == Configuration.HARDKEYBOARDHIDDEN_NO ? "available" : "hidden")
                + " · " + LOG.size() + " events");
        StringBuilder b = new StringBuilder();
        for (String s : LOG) b.append(s).append('\n');
        list.setText(b);
    }

    private static String displayState(int s) {
        switch (s) {
            case Display.STATE_ON: return "ON";
            case Display.STATE_OFF: return "OFF";
            case Display.STATE_DOZE: return "DOZE";
            case Display.STATE_DOZE_SUSPEND: return "DOZE_SUSPEND";
            case Display.STATE_ON_SUSPEND: return "ON_SUSPEND";
            case Display.STATE_VR: return "VR";
            default: return "UNKNOWN";
        }
    }
}
