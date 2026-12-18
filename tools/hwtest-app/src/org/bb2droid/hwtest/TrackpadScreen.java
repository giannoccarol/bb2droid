// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.Random;

/**
 * Trackpad. With kernel patch 0151 and the trackpad in its default mode, keys, the kernel sends the motion as
 * DPAD keys on the device q20-trackpad-keys (one key per 26 counts by default), and the press arrives from the
 * keyboard matrix as DPAD_CENTER. In the other mode, mouse, the trackpad moves Android's pointer and the press
 * is a mouse button, so no DPAD key reaches this screen. With an older kernel and device tree the idc put the
 * trackpad in navigation mode: trackball motion that the framework turned into DPAD keys (6 counts per step),
 * which onTrackball still counts.
 * Counts both, moves a cursor on a grid to hit targets, and checks the axis directions step by step.
 */
final class TrackpadScreen extends Screen {
    private static final String[] DIRS = {"UP", "RIGHT", "DOWN", "LEFT"};
    private static final String[] ARROW = {"↑", "→", "↓", "←"};
    private static final int COLS = 9;
    private static final int ROWS = 5;

    private final int[] count = new int[4];
    private final int[] got = {-1, -1, -1, -1};
    private final int[] window = new int[4];
    private final ArrayDeque<Long> recent = new ArrayDeque<>();
    private final Random rnd = new Random();
    private int presses;
    private int held;
    private int hits;
    private int misses;
    private int lastDir = -1;
    private int rate;
    private int peak;
    private int curX = COLS / 2;
    private int curY = ROWS / 2;
    private int tgtX;
    private int tgtY;
    private long lastKey;
    private long gap = -1;
    private long flashUntil;
    private int flashColor;
    private int rawEvents;
    private float sumX;
    private float sumY;
    private float lastX;
    private float lastY;
    private String keyFrom = "nothing yet";
    private int step = -1;
    private boolean windowOpen;
    private String verdict;
    private TextView info;
    private Pad pad;
    private final Runnable closeWindow = this::finishStep;

    TrackpadScreen(MainActivity a) {
        super(a);
    }

    @Override
    String title() {
        return "Trackpad";
    }

    @Override
    String hint() {
        return "R: reset · D: direction check";
    }

