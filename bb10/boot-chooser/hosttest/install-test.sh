#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of device-install.sh - runs inside the container (called by host-test.sh). The phone paths (/var/addons,
# /var/rootdata, /apps) are created as they are inside the container, and a patched copy is used to test: install
# (with an off file already in the state folder), reinstalling only the scripts, a tampered stage folder, app, check.
# Patched in the copy: the root check line (Linux has no /proc/<pid>/as) and the paths of pathtrust and the installer job
# folder. sha256-file is a stand-in with the same output format (sha256sum); the installer service is a stand-in that appends
# result::success to the job object and creates /apps/<dname> as 89:950 - but, like the stock service on a phone, only for a
# package_location of at most 48 characters (a 61-character path never got an answer there), and only for a job object that was
# writable by others from the moment it existed (the stock service takes a job up when it appears; a chmod afterwards came too
# late on a Classic). A chmod stand-in first in PATH records the mode a job object had before any chmod.
set -u
SH=${1:-ksh}
W=/w
P=0; F=0
ok() { P=$((P + 1)); echo "  PASS $*"; }
bad() { F=$((F + 1)); echo "  FAIL $*"; }
has() { grep -q -- "$2" "$1" 2>/dev/null; }
check() { if has "$2" "$3"; then ok "$1"; else bad "$1 (missing: $3)"; fi; }
lsha() { echo "$(sha256sum < "$1" | awk '{print $1}'):$(wc -c < "$1" | awk '{print $1}')"; }
rm -rf /var/addons /var/rootdata /apps /tmp/fb /tmp/pps /tmp/it
mkdir -p /tmp/fb /tmp/pps/inst /apps /tmp/it
[ -e /usr/bin/sleep ] || ln -s /bin/sleep /usr/bin/sleep
printf '#!/bin/sh\necho "pathtrust $*" >> /tmp/it/pt.log; exit 0\n' > /tmp/fb/pathtrust; chmod 755 /tmp/fb/pathtrust
printf '#!/bin/sh\nfor a in "$@"; do case $a in /tmp/pps/inst/job.*) [ -f "$a" ] && ls -ln "$a" | awk '"'"'{ print $1 }'"'"' >> /tmp/it/job.before-chmod ;; esac; done\nexec /bin/chmod "$@"\n' > /tmp/fb/chmod
chmod 755 /tmp/fb/chmod
sed -e 's#^\[ "$(ls -ldn /proc/$$/as.*$#: root check removed for the test#' -e 's#^PT=/proc/boot/pathtrust#PT=/tmp/fb/pathtrust#' \
	-e 's#^JOBD=/pps/system/installer/upd/current#JOBD=/tmp/pps/inst#' -e 's#^PATH=/proc/boot:#PATH=/tmp/fb:/proc/boot:#' $W/device-install.sh > /tmp/it/di.sh
cat > /tmp/it/sha256-file <<'EOF'
#!/bin/sh
case "${1:-}" in
-n) h=$(dd if="$3" bs=1 count="$2" 2>/dev/null | sha256sum | awk '{print $1}'); echo "SHA256FILE sha256=$h size=$2" ;;
*) [ -r "$1" ] || { echo "SHA256FILE error open errno=2"; exit 1; }; echo "SHA256FILE sha256=$(sha256sum < "$1" | awk '{print $1}') size=$(wc -c < "$1" | awk '{print $1}')" ;;
esac
EOF
chmod 755 /tmp/it/sha256-file
STG=/var/addons/bb2droid/stage
stage() { # $1 = bundle: also stage a bundle and a key
	mkdir -p $STG && chmod 700 /var/addons/bb2droid $STG
	cp /tmp/it/sha256-file $STG/sha256-file
	for f in boot-chooser.sh start.sh settings.example; do cp $W/$f $STG/$f; done
	for t in handoff-loader pmem-object tzwdt-state physmem-read; do if [ -f /tmp/it/$t ]; then cp /tmp/it/$t $STG/$t; else head -c 2000 /dev/urandom > /tmp/it/$t; cp /tmp/it/$t $STG/$t; fi; done
	ff="sha256-file boot-chooser.sh start.sh settings.example handoff-loader pmem-object tzwdt-state physmem-read"
	if [ "${1:-}" = bundle ]; then
		head -c 9000 /dev/urandom > $STG/boot.bundle
		head -c 32 /dev/urandom | sha256sum | awk '{print $1}' > $STG/marker.key
		ff="$ff boot.bundle marker.key"
	fi
	{ for f in $ff; do echo "$f=$(lsha $STG/$f)"; done; echo "sha256-file.cksum=$(cksum < $STG/sha256-file | awk '{print $1 ":" $2}')"; } > $STG/manifest
}

