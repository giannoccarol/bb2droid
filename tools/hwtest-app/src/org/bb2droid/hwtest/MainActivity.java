// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Q20 Hardware Test. One activity; each test is a {@link Screen} shown in place of the home grid.
 * Privacy: the app has no Log calls and writes no files. Keys, typed text and touch positions are only drawn on screen.
 */
public final class MainActivity extends Activity {
    static final String[][] ITEMS = {
        {"Sensors", "Every sensor, live values and rate"},
        {"Keyboard", "All keys, Shift, Alt, Sym, text field"},
        {"Trackpad", "Directions, press, target game"},
        {"Touch", "Multi-touch paint, edges, latency"},
        {"Vibration", "Short, long, pattern, strength"},
        {"Display", "Colours, grid, 60 Hz motion, brightness"},
        {"Battery & Thermal", "Level, voltage, temperature"},
        {"Audio", "Tone, microphone, volumes"},
        {"Radios & System", "Bluetooth, Wi-Fi signal, CPU, RAM"},
        {"Lid", "Holster: screen off and on times"},
        {"LED", "Notification light colours"},
    };

    final Handler handler = new Handler(Looper.getMainLooper());
    private Host host;
    private View home;
    private final View[] tiles = new View[ITEMS.length];
    private int homeFocus;
    private Screen screen;
    private View overlay;
    private TextView headerHint;
    private Configuration lastConfig;
    private BroadcastReceiver screenReceiver;

    // A key can reach both the pre-IME hook and dispatchKeyEvent; these fields make sure it is counted once.
    private int seenCode = -1;
    private int seenAction;
    private int seenRepeat;
    private long seenTime;
    private long seenDown;

