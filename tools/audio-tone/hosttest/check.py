# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Checks of audio-tone on the host; run.sh runs it (standard library only).

    python3 -I check.py <host build> <fake-card build> <work folder> <ARM binary or -> <NDK bin or ->

Prints one line per check, "ok   <check>", "FAIL <check>: <why>" or "skip <check>: <why>".

1. gen, host build: byte count, interleaving, every sample within 1 LSB of the ideal tone,
   peak within 1 LSB of the requested level, frequency by zero crossings within 1 %, the fades
   (first and last sample 0, rise and fall monotonic), the same bytes twice, a pinned sha256.
2. Refusals: out-of-range or malformed arguments give rc 2 and nothing on standard output; play
   refuses before it opens anything.
3. play, info and ctl of the host build against a folder with no device and with plain files.
4. play, info and ctl against the simulated card (fake-alsa.c): play writes exactly the frames
   gen writes, the fallback when the driver refuses the period, underrun, timeout, busy device,
   control listing, reading, setting, refusals that write nothing.
5. The ARM binary: 32-bit ARM, static, no interpreter, no dynamic section, the recorded sha256,
   no path of the build machine; its gen output is compared when qemu-arm is installed.
"""

import hashlib
import math
import os
import re
import shutil
import struct
import subprocess
import sys

# sha256 of `audio-tone gen` with the defaults (1000 Hz, -30 dBFS, 200 ms, 48000 Hz, 2 channels).
# The generator is integer-only, so every build of the program must give these bytes.
GEN_DEFAULT_SHA256 = "72839532596c94ad5a86cd63a6b7e02729cdf713820a4f02ac5b0572c7027617"

RESULT_RE = re.compile(r"^AUDIOTONE RESULT rc=(\d+) ([a-z_]+)$")
results = {"ok": 0, "FAIL": 0, "skip": 0}


def report(kind, name, why=""):
    results[kind] += 1
    print(f"{kind:4} {name}" + (f": {why}" if why else ""), flush=True)


def check(name, cond, why=""):
    report("ok" if cond else "FAIL", name, "" if cond else why)
    return cond


def run(cmd, env=None, timeout=60):
    e = dict(os.environ)
    e.pop("FAKE_ALSA", None)
    e.update(env or {})
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e, timeout=timeout)
    return p.returncode, p.stdout, p.stderr.decode("ascii", "replace")


# ---------------------------------------------------------------------------------------------
# 1. gen


def ideal(f, a, ms, rate, ch):
    """The tone gen promises, in floating point: frames, fade, phase step, peak and samples."""
    frames = rate * ms // 1000
    fade = rate * 5 // 1000
    inc = (f * 2**33 + rate) // (2 * rate)  # round(f * 2^32 / rate)
    amp = 32767 * 10 ** (a / 20)

    def env(i):
        g = 1.0
        for j in (i, frames - 1 - i):
            if j < fade:
                g = min(g, math.sin(math.pi / 2 * j / fade) ** 2)
        return g

    sines = [math.sin(2 * math.pi * ((i * inc) % 2**32) / 2**32) for i in range(frames)]
    values = [amp * env(i) * sines[i] for i in range(frames)]
    return frames, fade, inc, amp, sines, values


def upward_crossings(x, lo, hi):
    times = []
    for i in range(lo, hi - 1):
        if x[i] < 0 <= x[i + 1] and x[i + 1] != x[i]:
            times.append(i + (-x[i]) / (x[i + 1] - x[i]))
    return times


def check_gen_case(host, args, f, a, ms, rate, ch, aligned_half=0):
    label = f"gen {' '.join(args) or '(defaults)'}"
    rc, out, err = run([host, "gen"] + args)
    if not check(f"{label}: rc 0", rc == 0 and err.rstrip().endswith("AUDIOTONE RESULT rc=0 ok"), f"rc={rc} {err[-200:]}"):
        return None
    frames, fade, inc, amp, sines, values = ideal(f, a, ms, rate, ch)
    if not check(f"{label}: {frames} frames x {ch} channels x 2 bytes", len(out) == frames * ch * 2,
                 f"got {len(out)} bytes"):
        return None
    pcm = struct.unpack(f"<{frames * ch}h", out)
    s = list(pcm[0::ch])
    if ch > 1:
        check(f"{label}: interleaved, both channels equal",
              all(pcm[i * ch + c] == s[i] for i in range(frames) for c in range(ch)))
    check(f"{label}: first and last sample 0", all(v == 0 for v in pcm[:ch] + pcm[-ch:]),
          f"first {pcm[:ch]} last {pcm[-ch:]}")
    worst = max(abs(s[i] - values[i]) for i in range(frames))
    check(f"{label}: every sample within 1 LSB of the ideal tone", worst <= 1.0, f"worst {worst:.3f}")

    steady = range(fade, frames - fade)
    if len(steady):
        peak = max(abs(s[i]) for i in steady)
        want = amp * max(abs(sines[i]) for i in steady)
        check(f"{label}: peak {peak} within 1 LSB of {a} dBFS ({want:.2f})", abs(peak - want) <= 1.0,
              f"peak {peak} want {want:.2f}")
    cycles = f * len(steady) / rate
    if f * 8 <= rate and cycles >= 10:
        t = upward_crossings(s, fade, frames - fade)
        est = (len(t) - 1) * rate / (t[-1] - t[0]) if len(t) > 1 else 0
        check(f"{label}: frequency by zero crossings {est:.2f} Hz within 1 % of {f}",
              abs(est - f) <= 0.01 * f, f"{est:.3f} Hz")
    else:
        report("skip", f"{label}: frequency", "too few cycles or too close to rate/2")

    # Fades: the gain estimated from each sample, s / (A sin), may only rise over the first 5 ms and
    # only fall over the last 5 ms, within what rounding to integers allows.
    def env_points(indices):
        pts = []
        for i in indices:
            d = amp * sines[i]
            if abs(d) >= 4:
                pts.append((s[i] / d, 0.5 / abs(d)))
        return pts

    def monotonic(pts):
        return all(b[0] >= a_[0] - a_[1] - b[1] - 1e-9 for a_, b in zip(pts, pts[1:]))

    rise = env_points(range(0, fade))
    fall = env_points(range(frames - 1, frames - 1 - fade, -1))
    check(f"{label}: fade-in rises monotonically", monotonic(rise) and rise[0][0] < 0.25 and rise[-1][0] > 0.95,
          f"{[round(p[0], 3) for p in rise[:4]]}..{[round(p[0], 3) for p in rise[-3:]]}")
    check(f"{label}: fade-out falls monotonically", monotonic(fall) and fall[0][0] < 0.25 and fall[-1][0] > 0.95,
          f"{[round(p[0], 3) for p in fall[:4]]}..{[round(p[0], 3) for p in fall[-3:]]}")
    if aligned_half:
        # A sample falls on every crest (rate a multiple of 4 * hz): the peak of each half cycle
        # is round(A * gain).
        peaks = [max(abs(v) for v in s[k:k + aligned_half]) for k in range(0, fade, aligned_half)]
        tail = [max(abs(v) for v in s[k - aligned_half:k]) for k in range(frames, frames - fade, -aligned_half)]
        level = round(amp)
        check(f"{label}: half-cycle peaks rise to the level over the fade-in",
              peaks == sorted(peaks) and peaks[0] < level and abs(max(abs(v) for v in s[fade:fade + aligned_half]) - level) <= 1,
              f"{peaks}")
        check(f"{label}: half-cycle peaks fall from the level over the fade-out", tail == sorted(tail), f"{tail}")
    return out


def check_gen(host, work):
    cases = [
        ([], 1000, -30, 200, 48000, 2, 24),
        (["-f", "440", "-a", "-6", "-t", "500", "-r", "44100", "-n", "1"], 440, -6, 500, 44100, 1, 0),
        (["-f20", "-a-60", "-t3000", "-r8000"], 20, -60, 3000, 8000, 2, 0),
        (["-f", "3000", "-a", "-20", "-t", "10", "-r", "8000", "-n", "1"], 3000, -20, 10, 8000, 1, 0),
        (["-f", "8000", "-a", "-12", "-t", "100", "-r", "48000"], 8000, -12, 100, 48000, 2, 0),
        (["-f", "1000", "-a", "-6", "-t", "50", "-r", "8000"], 1000, -6, 50, 8000, 2, 4),
        (["-f", "997", "-a", "-45", "-t", "333", "-r", "11025", "-n", "1"], 997, -45, 333, 11025, 1, 0),
    ]
    first = None
    for args, f, a, ms, rate, ch, half in cases:
        out = check_gen_case(host, args, f, a, ms, rate, ch, half)
        if first is None:
            first = out
    rc, again, _ = run([host, "gen"])
    check("gen: the same bytes on a second run", first is not None and again == first)
    digest = hashlib.sha256(again).hexdigest()
    check("gen: default output has the pinned sha256", digest == GEN_DEFAULT_SHA256, digest)
    with open(os.path.join(work, "gen-default.raw"), "wb") as fh:
        fh.write(again)
    return again


# ---------------------------------------------------------------------------------------------
# 2. refusals

BAD_TONE = [
    ["-f", "19"], ["-f", "8001"], ["-a", "-5"], ["-a", "0"], ["-a", "6"], ["-a", "-61"],
    ["-t", "9"], ["-t", "3001"], ["-r", "7999"], ["-r", "48001"], ["-n", "0"], ["-n", "3"],
    ["-f", "4000", "-r", "8000"], ["-f", "abc"], ["-f"], ["-f", "1e3"], ["-f", "1000x"],
    ["-a", "--30"], ["-t", "+"], ["-f", "99999999999999999999"], ["-x", "1"], ["extra"], ["-"],
]


def check_refusals(host):
    for args in BAD_TONE + [["-c", "0"], ["-d", "1"]]:
        rc, out, err = run([host, "gen"] + args)
        check(f"gen {' '.join(args)}: refused, nothing written",
              rc == 2 and out == b"" and re.search(r"AUDIOTONE RESULT rc=2 (refused|usage)\s*$", err),
              f"rc={rc} stdout={len(out)} bytes {err[-120:]!r}")
    for args in BAD_TONE + [["-c", "32"], ["-d", "64"], ["-c", "-1"]]:
        rc, out, _ = run([host, "play"] + args)
        text = out.decode("ascii", "replace")
        check(f"play {' '.join(args)}: refused before opening",
              rc == 2 and "AUDIOTONE open" not in text and last_result(text) == (2, last_word(text)),
              f"rc={rc} {text[-160:]!r}")
    rc, out, _ = run([host])
    check("no command: usage, rc 2", rc == 2 and "AUDIOTONE usage" in out.decode() and last_result(out.decode()) == (2, "usage"))
    rc, out, _ = run([host, "help"])
    check("help: rc 0", rc == 0 and last_result(out.decode()) == (0, "ok"))
    rc, out, _ = run([host, "bogus"])
    check("unknown command: rc 2", rc == 2 and "unknown command 'bogus'" in out.decode())


def last_result(text):
    lines = text.rstrip("\n").split("\n")
    m = RESULT_RE.match(lines[-1]) if lines else None
    return (int(m.group(1)), m.group(2)) if m else None


def last_word(text):
    r = last_result(text)
    return r[1] if r else None


def check_format(name, rc, text):
    lines = text.rstrip("\n").split("\n")
    check(f"{name}: every line starts with AUDIOTONE, the last is RESULT rc={rc}",
          all(line.startswith("AUDIOTONE ") for line in lines) and last_result(text) is not None and last_result(text)[0] == rc,
          f"{lines[-1]!r}")


# ---------------------------------------------------------------------------------------------
# 3. host build against a scratch folder


def check_plain_files(host, work):
    snd = os.path.join(work, "snd")
    shutil.rmtree(snd, ignore_errors=True)
    for cmd, want in ((["play"], (3, "open_failed")), (["info"], (3, "open_failed")),
                      (["ctl", "list"], (3, "open_failed")), (["ctl", "get", "x"], (3, "open_failed"))):
        rc, out, _ = run([host] + cmd)
        text = out.decode()
        check(f"no device folder: {' '.join(cmd)} -> rc {want[0]} {want[1]}",
              rc == want[0] and last_result(text) == want and "ENOENT" in text, text[-160:])
        check_format(f"no device folder: {' '.join(cmd)}", rc, text)
    os.makedirs(snd)
    for leaf in ("pcmC0D0p", "controlC0"):
        open(os.path.join(snd, leaf), "wb").close()
    for cmd in (["play"], ["info"], ["ctl", "list"]):
        rc, out, _ = run([host] + cmd)
        text = out.decode()
        check(f"plain files: {' '.join(cmd)} -> rc 4 ioctl_failed (ENOTTY)",
              rc == 4 and last_result(text) == (4, "ioctl_failed") and "errno=ENOTTY" in text, text[-160:])
    rc, out, _ = run([host, "ctl", "list"])
    check("plain files: nothing was written into them",
          all(os.path.getsize(os.path.join(snd, leaf)) == 0 for leaf in ("pcmC0D0p", "controlC0")))


# ---------------------------------------------------------------------------------------------
# 4. simulated card


def fake_run(fake, work, args, mode=None, timeout=60):
    cap = os.path.join(work, "fake-pcm.raw")
    log = os.path.join(work, "fake-ioctl.log")
    for p in (cap, log):
        if os.path.exists(p):
            os.remove(p)
    env = {"FAKE_ALSA_PCM": cap, "FAKE_ALSA_LOG": log}
    if mode:
        env["FAKE_ALSA"] = mode
    rc, out, _ = run([fake] + args, env, timeout)
    data = open(cap, "rb").read() if os.path.exists(cap) else b""
    ioctls = open(log).read() if os.path.exists(log) else ""
    return rc, out.decode(), data, ioctls


def check_fake(fake, host, work, gen_default):
    rc, text, data, log = fake_run(fake, work, ["play"])
    check_format("fake play", rc, text)
    check("fake play: rc 0 ok", rc == 0 and last_result(text) == (0, "ok"), text[-300:])
    check("fake play: the frames written are exactly gen's", data == gen_default, f"{len(data)} vs {len(gen_default)} bytes")
    check("fake play: reports what the driver accepted",
          re.search(r"^AUDIOTONE hw_params access=RW_INTERLEAVED format=S16_LE rate=48000 channels=2 .*period_frames=960 periods=4 buffer_frames=3840", text, re.M)
          and "AUDIOTONE write frames_written=9600 of=9600" in text and "AUDIOTONE drain ok" in text, text)
    order = [ln.split()[0] for ln in log.splitlines()]
    check("fake play: refine, hw_params, sw_params, prepare, drain in that order",
          order == ["HW_REFINE", "HW_PARAMS", "SW_PARAMS", "PREPARE", "DRAIN"], str(order))

    args = ["-f", "440", "-a", "-12", "-t", "50", "-r", "8000", "-n", "1"]
    rc, text, data, _ = fake_run(fake, work, ["play"] + args)
    _, want, _ = run([host, "gen"] + args)
    check("fake play mono 8 kHz: frames written are exactly gen's", rc == 0 and data == want and len(want) == 800)

    rc, text, _, log = fake_run(fake, work, ["play", "-t", "100"], "nofixed")
    check("fake play, driver refuses the period: second attempt with the driver's choice",
          rc == 0 and "attempt=1 period_frames=960 periods=4 result=EINVAL" in text
          and "attempt=2 period_frames=driver periods=driver result=ok" in text and "period_frames=480" in text, text[-400:])
    rc, text, _, _ = fake_run(fake, work, ["play"], "norate")
    check("fake play, rate not supported: rc 4 not_supported, supported range shown",
          rc == 4 and last_result(text) == (4, "not_supported") and re.search(r"hw_supported .*rate=8000 ", text), text[-300:])
    rc, text, data, log = fake_run(fake, work, ["play"], "underrun")
    check("fake play, underrun: rc 5, stops and drops", rc == 5 and last_result(text) == (5, "underrun")
          and "ERROR underrun errno=EPIPE" in text and "DROP" in log and len(data) < 9600 * 4, text[-300:])
    rc, text, _, log = fake_run(fake, work, ["play", "-t", "10"], "stall", timeout=30)
    check("fake play, driver takes nothing: rc 6 timeout", rc == 6 and last_result(text) == (6, "timeout") and "DROP" in log, text[-300:])
    rc, text, _, _ = fake_run(fake, work, ["play"], "busy")
    check("fake play, device in use: rc 3, EBUSY, nothing waits", rc == 3 and "errno=EBUSY" in text)
    rc, text, _, _ = fake_run(fake, work, ["play", "-d", "1"])
    check("fake play on a device without playback: rc 3", rc == 3 and "ENOENT" in text)

    rc, text, _, _ = fake_run(fake, work, ["info"])
    check_format("fake info", rc, text)
    check("fake info: card, both PCM devices, the selected playback device",
          rc == 0 and "AUDIOTONE ctl_version 2.0.7" in text and "id='fake'" in text
          and "pcm_device card=0 device=0 subdevice=0 stream=playback" in text
          and "pcm_device card=0 device=1 subdevice=0 stream=capture" in text
          and "AUDIOTONE pcm_info card=0 device=0" in text, text)
    rc, text, _, _ = fake_run(fake, work, ["info", "-d", "1"])
    check("fake info -d 1 (capture only): rc 3 not_found", rc == 3 and last_result(text) == (3, "not_found"))

    rc, text, _, _ = fake_run(fake, work, ["ctl", "list"])
    check_format("fake ctl list", rc, text)
    check("fake ctl list: every control, limits, item names, quoting",
          rc == 0 and "ctl_count controls=11 listed=11" in text
          and "name='Speaker Volume' index=0 device=0 subdevice=0 type=INTEGER access=rw count=2 min=0 max=124 step=0" in text
          and "type=ENUMERATED access=rw count=1 items=4 names='ZERO','RX1','RX2','IIR1'" in text
          and "type=INTEGER64 access=rw count=1 min=-1000000000000 max=1000000000000 step=0" in text
          and "name='Odd \\x27name'" in text and "access=rw+volatile+inactive" in text, text)

    cases = [
        (["get", "Speaker Volume"], 0, "ok", ["values=50,50"], False),
        (["get", "#3"], 0, "ok", ["values=0 value_names='ZERO'"], False),
        (["get", "Data"], 0, "ok", ["values=deadbeef"], False),
        (["get", "Big Gain"], 0, "ok", ["values=-5000000000"], False),
        (["get", "Dup Name"], 2, "ambiguous", ["ctl_match numid=4", "ctl_match numid=5"], False),
        (["get", "Nope"], 3, "not_found", [], False),
        (["get", "#99"], 3, "not_found", [], False),
        (["get", "#x"], 2, "usage", [], False),
        (["set", "Speaker Volume", "60"], 0, "ok", ["ctl_before", "values=50,50", "ctl_after", "values=60,60"], True),
        (["set", "Speaker Volume", "60,61"], 0, "ok", ["values=60,61"], True),
        (["set", "RX1 MIX1 INP1", "RX2"], 0, "ok", ["values=2 value_names='RX2'"], True),
        (["set", "#3", "3"], 0, "ok", ["values=3 value_names='IIR1'"], True),
        (["set", "Stepped", "-80"], 0, "ok", ["values=-80"], True),
        (["set", "Speaker Switch", "on"], 0, "ok", ["values=1"], True),
        (["set", "Big Gain", "-999999999999"], 0, "ok", ["values=-999999999999"], True),
        (["set", "Clamping", "7"], 7, "readback_differs", ["values=5", "WARN"], True),
        (["set", "Speaker Volume", "125"], 2, "refused", ["limit=0..124"], False),
        (["set", "Speaker Volume", "-1"], 2, "refused", ["limit=0..124"], False),
        (["set", "Speaker Volume", "1,2,3"], 2, "refused", [], False),
        (["set", "Speaker Volume", "1,,2"], 2, "refused", [], False),
        (["set", "Speaker Volume", "x"], 2, "refused", [], False),
        (["set", "RX1 MIX1 INP1", "4"], 2, "refused", ["limit=0..3"], False),
        (["set", "RX1 MIX1 INP1", "RX9"], 2, "refused", [], False),
        (["set", "Stepped", "-81"], 2, "refused", ["multiple of step"], False),
        (["set", "Speaker Switch", "2"], 2, "refused", [], False),
        (["set", "Big Gain", "1000000000001"], 2, "refused", [], False),
        (["set", "Read Only", "1"], 2, "refused", ["not writable"], False),
        (["set", "Data", "1"], 2, "refused", ["BYTES is not supported"], False),
        (["set", "Speaker Volume"], 2, "usage", [], False),
        (["list", "extra"], 2, "usage", [], False),
        (["frob"], 2, "usage", [], False),
        (["set", "-c", "1", "x", "1"], 3, "open_failed", [], False),
    ]
    for args, want_rc, word, needles, writes in cases:
        rc, text, _, log = fake_run(fake, work, ["ctl"] + args)
        name = f"fake ctl {' '.join(args)}"
        check(f"{name}: rc {want_rc} {word}" + (", written" if writes else ", nothing written"),
              rc == want_rc and last_result(text) == (want_rc, word) and all(n in text for n in needles)
              and (("WRITE numid=" in log) == writes), text[-300:])
    check_format("fake ctl set", *fake_run(fake, work, ["ctl", "set", "Speaker Volume", "60"])[:2])


# ---------------------------------------------------------------------------------------------
# 5. ARM binary


def check_arm(arm, ndk, gen_default):
    if arm == "-" or not os.path.exists(arm):
        report("skip", "ARM binary", "out/audio-tone missing and no NDK to build it")
        return
    blob = open(arm, "rb").read()
    ident = blob[:16]
    check("arm: ELF, 32-bit, little-endian", ident[:4] == b"\x7fELF" and ident[4] == 1 and ident[5] == 1)
    e_type, e_machine, _, e_entry, e_phoff, e_shoff, e_flags, _, e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = \
        struct.unpack_from("<HHIIIIIHHHHHH", blob, 16)
    check("arm: machine ARM, executable (ET_EXEC), EABI version 5", e_machine == 40 and e_type == 2 and e_flags >> 24 == 5,
          f"machine {e_machine} type {e_type} flags {e_flags:#x}")
    phdrs = [struct.unpack_from("<IIIIIIII", blob, e_phoff + i * e_phentsize) for i in range(e_phnum)]
    types = [p[0] for p in phdrs]
    check("arm: no program interpreter (PT_INTERP), no dynamic segment (PT_DYNAMIC)", 3 not in types and 2 not in types, str(types))
    stack = [p for p in phdrs if p[0] == 0x6474E551]
    check("arm: stack not executable", len(stack) == 1 and not stack[0][6] & 1)
    entry_ok = any(p[0] == 1 and p[6] & 1 and p[2] <= (e_entry & ~1) < p[2] + p[5] for p in phdrs)
    check("arm: entry point in an executable segment", entry_ok, f"{e_entry:#x}")
    shdrs = [struct.unpack_from("<IIIIIIIIII", blob, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    strtab = shdrs[e_shstrndx]
    names = [blob[strtab[4] + s[0]:blob.index(b"\0", strtab[4] + s[0])].decode() for s in shdrs]
    check("arm: no dynamic linking sections", not {".dynamic", ".interp", ".dynsym", ".dynstr", ".got", ".plt"} & set(names), str(names))
    check("arm: no path of a build machine in the binary",
          not re.search(rb"/(Users|home|private|tmp)/", blob))
    sha_file = arm + ".sha256"
    if os.path.exists(sha_file):
        want = open(sha_file).read().split()[0]
        check("arm: matches out/audio-tone.sha256", hashlib.sha256(blob).hexdigest() == want)
    if shutil.which("file"):
        out = subprocess.run(["file", "-b", arm], stdout=subprocess.PIPE).stdout.decode()
        check("arm: `file` says 32-bit ARM, statically linked",
              "ELF 32-bit LSB" in out and "ARM" in out and "statically linked" in out and "interpreter" not in out, out.strip())
    readelf = os.path.join(ndk, "llvm-readelf") if ndk != "-" else ""
    if readelf and os.path.exists(readelf):
        out = subprocess.run([readelf, "-h", "-l", "-S", arm], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode()
        dyn = subprocess.run([readelf, "-d", arm], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode()
        check("arm: llvm-readelf: ELF32 ARM EXEC, no INTERP, no dynamic section",
              re.search(r"Class:\s+ELF32", out) and re.search(r"Machine:\s+ARM", out) and re.search(r"Type:\s+EXEC", out)
              and not re.search(r"^\s+(INTERP|DYNAMIC)\s", out, re.M) and ".dynamic" not in out
              and (not dyn.strip() or "no dynamic section" in dyn), out[-300:] + dyn[-200:])
    qemu = shutil.which("qemu-arm") or shutil.which("qemu-arm-static")
    if qemu:
        rc, out, _ = run([qemu, arm, "gen"])
        check("arm under qemu: gen gives the same bytes as the host build", rc == 0 and out == gen_default)
    else:
        report("skip", "arm under qemu", "no qemu-arm on this computer")


def main():
    host, fake, work, arm, ndk = sys.argv[1:6]
    gen_default = check_gen(host, work)
    check_refusals(host)
    check_plain_files(host, work)
    check_fake(fake, host, work, gen_default)
    check_arm(arm, ndk, gen_default)
    print(f"CHECKS pass={results['ok']} fail={results['FAIL']} skip={results['skip']}")
    return 1 if results["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
