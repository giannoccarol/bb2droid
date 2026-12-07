// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.util.SparseArray;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

/**
 * Full-screen multi-touch paint. One colour per finger, a ring under each finger drawn on the same frame,
 * eight edge zones that turn green when touched, and the touch report rate and input-to-app delay.
 * Coordinates are drawn on screen only.
 */
final class TouchScreen extends Screen {
    private TouchView view;

    TouchScreen(MainActivity a) {
        super(a);
    }

    @Override
    String title() {
        return "Touch";
    }

    @Override
    boolean fullscreen() {
        return true;
    }

    @Override
    View build() {
        view = new TouchView(act);
        view.setKeepScreenOn(true);
        return view;
    }

    @Override
    boolean preKey(KeyEvent e) {
        int k = e.getKeyCode();
        if (k == KeyEvent.KEYCODE_C || k == KeyEvent.KEYCODE_SPACE || k == KeyEvent.KEYCODE_ENTER || k == KeyEvent.KEYCODE_DPAD_CENTER) {
            if (down(e)) view.clear();
            return true;
        }
        return false;
    }

    static final class TouchView extends View {
        private static final int[] COLORS = {
            0xFFEF5350, 0xFF66BB6A, 0xFF42A5F5, 0xFFFFCA28, 0xFFBA68C8, 0xFF4DD0E1, 0xFFFF8A65, 0xFFD4E157, 0xFFF06292, 0xFFFFFFFF,
        };
        private static final int MAXP = 10;

        // Finished ink lives in a bitmap, so a frame costs the same however much has been drawn (matters with software rendering).
        private Bitmap ink;
        private Canvas inkCanvas;
        private final SparseArray<float[]> last = new SparseArray<>();
        private int n;
        private final int[] pid = new int[MAXP];
        private final float[] px = new float[MAXP];
        private final float[] py = new float[MAXP];
        private final float[] pp = new float[MAXP];
        private final float[] ps = new float[MAXP];
        private int maxPointers;
        private final boolean[] edge = new boolean[8];
        private long latency = -1;
        private double latAvg = -1;
        private int samples;
        private long winStart;
        private int rate;
        private boolean chipDown;

        private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF chip = new RectF();
        private final RectF tmp = new RectF();

        TouchView(Context c) {
            super(c);
            stroke.setStyle(Paint.Style.STROKE);
            stroke.setStrokeCap(Paint.Cap.ROUND);
            stroke.setStrokeJoin(Paint.Join.ROUND);
            text.setTypeface(Typeface.MONOSPACE);
        }

        void clear() {
            if (ink != null) ink.eraseColor(0);
            last.clear();
            java.util.Arrays.fill(edge, false);
            maxPointers = 0;
            invalidate();
        }

        @Override
        protected void onSizeChanged(int w, int h, int ow, int oh) {
            if (w > 0 && h > 0) {
                // The size changes when the system bars hide or come back for a moment; keep what was drawn.
                Bitmap old = ink;
                ink = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
                inkCanvas = new Canvas(ink);
                if (old != null) inkCanvas.drawBitmap(old, 0, 0, null); // the old one is left to the GC (the renderer may still hold it)
            }
            chip.set(w / 2f - Ui.dp(56), h - Ui.dp(84), w / 2f + Ui.dp(56), h - Ui.dp(48));
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            int a = e.getActionMasked();
            long now = SystemClock.uptimeMillis();
            latency = now - e.getEventTime();
            latAvg = latAvg < 0 ? latency : latAvg * 0.9 + latency * 0.1;
            switch (a) {
                case MotionEvent.ACTION_DOWN:
                    chipDown = chip.contains(e.getX(), e.getY());
                    samples = 0;
                    winStart = now;
                    begin(e, 0);
                    break;
                case MotionEvent.ACTION_POINTER_DOWN:
                    chipDown = false;
                    begin(e, e.getActionIndex());
                    break;
                case MotionEvent.ACTION_MOVE: {
                    int hs = e.getHistorySize();
                    for (int i = 0; i < e.getPointerCount(); i++) {
                        int id = e.getPointerId(i);
                        float[] l = last.get(id);
                        if (l == null) continue;
                        stroke.setColor(COLORS[id % COLORS.length]);
                        for (int k = 0; k < hs; k++) segment(l, e.getHistoricalX(i, k), e.getHistoricalY(i, k));
                        segment(l, e.getX(i), e.getY(i));
                    }
                    samples += hs + 1;
                    break;
                }
                case MotionEvent.ACTION_POINTER_UP:
                    last.remove(e.getPointerId(e.getActionIndex()));
                    break;
                case MotionEvent.ACTION_UP:
                    last.clear();
                    if (chipDown && chip.contains(e.getX(), e.getY())) {
                        clear();
                        chipDown = false;
                        n = 0;
                        return true;
                    }
                    chipDown = false;
                    break;
                case MotionEvent.ACTION_CANCEL:
                    last.clear();
                    chipDown = false;
                    break;
                default:
                    break;
            }
            // Report rate over the current stroke, refreshed at least every 250 ms; the window restarts every second.
            if (now - winStart >= 250) rate = (int) (samples * 1000L / (now - winStart));
            if (now - winStart >= 1000) {
                samples = 0;
                winStart = now;
            }
            boolean lifting = a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL;
            n = 0;
            for (int i = 0; i < e.getPointerCount() && n < MAXP; i++) {
                if (lifting || (a == MotionEvent.ACTION_POINTER_UP && i == e.getActionIndex())) continue;
                pid[n] = e.getPointerId(i);
                px[n] = e.getX(i);
                py[n] = e.getY(i);
                pp[n] = e.getPressure(i);
                ps[n] = e.getTouchMajor(i);
                hitEdges(px[n], py[n]);
                n++;
            }
            maxPointers = Math.max(maxPointers, e.getPointerCount());
            invalidate();
            return true;
        }

