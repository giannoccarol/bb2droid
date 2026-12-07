#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Installs the boot chooser app on the phone. Run on the host; it reaches the phone through a root SSH helper.
#
#   bb10/boot-chooser-app/build.sh                               # out/boot-chooser.bar (no phone needed)
#   BB2DROID_SSH=/path/to/helper bb10/boot-chooser-app/install.sh # the boot chooser (bb10/boot-chooser/install.sh) must be installed first
#
# BB2DROID_SSH (required, no default): a program that runs its first argument as a root shell command on the phone
#   and passes stdin through, like "ssh root@phone". The boot chooser's installer uses the same variable.
# What it does: checks the BAR on the host (unzip -t, dname and Package-Id in the manifest, the .sha256 file),
#   uploads it to /var/addons/bb2droid/stage/ (0700 root) and compares cksum, writes a manifest (sha256:size, dname,
#   Package-Id), then runs the boot chooser's device-install.sh with "app" on the phone. That script checks the
#   sha256 again with sha256-file, installs the BAR through the stock installer's job object, records the gid of
#   /apps/<dname> and restarts the boot chooser service. An installed app is replaced (same Package-Id).
# Signing: the BAR is an unsigned development-mode package. The stock installer takes it only on a phone whose
#   installer configuration already accepts unsigned packages (sud.cfg "module = unsigned", as on a rooted phone);
#   this script changes nothing about that.
# Remove: "$BB2DROID_SSH" 'sh -s app-remove' < bb10/boot-chooser/device-install.sh
# Success: the last line is "CHOOSER app OK ...". Failure: "CHOOSER host FAIL ..." / "CHOOSER app FAIL ..." and
#   exit status 1.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
RSSH=${BB2DROID_SSH:-}
H=$HERE/../boot-chooser
P=$HERE
BAR=$P/out/boot-chooser.bar
STG=/var/addons/bb2droid/stage

die() { echo "CHOOSER host FAIL $*" >&2; exit 1; }
lsum() { cksum < "$1" | awk '{print $1 ":" $2}'; }
lsha() { echo "$(shasum -a 256 "$1" | awk '{print $1}'):$(wc -c < "$1" | awk '{print $1}')"; }

[ -n "$RSSH" ] || die "set BB2DROID_SSH to the root SSH helper for the phone"
[ -x "$RSSH" ] || die "$RSSH is not an executable file"
[ -f "$H/device-install.sh" ] || die "$H/device-install.sh is missing"
[ -f "$BAR" ] || die "$BAR is missing: run $P/build.sh"
[ "$(awk '{print $1; exit}' "$BAR.sha256")" = "$(shasum -a 256 "$BAR" | awk '{print $1}')" ] || die "the sha256 of the BAR differs from $BAR.sha256"
unzip -tq "$BAR" > /dev/null || die "the BAR failed the zip check"
MF=$(unzip -p "$BAR" META-INF/MANIFEST.MF)
name=$(echo "$MF" | awk -F': ' '$1 == "Package-Name" { print $2 }')
pkg=$(echo "$MF" | awk -F': ' '$1 == "Package-Id" { print $2 }')
[ "$name" = org.bb2droid.bootchooser ] || die "Package-Name is not org.bb2droid.bootchooser: $name"
echo "$pkg" | grep -Eq '^testDev_[A-Za-z0-9_]{19}$' || die "unexpected Package-Id format: $pkg"
echo "$MF" | grep -q '^Application-Development-Mode: true$' || die "not a development-mode BAR"
echo "$MF" | grep -q '^Entry-Point-System-Actions: run_native$' || die "the permissions are not exactly run_native"
echo "$MF" | grep -q '^Entry-Point-User-Actions' && die "the manifest has user permissions (User-Actions); this app uses run_native only"

MAN=$(mktemp "${TMPDIR:-/tmp}/boot-chooser-app-manifest.XXXXXX")
trap 'rm -f "$MAN"' EXIT
"$RSSH" "[ -x /var/addons/bb2droid/data/sha256-file ] && umask 077 && mkdir -p $STG && chown 0:0 $STG && chmod 700 $STG && rm -f $STG/*" < /dev/null \
	|| die "the boot chooser (sha256-file) is not on the phone: run $H/install.sh first"
"$RSSH" "umask 077; cat > $STG/boot-chooser.bar" < "$BAR" || die "uploading the BAR failed"
r=$("$RSSH" "cksum < $STG/boot-chooser.bar" < /dev/null | awk '{print $1 ":" $2}')
[ "$(lsum "$BAR")" = "$r" ] || die "cksum mismatch after upload: host $(lsum "$BAR"), phone $r"
{
	echo "boot-chooser.bar=$(lsha "$BAR")"
	echo "app.dname=$name.$pkg"
	echo "app.pkgid=$pkg"
} > "$MAN"
"$RSSH" "umask 077; cat > $STG/manifest" < "$MAN" || die "uploading the manifest failed"
echo "CHOOSER host up boot-chooser.bar sha256:size=$(lsha "$BAR") dname=$name.$pkg"
"$RSSH" 'sh -s app' < "$H/device-install.sh"
