// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.keys;

import android.app.Application;

/**
 * The app's process. The manifest marks the app persistent, so the system starts this process at boot and again
 * when it dies; all it does without the settings screen open is keep {@link Indicator} watching.
 */
public class KeysApp extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        Indicator.start(this);
    }
}
