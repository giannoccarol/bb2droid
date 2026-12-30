// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

/** Check of Version.java on a computer (test_app.py). */
final class VersionCheck {
    private static int sChecks;
    private static int sFailed;

    private static void older(String a, String b, boolean expected) {
        sChecks++;
        if (Version.older(a, b) != expected) {
            sFailed++;
            System.out.println("older(" + a + ", " + b + ") is not " + expected);
        }
    }

    public static void main(String[] args) {
        // in the order they came out
        String[] releases = {"0.1.0-testkeys", "0.2.2-testkeysrc1", "0.2.2-testkeysrc2", "0.2.2-testkeys", "0.3.0-testkeys",
                "0.3.6-testkeys", "0.3.7-testkeysrc2", "0.3.7-testkeysrc10", "0.3.7-testkeys", "0.3.13-testkeys", "0.3.14-rc1", "0.3.14-rc2",
                "0.3.14", "0.10.0-testkeys", "1.0.0-rc1", "1.0.0"};
        for (int i = 0; i < releases.length; i++) {
            for (int k = 0; k < releases.length; k++) {
                older(releases[i], releases[k], i < k);
            }
        }
        // a name that says nothing is neither older nor newer
        for (String name : new String[] {"", "0.3", "v0.3.7", "0.3.7-testkeys-2", "0.3.7 ", "0.3.99999999"}) {
            older(name, "0.3.7-testkeys", false);
            older("0.3.6-testkeys", name, false);
        }
        System.out.println("VersionCheck: " + sChecks + " checks, " + sFailed + " failed");
        System.exit(sFailed == 0 ? 0 : 1);
    }
}