        private void begin(MotionEvent e, int i) {
            int id = e.getPointerId(i);
            float[] l = {e.getX(i), e.getY(i)};
            last.put(id, l);
            stroke.setColor(COLORS[id % COLORS.length]);
            stroke.setStrokeWidth(Ui.dp(3));
            if (inkCanvas != null) inkCanvas.drawPoint(l[0], l[1], stroke);
        }

        private void segment(float[] l, float x, float y) {
            stroke.setStrokeWidth(Ui.dp(3));
            if (inkCanvas != null) inkCanvas.drawLine(l[0], l[1], x, y, stroke);
            l[0] = x;
            l[1] = y;
        }

        /** Edge zones: corners need both edges within 24 dp, sides need the edge within 16 dp in the middle third. */
        private void hitEdges(float x, float y) {
            float w = getWidth();
            float h = getHeight();
            float c = Ui.dp(24);
            float s = Ui.dp(16);
            if (x <= c && y <= c) edge[0] = true;
            if (y <= s && Math.abs(x - w / 2) < w / 6) edge[1] = true;
            if (x >= w - c && y <= c) edge[2] = true;
            if (x >= w - s && Math.abs(y - h / 2) < h / 6) edge[3] = true;
            if (x >= w - c && y >= h - c) edge[4] = true;
            if (y >= h - s && Math.abs(x - w / 2) < w / 6) edge[5] = true;
            if (x <= c && y >= h - c) edge[6] = true;
            if (x <= s && Math.abs(y - h / 2) < h / 6) edge[7] = true;
        }

        private void zone(Canvas c, int i, float l, float t, float r, float b) {
            fill.setColor(edge[i] ? 0xFF2E7D32 : 0xFF5D1F1F);
            tmp.set(l, t, r, b);
            c.drawRect(tmp, fill);
        }

        @Override
        protected void onDraw(Canvas c) {
            float w = getWidth();
            float h = getHeight();
            c.drawColor(0xFF000000);
            stroke.setStrokeWidth(1);
            stroke.setColor(0xFF161B20);
            for (float x = 60; x < w; x += 60) c.drawLine(x, 0, x, h, stroke);
            for (float y = 60; y < h; y += 60) c.drawLine(0, y, w, y, stroke);
            float cz = Ui.dp(24);
            float sz = Ui.dp(16);
            zone(c, 0, 0, 0, cz, cz);
            zone(c, 1, w / 2 - w / 6, 0, w / 2 + w / 6, sz);
            zone(c, 2, w - cz, 0, w, cz);
            zone(c, 3, w - sz, h / 2 - h / 6, w, h / 2 + h / 6);
            zone(c, 4, w - cz, h - cz, w, h);
            zone(c, 5, w / 2 - w / 6, h - sz, w / 2 + w / 6, h);
            zone(c, 6, 0, h - cz, cz, h);
            zone(c, 7, 0, h / 2 - h / 6, sz, h / 2 + h / 6);
            if (ink != null) c.drawBitmap(ink, 0, 0, null);
            fill.setColor(0xFF263238);
            c.drawRoundRect(chip, Ui.dp(8), Ui.dp(8), fill);
            text.setTextAlign(Paint.Align.CENTER);
            text.setTextSize(Ui.sp(15));
            text.setColor(Ui.TEXT);
            c.drawText("CLEAR", chip.centerX(), chip.centerY() + Ui.sp(5), text);
            text.setTextAlign(Paint.Align.LEFT);
            for (int i = 0; i < n; i++) {
                int col = COLORS[pid[i] % COLORS.length];
                stroke.setStrokeWidth(1);
                stroke.setColor(0x80FFFFFF);
                c.drawLine(0, py[i], w, py[i], stroke);
                c.drawLine(px[i], 0, px[i], h, stroke);
                fill.setColor((col & 0x00FFFFFF) | 0x60000000);
                c.drawCircle(px[i], py[i], Ui.dp(30), fill);
                stroke.setStrokeWidth(Ui.dp(2));
                stroke.setColor(col);
                c.drawCircle(px[i], py[i], Ui.dp(30), stroke);
            }
            int edges = 0;
            for (boolean b : edge) if (b) edges++;
            float x0 = Ui.dp(34);
            float y0 = Ui.dp(34);
            float lh = Ui.sp(17);
            text.setTextSize(Ui.sp(13));
            fill.setColor(0xB0000000);
            tmp.set(x0 - Ui.dp(4), y0 - lh, x0 + Ui.dp(330), y0 + lh * (3 + n) - lh * 0.4f);
            c.drawRect(tmp, fill);
            text.setColor(Ui.ACCENT);
            c.drawText("Touch · C or CLEAR: clear · Back: leave", x0, y0, text);
            text.setColor(Ui.TEXT);
            c.drawText(Ui.f("fingers %d (max %d) · edges %d/8", n, maxPointers, edges), x0, y0 + lh, text);
            c.drawText(Ui.f("reports %d/s · input→app %s", rate, latency < 0 ? "—" : Ui.f("%d ms (avg %.0f)", latency, latAvg)), x0, y0 + 2 * lh, text);
            for (int i = 0; i < n; i++) {
                text.setColor(COLORS[pid[i] % COLORS.length]);
                c.drawText(Ui.f("P%d x %4.0f y %4.0f p %.2f size %.0f", pid[i], px[i], py[i], pp[i], ps[i]), x0, y0 + (3 + i) * lh, text);
            }
        }
    }
}
