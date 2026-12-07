// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.view.Display;
import android.view.View;

/** Live drawing for one sensor: numbers, bars and a picture that fits its type. */
final class SensorView extends View {
    private static final int HN = 240;
    private static final int TYPE_ORIENTATION_LEGACY = 3; // Sensor.TYPE_ORIENTATION, deprecated
    private static final String[] XYZ = {"X", "Y", "Z"};
    private static final String[] QUAT = {"x", "y", "z", "w"};
    private static final String[] EULER = {"azim", "pitch", "roll"};
    private static final String[] COMPASS = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};

    private final Sensor sensor;
    private final int type;
    private float[] v = new float[0];
    private final float[][] hist = new float[3][HN];
    private int hPos;
    private int hCount;
    private int channels;
    private float[] grav;
    private int accuracy = -9;
    private String note;
    private boolean has;
    private float minSeen = Float.MAX_VALUE;
    private float maxSeen = -Float.MAX_VALUE;
    private int changes;
    private int lastNear = -1;

    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final RectF rect = new RectF();
    private final float[] rot = new float[9];
    private final float[] ori = new float[3];
    private final float[] mag = new float[3];
    private final float ts;
    private final float small;
    private final float pad;

    SensorView(Context c, Sensor s) {
        super(c);
        sensor = s;
        type = s.getType();
        line.setStyle(Paint.Style.STROKE);
        text.setTypeface(Typeface.MONOSPACE);
        ts = Ui.sp(16);
        small = Ui.sp(13);
        pad = Ui.dp(8);
    }

    void note(String s) {
        note = s;
        invalidate();
    }

    void accuracy(int a) {
        accuracy = a;
        invalidate();
    }

    void gravity(float[] g) {
        if (g.length >= 3) grav = new float[] {g[0], g[1], g[2]};
    }

    void push(float[] values, int acc) {
        if (v.length != values.length) v = new float[values.length];
        System.arraycopy(values, 0, v, 0, values.length);
        has = true;
        accuracy = acc;
        channels = Math.min(3, v.length);
        for (int i = 0; i < channels; i++) hist[i][hPos] = v[i];
        hPos = (hPos + 1) % HN;
        if (hCount < HN) hCount++;
        if (v.length > 0) {
            minSeen = Math.min(minSeen, v[0]);
            maxSeen = Math.max(maxSeen, v[0]);
        }
        if (type == Sensor.TYPE_PROXIMITY && v.length > 0) {
            int n = near(v[0]) ? 1 : 0;
            if (lastNear >= 0 && n != lastNear) changes++;
            lastNear = n;
        }
        postInvalidateOnAnimation();
    }

    private boolean near(float d) {
        float max = sensor.getMaximumRange();
        return max > 0 ? d < max : d < 1f;
    }

    @Override
    protected void onDraw(Canvas c) {
        float w = getWidth();
        float h = getHeight();
        text.setTextAlign(Paint.Align.LEFT);
        if (!has) {
            text.setTextAlign(Paint.Align.CENTER);
            text.setTextSize(ts);
            text.setColor(Ui.DIM);
            c.drawText(note != null ? note : "Waiting for the first event…", w / 2, h / 2, text);
            text.setTextAlign(Paint.Align.LEFT);
            return;
        }
        switch (type) {
            case Sensor.TYPE_ACCELEROMETER:
            case Sensor.TYPE_GRAVITY:
                if (v.length >= 3) drawAccel(c, w, h); else drawGeneric(c, w, h);
                break;
            case Sensor.TYPE_GYROSCOPE:
            case Sensor.TYPE_GYROSCOPE_UNCALIBRATED:
                if (v.length >= 3) drawGyro(c, w, h); else drawGeneric(c, w, h);
                break;
            case Sensor.TYPE_MAGNETIC_FIELD:
            case Sensor.TYPE_MAGNETIC_FIELD_UNCALIBRATED:
                if (v.length >= 3) drawMag(c, w, h); else drawGeneric(c, w, h);
                break;
            case Sensor.TYPE_LIGHT:
                drawLight(c, w, h);
                break;
            case Sensor.TYPE_PROXIMITY:
                drawProx(c, w, h);
                break;
            case Sensor.TYPE_ROTATION_VECTOR:
            case Sensor.TYPE_GAME_ROTATION_VECTOR:
            case Sensor.TYPE_GEOMAGNETIC_ROTATION_VECTOR:
                if (v.length >= 3) drawRotation(c, w, h); else drawGeneric(c, w, h);
                break;
            default:
                drawGeneric(c, w, h);
        }
        if (note != null) {
            text.setTextSize(small);
            text.setColor(Ui.WARN);
            c.drawText(note, pad, h - pad, text);
        }
    }

    // ----- per type -----------------------------------------------------------------------------

    private void drawAccel(Canvas c, float w, float h) {
        float ax = v[0];
        float ay = v[1];
        float az = v[2];
        float g = (float) Math.sqrt(ax * ax + ay * ay + az * az);
        float y = rows(c, pad, w, XYZ, 3, 2 * SensorManager.GRAVITY_EARTH, "m/s²", "%+7.2f");
        text.setTextSize(ts);
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("|a| %.2f m/s² = %.3f g", g, g / SensorManager.GRAVITY_EARTH), pad, y + ts, text);
        y += ts * 1.6f;
        float size = Math.min(h - y - pad, w * 0.5f);
        if (size < Ui.dp(60)) return;
        float nx = g > 0.5f ? ax / g : 0;
        float ny = g > 0.5f ? ay / g : 0;
        level(c, pad + size / 2, y + size / 2, size / 2 - pad, nx, ny);
        float tx = pad * 2 + size;
        float lh = small * 1.5f;
        float ty = y + small;
        text.setTextSize(small);
        text.setColor(Ui.WARN);
        c.drawText(pose(ax, ay, az, g), tx, ty, text);
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("left/right %+4.0f°", deg(Math.asin(Ui.clamp(nx, -1, 1)))), tx, ty + lh, text);
        c.drawText(Ui.f("top/bottom %+4.0f°", deg(Math.asin(Ui.clamp(ny, -1, 1)))), tx, ty + 2 * lh, text);
        Display d = getDisplay();
        if (d != null) c.drawText("screen rotation " + d.getRotation() * 90 + "°", tx, ty + 3 * lh, text);
        text.setColor(Ui.DIM);
        c.drawText("bubble = higher side", tx, ty + 4.5f * lh, text);
        c.drawText("arrow = down", tx, ty + 5.5f * lh, text);
        c.drawText("flat, face up: Z ≈ +9.8", tx, ty + 6.5f * lh, text);
    }

    private static String pose(float ax, float ay, float az, float g) {
        if (g < 2f) return "free fall?";
        if (Math.abs(az) > 0.8f * g) return az > 0 ? "flat, screen up" : "flat, screen down";
        double a = Math.toDegrees(Math.atan2(ax, ay));
        if (a > -45 && a <= 45) return "upright (portrait)";
        if (a > 45 && a <= 135) return "left edge down";
        if (a < -45 && a >= -135) return "right edge down";
        return "upside down";
    }

    private void drawGyro(Canvas c, float w, float h) {
        float y = rows(c, pad, w, XYZ, 3, 4f, "rad/s", "%+7.3f");
        text.setTextSize(small);
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("°/s  X %+6.1f  Y %+6.1f  Z %+6.1f", deg(v[0]), deg(v[1]), deg(v[2])), pad, y + small, text);
        y += small * 1.5f;
        int k = 0;
        for (int i = 1; i < 3; i++) if (Math.abs(v[i]) > Math.abs(v[k])) k = i;
        text.setColor(Ui.WARN);
        c.drawText(Math.abs(v[k]) > 0.3f ? "turning about " + XYZ[k] + (v[k] > 0 ? " (+)" : " (−)")
                : "at rest: what is left is the offset", pad, y + small, text);
        y += small * 1.5f;
        if (v.length >= 6) {
            text.setColor(Ui.DIM);
            c.drawText(Ui.f("drift estimate %+.3f %+.3f %+.3f rad/s", v[3], v[4], v[5]), pad, y + small, text);
            y += small * 1.5f;
        }
        float gh = h - y - pad - small * 1.6f;
        if (gh > Ui.dp(40)) graph(c, pad, y, w - 2 * pad, gh, 0.5f);
        text.setColor(Ui.DIM);
        c.drawText("X: top edge up/down · Y: side up/down · Z: spin flat", pad, h - pad, text);
    }

    private void drawMag(Canvas c, float w, float h) {
        boolean uncal = v.length >= 6;
        mag[0] = v[0] - (uncal ? v[3] : 0);
        mag[1] = v[1] - (uncal ? v[4] : 0);
        mag[2] = v[2] - (uncal ? v[5] : 0);
        float y = rows(c, pad, w, XYZ, 3, 100f, "µT", "%+7.1f");
        float b = (float) Math.sqrt(mag[0] * mag[0] + mag[1] * mag[1] + mag[2] * mag[2]);
        boolean earth = b >= 20 && b <= 70;
        text.setTextSize(small);
        text.setColor(earth ? Ui.GOOD : Ui.WARN);
        c.drawText(Ui.f("|B| %.1f µT · %s", b, b < 20 ? "weak (Earth: 25–65)" : earth ? "Earth-like" : "strong: magnet or metal near"),
                pad, y + small, text);
        y += small * 1.5f;
        if (uncal) {
            text.setColor(Ui.DIM);
            c.drawText(Ui.f("bias %+.1f %+.1f %+.1f µT", v[3], v[4], v[5]), pad, y + small, text);
            y += small * 1.5f;
        }
        text.setColor(accuracy >= SensorManager.SENSOR_STATUS_ACCURACY_MEDIUM ? Ui.GOOD : Ui.WARN);
        c.drawText("accuracy " + SensorsScreen.accName(accuracy)
                + (accuracy < SensorManager.SENSOR_STATUS_ACCURACY_MEDIUM ? " · move the phone in a figure 8" : ""), pad, y + small, text);
        y += small * 1.6f;
        boolean tilt = grav != null && SensorManager.getRotationMatrix(rot, null, grav, mag);
        float az;
        if (tilt) {
            SensorManager.getOrientation(rot, ori);
            az = deg(ori[0]);
        } else {
            az = deg(Math.atan2(-mag[0], mag[1]));
        }
        az = (az + 360f) % 360f;
        float size = Math.min(h - y - pad, w * 0.5f);
        if (size < Ui.dp(60)) return;
        compass(c, pad + size / 2, y + size / 2, size / 2 - pad, az);
        float tx = pad * 2 + size;
        text.setTextSize(Ui.sp(30));
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("%3.0f° %s", az, COMPASS[(int) ((az + 22.5f) / 45f) % 8]), tx, y + Ui.sp(34), text);
        text.setTextSize(small);
        text.setColor(Ui.DIM);
        c.drawText("magnetic heading", tx, y + Ui.sp(56), text);
        c.drawText(tilt ? "tilt-compensated" : "hold the phone flat", tx, y + Ui.sp(74), text);
        c.drawText("yellow mark = top", tx, y + Ui.sp(92), text);
    }

    private void drawLight(Canvas c, float w, float h) {
        float lux = v.length > 0 ? v[0] : 0;
        text.setTextAlign(Paint.Align.CENTER);
        text.setTextSize(Ui.sp(56));
        text.setColor(Ui.TEXT);
        float y = h * 0.30f;
        c.drawText((lux < 10 ? Ui.f("%.1f", lux) : Ui.f("%.0f", lux)) + " lx", w / 2, y, text);
        float bx = pad * 2;
        float bw = w - pad * 4;
        float by = y + Ui.dp(18);
        float bh = Ui.dp(26);
        fill.setColor(Ui.TRACK);
        c.drawRect(bx, by, bx + bw, by + bh, fill);
        float frac = Ui.clamp((float) (Math.log10(Math.max(lux, 0.1f)) + 1) / 6f, 0, 1);
        fill.setColor(Ui.WARN);
        c.drawRect(bx, by, bx + bw * frac, by + bh, fill);
        text.setTextSize(small);
        text.setColor(Ui.DIM);
        String[] marks = {"0.1", "1", "10", "100", "1k", "10k", "100k"};
        for (int i = 0; i < marks.length; i++) c.drawText(marks[i], bx + bw * i / 6f, by + bh + small * 1.3f, text);
        float ly = by + bh + small * 3.5f;
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("min %.1f · max %.1f lx", minSeen, maxSeen), w / 2, ly, text);
        text.setColor(Ui.DIM);
        c.drawText("Cover the sensor above the screen: the number drops.", w / 2, ly + small * 1.8f, text);
        c.drawText("Shine a light on it: the number rises.", w / 2, ly + small * 3.3f, text);
        text.setTextAlign(Paint.Align.LEFT);
    }

    private void drawProx(Canvas c, float w, float h) {
        float d = v.length > 0 ? v[0] : 0;
        boolean n = near(d);
        rect.set(pad * 2, pad * 2, w - pad * 2, h * 0.6f);
        fill.setColor(n ? 0xFFB71C1C : 0xFF1B5E20);
        c.drawRoundRect(rect, Ui.dp(16), Ui.dp(16), fill);
        text.setTextAlign(Paint.Align.CENTER);
        text.setTextSize(Ui.sp(64));
        text.setColor(Ui.TEXT);
        c.drawText(n ? "NEAR" : "FAR", rect.centerX(), rect.centerY() + Ui.sp(22), text);
        text.setTextSize(ts);
        c.drawText(Ui.f("distance %.1f cm · max %.1f cm", d, sensor.getMaximumRange()), w / 2, rect.bottom + ts * 1.7f, text);
        c.drawText(Ui.f("NEAR/FAR changes: %d", changes), w / 2, rect.bottom + ts * 3.1f, text);
        text.setTextSize(small);
        text.setColor(Ui.DIM);
        c.drawText("Cover the top of the phone: NEAR. Uncover: FAR.", w / 2, rect.bottom + ts * 4.5f, text);
        text.setTextAlign(Paint.Align.LEFT);
    }

    private void drawRotation(Canvas c, float w, float h) {
        int n = Math.min(v.length, 4);
        float y = rows(c, pad, w, QUAT, n, 1f, "", "%+7.4f");
        SensorManager.getRotationMatrixFromVector(rot, v);
        SensorManager.getOrientation(rot, ori);
        float az = (deg(ori[0]) + 360f) % 360f;
        text.setTextSize(small);
        text.setColor(Ui.TEXT);
        c.drawText(Ui.f("azimuth %3.0f° · pitch %+4.0f° · roll %+4.0f°", az, deg(ori[1]), deg(ori[2])), pad, y + small, text);
        y += small * 1.5f;
        boolean game = type == Sensor.TYPE_GAME_ROTATION_VECTOR;
        text.setColor(Ui.DIM);
        if (game) {
            c.drawText("azimuth is relative: this fusion has no magnetometer", pad, y + small, text);
            y += small * 1.5f;
        } else if (v.length >= 5 && v[4] >= 0) {
            c.drawText(Ui.f("heading accuracy ±%.0f°", deg(v[4])), pad, y + small, text);
            y += small * 1.5f;
        }
        float size = Math.min(h - y - pad, w * 0.5f);
        if (size < Ui.dp(60)) return;
        // Third row of R = world "up" in device axes: same picture as the accelerometer level.
        level(c, pad + size / 2, y + size / 2, size / 2 - pad, rot[6], rot[7]);
        if (!game) compass(c, w - pad - size / 2, y + size / 2, size / 2 - pad, az);
    }

    private void drawGeneric(Canvas c, float w, float h) {
        int n = Math.min(v.length, 6);
        float scale = 1e-3f;
        for (int i = 0; i < n; i++) scale = Math.max(scale, Math.abs(v[i]));
        if (sensor.getMaximumRange() > 0) scale = Math.max(scale, sensor.getMaximumRange());
        float y = rows(c, pad, w, type == TYPE_ORIENTATION_LEGACY ? EULER : null, n, scale, SensorsScreen.unit(type), "%+9.3f");
        float gh = h - y - pad * 2;
        if (channels > 0 && gh > Ui.dp(40)) graph(c, pad, y + pad, w - 2 * pad, gh, 1e-3f);
    }

    // ----- pieces -------------------------------------------------------------------------------

    /** One row per value: label, number, unit, and a bar centred on zero. Returns the y below the rows. */
    private float rows(Canvas c, float y, float w, String[] labels, int n, float scale, String unit, String fmt) {
        text.setTextSize(ts);
        float rh = ts * 1.55f;
        float split = w * 0.52f;
        for (int i = 0; i < n && i < v.length; i++) {
            int col = Ui.AXIS[i % Ui.AXIS.length];
            String label = labels != null && i < labels.length ? labels[i] : "v" + i;
            text.setColor(col);
            c.drawText(label + " " + Ui.f(fmt, v[i]) + (unit.isEmpty() ? "" : " " + unit), pad, y + ts, text);
            bar(c, split, y + rh * 0.18f, w - split - pad, rh * 0.6f, scale > 0 ? v[i] / scale : 0, col);
            y += rh;
        }
        return y;
    }

    private void bar(Canvas c, float x, float y, float bw, float bh, float frac, int col) {
        fill.setColor(Ui.TRACK);
        c.drawRect(x, y, x + bw, y + bh, fill);
        float mid = x + bw / 2;
        float end = mid + Ui.clamp(frac, -1, 1) * bw / 2;
        fill.setColor(col);
        c.drawRect(Math.min(mid, end), y, Math.max(mid, end), y + bh, fill);
        fill.setColor(0xFF78909C);
        c.drawRect(mid - 1, y, mid + 1, y + bh, fill);
    }

    /** Scrolling history of the first three values, newest on the right. */
    private void graph(Canvas c, float x, float y, float gw, float gh, float minScale) {
        fill.setColor(0xFF12171C);
        c.drawRect(x, y, x + gw, y + gh, fill);
        float m = minScale;
        for (int ch = 0; ch < channels; ch++) for (int i = 0; i < hCount; i++) m = Math.max(m, Math.abs(hist[ch][i]));
        m *= 1.1f;
        float mid = y + gh / 2;
        line.setStrokeWidth(1);
        line.setColor(0xFF37474F);
        c.drawLine(x, mid, x + gw, mid, line);
        line.setStrokeWidth(Ui.dp(2));
        float step = gw / (HN - 1);
        for (int ch = 0; ch < channels; ch++) {
            path.rewind();
            for (int i = 0; i < hCount; i++) {
                int idx = (hPos - hCount + i + HN) % HN;
                float px = x + (HN - hCount + i) * step;
                float py = mid - hist[ch][idx] / m * (gh / 2);
                if (i == 0) path.moveTo(px, py);
                else path.lineTo(px, py);
            }
            line.setColor(Ui.AXIS[ch]);
            c.drawPath(path, line);
        }
        text.setTextSize(small);
        text.setColor(Ui.DIM);
        c.drawText(Ui.f("±%.3g", m), x + Ui.dp(4), y + small, text);
    }

    /**
     * Spirit level. nx, ny: the "up" direction (gravity reaction / g) along device X (right) and Y (top).
     * The bubble moves to the higher side; the arrow points down.
     */
    private void level(Canvas c, float cx, float cy, float r, float nx, float ny) {
        fill.setColor(0xFF12171C);
        c.drawCircle(cx, cy, r, fill);
        line.setStrokeWidth(Ui.dp(1));
        line.setColor(0xFF37474F);
        c.drawCircle(cx, cy, r, line);
        c.drawCircle(cx, cy, r * 0.5f, line);
        c.drawLine(cx - r, cy, cx + r, cy, line);
        c.drawLine(cx, cy - r, cx, cy + r, line);
        float inPlane = (float) Math.hypot(nx, ny);
        if (inPlane > 0.1f) {
            float dx = -nx / inPlane;
            float dy = ny / inPlane;
            float ex = cx + dx * r * 0.7f;
            float ey = cy + dy * r * 0.7f;
            float s = Ui.dp(10);
            line.setColor(Ui.WARN);
            line.setStrokeWidth(Ui.dp(3));
            c.drawLine(cx, cy, ex, ey, line);
            c.drawLine(ex, ey, ex - dx * s - dy * s * 0.6f, ey - dy * s + dx * s * 0.6f, line);
            c.drawLine(ex, ey, ex - dx * s + dy * s * 0.6f, ey - dy * s - dx * s * 0.6f, line);
        }
        float bx = cx + Ui.clamp(nx, -1, 1) * r * 0.85f;
        float by = cy - Ui.clamp(ny, -1, 1) * r * 0.85f;
        fill.setColor(inPlane < 0.035f ? Ui.GOOD : 0xFF9CCC65);
        c.drawCircle(bx, by, r * 0.13f, fill);
    }

    /** Compass rose turned so that N points at magnetic north; the yellow mark is the top of the phone. */
    private void compass(Canvas c, float cx, float cy, float r, float az) {
        fill.setColor(0xFF12171C);
        c.drawCircle(cx, cy, r, fill);
        line.setStrokeWidth(Ui.dp(1));
        line.setColor(0xFF37474F);
        c.drawCircle(cx, cy, r, line);
        c.save();
        c.rotate(-az, cx, cy);
        text.setTextSize(small);
        text.setTextAlign(Paint.Align.CENTER);
        String[] nesw = {"N", "E", "S", "W"};
        for (int i = 0; i < 4; i++) {
            c.save();
            c.rotate(i * 90, cx, cy);
            text.setColor(i == 0 ? Ui.BAD : Ui.DIM);
            c.drawText(nesw[i], cx, cy - r + small * 1.3f, text);
            c.restore();
        }
        path.rewind();
        path.moveTo(cx, cy - r * 0.68f);
        path.lineTo(cx - r * 0.08f, cy);
        path.lineTo(cx + r * 0.08f, cy);
        path.close();
        fill.setColor(Ui.BAD);
        c.drawPath(path, fill);
        path.rewind();
        path.moveTo(cx, cy + r * 0.68f);
        path.lineTo(cx - r * 0.08f, cy);
        path.lineTo(cx + r * 0.08f, cy);
        path.close();
        fill.setColor(0xFF90A4AE);
        c.drawPath(path, fill);
        c.restore();
        text.setTextAlign(Paint.Align.LEFT);
        line.setColor(Ui.WARN);
        line.setStrokeWidth(Ui.dp(3));
        c.drawLine(cx, cy - r, cx, cy - r * 0.82f, line);
    }

    private static float deg(double rad) {
        return (float) Math.toDegrees(rad);
    }
}
