#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""Compares the runs of bb10-amp-finder.sh taken while BB10 was quiet, while it played a sound
through the speaker and after, and names what follows the sound. Host side, Python 3 standard
library only.

  python3 -I tools/audio-probe/amp-finder-diff.py quiet.txt playing.txt [after.txt] [--json out.json]

Each file is the saved output of one or more runs of the sample stage, any number of samples.
The files are taken by position (quiet, playing, after); the label in their lines is only
checked against the position.

Every field of every item (a TLMM pin, a PM GPIO, an MPP, a regulator, an RPM status word) is
judged on its own:
  follows playback  one value in every quiet sample, one value in every playing sample, and the
                    two differ. What the after samples show: back to quiet, stays (the playing
                    value) or mixed
  noisy             more than one value within the quiet or the playing samples (an input pin,
                    a counter); listed with how often each value was seen, not judged
Then a short list of candidates for the amplifier enable is drawn from the fields that follow.

Exit: 0 it ran, 1 the JSON file could not be written, 2 usage or input it does not recognise.
"""

import argparse
import json
import re
import sys
from collections import Counter, OrderedDict

KINDS = OrderedDict([("tlmm", "gpio"), ("pmgpio", "gpio"), ("mpp", "mpp"), ("reg", "name"), ("rpm", "word")])
META = ("note", "VERDICT", "FAIL", "check", "lastlog")
ROLES = ("quiet", "playing", "after")
SAMPLE_RE = re.compile(r"^sample=(\d+)/(\d+)$")
FIELD_RE = re.compile(r"^([a-z0-9_]+)=(\S*)$")
LABEL_RE = re.compile(r"^[a-z0-9-]+$")
ABSENT = "-"


class InputError(Exception):
    pass


def shorten(text, n=100):
    return text if len(text) <= n else text[:n] + "..."


def parse(path):
    """Reads one saved output. Returns (labels, samples, warnings); a sample maps an item key
    (kind, id) to an ordered {field: value}."""
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError as e:
        raise InputError("%s: cannot read: %s" % (path, e.strerror or e))
    labels, samples, warnings = [], [], []
    current, current_tag = None, None
    verdict_ok = False
    with fh:
        for no, line in enumerate(fh, 1):
            text = line.rstrip("\r\n")
            tok = text.split()
            if not tok:
                continue
            where = "%s:%d" % (path, no)
            if tok[0] != "AMPFIND" or len(tok) < 2:
                raise InputError("%s: not a line of bb10-amp-finder.sh: %s" % (where, shorten(text)))
            if tok[1] in META:
                rest = " ".join(tok[2:])
                if tok[1] == "VERDICT" and rest == "sample ok":
                    verdict_ok = True
                elif tok[1] in ("VERDICT", "FAIL"):
                    warnings.append("%s: %s %s" % (where, tok[1], shorten(rest)))
                continue
            if len(tok) < 4 or not LABEL_RE.match(tok[1]) or not SAMPLE_RE.match(tok[2]):
                raise InputError("%s: not a line of bb10-amp-finder.sh: %s" % (where, shorten(text)))
            label, tag, kind = tok[1], tok[2], tok[3]
            if label not in labels:
                labels.append(label)
            if kind in ("raw", "FAIL"):
                if kind == "FAIL":
                    warnings.append("%s: %s %s failed: %s" % (where, label, tag, shorten(" ".join(tok[4:]))))
                continue
            if kind not in KINDS:
                raise InputError("%s: unknown item kind '%s' (known: %s)" % (where, kind, ", ".join(KINDS)))
            fields = OrderedDict()
            for t in tok[4:]:
                m = FIELD_RE.match(t)
                if not m:
                    raise InputError("%s: '%s' is not key=value in: %s" % (where, shorten(t, 40), shorten(text)))
                fields[m.group(1)] = m.group(2)
            ident = KINDS[kind]
            if ident not in fields:
                raise InputError("%s: %s item without %s=: %s" % (where, kind, ident, shorten(text)))
            key = (kind, fields.pop(ident))
            # A new sample starts with a new sample= token or when an item comes round again
            # (two runs of one sample each, saved into one file).
            if current is None or (label, tag) != current_tag or key in current:
                current = OrderedDict()
                samples.append(current)
                current_tag = (label, tag)
            current[key] = fields
    if samples and not verdict_ok:
        warnings.append("%s: no 'AMPFIND VERDICT sample ok' line: the run may have been cut short" % path)
    return labels, samples, warnings


def item_name(key, fields):
    kind, ident = key
    name = "%s %s=%s" % (kind, KINDS[kind], ident)
    if kind == "rpm" and fields.get("name"):
        name += " name=" + fields["name"]
    return name


def sort_key(key, order):
    kind, ident = key
    return (list(KINDS).index(kind), int(ident) if ident.isdigit() else order[key])


def after_of(values, quiet, playing):
    """What the after samples show for one field (or a tuple of fields)."""
    if values is None:
        return "not sampled"
    if not values:
        return "not seen"
    if all(v == quiet for v in values):
        return "back to quiet"
    if all(v == playing for v in values):
        return "stays"
    return "mixed"


def counts(values):
    c = Counter(values)
    return OrderedDict((v, c[v]) for v in sorted(c, key=lambda v: (-c[v], v)))


def analyse(runs):
    """runs: OrderedDict role -> list of samples (after may be missing)."""
    order = OrderedDict()
    for role in ROLES:
        for sample in runs.get(role, []):
            for key in sample:
                order.setdefault(key, len(order))
    follows, noisy, unseen = [], [], []
    tables = {}
    for key in sorted(order, key=lambda k: sort_key(k, order)):
        obs = OrderedDict((role, [s[key] for s in runs[role] if key in s]) for role in runs)
        if not obs["quiet"] or not obs["playing"]:
            unseen.append("%s %s=%s" % (key[0], KINDS[key[0]], key[1]))
            continue
        names = []
        for role in obs:
            for o in obs[role]:
                for f in o:
                    if f not in names:
                        names.append(f)
        values = OrderedDict((f, OrderedDict((role, [o.get(f, ABSENT) for o in obs[role]]) for role in obs))
                             for f in names)
        tables[key] = values
        last = obs["playing"][-1]
        name = item_name(key, last)
        moved, varied = [], []
        for f in names:
            q, p = values[f]["quiet"], values[f]["playing"]
            if len(set(q)) > 1 or len(set(p)) > 1:
                varied.append(OrderedDict([("field", f)] + [(role, counts(values[f][role])) for role in obs]))
            elif q[0] != p[0]:
                a = values[f].get("after")
                moved.append(OrderedDict([("field", f), ("quiet", q[0]), ("playing", p[0]),
                                          ("after", after_of(a, q[0], p[0]))]))
        if moved:
            fs = [m["field"] for m in moved]
            if "after" in obs:
                rows = [tuple(o.get(f, ABSENT) for f in fs) for o in obs["after"]]
            else:
                rows = None
            after = after_of(rows, tuple(m["quiet"] for m in moved), tuple(m["playing"] for m in moved))
            follows.append(OrderedDict([("item", name), ("kind", key[0]), ("id", key[1]), ("fields", moved),
                                        ("after", after), ("also_noisy", [v["field"] for v in varied]),
                                        ("quiet_state", state(values, "quiet")),
                                        ("playing_state", state(values, "playing"))]))
        if varied:
            n = OrderedDict((role, len(obs[role])) for role in obs)
            noisy.append(OrderedDict([("item", name), ("kind", key[0]), ("id", key[1]), ("samples", n),
                                      ("fields", varied)]))
    return follows, noisy, unseen, tables


def state(values, role):
    """The item as one line, for fields constant within the role; others as '?'."""
    out = []
    for f in values:
        vals = values[f][role]
        out.append("%s=%s" % (f, vals[0] if len(set(vals)) == 1 else "?"))
    return " ".join(out)


def constant(values, field, role):
    """The one value of a field within a role, or None when it varies or is never seen."""
    vals = values.get(field, {}).get(role) or []
    return vals[0] if vals and len(set(vals)) == 1 else None


def field_of(entry, name):
    for m in entry["fields"]:
        if m["field"] == name:
            return m
    return None


def candidates(follows, tables, runs):
    c = OrderedDict([("tlmm", []), ("pmgpio_bank1", []), ("pmgpio_bank_follows", []),
                     ("pmgpio_never_bank1", []), ("mpp", []), ("regulator_enable", []), ("rpm", [])])
    for e in follows:
        key = (e["kind"], e["id"])
        values = tables[key]
        if e["kind"] == "tlmm":
            func0 = all(constant(values, "func", r) == "0" for r in ("quiet", "playing"))
            oe_play = constant(values, "oe", "playing") == "1"
            out, oe = field_of(e, "out"), field_of(e, "oe")
            if func0 and oe_play and (out or oe):
                why = []
                if out and not oe:
                    why.append("output enabled, out %s to %s" % (out["quiet"], out["playing"]))
                if oe:
                    why.append("output enable %s to %s" % (oe["quiet"], oe["playing"]))
                    if out:
                        why.append("out %s to %s" % (out["quiet"], out["playing"]))
                c["tlmm"].append(cand(e, "GPIO function 0, " + ", ".join(why)))
        elif e["kind"] == "pmgpio":
            bank1 = all(constant(values, "bank", r) == "1" for r in ("quiet", "playing"))
            value, bank = field_of(e, "value"), field_of(e, "bank")
            if bank1 and value:
                c["pmgpio_bank1"].append(cand(e, "bank 1 in both, value %s to %s" % (value["quiet"], value["playing"])))
            elif bank:
                c["pmgpio_bank_follows"].append(cand(e, "register shows bank %s quiet, bank %s playing: "
                                                        "the pin was written" % (bank["quiet"], bank["playing"])))
        elif e["kind"] == "mpp":
            c["mpp"].append(cand(e, ", ".join("%s %s to %s" % (m["field"], m["quiet"], m["playing"])
                                              for m in e["fields"] if m["field"] != "raw")))
        elif e["kind"] == "reg":
            en = [m for m in e["fields"] if m["field"].startswith("enable")]
            if en:
                c["regulator_enable"].append(cand(e, ", ".join("%s %s to %s" % (m["field"], m["quiet"], m["playing"])
                                                               for m in en)))
        elif e["kind"] == "rpm":
            v = field_of(e, "value")
            c["rpm"].append(cand(e, "value %s to %s" % (v["quiet"], v["playing"]) if v else "changes"))
    seen_bank1, pins = set(), set()
    for role in runs:
        for s in runs[role]:
            for (kind, ident), fields in s.items():
                if kind == "pmgpio":
                    pins.add(ident)
                    if fields.get("bank") == "1":
                        seen_bank1.add(ident)
    c["pmgpio_never_bank1"] = sorted((int(p) if p.isdigit() else p for p in pins - seen_bank1),
                                     key=lambda p: (isinstance(p, str), p))
    return c


def cand(entry, why):
    return OrderedDict([("item", entry["item"]), ("why", why), ("after", entry["after"])])


def ranges(numbers):
    nums = [n for n in numbers if isinstance(n, int)]
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else "%d-%d" % (nums[i], nums[j]))
        i = j + 1
    return ", ".join(out + [str(n) for n in numbers if not isinstance(n, int)])


def fmt_counts(c):
    return ", ".join("%s (%d)" % (v, n) for v, n in c.items()) or "not seen"


def report(result):
    w = sys.stdout.write
    for role, info in result["inputs"].items():
        w("%-8s %s: %d samples, label %s\n" % (role, info["file"], info["samples"], ", ".join(info["labels"]) or "none"))
    for msg in result["warnings"]:
        w("warning: %s\n" % msg)
    f = result["follows"]
    w("\n(a) follows playback: one value in every quiet sample, another in every playing sample: %d\n" % len(f))
    for e in f:
        moves = "; ".join("%s %s to %s" % (m["field"], m["quiet"], m["playing"]) for m in e["fields"])
        w("  %-26s %s | after: %s\n" % (e["item"], moves, e["after"]))
        w("  %-26s while playing: %s\n" % ("", e["playing_state"]))
        if e["also_noisy"]:
            w("  %-26s also varies: %s\n" % ("", ", ".join(e["also_noisy"])))
    if not f:
        w("  none\n")
    n = result["noisy"]
    w("\n(b) noisy: more than one value within a state, not judged: %d\n" % len(n))
    for e in n:
        for v in e["fields"]:
            per = "; ".join("%s %s" % (role, fmt_counts(v[role])) for role in e["samples"])
            w("  %-26s %s: %s\n" % (e["item"], v["field"], per))
    if not n:
        w("  none\n")
    c = result["candidates"]
    w("\n(c) candidates for the amplifier enable\n")
    sections = [("tlmm", "TLMM pin in GPIO function 0, driven while playing, out or output enable follows playback"),
                ("pmgpio_bank1", "PM GPIO whose register shows bank 1 in both states, value follows playback"),
                ("pmgpio_bank_follows", "PM GPIO whose register shows another bank while playing"),
                ("mpp", "MPP that follows playback"),
                ("regulator_enable", "regulator enable that follows playback"),
                ("rpm", "RPM status word that follows playback")]
    for k, title in sections:
        w("  %s:\n" % title)
        for e in c[k]:
            w("    %-24s %s | after: %s\n" % (e["item"], e["why"], e["after"]))
        if not c[k]:
            w("    none\n")
    w("  PM GPIO never shown in bank 1 in any sample (its level cannot be seen read-only): %s\n"
      % (ranges(c["pmgpio_never_bank1"]) or "none"))
    if result["not_seen"]:
        w("\nnot seen in the quiet or the playing samples: %s\n" % ", ".join(result["not_seen"]))


def main(argv):
    ap = argparse.ArgumentParser(prog="amp-finder-diff.py",
                                 description="Compare bb10-amp-finder.sh runs: quiet, playing and after.")
    ap.add_argument("files", nargs="+", metavar="FILE", help="quiet.txt playing.txt [after.txt]")
    ap.add_argument("--json", metavar="FILE", help="also write the result as JSON to FILE")
    args = ap.parse_args(argv)
    if not 2 <= len(args.files) <= 3:
        ap.error("give two or three files: quiet playing [after]")
    runs, inputs, warnings = OrderedDict(), OrderedDict(), []
    try:
        for role, path in zip(ROLES, args.files):
            labels, samples, warn = parse(path)
            warnings += warn
            if not samples and role != "after":
                raise InputError("%s: no complete sample in this file (the %s run)" % (path, role))
            if not samples:
                warnings.append("%s: no complete sample: after is left out" % path)
            for label in labels:
                if label in ROLES and label != role:
                    warnings.append("%s is given as the %s run but its lines say %s" % (path, role, label))
            if len(labels) > 1:
                warnings.append("%s holds more than one label: %s" % (path, ", ".join(labels)))
            for_role = len(samples)
            if 0 < for_role < 3:
                warnings.append("%s: %d sample(s): with fewer than 3, noise cannot be told from playback"
                                % (path, for_role))
            inputs[role] = OrderedDict([("file", path), ("labels", labels), ("samples", for_role)])
            if samples:
                runs[role] = samples
    except InputError as e:
        sys.stderr.write("amp-finder-diff: %s\n" % e)
        return 2
    follows, noisy, unseen, tables = analyse(runs)
    result = OrderedDict([("inputs", inputs), ("warnings", warnings), ("follows", follows), ("noisy", noisy),
                          ("candidates", candidates(follows, tables, runs)), ("not_seen", unseen)])
    report(result)
    if args.json:
        try:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(result, fh, indent=1)
                fh.write("\n")
        except OSError as e:
            sys.stderr.write("amp-finder-diff: cannot write %s: %s\n" % (args.json, e.strerror or e))
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.stderr.close()
        sys.exit(0)
