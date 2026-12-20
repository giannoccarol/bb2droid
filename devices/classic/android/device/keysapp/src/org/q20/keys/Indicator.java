// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.keys;

import android.app.AppOpsManager;
import android.content.Context;
import android.hardware.lights.Light;
import android.hardware.lights.LightState;
import android.hardware.lights.LightsManager;
import android.hardware.lights.LightsRequest;
import android.util.Log;

import java.util.HashSet;
import java.util.Set;

/**
 * Lights the LED above the screen while an app uses the camera or the microphone.
 *
 * What is in use comes from the app-ops service, the same source as the green dot of the status bar: this class
 * is told when the operation "camera" or "record audio" of any app starts and ends (WATCH_APPOPS). A phone call
 * is neither of the two and lights nothing.
 *
 * The light is the one the lights HAL offers with the type "microphone", the only kind of light 12L hands to an
 * app (CONTROL_DEVICE_LIGHTS). The HAL (lights/ of the device tree) shows it in place of the notification and
 * battery lights for as long as it is lit and returns to them afterwards, so nothing here knows about
 * notifications. The framework switches the light off when this process dies. With a HAL that has no such light
 * (Q20_LIGHTS_HAL := caf) nothing is watched.
 *
 * One other app may set the same light: the hardware test app, on its LED screen. The system serves the
 * LightsSession opened first, so this class opens its own when the process starts; while it asks for a colour, that colour
 * is what the LED shows. If this process is ever started again while that screen holds a colour, the order is
 * the other way round until the screen is left.
 *
 * Colours, steady: camera blue, microphone magenta, both white. The battery light is red, yellow or green and
 * the notification light blinks, so none of the three is taken for one of those.
 *
 * Each of the two can be switched off in the settings screen: persist.q20.led.camera and persist.q20.led.mic,
 * "off" or anything else for on. A value set from a shell counts from the next start or end of a use.
 */
final class Indicator implements AppOpsManager.OnOpActiveChangedListener {
    static final String PROP_CAMERA = "persist.q20.led.camera";
    static final String PROP_MIC = "persist.q20.led.mic";
    /** The values of the two properties; an empty property is the first. */
    static final String[] SWITCHES = {"on", "off"};

    static final int COLOR_CAMERA = 0xFF0000FF;
    static final int COLOR_MIC = 0xFFFF00FF;
    static final int COLOR_BOTH = 0xFFFFFFFF;

    private static final String TAG = "Q20Keys";
    private static Indicator sInstance;

    private final LightsManager mLights;
    private final Light mLight;
    /** Who has the operation running, as "uid package". */
    private final Set<String> mCamera = new HashSet<>();
    private final Set<String> mMic = new HashSet<>();
    private LightsManager.LightsSession mSession;
    private int mShown;

    private Indicator(LightsManager lights, Light light) {
        mLights = lights;
        mLight = light;
    }

    /** Called once per process, on the main thread. */
    static void start(Context context) {
        if (sInstance != null) {
            return;
        }
        try {
            LightsManager lights = context.getSystemService(LightsManager.class);
            Light light = null;
            for (Light candidate : lights.getLights()) {
                if (candidate.getType() == Light.LIGHT_TYPE_MICROPHONE) {
                    light = candidate;
                    break;
                }
            }
            if (light == null) {
                Log.i(TAG, "no light for the camera and the microphone: the lights HAL offers none");
                return;
            }
            Indicator indicator = new Indicator(lights, light);
            // The LightsSession is opened now, with nothing asked of it yet. Of two that ask for the same
            // light the system serves the one opened first (LightsService), and this process starts with the
            // phone: one another app opens later (the LED screen of the hardware test app) cannot show
            // its colour in place of this light. Should this fail, apply() tries again at the first use.
            try {
                indicator.mSession = lights.openSession();
            } catch (RuntimeException e) {
                Log.w(TAG, "camera and microphone light: not opened yet: " + e);
            }
            context.getSystemService(AppOpsManager.class).startWatchingActive(
                    new String[] {AppOpsManager.OPSTR_CAMERA, AppOpsManager.OPSTR_RECORD_AUDIO},
                    context.getMainExecutor(), indicator);
            sInstance = indicator;
        } catch (RuntimeException e) {
            Log.w(TAG, "camera and microphone light not started: " + e);
        }
    }

    /** A switch of the settings screen changed. Main thread. */
    static void refresh() {
        if (sInstance != null) {
            sInstance.apply();
        }
    }

    /** The colour for what is in use, 0 for dark. */
    static int color(boolean camera, boolean mic) {
        if (camera && mic) {
            return COLOR_BOTH;
        }
        return camera ? COLOR_CAMERA : mic ? COLOR_MIC : 0;
    }

    private static boolean enabled(String property) {
        return !SWITCHES[1].equals(Props.get(property));
    }

    @Override
    public void onOpActiveChanged(String op, int uid, String packageName, boolean active) {
        Set<String> users = AppOpsManager.OPSTR_CAMERA.equals(op) ? mCamera
                : AppOpsManager.OPSTR_RECORD_AUDIO.equals(op) ? mMic : null;
        if (users == null) {
            return;
        }
        String user = uid + " " + packageName;
        if (active) {
            users.add(user);
        } else {
            users.remove(user);
        }
        apply();
    }

    private void apply() {
        int want = color(!mCamera.isEmpty() && enabled(PROP_CAMERA), !mMic.isEmpty() && enabled(PROP_MIC));
        if (want == mShown) {
            return;
        }
        try {
            if (mSession == null) {
                mSession = mLights.openSession();
            }
            LightsRequest.Builder request = new LightsRequest.Builder();
            if (want == 0) {
                request.clearLight(mLight);
            } else {
                request.addLight(mLight, new LightState.Builder().setColor(want).build());
            }
            mSession.requestLights(request.build());
            mShown = want;
        } catch (RuntimeException e) {
            Log.w(TAG, "camera and microphone light not set: " + e);
        }
    }
}
