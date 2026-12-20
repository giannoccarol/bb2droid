// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.pm.PackageManager;
import android.hardware.lights.Light;
import android.hardware.lights.LightState;
import android.hardware.lights.LightsManager;
import android.hardware.lights.LightsRequest;
import android.view.KeyEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * The LED above the screen, two ways.
 *
 * Steady, at once: the colour buttons set the one light the system hands to apps, the light of the type
 * "microphone" of the lights HAL, through LightsManager. That needs the permission CONTROL_DEVICE_LIGHTS, which
 * the copy of the app in an image holds as a privileged app (the allow-list of the device tree names this one
 * permission). The HAL shows that light in place of the notification and battery lights. The request lives in a
 * LightsSession, which is closed when the screen is left or the app leaves the foreground: the LED then returns to
 * whatever the system wants of it. LightsManager has a colour and nothing else, so it cannot blink.
 *
 * Blinking, with the screen off: one silent notification whose channel asks for a light of the colour last
 * picked. The system lights the LED for it in its own rhythm once the screen is off, through the notification
 * light and the HAL's blink files. One channel per colour, because a channel's colour cannot be changed after it
 * is made. No permission is needed for this.
 *
 * The same light is the camera and microphone indicator of the Q20 keys app. Of two LightsSessions that ask for one
 * light the system serves the one opened first, and Q20 keys opens its own when the phone starts. So while
 * a camera or microphone is in use the LED shows the indicator, not this test; the screen reads the light's
 * colour back and says so.
 */
final class LedScreen extends Screen {
    /** A system permission, signature|privileged: not a constant of the public SDK. */
    private static final String PERMISSION = "android.permission.CONTROL_DEVICE_LIGHTS";
    private static final String[] NAMES = {"Red", "Green", "Blue", "White", "Yellow", "Cyan", "Magenta"};
    private static final int[] COLORS = {
        0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFFFFFFF, 0xFFFFFF00, 0xFF00FFFF, 0xFFFF00FF,
    };
    private static final int OFF = NAMES.length;
    private static final int NOTE_ID = 1;

