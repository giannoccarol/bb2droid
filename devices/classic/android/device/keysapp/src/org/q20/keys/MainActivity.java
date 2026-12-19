// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.keys;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Chooses what the six special keys do. The value goes to the property persist.q20.key.<key> (meaning and
 * validation of the values: /vendor/bin/q20-keys.sh). An empty property means the script's default for that key.
 * DEFAULTS here is a copy of those defaults, for display.
 *
 * Below the keys, two rows for the trackpad: its mode (arrow keys or a pointer) and, for keys mode, how far a
 * finger moves for one step. They go to persist.q20.trackpad.mode and persist.q20.trackpad.threshold, which the
 * same script carries to the kernel at once (q20-keys.sh trackpad); no restart is needed.
 *
 * Then two rows for the LED while the camera or the microphone is in use (Indicator): on or off each, in
 * persist.q20.led.camera and persist.q20.led.mic.
 */
public class MainActivity extends Activity {
    static final String PREFIX = "persist.q20.key.";
    static final String[] KEYS = {"call", "bb", "end", "back", "click", "mute"};
    static final String[] DEFAULTS = {"dial", "recents", "close", "back", "click", "ringer"};
    static final String[] ACTIONS = {
        "dial", "close", "recents", "home", "back", "menu", "click", "notifications", "assist",
        "callkey", "contacts", "search", "ringer", "mute", "playpause", "none"};

    static final String TRACKPAD_MODE = "persist.q20.trackpad.mode";
    static final String[] TRACKPAD_MODES = {"keys", "pointer"};
    static final String TRACKPAD_THRESHOLD = "persist.q20.trackpad.threshold";
    /** Counts of motion for one arrow key; 26 is the kernel's and the script's default. */
    static final String[] TRACKPAD_THRESHOLDS = {"10", "18", "26", "40", "60"};
    static final int TRACKPAD_THRESHOLD_DEFAULT = 2;
    /** Rows after the keys. */
    static final int ROW_MODE = KEYS.length;
    static final int ROW_THRESHOLD = KEYS.length + 1;
    /** Then the LED while the camera or the microphone is in use: Indicator.PROP_CAMERA, PROP_MIC. */
    static final int ROW_LED_CAMERA = KEYS.length + 2;
    static final int ROW_LED_MIC = KEYS.length + 3;
    static final int ROWS = KEYS.length + 4;

