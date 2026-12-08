<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright The bb2droid Authors -->

# Desktop installer

The installer of [`installer/bb2droid`](../README.md) in a window, for Linux, Windows and macOS,
with the look of BlackBerry 10: a title bar on top, an action bar at the bottom with the tabs
**Phone**, **Install**, **Remove** and **Logs** and the main action in the middle, list headers,
toggles, sheets that slide up, and the overflow menu on the right. The window opens at 16:9
(1280 × 720), with the lists of each page in two columns; below 900 pixels of width they stand
in one.

> **The window has not yet run with a phone.** It has run against the installer's fake phone only
> (`hosttest/`): status, a whole installation with the typed phrase, a second installation that
> changes nothing, a dry-run removal and a removal. The command line under it has run `status` on
> a phone through the Development Mode way in (below). Everything `installer/README.md` says about
> what has and has not run on a device holds here too, because the window runs the same code.

## What it is

- The window is a page served by a small web server of the Python standard library on
  `127.0.0.1`. It opens as an app window of Edge or Chrome when one is installed (its own
  profile under the configuration folder), otherwise in the default browser.
- Every run is `cli.main(arguments, ui)` of `installer/lib`, exactly as on the command line: the
  release check, the read-only look at the phone, the steps, the log, the exit status. The page
  shows the lines the command line prints, and when the installer asks for the typed phrase
  before it erases the card, the page asks you to type it. Nothing in the window can skip it.
- Settings go to the same `config` file in the same configuration folder as the command line
  (`~/.config/bb2droid`, or `BB2DROID_CONFIG_DIR`).

Who can talk to the server: it listens on `127.0.0.1` only; every request needs the random token
of this start, which is in the address the window opens; the `Host` header must be `127.0.0.1` or
`localhost` at its port (against DNS rebinding); POST bodies must be JSON (a page of another site
cannot send those without a CORS preflight, which the server never answers); the page has a
Content Security Policy that allows only its own files.

## Use

```sh
installer/gui/bb2droid-desktop.pyw              # Linux, macOS; on Windows: double click
installer/gui/bb2droid-desktop.pyw --no-browser # only print the address
```

Needs Python 3.8 or later (standard library only) and OpenSSH (`ssh`), like the command line.
On Windows, Python from python.org; OpenSSH is part of Windows 10 and 11 ("OpenSSH Client" in
Settings, Apps, Optional features). The window stops when its app window is closed, from
**Quit** in the overflow menu, or, in a normal browser tab, a while after the tab is closed.

**Android goes to** offers the microSD card or the internal storage (fork,
[docs/emmc-install.md](../../docs/emmc-install.md)). The internal storage needs a release with its
files (the release line says "internal storage too"), asks how much room Android's user data gets
(the size it has, which is 4 GiB for a new installation, or 2, 4 or 8 GiB of BB10's free space) and
has no card to erase; it runs `install --storage emmc [--userdata-gib N]`. A real run on a phone, with
screenshots: [docs/emmc-install-guide.md](../../docs/emmc-install-guide.md). **Leave the Boot Chooser
app out** (`--without-app`) is for a phone whose app installer does not take the unsigned app.

### Ways into the phone

**Settings** (overflow menu) chooses how the installer reaches the phone's root shell:

| Way | What runs | Configuration |
|---|---|---|
| Root SSH (default) | `ssh root@169.254.0.1 <command>` with the key the rooted image accepts for root | `ssh_key` |
| Development Mode and a root helper | `ssh devuser@169.254.0.1 /base/bin/__root`, the command on the first line of standard input | `ssh_key`, `login_user=devuser`, `root_helper=/base/bin/__root` |

The second way is for a phone whose root comes from a helper such as `/base/bin/__root` (a root
shell that reads its commands from standard input) rather than from a root SSH key. It needs
Development Mode turned on (it turns itself off at every restart) and `blackberry-connect` of the
BlackBerry Native SDK running, which authorises your key for `devuser`. The installer puts the
command on the first line and the data after it, and reads the command's exit status from a line
it adds at the end. **It has run only against the fake phone.** It relies on the phone's shell
reading its commands one byte at a time, as POSIX asks of a shell reading from a pipe. On one
phone (2026-12-08, `/base/bin/__root`) `bb2droid status` ran this way, the command found the data
that followed it (files of tens of MiB passed through unchanged), and the exit status came back.
An installation has not run this way: that phone had no microSD card.

## Download

`installer/gui/package.py` writes `out/bb2droid-desktop-<version>.zip`: the installer, the window,
the phone-side scripts it sends, the licence texts, and two starters at the top
(`bb2droid-desktop.pyw`, `bb2droid`). The zip is reproducible. It holds no release; the files to
install come from a release folder as before.

## Layout

| Path | What |
|---|---|
| `bb2droid-desktop.pyw` | Starts the server and opens the window |
| `server.py` | The server: guards, the JSON interface, the runs, the settings file, the file chooser |
| `static/index.html`, `style.css`, `app.js` | The page: no framework, no file from the network |
| `package.py` | The zip for download |
| `hosttest/` | Tests of the server against the installer's fake phone, and `fake-desktop.py` to click through the window without a phone |

## Tests

```sh
installer/gui/hosttest/run.sh                   # needs python3, a C compiler and a ksh
installer/gui/hosttest/fake-desktop.py          # the window against a fake phone, to look at
```

The tests cover the guards (token, `Host`, JSON), the command lines the page can ask for and the
ones it cannot, the settings file (other lines kept, mode 0600, bad values refused), the file
chooser, and whole runs through the server. The page itself is checked by hand with
`fake-desktop.py`.
