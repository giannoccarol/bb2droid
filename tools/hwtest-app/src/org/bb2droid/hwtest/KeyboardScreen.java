// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.SystemClock;
import android.text.InputType;
import android.util.SparseIntArray;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewStructure;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * BlackBerry Classic keyboard drawn to scale. A key lights while held and stays green once seen.
 * Key codes follow devices/classic/android/device/keylayout/PM8922_keypad.kl, q20-side-keys.kl and pmic8xxx_pwrkey.kl;
 * the small yellow characters are the Alt layer of PM8922_keypad.kcm.
 * Volume keys, Back and the trackpad press are caught here so they do not change the volume or leave the screen.
 */
final class KeyboardScreen extends Screen {
    private KbView kb;
    private TextView info;
    private TextView status;
    private EditText field;
    private long lastBackUp;
    private boolean backArmed;
    private final LinkedHashMap<String, Integer> others = new LinkedHashMap<>();

    KeyboardScreen(MainActivity a) {
        super(a);
    }

    @Override
    String title() {
        return "Keyboard";
    }

    @Override
    String hint() {
        return "Back twice: home";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(4), Ui.dp(2), Ui.dp(4), Ui.dp(2));
        kb = new KbView(act);
        kb.setFocusable(true);
        col.addView(kb, Ui.fill());
        info = Ui.mono(act, 13);
        info.setLines(4);
        col.addView(info);
        status = Ui.text(act, "", 12, Ui.DIM);
        status.setLines(2);
        col.addView(status);
        LinearLayout r = Ui.row(act);
        r.setGravity(Gravity.CENTER_VERTICAL);
        field = new EditText(act) {
            // Typed text stays on screen: blank it in assist and content-capture snapshots.
            @Override
            public void onProvideStructure(ViewStructure st) {
                super.onProvideStructure(st);
                st.setText("");
            }

            @Override
            public void onProvideContentCaptureStructure(ViewStructure st, int flags) {
                super.onProvideContentCaptureStructure(st, flags);
                st.setText("");
            }
        };
        field.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        field.setSingleLine(true);
        field.setTextSize(17);
        field.setTextColor(Ui.TEXT);
        field.setHintTextColor(Ui.DIM);
        field.setHint("Type here: Shift = capital, Alt = number/symbol");
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        field.setImeOptions(EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING | EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        field.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        field.setSaveEnabled(false);
        // This screen tests the physical keyboard: never pop up an on-screen keyboard over the drawing.
        field.setShowSoftInputOnFocus(false);
        field.setOnFocusChangeListener((v, has) -> {
            if (has) act.handler.post(this::hideIme);
        });
        field.setBackground(Ui.stateBg());
        field.setPadding(Ui.dp(10), Ui.dp(8), Ui.dp(10), Ui.dp(8));
        r.addView(field, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        // Trackpad down from the drawing goes to the text field (by geometry it would pick the taller Reset button).
        field.setId(View.generateViewId());
        kb.setId(View.generateViewId());
        kb.setNextFocusDownId(field.getId());
        field.setNextFocusUpId(kb.getId());
        TextView reset = Ui.button(act, "Reset", v -> reset());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.leftMargin = Ui.dp(6);
        r.addView(reset, lp);
        col.addView(r);
        show(null);
        return col;
    }

    @Override
    View defaultFocus() {
        return kb;
    }

    @Override
    void onShow() {
        kb.requestFocusFromTouch();
    }

    @Override
    void onHide() {
        field.setText("");
    }

    private void reset() {
        kb.reset();
        others.clear();
        field.setText("");
        backArmed = false;
        show(null);
    }

    @Override
    void observeKey(KeyEvent e) {
        int code = e.getKeyCode();
        int i = kb.index(code);
        if (e.getAction() == KeyEvent.ACTION_DOWN) {
            if (i >= 0) {
                kb.press(i, true);
            } else if (e.getRepeatCount() == 0) {
                String n = name(code);
                Integer c = others.remove(n);
                others.put(n, c == null ? 1 : c + 1);
            }
        } else if (e.getAction() == KeyEvent.ACTION_UP && i >= 0) {
            kb.press(i, false);
        }
        if (code != KeyEvent.KEYCODE_BACK) backArmed = false;
        show(e);
        if (field.hasFocus()) act.handler.post(this::hideIme);
    }

    /** Some IMEs show their on-screen keyboard as soon as a key is typed; it would squash the drawing. */
    private void hideIme() {
        WindowInsets in = field.getRootWindowInsets();
        WindowInsetsController c = act.getWindow().getInsetsController();
        if (in != null && c != null && in.isVisible(WindowInsets.Type.ime())) c.hide(WindowInsets.Type.ime());
    }

    @Override
    boolean preKey(KeyEvent e) {
        int k = e.getKeyCode();
        if (k == KeyEvent.KEYCODE_VOLUME_UP || k == KeyEvent.KEYCODE_VOLUME_DOWN || k == KeyEvent.KEYCODE_VOLUME_MUTE) return true;
        if (k == KeyEvent.KEYCODE_BACK) {
            if (e.getAction() == KeyEvent.ACTION_UP && !e.isCanceled()) {
                long now = SystemClock.uptimeMillis();
                if (backArmed && now - lastBackUp < 2000) {
                    act.handler.post(act::goHome);
                } else {
                    backArmed = true;
                    lastBackUp = now;
                    show(e);
                }
            }
            return true;
        }
        return false;
    }

    /**
     * Keys nobody handled (letters while the drawing has focus, Menu, Space, T/B fallbacks): stop the system default.
     * Trackpad directions and Tab stay unhandled so that focus can still move to the text field and the Reset button.
     */
    @Override
    boolean swallowUnhandled(KeyEvent e) {
        switch (e.getKeyCode()) {
            case KeyEvent.KEYCODE_DPAD_UP:
            case KeyEvent.KEYCODE_DPAD_DOWN:
            case KeyEvent.KEYCODE_DPAD_LEFT:
            case KeyEvent.KEYCODE_DPAD_RIGHT:
            case KeyEvent.KEYCODE_TAB:
                return false;
            default:
                return true;
        }
    }

    private void show(KeyEvent e) {
        StringBuilder b = new StringBuilder();
        if (e == null) {
            b.append("Press any key. Keys light while held and stay green.\n \n \n ");
        } else {
            int a = e.getAction();
            b.append(name(e.getKeyCode())).append("  scan ").append(e.getScanCode()).append("  ")
                    .append(a == KeyEvent.ACTION_DOWN ? "DOWN" : a == KeyEvent.ACTION_UP ? "UP" : "MULTIPLE")
                    .append("  repeat ").append(e.getRepeatCount());
            if ((e.getFlags() & KeyEvent.FLAG_FALLBACK) != 0) b.append(" fallback");
            if ((e.getFlags() & KeyEvent.FLAG_LONG_PRESS) != 0) b.append(" long");
            if (e.isCanceled()) b.append(" canceled");
            b.append("\nmeta ").append(meta(e.getMetaState())).append(" · char ").append(chr(e));
            InputDevice d = e.getDevice();
            b.append('\n').append(d != null ? d.getName() : "virtual").append(" · ").append(source(e.getSource()));
            b.append('\n').append(Ui.f("down %.3f s", e.getDownTime() / 1000.0));
            if (a == KeyEvent.ACTION_UP) b.append(Ui.f(" · held %d ms", e.getEventTime() - e.getDownTime()));
            b.append(Ui.f(" · reached app +%d ms", SystemClock.uptimeMillis() - e.getEventTime()));
        }
        info.setText(b);
        StringBuilder s = new StringBuilder(Ui.f("Keys seen %d/%d", kb.seen(), kb.required()));
        if (kb.seen() == kb.required()) s.append(" · all keys OK");
        if (!others.isEmpty()) {
            s.append(" · other:");
            int skip = Math.max(0, others.size() - 4);
            for (Map.Entry<String, Integer> o : others.entrySet()) {
                if (skip-- > 0) continue;
                s.append(' ').append(o.getKey()).append('×').append(o.getValue());
            }
        }
        if (backArmed) {
            s.append("\nPress Back again to leave.");
        } else {
            s.append("\nDashed keys go to the system (Q20 Keys); they light only if they arrive.");
        }
        status.setText(s);
    }

    static String name(int code) {
        String s = KeyEvent.keyCodeToString(code);
        return s.startsWith("KEYCODE_") ? s.substring(8) : s;
    }

    static String meta(int m) {
        StringBuilder b = new StringBuilder();
        if ((m & KeyEvent.META_SHIFT_LEFT_ON) != 0) b.append("ShiftL ");
        if ((m & KeyEvent.META_SHIFT_RIGHT_ON) != 0) b.append("ShiftR ");
        if ((m & (KeyEvent.META_SHIFT_LEFT_ON | KeyEvent.META_SHIFT_RIGHT_ON)) == 0 && (m & KeyEvent.META_SHIFT_ON) != 0) b.append("Shift ");
        if ((m & KeyEvent.META_ALT_LEFT_ON) != 0) b.append("AltL ");
        if ((m & KeyEvent.META_ALT_RIGHT_ON) != 0) b.append("AltR ");
        if ((m & (KeyEvent.META_ALT_LEFT_ON | KeyEvent.META_ALT_RIGHT_ON)) == 0 && (m & KeyEvent.META_ALT_ON) != 0) b.append("Alt ");
        if ((m & KeyEvent.META_SYM_ON) != 0) b.append("Sym ");
        if ((m & KeyEvent.META_CAPS_LOCK_ON) != 0) b.append("Caps ");
        if ((m & KeyEvent.META_CTRL_ON) != 0) b.append("Ctrl ");
        if ((m & KeyEvent.META_META_ON) != 0) b.append("Meta ");
        if ((m & KeyEvent.META_FUNCTION_ON) != 0) b.append("Fn ");
        if ((m & KeyEvent.META_NUM_LOCK_ON) != 0) b.append("Num ");
        return b.length() == 0 ? "none" : b.toString().trim();
    }

    static String chr(KeyEvent e) {
        int c = e.getUnicodeChar(e.getMetaState());
        if (c == 0) return "none";
        if (c < 0) return "dead key";
        if (c == '\n') return "Enter";
        if (c == ' ') return "space";
        if (c == 0xEF01) return "symbol picker";
        if (Character.isISOControl(c)) return Ui.f("U+%04X", c);
        return "'" + new String(Character.toChars(c)) + "'";
    }

    static String source(int s) {
        StringBuilder b = new StringBuilder();
        if ((s & InputDevice.SOURCE_KEYBOARD) == InputDevice.SOURCE_KEYBOARD) b.append("keyboard ");
        if ((s & InputDevice.SOURCE_DPAD) == InputDevice.SOURCE_DPAD) b.append("dpad ");
        if ((s & InputDevice.SOURCE_TRACKBALL) == InputDevice.SOURCE_TRACKBALL) b.append("trackball ");
        return b.length() == 0 ? Ui.f("source 0x%x", s) : b.toString().trim();
    }

    /** The keyboard drawing. Units: the main rows are 10 keys wide. */
    static final class KbView extends View {
        private static final float ROWS = 6.4f;

        private static final class K {
            final String main;
            final String alt;
            final float x;
            final float y;
            final float w;
            final boolean req;
            boolean down;
            boolean seen;

            K(String main, String alt, float x, float y, float w, boolean req) {
                this.main = main;
                this.alt = alt;
                this.x = x;
                this.y = y;
                this.w = w;
                this.req = req;
            }
        }

        private final ArrayList<K> keys = new ArrayList<>();
        private final SparseIntArray map = new SparseIntArray();
        private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint big = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint small = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF r = new RectF();
        private final DashPathEffect dash;

        KbView(Context c) {
            super(c);
            stroke.setStyle(Paint.Style.STROKE);
            big.setTextAlign(Paint.Align.CENTER);
            setDefaultFocusHighlightEnabled(false); // draws its own yellow frame
            dash = new DashPathEffect(new float[] {Ui.dp(4), Ui.dp(3)}, 0);
            // Top row (toolbelt). The kernel sends the code of the action chosen in Q20 Keys, not of the key position:
            // Back = BACK and trackpad press = DPAD_CENTER by default; Call, BlackBerry and End go to the system.
            add("Call", null, 0, 0, 2, false, KeyEvent.KEYCODE_CALL);
            add("BB", "menu", 2, 0, 2, false, KeyEvent.KEYCODE_MENU);
            add("Press", "trackpad", 4, 0, 2, true, KeyEvent.KEYCODE_DPAD_CENTER);
            add("Back", null, 6, 0, 2, true, KeyEvent.KEYCODE_BACK);
            add("End", null, 8, 0, 2, false, KeyEvent.KEYCODE_ENDCALL);
            letters("QWERTYUIOP", "#123()_-+@", 1.2f, 0);
            letters("ASDFGHJKL", "*456/:;'\"", 2.2f, 0);
            add("Del", "alt=fwd", 9, 2.2f, 1, true, KeyEvent.KEYCODE_DEL, KeyEvent.KEYCODE_FORWARD_DEL);
            add("alt", null, 0, 3.2f, 1, true, KeyEvent.KEYCODE_ALT_LEFT, KeyEvent.KEYCODE_ALT_RIGHT);
            letters("ZXCVBNM", "789?!,.", 3.2f, 1);
            add("$", null, 8, 3.2f, 1, true, KeyEvent.KEYCODE_4);
            add("Enter", null, 9, 3.2f, 1, true, KeyEvent.KEYCODE_ENTER);
            add("Shift", null, 0, 4.2f, 2, true, KeyEvent.KEYCODE_SHIFT_LEFT);
            add("0", null, 2, 4.2f, 1.5f, true, KeyEvent.KEYCODE_0);
            add("Space", null, 3.5f, 4.2f, 3, true, KeyEvent.KEYCODE_SPACE);
            add("sym", null, 6.5f, 4.2f, 1.5f, true, KeyEvent.KEYCODE_SYM);
            add("Shift", null, 8, 4.2f, 2, true, KeyEvent.KEYCODE_SHIFT_RIGHT);
            // Side keys and the power key on the top edge.
            add("Vol +", "side", 0, 5.4f, 2.5f, true, KeyEvent.KEYCODE_VOLUME_UP);
            add("Middle", "side", 2.5f, 5.4f, 2.5f, false, KeyEvent.KEYCODE_VOLUME_MUTE);
            add("Vol −", "side", 5, 5.4f, 2.5f, true, KeyEvent.KEYCODE_VOLUME_DOWN);
            add("Power", "top", 7.5f, 5.4f, 2.5f, false, KeyEvent.KEYCODE_POWER, KeyEvent.KEYCODE_WAKEUP);
        }

        private void letters(String row, String alt, float y, float x0) {
            for (int i = 0; i < row.length(); i++) {
                char ch = row.charAt(i);
                add(String.valueOf(ch), String.valueOf(alt.charAt(i)), x0 + i, y, 1, true, KeyEvent.KEYCODE_A + (ch - 'A'));
            }
        }

        private void add(String main, String alt, float x, float y, float w, boolean req, int... codes) {
            for (int code : codes) map.put(code, keys.size());
            keys.add(new K(main, alt, x, y, w, req));
        }

        int index(int code) {
            return map.get(code, -1);
        }

        void press(int i, boolean d) {
            K k = keys.get(i);
            k.down = d;
            if (d) k.seen = true;
            invalidate();
        }

        int seen() {
            int n = 0;
            for (K k : keys) if (k.req && k.seen) n++;
            return n;
        }

        int required() {
            int n = 0;
            for (K k : keys) if (k.req) n++;
            return n;
        }

        void reset() {
            for (K k : keys) {
                k.down = false;
                k.seen = false;
            }
            invalidate();
        }

        @Override
        protected void onFocusChanged(boolean gain, int direction, android.graphics.Rect previous) {
            super.onFocusChanged(gain, direction, previous);
            invalidate();
        }

        @Override
        protected void onDraw(Canvas c) {
            float kw = getWidth() / 10f;
            float kh = getHeight() / ROWS;
            float gap = Ui.dp(2.5f);
            float rad = Ui.dp(6);
            big.setTextSize(Math.min(kh * 0.40f, Ui.sp(18)));
            small.setTextSize(Math.min(kh * 0.26f, Ui.sp(11)));
            for (K k : keys) {
                r.set(k.x * kw + gap, k.y * kh + gap, (k.x + k.w) * kw - gap, (k.y + 1) * kh - gap);
                int bg = k.down ? Ui.FOCUS : k.seen ? 0xFF2E7D32 : k.req ? Ui.PANEL : 0xFF111418;
                fill.setColor(bg);
                c.drawRoundRect(r, rad, rad, fill);
                if (!k.req && !k.seen && !k.down) {
                    stroke.setColor(0xFF546E7A);
                    stroke.setStrokeWidth(Ui.dp(1));
                    stroke.setPathEffect(dash);
                    c.drawRoundRect(r, rad, rad, stroke);
                    stroke.setPathEffect(null);
                }
                int fg = k.down ? 0xFF000000 : (k.req || k.seen) ? Ui.TEXT : Ui.DIM;
                big.setColor(fg);
                float by = r.centerY() + big.getTextSize() * 0.36f;
                if (k.alt != null && k.alt.length() > 1) by += small.getTextSize() * 0.4f;
                c.drawText(k.main, r.centerX(), by, big);
                if (k.alt != null) {
                    small.setColor(k.down ? 0xFF000000 : k.alt.length() == 1 ? Ui.WARN : Ui.DIM);
                    if (k.alt.length() == 1) {
                        small.setTextAlign(Paint.Align.RIGHT);
                        c.drawText(k.alt, r.right - Ui.dp(4), r.top + small.getTextSize() + Ui.dp(1), small);
                    } else {
                        small.setTextAlign(Paint.Align.CENTER);
                        c.drawText(k.alt, r.centerX(), r.top + small.getTextSize() + Ui.dp(2), small);
                    }
                }
            }
            if (isFocused()) {
                stroke.setColor(Ui.FOCUS);
                stroke.setStrokeWidth(Ui.dp(2));
                c.drawRect(1, 1, getWidth() - 1, getHeight() - 1, stroke);
            }
        }
    }
}
