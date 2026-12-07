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
 */
public class MainActivity extends Activity {
    static final String PREFIX = "persist.q20.key.";
    static final String[] KEYS = {"call", "bb", "end", "back", "click", "mute"};
    static final String[] DEFAULTS = {"dial", "recents", "close", "back", "click", "ringer"};
    static final String[] ACTIONS = {
        "dial", "close", "recents", "home", "back", "menu", "click", "notifications", "assist",
        "callkey", "contacts", "search", "ringer", "mute", "playpause", "none"};

    private String[] mKeyNames;
    private String[] mActionNames;
    private final KeyAdapter mAdapter = new KeyAdapter();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        mKeyNames = getResources().getStringArray(R.array.key_names);
        mActionNames = getResources().getStringArray(R.array.action_names);
        ListView list = new ListView(this);
        list.setAdapter(mAdapter);
        list.setOnItemClickListener((parent, view, position, id) -> pickAction(position));
        setContentView(list);
    }

    @Override
    protected void onResume() {
        super.onResume();
        mAdapter.notifyDataSetChanged();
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
            return KEYS.length;
        }

        @Override
        public Object getItem(int position) {
            return KEYS[position];
        }

        @Override
        public long getItemId(int position) {
            return position;
        }

        @Override
        public View getView(int position, View convertView, ViewGroup parent) {
            View v = convertView != null ? convertView : getLayoutInflater().inflate(
                    android.R.layout.simple_list_item_2, parent, false);
            ((TextView) v.findViewById(android.R.id.text1)).setText(mKeyNames[position]);
            ((TextView) v.findViewById(android.R.id.text2)).setText(describe(position));
            return v;
        }
    }
}