    private final NotificationManager nm;
    private LightsManager lights;
    private Light light;
    private LightsManager.LightsSession held;
    /** Why the LED cannot be set directly; null when it can. */
    private String unavailable;
    /** The colour the notification blink uses: the last one picked, white before any. */
    private int picked = 3;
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
        return "Alt+1…7, 0: off · B: blink · Back: home";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(6), Ui.dp(4), Ui.dp(6), Ui.dp(6));
        info = Ui.mono(act, 13);
        col.addView(info);
        col.addView(Ui.section(act, "Steady, at once"));
        for (int r = 0; r < 4; r++) {
            LinearLayout row = Ui.row(act);
            for (int k = 0; k < 2; k++) {
                int i = r * 2 + k;
                String label = i == OFF ? "0  Off" : (i + 1) + "  " + NAMES[i];
                TextView b = Ui.button(act, label, v -> steady(i));
                if (i != OFF) b.setTextColor(COLORS[i]);
                row.addView(b, Ui.cell());
                if (i == 0) first = b;
            }
            col.addView(row);
        }
        col.addView(Ui.section(act, "Notification blink, screen off"));
        LinearLayout row = Ui.row(act);
        row.addView(Ui.button(act, "B  Post it in the colour last picked", v -> blink()), Ui.cell());
        col.addView(row);
        status = Ui.text(act, "Pick a colour.", 15, Ui.ACCENT);
        status.setPadding(0, Ui.dp(6), 0, 0);
        col.addView(status);
        TextView how = Ui.text(act,
                "A colour lights the LED above the screen at once and steadily, in place of the notification and "
                + "battery lights, until Off, Back or the app leaves the foreground. Yellow, cyan and magenta light "
                + "two colours at once; white all three. While an app uses the camera or the microphone the LED "
                + "shows that instead. "
                + "The notification blink goes the way of any app's notification: after B, switch the screen off "
                + "with the power key; the LED should blink in the system's rhythm for as long as the screen is "
                + "off (Do Not Disturb and Settings › Notifications can hold it back). "
                + "Dark in every colour: the kernel may run without the LED driver (q20_led=on).", 12, Ui.DIM);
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
        find();
        describe();
    }

    @Override
    void onResume() {
        describe();
    }

    /** Looks for the permission and the light. Sets unavailable to the reason when either is missing. */
    private void find() {
        light = null;
        unavailable = null;
        if (act.checkSelfPermission(PERMISSION) != PackageManager.PERMISSION_GRANTED) {
            unavailable = "This copy of the app does not hold CONTROL_DEVICE_LIGHTS (an image from before the app "
                    + "became a privileged app, or an APK installed on its own).";
            return;
        }
        try {
            lights = act.getSystemService(LightsManager.class);
            if (lights != null) {
                for (Light candidate : lights.getLights()) {
                    if (candidate.getType() == Light.LIGHT_TYPE_MICROPHONE) {
                        light = candidate;
                        break;
                    }
                }
            }
        } catch (RuntimeException ex) {
            unavailable = "The lights service refused: " + ex.getMessage();
            return;
        }
        if (light == null) {
            unavailable = "The lights service offers no light to apps (the image may carry the other lights HAL, "
                    + "Q20_LIGHTS_HAL=caf).";
        }
    }

    private void describe() {
        StringBuilder b = new StringBuilder();
        if (unavailable != null) {
            b.append("direct control no\n").append(unavailable).append("\nOnly the notification blink works here.");
        } else {
            b.append("direct control yes (light ").append(light.getId()).append(", LightsManager)");
            b.append("\nLED now ").append(shown());
        }
        if (nm == null) {
            b.append("\nNo notification service.");
        } else {
            b.append("\nnotifications allowed for this app ").append(Ui.yes(nm.areNotificationsEnabled()));
            b.append("\nDo Not Disturb ").append(filterName(nm.getCurrentInterruptionFilter()));
        }
        info.setText(b);
    }

    /** What the lights service says the light shows now, whoever asked for it. */
    private String shown() {
        try {
            int rgb = lights.getLightState(light).getColor() & 0xFFFFFF;
            return rgb == 0 ? "dark" : Ui.f("#%06X", rgb);
        } catch (RuntimeException ex) {
            return "unknown";
        }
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
        if (e.getKeyCode() == KeyEvent.KEYCODE_B && !e.isAltPressed()) {
            if (down(e)) blink();
            return true;
        }
        int d = digit(e);
        if (d < 0 || d > NAMES.length) return false;
        steady(d == 0 ? OFF : d - 1);
        return true;
    }

    /** A colour, or OFF, straight to the light. */
    private void steady(int i) {
        if (nm != null) nm.cancel(NOTE_ID);
        if (i != OFF) picked = i;
        if (unavailable != null) {
            status.setText(i == OFF ? "Off: the notification is taken back."
                    : NAMES[i] + " is kept for the notification blink (B). No direct control: see above.");
            describe();
            return;
        }
        try {
            if (held == null) held = lights.openSession();
            LightsRequest.Builder request = new LightsRequest.Builder();
            if (i == OFF) {
                // No request at all rather than black: black would hold the light dark against a later request.
                request.clearLight(light);
            } else {
                request.addLight(light, new LightState.Builder().setColor(COLORS[i]).build());
            }
            held.requestLights(request.build());
            int now = lights.getLightState(light).getColor() & 0xFFFFFF;
            int want = i == OFF ? 0 : COLORS[i] & 0xFFFFFF;
            if (now == want) {
                status.setText(i == OFF ? "Off · " + Ui.clock(System.currentTimeMillis())
                        : Ui.f("%s (#%06X) set · %s. The LED should be lit now.", NAMES[i], want,
                                Ui.clock(System.currentTimeMillis())));
            } else {
                status.setText(Ui.f("Asked for %s, but the light shows %s: an older request holds it, the camera "
                        + "and microphone indicator of Q20 keys while one of the two is in use.",
                        i == OFF ? "off" : NAMES[i], now == 0 ? "dark" : Ui.f("#%06X", now)));
            }
        } catch (RuntimeException ex) {
            status.setText("Setting the light failed: " + ex.getMessage());
        }
        describe();
    }

    /** The colour last picked as the light of a notification. The system shows it once the screen is off. */
    private void blink() {
        if (nm == null) {
            status.setText("No notification service.");
            return;
        }
        // The light set above outranks the notification light in the HAL: let go of it first.
        release();
        int i = picked;
        try {
            // Taken back first: a new notification, not an update, is what makes the system look at the light again.
            nm.cancel(NOTE_ID);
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
            String off = made != null && !made.shouldShowLights() ? " The channel's light is switched off in Settings." : "";
            status.setText(Ui.f("Notification blink, screen off: %s (#%06X) posted · %s. Now switch the screen off.%s",
                    NAMES[i], COLORS[i] & 0xFFFFFF, Ui.clock(System.currentTimeMillis()), off));
        } catch (RuntimeException ex) {
            status.setText("Posting the notification failed: " + ex.getMessage());
        }
        describe();
    }

    /** Closes the LightsSession: the system drops this screen's request and the light returns to the others. */
    private void release() {
        LightsManager.LightsSession s = held;
        held = null;
        if (s == null) return;
        try {
            s.close();
        } catch (RuntimeException ex) {
            // The system closes it itself when this process goes.
        }
    }

    @Override
    void onPause() {
        // Not in front any more (Home, another app, the screen off): the LED is not this screen's to hold.
        if (held != null) {
            release();
            status.setText("The steady light was let go when the app left the foreground. Pick a colour again.");
        }
    }

    @Override
    void onHide() {
        release();
        if (nm != null) nm.cancel(NOTE_ID);
    }
}
