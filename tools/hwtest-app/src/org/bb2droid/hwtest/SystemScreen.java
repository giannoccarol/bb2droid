// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.app.ActivityManager;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.TransportInfo;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Environment;
import android.os.StatFs;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.InputDevice;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * Radios and system facts. Wi-Fi shows on/off, connected and signal only: never SSID, BSSID, MAC or IP.
 * Bluetooth shows the adapter state only (no name or address, which would need BLUETOOTH_CONNECT).
 */
final class SystemScreen extends Screen {
    private static final String[][] FEATURES = {
        {"bluetooth", PackageManager.FEATURE_BLUETOOTH},
        {"bluetooth LE", PackageManager.FEATURE_BLUETOOTH_LE},
        {"wifi", PackageManager.FEATURE_WIFI},
        {"nfc", PackageManager.FEATURE_NFC},
        {"gps", PackageManager.FEATURE_LOCATION_GPS},
        {"telephony", PackageManager.FEATURE_TELEPHONY},
        {"camera back", PackageManager.FEATURE_CAMERA},
        {"camera front", PackageManager.FEATURE_CAMERA_FRONT},
        {"microphone", PackageManager.FEATURE_MICROPHONE},
        {"audio output", PackageManager.FEATURE_AUDIO_OUTPUT},
        {"usb host", PackageManager.FEATURE_USB_HOST},
        {"multitouch", PackageManager.FEATURE_TOUCHSCREEN_MULTITOUCH_DISTINCT},
        {"accelerometer", PackageManager.FEATURE_SENSOR_ACCELEROMETER},
        {"gyroscope", PackageManager.FEATURE_SENSOR_GYROSCOPE},
        {"compass", PackageManager.FEATURE_SENSOR_COMPASS},
        {"light", PackageManager.FEATURE_SENSOR_LIGHT},
        {"proximity", PackageManager.FEATURE_SENSOR_PROXIMITY},
        {"vulkan", PackageManager.FEATURE_VULKAN_HARDWARE_VERSION},
    };

