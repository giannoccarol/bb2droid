#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# The macOS launcher of a release zip. tools/release/package.py puts it at the top of the zip as
# "Install bb2droid.command", next to the folders release/ and installer/; it runs only from there.
# Double-clicked in Finder it opens in Terminal. It checks for python3 (3.8 or later), then runs
#   installer/bb2droid go --release release
# which asks for the SSH key once, waits for the phone, shows on one screen what will be written,
# erased and kept, and after the phrase typed there installs, rehearses, arms and starts Android
# (installer/lib/go.py). Arguments given to this file are passed on (--dry-run ends after the
# screen). Its exit status is that of the installer. It uses shell built-ins only, so that it can
# explain a missing python3 whatever PATH holds.
#
# Double-clicked (no arguments, standard input is a terminal) it first looks for a Python whose
# tkinter has Tk 8.6 or later: python3 on PATH, then Python from python.org, then Homebrew's. With
# one it opens the installer's window instead,
#   installer/bb2droid gui --release release
# (installer/lib/gui.py), which runs the same `go`. Without one it says so in one line and goes on
# in Terminal as above; so it does when the window cannot be opened. BB2DROID_LAUNCHER=terminal
# keeps it in Terminal, BB2DROID_LAUNCHER=window asks for the window also with arguments or without
# a terminal, and BB2DROID_LAUNCHER_PYTHONS (paths or names, separated by colons) replaces the list
# of Pythons looked at.
case $0 in
*/*) here=${0%/*} ;;
*) here=. ;;
esac
here=$(cd "$here" && pwd) || exit 1

finish() {
	echo
	if [ -t 0 ]; then
		printf 'Press Return to close this window. '
		read -r _
	fi
	exit "$1"
}

python=
if command -v python3 > /dev/null 2>&1 &&
	python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' > /dev/null 2>&1; then
	python=python3
fi
if [ -z "$python" ]; then
	echo "bb2droid's installer needs Python 3.8 or later (the command python3), and this Mac does not have it"
	echo "yet."
	echo
	echo "- If a window has opened that offers to install the \"command line developer tools\": click Install"
	echo "  and wait until it has finished (a few minutes). They include python3. Then double-click"
	echo "  \"Install bb2droid.command\" again."
	echo "- If no such window opened: type  xcode-select --install  in Terminal and press Return, or install"
	echo "  Python 3 from https://www.python.org/downloads/macos/ . Then double-click this file again."
	echo
	echo "Nothing was changed on the phone."
	finish 1
fi
if ! command -v ssh > /dev/null 2>&1; then
	echo "bb2droid's installer needs ssh, and it is not found. Nothing was changed on the phone."
	finish 1
fi
if [ ! -f "$here/installer/bb2droid" ] || [ ! -d "$here/release" ]; then
	echo "This launcher runs only from the folder of an unzipped bb2droid release zip, next to its folders"
	echo "installer and release. Unzip the release zip again and double-click the launcher in that folder."
	finish 1
fi

# The first Python of the list whose tkinter has Tk 8.6 or later, into window_python.
window_python=
find_window_python() {
	if [ -n "${BB2DROID_LAUNCHER_PYTHONS:-}" ]; then
		saved=$IFS
		IFS=:
		# shellcheck disable=SC2086
		set -- $BB2DROID_LAUNCHER_PYTHONS
		IFS=$saved
	else
		set -- python3 /Library/Frameworks/Python.framework/Versions/*/bin/python3 /opt/homebrew/bin/python3 \
			/usr/local/bin/python3
	fi
	for candidate; do
		command -v "$candidate" > /dev/null 2>&1 || continue
		if "$candidate" -c 'import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 8) and tkinter.TkVersion >= 8.6 else 1)' \
			> /dev/null 2>&1; then
			window_python=$candidate
			return 0
		fi
	done
	return 1
}

how=${BB2DROID_LAUNCHER:-}
if [ -z "$how" ]; then
	if [ $# -eq 0 ] && [ -t 0 ]; then how=window; else how=terminal; fi
fi
if [ "$how" = window ]; then
	if find_window_python; then
		echo "The installer's window is open. This Terminal window stays empty until you close it."
		"$window_python" -I -B "$here/installer/bb2droid" gui --release "$here/release" "$@"
		status=$?
		# 3: the window could not be opened (lib/gui.py says why); anything else is the end of the window
		[ "$status" -eq 3 ] || finish "$status"
		echo "The window could not be opened, so the installation goes on here, as text."
	else
		echo "No Python with Tk 8.6 or later was found for the installer's window, so the installation goes on here, as text."
	fi
fi
"$python" -I -B "$here/installer/bb2droid" go --release "$here/release" "$@"
finish $?
