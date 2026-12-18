#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Opens the installer's window from a checkout of the repository: double-click this file in Finder (macOS), or
# run it from a shell (sh installer/bb2droid-window.command, on Linux too). It looks for a Python whose tkinter
# has Tk 8.6 or later (python3 on PATH, then Python from python.org, then Homebrew's;
# BB2DROID_LAUNCHER_PYTHONS, paths or names separated by colons, replaces that list) and runs
#   installer/bb2droid gui
# with it, passing its arguments on (--release FOLDER|ZIP chooses the release the window starts with). Without
# such a Python it says what to install and changes nothing. A release zip has a launcher of its own
# (macos/install-bb2droid.command), which is not this file.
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

if ! find_window_python; then
	echo "The installer's window needs Python 3.8 or later whose tkinter module has Tk 8.6 or later, and none was"
	echo "found."
	echo "- macOS: install Python from https://www.python.org/downloads/macos/ , or python-tk for Homebrew's"
	echo "  Python. The python3 of the command line developer tools has Tk 8.5, whose windows hang."
	echo "- Linux: install your distribution's package (python3-tk on Debian and Ubuntu, python3-tkinter on Fedora)."
	echo "The text installer does the same without a window: installer/bb2droid go"
	echo "Nothing was changed on the phone."
	finish 1
fi
"$window_python" -I -B "$here/bb2droid" gui "$@"
finish $?
