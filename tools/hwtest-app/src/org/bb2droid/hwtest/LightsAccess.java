// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.content.Context;

import java.lang.reflect.Method;
import java.util.List;

/**
 * LightsManager through reflection (fork). The app is built against the public SDK of API 30 for the Android 11
 * tree as well as for 12L, and android.hardware.lights is not in that SDK (a system API in Android 11, public from
 * Android 12). Every call goes through here; a missing class or method becomes an UnsupportedOperationException
 * with what was missing, which LedScreen shows as it shows a refusal of the service.
 *
 * Android 12 and later: LightsRequest.Builder.addLight(Light, LightState) and LightState.Builder. Android 11 has
 * setLight and a LightState(int) constructor instead; both are tried, newer first.
 */
final class LightsAccess {
    private final Object manager;

    private LightsAccess(Object manager) {
        this.manager = manager;
    }

    /** The lights service, or null when this Android has none for apps. */
    static LightsAccess of(Context context) {
        Class<?> c = type("android.hardware.lights.LightsManager");
        if (c == null) return null;
        Object m = context.getSystemService(c);
        return m == null ? null : new LightsAccess(m);
    }

    /** The light of the type "microphone" (the one the system hands to apps), or null. */
    Object microphoneLight() {
        // Android 12 and later name the type in Light, Android 11 in LightsManager.
        Integer wanted = null;
        for (String owner : new String[] {"android.hardware.lights.Light", "android.hardware.lights.LightsManager"}) {
            Class<?> c = type(owner);
            if (c == null) continue;
            try {
                wanted = c.getField("LIGHT_TYPE_MICROPHONE").getInt(null);
                break;
            } catch (ReflectiveOperationException e) {
                // the other one
            }
        }
        if (wanted == null) throw missing("LIGHT_TYPE_MICROPHONE");
        for (Object candidate : (List<?>) call(manager, "getLights")) {
            if ((Integer) call(candidate, "getType") == wanted.intValue()) return candidate;
        }
        return null;
    }

    static int id(Object light) {
        return (Integer) call(light, "getId");
    }

    /** The colour the service says the light shows now. */
    int color(Object light) {
        Object state = call(manager, "getLightState", light);
        return (Integer) call(state, "getColor");
    }

    /** A new LightsSession (AutoCloseable). */
    AutoCloseable openSession() {
        return (AutoCloseable) call(manager, "openSession");
    }

    /** Asks for the light in that colour, or with clear for no request at all, through what open() gave. */
    static void request(AutoCloseable lights, Object light, int color, boolean clear) {
        Class<?> builderType = type("android.hardware.lights.LightsRequest$Builder");
        if (builderType == null) throw missing("LightsRequest.Builder");
        Object builder;
        try {
            builder = builderType.getConstructor().newInstance();
        } catch (ReflectiveOperationException e) {
            throw missing("LightsRequest.Builder()");
        }
        if (clear) {
            call(builder, "clearLight", light);
        } else {
            Object state = state(color);
            if (has(builder, "addLight")) call(builder, "addLight", light, state);
            else call(builder, "setLight", light, state);
        }
        call(lights, "requestLights", call(builder, "build"));
    }

    private static Object state(int color) {
        Class<?> stateBuilder = type("android.hardware.lights.LightState$Builder");
        try {
            if (stateBuilder != null) {
                Object b = stateBuilder.getConstructor().newInstance();
                call(b, "setColor", color);
                return call(b, "build");
            }
            Class<?> stateType = type("android.hardware.lights.LightState");
            if (stateType == null) throw missing("android.hardware.lights.LightState");
            return stateType.getConstructor(int.class).newInstance(color);
        } catch (ReflectiveOperationException e) {
            throw missing("LightState");
        }
    }

    private static Class<?> type(String name) {
        try {
            return Class.forName(name);
        } catch (ClassNotFoundException e) {
            return null;
        }
    }

    private static boolean has(Object target, String name) {
        for (Method m : target.getClass().getMethods()) {
            if (m.getName().equals(name)) return true;
        }
        return false;
    }

    /** Calls the public method of that name whose parameter count matches; unwraps what it throws. */
    private static Object call(Object target, String name, Object... args) {
        for (Method m : target.getClass().getMethods()) {
            if (!m.getName().equals(name) || m.getParameterCount() != args.length) continue;
            try {
                return m.invoke(target, args);
            } catch (java.lang.reflect.InvocationTargetException e) {
                Throwable cause = e.getCause();
                if (cause instanceof RuntimeException) throw (RuntimeException) cause;
                throw new IllegalStateException(String.valueOf(cause), cause);
            } catch (IllegalAccessException | IllegalArgumentException e) {
                continue;
            }
        }
        throw missing(target.getClass().getSimpleName() + "." + name);
    }

    private static UnsupportedOperationException missing(String what) {
        return new UnsupportedOperationException("not in this Android: " + what);
    }
}