    @Override
    View build() {
        newTarget();
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(4), Ui.dp(2), Ui.dp(4), Ui.dp(2));
        info = Ui.mono(act, 13);
        info.setLines(5);
        col.addView(info);
        pad = new Pad(act);
        pad.setFocusable(true);
        col.addView(pad, Ui.fill());
        LinearLayout r = Ui.row(act);
        r.addView(Ui.button(act, "Reset (R)", v -> reset()), Ui.cell());
        r.addView(Ui.button(act, "Direction check (D)", v -> startCheck()), Ui.cell());
        col.addView(r);
        render();
        return col;
    }

    @Override
    View defaultFocus() {
        return pad;
    }

    @Override
    void onShow() {
        // Leave touch mode now, so that the first trackpad step is counted instead of being used to show focus.
        pad.requestFocusFromTouch();
    }

    @Override
    void onHide() {
        act.handler.removeCallbacks(closeWindow);
    }

    private static int dirOf(int k) {
        switch (k) {
            case KeyEvent.KEYCODE_DPAD_UP: return 0;
            case KeyEvent.KEYCODE_DPAD_RIGHT: return 1;
            case KeyEvent.KEYCODE_DPAD_DOWN: return 2;
            case KeyEvent.KEYCODE_DPAD_LEFT: return 3;
            default: return -1;
        }
    }

    @Override
    boolean preKey(KeyEvent e) {
        int k = e.getKeyCode();
        int dir = dirOf(k);
        boolean dn = e.getAction() == KeyEvent.ACTION_DOWN;
        if (dir >= 0) {
            if (dn) onDir(dir, e);
            return true;
        }
        if (k == KeyEvent.KEYCODE_DPAD_CENTER) {
            if (dn) onPress(e);
            else held = 0;
            return true;
        }
        if (k == KeyEvent.KEYCODE_R || k == KeyEvent.KEYCODE_D) {
            if (down(e)) {
                if (k == KeyEvent.KEYCODE_R) reset();
                else startCheck();
            }
            return true;
        }
        return false;
    }

    private void onDir(int dir, KeyEvent e) {
        long t = e.getEventTime();
        count[dir]++;
        lastDir = dir;
        gap = lastKey > 0 ? t - lastKey : -1;
        lastKey = t;
        recent.addLast(t);
        while (!recent.isEmpty() && t - recent.peekFirst() > 1000) recent.removeFirst();
        rate = recent.size();
        peak = Math.max(peak, rate);
        keyFrom = from(e);
        int[] dx = {0, 1, 0, -1};
        int[] dy = {-1, 0, 1, 0};
        curX = Math.max(0, Math.min(COLS - 1, curX + dx[dir]));
        curY = Math.max(0, Math.min(ROWS - 1, curY + dy[dir]));
        if (step >= 0) {
            if (!windowOpen) {
                windowOpen = true;
                Arrays.fill(window, 0);
                act.handler.postDelayed(closeWindow, 450);
            }
            window[dir]++;
        }
        render();
    }

    private void onPress(KeyEvent e) {
        keyFrom = from(e);
        if (e.getRepeatCount() > 0) {
            held = e.getRepeatCount();
            render();
            return;
        }
        presses++;
        if (curX == tgtX && curY == tgtY) {
            hits++;
            flashColor = Ui.GOOD;
            newTarget();
        } else {
            misses++;
            flashColor = Ui.BAD;
        }
        flashUntil = SystemClock.uptimeMillis() + 250;
        pad.postInvalidateDelayed(260);
        render();
    }

    @Override
    void onTrackball(MotionEvent e) {
        rawEvents++;
        lastX = e.getX();
        lastY = e.getY();
        sumX += lastX;
        sumY += lastY;
        render();
    }

    private static String from(KeyEvent e) {
        InputDevice d = e.getDevice();
        String n = d != null ? d.getName() : "virtual";
        boolean synth = e.getDeviceId() == KeyCharacterMap.VIRTUAL_KEYBOARD || (e.getFlags() & KeyEvent.FLAG_FALLBACK) != 0;
        return n + (synth ? " (made from trackball motion)" : "");
    }

    private void newTarget() {
        do {
            tgtX = rnd.nextInt(COLS);
            tgtY = rnd.nextInt(ROWS);
        } while (tgtX == curX && tgtY == curY);
    }

    private void reset() {
        Arrays.fill(count, 0);
        presses = held = hits = misses = rate = peak = rawEvents = 0;
        lastDir = -1;
        gap = -1;
        lastKey = 0;
        sumX = sumY = lastX = lastY = 0;
        recent.clear();
        keyFrom = "nothing yet";
        curX = COLS / 2;
        curY = ROWS / 2;
        newTarget();
        step = -1;
        verdict = null;
        render();
    }

    private void startCheck() {
        act.handler.removeCallbacks(closeWindow);
        windowOpen = false;
        Arrays.fill(got, -1);
        verdict = null;
        step = 0;
        render();
    }

    private void finishStep() {
        windowOpen = false;
        if (step < 0) return;
        int best = 0;
        for (int i = 1; i < 4; i++) if (window[i] > window[best]) best = i;
        got[step] = best;
        step++;
        if (step == 4) {
            step = -1;
            verdict = judge();
        }
        render();
    }

    private String judge() {
        boolean ok = true;
        for (int i = 0; i < 4; i++) if (got[i] != i) ok = false;
        if (ok) return "All four directions match.";
        boolean xInv = got[1] == 3 && got[3] == 1;
        boolean yInv = got[0] == 2 && got[2] == 0;
        boolean swapped = (got[0] == 1 || got[0] == 3) && (got[1] == 0 || got[1] == 2);
        if (swapped) return "X and Y look swapped: up gave " + DIRS[got[0]] + ", right gave " + DIRS[got[1]] + ".";
        if (xInv && yInv) return "Both axes are inverted.";
        if (xInv) return "Left and right are inverted.";
        if (yInv) return "Up and down are inverted.";
        StringBuilder b = new StringBuilder("Mixed:");
        for (int i = 0; i < 4; i++) b.append(' ').append(ARROW[i]).append('=').append(ARROW[got[i]]);
        return b.append(". Repeat with one slow swipe per step.").toString();
    }

    private void render() {
        StringBuilder b = new StringBuilder();
        b.append("last ").append(lastDir < 0 ? "—" : DIRS[lastDir]);
        if (gap >= 0) b.append(Ui.f(" · gap %d ms", gap));
        b.append(Ui.f(" · %d/s (peak %d/s)", rate, peak));
        b.append(Ui.f("\n↑ %d  → %d  ↓ %d  ← %d  · press %d", count[0], count[1], count[2], count[3], presses));
        if (held > 0) b.append(Ui.f(" (held, repeat %d)", held));
        b.append(Ui.f("\nraw %d ev · Σx %+.1f Σy %+.1f · last %+.2f %+.2f", rawEvents, sumX, sumY, lastX, lastY));
        b.append("\nkeys from ").append(keyFrom);
        b.append(Ui.f("\ntarget: %d hit, %d miss · move onto green, press", hits, misses));
        info.setText(b);
        pad.invalidate();
    }

    private final class Pad extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF r = new RectF();

        Pad(Context c) {
            super(c);
            setDefaultFocusHighlightEnabled(false);
        }

        @Override
        protected void onDraw(Canvas c) {
            float w = getWidth();
            float h = getHeight();
            float cw = w / COLS;
            float ch = h / ROWS;
            float g = Ui.dp(3);
            float rad = Ui.dp(6);
            p.setStyle(Paint.Style.FILL);
            for (int y = 0; y < ROWS; y++) {
                for (int x = 0; x < COLS; x++) {
                    r.set(x * cw + g, y * ch + g, (x + 1) * cw - g, (y + 1) * ch - g);
                    p.setColor(x == tgtX && y == tgtY ? 0xFF2E7D32 : Ui.PANEL);
                    c.drawRoundRect(r, rad, rad, p);
                }
            }
            r.set(curX * cw + g, curY * ch + g, (curX + 1) * cw - g, (curY + 1) * ch - g);
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(Ui.dp(4));
            p.setColor(Ui.FOCUS);
            c.drawRoundRect(r, rad, rad, p);
            if (SystemClock.uptimeMillis() < flashUntil) {
                p.setColor(flashColor);
                p.setStrokeWidth(Ui.dp(6));
                c.drawRect(0, 0, w, h, p);
            }
            p.setStyle(Paint.Style.FILL);
            p.setTextAlign(Paint.Align.CENTER);
            if (step >= 0) {
                p.setColor(0xD0000000);
                c.drawRect(0, h * 0.2f, w, h * 0.8f, p);
                p.setColor(Ui.TEXT);
                p.setTextSize(Ui.sp(30));
                c.drawText("Slide " + DIRS[step] + " " + ARROW[step], w / 2, h * 0.47f, p);
                p.setTextSize(Ui.sp(14));
                p.setColor(Ui.DIM);
                c.drawText(Ui.f("step %d/4 · one clean swipe, then wait", step + 1), w / 2, h * 0.62f, p);
                c.drawText("UP = toward the screen", w / 2, h * 0.72f, p);
            } else if (verdict != null) {
                p.setColor(0xD0000000);
                c.drawRect(0, h - Ui.sp(34), w, h, p);
                p.setTextSize(Ui.sp(15));
                p.setColor(verdict.startsWith("All") ? Ui.GOOD : Ui.WARN);
                c.drawText(verdict, w / 2, h - Ui.sp(12), p);
            }
            p.setTextAlign(Paint.Align.LEFT);
        }
    }
}
