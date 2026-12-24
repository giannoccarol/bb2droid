// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.SystemClock;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.Reader;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Enumeration;
import java.util.Random;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** q20-update, which does the work as root: what the app asks of it and what it answers (the top of q20-update.cpp). */
final class Root {
    private static final File FOLDER = new File("/data/q20-update");
    /** The app's own folder. */
    static final File APP = new File(FOLDER, "app");
    static final File PACKAGE = new File(APP, "package.zip");
    private static final File STOP = new File(APP, "stop");
    /** SHA-256 of the public AOSP test certificate of the platform: the published releases are signed with it. */
    private static final String TEST_KEYS = "c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8";

    private Root() {}

    /** The file status. */
    static final class Status {
        String state = "none";
        String from = "";
        String to = "";
        String why = "";
        String note = "";
        String request = "";
        String step = "";
        long done;
        long total;
        long need;

        boolean is(String word) {
            return state.equals(word);
        }
    }

    static Status status() {
        Status s = new Status();
        try (BufferedReader in = new BufferedReader(new FileReader(new File(FOLDER, "status")))) {
            for (String line; (line = in.readLine()) != null; ) {
                String[] w = line.split(" ");
                if (w.length < 2) {
                    continue;
                }
                switch (w[0]) {
                    case "state": s.state = w[1]; break;
                    case "from": s.from = w[1]; break;
                    case "to": s.to = w[1]; break;
                    case "why": s.why = w[1]; break;
                    case "note": s.note = w[1]; break;
                    case "request": s.request = w[1]; break;
                    case "need": s.need = Long.parseLong(w[1]); break;
                    case "step":
                        if (w.length == 4) {
                            s.step = w[1];
                            s.done = Long.parseLong(w[2]);
                            s.total = Long.parseLong(w[3]);
                        }
                        break;
                    default: break;
                }
            }
        } catch (IOException | NumberFormatException e) {
            return new Status();    // no update was ever prepared here
        }
        // it does not say so itself when it was stopped from outside
        if (s.is("working") && !running()) {
            s.state = "failed";
            s.why = "stopped";
        }
        return s;
    }

    static boolean running() {
        return Props.get("init.svc.q20-update").equals("running");
    }

    /** Gives q20-update a request and waits until it has taken it. Its status when it is done, or at work. */
    static Status ask(String what) throws IOException {
        // the number: up to 13 digits, not the last one again
        String id = Long.toString(1 + new Random().nextInt(Integer.MAX_VALUE - 1));
        STOP.delete();
        File fresh = new File(APP, "request.new");
        try (FileOutputStream out = new FileOutputStream(fresh)) {
            out.write((id + " " + what + "\n").getBytes("US-ASCII"));
            out.getFD().sync();
        }
        if (!fresh.renameTo(new File(APP, "request")) || !Props.set("sys.q20.update", id)) {
            throw new IOException("request");
        }
        for (long end = SystemClock.elapsedRealtime() + 30000; SystemClock.elapsedRealtime() < end; SystemClock.sleep(200)) {
            Status s = status();
            if (s.request.equals(id)) {
                return s;
            }
        }
        throw new IOException("no answer from q20-update");
    }

    /** Asks it to give up what it is doing. */
    static void stop() {
        try {
            new FileOutputStream(STOP).close();
        } catch (IOException e) {
            // then it goes on, and the user sees that
        }
    }

    // ---- what is installed (q20-boot.sh, marker check)

    static String release() {
        return Props.get("vendor.q20.release");
    }

    static String flavour() {
        return Props.get("vendor.q20.flavour");
    }

    /** Android on the internal storage, with a BB10 side that takes updates. */
    static boolean able() {
        return Props.get("vendor.q20.marker").equals("ready") && Props.get("vendor.q20.update").equals("1")
                && !release().isEmpty() && APP.isDirectory();
    }

    /** SHA-256 of the certificate this system is signed with. */
    static String certificate(Context context) {
        try {
            PackageInfo info = context.getPackageManager()
                    .getPackageInfo("android", PackageManager.GET_SIGNING_CERTIFICATES);
            return hex(sha256().digest(info.signingInfo.getApkContentsSigners()[0].toByteArray()));
        } catch (PackageManager.NameNotFoundException e) {
            return "";
        }
    }

    static boolean testKeys(Context context) {
        return certificate(context).equals(TEST_KEYS);
    }

    static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte b : data) {
            text.append(String.format("%02x", b));
        }
        return text.toString();
    }

    /** The release in app/package.zip, or null when it is none that Android can install. q20-update looks closer. */
    static String packaged() {
        try (ZipFile zip = new ZipFile(PACKAGE)) {
            for (Enumeration<? extends ZipEntry> e = zip.entries(); e.hasMoreElements(); ) {
                ZipEntry entry = e.nextElement();
                if (!entry.getName().matches("[^/]+/android-update\\.txt") || entry.getSize() > 1 << 16) {
                    continue;
                }
                try (Reader r = new InputStreamReader(zip.getInputStream(entry), "US-ASCII");
                        BufferedReader in = new BufferedReader(r)) {
                    for (String line; (line = in.readLine()) != null; ) {
                        String[] w = line.split(" ");
                        if (w.length == 3 && w[0].equals("release")) {
                            return w[1];
                        }
                    }
                }
            }
        } catch (IOException e) {
            // no zip
        }
        return null;
    }
}
