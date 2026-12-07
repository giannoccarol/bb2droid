// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.view.Choreographer;
import android.view.Display;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

/** Display: solid colours, gradients, grid, a 60 Hz motion test with measured frame gaps, and window brightness. */
final class DisplayScreen extends Screen {
    private static final String[] MODES = {"Solid colours", "Gradients", "Grid & edges", "Motion 60 Hz"};

    private PatternView pattern;
    private TextView briText;
    private SeekBar seek;
    private View first;

    DisplayScreen(MainActivity a) {
        super(a);
    }

    @Override
    String title() {
        return "Display";
    }

    @Override
    String hint() {
        return "Alt+1…4 · Back: home";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(6), Ui.dp(4), Ui.dp(6), Ui.dp(6));
        TextView info = Ui.mono(act, 13);
        info.setText(describe());
        col.addView(info);
        for (int r = 0; r < 2; r++) {
            LinearLayout row = Ui.row(act);
            for (int k = 0; k < 2; k++) {
                int i = r * 2 + k;
                TextView b = Ui.button(act, (i + 1) + "  " + MODES[i], v -> showPattern(i));
                row.addView(b, Ui.cell());
                if (i == 0) first = b;
            }
            col.addView(row);
        }
        col.addView(Ui.text(act, "In a pattern: Space, tap or → next · ← back · Back: leave", 12, Ui.DIM));
        col.addView(Ui.section(act, "Window brightness (this app only)"));
        seek = new SeekBar(act);
        seek.setMin(1);
        seek.setMax(100);
        seek.setKeyProgressIncrement(5);
        seek.setFocusable(true);
        seek.setPadding(Ui.dp(16), Ui.dp(12), Ui.dp(16), Ui.dp(12));
        int sys = systemBrightness();
        seek.setProgress(sys >= 0 ? Math.max(1, Math.round(sys * 100f / 255f)) : 50);
        seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int p, boolean fromUser) {
                if (fromUser) setBrightness(p / 100f);
            }

            @Override
            public void onStartTrackingTouch(SeekBar sb) {}

            @Override
            public void onStopTrackingTouch(SeekBar sb) {}
        });
        col.addView(seek);
        LinearLayout row = Ui.row(act);
        row.addView(Ui.button(act, "Follow system brightness", v -> setBrightness(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE)), Ui.cell());
        col.addView(row);
        briText = Ui.mono(act, 13);
        col.addView(briText);
        showBrightness();
        ScrollView sv = new ScrollView(act);
        sv.addView(col);
        return sv;
    }

    @Override
    View defaultFocus() {
        return first;
    }

    private String describe() {
        Display d = act.getDisplay();
        DisplayMetrics dm = act.getResources().getDisplayMetrics();
        StringBuilder b = new StringBuilder();
        if (d != null) {
            Display.Mode m = d.getMode();
            b.append(Ui.f("panel %d×%d @ %.1f Hz (mode %d)", m.getPhysicalWidth(), m.getPhysicalHeight(), m.getRefreshRate(), m.getModeId()));
            Display.Mode[] all = d.getSupportedModes();
            if (all.length > 1) {
                b.append("\nmodes");
                for (Display.Mode x : all) b.append(Ui.f(" %d×%d@%.0f", x.getPhysicalWidth(), x.getPhysicalHeight(), x.getRefreshRate()));
            }
        }
        android.graphics.Rect wb = act.getWindowManager().getCurrentWindowMetrics().getBounds();
        b.append(Ui.f("\nwindow %d×%d px · %d dpi (%.2fx) · %.0f×%.0f dp", wb.width(), wb.height(), dm.densityDpi, dm.density,
                wb.width() / dm.density, wb.height() / dm.density));
        double inch = Math.hypot(wb.width() / dm.xdpi, wb.height() / dm.ydpi);
        b.append(Ui.f("\nxdpi %.0f ydpi %.0f → diagonal %.2f in (Q20: 3.5 in, ~294 ppi)", dm.xdpi, dm.ydpi, inch));
        if (d != null) {
            b.append("\nrotation ").append(d.getRotation() * 90).append("° · wide colour ").append(Ui.yes(d.isWideColorGamut()))
                    .append(" · HDR types ").append(d.getHdrCapabilities() != null ? d.getHdrCapabilities().getSupportedHdrTypes().length : 0);
        }
        return b.toString();
    }

    private int systemBrightness() {
        try {
            return Settings.System.getInt(act.getContentResolver(), Settings.System.SCREEN_BRIGHTNESS);
        } catch (Settings.SettingNotFoundException | RuntimeException e) {
            return -1;
        }
    }

    private void setBrightness(float v) {
        WindowManager.LayoutParams lp = act.getWindow().getAttributes();
        lp.screenBrightness = v;
        act.getWindow().setAttributes(lp);
        act.handler.postDelayed(this::showBrightness, 300);
        showBrightness();
    }

    private void showBrightness() {
        if (briText == null) return;
        float w = act.getWindow().getAttributes().screenBrightness;
        int mode = -1;
        try {
            mode = Settings.System.getInt(act.getContentResolver(), Settings.System.SCREEN_BRIGHTNESS_MODE);
        } catch (Settings.SettingNotFoundException | RuntimeException ignored) {
            // shown as unknown
        }
        String kb = Ui.read("/sys/class/leds/lcd-backlight/brightness");
        String km = Ui.read("/sys/class/leds/lcd-backlight/max_brightness");
        briText.setText((w < 0 ? "window: follows system" : Ui.f("window: %.0f %%", w * 100))
                + Ui.f("\nsystem setting %d/255 · auto %s", systemBrightness(), mode == 1 ? "on" : mode == 0 ? "off" : "?")
                + "\nkernel lcd-backlight " + (kb != null ? kb + (km != null ? "/" + km : "") : "not readable"));
    }

    private void showPattern(int mode) {
        pattern = new PatternView(act, mode, act.getDisplay() != null ? act.getDisplay().getRefreshRate() : 60f);
        act.showOverlay(pattern);
    }

    private void closePattern() {
        pattern = null;
        act.hideOverlay();
        if (first != null) first.requestFocus();
    }

    @Override
    boolean onBack() {
        if (pattern == null) return false;
        closePattern();
        return true;
    }

    @Override
    boolean preKey(KeyEvent e) {
        int k = e.getKeyCode();
        if (pattern == null) {
            int d = digit(e);
            if (d >= 1 && d <= 4) {
                showPattern(d - 1);
                return true;
            }
            return false;
        }
        if (k == KeyEvent.KEYCODE_BACK) return false;
        if (down(e)) {
            if (k == KeyEvent.KEYCODE_DPAD_LEFT || k == KeyEvent.KEYCODE_DPAD_UP) pattern.next(-1);
            else if (k == KeyEvent.KEYCODE_R) pattern.resetStats();
            else if (k == KeyEvent.KEYCODE_SPACE || k == KeyEvent.KEYCODE_ENTER || k == KeyEvent.KEYCODE_DPAD_CENTER
                    || k == KeyEvent.KEYCODE_DPAD_RIGHT || k == KeyEvent.KEYCODE_DPAD_DOWN) pattern.next(1);
        }
        // Consume everything but Back while a pattern is up (volume keys still work).
        return k != KeyEvent.KEYCODE_VOLUME_UP && k != KeyEvent.KEYCODE_VOLUME_DOWN;
    }

    @Override
    void onHide() {
        pattern = null;
        WindowManager.LayoutParams lp = act.getWindow().getAttributes();
        lp.screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE;
        act.getWindow().setAttributes(lp);
    }

    /** Full-screen test pattern. MOTION measures frame gaps with Choreographer (vsync time of each frame). */
    static final class PatternView extends View implements Choreographer.FrameCallback {
        private static final int[] SOLID = {0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFFFFFFF, 0xFF000000, 0xFF808080};
        private static final String[] SOLID_NAMES = {"Red", "Green", "Blue", "White", "Black", "Grey 50 %"};
        private static final String[] GRAD_NAMES = {"Grey ramp", "RGB + white ramps", "32 grey steps"};
        private static final String[] GRID_NAMES = {"Grid, border, circle", "1-pixel lines"};

        private final int mode;
        private final float refresh;
        private int page;
        private long labelUntil;
        private final Paint p = new Paint();
        private final Paint t = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF r = new RectF();

        private boolean running;
        private long lastNs;
        private long winStartNs;
        private int winFrames;
        private double fps = -1;
        private long frames;
        private double lastMs = -1;
        private double maxMs;
        private int late;
        private final int[] buckets = new int[5];
        private float stepX;

        PatternView(Context c, int mode, float refresh) {
            super(c);
            this.mode = mode;
            this.refresh = refresh > 1 ? refresh : 60f;
            t.setTypeface(Typeface.MONOSPACE);
            setDefaultFocusHighlightEnabled(false); // the grey focus veil would tint the colours
            labelUntil = SystemClock.uptimeMillis() + 1800;
            postInvalidateDelayed(1900);
        }

        private int pages() {
            switch (mode) {
                case 0: return SOLID.length;
                case 1: return GRAD_NAMES.length;
                case 2: return GRID_NAMES.length;
                default: return 1;
            }
        }

        void next(int d) {
            page = (page + d + pages()) % pages();
            labelUntil = SystemClock.uptimeMillis() + 1500;
            invalidate();
            postInvalidateDelayed(1600);
        }

        void resetStats() {
            frames = 0;
            late = 0;
            maxMs = 0;
            lastMs = -1;
            fps = -1;
            lastNs = 0;
            java.util.Arrays.fill(buckets, 0);
        }

        @Override
        protected void onAttachedToWindow() {
            super.onAttachedToWindow();
            if (mode == 3) {
                running = true;
                Choreographer.getInstance().postFrameCallback(this);
            }
        }

        @Override
        protected void onDetachedFromWindow() {
            running = false;
            Choreographer.getInstance().removeFrameCallback(this);
            super.onDetachedFromWindow();
        }

        @Override
        public void doFrame(long ns) {
            if (!running) return;
            double period = 1000.0 / refresh;
            if (lastNs != 0) {
                double ms = (ns - lastNs) / 1e6;
                lastMs = ms;
                frames++;
                maxMs = Math.max(maxMs, ms);
                if (ms > period * 1.5) late++;
                int b = ms < period * 1.2 ? 0 : ms < period * 2.2 ? 1 : ms < period * 3.2 ? 2 : ms < 100 ? 3 : 4;
                buckets[b]++;
            } else {
                winStartNs = ns;
                winFrames = 0;
            }
            lastNs = ns;
            winFrames++;
            if (ns - winStartNs >= 1_000_000_000L) {
                fps = (winFrames - 1) * 1e9 / (ns - winStartNs);
                winStartNs = ns;
                winFrames = 1;
            }
            stepX += Ui.dp(6);
            invalidate();
            Choreographer.getInstance().postFrameCallback(this);
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            if (e.getActionMasked() == MotionEvent.ACTION_UP && mode != 3) next(1);
            return true;
        }

        @Override
        protected void onDraw(Canvas c) {
            float w = getWidth();
            float h = getHeight();
            String label;
            switch (mode) {
                case 0:
                    c.drawColor(SOLID[page]);
                    label = SOLID_NAMES[page];
                    break;
                case 1:
                    drawGradient(c, w, h);
                    label = GRAD_NAMES[page];
                    break;
                case 2:
                    drawGrid(c, w, h);
                    label = GRID_NAMES[page];
                    break;
                default:
                    drawMotion(c, w, h);
                    label = null;
            }
            if (label != null && SystemClock.uptimeMillis() < labelUntil) {
                t.setTextSize(Ui.sp(13));
                t.setTextAlign(Paint.Align.CENTER);
                String s = label + Ui.f("  %d/%d · Space: next · Back: leave", page + 1, pages());
                float tw = t.measureText(s);
                p.setShader(null);
                p.setColor(0xC0000000);
                r.set(w / 2 - tw / 2 - Ui.dp(8), h - Ui.dp(52), w / 2 + tw / 2 + Ui.dp(8), h - Ui.dp(22));
                c.drawRect(r, p);
                t.setColor(0xFFFFFFFF);
                c.drawText(s, w / 2, h - Ui.dp(32), t);
                t.setTextAlign(Paint.Align.LEFT);
            }
        }

        private void drawGradient(Canvas c, float w, float h) {
            p.setStyle(Paint.Style.FILL);
            if (page == 0) {
                p.setShader(new LinearGradient(0, 0, w, 0, 0xFF000000, 0xFFFFFFFF, Shader.TileMode.CLAMP));
                c.drawRect(0, 0, w, h, p);
            } else if (page == 1) {
                int[] ends = {0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFFFFFFF};
                for (int i = 0; i < 4; i++) {
                    p.setShader(new LinearGradient(0, 0, w, 0, 0xFF000000, ends[i], Shader.TileMode.CLAMP));
                    c.drawRect(0, h * i / 4, w, h * (i + 1) / 4, p);
                }
            } else {
                p.setShader(null);
                for (int i = 0; i < 32; i++) {
                    int g = Math.round(i * 255f / 31f);
                    p.setColor(0xFF000000 | g << 16 | g << 8 | g);
                    c.drawRect(w * i / 32, 0, w * (i + 1) / 32, h, p);
                }
            }
            p.setShader(null);
        }

        private void drawGrid(Canvas c, float w, float h) {
            c.drawColor(0xFF000000);
            p.setShader(null);
            p.setAntiAlias(false);
            p.setStrokeWidth(0);
            if (page == 0) {
                p.setColor(0xFF607D8B);
                for (int x = 40; x < w; x += 40) c.drawLine(x, 0, x, h, p);
                for (int y = 40; y < h; y += 40) c.drawLine(0, y, w, y, p);
                p.setColor(0xFFFF0000);
                p.setStyle(Paint.Style.STROKE);
                c.drawRect(0.5f, 0.5f, w - 0.5f, h - 0.5f, p);
                p.setAntiAlias(true);
                p.setColor(0xFFFFFFFF);
                p.setStrokeWidth(Ui.dp(2));
                c.drawCircle(w / 2, h / 2, Math.min(w, h) * 0.45f, p);
                c.drawLine(w / 2 - Ui.dp(20), h / 2, w / 2 + Ui.dp(20), h / 2, p);
                c.drawLine(w / 2, h / 2 - Ui.dp(20), w / 2, h / 2 + Ui.dp(20), p);
                p.setStyle(Paint.Style.FILL);
                t.setColor(0xFFB0BEC5);
                t.setTextSize(Ui.sp(13));
                t.setTextAlign(Paint.Align.CENTER);
                c.drawText("red border = outermost pixels · circle must look round", w / 2, h / 2 + Ui.dp(48), t);
                t.setTextAlign(Paint.Align.LEFT);
            } else {
                p.setColor(0xFFFFFFFF);
                for (int x = 0; x < w / 2; x += 2) c.drawLine(x + 0.5f, 0, x + 0.5f, h, p);
                for (int y = 0; y < h; y += 2) c.drawLine(w / 2, y + 0.5f, w, y + 0.5f, p);
                t.setColor(0xFFFF5252);
                t.setTextSize(Ui.sp(13));
                t.setTextAlign(Paint.Align.CENTER);
                c.drawText("even grey, no beating pattern = no scaling", w / 2, Ui.dp(40), t);
                t.setTextAlign(Paint.Align.LEFT);
            }
            p.setAntiAlias(true);
        }

        private void drawMotion(Canvas c, float w, float h) {
            c.drawColor(0xFF000000);
            p.setShader(null);
            p.setStyle(Paint.Style.FILL);
            float bar = Ui.dp(16);
            double sec = SystemClock.uptimeMillis() / 1000.0;
            float x1 = (float) ((sec * w / 2) % (w + bar)) - bar;
            p.setColor(0xFFFFFFFF);
            c.drawRect(x1, h * 0.04f, x1 + bar, h * 0.24f, p);
            float x2 = (stepX % (w + bar)) - bar;
            p.setColor(0xFF66BB6A);
            c.drawRect(x2, h * 0.28f, x2 + bar * 2, h * 0.44f, p);
            t.setTextSize(Ui.sp(12));
            t.setColor(0xFF90A4AE);
            c.drawText("white: moves by clock time, should glide evenly", Ui.dp(6), h * 0.48f, t);
            c.drawText("green: 6 dp per frame, slows down when frames drop", Ui.dp(6), h * 0.48f + Ui.sp(15), t);
            float y = h * 0.48f + Ui.sp(40);
            float lh = Ui.sp(19);
            t.setTextSize(Ui.sp(15));
            t.setColor(0xFFFFFFFF);
            c.drawText(Ui.f("FPS %s (display %.1f Hz) · frames %d", fps < 0 ? "—" : Ui.f("%.1f", fps), refresh, frames), Ui.dp(8), y, t);
            c.drawText(Ui.f("last %s ms · max %.1f ms · late frames %d", lastMs < 0 ? "—" : Ui.f("%.1f", lastMs), maxMs, late), Ui.dp(8), y + lh, t);
            double period = 1000.0 / refresh;
            String[] names = {
                Ui.f("< %.0f ms", period * 1.2), Ui.f("%.0f–%.0f", period * 1.2, period * 2.2), Ui.f("%.0f–%.0f", period * 2.2, period * 3.2),
                Ui.f("%.0f–100", period * 3.2), "≥ 100 ms",
            };
            long total = 0;
            for (int b : buckets) total += b;
            float by = y + lh * 1.6f;
            float bh = lh * 1.1f;
            float lx = Ui.dp(8);
            float bx = Ui.dp(110);
            float bw = w - bx - Ui.dp(110);
            t.setTextSize(Ui.sp(13));
            for (int i = 0; i < 5; i++) {
                float yy = by + i * bh;
                t.setColor(0xFFB0BEC5);
                c.drawText(names[i], lx, yy + bh * 0.7f, t);
                p.setColor(0xFF263238);
                c.drawRect(bx, yy + bh * 0.15f, bx + bw, yy + bh * 0.85f, p);
                float frac = total > 0 ? buckets[i] / (float) total : 0;
                p.setColor(i == 0 ? 0xFF66BB6A : i == 1 ? 0xFFFFB300 : 0xFFEF5350);
                c.drawRect(bx, yy + bh * 0.15f, bx + bw * frac, yy + bh * 0.85f, p);
                t.setColor(0xFFFFFFFF);
                c.drawText(Ui.f("%d (%.0f %%)", buckets[i], frac * 100), bx + bw + Ui.dp(6), yy + bh * 0.7f, t);
            }
            t.setColor(0xFF90A4AE);
            c.drawText("R: reset · Back: leave", Ui.dp(8), h - Ui.dp(10), t);
        }
    }
}
