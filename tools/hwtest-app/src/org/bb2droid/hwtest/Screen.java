// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.res.Configuration;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

/** One test screen. MainActivity shows at most one at a time in place of the home grid and forwards keys and lifecycle to it. */
abstract class Screen {
    final MainActivity act;

    Screen(MainActivity a) {
        act = a;
    }

    abstract String title();

    abstract View build();

    String hint() {
        return "Back: home";
    }

    /** True: no header and no system bars (touch and pattern tests). */
    boolean fullscreen() {
        return false;
    }

    View defaultFocus() {
        return null;
    }

    void onShow() {}

    void onHide() {}

    void onResume() {}

    void onPause() {}

    /** Back inside the screen (detail to list, pattern to menu). Return false to go home. */
    boolean onBack() {
        return false;
    }

    /** Every key once, before the IME and the views. For display only: it cannot consume. */
    void observeKey(KeyEvent e) {}

    /** Keys before the views. Return true to consume. */
    boolean preKey(KeyEvent e) {
        return false;
    }

    /** Keys that no view handled. Return true to stop the system default (fallback keys, menu, volume). */
    boolean swallowUnhandled(KeyEvent e) {
        return false;
    }

    void onTrackball(MotionEvent e) {}

    void onConfig(Configuration c) {}

    void onPermission(String permission, boolean granted) {}

    /** Digit typed on a key press (Alt held or tapped before the key, or the 0 key), else -1. */
    final int digit(KeyEvent e) {
        if (e.getAction() != KeyEvent.ACTION_DOWN || e.getRepeatCount() != 0) return -1;
        int ch = act.typedChar();
        return ch >= '0' && ch <= '9' ? ch - '0' : -1;
    }

    static boolean down(KeyEvent e) {
        return e.getAction() == KeyEvent.ACTION_DOWN && e.getRepeatCount() == 0;
    }
}