echo "== install-test $SH: first installation, with the off file of an earlier removal in the state folder"
mkdir -p /var/rootdata /var/addons/bb2droid/data /var/addons/bb2droid/state
: > /var/addons/bb2droid/state/disable
stage bundle
$SH /tmp/it/di.sh install > /tmp/it/out 2>&1; echo "rc=$?" >> /tmp/it/out
check "install OK" /tmp/it/out "install OK"
check "rc 0" /tmp/it/out "rc=0"
[ "$(grep -c 'query=0' /tmp/it/out)" = 7 ] && ok "7 registrations (sha256-file first)" || bad "$(grep -c 'query=0' /tmp/it/out) registrations"
[ "$(grep -m1 'register' /tmp/it/out | awk '{print $4}')" = /var/addons/bb2droid/data/sha256-file ] && ok "sha256-file registered first" || bad "the first registration is not sha256-file"
check "new config has armed=0" /var/addons/bb2droid/state/settings "^armed=0"
[ "$(cat /var/addons/bb2droid/data/trusted)" = boot-chooser.sh ] && ok "off, so the trust list holds only boot-chooser.sh" || bad "trusted: $(cat /var/addons/bb2droid/data/trusted)"
[ "$(wc -l < /var/addons/bb2droid/data/trusted.full | awk '{print $1}')" = 6 ] && ok "trusted.full has 6 lines" || bad "trusted.full"
check "bundle sha256 in sums" /var/addons/bb2droid/data/sums "^bundle=$(lsha /var/addons/bb2droid/state/boot.bundle)"
for d in /var/addons/bb2droid /var/addons/bb2droid/data /var/addons/bb2droid/init /var/addons/bb2droid/state; do
	[ "$(ls -ldn $d | awk '{print $1 " " $3}')" = "drwx------ 0" ] && ok "$d 0700 root" || bad "$d $(ls -ldn $d)"
done
[ "$(ls -ln /var/addons/bb2droid/state/marker.key | awk '{print $1}')" = "-rw-------" ] && ok "marker.key 0600" || bad "marker.key permissions"
[ ! -d $STG ] && ok "stage deleted" || bad "stage left"

echo "== install-test $SH: scripts only, again (the bundle record is carried on)"
stage
$SH /tmp/it/di.sh install > /tmp/it/out 2>&1
check "install OK" /tmp/it/out "install OK"
check "bundle unchanged" /tmp/it/out "install bundle unchanged"
check "bundle still in sums" /var/addons/bb2droid/data/sums "^bundle="

echo "== install-test $SH: a staged tool that differs from the manifest is refused"
stage; echo x >> $STG/pmem-object
$SH /tmp/it/di.sh install > /tmp/it/out 2>&1; echo "rc=$?" >> /tmp/it/out
check "refused" /tmp/it/out "install FAIL pmem-object sha256"
check "rc 1" /tmp/it/out "rc=1"
rm -rf $STG

echo "== install-test $SH: sha256-file cksum differs from the manifest: nothing is placed"
stage; echo "# x" >> $STG/sha256-file
$SH /tmp/it/di.sh install > /tmp/it/out 2>&1
check "refused" /tmp/it/out "install FAIL sha256-file cksum"
rm -rf $STG

