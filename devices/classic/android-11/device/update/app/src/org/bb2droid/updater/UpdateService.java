// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.net.wifi.WifiManager;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.Arrays;

/**
 * The long work, in the foreground so that it goes on with the screen off: gets the package (from GitHub or from a file
 * the user chose) and has q20-update prepare it. What it is doing is in the static fields; the activity looks at them.
 */
public class UpdateService extends Service {
    static final String LOOK = "look";
    static final String DOWNLOAD = "download";
    static final String COPY = "copy";
    static final String PREPARE = "prepare";
    private static final String TAG = "q20-updater";
    private static final String CHANNEL = "update";
    private static final int NOTE = 1;
    private static final int TRIES = 6;
    /** What stays free for Android, and what the changed parts of a release need (measured: up to 470 MiB). */
    private static final long SPARE = 128L << 20;
    private static final long PARTS = 480L << 20;

    /** What it is doing: a text, or 0 when it is doing nothing. */
    static volatile int doing;
    static volatile String about = "";
    static volatile long done;
    static volatile long total;
    /** Why it stopped: a text with one number at most, or 0. */
    static volatile int problem;
    static volatile long number;
    /** A newer release, once looked for. */
    static volatile Release found;
    /** Looked, and there is none. */
    static volatile boolean newest;
    /** The file that was chosen is an older release: the user has to agree. */
    static volatile boolean older;
    /** Is what q20-update said last still of interest? Not after the user has gone on to something else. */
    static volatile boolean news = true;
    /** The file the activity opened, for COPY, and its length or 0. */
    static InputStream source;
    static long sourceSize;
    private static volatile boolean sStop;

    /** A reason the user can understand. */
    private static final class Trouble extends IOException {
        final int text;
        final long number;

        Trouble(int text, long number) {
            this.text = text;
            this.number = number;
        }
    }

    static void start(Context context, String what) {
        sStop = false;
        problem = 0;
        news = false;
        doing = what.equals(LOOK) ? R.string.looking : R.string.starting;
        about = "";
        done = 0;
        total = 0;
        context.startForegroundService(new Intent(context, UpdateService.class).setAction(what));
    }

