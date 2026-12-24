// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** A release published on GitHub: its zip for this phone. */
final class Release {
    private static final String LIST = "https://api.github.com/repos/giannoccarol/bb2droid/releases?per_page=20";
    /** tools/release/package.py names the zips so. The end says that it is signed with the public AOSP test keys. */
    private static final Pattern ZIP =
            Pattern.compile("bb2droid-classic-(\\d+\\.\\d+\\.\\d+(?:-[a-z0-9]+)?)-([a-z]+)(-test-keys)?\\.zip");
    private static final int MOST = 4 << 20;

    String name;
    String url;
    /** Lower-case hex, or empty when GitHub does not say it. */
    String sha256;
    String notes;
    long size;

    /** The newest release of this kind, or null when there is none. */
    static Release newest(String flavour, boolean testKeys) throws IOException {
        HttpURLConnection link = open(LIST);
        try {
            link.setRequestProperty("Accept", "application/vnd.github+json");
            if (link.getResponseCode() != HttpURLConnection.HTTP_OK) {
                throw new IOException("HTTP " + link.getResponseCode());
            }
            return newest(new JSONArray(text(link.getInputStream())), flavour, testKeys);
        } catch (JSONException e) {
            throw new IOException(e);
        } finally {
            link.disconnect();
        }
    }

    private static Release newest(JSONArray releases, String flavour, boolean testKeys) throws JSONException {
        Release best = null;
        for (int i = 0; i < releases.length(); i++) {
            JSONObject release = releases.getJSONObject(i);
            if (release.optBoolean("draft") || release.optBoolean("prerelease")) {
                continue;
            }
            JSONArray assets = release.getJSONArray("assets");
            for (int k = 0; k < assets.length(); k++) {
                JSONObject asset = assets.getJSONObject(k);
                Matcher m = ZIP.matcher(asset.getString("name"));
                if (!m.matches() || !m.group(2).equals(flavour) || (m.group(3) != null) != testKeys
                        || Version.of(m.group(1)) == null || (best != null && !Version.older(best.name, m.group(1)))) {
                    continue;
                }
                best = new Release();
                best.name = m.group(1);
                best.url = asset.getString("browser_download_url");
                best.size = asset.getLong("size");
                String digest = asset.optString("digest");
                best.sha256 = digest.matches("sha256:[0-9a-f]{64}") ? digest.substring(7) : "";
                best.notes = plain(release.optString("body"));
            }
        }
        return best;
    }

    static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection link = (HttpURLConnection) new URL(url).openConnection();
        link.setConnectTimeout(20000);
        link.setReadTimeout(30000);
        link.setRequestProperty("User-Agent", "bb2droid-updater");
        return link;
    }

    private static String text(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        for (int n; (n = in.read(buffer)) > 0; ) {
            out.write(buffer, 0, n);
            if (out.size() > MOST) {
                throw new IOException("too long");
            }
        }
        return out.toString("UTF-8");
    }

    /** The notes are Markdown: without its signs they can be read as they are. */
    static String plain(String text) {
        return text.replace("\r", "")
                .replaceAll("!?\\[([^\\]]*)\\]\\([^)]*\\)", "$1")
                .replaceAll("(?m)^#+ *", "")
                .replaceAll("(?m)^( *)[*-] ", "$1\u2022 ")
                .replaceAll("[*`]", "")
                .replaceAll("\n{3,}", "\n\n")
                .trim();
    }
}
