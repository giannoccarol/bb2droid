// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.util.Log;

import java.io.IOException;

/**
 * Looks for a newer release once a day and says so in a notification, once for each release. It downloads nothing. The
 * switch in the activity turns it off, and then no connection is made any more.
 */
public class LookJob extends JobService {
    private static final String TAG = "q20-updater";
    /** The numbers of the jobs are shared by everything that runs as the system user, the system itself included. */
    private static final int JOB = 0x71323075;
    private static final long HOUR = 3600 * 1000L;
    private static final long DAY = 24 * HOUR;
    private static final String CHANNEL = "release";
    /** UpdateService has the 1. */
    private static final int NOTE = 2;

    /** After every start of Android: the first time it plans the job, later it finds it there. */
    public static class Boot extends BroadcastReceiver {
        @Override
        public void onReceive(Context context, Intent intent) {
            plan(context);
        }
    }

    // ---- what the user set, and the release the user knows of

    private static SharedPreferences kept(Context context) {
        return context.getSharedPreferences("look", Context.MODE_PRIVATE);
    }

    static boolean on(Context context) {
        return kept(context).getBoolean("on", true);
    }

    static void set(Context context, boolean on) {
        kept(context).edit().putBoolean("on", on).apply();
        plan(context);
    }

    /** The newest release the user was told of, here or in the activity; empty when there was none. */
    static String told(Context context) {
        return kept(context).getString("told", "");
    }

    static void tell(Context context, String release) {
        kept(context).edit().putString("told", release).apply();
    }

    // ---- the job

    static void plan(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        if (!on(context)) {
            jobs.cancel(JOB);
        } else if (jobs.getPendingJob(JOB) == null) {
            // it is kept over a restart, so that restarting the phone does not mean looking again
            jobs.schedule(new JobInfo.Builder(JOB, new ComponentName(context, LookJob.class))
                    .setPeriodic(DAY)
                    .setPersisted(true)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_NOT_ROAMING)
                    .setRequiresBatteryNotLow(true)
                    .setBackoffCriteria(HOUR, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                    .build());
        }
    }

    @Override
    public boolean onStartJob(JobParameters job) {
        if (!Root.able()) {
            return false;       // nothing this app could install
        }
        new Thread(() -> {
            boolean again = false;
            try {
                look();
            } catch (IOException | RuntimeException e) {
                Log.w(TAG, "look", e);
                again = true;
            }
            jobFinished(job, again);
        }, "look").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters job) {
        return true;
    }

    private void look() throws IOException {
        Release release = Release.newest(Root.flavour(), Root.testKeys(this));
        if (release == null || !Version.older(Root.release(), release.name)) {
            return;
        }
        String told = told(this);
        if (!on(this) || !told.isEmpty() && !Version.older(told, release.name)) {
            return;
        }
        NotificationManager notes = getSystemService(NotificationManager.class);
        // LOW: it is there, but it makes no sound, whatever time of the night the job runs
        notes.createNotificationChannel(
                new NotificationChannel(CHANNEL, getString(R.string.releases), NotificationManager.IMPORTANCE_LOW));
        notes.notify(NOTE, new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_note)
                .setContentTitle(getString(R.string.app_name))
                .setContentText(getString(R.string.new_note, release.name))
                .setAutoCancel(true)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                        PendingIntent.FLAG_IMMUTABLE))
                .build());
        tell(this, release.name);
    }
}