    private TextView radios;
    private TextView system;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            radios.setText(radios());
            act.handler.postDelayed(this, 2000);
        }
    };

    SystemScreen(MainActivity a) {
        super(a);
    }

    @Override
    String title() {
        return "Radios & System";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(8), Ui.dp(2), Ui.dp(8), Ui.dp(8));
        col.addView(Ui.section(act, "Radios (refreshes every 2 s)"));
        radios = Ui.mono(act, 13);
        col.addView(radios);
        col.addView(Ui.section(act, "System"));
        system = Ui.mono(act, 13);
        system.setText(system());
        col.addView(system);
        ScrollView sv = new ScrollView(act);
        sv.setFocusable(true); // lets the trackpad scroll it
        sv.setDefaultFocusHighlightEnabled(false);
        sv.addView(col);
        return sv;
    }

    @Override
    void onShow() {
        act.handler.post(tick);
    }

    @Override
    void onHide() {
        act.handler.removeCallbacks(tick);
    }

    private String radios() {
        PackageManager pm = act.getPackageManager();
        StringBuilder b = new StringBuilder();
        b.append("bluetooth  ");
        BluetoothManager bm = act.getSystemService(BluetoothManager.class);
        BluetoothAdapter ad = bm != null ? bm.getAdapter() : null;
        if (ad == null) {
            b.append(pm.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH) ? "no adapter" : "not present");
        } else {
            try {
                b.append(btState(ad.getState()));
            } catch (SecurityException e) {
                b.append("state needs a permission");
            }
        }
        b.append("\nwifi       ");
        WifiManager wm = act.getSystemService(WifiManager.class);
        if (wm == null) {
            b.append("not present");
        } else {
            b.append(wifiState(wm.getWifiState()));
            ConnectivityManager cm = act.getSystemService(ConnectivityManager.class);
            Network n = cm != null ? cm.getActiveNetwork() : null;
            NetworkCapabilities nc = n != null ? cm.getNetworkCapabilities(n) : null;
            if (nc != null && nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                b.append(" · connected");
                b.append(nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) ? " · internet ok" : " · no internet check");
                TransportInfo ti = nc.getTransportInfo();
                int rssi = Integer.MIN_VALUE;
                if (ti instanceof WifiInfo) {
                    WifiInfo wi = (WifiInfo) ti;
                    rssi = wi.getRssi();
                    b.append(Ui.f("\n           %d MHz (%s) · link %d Mbps · %s", wi.getFrequency(), wi.getFrequency() > 4900 ? "5 GHz" : "2.4 GHz",
                            wi.getLinkSpeed(), standard(wi.getWifiStandard())));
                }
                if (rssi == Integer.MIN_VALUE || rssi <= -127) rssi = nc.getSignalStrength();
                if (rssi != NetworkCapabilities.SIGNAL_STRENGTH_UNSPECIFIED && rssi > -127) {
                    int lvl = wm.calculateSignalLevel(rssi);
                    b.append(Ui.f("\n           signal %d dBm · level %d/%d %s", rssi, lvl, wm.getMaxSignalLevel(), bars(lvl, wm.getMaxSignalLevel())));
                }
            } else {
                b.append(" · not connected");
            }
        }
        b.append("\nfeatures  ");
        int col = 0;
        for (String[] f : FEATURES) {
            String item = (pm.hasSystemFeature(f[1]) ? "+" : "-") + f[0];
            if (col + item.length() + 1 > 44) {
                b.append("\n          ");
                col = 0;
            }
            b.append(' ').append(item);
            col += item.length() + 1;
        }
        return b.toString();
    }

    private static String bars(int lvl, int max) {
        StringBuilder s = new StringBuilder("[");
        for (int i = 1; i <= max; i++) s.append(i <= lvl ? '#' : '.');
        return s.append(']').toString();
    }

    private String system() {
        StringBuilder b = new StringBuilder();
        b.append("model      ").append(Build.MANUFACTURER).append(' ').append(Build.MODEL).append(" (").append(Build.DEVICE).append(')');
        b.append("\nsoc        ").append(buildField("SOC_MANUFACTURER")).append(' ').append(buildField("SOC_MODEL")).append(" · board ").append(Build.BOARD);
        b.append("\nandroid    ").append(Build.VERSION.RELEASE).append(" (API ").append(Build.VERSION.SDK_INT).append(") · patch ")
                .append(Build.VERSION.SECURITY_PATCH);
        b.append("\nbuild      ").append(Build.DISPLAY);
        b.append("\n           ").append(Build.TYPE).append(' ').append(Build.TAGS);
        b.append("\nkernel     ").append(System.getProperty("os.version"));
        b.append("\nabi        ").append(String.join(" ", Build.SUPPORTED_ABIS));
        int cores = Runtime.getRuntime().availableProcessors();
        b.append("\ncpu        ").append(cores).append(" cores online");
        String online = Ui.read("/sys/devices/system/cpu/online");
        if (online != null) b.append(" (").append(online).append(')');
        for (int i = 0; i < 8; i++) {
            String max = Ui.read("/sys/devices/system/cpu/cpu" + i + "/cpufreq/cpuinfo_max_freq");
            String cur = Ui.read("/sys/devices/system/cpu/cpu" + i + "/cpufreq/scaling_cur_freq");
            String gov = Ui.read("/sys/devices/system/cpu/cpu" + i + "/cpufreq/scaling_governor");
            if (max == null && cur == null) continue;
            b.append(Ui.f("\n  cpu%d     %s / %s MHz · %s", i, mhz(cur), mhz(max), gov != null ? gov : "?"));
        }
        ActivityManager am = act.getSystemService(ActivityManager.class);
        if (am != null) {
            ActivityManager.MemoryInfo mi = new ActivityManager.MemoryInfo();
            am.getMemoryInfo(mi);
            b.append("\nram        ").append(Ui.mb(mi.totalMem)).append(" total · ").append(Ui.mb(mi.availMem)).append(" free")
                    .append(mi.lowMemory ? " · LOW" : "");
            b.append("\n           app heap ").append(am.getMemoryClass()).append(" MB (large ").append(am.getLargeMemoryClass()).append(" MB)");
            b.append(" · GLES ").append(am.getDeviceConfigurationInfo().getGlEsVersion());
        }
        StatFs st = new StatFs(Environment.getDataDirectory().getPath());
        b.append("\n/data      ").append(Ui.mb(st.getTotalBytes())).append(" total · ").append(Ui.mb(st.getAvailableBytes())).append(" free");
        DisplayMetrics dm = act.getResources().getDisplayMetrics();
        Display d = act.getDisplay();
        android.graphics.Rect wb = act.getWindowManager().getMaximumWindowMetrics().getBounds();
        b.append(Ui.f("\nscreen     %d×%d px · %d dpi · %.0f×%.0f dp", wb.width(), wb.height(), dm.densityDpi,
                wb.width() / dm.density, wb.height() / dm.density));
        if (d != null) b.append(Ui.f(" · %.1f Hz", d.getRefreshRate()));
        Configuration c = act.getResources().getConfiguration();
        b.append(Ui.f(" · font %.2f", c.fontScale));
        b.append("\ninput      keyboard ").append(c.keyboard == Configuration.KEYBOARD_QWERTY ? "qwerty" : String.valueOf(c.keyboard))
                .append(c.hardKeyboardHidden == Configuration.HARDKEYBOARDHIDDEN_NO ? " (open)" : " (hidden)")
                .append(" · nav ").append(nav(c.navigation))
                .append(" · touch ").append(c.touchscreen == Configuration.TOUCHSCREEN_FINGER ? "finger" : String.valueOf(c.touchscreen));
        b.append("\ninput devices");
        for (int id : InputDevice.getDeviceIds()) {
            InputDevice dev = InputDevice.getDevice(id);
            if (dev == null || dev.isVirtual()) continue;
            b.append("\n  ").append(dev.getName()).append(" · ").append(sources(dev));
        }
        b.append("\nuptime     ").append(uptime(SystemClock.elapsedRealtime()));
        return b.toString();
    }

    private static String sources(InputDevice d) {
        StringBuilder b = new StringBuilder();
        int s = d.getSources();
        if ((s & InputDevice.SOURCE_KEYBOARD) == InputDevice.SOURCE_KEYBOARD) {
            b.append(d.getKeyboardType() == InputDevice.KEYBOARD_TYPE_ALPHABETIC ? "keyboard " : "keys ");
        }
        if ((s & InputDevice.SOURCE_DPAD) == InputDevice.SOURCE_DPAD) b.append("dpad ");
        if ((s & InputDevice.SOURCE_TOUCHSCREEN) == InputDevice.SOURCE_TOUCHSCREEN) b.append("touchscreen ");
        if ((s & InputDevice.SOURCE_TRACKBALL) == InputDevice.SOURCE_TRACKBALL) b.append("trackball ");
        if ((s & InputDevice.SOURCE_MOUSE) == InputDevice.SOURCE_MOUSE) b.append("mouse ");
        return b.length() == 0 ? Ui.f("0x%x", s) : b.toString().trim();
    }

    private static String nav(int n) {
        switch (n) {
            case Configuration.NAVIGATION_NONAV: return "none";
            case Configuration.NAVIGATION_DPAD: return "dpad";
            case Configuration.NAVIGATION_TRACKBALL: return "trackball";
            case Configuration.NAVIGATION_WHEEL: return "wheel";
            default: return "?";
        }
    }

    private static String mhz(String khz) {
        if (khz == null) return "?";
        try {
            return String.valueOf(Long.parseLong(khz) / 1000);
        } catch (NumberFormatException e) {
            return khz;
        }
    }

    private static String uptime(long ms) {
        long s = ms / 1000;
        return Ui.f("%d h %02d min %02d s", s / 3600, (s / 60) % 60, s % 60);
    }

    private static String btState(int s) {
        switch (s) {
            case BluetoothAdapter.STATE_ON: return "ON";
            case BluetoothAdapter.STATE_OFF: return "off";
            case BluetoothAdapter.STATE_TURNING_ON: return "turning on";
            case BluetoothAdapter.STATE_TURNING_OFF: return "turning off";
            default: return "state " + s;
        }
    }

    private static String wifiState(int s) {
        switch (s) {
            case WifiManager.WIFI_STATE_ENABLED: return "ON";
            case WifiManager.WIFI_STATE_DISABLED: return "off";
            case WifiManager.WIFI_STATE_ENABLING: return "turning on";
            case WifiManager.WIFI_STATE_DISABLING: return "turning off";
            default: return "unknown";
        }
    }

    private static String standard(int s) {
        switch (s) {
            case 1: return "legacy a/b/g";  // ScanResult.WIFI_STANDARD_LEGACY
            case 4: return "802.11n";       // WIFI_STANDARD_11N
            case 5: return "802.11ac";      // WIFI_STANDARD_11AC
            case 6: return "802.11ax";      // WIFI_STANDARD_11AX
            default: return "standard ?";
        }
    }

    /** Build.SOC_MANUFACTURER and Build.SOC_MODEL exist from Android 12; on Android 11 (the fork's build) Build.HARDWARE stands in. */
    private static String buildField(String name) {
        try {
            return String.valueOf(Build.class.getField(name).get(null));
        } catch (ReflectiveOperationException e) {
            return name.equals("SOC_MODEL") ? Build.HARDWARE : "-";
        }
    }

}
