// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.FileReader;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Colours, sizes and small view factories shared by all screens. */
final class Ui {
    static final int BG = 0xFF0B0D10;
    static final int BAR = 0xFF161A1F;
    static final int PANEL = 0xFF1F252C;
    static final int PANEL_FOCUS = 0xFF2C4A31;
    static final int PANEL_PRESS = 0xFF2E7D32;
    static final int TRACK = 0xFF263038;
    static final int TEXT = 0xFFECEFF1;
    static final int DIM = 0xFF98A6B0;
    static final int ACCENT = 0xFF7BD17F;
    static final int FOCUS = 0xFFFFC400;
    static final int WARN = 0xFFFFB300;
    static final int BAD = 0xFFEF5350;
    static final int GOOD = 0xFF66BB6A;
    /** X red, Y green, Z blue, then extra channels. */
    static final int[] AXIS = {0xFFEF5350, 0xFF66BB6A, 0xFF42A5F5, 0xFFFFCA28, 0xFFBA68C8, 0xFF4DD0E1};

    private static float density = 1.5f;
    private static float scaled = 1.5f;

    private Ui() {}

    static void init(Context c) {
        density = c.getResources().getDisplayMetrics().density;
        scaled = c.getResources().getDisplayMetrics().scaledDensity;
    }

    static int dp(float v) {
        return Math.round(v * density);
    }

    /** Text size in sp, in pixels, for Paint. */
    static float sp(float v) {
        return v * scaled;
    }

    static String f(String fmt, Object... args) {
        return String.format(Locale.ROOT, fmt, args);
    }

    static TextView text(Context c, CharSequence s, float sp, int color) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    static TextView mono(Context c, float sp) {
        TextView t = text(c, "", sp, TEXT);
        t.setTypeface(Typeface.MONOSPACE);
        return t;
    }

    static TextView section(Context c, String s) {
        TextView t = text(c, s, 15, ACCENT);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(10), 0, dp(2));
        return t;
    }

    static TextView button(Context c, CharSequence s, View.OnClickListener l) {
        TextView b = text(c, s, 16, TEXT);
        b.setGravity(Gravity.CENTER);
        b.setPadding(dp(10), dp(8), dp(10), dp(8));
        b.setMinHeight(dp(44));
        focusable(b);
        b.setOnClickListener(l);
        return b;
    }

    /** Dark tile that gets a yellow frame when the trackpad moves focus onto it. */
    static void focusable(View v) {
        v.setBackground(stateBg());
        v.setFocusable(true);
        v.setClickable(true);
    }

    static StateListDrawable stateBg() {
        StateListDrawable s = new StateListDrawable();
        s.addState(new int[] {android.R.attr.state_pressed}, round(PANEL_PRESS, 0));
        s.addState(new int[] {android.R.attr.state_focused}, round(PANEL_FOCUS, FOCUS));
        s.addState(new int[] {}, round(PANEL, 0));
        return s;
    }

    static GradientDrawable round(int fill, int stroke) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(8));
        if (stroke != 0) g.setStroke(dp(3), stroke);
        return g;
    }

    static LinearLayout col(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    static LinearLayout row(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.HORIZONTAL);
        return l;
    }

    /** Equal-width cell in a row, with a small gap. */
    static LinearLayout.LayoutParams cell() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1);
        p.setMargins(dp(3), dp(3), dp(3), dp(3));
        return p;
    }

    static LinearLayout.LayoutParams fill() {
        return new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1);
    }

    static LinearLayout.LayoutParams gap(int w, int h, int m) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h);
        p.setMargins(m, m, m, m);
        return p;
    }

    static String clock(long wallMs) {
        return new SimpleDateFormat("HH:mm:ss.SSS", Locale.ROOT).format(new Date(wallMs));
    }

    /** First line of a small sysfs or procfs file, or null when it cannot be read. */
    static String read(String path) {
        try (BufferedReader r = new BufferedReader(new FileReader(path))) {
            String s = r.readLine();
            return s == null ? null : s.trim();
        } catch (IOException | RuntimeException e) {
            return null;
        }
    }

    static String yes(boolean b) {
        return b ? "yes" : "no";
    }

    static String mb(long bytes) {
        return f("%d MB", bytes / (1024 * 1024));
    }

    static float clamp(float v, float lo, float hi) {
        return v < lo ? lo : v > hi ? hi : v;
    }
}