echo "== install-test $SH: app"
mkdir -p /var/rootdata/bb2droid-install && chmod 777 /var/rootdata/bb2droid-install
DN=org.bb2droid.bootchooser.testDev_bootchooser0e27d4af
mkdir -p $STG && chmod 700 $STG; head -c 7000 /dev/urandom > $STG/boot-chooser.bar
{ echo "boot-chooser.bar=$(lsha $STG/boot-chooser.bar)"; echo "app.dname=$DN"; echo "app.pkgid=testDev_bootchooser0e27d4af"; } > $STG/manifest
rm -f /tmp/it/job.before-chmod
( J=/tmp/pps/inst/job.boot-chooser.bar
  n=0; while ! grep -q action $J 2>/dev/null && [ $n -lt 100 ]; do sleep 0.1; n=$((n + 1)); done
  cp $J /tmp/it/job.seen; ls -ln $J > /tmp/it/job.perm
  loc=$(awk -F'::' '$1 == "package_location" { print $2 }' $J); ls -ln "$loc" > /tmp/it/bar.perm; ls -lnd "$(dirname "$loc")" >> /tmp/it/bar.perm
  echo "${#loc}" > /tmp/it/bar.len
  grep -qv '^-rw-rw-rw-$' /tmp/it/job.before-chmod 2>/dev/null && exit 0
  [ "${#loc}" -le 48 ] && { mkdir -p /apps/$DN; chown 89:950 /apps/$DN; echo "result::success" >> $J; } ) &
$SH /tmp/it/di.sh app > /tmp/it/out 2>&1; echo "rc=$?" >> /tmp/it/out
wait
check "app OK" /tmp/it/out "app OK"
check "job content" /tmp/it/job.seen "^action::install$"
[ "$(awk '{print $1 " " $3}' /tmp/it/job.perm)" = "-rw-rw-rw- 0" ] && ok "job object 666" || bad "job object $(cat /tmp/it/job.perm)"
grep -qv '^-rw-rw-rw-$' /tmp/it/job.before-chmod 2>/dev/null && bad "job object not 666 when it appeared: $(cat /tmp/it/job.before-chmod)" || ok "job object 666 from the moment it existed"
case $(cat /tmp/it/bar.perm) in *"/var/rootdata/bb2droid-install/bc."*) ok "BAR is under /var/rootdata/bb2droid-install" ;; *) bad "BAR location: $(cat /tmp/it/bar.perm)" ;; esac
# one file directly under /var/rootdata/bb2droid-install (not in a sub-folder), owned by root
[ "$(awk 'NR == 1 { print $1 " " $3 }' /tmp/it/bar.perm)" = "-rw-rw-rw- 0" ] && awk 'NR == 1 { exit !($NF ~ /^\/var\/rootdata\/bb2droid-install\/bc\.[0-9]+\.bar$/) }' /tmp/it/bar.perm && ok "BAR is one file directly under /var/rootdata/bb2droid-install, 0666 root" || bad "BAR $(cat /tmp/it/bar.perm)"
[ "$(cat /tmp/it/bar.len)" -le 48 ] && ok "path of the BAR is $(cat /tmp/it/bar.len) characters (the stock installer answers up to 48)" || bad "path of the BAR is $(cat /tmp/it/bar.len) characters"
check "state/app gid" /var/addons/bb2droid/state/app "^gid=950$"
[ -z "$(ls -d /var/rootdata/bb2droid-install/bc.* 2>/dev/null)" ] && ok "temporary BAR file deleted" || bad "temporary BAR file left"
[ ! -f /tmp/pps/inst/job.boot-chooser.bar ] && ok "job object deleted" || bad "job object left"

echo "== install-test $SH: app with an unexpected dname is refused"
mkdir -p $STG && chmod 700 $STG; head -c 100 /dev/urandom > $STG/boot-chooser.bar
{ echo "boot-chooser.bar=$(lsha $STG/boot-chooser.bar)"; echo "app.dname=evil.app.testDev_x"; echo "app.pkgid=testDev_x"; } > $STG/manifest
$SH /tmp/it/di.sh app > /tmp/it/out 2>&1
check "refused" /tmp/it/out "app FAIL manifest dname"
rm -rf $STG
echo "install-test PASS=$P FAIL=$F"
[ "$F" = 0 ]