    // Alt on the Q20 is usually tapped, then the letter: emulate that latch for shortcuts outside text fields.
    private boolean altHeld;
    private boolean altUsed;
    private boolean altLatched;
    private int typed;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Ui.init(this);
        host = new Host(this);
        host.setBackgroundColor(Ui.BG);
        setContentView(host);
        lastConfig = new Configuration(getResources().getConfiguration());
        screenReceiver = new BroadcastReceiver() {
            @Override
            public void onReceive(Context c, Intent i) {
                LidScreen.record(LidScreen.actionName(i.getAction()));
            }
        };
        IntentFilter f = new IntentFilter(Intent.ACTION_SCREEN_OFF);
        f.addAction(Intent.ACTION_SCREEN_ON);
        f.addAction(Intent.ACTION_USER_PRESENT);
        registerReceiver(screenReceiver, f);
        LidScreen.record("app started");
        showHome();
    }

    // ----- home ---------------------------------------------------------------------------------

    private void showHome() {
        if (home == null) home = buildHome();
        setFullscreen(false);
        host.removeAllViews();
        host.addView(home);
        tiles[homeFocus].requestFocus();
    }

    private View buildHome() {
        LinearLayout col = Ui.col(this);
        col.addView(header("Q20 Hardware Test", "Alt+number or first letter · Back: exit"));
        LinearLayout grid = Ui.col(this);
        grid.setPadding(Ui.dp(3), Ui.dp(2), Ui.dp(3), Ui.dp(2));
        for (int r = 0; r < (ITEMS.length + 1) / 2; r++) {
            LinearLayout row = Ui.row(this);
            for (int k = 0; k < 2; k++) {
                int i = r * 2 + k;
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1);
                lp.setMargins(Ui.dp(3), Ui.dp(3), Ui.dp(3), Ui.dp(3));
                if (i < ITEMS.length) {
                    tiles[i] = tile(i);
                    row.addView(tiles[i], lp);
                } else {
                    row.addView(new View(this), lp);   // an odd number of tiles: the last row is half empty
                }
            }
            grid.addView(row, Ui.fill());
        }
        col.addView(grid, Ui.fill());
        TextView foot = Ui.text(this, "No network. Keys, text and touches stay on this screen; nothing is logged.", 12, Ui.DIM);
        foot.setPadding(Ui.dp(8), 0, Ui.dp(8), Ui.dp(4));
        col.addView(foot);
        tiles[0].setFocusedByDefault(true);
        return col;
    }

    private View tile(int i) {
        LinearLayout t = Ui.col(this);
        Ui.focusable(t);
        t.setGravity(Gravity.CENTER_VERTICAL);
        t.setPadding(Ui.dp(10), Ui.dp(4), Ui.dp(8), Ui.dp(4));
        LinearLayout top = Ui.row(this);
        // Ten digits for the first ten tiles; a tile after them is reached by its first letter or the trackpad.
        TextView num = Ui.text(this, i == 9 ? "0" : i < 9 ? String.valueOf(i + 1) : "·", 18, Ui.ACCENT);
        num.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        num.setPadding(0, 0, Ui.dp(8), 0);
        TextView name = Ui.text(this, ITEMS[i][0], 18, Ui.TEXT);
        name.setTypeface(Typeface.DEFAULT_BOLD);
        name.setSingleLine(true);
        name.setEllipsize(TextUtils.TruncateAt.END);
        top.addView(num);
        top.addView(name);
        TextView sub = Ui.text(this, ITEMS[i][1], 12, Ui.DIM);
        sub.setMaxLines(2);
        t.addView(top);
        t.addView(sub);
        t.setOnClickListener(v -> open(i));
        return t;
    }

    private boolean homeKey(KeyEvent e) {
        if (!Screen.down(e)) return false;
        int ch = typed;
        if (ch >= '0' && ch <= '9') {
            open(ch == '0' ? 9 : ch - '1');
            return true;
        }
        if (Character.isLetter(ch)) {
            char up = Character.toUpperCase((char) ch);
            int start = -1;
            for (int i = 0; i < tiles.length; i++) if (tiles[i].isFocused()) start = i;
            for (int k = 1; k <= ITEMS.length; k++) {
                int j = (start + k) % ITEMS.length;
                if (ITEMS[j][0].charAt(0) == up) {
                    tiles[j].requestFocusFromTouch();
                    return true;
                }
            }
        }
        return false;
    }

    // ----- screens ------------------------------------------------------------------------------

    void open(int i) {
        homeFocus = i;
        Screen s;
        switch (i) {
            case 0: s = new SensorsScreen(this); break;
            case 1: s = new KeyboardScreen(this); break;
            case 2: s = new TrackpadScreen(this); break;
            case 3: s = new TouchScreen(this); break;
            case 4: s = new VibrationScreen(this); break;
            case 5: s = new DisplayScreen(this); break;
            case 6: s = new BatteryScreen(this); break;
            case 7: s = new AudioScreen(this); break;
            case 8: s = new SystemScreen(this); break;
            case 9: s = new LidScreen(this); break;
            default: s = new LedScreen(this); break;
        }
        screen = s;
        altLatched = false;
        host.removeAllViews();
        View content = s.build();
        if (s.fullscreen()) {
            host.addView(content);
        } else {
            LinearLayout col = Ui.col(this);
            col.addView(header(s.title(), s.hint()));
            col.addView(content, Ui.fill());
            host.addView(col);
        }
        setFullscreen(s.fullscreen());
        s.onShow();
        View f = s.defaultFocus();
        if (f != null) {
            f.setFocusedByDefault(true);
            f.requestFocus();
        }
    }

    void goHome() {
        hideOverlay();
        if (screen != null) {
            Screen s = screen;
            screen = null;
            s.onHide();
        }
        altLatched = false;
        showHome();
    }

    private View header(String title, String hint) {
        LinearLayout r = Ui.row(this);
        r.setBackgroundColor(Ui.BAR);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPadding(Ui.dp(10), Ui.dp(5), Ui.dp(10), Ui.dp(5));
        TextView t = Ui.text(this, title, 19, Ui.ACCENT);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setSingleLine(true);
        r.addView(t);
        TextView h = Ui.text(this, hint, 12, Ui.DIM);
        h.setGravity(Gravity.END);
        h.setPadding(Ui.dp(8), 0, 0, 0);
        r.addView(h, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        headerHint = h;
        return r;
    }

    void setHint(String s) {
        if (headerHint != null) headerHint.setText(s);
    }

    /** Full-screen view above the current screen (display patterns). Back closes it through Screen.onBack. */
    void showOverlay(View v) {
        hideOverlay();
        overlay = v;
        v.setKeepScreenOn(true);
        host.addView(v, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setFullscreen(true);
        v.setFocusable(true);
        v.requestFocusFromTouch();
    }

    void hideOverlay() {
        if (overlay == null) return;
        host.removeView(overlay);
        overlay = null;
        setFullscreen(screen != null && screen.fullscreen());
    }

    boolean hasOverlay() {
        return overlay != null;
    }

    void setFullscreen(boolean on) {
        WindowInsetsController c = getWindow().getInsetsController();
        if (c == null) return;
        if (on) {
            c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            c.hide(WindowInsets.Type.systemBars());
        } else {
            c.show(WindowInsets.Type.systemBars());
        }
    }

    // ----- input --------------------------------------------------------------------------------

    /** Character of the current key press with the Alt latch applied (0 if none). */
    int typedChar() {
        return typed;
    }

    /** True the first time this key event is seen. */
    private boolean remember(KeyEvent e) {
        if (e.getKeyCode() == seenCode && e.getAction() == seenAction && e.getRepeatCount() == seenRepeat
                && e.getEventTime() == seenTime && e.getDownTime() == seenDown) {
            return false;
        }
        seenCode = e.getKeyCode();
        seenAction = e.getAction();
        seenRepeat = e.getRepeatCount();
        seenTime = e.getEventTime();
        seenDown = e.getDownTime();
        trackAlt(e);
        return true;
    }

    private void trackAlt(KeyEvent e) {
        int k = e.getKeyCode();
        if (k == KeyEvent.KEYCODE_ALT_LEFT || k == KeyEvent.KEYCODE_ALT_RIGHT) {
            if (Screen.down(e)) {
                altHeld = true;
                altUsed = false;
            } else if (e.getAction() == KeyEvent.ACTION_UP) {
                altHeld = false;
                if (!altUsed) altLatched = !altLatched;
            }
            return;
        }
        if (e.getAction() != KeyEvent.ACTION_DOWN) return;
        int meta = e.getMetaState();
        if (altLatched) meta |= KeyEvent.META_ALT_ON | KeyEvent.META_ALT_LEFT_ON;
        typed = e.getUnicodeChar(meta);
        if (altHeld) altUsed = true;
        if (e.getRepeatCount() == 0 && !KeyEvent.isModifierKey(k)) altLatched = false;
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        boolean fresh = remember(e);
        Screen s = screen;
        if (s == null) {
            if (homeKey(e)) return true;
            return super.dispatchKeyEvent(e);
        }
        if (fresh) s.observeKey(e);
        if (s.preKey(e)) return true;
        boolean handled = super.dispatchKeyEvent(e);
        if (!handled && screen == s && s.swallowUnhandled(e)) return true;
        return handled;
    }

    @Override
    public boolean dispatchTrackballEvent(MotionEvent e) {
        if (screen != null) screen.onTrackball(e);
        return super.dispatchTrackballEvent(e);
    }

    @Override
    public void onBackPressed() {
        if (screen != null) {
            if (!screen.onBack()) goHome();
            return;
        }
        finish();
    }

    // ----- lifecycle ----------------------------------------------------------------------------

    @Override
    protected void onResume() {
        super.onResume();
        if (screen != null) screen.onResume();
    }

    @Override
    protected void onPause() {
        if (screen != null) screen.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (screen != null) {
            Screen s = screen;
            screen = null;
            s.onHide();
        }
        unregisterReceiver(screenReceiver);
        handler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        LidScreen.configChanged(lastConfig, c);
        lastConfig = new Configuration(c);
        if (screen != null) screen.onConfig(c);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (screen == null) return;
        for (int i = 0; i < permissions.length && i < results.length; i++) {
            screen.onPermission(permissions[i], results[i] == PackageManager.PERMISSION_GRANTED);
        }
    }

    /** Root view: sees keys before the IME so that keys an IME eats still show up in the Keyboard test. */
    private final class Host extends FrameLayout {
        Host(Context c) {
            super(c);
        }

        @Override
        public boolean dispatchKeyEventPreIme(KeyEvent e) {
            if (remember(e) && screen != null) screen.observeKey(e);
            return super.dispatchKeyEventPreIme(e);
        }
    }
}
