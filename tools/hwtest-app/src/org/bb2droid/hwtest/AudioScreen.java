// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

package org.bb2droid.hwtest;

import android.Manifest;
import android.content.pm.PackageManager;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import android.view.KeyEvent;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * Audio: stream volumes and routes, a looping sine tone, and a 5 s microphone test played back from memory.
 * The recording is never written to a file and is dropped when the screen closes.
 */
final class AudioScreen extends Screen {
    private static final int[] FREQS = {250, 440, 1000, 3000, 8000};
    private static final int TONE_RATE = 48000;
    private static final int MIC_RATE = 16000;
    private static final int MIC_SECONDS = 5;

    private final AudioManager am;
    private TextView vols;
    private TextView toneStatus;
    private TextView micStatus;
    private TextView freqBtn;
    private TextView playBtn;
    private ProgressBar meter;
    private View first;
    private int freq = 1;
    private AudioTrack tone;
    private int lastHead = -1;
    private AudioTrack playback;
    private volatile boolean recording;
    private boolean closed;
    private volatile int level;
    private Thread recThread;
    private short[] rec;
    private int recLen;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            refresh();
            act.handler.postDelayed(this, 500);
        }
    };

    AudioScreen(MainActivity a) {
        super(a);
        am = a.getSystemService(AudioManager.class);
    }

    @Override
    String title() {
        return "Audio";
    }

    @Override
    String hint() {
        return "F: freq · P: tone · M: record · L: listen";
    }

    @Override
    View build() {
        LinearLayout col = Ui.col(act);
        col.setPadding(Ui.dp(8), Ui.dp(4), Ui.dp(8), Ui.dp(8));
        col.addView(Ui.text(act, "No sound expected yet: the speaker and earpiece are not driven by the kernel. "
                + "The tone and playback still run, so errors and a stuck play position show up here.", 13, Ui.WARN));
        col.addView(Ui.section(act, "Tone"));
        LinearLayout r1 = Ui.row(act);
        freqBtn = Ui.button(act, "", v -> cycleFreq());
        playBtn = Ui.button(act, "", v -> toggleTone());
        r1.addView(freqBtn, Ui.cell());
        r1.addView(playBtn, Ui.cell());
        col.addView(r1);
        first = freqBtn;
        toneStatus = Ui.mono(act, 13);
        col.addView(toneStatus);
        col.addView(Ui.section(act, "Microphone (5 s, memory only)"));
        LinearLayout r2 = Ui.row(act);
        r2.addView(Ui.button(act, "Record 5 s (M)", v -> record()), Ui.cell());
        r2.addView(Ui.button(act, "Listen (L)", v -> listen()), Ui.cell());
        col.addView(r2);
        meter = new ProgressBar(act, null, android.R.attr.progressBarStyleHorizontal);
        meter.setMax(100);
        col.addView(meter, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, Ui.dp(14)));
        micStatus = Ui.mono(act, 13);
        micStatus.setText("Not recorded yet.");
        col.addView(micStatus);
        col.addView(Ui.section(act, "Volumes and routes"));
        vols = Ui.mono(act, 13);
        col.addView(vols);
        updateButtons();
        ScrollView sv = new ScrollView(act);
        sv.addView(col);
        return sv;
    }

    @Override
    View defaultFocus() {
        return first;
    }

    @Override
    void onShow() {
        act.handler.post(tick);
    }

    @Override
    void onHide() {
        closed = true;
        act.handler.removeCallbacks(tick);
        stopTone();
        recording = false;
        if (recThread != null) {
            try {
                recThread.join(500);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
        stopPlayback();
        rec = null;
        recLen = 0;
    }

    @Override
    void onPause() {
        stopTone();
        updateButtons();
    }

    @Override
    boolean preKey(KeyEvent e) {
        int k = e.getKeyCode();
        if (k != KeyEvent.KEYCODE_F && k != KeyEvent.KEYCODE_P && k != KeyEvent.KEYCODE_M && k != KeyEvent.KEYCODE_L) return false;
        if (down(e)) {
            if (k == KeyEvent.KEYCODE_F) cycleFreq();
            else if (k == KeyEvent.KEYCODE_P) toggleTone();
            else if (k == KeyEvent.KEYCODE_M) record();
            else listen();
        }
        return true;
    }

    private void updateButtons() {
        freqBtn.setText(Ui.f("Frequency %d Hz (F)", FREQS[freq]));
        playBtn.setText(tone != null ? "■ Stop tone (P)" : "▶ Play tone (P)");
    }

    private void cycleFreq() {
        freq = (freq + 1) % FREQS.length;
        if (tone != null) startTone();
        updateButtons();
    }

    private void toggleTone() {
        if (tone != null) {
            stopTone();
            toneStatus.setText("Stopped.");
        } else {
            startTone();
        }
        updateButtons();
    }

    private void startTone() {
        stopTone();
        int f = FREQS[freq];
        short[] buf = new short[TONE_RATE]; // one second holds a whole number of cycles, so the loop is seamless
        for (int i = 0; i < buf.length; i++) buf[i] = (short) (Math.sin(2 * Math.PI * f * i / TONE_RATE) * 0.5 * Short.MAX_VALUE);
        try {
            tone = track(TONE_RATE, buf.length);
            int w = tone.write(buf, 0, buf.length);
            if (w < 0) throw new IllegalStateException("write() returned " + w);
            tone.setLoopPoints(0, buf.length, -1);
            tone.play();
            lastHead = -1;
            toneStatus.setText(Ui.f("Playing %d Hz, 48 kHz mono, media stream.", f));
        } catch (RuntimeException ex) {
            toneStatus.setText("AudioTrack failed: " + ex.getMessage());
            stopTone();
        }
    }

    private static AudioTrack track(int rate, int frames) {
        return new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build())
                .setAudioFormat(new AudioFormat.Builder()
                        .setSampleRate(rate)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(frames * 2)
                .build();
    }

    private void stopTone() {
        if (tone == null) return;
        try {
            tone.stop();
        } catch (IllegalStateException ignored) {
            // not playing
        }
        tone.release();
        tone = null;
    }

    private void stopPlayback() {
        if (playback == null) return;
        try {
            playback.stop();
        } catch (IllegalStateException ignored) {
            // not playing
        }
        playback.release();
        playback = null;
    }

    private void record() {
        if (recording) return;
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            micStatus.setText("Asking for the microphone permission…");
            act.requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 7);
            return;
        }
        stopPlayback();
        recording = true;
        level = 0;
        micStatus.setText("Recording 5 s… speak or tap near the microphone.");
        recThread = new Thread(this::recordLoop, "hwtest-mic");
        recThread.start();
    }

    @Override
    void onPermission(String permission, boolean granted) {
        if (!Manifest.permission.RECORD_AUDIO.equals(permission)) return;
        if (granted) record();
        else micStatus.setText("Microphone permission denied.");
    }

    /** Runs on the recording thread. Posts results back to the main thread. */
    private void recordLoop() {
        String result;
        short[] buf = new short[MIC_RATE * MIC_SECONDS];
        int pos = 0;
        int peak = 0;
        AudioRecord r = null;
        try {
            int min = AudioRecord.getMinBufferSize(MIC_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            if (min <= 0) throw new IllegalStateException("getMinBufferSize() = " + min);
            r = new AudioRecord(MediaRecorder.AudioSource.MIC, MIC_RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, Math.max(min, MIC_RATE / 5 * 2) * 2);
            if (r.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("AudioRecord not initialized");
            r.startRecording();
            if (r.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) throw new IllegalStateException("startRecording() did not start");
            while (recording && pos < buf.length) {
                int n = r.read(buf, pos, Math.min(MIC_RATE / 10, buf.length - pos));
                if (n < 0) throw new IllegalStateException("read() returned " + n);
                int chunkPeak = 0;
                for (int i = pos; i < pos + n; i++) chunkPeak = Math.max(chunkPeak, Math.abs((int) buf[i]));
                peak = Math.max(peak, chunkPeak);
                level = chunkPeak;
                pos += n;
                final int p = pos;
                act.handler.post(() -> showLevel(p));
            }
            result = Ui.f("Recorded %.1f s · peak %s", pos / (float) MIC_RATE, dbfs(peak))
                    + (peak == 0 ? "\nAll samples are zero: the microphone path gives silence." : "\nPress L to listen.");
        } catch (RuntimeException ex) {
            result = "Recording failed: " + ex.getMessage();
        } finally {
            if (r != null) {
                try {
                    r.stop();
                } catch (IllegalStateException ignored) {
                    // never started
                }
                r.release();
            }
        }
        final short[] data = buf;
        final int len = pos;
        final String msg = result;
        act.handler.post(() -> {
            recording = false;
            if (closed) return; // screen left while recording: drop the samples
            rec = len > 0 ? data : null;
            recLen = len;
            level = 0;
            meter.setProgress(0);
            micStatus.setText(msg);
        });
    }

    private void showLevel(int pos) {
        if (!recording || meter == null) return;
        // dBFS from -60 to 0 mapped onto the bar.
        double db = level > 0 ? 20 * Math.log10(level / 32768.0) : -90;
        meter.setProgress((int) Math.max(0, Math.min(100, (db + 60) * 100 / 60)));
        micStatus.setText(Ui.f("Recording… %.1f s · level %s", pos / (float) MIC_RATE, dbfs(level)));
    }

    private static String dbfs(int peak) {
        if (peak <= 0) return "silence";
        return Ui.f("%.1f dBFS", 20 * Math.log10(peak / 32768.0));
    }

    private void listen() {
        if (recording) return;
        if (rec == null || recLen == 0) {
            micStatus.setText("Nothing recorded yet: press M first.");
            return;
        }
        stopPlayback();
        try {
            playback = track(MIC_RATE, recLen);
            int w = playback.write(rec, 0, recLen);
            if (w < 0) throw new IllegalStateException("write() returned " + w);
            playback.play();
            micStatus.setText(Ui.f("Playing back %.1f s.", recLen / (float) MIC_RATE));
        } catch (RuntimeException ex) {
            micStatus.setText("Playback failed: " + ex.getMessage());
            stopPlayback();
        }
    }

    private void refresh() {
        if (vols == null) return;
        if (tone != null) {
            int head = tone.getPlaybackHeadPosition();
            AudioDeviceInfo d = tone.getRoutedDevice();
            toneStatus.setText(Ui.f("Playing %d Hz · position %s · underruns %d\nrouted to %s", FREQS[freq],
                    lastHead < 0 ? "…" : head != lastHead ? "moving" : "STUCK", tone.getUnderrunCount(), d != null ? type(d.getType()) : "none"));
            lastHead = head;
        }
        if (am == null) {
            vols.setText("AudioManager not available.");
            return;
        }
        int[] streams = {AudioManager.STREAM_MUSIC, AudioManager.STREAM_RING, AudioManager.STREAM_NOTIFICATION,
            AudioManager.STREAM_ALARM, AudioManager.STREAM_VOICE_CALL, AudioManager.STREAM_SYSTEM};
        String[] names = {"media", "ring", "notification", "alarm", "call", "system"};
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < streams.length; i++) {
            b.append(Ui.f("%-13s %2d/%-2d%s\n", names[i], am.getStreamVolume(streams[i]), am.getStreamMaxVolume(streams[i]),
                    am.isStreamMute(streams[i]) ? " muted" : ""));
        }
        int rm = am.getRingerMode();
        b.append("ringer mode   ").append(rm == AudioManager.RINGER_MODE_NORMAL ? "sound" : rm == AudioManager.RINGER_MODE_VIBRATE ? "vibrate" : "silent");
        b.append(" · mic muted ").append(Ui.yes(am.isMicrophoneMute()));
        b.append("\noutputs ").append(devices(am.getDevices(AudioManager.GET_DEVICES_OUTPUTS)));
        b.append("\ninputs  ").append(devices(am.getDevices(AudioManager.GET_DEVICES_INPUTS)));
        vols.setText(b);
    }

    private static String devices(AudioDeviceInfo[] ds) {
        if (ds.length == 0) return "none";
        StringBuilder b = new StringBuilder();
        for (AudioDeviceInfo d : ds) {
            if (b.length() > 0) b.append(", ");
            b.append(type(d.getType()));
        }
        return b.toString();
    }

    static String type(int t) {
        switch (t) {
            case AudioDeviceInfo.TYPE_BUILTIN_EARPIECE: return "earpiece";
            case AudioDeviceInfo.TYPE_BUILTIN_SPEAKER: return "speaker";
            case AudioDeviceInfo.TYPE_WIRED_HEADSET: return "headset";
            case AudioDeviceInfo.TYPE_WIRED_HEADPHONES: return "headphones";
            case AudioDeviceInfo.TYPE_BLUETOOTH_SCO: return "bt-sco";
            case AudioDeviceInfo.TYPE_BLUETOOTH_A2DP: return "bt-a2dp";
            case AudioDeviceInfo.TYPE_BUILTIN_MIC: return "mic";
            case AudioDeviceInfo.TYPE_TELEPHONY: return "telephony";
            case AudioDeviceInfo.TYPE_USB_DEVICE: return "usb";
            case AudioDeviceInfo.TYPE_USB_HEADSET: return "usb-headset";
            case 25: return "remote-submix";   // AudioDeviceInfo.TYPE_REMOTE_SUBMIX, which Android 11 does not name
            case AudioDeviceInfo.TYPE_FM_TUNER: return "fm";
            default: return "type " + t;
        }
    }
}
