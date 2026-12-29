// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationManager;
import android.content.Intent;
import android.database.Cursor;
import android.net.ConnectivityManager;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.OpenableColumns;
import android.text.format.Formatter;
import android.view.View;
import android.widget.Button;
import android.widget.ProgressBar;
import android.widget.Switch;
import android.widget.TextView;

import java.io.IOException;

/**
 * Updates Android from a release zip, without a computer: finds the release, has it prepared, and restarts into BB10,
 * which puts it in place. One text, a bar and two buttons; what they are follows from UpdateService and from the status
 * of q20-update.
 */
public class MainActivity extends Activity {
    private static final int CHOOSE = 1;
    /** For the bar: none, or one that only moves. */
    private static final int NO_BAR = -2;
    private static final int MOVING = -1;
    private static final int BATTERY = 30;

    private final Handler mHandler = new Handler(Looper.getMainLooper());
    private final Runnable mTick = new Runnable() {
        @Override
        public void run() {
            show();
            mHandler.postDelayed(this, 500);
        }
    };
    private TextView mInstalled;
    private TextView mText;
    private TextView mNotes;
    private ProgressBar mBar;
    private Button mFirst;
    private Button mSecond;
    private Switch mTell;
    /** A request to q20-update that the user waits for. */
    private boolean mBusy;
    private int mProblem;
    private AlertDialog mOlder;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        mInstalled = findViewById(R.id.installed);
        mText = findViewById(R.id.text);
        mNotes = findViewById(R.id.notes);
        mBar = findViewById(R.id.bar);
        mFirst = findViewById(R.id.first);
        mSecond = findViewById(R.id.second);
        mTell = findViewById(R.id.tell);
        mTell.setChecked(LookJob.on(this));
        mTell.setOnCheckedChangeListener((view, on) -> LookJob.set(this, on));
        LookJob.plan(this);     // after a start of Android it is planned already; what the switch shows has to be true
    }

    @Override
    protected void onResume() {
        super.onResume();
        getSystemService(NotificationManager.class).cancelAll();
        if (waiting()) {
            look();
        }
        mTick.run();
    }

    /**
     * Was the user told of a release that is still to be had? Then it is looked for right away, so that the notification
     * leads to it. Not when there is something to say about that very release, or while another one is under way.
     */
    private boolean waiting() {
        String told = LookJob.told(this);
        if (!Root.able() || mBusy || UpdateService.doing != 0 || UpdateService.found != null
                || !Version.older(Root.release(), told)) {
            return false;
        }
        Root.Status s = Root.status();
        return !s.to.equals(told) && !s.is("working") && !s.is("ready") && !s.is("asked") && !s.is("installed");
    }

    @Override
    protected void onPause() {
        mHandler.removeCallbacks(mTick);
        super.onPause();
    }

    // ---- what there is to see

    private void show() {
        String release = Root.release();
        set(mInstalled, release.isEmpty() ? getString(R.string.installed_unknown) : getString(R.string.installed, release));
        set(mNotes, UpdateService.doing == 0 && UpdateService.found != null ? UpdateService.found.notes : "");
        mTell.setVisibility(Root.able() ? View.VISIBLE : View.GONE);
        if (!Root.able()) {
            screen(getString(R.string.unable), NO_BAR, 0, null, 0, null);
            return;
        }
        Root.Status s = Root.status();
        int doing = UpdateService.doing;
        if (doing != 0 || s.is("working")) {
            // also when only q20-update is still at work, because this app was ended meanwhile
            long done = doing != 0 ? UpdateService.done : s.done;
            long total = doing != 0 ? UpdateService.total : s.total;
            String text = doing != 0 ? getString(doing, UpdateService.about)
                    : getString(s.step.equals("check") ? R.string.rereading : R.string.comparing);
            if (total > 0) {
                text += "\n" + (100 * done / total) + " %";
            }
            screen(text, total > 0 ? (int) (1000 * done / total) : MOVING, doing == R.string.looking ? 0 : R.string.stop, v -> UpdateService.stop(), 0, null);
            return;
        }
        if (mBusy) {
            screen(getString(R.string.starting), MOVING, 0, null, 0, null);
            return;
        }
        if (UpdateService.older) {
            askOlder();
        }
        String problem = problem(s);
        switch (s.state) {
            case "ready":
                set(mNotes, "");
                screen(join(problem, s.note.equals("refused") ? getString(R.string.refused) : "", getString(R.string.ready, s.to)),
                        NO_BAR, R.string.install, v -> install(), R.string.discard, v -> discard());
                return;
            case "asked":
                screen(join(problem, getString(R.string.asked, s.to)), NO_BAR, R.string.restart, v -> restart(),
                        R.string.discard, v -> discard());
                return;
            case "installed":
                screen(getString(R.string.trial, s.to), NO_BAR, 0, null, 0, null);
                return;
            default:
                break;
        }
        Release found = UpdateService.found;
        if (found != null) {
            screen(join(problem, getString(R.string.available, found.name, Formatter.formatShortFileSize(this, found.size))),
                    NO_BAR, R.string.download, v -> download(), R.string.choose, v -> choose());
            return;
        }
        String last = !UpdateService.news ? "" : s.is("done") ? getString(R.string.done, s.from, s.to)
                : s.is("undone") ? getString(R.string.undone, s.to, s.from) : "";
        String hint = UpdateService.newest && problem.isEmpty() ? getString(R.string.newest)
                : last.isEmpty() ? getString(R.string.idle) : "";
        screen(join(problem, last, hint), NO_BAR, R.string.look, v -> look(), R.string.choose, v -> choose());
    }

    private void screen(String text, int bar, int first, View.OnClickListener onFirst, int second, View.OnClickListener onSecond) {
        set(mText, text);
        mBar.setIndeterminate(bar == MOVING);
        mBar.setProgress(Math.max(bar, 0));
        mBar.setVisibility(bar == NO_BAR ? View.GONE : View.VISIBLE);
        button(mFirst, first, onFirst);
        button(mSecond, second, onSecond);
        // the keyboard and the trackpad go by the focus
        if (first != 0 && getCurrentFocus() == null) {
            mFirst.requestFocus();
        }
    }

    /** The screen is made twice a second: only what changes is touched. */
    private static void set(TextView view, String text) {
        if (!text.contentEquals(view.getText())) {
            view.setText(text);
        }
    }

    private void button(Button button, int text, View.OnClickListener click) {
        button.setVisibility(text == 0 ? View.GONE : View.VISIBLE);
        if (text != 0) {
            set(button, getString(text));
        }
        button.setOnClickListener(click);
    }

    private static String join(String... parts) {
        StringBuilder all = new StringBuilder();
        for (String part : parts) {
            if (!part.isEmpty()) {
                all.append(all.length() == 0 ? "" : "\n\n").append(part);
            }
        }
        return all.toString();
    }

    /** What went wrong last: here, or in q20-update. */
    private String problem(Root.Status s) {
        if (mProblem != 0) {
            return getString(mProblem);
        }
        if (UpdateService.problem != 0) {
            return getString(UpdateService.problem, UpdateService.number);
        }
        switch (UpdateService.news ? s.why : "") {
            case "": return "";
            case "package": return getString(R.string.why_package);
            case "device":
            case "flavour": return getString(R.string.why_other);
            case "cert": return getString(R.string.why_cert);
            case "same": return getString(R.string.why_same);
            case "size": return getString(R.string.why_size);
            case "damaged": return getString(R.string.why_damaged);
            case "space": return getString(R.string.why_space, s.need);
            case "stopped": return getString(R.string.stopped);
            case "trial": return getString(R.string.trial, s.to);
            default: return getString(R.string.why_else, s.why);
        }
    }

    // ---- what the buttons do

    private void look() {
        mProblem = 0;
        UpdateService.start(this, UpdateService.LOOK);
        show();
    }

    private void download() {
        mProblem = 0;
        if (!getSystemService(ConnectivityManager.class).isActiveNetworkMetered()) {
            UpdateService.start(this, UpdateService.DOWNLOAD);
            show();
            return;
        }
        String size = Formatter.formatShortFileSize(this, UpdateService.found.size);
        new AlertDialog.Builder(this)
                .setMessage(getString(R.string.metered, size))
                .setPositiveButton(R.string.download, (dialog, which) -> {
                    UpdateService.start(this, UpdateService.DOWNLOAD);
                    show();
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void choose() {
        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("application/zip"), CHOOSE);
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request != CHOOSE || result != RESULT_OK || data == null || data.getData() == null) {
            return;
        }
        Uri uri = data.getData();
        mProblem = 0;
        long size = 0;
        try (Cursor c = getContentResolver().query(uri, new String[] {OpenableColumns.SIZE}, null, null, null)) {
            if (c != null && c.moveToFirst() && !c.isNull(0)) {
                size = c.getLong(0);
            }
            // opened here: the permission for the file is this activity's
            UpdateService.source = getContentResolver().openInputStream(uri);
        } catch (IOException | RuntimeException e) {
            mProblem = R.string.no_file;
            return;
        }
        UpdateService.sourceSize = size;
        UpdateService.start(this, UpdateService.COPY);
    }

    /** An older release is installed only when the user wants that. */
    private void askOlder() {
        if (mOlder != null && mOlder.isShowing()) {
            return;
        }
        mOlder = new AlertDialog.Builder(this)
                .setMessage(getString(R.string.older, Root.packaged(), Root.release()))
                .setPositiveButton(R.string.go_on, (dialog, which) -> {
                    UpdateService.older = false;
                    UpdateService.start(this, UpdateService.PREPARE);
                })
                .setNegativeButton(R.string.discard, (dialog, which) -> {
                    UpdateService.older = false;
                    discard();
                })
                .setCancelable(false)
                .show();
    }

    private void install() {
        BatteryManager battery = getSystemService(BatteryManager.class);
        if (battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) < BATTERY && !battery.isCharging()) {
            mProblem = R.string.battery;
            show();
            return;
        }
        // BB10 comes up first, and behind its lock screen the update waits for somebody who does not know that
        new AlertDialog.Builder(this)
                .setTitle(R.string.unlock_title)
                .setMessage(R.string.unlock)
                .setPositiveButton(R.string.restart, (dialog, which) -> ask("install", this::restart))
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void discard() {
        UpdateService.found = null;
        UpdateService.newest = false;
        ask("clear", null);
    }

    private void restart() {
        getSystemService(PowerManager.class).reboot(null);
    }

    private void ask(String what, Runnable then) {
        mBusy = true;
        mProblem = 0;
        UpdateService.problem = 0;
        UpdateService.news = true;
        show();
        new Thread(() -> {
            Root.Status s = null;
            try {
                s = Root.ask(what);
            } catch (IOException e) {
                // no answer: said below
            }
            Root.Status answer = s;
            runOnUiThread(() -> {
                mBusy = false;
                if (answer == null) {
                    mProblem = R.string.no_answer;
                } else if (answer.why.isEmpty() && then != null) {
                    then.run();
                }
                show();
            });
        }, "ask").start();
    }
}