    static void stop() {
        sStop = true;
        if (Root.status().is("working")) {
            Root.stop();
        }
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        String what = intent == null ? "" : String.valueOf(intent.getAction());
        NotificationManager notes = getSystemService(NotificationManager.class);
        NotificationChannel channel =
                new NotificationChannel(CHANNEL, getString(R.string.app_name), NotificationManager.IMPORTANCE_LOW);
        notes.createNotificationChannel(channel);
        startForeground(NOTE, note());
        new Thread(() -> {
            PowerManager.WakeLock awake =
                    getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "q20updater:work");
            WifiManager.WifiLock wifi = getApplicationContext().getSystemService(WifiManager.class)
                    .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "q20updater:work");
            awake.acquire(2 * 3600 * 1000L);
            wifi.acquire();
            try {
                work(what);
            } catch (Trouble e) {
                number = e.number;
                problem = e.text;
            } catch (IOException | RuntimeException e) {
                Log.w(TAG, what, e);
                problem = sStop ? R.string.stopped : what.equals(LOOK) || what.equals(DOWNLOAD)
                        ? R.string.no_connection : R.string.no_file;
            } finally {
                doing = 0;
                wifi.release();
                awake.release();
                stopForeground(true);
                if (Root.status().is("ready")) {
                    notes.notify(NOTE, note());
                }
                stopSelf(id);
            }
        }, "work").start();
        return START_NOT_STICKY;
    }

    private Notification note() {
        boolean ready = doing == 0;
        Notification.Builder note = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(ready ? android.R.drawable.stat_sys_download_done : android.R.drawable.stat_sys_download)
                .setContentTitle(getString(R.string.app_name))
                .setContentText(ready ? getString(R.string.ready_note, Root.status().to) : getString(doing, about))
                .setAutoCancel(ready)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                        PendingIntent.FLAG_IMMUTABLE));
        if (total > 0) {
            note.setProgress(100, (int) (100 * done / total), false);
        }
        return note.build();
    }

    /** Another step: what the screen and the notification say. */
    private void step(int text, String of, long all) {
        about = of;
        done = 0;
        total = all;
        doing = text;
        getSystemService(NotificationManager.class).notify(NOTE, note());
    }

    private void work(String what) throws IOException {
        switch (what) {
            case LOOK:
                Release release = Release.newest(Root.flavour(), Root.testKeys(this));
                found = release != null && Version.older(Root.release(), release.name) ? release : null;
                newest = found == null;
                if (found != null) {
                    LookJob.tell(this, found.name);     // no notification for what is on the screen
                }
                return;
            case DOWNLOAD:
                download(found);
                break;
            case COPY:
                copy();
                String name = Root.packaged();
                older = name != null && Version.older(name, Root.release());
                if (older) {
                    return;     // the activity asks, then PREPARE
                }
                break;
            case PREPARE:
                break;
            default:
                return;
        }
        prepare();
    }

    private void room(long bytes) throws Trouble {
        long missing = bytes + SPARE - Root.APP.getUsableSpace();
        if (missing > 0) {
            throw new Trouble(R.string.why_space, (missing >> 20) + 1);
        }
    }

    // ---- the package

    private void download(Release release) throws IOException {
        step(R.string.downloading, release.name, release.size);
        File part = new File(Root.APP, "package.part");
        File of = new File(Root.APP, "package.of");
        // a download that was cut short goes on when it is of the same file, and a complete one is not repeated
        byte[] mark = (release.url + " " + release.size + " " + release.sha256).getBytes(StandardCharsets.UTF_8);
        boolean same = of.exists() && Arrays.equals(Files.readAllBytes(of.toPath()), mark);
        if (same && Root.PACKAGE.length() == release.size) {
            return;
        }
        if (!same || part.length() > release.size) {
            part.delete();
            Files.write(of.toPath(), mark);
        }
        Root.PACKAGE.delete();
        room(release.size - part.length() + PARTS);
        MessageDigest sum = Root.sha256();
        byte[] buffer = new byte[1 << 17];
        try (FileOutputStream out = new FileOutputStream(part, true)) {
            try (FileInputStream in = new FileInputStream(part)) {
                for (int n; (n = in.read(buffer)) > 0; done += n) {
                    sum.update(buffer, 0, n);
                    check();
                }
            }
            for (int left = TRIES; done < release.size; ) {
                long before = done;
                try {
                    fetch(release, out, sum, buffer);
                } catch (IOException e) {
                    check();
                    left = done > before ? TRIES : left - 1;
                    if (left == 0) {
                        throw e;
                    }
                    Log.w(TAG, "download at " + done, e);
                    SystemClock.sleep(3000);
                }
            }
            out.getFD().sync();
        }
        if (!release.sha256.isEmpty() && !Root.hex(sum.digest()).equals(release.sha256)) {
            part.delete();
            throw new Trouble(R.string.why_damaged, 0);
        }
        if (!part.renameTo(Root.PACKAGE)) {
            throw new IOException("rename");
        }
    }

    /** From where the file ends, as far as the connection goes. */
    private void fetch(Release release, FileOutputStream out, MessageDigest sum, byte[] buffer) throws IOException {
        HttpURLConnection link = Release.open(release.url);
        try {
            if (done > 0) {
                link.setRequestProperty("Range", "bytes=" + done + "-");
            }
            int code = link.getResponseCode();
            String range = link.getHeaderField("Content-Range");
            if (done > 0 && code == HttpURLConnection.HTTP_OK) {
                // it sends the whole file again
                out.getChannel().truncate(0);
                sum.reset();
                done = 0;
            } else if (done > 0 ? code != HttpURLConnection.HTTP_PARTIAL || range == null
                    || !range.startsWith("bytes " + done + "-") : code != HttpURLConnection.HTTP_OK) {
                throw new IOException("HTTP " + code + " " + range);
            }
            try (InputStream in = link.getInputStream()) {
                for (int n; done < release.size && (n = in.read(buffer)) > 0; done += n) {
                    n = (int) Math.min(n, release.size - done);
                    out.write(buffer, 0, n);
                    sum.update(buffer, 0, n);
                    check();
                }
            }
            if (done < release.size) {
                throw new IOException("cut short");
            }
        } finally {
            link.disconnect();
        }
    }

    private void copy() throws IOException {
        step(R.string.copying, "", sourceSize);
        File part = new File(Root.APP, "package.part");
        new File(Root.APP, "package.of").delete();
        part.delete();
        Root.PACKAGE.delete();
        room(sourceSize + PARTS);
        byte[] buffer = new byte[1 << 17];
        try (InputStream in = source; FileOutputStream out = new FileOutputStream(part)) {
            for (int n; (n = in.read(buffer)) > 0; done += n) {
                out.write(buffer, 0, n);
                check();
            }
            out.getFD().sync();
        } catch (IOException e) {
            part.delete();
            throw e;
        } finally {
            source = null;
        }
        if (!part.renameTo(Root.PACKAGE)) {
            throw new IOException("rename");
        }
    }

    private static void check() throws IOException {
        if (sStop) {
            throw new IOException("stopped");
        }
    }

    // ---- the parts of it that change

    private void prepare() throws IOException {
        step(R.string.comparing, "", 0);
        news = true;
        Root.Status s;
        try {
            s = Root.ask("prepare " + Root.certificate(this));
        } catch (IOException e) {
            Log.w(TAG, "prepare", e);
            throw new Trouble(R.string.no_answer, 0);
        }
        for (int i = 0; s.is("working"); i++) {
            SystemClock.sleep(500);
            s = Root.status();
            done = s.done;
            total = s.total;
            int text = s.step.equals("check") ? R.string.rereading : R.string.comparing;
            if (text != doing) {
                step(text, "", s.total);
            } else if (i % 4 == 0) {
                getSystemService(NotificationManager.class).notify(NOTE, note());
            }
        }
        // the rest is in the status file, for the activity. A damaged file is of no use to anyone
        if (s.why.equals("damaged") || s.why.equals("package")) {
            Root.PACKAGE.delete();
        }
    }
}
