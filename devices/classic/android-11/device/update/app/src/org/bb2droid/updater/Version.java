// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** The name of a release: 0.3.7-testkeys, or 0.3.7-testkeysrc2 for a candidate, which comes before it. */
final class Version implements Comparable<Version> {
    private static final Pattern FORM =
            Pattern.compile("(\\d{1,6})\\.(\\d{1,6})\\.(\\d{1,6})(?:-([a-z]*?)(?:rc(\\d{1,6}))?)?");
    private final int[] mParts = new int[4];

    /** null when this is no name of a release. */
    static Version of(String name) {
        Matcher m = FORM.matcher(name);
        if (!m.matches()) {
            return null;
        }
        Version v = new Version();
        for (int i = 0; i < 3; i++) {
            v.mParts[i] = Integer.parseInt(m.group(i + 1));
        }
        v.mParts[3] = m.group(5) == null ? Integer.MAX_VALUE : Integer.parseInt(m.group(5));
        return v;
    }

    /** Is a an older release than b? No, when one of the names says nothing. */
    static boolean older(String a, String b) {
        Version va = of(a);
        Version vb = of(b);
        return va != null && vb != null && va.compareTo(vb) < 0;
    }

    @Override
    public int compareTo(Version other) {
        for (int i = 0; i < mParts.length; i++) {
            if (mParts[i] != other.mParts[i]) {
                return Integer.compare(mParts[i], other.mParts[i]);
            }
        }
        return 0;
    }
}
