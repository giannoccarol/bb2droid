// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.view.KeyEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * The LED above the screen. An ordinary app cannot set it; it can only post a notification whose channel asks
 * for a light of one colour. So each button posts one silent notification, and the system then does what it does
 * for any notification: it lights the LED in that colour, in its own blink rhythm, once the screen is off.
 * One channel per colour, because a channel's colour cannot be changed after it is made. Leaving the screen
 * takes the notification back.
 */
final class LedScreen extends Screen {
    private static final String[] NAMES = {"Red", "Green", "Blue", "White", "Yellow", "Cyan", "Magenta"};
    private static final int[] COLORS = {
        0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFFFFFFF, 0xFFFFFF00, 0xFF00FFFF, 0xFFFF00FF,
    };
    private static final int OFF = NAMES.length;
    private static final int NOTE_ID = 1;

    private final NotificationManager nm;
    private TextView info;
    private TextView status;
    private View first;

    LedScreen(MainActivity a) {
        super(a);
        nm = a.getSystemService(NotificationManager.class);
    }

    @Override
    String title() {
        return "LED";
    }

    @Override
    String hint() {
        return "Alt+1…7, 0: off · Back: home";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(6), Ui.dp(4), Ui.dp(6), Ui.dp(6));
        info = Ui.mono(act, 13);
        col.addView(info);
        for (int r = 0; r < 4; r++) {
            LinearLayout row = Ui.row(act);
            for (int k = 0; k < 2; k++) {
                int i = r * 2 + k;
                String label = i == OFF ? "0  Off" : (i + 1) + "  " + NAMES[i];
                TextView b = Ui.button(act, label, v -> run(i));
                if (i != OFF) b.setTextColor(COLORS[i]);
                row.addView(b, Ui.cell());
                if (i == 0) first = b;
            }
            col.addView(row);
        }
        status = Ui.text(act, "Pick a colour, then switch the screen off with the power key.", 15, Ui.ACCENT);
        status.setPadding(0, Ui.dp(6), 0, 0);
        col.addView(status);
        TextView how = Ui.text(act,
                "The LED above the screen should blink in the colour picked for as long as the screen is off. "
                + "The rhythm is the system's, and so is the rule that the LED stays dark while the screen is on "
                + "(Settings › Notifications › Notification light, where there is one). "
                + "Yellow, cyan and magenta light two colours at once; white all three. "
                + "Dark in every colour: the kernel may run without the LED (q20_led=on), or Do Not Disturb or "
                + "the notification-light setting holds the light back.", 12, Ui.DIM);
        how.setPadding(0, Ui.dp(6), 0, 0);
        col.addView(how);
        ScrollView sv = new ScrollView(act);
        sv.addView(col);
        return sv;
    }

    @Override
    View defaultFocus() {
        return first;
    }

    @Override
    void onShow() {
        describe();
    }

    @Override
    void onResume() {
        describe();
    }

    private void describe() {
        if (nm == null) {
            info.setText("No notification service.");
            return;
        }
        StringBuilder b = new StringBuilder();
        b.append("notifications allowed for this app ").append(Ui.yes(nm.areNotificationsEnabled()));
        b.append("\nDo Not Disturb ").append(filterName(nm.getCurrentInterruptionFilter()));
        if (!nm.areNotificationsEnabled()) b.append("\nWithout notifications this test cannot light the LED.");
        info.setText(b);
    }

    private static String filterName(int filter) {
        switch (filter) {
            case NotificationManager.INTERRUPTION_FILTER_ALL: return "off";
            case NotificationManager.INTERRUPTION_FILTER_PRIORITY: return "priority only (may hold the light back)";
            case NotificationManager.INTERRUPTION_FILTER_ALARMS: return "alarms only (holds the light back)";
            case NotificationManager.INTERRUPTION_FILTER_NONE: return "total silence (holds the light back)";
            default: return "unknown";
        }
    }

    @Override
    boolean preKey(KeyEvent e) {
        int d = digit(e);
        if (d < 0 || d > NAMES.length) return false;
        run(d == 0 ? OFF : d - 1);
        return true;
    }

    private void run(int i) {
        if (nm == null) {
            status.setText("No notification service.");
            return;
        }
        try {
            // Taken back first: a new notification, not an update, is what makes the system look at the light again.
            nm.cancel(NOTE_ID);
            if (i == OFF) {
                status.setText("Off: the notification is taken back.");
                return;
            }
            String channelId = "led_" + NAMES[i].toLowerCase(java.util.Locale.ROOT);
            NotificationChannel channel = new NotificationChannel(channelId, "LED test " + NAMES[i],
                    NotificationManager.IMPORTANCE_DEFAULT);
            channel.enableLights(true);
            channel.setLightColor(COLORS[i]);
            channel.setSound(null, null);
            channel.enableVibration(false);
            channel.setShowBadge(false);
            nm.createNotificationChannel(channel);
            NotificationChannel made = nm.getNotificationChannel(channelId);
            Notification note = new Notification.Builder(act, channelId)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("LED test: " + NAMES[i])
                    .setContentText("Switch the screen off and look at the LED.")
                    .setLocalOnly(true)
                    .build();
            nm.notify(NOTE_ID, note);
            String lights = made != null && !made.shouldShowLights() ? " The channel's light is switched off in Settings." : "";
            status.setText(Ui.f("%s (#%06X) posted · %s. Now switch the screen off.%s", NAMES[i], COLORS[i] & 0xFFFFFF,
                    Ui.clock(System.currentTimeMillis()), lights));
        } catch (RuntimeException ex) {
            status.setText("Posting the notification failed: " + ex.getMessage());
        }
        describe();
    }

    @Override
    void onHide() {
        if (nm != null) nm.cancel(NOTE_ID);
    }
}
