#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Prepares a machine for tools/ci/run.sh: the Python packages of requirements.txt in a
# virtual environment, and on a Debian or Ubuntu system the distribution packages the jobs
# need and that are missing (ksh, shellcheck, patch, curl, unzip, bzip2, a C and a C++
# compiler, zlib's header, e2fsprogs).
#
#   tools/ci/setup.sh
#
# The environment goes to tools/ci/out/venv (git-ignored); BB2DROID_CI_VENV names another
# folder. run.sh puts its bin folder first in PATH when it exists. Packages are installed
# only from requirements.txt, with --require-hashes.
# Distribution packages are installed when apt-get is there and the caller is root or has
# sudo without a password (a hosted CI runner). Elsewhere the script lists what is missing
# and leaves the installation to you.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
venv=${BB2DROID_CI_VENV:-$here/out/venv}

missing=""
for tool in python3 git cc g++ ksh shellcheck patch curl unzip bzip2 shasum; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
done
[ -e /usr/include/zlib.h ] || missing="$missing zlib.h"
# not in everybody's PATH
PATH=$PATH:/usr/sbin:/sbin command -v mke2fs >/dev/null 2>&1 || missing="$missing e2fsprogs"
if [ -n "$missing" ] && command -v apt-get >/dev/null 2>&1; then
    packages=""
    for tool in $missing; do
        case $tool in
            cc) packages="$packages gcc libc6-dev" ;;
            python3) packages="$packages python3 python3-venv" ;;
            shasum) packages="$packages perl" ;;
            zlib.h) packages="$packages zlib1g-dev" ;;
            *) packages="$packages $tool" ;;
        esac
    done
    if [ "$(id -u)" = 0 ]; then
        sudo=""
    elif sudo -n true 2>/dev/null; then
        sudo="sudo -n"
    else
        sudo=none
    fi
    if [ "$sudo" = none ]; then
        echo "setup: missing packages, install them as root:$packages"
    else
        echo "setup: installing$packages"
        # The package index of a runner image can be older than the archive.
        $sudo apt-get update -q >/dev/null
        # shellcheck disable=SC2086
        $sudo apt-get install -y -q --no-install-recommends $packages >/dev/null
    fi
elif [ -n "$missing" ]; then
    echo "setup: not found on this machine:$missing (install them; jobs that need them fail)"
fi

if [ ! -x "$venv/bin/python3" ]; then
    python3 -m venv "$venv" || {
        echo "setup: python3 -m venv failed (on Debian and Ubuntu it needs the python3-venv package)" >&2
        exit 1
    }
fi
"$venv/bin/python3" -m pip install --quiet --disable-pip-version-check --require-hashes \
    -r "$here/requirements.txt"
echo "setup: $("$venv/bin/python3" -V) in $venv"
