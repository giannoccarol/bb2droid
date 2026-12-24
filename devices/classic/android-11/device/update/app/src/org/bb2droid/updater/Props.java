// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.updater;

import java.lang.reflect.Method;

/**
 * android.os.SystemProperties is outside the SDK, so it is called by reflection (an app signed with the platform key
 * is exempt from the hidden-API restrictions).
 */
final class Props {
    private Props() {}

    static String get(String name) {
        try {
            Class<?> c = Class.forName("android.os.SystemProperties");
            Method m = c.getMethod("get", String.class, String.class);
            return (String) m.invoke(null, name, "");
        } catch (Exception e) {
            return "";
        }
    }

    static boolean set(String name, String value) {
        try {
            Class<?> c = Class.forName("android.os.SystemProperties");
            Method m = c.getMethod("set", String.class, String.class);
            m.invoke(null, name, value);
            return value.equals(get(name));
        } catch (Exception e) {
            return false;
        }
    }
}
