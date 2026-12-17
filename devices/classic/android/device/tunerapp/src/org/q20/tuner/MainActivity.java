// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.q20.tuner;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.util.TypedValue;
import android.view.KeyEvent;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * One screen: the GPU clock and the CPU clock, each with what runs now, what was asked for, and a button that opens
 * the list of rates. A choice goes to a property (Status.GPU_PROP, Status.CPU_PROP); the helper that init starts on
 * the change writes it to the kernel, at once, and again at every boot. "Rate of the boot" clears the property.
 * The screen is read again every two seconds while it is shown. Keys: G and C open the two lists.
 */
public class MainActivity extends Activity {
    private static final long REFRESH_MS = 2000;

    private final Handler mMain = new Handler(Looper.getMainLooper());
    private HandlerThread mThread;
    private Handler mWorker;
    private boolean mShown;
    private Status mStatus = new Status();
    /** What this screen last asked for, to say so when a helper dropped it. */
    private String mAskedGpu = "";
    private String mAskedCpu = "";

    private TextView mGpuText;
    private TextView mGpuDetail;
    private Button mGpuButton;
    private TextView mCpuText;
    private Button mCpuButton;

    private final Runnable mRefresh = new Runnable() {
        @Override
        public void run() {
            mWorker.post(() -> {
                final Status status = Status.read();
                mMain.post(() -> show(status));
            });
            if (mShown) {
                mMain.postDelayed(this, REFRESH_MS);
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        mThread = new HandlerThread("q20-tuner");
        mThread.start();
        mWorker = new Handler(mThread.getLooper());

        int pad = dp(16);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(pad, pad, pad, pad);

        column.addView(heading(R.string.gpu_heading));
        mGpuText = text(column, 16, false);
        mGpuButton = button(column, R.string.gpu_button);
        mGpuButton.setOnClickListener(v -> pickGpu());
        mGpuDetail = text(column, 11, true);
        mGpuDetail.setTextIsSelectable(false);

        column.addView(heading(R.string.cpu_heading));
        mCpuText = text(column, 16, false);
        mCpuButton = button(column, R.string.cpu_button);
        mCpuButton.setOnClickListener(v -> pickCpu());

        TextView note = text(column, 13, false);
        note.setText(R.string.note);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(column);
        setContentView(scroll);
        mGpuButton.requestFocus();
    }

    @Override
    protected void onResume() {
        super.onResume();
        mShown = true;
        mMain.removeCallbacks(mRefresh);
        mRefresh.run();
    }

    @Override
    protected void onPause() {
        super.onPause();
        mShown = false;
        mMain.removeCallbacks(mRefresh);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        mThread.quitSafely();
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_G && mGpuButton.isEnabled()) {
            pickGpu();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_C && mCpuButton.isEnabled()) {
            pickCpu();
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    // ---------------------------------------------------------------- showing

    private void show(Status s) {
        mStatus = s;
        StringBuilder gpu = new StringBuilder();
        if (!s.gpuSwitch) {
            gpu.append(getString(R.string.gpu_unsupported));
            if (s.gpuBootMhz > 0) {
                gpu.append('\n').append(getString(R.string.gpu_boot_only, s.gpuBootMhz));
            }
        } else {
            gpu.append(s.gpuMhz > 0 ? getString(R.string.now_mhz, s.gpuMhz) : getString(R.string.now_unknown));
            String hint = gpuHint(s.gpuMhz);
            if (!hint.isEmpty()) {
                gpu.append('\n').append(hint);
            }
            gpu.append('\n').append(asked(s.gpuWant, s.gpuBootMhz));
            if (!s.gpuTrying.isEmpty()) {
                gpu.append('\n').append(getString(R.string.trying, s.gpuTrying));
            } else if (!mAskedGpu.isEmpty() && s.gpuWant.isEmpty()) {
                gpu.append('\n').append(getString(R.string.dropped, mAskedGpu, "q20-gpu-rate"));
            }
            if (s.gpuBusStockKhz > 0 && s.gpuBusFabricKhz > 0) {
                gpu.append('\n').append(getString(
                        s.gpuBusFabricKhz >= s.gpuBusStockKhz ? R.string.bus_enough : R.string.bus_below,
                        s.gpuBusFabricKhz / 1000, s.gpuBusStockKhz / 1000));
            }
        }
        gpu.append('\n').append(s.socSensors > 0
                ? getString(R.string.soc_temperature, s.socC, s.socSensors)
                : getString(R.string.soc_temperature_unknown));
        mGpuText.setText(gpu);
        mGpuButton.setEnabled(s.gpuSwitch);
        mGpuDetail.setText(s.gpuDetail);
        mGpuDetail.setVisibility(s.gpuDetail.isEmpty() ? View.GONE : View.VISIBLE);

        boolean cpuSwitch = "ok".equals(s.cpuState);
        StringBuilder cpu = new StringBuilder();
        cpu.append(getString(R.string.cpu_online, s.cpuOnline.isEmpty() ? "?" : s.cpuOnline));
        if (cpuSwitch || "locked".equals(s.cpuState)) {
            cpu.append('\n').append(s.cpuNow.isEmpty()
                    ? getString(R.string.now_unknown) : getString(R.string.now_mhz, Status.number(s.cpuNow)));
            cpu.append('\n').append(asked(s.cpuWant, Status.CPU_BOOT));
            if (!s.cpuTrying.isEmpty()) {
                cpu.append('\n').append(getString(R.string.trying, s.cpuTrying));
            } else if (!mAskedCpu.isEmpty() && s.cpuWant.isEmpty()) {
                cpu.append('\n').append(getString(R.string.dropped, mAskedCpu, "q20-cpu-rate"));
            }
            if (!cpuSwitch) {
                cpu.append('\n').append(getString(R.string.cpu_locked));
            }
        } else {
            cpu.append('\n').append(getString(R.string.cpu_unsupported));
        }
        if (s.cpuGovernor.isEmpty()) {
            cpu.append('\n').append(getString(R.string.cpu_no_governor));
        } else {
            cpu.append('\n').append(getString(R.string.cpu_governor, s.cpuGovernor, khzToMhz(s.cpuMin),
                    khzToMhz(s.cpuMax)));
            if (!s.cpuFrequencies.isEmpty()) {
                cpu.append('\n').append(getString(R.string.cpu_frequencies, s.cpuFrequencies));
            }
        }
        mCpuText.setText(cpu);
        mCpuButton.setEnabled(cpuSwitch);
    }

    private String asked(String want, int bootMhz) {
        if (!want.isEmpty()) {
            return getString(R.string.asked_mhz, want);
        }
        return bootMhz > 0 ? getString(R.string.asked_boot_mhz, bootMhz) : getString(R.string.asked_boot);
    }

    private String gpuHint(int mhz) {
        String[] hints = getResources().getStringArray(R.array.gpu_hints);
        for (int i = 0; i < Status.GPU_RATES.length; i++) {
            if (Status.GPU_RATES[i] == mhz) {
                return hints[i];
            }
        }
        return "";
    }

    private static String khzToMhz(String khz) {
        int n = Status.number(khz);
        return n < 0 ? "?" : String.valueOf(n / 1000);
    }

    // ---------------------------------------------------------------- choosing

    private void pickGpu() {
        String[] hints = getResources().getStringArray(R.array.gpu_hints);
        pick(R.string.gpu_heading, Status.GPU_RATES, hints, mStatus.gpuBootMhz, mStatus.gpuWant, Status.GPU_PROP, true);
    }

    private void pickCpu() {
        String[] hints = getResources().getStringArray(R.array.cpu_hints);
        pick(R.string.cpu_heading, Status.CPU_RATES, hints, Status.CPU_BOOT, mStatus.cpuWant, Status.CPU_PROP, false);
    }

    /** The list: "rate of the boot" first, then one line per rate with its hint. */
    private void pick(int title, final int[] rates, String[] hints, int bootMhz, String want, final String prop,
            final boolean gpu) {
        String[] items = new String[rates.length + 1];
        items[0] = bootMhz > 0 ? getString(R.string.choice_boot_mhz, bootMhz) : getString(R.string.choice_boot);
        int checked = 0;
        for (int i = 0; i < rates.length; i++) {
            items[i + 1] = hints[i].isEmpty() ? getString(R.string.choice_mhz, rates[i])
                    : getString(R.string.choice_mhz_hint, rates[i], hints[i]);
            if (String.valueOf(rates[i]).equals(want)) {
                checked = i + 1;
            }
        }
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setSingleChoiceItems(items, checked, (dialog, which) -> {
                    dialog.dismiss();
                    ask(prop, which == 0 ? "" : String.valueOf(rates[which - 1]), gpu);
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    /** Only a value of the helper's list, or empty, is ever set. */
    private void ask(final String prop, final String value, final boolean gpu) {
        if (!value.isEmpty() && !Status.oneOf(gpu ? Status.GPU_RATES : Status.CPU_RATES, Status.number(value))) {
            return;
        }
        mWorker.post(() -> {
            final boolean done = Props.set(prop, value);
            final Status status = Status.read();
            mMain.post(() -> {
                if (!done) {
                    Toast.makeText(this, R.string.set_failed, Toast.LENGTH_LONG).show();
                } else if (gpu) {
                    mAskedGpu = value;
                } else {
                    mAskedCpu = value;
                }
                show(status);
            });
        });
    }

    // ---------------------------------------------------------------- views

    private int dp(int n) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n, getResources().getDisplayMetrics());
    }

    private TextView heading(int text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0, dp(8), 0, dp(4));
        return view;
    }

    private TextView text(LinearLayout parent, int sp, boolean mono) {
        TextView view = new TextView(this);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        if (mono) {
            view.setTypeface(Typeface.MONOSPACE);
        }
        view.setPadding(0, dp(2), 0, dp(6));
        parent.addView(view);
        return view;
    }

    private Button button(LinearLayout parent, int text) {
        Button view = new Button(this);
        view.setText(text);
        view.setAllCaps(false);
        view.setFocusable(true);
        parent.addView(view, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));
        return view;
    }
}
