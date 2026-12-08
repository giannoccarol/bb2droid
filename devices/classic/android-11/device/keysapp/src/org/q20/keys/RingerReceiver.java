// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.keys;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.media.AudioManager;
import android.os.Vibrator;
import android.widget.Toast;

import java.lang.reflect.Method;

/**
 * Cycles the ringer mode: sound → vibrate → silent → sound. Without a vibrator: sound ↔ silent.
 * Called by the action "ringer" of /vendor/bin/q20-keys.sh. Result code = 10 + new mode (10 silent, 11 vibrate,
 * 12 sound). Changes the "internal" mode that the volume panel uses (AudioService.setRingerModeInternal). Silent in
 * the public API setRingerMode is a different thing: it turns on Do Not Disturb.
 */
public class RingerReceiver extends BroadcastReceiver {
    static final String ACTION = "org.q20.keys.action.CYCLE_RINGER";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !ACTION.equals(intent.getAction())) {
            return;
        }
        AudioManager am = context.getSystemService(AudioManager.class);
        Vibrator vib = context.getSystemService(Vibrator.class);
        boolean hasVibrator = vib != null && vib.hasVibrator();

        int cur = getInternal(am);
        int next;
        if (cur == AudioManager.RINGER_MODE_NORMAL) {
            next = hasVibrator ? AudioManager.RINGER_MODE_VIBRATE : AudioManager.RINGER_MODE_SILENT;
        } else if (cur == AudioManager.RINGER_MODE_VIBRATE) {
            next = AudioManager.RINGER_MODE_SILENT;
        } else {
            next = AudioManager.RINGER_MODE_NORMAL;
        }
        setInternal(am, next);
        int now = getInternal(am);

        // Show the volume panel (ringer row and mode icon) and also say it in text.
        try {
            am.adjustStreamVolume(AudioManager.STREAM_RING, AudioManager.ADJUST_SAME,
                    AudioManager.FLAG_SHOW_UI);
        } catch (RuntimeException e) {
            // The toast is shown even if the panel is not.
        }
        int text = now == AudioManager.RINGER_MODE_NORMAL ? R.string.ringer_normal
                : now == AudioManager.RINGER_MODE_VIBRATE ? R.string.ringer_vibrate
                : R.string.ringer_silent;
        Toast.makeText(context.getApplicationContext(), text, Toast.LENGTH_SHORT).show();
        setResultCode(10 + now);
    }

    private static int getInternal(AudioManager am) {
        try {
            Method m = AudioManager.class.getMethod("getRingerModeInternal");
            return (Integer) m.invoke(am);
        } catch (Exception e) {
            return am.getRingerMode();
        }
    }

    private static void setInternal(AudioManager am, int mode) {
        try {
            Method m = AudioManager.class.getMethod("setRingerModeInternal", int.class);
            m.invoke(am, mode);
        } catch (Exception e) {
            am.setRingerMode(mode);
        }
    }
}