    private String[] mKeyNames;
    private String[] mActionNames;
    private String[] mTrackpadRows;
    private String[] mTrackpadModes;
    private String[] mTrackpadThresholds;
    private String[] mLedRows;
    private String[] mLedSwitches;
    private final KeyAdapter mAdapter = new KeyAdapter();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        mKeyNames = getResources().getStringArray(R.array.key_names);
        mActionNames = getResources().getStringArray(R.array.action_names);
        mTrackpadRows = getResources().getStringArray(R.array.trackpad_rows);
        mTrackpadModes = getResources().getStringArray(R.array.trackpad_mode_names);
        mTrackpadThresholds = getResources().getStringArray(R.array.trackpad_threshold_names);
        mLedRows = getResources().getStringArray(R.array.led_rows);
        mLedSwitches = getResources().getStringArray(R.array.led_switch_names);
        ListView list = new ListView(this);
        list.setAdapter(mAdapter);
        list.setOnItemClickListener((parent, view, position, id) -> {
            if (position == ROW_MODE) {
                pickTrackpad(mTrackpadRows[0], TRACKPAD_MODE, TRACKPAD_MODES, mTrackpadModes);
            } else if (position == ROW_THRESHOLD) {
                pickTrackpad(mTrackpadRows[1], TRACKPAD_THRESHOLD, TRACKPAD_THRESHOLDS, mTrackpadThresholds);
            } else if (position == ROW_LED_CAMERA) {
                pickTrackpad(mLedRows[0], Indicator.PROP_CAMERA, Indicator.SWITCHES, mLedSwitches);
            } else if (position == ROW_LED_MIC) {
                pickTrackpad(mLedRows[1], Indicator.PROP_MIC, Indicator.SWITCHES, mLedSwitches);
            } else {
                pickAction(position);
            }
        });
        setContentView(list);
    }

    @Override
    protected void onResume() {
        super.onResume();
        mAdapter.notifyDataSetChanged();
    }

    /** The name of the value a trackpad or LED property has; an empty property is the entry {@code byDefault}. */
    private String describeTrackpad(String property, String[] values, String[] names, int byDefault) {
        String v = Props.get(property);
        if (v.isEmpty()) {
            return getString(R.string.default_suffix, names[byDefault]);
        }
        for (int i = 0; i < values.length; i++) {
            if (values[i].equals(v)) {
                return names[i];
            }
        }
        return v;   // a value set from a shell is shown as it is
    }

    /** A choice among the values of one trackpad or LED property. */
    private void pickTrackpad(String title, final String property, final String[] values, String[] names) {
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setItems(names, (dialog, which) -> {
                    if (!Props.set(property, values[which])) {
                        Toast.makeText(this, R.string.set_failed, Toast.LENGTH_LONG).show();
                    }
                    Indicator.refresh();
                    mAdapter.notifyDataSetChanged();
                })
                .show();
    }

    private String describe(int key) {
        String v = Props.get(PREFIX + KEYS[key]);
        if (v.isEmpty()) {
            return getString(R.string.default_suffix, label(DEFAULTS[key]));
        }
        return label(v);
    }

    private String label(String value) {
        for (int i = 0; i < ACTIONS.length; i++) {
            if (ACTIONS[i].equals(value)) {
                return mActionNames[i];
            }
        }
        if (value.startsWith("app:")) {
            String pkg = value.substring(4);
            try {
                PackageManager pm = getPackageManager();
                return pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString();
            } catch (PackageManager.NameNotFoundException e) {
                return value;
            }
        }
        return value;   // a value set from a shell, such as keycode:N, is shown as it is
    }

    private void pickAction(final int key) {
        new AlertDialog.Builder(this)
                .setTitle(mKeyNames[key])
                .setItems(mActionNames, (dialog, which) -> {
                    if (which < ACTIONS.length) {
                        save(key, ACTIONS[which]);
                    } else if (which == ACTIONS.length) {
                        pickApp(key);
                    } else {
                        save(key, "");
                    }
                })
                .show();
    }

    private void pickApp(final int key) {
        final PackageManager pm = getPackageManager();
        Intent launcher = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        final List<String[]> apps = new ArrayList<>();   // {label, package}
        for (ResolveInfo ri : pm.queryIntentActivities(launcher, 0)) {
            String pkg = ri.activityInfo.packageName;
            // only the package-name characters q20-keys.sh accepts (letters, digits, dot, underscore)
            if (!pkg.matches("[A-Za-z0-9._]+")) {
                continue;
            }
            boolean seen = false;
            for (String[] a : apps) {
                if (a[1].equals(pkg)) {
                    seen = true;
                    break;
                }
            }
            if (!seen) {
                apps.add(new String[] {String.valueOf(ri.loadLabel(pm)), pkg});
            }
        }
        Collections.sort(apps, (a, b) -> a[0].compareToIgnoreCase(b[0]));
        String[] names = new String[apps.size()];
        for (int i = 0; i < names.length; i++) {
            names[i] = apps.get(i)[0];
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.pick_app)
                .setItems(names, (dialog, which) -> save(key, "app:" + apps.get(which)[1]))
                .show();
    }

    private void save(int key, String value) {
        if (!Props.set(PREFIX + KEYS[key], value)) {
            Toast.makeText(this, R.string.set_failed, Toast.LENGTH_LONG).show();
        }
        mAdapter.notifyDataSetChanged();
    }

    private final class KeyAdapter extends BaseAdapter {
        @Override
        public int getCount() {
            return ROWS;
        }

        @Override
        public Object getItem(int position) {
            return position < KEYS.length ? KEYS[position]
                    : position < ROW_LED_CAMERA ? mTrackpadRows[position - ROW_MODE] : mLedRows[position - ROW_LED_CAMERA];
        }

        @Override
        public long getItemId(int position) {
            return position;
        }

        @Override
        public View getView(int position, View convertView, ViewGroup parent) {
            View v = convertView != null ? convertView : getLayoutInflater().inflate(
                    android.R.layout.simple_list_item_2, parent, false);
            String title;
            String value;
            if (position == ROW_MODE) {
                title = mTrackpadRows[0];
                value = describeTrackpad(TRACKPAD_MODE, TRACKPAD_MODES, mTrackpadModes, 0);
            } else if (position == ROW_THRESHOLD) {
                title = mTrackpadRows[1];
                value = describeTrackpad(TRACKPAD_THRESHOLD, TRACKPAD_THRESHOLDS, mTrackpadThresholds,
                        TRACKPAD_THRESHOLD_DEFAULT);
            } else if (position == ROW_LED_CAMERA) {
                title = mLedRows[0];
                value = describeTrackpad(Indicator.PROP_CAMERA, Indicator.SWITCHES, mLedSwitches, 0);
            } else if (position == ROW_LED_MIC) {
                title = mLedRows[1];
                value = describeTrackpad(Indicator.PROP_MIC, Indicator.SWITCHES, mLedSwitches, 0);
            } else {
                title = mKeyNames[position];
                value = describe(position);
            }
            ((TextView) v.findViewById(android.R.id.text1)).setText(title);
            ((TextView) v.findViewById(android.R.id.text2)).setText(value);
            return v;
        }
    }
}
