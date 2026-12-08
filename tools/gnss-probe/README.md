<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# gnss-probe: how does BB10 reach the modem's GNSS engine?

A developer tool, published as is and unsupported. It belongs to the GPS study in
[docs/hardware/gps.md](../../docs/hardware/gps.md) and answers one question from evidence instead
of guesses: over which shared-memory channel, and so with which protocol, does BB10 talk to the
GNSS engine inside the modem? NMEA sentences on the `GPSNMEA` channel, QMI (Qualcomm's location
service QMI LOC among others) over the IPC router channel `IPCRTR`, QMI control ports, or a
channel of BlackBerry's own.

It runs on the computer only. It reads no hardware, contacts no phone, and sends nothing to the
modem. The phone-side reading is done by [`tools/modem-probe`](../modem-probe/README.md), which is
already read-only and never reads a FIFO; this tool only compares what that probe decoded.

| File | Purpose |
|---|---|
| `gnss-report.py` | `channels`: compares decoded modem-probe snapshots taken on BB10 with location off and while a GNSS fix runs, and optionally after the handoff. `markers`: searches BB10 programs you copied from your own phone into `local/` for a fixed list of marker strings |
| `hosttest/` | Host test: snapshots decoded by `tools/modem-probe/decode.py` from the modem probe's synthetic shared-memory images, hostile input, planted identifiers |

## Privacy

A GNSS channel carries where the phone is. Neither the modem probe nor this tool reads a FIFO, so
no position, time or satellite data ever reaches the computer: only channel states and how far
their indexes moved. `markers` prints marker names and counts, never the bytes around them, and of
each file only its base name. Both commands stop before printing anything with nine or more
decimal digits in a row (the shape of an IMEI, a serial or a phone number). Still, read a report
before you share it, and never commit the decoded snapshots or the BB10 programs.

## channels

```sh
python3 -I tools/gnss-probe/gnss-report.py channels \
    --off tools/modem-probe/out/loc-off.json --on tools/modem-probe/out/loc-on.json \
    [--after tools/modem-probe/out/linux.json] [-o tools/modem-probe/out/gnss-report.json]
```

Each file is a JSON file written by `decode.py -o`; a file may hold several snapshots, and
`--off`, `--on`, `--after` may be given more than once (oldest first). Each phase needs at least
two snapshots. Only channels between the applications processor and the modem (edges
`apps-modem`, `apps-modem-fw`) are considered.

| Verdict | Meaning |
|---|---|
| `NMEA-OVER-SMD` | the `GPSNMEA` channel moves only while the fix runs: the modem sends NMEA sentences there |
| `QMI-OVER-IPC-ROUTER` | `IPCRTR` moves only while the fix runs: BB10 uses a QMI service over the IPC router, most likely QMI LOC |
| `QMI-OVER-QMUX` | a `DATA<n>_CNTL` control port moves only while the fix runs: QMI over the older control ports (QMI LOC or QMI PDS) |
| `AT-PORT` | the `DS` port moves only while the fix runs: AT commands |
| `UNLISTED-CHANNEL` | a channel whose name `decode.py` does not print moves only while the fix runs: probably a BlackBerry protocol |
| `DATA-PORT`, `OTHER-KNOWN-CHANNEL` | a packet data port or another known channel moves only while the fix runs: not location itself, look at the other verdicts |
| `NOT-ATTRIBUTABLE` | nothing moves only with the fix, but a watched channel moves in both phases: take a longer quiet phase, or several fixes |
| `NO-LOCATION-TRAFFIC` | no channel to the modem moves only with the fix: the fix did not run, or BB10 reaches the engine some other way |
| `INCONCLUSIVE` | a phase has fewer than two snapshots, or no channel was decoded |

Several verdicts can come together (a QMI request channel and an NMEA output channel, for
example). With `--after`, the report lists the state BB10 left the location channels in after
the handoff and warns when the modem still writes into one of them: a fix BB10 started would
then still be running, with nobody reading its FIFO.

Limits. An index that went exactly once around its FIFO between two snapshots looks unchanged,
and the byte counts are lower bounds (modulo the FIFO size). `decode.py` decodes only the
two-header channel layout with a separate FIFO item; a channel in the older layout is listed as
"headers not decoded". A channel moving only during the fix is strong evidence, not proof, that
it carries location traffic: anything else BB10 did at the same moment moves channels too, which
is why the quiet phase matters.

## markers

```sh
python3 -I tools/gnss-probe/gnss-report.py markers local/stock/<program> [...]
```

The marker groups: `qmi-loc` (QMI LOC message and client names), `qmi-pds` (QMI PDS and the older
gpsOne position API), `qmi-common` (a QMI client library), `ipc-router`, `qmux`, `nmea`, `smd`,
`xtra`, `supl` and `bb10-location` (BB10's own PPS location interface). Exit status 1 when no file
holds any marker. A marker in a program says the program contains that string, nothing more: a
library can carry names it never uses.

## Testing

```sh
sh tools/gnss-probe/hosttest/run.sh     # about one minute
```

Needs Python 3. It imports `tools/modem-probe/decode.py` and the modem probe's `hosttest/synth.py`,
so a change in the decoder's output that this report reads fails here too. The synthetic images
follow the msm-3.4 structures; they are not evidence of what the phone holds. Output goes to
`out/work/hosttest/`.
